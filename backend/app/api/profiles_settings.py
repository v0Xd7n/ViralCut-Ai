from __future__ import annotations

import shutil
import threading
import uuid
from typing import Any, Dict, List
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.videos import _serialize_video
from app.core.config import settings
from app.core.security import decrypt_secret, encrypt_secret, mask_secret
from app.database.session import SessionLocal, get_db
from app.integrations.source_adapters import (
    _IMPORT_JOB_HOOK,
    get_integrations_status,
    import_generic_url_source,
    import_kick_source,
    import_twitch_source,
    import_youtube_source,
    parse_timestamp_seconds,
)
from app.models.db_models import AppSetting, CreatorProfile, UserFeedback, Video
from app.schemas.common import (
    CreatorProfileCreate,
    CreatorProfileOut,
    SourceImportRequest,
)
from app.services.preset_loader import get_scoring_weights

router = APIRouter(tags=["profiles_settings_integrations"])

_SECRET_KEYS = {
    "openai_api_key",
    "gemini_api_key",
    "anthropic_api_key",
    "youtube_api_key",
    "twitch_client_id",
    "twitch_client_secret",
    "twitch_oauth_token",
    "google_drive_client_id",
    "google_drive_client_secret",
    "google_drive_access_token",
}


# === Creator Profiles ===

@router.post("/creator-profiles", response_model=CreatorProfileOut, status_code=201)
def create_creator_profile(payload: CreatorProfileCreate, db: Session = Depends(get_db)):
    existing = db.query(CreatorProfile).filter(CreatorProfile.creator_name == payload.creator_name).first()
    if existing:
        raise HTTPException(status_code=409, detail="Creator profile with this name already exists")
    prof = CreatorProfile(**payload.model_dump())
    db.add(prof)
    db.commit()
    db.refresh(prof)
    return prof


@router.get("/creator-profiles", response_model=List[CreatorProfileOut])
def list_creator_profiles(db: Session = Depends(get_db)):
    return db.query(CreatorProfile).order_by(CreatorProfile.creator_name.asc()).all()


@router.put("/creator-profiles/{profile_id}", response_model=CreatorProfileOut)
def update_creator_profile(profile_id: str, payload: CreatorProfileCreate, db: Session = Depends(get_db)):
    prof = db.query(CreatorProfile).filter(CreatorProfile.id == profile_id).first()
    if not prof:
        raise HTTPException(status_code=404, detail="Creator profile not found")
    prof.creator_name = payload.creator_name
    prof.creator_type = payload.creator_type
    prof.preferences = payload.preferences
    prof.category_weights = payload.category_weights
    prof.editing_presets = payload.editing_presets
    db.commit()
    db.refresh(prof)
    return prof


@router.delete("/creator-profiles/{profile_id}")
def delete_creator_profile(profile_id: str, db: Session = Depends(get_db)):
    prof = db.query(CreatorProfile).filter(CreatorProfile.id == profile_id).first()
    if not prof:
        raise HTTPException(status_code=404, detail="Creator profile not found")
    db.delete(prof)
    db.commit()
    return {"deleted": True}


@router.get("/feedback/summary")
def get_feedback_summary(db: Session = Depends(get_db)):
    rows = db.query(UserFeedback).all()
    counts: Dict[str, int] = {}
    for r in rows:
        counts[r.feedback_type] = counts.get(r.feedback_type, 0) + 1
    return {"total": len(rows), "by_type": counts}


# === Settings (never expose secrets in plaintext) ===

@router.get("/settings")
def get_settings(db: Session = Depends(get_db)):
    rows = {r.key: r for r in db.query(AppSetting).all()}

    def _val(key: str, default: Any) -> Any:
        return rows[key].value.get("value", default) if key in rows else default

    def _masked(key: str, env_default: str = "") -> str:
        if key in rows and rows[key].value.get("encrypted"):
            plain = decrypt_secret(rows[key].value["encrypted"])
            return mask_secret(plain)
        return mask_secret(env_default) if env_default else ""

    return {
        "ai_routing_mode": _val("ai_routing_mode", settings.ai_routing_mode),
        "cloud_upload_consent": _val("cloud_upload_consent", settings.cloud_upload_consent),
        "prefer_cuda": _val("prefer_cuda", settings.prefer_cuda),
        "max_vram_usage_ratio": _val("max_vram_usage_ratio", settings.max_vram_usage_ratio),
        "whisper_model_size": _val("whisper_model_size", settings.whisper_model_size),
        "default_aspect_ratio": _val("default_aspect_ratio", "9:16"),
        "default_export_quality": _val("default_export_quality", "1080p"),
        "default_audio_levels": _val("default_audio_levels", {"original": 1.0, "music": 0.5, "sfx": 0.65}),
        "storage_dir": str(settings.storage_dir),
        "scoring_weights": _val("scoring_weights", get_scoring_weights().get("default_weights", {})),
        "secrets_masked": {
            "openai_api_key": _masked("openai_api_key", settings.openai_api_key),
            "gemini_api_key": _masked("gemini_api_key", settings.gemini_api_key),
            "anthropic_api_key": _masked("anthropic_api_key", settings.anthropic_api_key),
            "youtube_api_key": _masked("youtube_api_key", settings.youtube_api_key),
            "twitch_client_id": _masked("twitch_client_id", settings.twitch_client_id),
            "twitch_client_secret": _masked("twitch_client_secret", settings.twitch_client_secret),
            "google_drive_client_id": _masked("google_drive_client_id", settings.google_drive_client_id),
            "google_drive_client_secret": _masked("google_drive_client_secret", settings.google_drive_client_secret),
        },
    }


