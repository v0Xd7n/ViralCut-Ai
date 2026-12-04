from __future__ import annotations

import contextvars
import os
import re
import shutil
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import urlparse

import httpx
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.logging import logger
from app.core.security import decrypt_secret, encrypt_secret, sanitize_filename
from app.core.ws_manager import ws_manager
from app.models.db_models import AppSetting, Video
from app.services.video_service import get_or_default_project, import_local_videos


def _get_setting_secret(db: Session, key: str, env_fallback: str = "") -> str:
    row = db.query(AppSetting).filter(AppSetting.key == key).first()
    if row and row.value.get("encrypted"):
        val = decrypt_secret(row.value["encrypted"])
        if val:
            return val
    return env_fallback


def resolve_yt_dlp_base_opts() -> Dict[str, Any]:
    """Build yt-dlp base options with FFmpeg path, concurrency, and Node.js EJS runtime for reliable downloads."""
    opts: Dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "remote_components": ["ejs:github"],
        "concurrent_fragment_downloads": 16,
        "http_chunk_size": 10485760,
        "buffersize": 65536,
        "retries": 6,
        "fragment_retries": 6,
        "socket_timeout": 30,
        "http_headers": {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
            )
        },
    }
    ffmpeg_bin = settings.resolve_ffmpeg()
    if ffmpeg_bin:
        opts["ffmpeg_location"] = str(Path(ffmpeg_bin).parent)
    node_bin = shutil.which("node")
    if not node_bin and os.name == "nt":
        for cand in (r"C:\Program Files\nodejs\node.exe", r"C:\Program Files (x86)\nodejs\node.exe"):
            if Path(cand).is_file():
                node_bin = cand
                break
    if node_bin:
        opts["js_runtimes"] = {"node": {"path": node_bin}}
    return opts


def _resolve_yt_dlp_format(quality: str = "best") -> Tuple[str, List[str]]:
    q = (quality or "best").strip().lower()
    cap_map = {"4k": 2160, "2160p": 2160, "1440p": 1440, "1080p": 1080, "720p": 720}
    max_h = cap_map.get(q)
    if max_h:
        fmt = (
            f"bestvideo[height<={max_h}]+bestaudio/"
            f"best[height<={max_h}]/bestvideo+bestaudio/best"
        )
    else:
        fmt = "bestvideo+bestaudio/best[ext=mp4]/best"
    return fmt, ["res", "fps", "proto:https", "ext:mp4:m4a", "vcodec:h264", "acodec:m4a"]


def parse_timestamp_seconds(val: Any) -> Optional[float]:
    """Parse 'HH:MM:SS', 'MM:SS', or numeric seconds string into float seconds."""
    if val is None or val == "":
        return None
    if isinstance(val, (int, float)):
        return max(0.0, float(val))
    s = str(val).strip()
    if not s:
        return None
    if ":" not in s:
        try:
            return max(0.0, float(s))
        except ValueError:
            return None
    parts = s.split(":")
    try:
        nums = [float(p) for p in parts]
    except ValueError:
        return None
    if len(nums) == 2:
        return max(0.0, nums[0] * 60.0 + nums[1])
    if len(nums) == 3:
        return max(0.0, nums[0] * 3600.0 + nums[1] * 60.0 + nums[2])
    return None


_IMPORT_JOB_HOOK: contextvars.ContextVar[Optional[Tuple[Callable[[Dict[str, Any]], None], Callable[[], bool]]]] = (
    contextvars.ContextVar("_IMPORT_JOB_HOOK", default=None)
)


