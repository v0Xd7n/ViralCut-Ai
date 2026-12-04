from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import settings  # noqa: E402
from app.main import app  # noqa: E402
from app.video.ffmpeg_service import ffmpeg_service  # noqa: E402


@pytest.fixture(scope="module")
def e2e_video(tmp_path_factory) -> Path:
    tmp = tmp_path_factory.mktemp("e2e_media")
    out = tmp / "e2e_streamer_clip.mp4"
    ffmpeg = settings.resolve_ffmpeg()
    assert ffmpeg
    # Create a 12-second 1280x720 video with dynamic tone bursts (loud reaction spike at 2-4s)
    cmd = [
        ffmpeg, "-y",
        "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=30:duration=12",
        "-f", "lavfi", "-i", "sine=frequency=520:sample_rate=44100:duration=12",
        "-af", "volume='if(between(t,2,4),2.5,0.6)':eval=frame",
        "-c:v", "libx264", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-shortest",
        str(out),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    assert res.returncode == 0 and out.is_file()
    return out


def test_full_end_to_end_pipeline(e2e_video: Path, tmp_path: Path):
    with TestClient(app) as client:
        # 1. Import local video
        imp = client.post("/api/v1/videos/import", json={"paths": [str(e2e_video)]})
        assert imp.status_code == 200
        video = imp.json()["imported"][0]
        video_id = video["id"]

        # 2. Start Streamer Mode AI analysis
        ana = client.post(
            f"/api/v1/videos/{video_id}/analyze",
            json={
                "mode": "streamer",
                "min_duration": 5.0,
                "max_duration": 12.0,
                "min_viral_score": 10.0,
                "max_clips": 5,
                "whisper_model_size": "tiny",
            },
        )
        assert ana.status_code == 202
        job_id = ana.json()["id"]

        # Poll job completion
        job_state = None
        for _ in range(180):
            r = client.get(f"/api/v1/analysis/{job_id}")
            assert r.status_code == 200
            job_state = r.json()
            if job_state["status"] in ("completed", "failed", "cancelled"):
                break
            time.sleep(0.5)
        assert job_state and job_state["status"] == "completed", f"Analysis did not complete: {job_state}"
        assert "elapsed_seconds" in job_state and job_state["elapsed_seconds"] >= 0.0
        assert job_state["eta_seconds"] == 0.0
        assert len(job_state["logs"]) >= 3

        # 3. View detected moments
        m_resp = client.get(f"/api/v1/videos/{video_id}/moments")
        assert m_resp.status_code == 200
        moments = m_resp.json()
        assert len(moments) >= 1
        moment = moments[0]

        # 4. Update moment category & generate clip + variations
        upd = client.patch(f"/api/v1/moments/{moment['id']}", json={"primary_category": "funny_moments"})
        assert upd.status_code == 200 and upd.json()["primary_category"] == "funny_moments"

        clip_resp = client.post(
            f"/api/v1/moments/{moment['id']}/generate-clip",
            json={"aspect_ratio": "9:16", "variation_type": "clean"},
        )
        assert clip_resp.status_code == 201
        clip = clip_resp.json()
        assert Path(clip["source_file"]).is_file()

        vars_resp = client.post(f"/api/v1/clips/{clip['id']}/variations")
        assert vars_resp.status_code == 201
        assert len(vars_resp.json()) == 4

        # 5. Create Editing Project + apply preset + suggest music & memes + autosave
        ep_resp = client.post(
            "/api/v1/editing-projects",
            json={"clip_id": clip["id"], "title": "E2E Streamer Highlight", "editing_style": "aggressive", "aspect_ratio": "9:16"},
        )
        assert ep_resp.status_code == 201
        ep = ep_resp.json()

        mus = client.post(f"/api/v1/editing-projects/{ep['id']}/suggest-music")
        assert mus.status_code == 200 and len(mus.json()["tracks"]) >= 1

        autosave = client.put(
            f"/api/v1/editing-projects/{ep['id']}",
            json={"edit_configuration": ep["edit_configuration"], "is_autosave": True},
        )
        assert autosave.status_code == 200 and autosave.json()["autosave_snapshot"] is not None

        # 6. Batch export 9:16 and 1:1
        exp_dir = tmp_path / "e2e_exports"
        exp_resp = client.post(
            "/api/v1/exports",
            json={
                "items": [
                    {
                        "editing_project_id": ep["id"],
                        "aspect_ratio": "9:16",
                        "resolution": "720p",
                        "format": "mp4",
                        "codec": "h264",
                        "output_dir": str(exp_dir),
                    },
                    {
                        "editing_project_id": ep["id"],
                        "aspect_ratio": "1:1",
                        "resolution": "720p",
                        "format": "mp4",
                        "codec": "h264",
                        "output_dir": str(exp_dir),
                    },
                ]
            },
        )
        assert exp_resp.status_code == 202
        jobs = exp_resp.json()
        assert len(jobs) == 2

        for j in jobs:
            final_j = None
            for _ in range(90):
                jr = client.get(f"/api/v1/exports/{j['id']}")
                final_j = jr.json()
                if final_j["status"] in ("completed", "failed", "cancelled"):
                    break
                time.sleep(0.5)
            assert final_j and final_j["status"] == "completed", f"Export failed: {final_j}"
            out_p = Path(final_j["output_path"])
            assert out_p.is_file()
            meta = ffmpeg_service.probe_video(out_p)
            if final_j["aspect_ratio"] == "9:16":
                assert (meta.width, meta.height) == (720, 1280)
            else:
                assert (meta.width, meta.height) == (720, 720)


def test_error_handling_security_and_adapters(tmp_path: Path):
    bad_file = tmp_path / "not_a_video.txt"
    bad_file.write_text("hello", encoding="utf-8")

    with TestClient(app) as client:
        # Missing file import
        r1 = client.post("/api/v1/videos/import", json={"paths": [str(tmp_path / "does_not_exist.mp4")]})
        assert r1.status_code == 400

        # Non-video file import
        r2 = client.post("/api/v1/videos/import", json={"paths": [str(bad_file)]})
        assert r2.status_code == 400

        # Secret masking on settings
        s_put = client.put("/api/v1/settings", json={"secrets": {"openai_api_key": "sk-supersecret123456789"}})
        assert s_put.status_code == 200
        masked = s_put.json()["secrets_masked"]["openai_api_key"]
        assert "supersecret" not in masked and masked.startswith("sk-s")

        # Kick compatibility adapter
        kick_r = client.post(
            "/api/v1/videos/import/source",
            json={"source_type": "kick", "source_reference": "https://kick.com/creator/videos/abc-123"},
        )
        assert kick_r.status_code == 200
        assert "Kick" in kick_r.json()["notes"]

        # Twitch missing credentials error
        tw_r = client.post(
            "/api/v1/videos/import/source",
            json={"source_type": "twitch", "source_reference": "https://www.twitch.tv/videos/123456789"},
        )
        assert tw_r.status_code == 400

        # YouTube URL validation & yt-dlp runtime config (watch, shorts, live, clip)
        from app.integrations.source_adapters import resolve_yt_dlp_base_opts, validate_youtube_url

        assert validate_youtube_url("https://www.youtube.com/watch?v=jNQXAC9IVRw") == "jNQXAC9IVRw"
        assert validate_youtube_url("https://youtu.be/jNQXAC9IVRw") == "jNQXAC9IVRw"
        assert validate_youtube_url("https://www.youtube.com/shorts/jNQXAC9IVRw") == "jNQXAC9IVRw"
        assert validate_youtube_url("https://www.youtube.com/live/jNQXAC9IVRw") == "jNQXAC9IVRw"
        assert validate_youtube_url("https://www.youtube.com/clip/UgkxAbCdEf1234567890") == "UgkxAbCdEf1234567890"
        ydl_base = resolve_yt_dlp_base_opts()
        assert "ejs:github" in ydl_base.get("remote_components", [])
        assert "ffmpeg_location" in ydl_base