@router.put("/settings")
def update_settings(payload: Dict[str, Any], db: Session = Depends(get_db)):
    for key, val in payload.items():
        if key == "secrets" and isinstance(val, dict):
            for sk, sval in val.items():
                if sk not in _SECRET_KEYS or not isinstance(sval, str):
                    continue
                # Skip updating if frontend sent back masked value unchanged
                if "..." in sval or sval == "****":
                    continue
                row = db.query(AppSetting).filter(AppSetting.key == sk).first()
                enc = encrypt_secret(sval.strip()) if sval.strip() else ""
                if row:
                    row.value = {"encrypted": enc}
                else:
                    db.add(AppSetting(key=sk, value={"encrypted": enc}, is_secret=True))
            continue

        row = db.query(AppSetting).filter(AppSetting.key == key).first()
        if row:
            row.value = {"value": val}
        else:
            db.add(AppSetting(key=key, value={"value": val}, is_secret=False))

    db.commit()
    return get_settings(db)


@router.post("/settings/test-gemini")
def test_gemini_connection(db: Session = Depends(get_db)):
    from app.ai.router import hybrid_ai_router

    cfg = hybrid_ai_router.get_routing_config(db)
    key = cfg.get("gemini_api_key", "")
    if not key:
        raise HTTPException(status_code=400, detail="No Gemini API key configured. Save your Gemini key in Settings first.")
    for model in ("gemini-2.5-flash", "gemini-2.0-flash"):
        try:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"
            resp = httpx.post(url, json={"contents": [{"parts": [{"text": "Reply with OK"}]}]}, timeout=12.0)
            if resp.status_code == 200:
                return {"ok": True, "model": model}
        except Exception:
            pass
    raise HTTPException(status_code=400, detail="Gemini API key verification failed. Check that the key is valid and active.")


@router.post("/settings/clear-cache")
def clear_cache():
    removed = 0
    for f in settings.cache_dir.glob("*"):
        try:
            if f.is_file():
                f.unlink()
                removed += 1
            elif f.is_dir():
                shutil.rmtree(f, ignore_errors=True)
                removed += 1
        except Exception:
            pass
    return {"cleared_items": removed}


# === Source Integrations ===

@router.get("/integrations/status")
def integrations_status(db: Session = Depends(get_db)):
    return get_integrations_status(db)


_IMPORT_JOBS: Dict[str, Dict[str, Any]] = {}
_IMPORT_JOBS_LOCK = threading.Lock()


def _execute_source_import(payload: SourceImportRequest, db: Session) -> Dict[str, Any]:
    opts = payload.options or {}
    quality = str(opts.get("quality") or "best").strip().lower()
    start_sec = parse_timestamp_seconds(opts.get("start_time"))
    end_sec = parse_timestamp_seconds(opts.get("end_time"))
    if payload.source_type == "youtube":
        res = import_youtube_source(
            db, payload.project_id, payload.source_reference, payload.download_permitted, quality=quality, start_sec=start_sec, end_sec=end_sec
        )
    elif payload.source_type == "twitch":
        res = import_twitch_source(
            db, payload.project_id, payload.source_reference, download_permitted=payload.download_permitted, quality=quality, start_sec=start_sec, end_sec=end_sec
        )
    elif payload.source_type == "kick":
        res = import_kick_source(
            db, payload.project_id, payload.source_reference, download_permitted=payload.download_permitted, quality=quality, start_sec=start_sec, end_sec=end_sec
        )
    elif payload.source_type in ("url", "web"):
        res = import_generic_url_source(
            db, payload.project_id, payload.source_reference, download_permitted=payload.download_permitted, quality=quality, start_sec=start_sec, end_sec=end_sec
        )
    else:
        raise ValueError("For Google Drive, connect OAuth and select a Drive file ID via /integrations/google-drive.")
    return {"video": _serialize_video(db, res["video"]), "notes": res["notes"]}


@router.post("/videos/import/source")
def import_from_source(payload: SourceImportRequest, db: Session = Depends(get_db)):
    try:
        return _execute_source_import(payload, db)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/videos/import/source-async")
