from __future__ import annotations

import mimetypes
import shutil
import uuid
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import sanitize_filename, validate_safe_path
from app.database.session import get_db
from app.models.db_models import Clip, DetectedMoment, Video
from app.schemas.common import VideoImportRequest, VideoOut
from app.services.video_service import (
    compute_audio_waveform,
    get_or_default_project,
    import_local_videos,
)

router = APIRouter(prefix="/videos", tags=["videos"])


def _serialize_video(db: Session, v: Video) -> VideoOut:
    m_count = (
        db.query(func.count(DetectedMoment.id))
        .filter(DetectedMoment.video_id == v.id, DetectedMoment.is_rejected == False)  # noqa: E712
        .scalar()
        or 0
    )
    c_count = db.query(func.count(Clip.id)).filter(Clip.video_id == v.id).scalar() or 0
    return VideoOut(
        id=v.id,
        project_id=v.project_id,
        filename=v.filename,
        source_type=v.source_type,
        source_reference=v.source_reference,
        file_path=v.file_path,
        duration=v.duration,
        width=v.width,
        height=v.height,
        fps=v.fps,
        codec=v.codec,
        audio_codec=v.audio_codec,
        has_audio=v.has_audio,
        file_size=v.file_size,
        thumbnail_path=v.thumbnail_path,
        processing_status=v.processing_status,
        source_notes=v.source_notes,
        created_at=v.created_at,
        moments_count=m_count,
        clips_count=c_count,
    )


def stream_file_range(file_path: Path, request: Request):
    """Serve video with HTTP 206 Byte-Range support for seeking in Electron/HTML5 video."""
    if not file_path.is_file():
        raise HTTPException(status_code=404, detail="Media file not found on disk")
    file_size = file_path.stat().st_size
    content_type, _ = mimetypes.guess_type(str(file_path))
    content_type = content_type or "video/mp4"

    range_header = request.headers.get("range")
    if not range_header:
        return FileResponse(path=str(file_path), media_type=content_type)

    try:
        units, _, range_spec = range_header.partition("=")
        if units.strip().lower() != "bytes":
            raise ValueError("Unsupported range unit")
        start_str, _, end_str = range_spec.partition("-")
        start = int(start_str) if start_str else 0
        end = int(end_str) if end_str else file_size - 1
        end = min(end, file_size - 1)
        if start < 0 or start > end or start >= file_size:
            raise HTTPException(status_code=416, detail="Requested Range Not Satisfiable")
    except ValueError:
        raise HTTPException(status_code=400, detail="Malformed Range header")

    chunk_len = end - start + 1

    def _iter_file(chunk_size: int = 1024 * 512):
        with open(file_path, "rb") as f:
            f.seek(start)
            remaining = chunk_len
            while remaining > 0:
                data = f.read(min(chunk_size, remaining))
                if not data:
                    break
                remaining -= len(data)
                yield data

    headers = {
        "Content-Range": f"bytes {start}-{end}/{file_size}",
        "Accept-Ranges": "bytes",
        "Content-Length": str(chunk_len),
    }
    return StreamingResponse(_iter_file(), status_code=206, headers=headers, media_type=content_type)


@router.post("/import")
def import_videos(payload: VideoImportRequest, db: Session = Depends(get_db)):
    try:
        imported, errors = import_local_videos(db, payload.paths, payload.project_id)
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if not imported and errors:
        raise HTTPException(status_code=400, detail=errors[0]["error"])
    return {
        "imported": [_serialize_video(db, v) for v in imported],
        "errors": errors,
    }


@router.post("/import/upload")
def upload_videos(
    files: List[UploadFile] = File(...),
    project_id: Optional[str] = Form(default=None),
    db: Session = Depends(get_db),
):
    """Accept browser drag-and-drop uploads into managed storage and import them."""
    proj = get_or_default_project(db, project_id)
    upload_dir = settings.projects_dir / proj.id / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)
    saved_paths: List[str] = []
    for f in files:
        safe_name = f"{uuid.uuid4().hex[:8]}_{sanitize_filename(f.filename or 'video.mp4')}"
        dest = upload_dir / safe_name
        with open(dest, "wb") as out:
            shutil.copyfileobj(f.file, out)
        saved_paths.append(str(dest))
    imported, errors = import_local_videos(db, saved_paths, proj.id)
    return {
        "imported": [_serialize_video(db, v) for v in imported],
        "errors": errors,
    }


