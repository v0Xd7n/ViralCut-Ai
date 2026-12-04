from __future__ import annotations

import shutil
from pathlib import Path
from typing import Dict, List, Set

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.config import settings
from app.database.session import get_db
from app.models.db_models import Clip, Project, Video
from app.schemas.common import ProjectCreate, ProjectOut, ProjectUpdate

router = APIRouter(prefix="/projects", tags=["projects"])


def _is_inside(candidate: Path, root: Path) -> bool:
    try:
        candidate.resolve().relative_to(root.resolve())
        return True
    except Exception:
        return False


def _folder_size_bytes(folder: Path) -> int:
    if not folder.exists():
        return 0
    total = 0
    for p in folder.rglob("*"):
        if p.is_file():
            try:
                total += p.stat().st_size
            except OSError:
                pass
    return total


def _serialize_project(
    proj: Project,
    video_counts: Dict[str, int] | None = None,
    clip_counts: Dict[str, int] | None = None,
    db: Session | None = None,
) -> ProjectOut:
    if video_counts is not None and clip_counts is not None:
        vc = video_counts.get(proj.id, 0)
        cc = clip_counts.get(proj.id, 0)
    elif db is not None:
        vc = db.query(func.count(Video.id)).filter(Video.project_id == proj.id).scalar() or 0
        cc = db.query(func.count(Clip.id)).filter(Clip.project_id == proj.id).scalar() or 0
    else:
        vc, cc = 0, 0
    return ProjectOut(
        id=proj.id,
        name=proj.name,
        description=proj.description,
        project_settings=proj.project_settings,
        created_at=proj.created_at,
        updated_at=proj.updated_at,
        video_count=vc,
        clip_count=cc,
    )


def _referenced_storage_paths(db: Session) -> Set[Path]:
    refs: Set[Path] = set()
    for (fp, tp) in db.query(Video.file_path, Video.thumbnail_path).all():
        for raw in (fp, tp):
            if raw:
                try:
                    refs.add(Path(raw).resolve())
                except OSError:
                    pass
    for (sf, tp) in db.query(Clip.source_file, Clip.thumbnail_path).all():
        for raw in (sf, tp):
            if raw:
                try:
                    refs.add(Path(raw).resolve())
                except OSError:
                    pass
    return refs


@router.get("/storage-summary")
def get_storage_summary(db: Session = Depends(get_db)):
    """Return fast breakdown of managed storage usage on disk."""
    proj_bytes = _folder_size_bytes(settings.projects_dir)
    clips_bytes = _folder_size_bytes(settings.clips_dir)
    cache_bytes = _folder_size_bytes(settings.cache_dir)
    thumb_bytes = _folder_size_bytes(settings.thumbnails_dir)
    total_bytes = proj_bytes + clips_bytes + cache_bytes + thumb_bytes
    return {
        "projects_mb": round(proj_bytes / (1024 * 1024), 1),
        "clips_mb": round(clips_bytes / (1024 * 1024), 1),
        "cache_mb": round(cache_bytes / (1024 * 1024), 1),
        "thumbnails_mb": round(thumb_bytes / (1024 * 1024), 1),
        "total_mb": round(total_bytes / (1024 * 1024), 1),
    }