def _download_with_yt_dlp(
    db: Session,
    project_id: Optional[str],
    url: str,
    source_type: str,
    subfolder: str,
    source_id_hint: str,
    quality: str = "best",
    start_sec: Optional[float] = None,
    end_sec: Optional[float] = None,
) -> Dict[str, Any]:
    """Download any YouTube, Twitch, Kick, or generic long-form URL in high quality and import locally."""
    import yt_dlp  # type: ignore
    from yt_dlp.utils import download_range_func  # type: ignore

    proj = get_or_default_project(db, project_id)
    out_dir = settings.projects_dir / proj.id / subfolder
    out_dir.mkdir(parents=True, exist_ok=True)
    safe_id = sanitize_filename(source_id_hint or uuid.uuid4().hex[:10])[:32]
    out_tmpl = str(out_dir / f"%(title).80s_{safe_id}.%(ext)s")
    fmt, fmt_sort = _resolve_yt_dlp_format(quality)

    last_emit = 0.0
    max_pct = 2.0

    def _emit(pct: float, stage: str, detail: str = "", status: str = "downloading"):
        nonlocal last_emit, max_pct
        now = time.monotonic()
        if status == "downloading" and pct < 95.0 and now - last_emit < 0.15:
            return
        last_emit = now
        if status in ("downloading", "merging"):
            max_pct = max(max_pct, min(99.0, pct))
            out_pct = max_pct
        else:
            out_pct = pct
        payload = {
            "status": status,
            "percent": round(out_pct, 1),
            "stage": stage,
            "detail": detail,
            "source": source_type,
        }
        hook = _IMPORT_JOB_HOOK.get()
        if hook:
            try:
                hook[0](payload)
            except Exception:
                pass
        ws_manager.broadcast_threadsafe("import_progress", payload)

    def _progress_hook(d: Dict[str, Any]):
        hook = _IMPORT_JOB_HOOK.get()
        if hook and hook[1]():
            raise yt_dlp.utils.DownloadCancelled("Download cancelled by user")
        st = d.get("status")
        info_d = d.get("info_dict") or {}
        has_v = info_d.get("vcodec") not in (None, "none")
        has_a = info_d.get("acodec") not in (None, "none")
        if has_v and not has_a:
            lo, hi, label = 4.0, 82.0, "Downloading video track"
        elif has_a and not has_v:
            lo, hi, label = 82.0, 94.0, "Downloading audio track"
        else:
            lo, hi, label = 4.0, 94.0, f"Downloading from {source_type.upper()}"

        if st == "downloading":
            downloaded_b = float(d.get("downloaded_bytes") or 0.0)
            total_b = float(d.get("total_bytes") or d.get("total_bytes_estimate") or 0.0)
            frag_i = d.get("fragment_index")
            frag_n = d.get("fragment_count")
            if total_b > 0:
                frac = max(0.0, min(1.0, downloaded_b / total_b))
            elif frag_n and frag_i:
                frac = max(0.0, min(1.0, float(frag_i) / float(frag_n)))
            else:
                frac = 0.25

            pct = lo + frac * (hi - lo)
            parts: List[str] = []
            if total_b > 0:
                parts.append(f"{downloaded_b / 1048576:.1f} / {total_b / 1048576:.1f} MB")
            elif frag_n and frag_i:
                parts.append(f"Part {frag_i}/{frag_n}")
            elif downloaded_b > 0:
                parts.append(f"{downloaded_b / 1048576:.1f} MB")
            spd = d.get("speed")
            if spd:
                parts.append(f"{float(spd) / 1048576:.1f} MB/s")
            eta = d.get("eta")
            if eta is not None:
                parts.append(f"ETA {int(eta)}s")
            _emit(pct, f"{label}...", " • ".join(parts), "downloading")
        elif st == "finished":
            _emit(hi, "Download stream finished, preparing merge...", "", "downloading")

    def _post_hook(d: Dict[str, Any]):
        if d.get("status") == "started":
            _emit(95.0, "Merging high-quality MP4 with FFmpeg...", "", "merging")

    _emit(2.0, f"Resolving {source_type.upper()} stream metadata...", url, "downloading")

    ydl_opts = {
        **resolve_yt_dlp_base_opts(),
        "outtmpl": out_tmpl,
        "format": fmt,
        "format_sort": fmt_sort,
        "merge_output_format": "mp4",
        "progress_hooks": [_progress_hook],
        "postprocessor_hooks": [_post_hook],
    }
    if start_sec is not None or end_sec is not None:
        s_t = max(0.0, float(start_sec or 0.0))
        e_t = float(end_sec) if end_sec is not None and float(end_sec) > s_t else float("inf")
        ydl_opts["download_ranges"] = download_range_func(None, [(s_t, e_t)])
        ydl_opts["force_keyframes_at_cuts"] = False

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)
            candidates: List[Path] = []
            for rd in (info.get("requested_downloads") or []):
                fp = rd.get("filepath")
                if fp:
                    candidates.append(Path(fp))
            prep = Path(ydl.prepare_filename(info))
            candidates.extend([prep, prep.with_suffix(".mp4"), prep.with_suffix(".mkv"), prep.with_suffix(".webm")])
            downloaded = next((p for p in candidates if p.is_file() and p.stat().st_size > 0), None)
            if not downloaded:
                globbed = sorted(out_dir.glob(f"*{safe_id}*"), key=lambda p: p.stat().st_mtime, reverse=True)
                downloaded = next((p for p in globbed if p.is_file() and p.stat().st_size > 0), None)

            if not downloaded:
                raise RuntimeError("yt-dlp completed but merged output video file was not found on disk.")

            _emit(98.0, "Probing video & generating thumbnail...", downloaded.name, "merging")
            imported, errs = import_local_videos(db, [str(downloaded)], proj.id, emit_progress=False)
            if not imported:
                err_msg = errs[0]["error"] if errs else "Failed probing downloaded video"
                raise RuntimeError(err_msg)

            v = imported[0]
            v.source_type = source_type
            v.source_reference = url
            q_label = quality.upper() if quality and quality != "best" else "Best Available"
            v.source_notes = f"Downloaded from {source_type.upper()} ({q_label} • {v.width}x{v.height}) via yt-dlp"
            db.commit()
            db.refresh(v)
            _emit(100.0, "Import complete!", v.filename, "completed")
            return {"video": v, "notes": v.source_notes}
    except Exception as exc:
        ws_manager.broadcast_threadsafe(
            "import_progress",
            {
                "status": "failed",
                "percent": 0.0,
                "stage": "Download failed",
                "detail": str(exc)[:180],
                "source": source_type,
            },
        )
        raise