@router.get("", response_model=List[VideoOut])
def list_videos(
    project_id: Optional[str] = None,
    source_type: Optional[str] = None,
    status: Optional[str] = None,
    min_duration: Optional[float] = None,
    max_duration: Optional[float] = None,
    search: Optional[str] = None,
    sort: str = "date_desc",
    db: Session = Depends(get_db),
):
    q = db.query(Video)
    if project_id:
        q = q.filter(Video.project_id == project_id)
    if source_type:
        q = q.filter(Video.source_type == source_type)
    if status:
        q = q.filter(Video.processing_status == status)
    if min_duration is not None:
        q = q.filter(Video.duration >= min_duration)
    if max_duration is not None:
        q = q.filter(Video.duration <= max_duration)
    if search:
        q = q.filter(Video.filename.ilike(f"%{search.strip()}%"))

    if sort == "date_asc":
        q = q.order_by(Video.created_at.asc())
    elif sort == "duration_desc":
        q = q.order_by(Video.duration.desc())
    elif sort == "name_asc":
        q = q.order_by(Video.filename.asc())
    else:
        q = q.order_by(Video.created_at.desc())

    videos = q.all()
    return [_serialize_video(db, v) for v in videos]


@router.get("/{video_id}", response_model=VideoOut)
def get_video(video_id: str, db: Session = Depends(get_db)):
    v = db.query(Video).filter(Video.id == video_id).first()
    if not v:
        raise HTTPException(status_code=404, detail="Video not found")
    return _serialize_video(db, v)


@router.delete("/{video_id}")
def delete_video(video_id: str, db: Session = Depends(get_db)):
    """Remove video and its managed copies/clips/thumbnails from library; keep external user files untouched."""
    v = db.query(Video).filter(Video.id == video_id).first()
    if not v:
        raise HTTPException(status_code=404, detail="Video not found")

    managed_files: List[Path] = []
    for cp in db.query(Clip).filter(Clip.video_id == video_id).all():
        if cp.source_file:
            managed_files.append(Path(cp.source_file))
        if cp.thumbnail_path:
            managed_files.append(Path(cp.thumbnail_path))
    if v.thumbnail_path:
        managed_files.append(Path(v.thumbnail_path))
    src_copy = Path(v.file_path) if v.file_path else None

    db.delete(v)
    db.commit()

    def _safe_rm(p: Path, root: Path):
        try:
            p.resolve().relative_to(root.resolve())
            if p.is_file():
                p.unlink(missing_ok=True)
        except Exception:
            pass

    if src_copy:
        _safe_rm(src_copy, settings.projects_dir)
    for mf in managed_files:
        _safe_rm(mf, settings.clips_dir)
        _safe_rm(mf, settings.thumbnails_dir)

    return {"deleted": True, "video_id": video_id, "original_file_preserved": True}


@router.get("/{video_id}/stream")
def stream_video(video_id: str, request: Request, db: Session = Depends(get_db)):
    v = db.query(Video).filter(Video.id == video_id).first()
    if not v or not v.file_path:
        raise HTTPException(status_code=404, detail="Video stream unavailable")
    p = validate_safe_path(v.file_path)
    return stream_file_range(p, request)


@router.get("/{video_id}/thumbnail")
def get_video_thumbnail(video_id: str, db: Session = Depends(get_db)):
    v = db.query(Video).filter(Video.id == video_id).first()
    if not v or not v.thumbnail_path:
        raise HTTPException(status_code=404, detail="Thumbnail not found")
    p = Path(v.thumbnail_path)
    if not p.is_file():
        raise HTTPException(status_code=404, detail="Thumbnail file missing")
    return FileResponse(str(p), media_type="image/jpeg")


@router.get("/{video_id}/waveform")
def get_video_waveform(video_id: str, bins: int = 240, db: Session = Depends(get_db)):
    v = db.query(Video).filter(Video.id == video_id).first()
    if not v or not v.file_path:
        raise HTTPException(status_code=404, detail="Video not found")
    peaks = compute_audio_waveform(Path(v.file_path), bins=max(40, min(1000, bins)))
    return {"video_id": video_id, "bins": len(peaks), "peaks": peaks}