def start_async_source_import(payload: SourceImportRequest):
    """Run potentially multi-hour 4K URL imports asynchronously so browser HTTP requests never time out."""
    job_id = str(uuid.uuid4())
    with _IMPORT_JOBS_LOCK:
        _IMPORT_JOBS[job_id] = {
            "job_id": job_id,
            "status": "downloading",
            "percent": 2.0,
            "stage": f"Connecting to {payload.source_type.upper()}...",
            "detail": payload.source_reference,
            "source": payload.source_type,
            "cancelled": False,
            "video": None,
            "notes": "",
            "error": None,
        }

    def _runner():
        def _on_prog(prog: Dict[str, Any]):
            with _IMPORT_JOBS_LOCK:
                j = _IMPORT_JOBS.get(job_id)
                if j and not j["cancelled"]:
                    j["status"] = prog.get("status", j["status"])
                    j["percent"] = prog.get("percent", j["percent"])
                    j["stage"] = prog.get("stage", j["stage"])
                    j["detail"] = prog.get("detail", j["detail"])

        def _is_cancelled() -> bool:
            with _IMPORT_JOBS_LOCK:
                return bool(_IMPORT_JOBS.get(job_id, {}).get("cancelled"))

        token = _IMPORT_JOB_HOOK.set((_on_prog, _is_cancelled))
        db = SessionLocal()
        try:
            res = _execute_source_import(payload, db)
            vid_out = res["video"]
            vid_dict = vid_out.model_dump() if hasattr(vid_out, "model_dump") else vid_out
            with _IMPORT_JOBS_LOCK:
                j = _IMPORT_JOBS[job_id]
                j["status"] = "completed"
                j["percent"] = 100.0
                j["stage"] = f"Imported \"{vid_dict.get('filename', 'video')}\""
                j["detail"] = res.get("notes", "")
                j["video"] = vid_dict
                j["notes"] = res.get("notes", "")
        except Exception as exc:
            with _IMPORT_JOBS_LOCK:
                j = _IMPORT_JOBS[job_id]
                j["status"] = "cancelled" if j.get("cancelled") else "failed"
                j["error"] = "Cancelled by user" if j.get("cancelled") else str(exc)
                j["stage"] = "Download cancelled" if j.get("cancelled") else "Download failed"
                j["detail"] = j["error"]
        finally:
            db.close()
            _IMPORT_JOB_HOOK.reset(token)

    threading.Thread(target=_runner, daemon=True, name=f"import-{job_id[:8]}").start()
    return {"job_id": job_id, "status": "downloading"}


@router.get("/videos/import/jobs/{job_id}")
def get_import_job_status(job_id: str):
    with _IMPORT_JOBS_LOCK:
        job = _IMPORT_JOBS.get(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Import job not found")
        return dict(job)


@router.post("/videos/import/jobs/{job_id}/cancel")
def cancel_import_job(job_id: str):
    with _IMPORT_JOBS_LOCK:
        job = _IMPORT_JOBS.get(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Import job not found")
        job["cancelled"] = True
        job["stage"] = "Cancelling download..."
    return {"job_id": job_id, "cancelled": True}


@router.post("/integrations/google-drive/auth-url")
def google_drive_auth_url(redirect_uri: str = "http://127.0.0.1:8765/api/v1/integrations/google-drive/callback", db: Session = Depends(get_db)):
    row = db.query(AppSetting).filter(AppSetting.key == "google_drive_client_id").first()
    client_id = decrypt_secret(row.value["encrypted"]) if (row and row.value.get("encrypted")) else settings.google_drive_client_id
    if not client_id:
        raise HTTPException(status_code=400, detail="Google Drive Client ID is not configured in Settings.")
    params = urlencode({
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": "https://www.googleapis.com/auth/drive.readonly",
        "access_type": "offline",
        "prompt": "consent",
    })
    return {"auth_url": f"https://accounts.google.com/o/oauth2/v2/auth?{params}"}


@router.post("/integrations/google-drive/disconnect")
def google_drive_disconnect(db: Session = Depends(get_db)):
    for k in ("google_drive_access_token", "google_drive_refresh_token"):
        db.query(AppSetting).filter(AppSetting.key == k).delete()
    db.commit()
    return {"disconnected": True}


@router.get("/integrations/google-drive/files")
def google_drive_list_files(query: str = "", db: Session = Depends(get_db)):
    row = db.query(AppSetting).filter(AppSetting.key == "google_drive_access_token").first()
    token = decrypt_secret(row.value["encrypted"]) if (row and row.value.get("encrypted")) else ""
    if not token:
        raise HTTPException(status_code=401, detail="Google Drive is not connected. Authorize your account first.")
    q = "mimeType contains 'video/' and trashed = false"
    if query:
        safe_q = query.replace("'", "\\'")
        q += f" and name contains '{safe_q}'"
    resp = httpx.get(
        "https://www.googleapis.com/drive/v3/files",
        params={"q": q, "fields": "files(id,name,mimeType,size,modifiedTime)", "pageSize": 50},
        headers={"Authorization": f"Bearer {token}"},
        timeout=15.0,
    )
    if resp.status_code != 200:
        raise HTTPException(status_code=resp.status_code, detail="Google Drive API request failed")
    return resp.json()
