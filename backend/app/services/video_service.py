from __future__ import annotations

import os
import struct
import subprocess
import uuid
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.logging import logger
from app.core.security import sanitize_filename, validate_safe_path
from app.core.ws_manager import ws_manager
from app.models.db_models import Project, Video
from app.video.ffmpeg_service import SUPPORTED_VIDEO_EXTENSIONS, ffmpeg_service


def get_or_default_project(db: Session, project_id: Optional[str]) -> Project:
    if project_id:
        proj = db.query(Project).filter(Project.id == project_id).first()
        if not proj:
            raise ValueError(f"Project not found: {project_id}")
        return proj
    proj = db.query(Project).order_by(Project.updated_at.desc()).first()
    if proj:
        return proj
    proj = Project(name="Default Studio Workspace", description="Auto-created workspace")
    db.add(proj)
    db.commit()
    db.refresh(proj)
    return proj


def expand_import_paths(paths: List[str]) -> List[Path]:
    """Expand files and folders into a deduplicated list of supported media paths."""
    discovered: List[Path] = []
    seen: set[str] = set()
    for raw in paths:
        p = validate_safe_path(raw, must_exist=True)
        if p.is_dir():
            for child in sorted(p.rglob("*")):
                if child.is_file() and child.suffix.lower() in SUPPORTED_VIDEO_EXTENSIONS:
                    key = str(child.resolve()).lower()
                    if key not in seen:
                        seen.add(key)
                        discovered.append(child.resolve())
        elif p.is_file():
            if p.suffix.lower() not in SUPPORTED_VIDEO_EXTENSIONS:
                logger.warning("Attempting probe of uncommon extension: %s", p.suffix)
            key = str(p.resolve()).lower()
            if key not in seen:
                seen.add(key)
                discovered.append(p.resolve())
    return discovered


def import_local_videos(
    db: Session,
    paths: List[str],
    project_id: Optional[str] = None,
    emit_progress: bool = True,
) -> Tuple[List[Video], List[Dict[str, str]]]:
    """Probe metadata, generate thumbnails, and persist unified Video records."""
    project = get_or_default_project(db, project_id)
    media_files = expand_import_paths(paths)
    imported: List[Video] = []
    errors: List[Dict[str, str]] = []
    total = max(1, len(media_files))

    for idx, media_path in enumerate(media_files, start=1):
        if emit_progress:
            pct = round(((idx - 1) / total) * 100.0, 1)
            ws_manager.broadcast_threadsafe(
                "import_progress",
                {
                    "status": "importing",
                    "percent": pct,
                    "stage": f"Importing video {idx}/{total}...",
                    "detail": media_path.name,
                    "source": "local",
                },
            )
        try:
            meta = ffmpeg_service.probe_video(media_path)
            vid_id = str(uuid.uuid4())
            thumb_name = f"{vid_id}_{sanitize_filename(media_path.stem)}.jpg"
            thumb_path = settings.thumbnails_dir / thumb_name
            seek_ts = min(5.0, max(0.5, meta.duration * 0.05))
            if meta.duration > 0 and seek_ts >= meta.duration:
                seek_ts = 0.0
            try:
                ffmpeg_service.generate_thumbnail(media_path, thumb_path, timestamp=seek_ts)
                thumb_str = str(thumb_path)
            except Exception as thumb_err:
                logger.warning("Thumbnail generation failed for %s: %s", media_path.name, thumb_err)
                thumb_str = ""

            video = Video(
                id=vid_id,
                project_id=project.id,
                filename=media_path.name,
                source_type="local",
                source_reference=str(media_path),
                file_path=str(media_path),
                duration=meta.duration,
                width=meta.width,
                height=meta.height,
                fps=meta.fps,
                codec=meta.video_codec,
                audio_codec=meta.audio_codec,
                has_audio=meta.has_audio,
                file_size=meta.file_size,
                thumbnail_path=thumb_str,
                processing_status="imported",
                source_notes="Local media file (source preserved read-only)",
            )
            db.add(video)
            db.commit()
            db.refresh(video)
            imported.append(video)
        except Exception as exc:
            logger.error("Failed importing %s: %s", media_path, exc)
            errors.append({"path": str(media_path), "error": str(exc)})

    if emit_progress and media_files:
        ws_manager.broadcast_threadsafe(
            "import_progress",
            {
                "status": "completed",
                "percent": 100.0,
                "stage": f"Imported {len(imported)} video(s)",
                "detail": imported[-1].filename if imported else "",
                "source": "local",
            },
        )

    return imported, errors


def compute_audio_waveform(file_path: Path, bins: int = 240) -> List[float]:
    """Extract normalized peak amplitude bins (0..1) via FFmpeg raw PCM output."""
    if not file_path.is_file() or not ffmpeg_service.is_available():
        return [0.0] * bins
    cmd = [
        ffmpeg_service.ffmpeg,
        "-i", str(file_path),
        "-vn",
        "-ac", "1",
        "-ar", "4000",
        "-f", "s16le",
        "-",
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=45)
        raw = proc.stdout
        if not raw or len(raw) < 4:
            return [0.0] * bins
        total_samples = len(raw) // 2
        samples = struct.unpack(f"<{total_samples}h", raw[: total_samples * 2])
        step = max(1, total_samples // bins)
        peaks: List[float] = []
        for i in range(bins):
            chunk = samples[i * step : (i + 1) * step]
            if not chunk:
                peaks.append(0.0)
            else:
                peak = max(abs(s) for s in chunk) / 32768.0
                peaks.append(round(min(1.0, peak), 4))
        return peaks
    except Exception as exc:
        logger.warning("Waveform extraction failed for %s: %s", file_path.name, exc)
        return [0.0] * bins