@router.post("/cleanup-storage")
def cleanup_unused_storage(db: Session = Depends(get_db)):
    """Delete unreferenced managed media files, leftover clips, old thumbnails, and temp render cache."""
    refs = _referenced_storage_paths(db)
    deleted_files = 0
    freed_bytes = 0

    for managed_dir in (settings.projects_dir, settings.clips_dir, settings.thumbnails_dir):
        if not managed_dir.exists():
            continue
        for item in list(managed_dir.rglob("*")):
            if item.is_file():
                try:
                    resolved = item.resolve()
                except OSError:
                    continue
                if resolved not in refs:
                    try:
                        sz = item.stat().st_size
                        item.unlink()
                        freed_bytes += sz
                        deleted_files += 1
                    except OSError:
                        pass
        # Prune empty subdirs inside managed folders
        for sub in sorted([d for d in managed_dir.rglob("*") if d.is_dir()], key=lambda p: len(p.parts), reverse=True):
            try:
                if not any(sub.iterdir()):
                    sub.rmdir()
            except OSError:
                pass

    if settings.cache_dir.exists():
        for entry in list(settings.cache_dir.iterdir()):
            try:
                if entry.is_file():
                    sz = entry.stat().st_size
                    entry.unlink()
                    freed_bytes += sz
                    deleted_files += 1
                elif entry.is_dir():
                    sz = _folder_size_bytes(entry)
                    cnt = sum(1 for _ in entry.rglob("*") if _.is_file())
                    shutil.rmtree(entry, ignore_errors=True)
                    freed_bytes += sz
                    deleted_files += cnt
            except OSError:
                pass

    return {
        "deleted_files": deleted_files,
        "freed_mb": round(freed_bytes / (1024 * 1024), 1),
        "storage": get_storage_summary(db),
    }


@router.post("", response_model=ProjectOut, status_code=201)
def create_project(payload: ProjectCreate, db: Session = Depends(get_db)):
    proj = Project(
        name=payload.name.strip(),
        description=payload.description,
        project_settings=payload.project_settings,
    )
    db.add(proj)
    db.commit()
    db.refresh(proj)
    return _serialize_project(proj, db=db)


@router.get("", response_model=List[ProjectOut])
def list_projects(db: Session = Depends(get_db)):
    projects = db.query(Project).order_by(Project.updated_at.desc()).all()
    v_counts = dict(db.query(Video.project_id, func.count(Video.id)).group_by(Video.project_id).all())
    c_counts = dict(db.query(Clip.project_id, func.count(Clip.id)).group_by(Clip.project_id).all())
    return [_serialize_project(p, video_counts=v_counts, clip_counts=c_counts) for p in projects]


@router.get("/{project_id}", response_model=ProjectOut)
def get_project(project_id: str, db: Session = Depends(get_db)):
    proj = db.query(Project).filter(Project.id == project_id).first()
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")
    return _serialize_project(proj, db=db)


@router.put("/{project_id}", response_model=ProjectOut)
def update_project(project_id: str, payload: ProjectUpdate, db: Session = Depends(get_db)):
    proj = db.query(Project).filter(Project.id == project_id).first()
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")
    if payload.name is not None:
        proj.name = payload.name.strip()
    if payload.description is not None:
        proj.description = payload.description
    if payload.project_settings is not None:
        proj.project_settings = payload.project_settings
    db.commit()
    db.refresh(proj)
    return _serialize_project(proj, db=db)


@router.delete("/{project_id}")
def delete_project(project_id: str, db: Session = Depends(get_db)):
    """Delete project DB records and clean its managed storage folder (external source files stay safe)."""
    proj = db.query(Project).filter(Project.id == project_id).first()
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")
    clip_paths = [
        Path(c.source_file)
        for c in db.query(Clip).filter(Clip.project_id == project_id).all()
        if c.source_file
    ]
    thumb_paths = [
        Path(t)
        for (t,) in db.query(Video.thumbnail_path).filter(Video.project_id == project_id).all()
        if t
    ] + [
        Path(t)
        for (t,) in db.query(Clip.thumbnail_path).filter(Clip.project_id == project_id).all()
        if t
    ]

    db.delete(proj)
    db.commit()

    # Remove managed copies created inside ViralCut storage (external user paths stay untouched)
    proj_dir = settings.projects_dir / project_id
    if proj_dir.exists() and _is_inside(proj_dir, settings.projects_dir):
        shutil.rmtree(proj_dir, ignore_errors=True)
    for cp in clip_paths:
        if cp.is_file() and _is_inside(cp, settings.clips_dir):
            cp.unlink(missing_ok=True)
    for tp in thumb_paths:
        if tp.is_file() and _is_inside(tp, settings.thumbnails_dir):
            tp.unlink(missing_ok=True)

    return {"deleted": True, "project_id": project_id, "source_files_preserved": True}