def validate_youtube_url(url: str) -> Optional[str]:
    patterns = [
        r"(?:v=|youtu\.be/|shorts/|live/|embed/)([A-Za-z0-9_-]{11})",
        r"youtube\.com/clip/([A-Za-z0-9_-]+)",
    ]
    for pat in patterns:
        m = re.search(pat, url)
        if m:
            return m.group(1)
    return None


def validate_twitch_url(url: str) -> Optional[str]:
    patterns = [
        r"twitch\.tv/videos/(\d+)",
        r"clips\.twitch\.tv/([A-Za-z0-9_-]+)",
        r"twitch\.tv/[^/]+/clip/([A-Za-z0-9_-]+)",
    ]
    for pat in patterns:
        m = re.search(pat, url)
        if m:
            return m.group(1)
    return None


def validate_kick_url(url: str) -> Optional[str]:
    patterns = [
        r"kick\.com/[^/]+/videos/([A-Za-z0-9_-]+)",
        r"kick\.com/video/([A-Za-z0-9_-]+)",
        r"kick\.com/[^/]+/clips/([A-Za-z0-9_-]+)",
        r"kick\.com/[^/?]+.*[?&]clip=([A-Za-z0-9_-]+)",
    ]
    for pat in patterns:
        m = re.search(pat, url)
        if m:
            return m.group(1)
    return None


def validate_generic_url(url: str) -> Optional[str]:
    try:
        parsed = urlparse(url.strip())
    except Exception:
        return None
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return None
    tail = parsed.path.strip("/").split("/")[-1] if parsed.path.strip("/") else parsed.netloc
    return sanitize_filename(f"{parsed.netloc}_{tail}")[:40]


def import_youtube_source(
    db: Session,
    project_id: Optional[str],
    url: str,
    download_permitted: bool = False,
    quality: str = "best",
    start_sec: Optional[float] = None,
    end_sec: Optional[float] = None,
) -> Dict[str, Any]:
    video_id_ext = validate_youtube_url(url)
    if not video_id_ext:
        raise ValueError("Invalid YouTube URL. Expected a watch, youtu.be, shorts, live, or clip URL.")

    proj = get_or_default_project(db, project_id)
    is_clip_url = "/clip/" in url
    # Fetch public oEmbed metadata first (clip URLs may not expose oEmbed, let yt-dlp resolve those)
    meta: Dict[str, Any] = {}
    try:
        r = httpx.get(
            "https://www.youtube.com/oembed",
            params={"url": url, "format": "json"},
            timeout=10.0,
        )
        if r.status_code == 200:
            meta = r.json()
        elif r.status_code in (401, 403, 404) and not is_clip_url:
            raise ValueError(
                f"YouTube video unavailable, private, or embedding restricted (HTTP {r.status_code})."
            )
    except httpx.HTTPError as exc:
        if not download_permitted:
            raise ValueError(f"Could not reach YouTube metadata endpoint: {exc}")

    title = meta.get("title") or f"YouTube_{video_id_ext}"
    thumb_url = meta.get("thumbnail_url") or ""
    thumb_path = ""
    if thumb_url:
        try:
            t_resp = httpx.get(thumb_url, timeout=10.0)
            if t_resp.status_code == 200:
                tp = settings.thumbnails_dir / f"yt_{video_id_ext}.jpg"
                tp.write_bytes(t_resp.content)
                thumb_path = str(tp)
        except Exception:
            pass

    if download_permitted:
        try:
            return _download_with_yt_dlp(
                db=db,
                project_id=proj.id,
                url=url,
                source_type="youtube",
                subfolder="youtube",
                source_id_hint=video_id_ext,
                quality=quality,
                start_sec=start_sec,
                end_sec=end_sec,
            )
        except Exception as exc:
            msg = str(exc)
            logger.warning("YouTube download failed for %s: %s", url, msg)
            raise ValueError(f"YouTube download failed: {msg[:260]}")

    local_file_path = ""
    notes = "YouTube metadata imported via oEmbed. Enable download or attach a local file for rendering."
    status = "metadata_only"

    video = Video(
        id=str(uuid.uuid4()),
        project_id=proj.id,
        filename=f"{sanitize_filename(title)}.mp4",
        source_type="youtube",
        source_reference=url,
        file_path=local_file_path,
        thumbnail_path=thumb_path,
        processing_status=status,
        source_notes=notes,
    )
    db.add(video)
    db.commit()
    db.refresh(video)
    return {"video": video, "notes": notes}


