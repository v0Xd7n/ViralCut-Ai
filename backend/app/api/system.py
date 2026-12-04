from __future__ import annotations

import shutil
from fastapi import APIRouter, Depends
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.ai.gpu_manager import gpu_manager
from app.core.config import settings
from app.database.session import get_db
from app.models.db_models import (
    AnalysisJob,
    Clip,
    DetectedMoment,
    ExportJob,
    Project,
    Video,
)
from app.video.ffmpeg_service import ffmpeg_service

router = APIRouter(tags=["system"])


@router.get("/health")
def health_check():
    gpu = gpu_manager.get_status()
    disk = shutil.disk_usage(settings.storage_dir)
    return {
        "status": "ok",
        "ffmpeg_available": ffmpeg_service.is_available(),
        "ffmpeg_path": settings.resolve_ffmpeg() or "",
        "nvenc_available": ffmpeg_service.has_nvenc(),
        "gpu": {
            "cuda_available": gpu.cuda_available,
            "device_name": gpu.device_name,
            "total_vram_mb": gpu.total_vram_mb,
            "free_vram_mb": gpu.free_vram_mb,
            "used_vram_mb": gpu.used_vram_mb,
            "driver_version": gpu.driver_version,
            "active_device": gpu.active_device,
        },
        "storage": {
            "dir": str(settings.storage_dir),
            "free_gb": round(disk.free / (1024 ** 3), 2),
            "total_gb": round(disk.total / (1024 ** 3), 2),
        },
    }


@router.get("/dashboard/stats")
def dashboard_stats(db: Session = Depends(get_db)):
    total_videos = db.query(func.count(Video.id)).scalar() or 0
    analyzed_seconds = (
        db.query(func.coalesce(func.sum(Video.duration), 0.0))
        .filter(Video.processing_status == "analyzed")
        .scalar()
        or 0.0
    )
    total_moments = db.query(func.count(DetectedMoment.id)).filter(DetectedMoment.is_rejected == False).scalar() or 0  # noqa: E712
    total_clips = db.query(func.count(Clip.id)).scalar() or 0
    pending_analyses = (
        db.query(func.count(AnalysisJob.id))
        .filter(AnalysisJob.status.in_(["pending", "running"]))
        .scalar()
        or 0
    )
    pending_exports = (
        db.query(func.count(ExportJob.id))
        .filter(ExportJob.status.in_(["waiting", "processing", "rendering"]))
        .scalar()
        or 0
    )
    completed_exports = (
        db.query(func.count(ExportJob.id)).filter(ExportJob.status == "completed").scalar() or 0
    )

    recent_projects = db.query(Project).order_by(Project.updated_at.desc()).limit(5).all()
    recent_videos = db.query(Video).order_by(Video.created_at.desc()).limit(5).all()
    recent_jobs = db.query(AnalysisJob).order_by(AnalysisJob.created_at.desc()).limit(5).all()

    activity = []
    for v in recent_videos:
        activity.append(
            {
                "type": "video_import",
                "title": f"Imported {v.filename}",
                "status": v.processing_status,
                "timestamp": v.created_at.isoformat(),
            }
        )
    for j in recent_jobs:
        activity.append(
            {
                "type": "analysis_job",
                "title": f"AI Analysis ({j.analysis_mode})",
                "status": j.status,
                "progress": j.progress,
                "timestamp": j.created_at.isoformat(),
            }
        )
    activity.sort(key=lambda x: x["timestamp"], reverse=True)

    return {
        "total_imported_videos": total_videos,
        "total_analyzed_hours": round(analyzed_seconds / 3600.0, 2),
        "total_detected_moments": total_moments,
        "total_generated_clips": total_clips,
        "pending_jobs": pending_analyses + pending_exports,
        "completed_exports": completed_exports,
        "recent_projects": [
            {
                "id": p.id,
                "name": p.name,
                "description": p.description,
                "updated_at": p.updated_at.isoformat(),
            }
            for p in recent_projects
        ],
        "recent_activity": activity[:10],
    }
