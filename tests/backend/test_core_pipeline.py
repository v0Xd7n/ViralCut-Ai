from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.ai.classification.moment_detector import moment_detector  # noqa: E402
from app.ai.emotion.audio_analyzer import audio_event_analyzer  # noqa: E402
from app.ai.recommendations.title_studio import generate_titles_and_hooks  # noqa: E402
from app.ai.transcription.transcriber import parse_srt_or_vtt, segments_to_srt, segments_to_vtt, speech_transcriber  # noqa: E402
from app.audio.profanity import extract_profanity_mute_intervals, mask_profane_word  # noqa: E402
from app.captions.caption_engine import generate_ass_subtitles  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.core.security import decrypt_secret, encrypt_secret, mask_secret, sanitize_filename  # noqa: E402
from app.editing.renderer import (  # noqa: E402
    build_dynamic_head_crop_expr,
    build_podcast_timeline_segments,
    render_editing_project,
    resolve_output_dimensions,
)
from app.main import app  # noqa: E402
from app.video.ffmpeg_service import ffmpeg_service  # noqa: E402


@pytest.fixture(scope="module")
def sample_video_path(tmp_path_factory) -> Path:
    tmp = tmp_path_factory.mktemp("media")
    out = tmp / "sample_streamer_test.mp4"
    ffmpeg = settings.resolve_ffmpeg()
    assert ffmpeg, "FFmpeg must be installed for integration tests"
    # Generate a real 6-second 1280x720 video with audio tone bursts
    cmd = [
        ffmpeg, "-y",
        "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=30:duration=6",
        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100:duration=6",
        "-c:v", "libx264", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-shortest",
        str(out),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    assert res.returncode == 0 and out.is_file(), f"Failed creating sample video: {res.stderr}"
    return out


def test_security_helpers():
    assert sanitize_filename("../../etc/passwd") == "passwd"
    token = "sk-test-1234567890abcdef"
    enc = encrypt_secret(token)
    assert enc != token
    assert decrypt_secret(enc) == token
    assert mask_secret(token) == "sk-t...cdef"


def test_aspect_ratio_dimensions():
    assert resolve_output_dimensions("9:16", "1080p") == (1080, 1920)
    assert resolve_output_dimensions("1:1", "1080p") == (1080, 1080)
    assert resolve_output_dimensions("4:3", "720p") == (960, 720)
    assert resolve_output_dimensions("16:9", "1080p") == (1920, 1080)
    assert resolve_output_dimensions("4:5", "1080p") == (1080, 1350)


def test_dynamic_head_tracking_expr():
    tracks = [
        {"time": 10.0, "faces": [{"cx": 0.28, "cy": 0.34}]},
        {"time": 12.0, "faces": [{"cx": 0.71, "cy": 0.36}]},
        {"time": 14.0, "faces": [{"cx": 0.30, "cy": 0.35}]},
    ]
    cx_expr, cy_expr = build_dynamic_head_crop_expr(tracks, clip_start=10.0, clip_end=15.0)
    assert "if(lt(t" in cx_expr and "0.280" in cx_expr and "0.710" in cx_expr
    assert "if(lt(t" in cy_expr


def test_podcast_auto_switch_single_and_two_person():
    tracks = [
        {"time": 0.0, "faces": [{"cx": 0.30, "cy": 0.32, "w": 0.12, "h": 0.25}, {"cx": 0.70, "cy": 0.34, "w": 0.12, "h": 0.25}]},
        {"time": 1.0, "faces": [{"cx": 0.30, "cy": 0.32, "w": 0.12, "h": 0.25}, {"cx": 0.70, "cy": 0.34, "w": 0.12, "h": 0.25}]},
        {"time": 2.5, "faces": [{"cx": 0.52, "cy": 0.35, "w": 0.16, "h": 0.28}]},
        {"time": 4.0, "faces": [{"cx": 0.53, "cy": 0.35, "w": 0.16, "h": 0.28}]},
    ]
    res = build_podcast_timeline_segments(1920, 1080, 1080, 1920, tracks, clip_start=0.0, clip_end=5.0)
    lays = [s["layout"] for s in res["segments"]]
    assert lays == ["podcast_2", "single"]

    from app.editing.renderer import build_smart_crop_timeline_segments
    cut_tracks = [
        {"time": 0.5, "faces": [{"cx": 0.72, "cy": 0.25, "w": 0.12, "h": 0.22, "confidence": 0.9}]},
        {"time": 2.0, "faces": [{"cx": 0.71, "cy": 0.25, "w": 0.12, "h": 0.22, "confidence": 0.9}]},
        {"time": 4.0, "faces": [{"cx": 0.30, "cy": 0.25, "w": 0.12, "h": 0.22, "confidence": 0.9}]},
        {"time": 5.5, "faces": [{"cx": 0.31, "cy": 0.25, "w": 0.12, "h": 0.22, "confidence": 0.9}]},
    ]
    sc_res = build_smart_crop_timeline_segments(1920, 1080, 1080, 1920, cut_tracks, 0.0, 6.0)
    assert len(sc_res["segments"]) == 2
    assert sc_res["segments"][0]["top"]["x"] > 0.40
    assert sc_res["segments"][1]["top"]["x"] < 0.25
    pod_cuts = build_podcast_timeline_segments(1920, 1080, 1080, 1920, cut_tracks, 0.0, 6.0)
    assert len(pod_cuts["segments"]) == 2
    assert pod_cuts["segments"][0]["top"]["x"] > 0.40
    assert pod_cuts["segments"][1]["top"]["x"] < 0.25


def test_gaming_and_podcast_split_renders(sample_video_path: Path, tmp_path: Path):
    base_segs = [{"start_time": 0.2, "end_time": 2.4, "text": "FROM ONE specific anime", "words": []}]
    # 1. Gaming split (webcam left + gameplay right)
    gaming_tracks = [{"time": 1.0, "faces": [{"cx": 0.14, "cy": 0.42, "w": 0.16, "h": 0.28, "lip_activity": 0.05}]}]
    out_game = tmp_path / "gaming_split_9x16.mp4"
    render_editing_project(
        source_video_path=sample_video_path,
        source_width=1280,
        source_height=720,
        has_audio=True,
        clip_start=0.0,
        clip_end=2.5,
        edit_cfg={"aspect_ratio": "9:16", "framing_mode": "gaming_split", "captions": {"enabled": True}},
        transcript_segments=base_segs,
        face_tracks=gaming_tracks,
        output_path=out_game,
        resolution="720p",
    )
    assert out_game.is_file()
    assert (ffmpeg_service.probe_video(out_game).width, ffmpeg_service.probe_video(out_game).height) == (720, 1280)

    # Verify custom dragged facecam (cx/cy/zoom) and custom top panel height (facecam_split_pct)
    from app.editing.renderer import compute_split_layout_boxes
    b_wide = compute_split_layout_boxes(1920, 1080, 1080, 1920, "gaming_split", gaming_tracks, 0.0, 2.5, facecam_preset="custom", facecam_custom={"cx": 0.14, "cy": 0.45, "zoom": 0.8}, facecam_split_pct=45.0)
    b_zoom = compute_split_layout_boxes(1920, 1080, 1080, 1920, "gaming_split", gaming_tracks, 0.0, 2.5, facecam_preset="custom", facecam_custom={"cx": 0.14, "cy": 0.45, "zoom": 2.2}, facecam_split_pct=45.0)
    assert b_wide["top_pct"] == 45.0
    assert b_zoom["top"]["px_w"] < b_wide["top"]["px_w"]
    out_custom_game = tmp_path / "gaming_custom_split_9x16.mp4"
    render_editing_project(
        source_video_path=sample_video_path,
        source_width=1280,
        source_height=720,
        has_audio=True,
        clip_start=0.0,
        clip_end=2.0,
        edit_cfg={
            "aspect_ratio": "9:16",
            "framing_mode": "gaming_split",
            "facecam_preset": "custom",
            "facecam_custom": {"cx": 0.18, "cy": 0.48, "zoom": 1.6},
            "facecam_split_pct": 42,
            "captions": {"enabled": True},
        },
        transcript_segments=base_segs,
        face_tracks=gaming_tracks,
        output_path=out_custom_game,
        resolution="720p",
    )
    assert out_custom_game.is_file()

    # 2. Podcast 3-person split (Top active speaker + Bottom 2 side-by-side)
    pod3_tracks = [
        {
            "time": 1.0,
            "faces": [
                {"cx": 0.50, "cy": 0.70, "w": 0.18, "h": 0.28, "lip_activity": 0.12},
                {"cx": 0.25, "cy": 0.28, "w": 0.18, "h": 0.28, "lip_activity": 0.02},
                {"cx": 0.75, "cy": 0.28, "w": 0.18, "h": 0.28, "lip_activity": 0.01},
            ],
        }
    ]
    out_pod3 = tmp_path / "podcast3_split_9x16.mp4"
    render_editing_project(
        source_video_path=sample_video_path,
        source_width=1280,
        source_height=720,
        has_audio=True,
        clip_start=0.0,
        clip_end=2.5,
        edit_cfg={"aspect_ratio": "9:16", "framing_mode": "podcast_split", "captions": {"enabled": True}},
        transcript_segments=base_segs,
        face_tracks=pod3_tracks,
        output_path=out_pod3,
        resolution="720p",
    )
    assert out_pod3.is_file()
    assert (ffmpeg_service.probe_video(out_pod3).width, ffmpeg_service.probe_video(out_pod3).height) == (720, 1280)


def test_captions_and_srt_vtt_roundtrip():
    segs = [
        {
            "start_time": 0.2,
            "end_time": 2.4,
            "text": "Nobody is going to help you.",
            "words": [
                {"word": "Nobody", "start": 0.2, "end": 0.6},
                {"word": "is", "start": 0.6, "end": 0.8},
                {"word": "going", "start": 0.8, "end": 1.1},
                {"word": "to", "start": 1.1, "end": 1.3},
                {"word": "help", "start": 1.3, "end": 1.8},
                {"word": "you.", "start": 1.8, "end": 2.4},
            ],
        }
    ]
    srt = segments_to_srt(segs)
    vtt = segments_to_vtt(segs)
    assert "00:00:00,200 --> 00:00:02,400" in srt
    assert "WEBVTT" in vtt
    parsed = parse_srt_or_vtt(srt)
    assert len(parsed) == 1 and "Nobody" in parsed[0]["text"]

    ass = generate_ass_subtitles(segs, 0.0, 3.0, 1080, 1920, "9:16", "yellow_highlighted")
    assert "[Events]" in ass and "Dialogue:" in ass

    from app.services.preset_loader import get_caption_presets
    get_caption_presets.cache_clear() if hasattr(get_caption_presets, "cache_clear") else None
    all_presets = get_caption_presets()
    assert len(all_presets) >= 28
    assert "podcast_diary_ceo" in all_presets and "podcast_emerald_pill" in all_presets
    for anim, expected_tag in [
        ("bounce_pop", "\\fscx128"),
        ("slam", "\\frz"),
        ("typewriter", "\\alpha&HFF&"),
        ("karaoke_fill", "\\kf"),
        ("slide_up", "\\move("),
        ("glow_pulse", "\\blur7"),
        ("shake", "\\frz4"),
        ("glitch", "\\fscx128\\fscy90"),
        ("dim_reveal", "\\alpha&H85&"),
        ("focus_blur", "\\blur9"),
        ("zoom_drop", "\\fscx142"),
        ("letter_expand", "\\fsp5"),
        ("wave_bounce", "\\fscy126"),
    ]:
        anim_ass = generate_ass_subtitles(segs, 0.0, 3.0, 1080, 1920, "9:16", "podcast_diary_ceo", {"animation": anim})
        assert expected_tag in anim_ass
    pill_ass = generate_ass_subtitles(segs, 0.0, 3.0, 1080, 1920, "9:16", "podcast_emerald_pill")
    assert "Style: Box," in pill_ass and "Dialogue: 0," in pill_ass and "Dialogue: 1," in pill_ass


def test_profanity_masking_and_audio_mute(sample_video_path: Path, tmp_path: Path):
    import wave
    import numpy as np

    assert mask_profane_word("fuck?") == "f***?"
    assert mask_profane_word("nigga") == "n****"
    assert mask_profane_word("motherfucking") == "m************"
    assert mask_profane_word("banana", ["banana"]) == "b*****"

    segs = [
        {
            "start_time": 0.2,
            "end_time": 2.8,
            "text": "What the fuck is this",
            "words": [
                {"word": "What", "start": 0.2, "end": 0.6},
                {"word": "the", "start": 0.6, "end": 0.9},
                {"word": "fuck", "start": 1.1, "end": 1.8},
                {"word": "is", "start": 2.0, "end": 2.3},
                {"word": "this", "start": 2.3, "end": 2.8},
            ],
        }
    ]
    ass = generate_ass_subtitles(segs, 0.0, 3.0, 720, 1280, "9:16", "yellow_highlighted", {"censor_profanity": True})
    assert "F***" in ass and "FUCK" not in ass

    ivs = extract_profanity_mute_intervals(segs, 0.0, 3.0)
    assert len(ivs) == 1 and ivs[0][0] <= 1.1 and ivs[0][1] >= 1.8

    out_muted = tmp_path / "profanity_muted.mp4"
    render_editing_project(
        source_video_path=sample_video_path,
        source_width=1280,
        source_height=720,
        has_audio=True,
        clip_start=0.0,
        clip_end=3.0,
        edit_cfg={"aspect_ratio": "9:16", "audio": {"censor_profanity": True}, "captions": {"enabled": True}},
        transcript_segments=segs,
        face_tracks=[],
        output_path=out_muted,
        resolution="720p",
    )
    wav_check = tmp_path / "muted_check.wav"
    ffmpeg_service.extract_audio_wav(out_muted, wav_check, sample_rate=16000)
    with wave.open(str(wav_check), "rb") as wf:
        samples = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
    # Audio inside [1.2s..1.7s] (the censored word) must be near zero, while [0.3s..0.7s] remains audible
    rms_clean = float(np.sqrt(np.mean(samples[int(0.3 * 16000) : int(0.7 * 16000)] ** 2)))
    rms_muted = float(np.sqrt(np.mean(samples[int(1.2 * 16000) : int(1.7 * 16000)] ** 2)))
    assert rms_clean > 0.02
    assert rms_muted < 0.002

    # Regression test: mono 22050Hz music track with speech_ducking=False must not leave [a_sc] dangling
    mus_wav = tmp_path / "mono_music_22k.wav"
    t_m = np.arange(22050 * 4) / 22050
    with wave.open(str(mus_wav), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(22050)
        wf.writeframes((np.sin(2 * np.pi * 220 * t_m) * 0.2 * 32767).astype(np.int16).tobytes())

    for duck in (False, True):
        out_mus = tmp_path / f"music_duck_{int(duck)}.mp4"
        render_editing_project(
            source_video_path=sample_video_path,
            source_width=1280,
            source_height=720,
            has_audio=True,
            clip_start=0.0,
            clip_end=3.0,
            edit_cfg={"aspect_ratio": "9:16", "audio": {"speech_ducking": duck, "music_volume": 0.4}, "captions": {"enabled": False}},
            transcript_segments=[],
            face_tracks=[],
            output_path=out_mus,
            music_file_path=mus_wav,
            resolution="720p",
        )
        assert out_mus.is_file() and out_mus.stat().st_size > 10_000


def test_parallel_batch_chunk_transcription(tmp_path: Path):
    import wave
    import numpy as np

    # Create a 15s modulated WAV so VAD triggers across multiple 5s batches
    sr = 16000
    t = np.arange(sr * 15) / sr
    tone = (np.sin(2 * np.pi * 320 * t) * 0.25 * (np.sin(2 * np.pi * 2.0 * t) > 0)).astype(np.float32)
    wav_p = tmp_path / "batch_test.wav"
    with wave.open(str(wav_p), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes((tone * 32767).astype(np.int16).tobytes())

    logs = []
    prog_vals = []
    res = speech_transcriber.transcribe(
        wav_p,
        model_size="tiny",
        on_log=logs.append,
        on_progress=lambda frac, msg: (prog_vals.append(frac), logs.append(msg) if msg else None),
        chunk_duration_sec=5.0,
        parallel_workers=3,
        beam_size=1,
    )
    assert any("3 batch(es)" in m for m in logs if m)
    assert any("Batch " in m for m in logs if m)
    assert max(prog_vals or [0.0]) >= 0.99
    assert isinstance(res["segments"], list)


def test_moment_detector_and_title_studio():
    segs = [
        {"start_time": 0.0, "end_time": 4.0, "text": "Wait what just happened bro?!", "speaker_id": "SPEAKER_00"},
        {"start_time": 4.2, "end_time": 9.0, "text": "That was literally insane I cannot believe it!", "speaker_id": "SPEAKER_00"},
        {"start_time": 10.0, "end_time": 16.0, "text": "You have to work with discipline every single day.", "speaker_id": "SPEAKER_01"},
    ]
    audio_events = [{"type": "laughter_burst", "start": 3.5, "end": 5.0, "confidence": 0.85, "intensity": 0.8}]
    moments = moment_detector.detect(
        video_duration=20.0,
        segments=segs,
        audio_events=audio_events,
        visual_analysis={"visual_events": [], "face_tracks": []},
        scenes=[{"scene_index": 0, "start": 0.0, "end": 20.0}],
        mode="streamer",
        config={"min_duration": 8.0, "max_duration": 18.0, "min_viral_score": 30.0},
    )
    assert len(moments) >= 1
    m = moments[0]
    assert 0 <= m["viral_score"] <= 100
    assert m["selection_reason"]

    titles = generate_titles_and_hooks(m["transcript"], m["primary_category"], m["context_summary"])
    assert len(titles) >= 10
    assert any(t["length_type"] == "1_word" for t in titles)
    assert any(t["length_type"] == "3_word" for t in titles)
    assert any(t["length_type"] == "5_word" for t in titles)

    # Full-transcript Podcast mode: connect separated setup & resolution of a startup bankruptcy story
    pod_segs = [
        {"start_time": 4.0, "end_time": 9.0, "text": "When I was twenty two, my startup went completely bankrupt and I lost my house.", "speaker_id": "SPEAKER_00"},
        {"start_time": 9.5, "end_time": 15.0, "text": "Why did nobody warn you how painful bankruptcy really is?", "speaker_id": "SPEAKER_01"},
        {"start_time": 26.0, "end_time": 34.0, "text": "Wait let me grab some sparkling water before we talk about coffee flavors.", "speaker_id": "SPEAKER_01"},
        {"start_time": 34.5, "end_time": 42.0, "text": "Yeah sparkling lemon water is honestly overrated.", "speaker_id": "SPEAKER_00"},
        {"start_time": 58.0, "end_time": 65.0, "text": "Going back to that startup bankruptcy, I built another company out of a garage!", "speaker_id": "SPEAKER_00"},
        {"start_time": 65.5, "end_time": 72.0, "text": "That's why losing that house actually saved my life and taught me discipline.", "speaker_id": "SPEAKER_00"},
    ]
    pod_moments = moment_detector.detect(
        video_duration=80.0,
        segments=pod_segs,
        audio_events=[],
        visual_analysis={"visual_events": [], "face_tracks": []},
        scenes=[{"scene_index": 0, "start": 0.0, "end": 80.0}],
        mode="podcast",
        config={"min_duration": 10.0, "max_duration": 45.0, "min_viral_score": 30.0},
    )
    multi = [pm for pm in pod_moments if pm["speaker_info"].get("is_multi_part")]
    assert len(multi) >= 1
    arc = multi[0]
    assert len(arc["speaker_info"]["story_parts"]) >= 2
    assert arc["speaker_info"]["context_check"]["self_contained"] is True
    assert arc["speaker_info"]["story_parts"][0]["start_time"] < 20.0
    assert arc["speaker_info"]["story_parts"][-1]["start_time"] > 45.0


def test_api_import_clip_edit_and_render(sample_video_path: Path, tmp_path: Path):
    with TestClient(app) as client:
        # 1. Health
        h = client.get("/api/v1/health")
        assert h.status_code == 200
        assert h.json()["ffmpeg_available"] is True

        # 2. Import local video
        imp = client.post("/api/v1/videos/import", json={"paths": [str(sample_video_path)]})
        assert imp.status_code == 200
        imported = imp.json()["imported"]
        assert len(imported) == 1
        vid = imported[0]
        assert vid["width"] == 1280 and vid["height"] == 720
        assert vid["duration"] >= 5.5

        # 3. Video stream range request
        st = client.get(f"/api/v1/videos/{vid['id']}/stream", headers={"Range": "bytes=0-1023"})
        assert st.status_code == 206

        # 4. Import as direct clip (stage-agnostic entry)
        dc = client.post("/api/v1/clips/import-direct", json={"file_path": str(sample_video_path), "aspect_ratio": "9:16"})
        assert dc.status_code == 201
        clip = dc.json()

        # 5. Create editing project (title overlay disabled by default + captions endpoint works)
        ep_resp = client.post("/api/v1/editing-projects", json={"clip_id": clip["id"], "editing_style": "normal", "aspect_ratio": "9:16"})
        assert ep_resp.status_code == 201
        ep = ep_resp.json()
        assert ep["edit_configuration"]["title"]["enabled"] is False
        cap_resp = client.get(f"/api/v1/editing-projects/{ep['id']}/captions")
        assert cap_resp.status_code == 200 and "chunks" in cap_resp.json()

        # 6. Render real 9:16 output with comma/apostrophe filename characters (regression test for FFmpeg ass escaping)
        out_9x16 = tmp_path / "Oh, my 'God_9x16.mp4"
        render_editing_project(
            source_video_path=sample_video_path,
            source_width=1280,
            source_height=720,
            has_audio=True,
            clip_start=0.5,
            clip_end=3.5,
            edit_cfg=ep["edit_configuration"],
            transcript_segments=[{"start_time": 0.5, "end_time": 3.0, "text": "Test live caption overlay", "words": []}],
            face_tracks=[],
            output_path=out_9x16,
            resolution="720p",
        )
        assert out_9x16.is_file()
        probed = ffmpeg_service.probe_video(out_9x16)
        assert probed.width == 720 and probed.height == 1280
        assert probed.duration >= 2.5

        # 7. Dashboard stats reflect real records
        stats = client.get("/api/v1/dashboard/stats")
        assert stats.status_code == 200
        assert stats.json()["total_imported_videos"] >= 1
        assert stats.json()["total_generated_clips"] >= 1

        # 8. Multi-part non-contiguous clip merge + remapped editing preview + viral font override
        merged_resp = client.post(
            "/api/v1/clips/merge-moments",
            json={
                "video_id": vid["id"],
                "parts": [
                    {"start_time": 0.2, "end_time": 1.6},
                    {"start_time": 4.0, "end_time": 5.4},
                ],
                "name": "Mashup Hook Plus Finale",
                "aspect_ratio": "9:16",
                "variation_type": "fast_paced",
            },
        )
        assert merged_resp.status_code == 201
        m_clip = merged_resp.json()
        assert 2.3 <= m_clip["duration"] <= 3.3
        ep_m = client.post("/api/v1/editing-projects", json={"clip_id": m_clip["id"], "editing_style": "aggressive", "aspect_ratio": "9:16"}).json()
        ren_m = client.post(f"/api/v1/editing-projects/{ep_m['id']}/render")
        assert ren_m.status_code == 200

        ass_font = generate_ass_subtitles(
            [{"start_time": 0.0, "end_time": 2.0, "text": "Viral Font Check", "words": []}],
            0.0, 2.0, 1080, 1920, "9:16", "coolvetica_viral", {"font_family": "Coolvetica"}
        )
        assert "Style: Default,Coolvetica," in ass_font


def test_ae_visual_effects_and_multiplatform_url_validation(sample_video_path: Path, tmp_path: Path):
    from app.integrations.source_adapters import (
        _resolve_yt_dlp_format,
        parse_timestamp_seconds,
        resolve_yt_dlp_base_opts,
        validate_generic_url,
        validate_kick_url,
        validate_twitch_url,
    )

    assert validate_twitch_url("https://www.twitch.tv/videos/2198765432") == "2198765432"
    assert validate_twitch_url("https://clips.twitch.tv/FunClipsSlug") == "FunClipsSlug"
    assert validate_twitch_url("https://www.twitch.tv/streamer/clip/ClipSlug99") == "ClipSlug99"
    assert validate_kick_url("https://kick.com/streamer/videos/abcd-1234") == "abcd-1234"
    assert validate_kick_url("https://kick.com/streamer/clips/clip_xyz9") == "clip_xyz9"
    assert validate_generic_url("https://rumble.com/v5longpodcast-episode.html") is not None
    assert validate_generic_url("not-a-url") is None

    assert parse_timestamp_seconds("01:30:00") == 5400.0
    assert parse_timestamp_seconds("15:30") == 930.0
    assert parse_timestamp_seconds("42") == 42.0
    assert parse_timestamp_seconds("") is None

    ydl_opts = resolve_yt_dlp_base_opts()
    assert ydl_opts["http_chunk_size"] >= 10485760
    assert ydl_opts["concurrent_fragment_downloads"] >= 16

    fmt_best, fmt_sort = _resolve_yt_dlp_format("best")
    assert "bestvideo" in fmt_best and "res" in fmt_sort and "proto:https" in fmt_sort
    fmt_1080, _ = _resolve_yt_dlp_format("1080p")
    assert "height<=1080" in fmt_1080

    out_ae = tmp_path / "ae_effects_render.mp4"
    render_editing_project(
        source_video_path=sample_video_path,
        source_width=1280,
        source_height=720,
        has_audio=True,
        clip_start=0.0,
        clip_end=2.5,
        edit_cfg={
            "aspect_ratio": "9:16",
            "framing_mode": "smart_crop",
            "effects": {
                "ae_preset": "ae_teal_orange",
                "color_grade": "teal_orange",
                "clarity": 0.6,
                "glow": 0.35,
                "chromatic_aberration": 0.4,
                "film_grain": 0.25,
                "camera_motion": "slow_zoom_in",
                "letterbox": True,
                "hook_flash": True,
                "vignette": True,
            },
            "captions": {"enabled": False},
        },
        transcript_segments=[],
        face_tracks=[],
        output_path=out_ae,
        resolution="720p",
    )
    assert out_ae.is_file()
    probed = ffmpeg_service.probe_video(out_ae)
    assert probed.width == 720 and probed.height == 1280
    assert probed.duration >= 2.0


def test_project_history_storage_cleanup_and_delete(sample_video_path: Path, tmp_path: Path, monkeypatch):
    from fastapi.testclient import TestClient
    from app.core.config import settings
    from app.main import app

    monkeypatch.setattr(settings, "viralcut_storage_dir", str(tmp_path / "storage"))

    orphan_cache = settings.cache_dir / "render_old_123"
    orphan_cache.mkdir(parents=True, exist_ok=True)
    (orphan_cache / "tmp.ass").write_text("stale", encoding="utf-8")
    orphan_clip = settings.clips_dir / "orphan_clip.mp4"
    orphan_clip.write_bytes(b"0" * 1024 * 64)

    with TestClient(app) as client:
        p = client.post("/api/v1/projects", json={"name": "Fast Clean Project"}).json()
        imp = client.post("/api/v1/videos/import", json={"project_id": p["id"], "paths": [str(sample_video_path)]})
        assert imp.status_code == 200
        vid = imp.json()["imported"][0]

        clip_resp = client.post(
            "/api/v1/clips/merge-moments",
            json={
                "video_id": vid["id"],
                "parts": [{"start_time": 0.0, "end_time": 1.5}],
                "aspect_ratio": "9:16",
                "variation_type": "clean",
            },
        )
        assert clip_resp.status_code == 201
        clip = clip_resp.json()
        ep = client.post("/api/v1/editing-projects", json={"clip_id": clip["id"], "aspect_ratio": "9:16"}).json()

        # Storage summary + safe cleanup removes orphans but keeps active clip
        summary = client.get("/api/v1/projects/storage-summary").json()
        assert summary["total_mb"] >= 0.0
        cleaned = client.post("/api/v1/projects/cleanup-storage").json()
        assert cleaned["deleted_files"] >= 2
        assert not orphan_clip.exists()
        assert Path(clip["source_file"]).is_file()

        # Delete editing session endpoint works cleanly
        del_ep = client.delete(f"/api/v1/editing-projects/{ep['id']}")
        assert del_ep.status_code == 200
        assert client.get(f"/api/v1/editing-projects/{ep['id']}").status_code == 404

        # Delete video preserves external original file while removing its managed clip
        del_v = client.delete(f"/api/v1/videos/{vid['id']}")
        assert del_v.status_code == 200
        assert sample_video_path.is_file()
        assert not Path(clip["source_file"]).exists()


def test_podcast_conversation_qa_word_boundaries_and_quality_gate():
    segs = [
        {
            "start_time": 0.0,
            "end_time": 12.0,
            "speaker_id": "SPEAKER_00",
            "text": "Welcome back to the show, brought to you by our sponsor and hit that like button before we start.",
            "words": [{"word": "Welcome", "start": 0.4, "end": 0.8}, {"word": "start.", "start": 11.2, "end": 11.8}],
        },
        {
            "start_time": 20.0,
            "end_time": 25.0,
            "speaker_id": "SPEAKER_00",
            "text": "Why did you risk your last savings when everyone told you your startup was already bankrupt?",
            "words": [{"word": "Why", "start": 20.3, "end": 20.5}, {"word": "bankrupt?", "start": 24.4, "end": 24.9}],
        },
        {
            "start_time": 25.5,
            "end_time": 46.0,
            "speaker_id": "SPEAKER_01",
            "text": "Because honestly the hardest part wasn't losing money, it was realizing my family needed me not to give up.",
            "words": [{"word": "Because", "start": 25.6, "end": 26.0}, {"word": "up.", "start": 45.2, "end": 45.8}],
        },
        {
            "start_time": 46.5,
            "end_time": 66.0,
            "speaker_id": "SPEAKER_01",
            "text": "When I slept in that cold garage for six months, I cried every night, and that pain completely changed my life!",
            "words": [{"word": "When", "start": 46.6, "end": 46.9}, {"word": "life!", "start": 65.1, "end": 65.7}],
        },
        {
            "start_time": 66.2,
            "end_time": 68.4,
            "speaker_id": "SPEAKER_00",
            "text": "Wait really? No way!",
            "words": [{"word": "Wait", "start": 66.3, "end": 66.6}, {"word": "way!", "start": 67.9, "end": 68.3}],
        },
        {
            "start_time": 120.0,
            "end_time": 133.0,
            "speaker_id": "SPEAKER_00",
            "text": "Unpopular opinion: fancy watches and expensive degrees are honestly an overrated scam compared to real sales skills!",
            "words": [{"word": "Unpopular", "start": 120.2, "end": 120.8}, {"word": "skills!", "start": 132.2, "end": 132.8}],
        },
        {
            "start_time": 133.4,
            "end_time": 144.0,
            "speaker_id": "SPEAKER_01",
            "text": "Haha wait people are going to argue with you in the comments all day for that truth!",
            "words": [{"word": "Haha", "start": 133.5, "end": 133.8}, {"word": "truth!", "start": 143.3, "end": 143.9}],
        },
        {
            "start_time": 144.6,
            "end_time": 175.0,
            "speaker_id": "SPEAKER_00",
            "text": "Let us check our studio microphone levels and weather forecast before the next segment.",
            "words": [{"word": "Let", "start": 144.7, "end": 144.9}, {"word": "segment.", "start": 174.1, "end": 174.8}],
        },
    ]
    moments = moment_detector.detect(
        video_duration=190.0,
        segments=segs,
        audio_events=[{"type": "laughter_burst", "start": 68.2, "end": 69.1, "confidence": 0.9}],
        visual_analysis={"visual_events": [], "face_tracks": []},
        scenes=[{"scene_index": 0, "start": 0.0, "end": 190.0}],
        mode="podcast",
        config={"min_duration": 20.0, "max_duration": 90.0, "min_viral_score": 40.0},
    )
    assert len(moments) >= 2
    assert all(m["duration"] <= 90.5 for m in moments)
    assert any(20.0 <= m["duration"] <= 38.0 for m in moments), f"Expected a short 20-38s clip, got {[m['duration'] for m in moments]}"
    story_clip = next((m for m in moments if "why did you risk" in m["transcript"].lower()), None)
    assert story_clip is not None
    # Boring sponsor intro at 0..12s must not be selected; Q&A setup question must be pulled in
    assert story_clip["start_time"] >= 19.5
    assert "changed my life" in story_clip["transcript"].lower()
    assert story_clip["end_time"] >= 65.8
    assert story_clip["speaker_info"]["context_check"]["starts_dangling"] is False
    assert story_clip["speaker_info"]["context_check"]["ends_dangling"] is False
    arc = story_clip["speaker_info"]["narrative_arc"]
    assert arc["hook"] and arc["setup"] and arc["payoff"] and arc["ending"]