def import_twitch_source(
    db: Session,
    project_id: Optional[str],
    url: str,
    download_permitted: bool = False,
    quality: str = "best",
    start_sec: Optional[float] = None,
    end_sec: Optional[float] = None,
) -> Dict[str, Any]:
    vod_id = validate_twitch_url(url)
    if not vod_id:
        raise ValueError("Invalid Twitch URL. Expected https://www.twitch.tv/videos/<id> or a Twitch clip URL.")

    if download_permitted:
        try:
            return _download_with_yt_dlp(
                db=db,
                project_id=project_id,
                url=url,
                source_type="twitch",
                subfolder="twitch",
                source_id_hint=vod_id,
                quality=quality,
                start_sec=start_sec,
                end_sec=end_sec,
            )
        except Exception as exc:
            msg = str(exc)
            logger.warning("Twitch download failed for %s: %s", url, msg)
            raise ValueError(f"Twitch download failed: {msg[:260]}")

    client_id = _get_setting_secret(db, "twitch_client_id", settings.twitch_client_id)
    client_secret = _get_setting_secret(db, "twitch_client_secret", settings.twitch_client_secret)
    if not client_id or not client_secret:
        raise ValueError(
            "Twitch API credentials are not configured. Add Twitch Client ID & Secret in Settings to use official Twitch VOD metadata."
        )

    proj = get_or_default_project(db, project_id)
    # App access token via official OAuth client credentials or user token if stored
    user_token = _get_setting_secret(db, "twitch_oauth_token", "")
    if not user_token:
        tok_resp = httpx.post(
            "https://id.twitch.tv/oauth2/token",
            params={
                "client_id": client_id,
                "client_secret": client_secret,
                "grant_type": "client_credentials",
            },
            timeout=10.0,
        )
        if tok_resp.status_code != 200:
            raise ValueError(f"Twitch OAuth authentication failed ({tok_resp.status_code}).")
        user_token = tok_resp.json().get("access_token", "")

    vod_resp = httpx.get(
        "https://api.twitch.tv/helix/videos",
        params={"id": vod_id},
        headers={"Client-ID": client_id, "Authorization": f"Bearer {user_token}"},
        timeout=10.0,
    )
    if vod_resp.status_code != 200:
        raise ValueError(f"Twitch Helix API error ({vod_resp.status_code}).")
    items = vod_resp.json().get("data", [])
    if not items:
        raise ValueError(f"Twitch VOD {vod_id} not found, deleted, or subscriber-restricted.")

    vod = items[0]
    title = vod.get("title") or f"Twitch_VOD_{vod_id}"
    thumb_url = str(vod.get("thumbnail_url") or "").replace("%{width}", "480").replace("%{height}", "270")
    thumb_path = ""
    if thumb_url:
        try:
            tr = httpx.get(thumb_url, timeout=10.0)
            if tr.status_code == 200:
                tp = settings.thumbnails_dir / f"twitch_{vod_id}.jpg"
                tp.write_bytes(tr.content)
                thumb_path = str(tp)
        except Exception:
            pass

    video = Video(
        id=str(uuid.uuid4()),
        project_id=proj.id,
        filename=f"{sanitize_filename(title)}.mp4",
        source_type="twitch",
        source_reference=url,
        file_path="",
        thumbnail_path=thumb_path,
        processing_status="metadata_only",
        source_notes="Official Twitch Helix VOD metadata imported. Link downloaded/authorized VOD file for local rendering.",
    )
    db.add(video)
    db.commit()
    db.refresh(video)
    return {"video": video, "notes": video.source_notes}


def import_kick_source(
    db: Session,
    project_id: Optional[str],
    url: str,
    download_permitted: bool = False,
    quality: str = "best",
    start_sec: Optional[float] = None,
    end_sec: Optional[float] = None,
) -> Dict[str, Any]:
    kick_id = validate_kick_url(url)
    if not kick_id:
        raise ValueError("Invalid Kick video URL. Expected https://kick.com/<channel>/videos/<id> or clip URL.")

    if download_permitted:
        try:
            return _download_with_yt_dlp(
                db=db,
                project_id=project_id,
                url=url,
                source_type="kick",
                subfolder="kick",
                source_id_hint=kick_id,
                quality=quality,
                start_sec=start_sec,
                end_sec=end_sec,
            )
        except Exception as exc:
            msg = str(exc)
            logger.warning("Kick download failed for %s: %s", url, msg)
            raise ValueError(f"Kick download failed: {msg[:260]}")

    proj = get_or_default_project(db, project_id)
    # Kick does not expose a universally open unauthenticated VOD download API; handle cleanly
    parsed = urlparse(url)
    channel = parsed.path.strip("/").split("/")[0] if parsed.path else "kick_creator"
    notes = (
        "Kick VOD reference saved. Note: Not all Kick VODs are accessible via public API due to platform protections; "
        "export or download your authorized VOD from your Kick creator dashboard and attach it locally if direct fetch is unavailable."
    )
    video = Video(
        id=str(uuid.uuid4()),
        project_id=proj.id,
        filename=f"Kick_{sanitize_filename(channel)}_{sanitize_filename(kick_id)}.mp4",
        source_type="kick",
        source_reference=url,
        file_path="",
        thumbnail_path="",
        processing_status="metadata_only",
        source_notes=notes,
    )
    db.add(video)
    db.commit()
    db.refresh(video)
    return {"video": video, "notes": notes}


def import_generic_url_source(
    db: Session,
    project_id: Optional[str],
    url: str,
    download_permitted: bool = True,
    quality: str = "best",
    start_sec: Optional[float] = None,
    end_sec: Optional[float] = None,
) -> Dict[str, Any]:
    """Download any long-form video URL (Vimeo, Rumble, X, Facebook, Bilibili, direct MP4/HLS, etc.) via yt-dlp."""
    hint = validate_generic_url(url)
    if not hint:
        raise ValueError("Invalid video URL. Expected an https:// or http:// link.")

    detected_type = "web"
    if validate_youtube_url(url):
        detected_type = "youtube"
    elif validate_twitch_url(url):
        detected_type = "twitch"
    elif validate_kick_url(url):
        detected_type = "kick"

    if not download_permitted:
        proj = get_or_default_project(db, project_id)
        notes = "Web video URL reference saved. Enable download to fetch the full high-quality video."
        video = Video(
            id=str(uuid.uuid4()),
            project_id=proj.id,
            filename=f"{hint}.mp4",
            source_type=detected_type,
            source_reference=url,
            file_path="",
            thumbnail_path="",
            processing_status="metadata_only",
            source_notes=notes,
        )
        db.add(video)
        db.commit()
        db.refresh(video)
        return {"video": video, "notes": notes}

    try:
        return _download_with_yt_dlp(
            db=db,
            project_id=project_id,
            url=url,
            source_type=detected_type,
            subfolder="web_downloads",
            source_id_hint=hint,
            quality=quality,
            start_sec=start_sec,
            end_sec=end_sec,
        )
    except Exception as exc:
        msg = str(exc)
        logger.warning("URL download failed for %s: %s", url, msg)
        raise ValueError(f"Video download failed: {msg[:260]}")


def get_integrations_status(db: Session) -> Dict[str, Any]:
    gd_token = _get_setting_secret(db, "google_drive_access_token", "")
    gd_client = _get_setting_secret(db, "google_drive_client_id", settings.google_drive_client_id)
    tw_client = _get_setting_secret(db, "twitch_client_id", settings.twitch_client_id)
    yt_key = _get_setting_secret(db, "youtube_api_key", settings.youtube_api_key)
    return {
        "youtube": {"configured": True, "api_key_set": bool(yt_key), "oembed_available": True},
        "twitch": {"configured": bool(tw_client), "oauth_connected": bool(_get_setting_secret(db, "twitch_oauth_token", ""))},
        "kick": {"configured": True, "compatibility_note": "Public metadata/reference only where permitted; restricted VODs require local creator export."},
        "google_drive": {"configured": bool(gd_client), "connected": bool(gd_token), "scope": "https://www.googleapis.com/auth/drive.readonly"},
    }
