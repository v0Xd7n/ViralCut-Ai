from __future__ import annotations

import shutil
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.ai.transcription.transcriber import speech_transcriber
from app.audio.profanity import extract_profanity_mute_intervals, mask_profane_word
from app.captions.caption_engine import chunk_words_into_lines
from app.core.config import settings
from app.core.logging import logger
from app.core.security import sanitize_filename, validate_safe_path
from app.core.ws_manager import ws_manager
from app.database.session import SessionLocal, get_db
from app.editing.renderer import render_editing_project
from app.memes.meme_engine import suggest_memes_for_clip
from app.models.db_models import (
    Clip,
    DetectedMoment,
    EditingProject,
    ExportJob,
    MediaAsset,
    TranscriptSegment,
    Video,
    VideoAnalysisCache,
)
from app.music.music_engine import match_music_tracks
from app.schemas.common import (
    BatchExportRequest,
    EditingProjectCreate,
    EditingProjectOut,
    EditingProjectUpdate,
    ExportJobOut,
    MediaAssetOut,
)
from app.services.preset_loader import get_caption_presets, get_editing_presets
from app.video.ffmpeg_service import ffmpeg_service
from app.workers.job_manager import job_manager

router = APIRouter(tags=["editing_and_exports"])


def _ensure_transcript_segments(db: Session, video: Video) -> List[Dict[str, Any]]:
    """Return transcript segments for a video, auto-transcribing via Whisper if missing and audio exists."""
    rows = (
        db.query(TranscriptSegment)
        .filter(TranscriptSegment.video_id == video.id)
        .order_by(TranscriptSegment.start_time.asc())
        .all()
    )
    if rows:
        return [
            {
                "start_time": s.start_time,
                "end_time": s.end_time,
                "text": s.text,
                "words": s.words,
                "language": s.language,
                "confidence": s.confidence,
                "speaker_id": s.speaker_id,
            }
            for s in rows
        ]
    if not video.has_audio or not video.file_path or not Path(video.file_path).is_file():
        return []
    try:
        wav_path = settings.cache_dir / f"{video.id}_16k.wav"
        if not wav_path.is_file():
            ffmpeg_service.extract_audio_wav(Path(video.file_path), wav_path, sample_rate=16000)
        tr_res = speech_transcriber.transcribe(wav_path)
        segs = tr_res.get("segments", [])
        for seg in segs:
            db.add(
                TranscriptSegment(
                    video_id=video.id,
                    speaker_id=seg.get("speaker_id", "SPEAKER_00"),
                    start_time=seg["start_time"],
                    end_time=seg["end_time"],
                    text=seg["text"],
                    words=seg.get("words", []),
                    language=seg.get("language", "en"),
                    confidence=seg.get("confidence", 0.0),
                )
            )
        db.commit()
        return segs
    except Exception as exc:
        logger.warning("On-demand caption transcription failed for %s: %s", video.id, exc)
        return []


def _resolve_clip_media(
    db: Session,
    clip: Clip,
    video: Video,
) -> tuple[Path, float, float, List[Dict[str, Any]], List[Dict[str, Any]], int, int, bool]:
    """Resolve source media, [start, end], transcript segments, and face tracks (supports merged multi-part clips)."""
    bundle_row = (
        db.query(VideoAnalysisCache)
        .filter(VideoAnalysisCache.artifact_type == f"clip_bundle:{clip.id}")
        .first()
    )
    if bundle_row and isinstance(bundle_row.payload, dict) and bundle_row.payload.get("is_merged"):
        clip_path = Path(clip.source_file)
        if clip_path.is_file():
            b = bundle_row.payload
            segs = list(b.get("segments") or [])
            tracks = list(b.get("face_tracks") or [])
            return clip_path, 0.0, clip.duration, segs, tracks, video.width, video.height, video.has_audio

    segs = _ensure_transcript_segments(db, video)
    ft_row = (
        db.query(VideoAnalysisCache)
        .filter(VideoAnalysisCache.video_id == video.id, VideoAnalysisCache.artifact_type == "face_tracks")
        .first()
    )
    face_tracks = ft_row.payload if ft_row and isinstance(ft_row.payload, list) else []
    return (
        Path(video.file_path),
        clip.start_time,
        clip.end_time,
        segs,
        face_tracks,
        video.width,
        video.height,
        video.has_audio,
    )


def _default_edit_config(
    clip: Clip,
    moment: Optional[DetectedMoment],
    music_match: Optional[Dict[str, Any]],
    editing_style: str = "normal",
    aspect_ratio: str = "9:16",
) -> Dict[str, Any]:
    presets = get_editing_presets()
    p = presets.get(editing_style, presets.get("normal", {}))
    title_text = moment.suggested_title if moment else clip.name
    return {
        "aspect_ratio": aspect_ratio or clip.aspect_ratio or "9:16",
        "editing_style": editing_style,
        "framing_mode": "smart_crop",  # smart_crop | fit | fill | split_screen
        "speed": 1.0,
        "background": {
            "mode": "blurred_video",
            "color": "#000000",
            "blur_intensity": 20,
            "brightness": 0.0,
            "contrast": 1.0,
            "saturation": 1.0,
            "opacity": 1.0,
        },
        "title": {
            "enabled": False,
            "text": title_text,
            "auto_placement": True,
            "x": 0.08,
            "y": 0.12,
            "w": 0.84,
            "alignment": "center",
            "font_size": 46,
            "color": "#FFFFFF",
            "show_background": False,
            "background_color": "#0F172A",
            "background_opacity": 0.0,
        },
        "captions": {
            "enabled": True,
            "preset_id": p.get("caption_preset", "yellow_highlighted"),
            "position": "lower_middle",
        },
        "audio": {
            "original_volume": p.get("original_volume", 1.0),
            "music_volume": p.get("music_volume", 0.5),
            "sfx_volume": p.get("sfx_volume", 0.65),
            "speech_ducking": p.get("speech_ducking", True),
            "music_asset_id": music_match["asset_id"] if music_match else None,
            "music_offset": 0.0,
            "audio_normalize": True,
            "censor_profanity": True,
            "custom_profanity_words": [],
        },
        "memes": [],
        "effects": {
            "zoom_intensity": p.get("zoom_intensity", 0.08),
            "brightness": 0.0,
            "contrast": 1.0,
            "saturation": 1.0,
            "black_and_white": False,
            "sharpen": False,
            "vignette": editing_style == "cinematic",
            "fade_in": 0.2,
            "fade_out": 0.25,
        },
    }


def _default_timeline_config(clip: Clip) -> Dict[str, Any]:
    return {
        "duration": clip.duration,
        "zoom": 1.0,
        "snap": True,
        "tracks": [
            {
                "id": "track_video",
                "type": "video",
                "name": "Video 1",
                "locked": False,
                "muted": False,
                "visible": True,
                "items": [
                    {
                        "id": f"v_item_{clip.id[:6]}",
                        "label": clip.name,
                        "start": 0.0,
                        "end": clip.duration,
                        "source_start": clip.start_time,
                        "source_end": clip.end_time,
                    }
                ],
            },
            {
                "id": "track_audio",
                "type": "audio",
                "name": "Original Audio",
                "locked": False,
                "muted": False,
                "visible": True,
                "items": [{"id": "a_orig", "label": "Voice / Source", "start": 0.0, "end": clip.duration}],
            },
            {
                "id": "track_music",
                "type": "music",
                "name": "Background Music",
                "locked": False,
                "muted": False,
                "visible": True,
                "items": [],
            },
            {
                "id": "track_subtitles",
                "type": "subtitles",
                "name": "Captions",
                "locked": False,
                "muted": False,
                "visible": True,
                "items": [],
            },
            {
                "id": "track_title",
                "type": "title",
                "name": "Title Overlay",
                "locked": False,
                "muted": False,
                "visible": True,
                "items": [{"id": "title_1", "label": "Main Hook Title", "start": 0.0, "end": clip.duration}],
            },
            {
                "id": "track_memes",
                "type": "memes",
                "name": "Memes & SFX",
                "locked": False,
                "muted": False,
                "visible": True,
                "items": [],
            },
            {
                "id": "track_effects",
                "type": "effects",
                "name": "Effects & Keyframes",
                "locked": False,
                "muted": False,
                "visible": True,
                "items": [],
            },
        ],
    }


@router.post("/editing-projects", response_model=EditingProjectOut, status_code=201)
def create_editing_project(payload: EditingProjectCreate, db: Session = Depends(get_db)):
    clip = db.query(Clip).filter(Clip.id == payload.clip_id).first()
    if not clip:
        raise HTTPException(status_code=404, detail="Clip not found")
    moment = db.query(DetectedMoment).filter(DetectedMoment.id == clip.moment_id).first() if clip.moment_id else None
    cat = moment.primary_category if moment else ""
    mood = moment.music_mood if moment else ""
    matches = match_music_tracks(db, category=cat, mood_hint=mood, limit=1)
    edit_cfg = _default_edit_config(
        clip, moment, matches[0] if matches else None, payload.editing_style, payload.aspect_ratio
    )
    tl_cfg = _default_timeline_config(clip)
    if matches:
        tl_cfg["tracks"][2]["items"].append(
            {"id": "mus_1", "label": matches[0]["name"], "start": 0.0, "end": clip.duration, "asset_id": matches[0]["asset_id"]}
        )

    ep = EditingProject(
        clip_id=clip.id,
        title=payload.title or (moment.suggested_title if moment else clip.name),
        edit_configuration=edit_cfg,
        timeline_configuration=tl_cfg,
        version=1,
    )
    db.add(ep)
    db.commit()
    db.refresh(ep)
    return ep


@router.get("/editing-projects", response_model=List[EditingProjectOut])
def list_editing_projects(clip_id: Optional[str] = None, db: Session = Depends(get_db)):
    q = db.query(EditingProject)
    if clip_id:
        q = q.filter(EditingProject.clip_id == clip_id)
    return q.order_by(EditingProject.updated_at.desc()).all()


@router.get("/editing-projects/{project_id}", response_model=EditingProjectOut)
def get_editing_project(project_id: str, db: Session = Depends(get_db)):
    ep = db.query(EditingProject).filter(EditingProject.id == project_id).first()
    if not ep:
        raise HTTPException(status_code=404, detail="Editing project not found")
    return ep


@router.put("/editing-projects/{project_id}", response_model=EditingProjectOut)
def update_editing_project(project_id: str, payload: EditingProjectUpdate, db: Session = Depends(get_db)):
    ep = db.query(EditingProject).filter(EditingProject.id == project_id).first()
    if not ep:
        raise HTTPException(status_code=404, detail="Editing project not found")

    if payload.is_autosave:
        ep.autosave_snapshot = {
            "edit_configuration": payload.edit_configuration or ep.edit_configuration,
            "timeline_configuration": payload.timeline_configuration or ep.timeline_configuration,
            "saved_at": datetime.now(timezone.utc).isoformat(),
        }
    else:
        if payload.title is not None:
            ep.title = payload.title
        if payload.edit_configuration is not None:
            ep.edit_configuration = payload.edit_configuration
        if payload.timeline_configuration is not None:
            ep.timeline_configuration = payload.timeline_configuration
        ep.version += 1

    db.commit()
    db.refresh(ep)
    return ep


@router.delete("/editing-projects/{project_id}")
def delete_editing_project(project_id: str, db: Session = Depends(get_db)):
    """Delete a saved editing session / autosave without removing source media."""
    ep = db.query(EditingProject).filter(EditingProject.id == project_id).first()
    if not ep:
        raise HTTPException(status_code=404, detail="Editing project not found")
    db.delete(ep)
    db.commit()
    return {"deleted": True, "editing_project_id": project_id}


@router.post("/editing-projects/{project_id}/apply-preset", response_model=EditingProjectOut)
def apply_editing_preset(project_id: str, style: str, db: Session = Depends(get_db)):
    ep = db.query(EditingProject).filter(EditingProject.id == project_id).first()
    if not ep:
        raise HTTPException(status_code=404, detail="Editing project not found")
    presets = get_editing_presets()
    if style not in presets:
        raise HTTPException(status_code=400, detail=f"Unknown preset style '{style}'")
    p = presets[style]
    cfg = dict(ep.edit_configuration or {})
    cfg["editing_style"] = style
    cfg.setdefault("captions", {})["preset_id"] = p["caption_preset"]
    cfg.setdefault("audio", {})["music_volume"] = p["music_volume"]
    cfg["audio"]["original_volume"] = p["original_volume"]
    cfg["audio"]["sfx_volume"] = p["sfx_volume"]
    cfg["audio"]["speech_ducking"] = p["speech_ducking"]
    cfg.setdefault("effects", {})["zoom_intensity"] = p["zoom_intensity"]
    ep.edit_configuration = cfg
    ep.version += 1
    db.commit()
    db.refresh(ep)
    return ep


@router.post("/editing-projects/{project_id}/suggest-memes")
def suggest_memes(project_id: str, db: Session = Depends(get_db)):
    ep = db.query(EditingProject).filter(EditingProject.id == project_id).first()
    if not ep:
        raise HTTPException(status_code=404, detail="Editing project not found")
    clip = db.query(Clip).filter(Clip.id == ep.clip_id).first()
    if not clip:
        raise HTTPException(status_code=404, detail="Clip not found")

    segs = [
        {"start_time": s.start_time, "end_time": s.end_time, "text": s.text}
        for s in db.query(TranscriptSegment)
        .filter(TranscriptSegment.video_id == clip.video_id)
        .order_by(TranscriptSegment.start_time.asc())
        .all()
    ]
    ae_row = (
        db.query(VideoAnalysisCache)
        .filter(VideoAnalysisCache.video_id == clip.video_id, VideoAnalysisCache.artifact_type == "audio_events")
        .first()
    )
    audio_events = (ae_row.payload or {}).get("events", []) if ae_row else []
    suggestions = suggest_memes_for_clip(db, segs, audio_events, clip.start_time, clip.end_time)
    return {"editing_project_id": project_id, "suggestions": suggestions}


@router.post("/editing-projects/{project_id}/suggest-music")
def suggest_music(project_id: str, mood: str = "", db: Session = Depends(get_db)):
    ep = db.query(EditingProject).filter(EditingProject.id == project_id).first()
    if not ep:
        raise HTTPException(status_code=404, detail="Editing project not found")
    clip = db.query(Clip).filter(Clip.id == ep.clip_id).first()
    moment = db.query(DetectedMoment).filter(DetectedMoment.id == clip.moment_id).first() if (clip and clip.moment_id) else None
    cat = moment.primary_category if moment else ""
    mood_hint = mood or (moment.music_mood if moment else "")
    return {"tracks": match_music_tracks(db, category=cat, mood_hint=mood_hint)}


@router.get("/editing-projects/{project_id}/layout-preview")
def get_layout_preview(
    project_id: str,
    framing_mode: Optional[str] = None,
    aspect_ratio: Optional[str] = None,
    facecam_preset: Optional[str] = None,
    facecam_cx: Optional[float] = None,
    facecam_cy: Optional[float] = None,
    facecam_zoom: Optional[float] = None,
    facecam_split_pct: Optional[float] = None,
    db: Session = Depends(get_db),
):
    """Compute live multi-pane crop boxes for instant preview in the Clip Editor."""
    from app.ai.vision.visual_analyzer import visual_analyzer
    from app.editing.renderer import _has_modern_yunet_tracks, compute_split_layout_boxes, resolve_output_dimensions

    ep = db.query(EditingProject).filter(EditingProject.id == project_id).first()
    if not ep:
        raise HTTPException(status_code=404, detail="Editing project not found")
    clip = db.query(Clip).filter(Clip.id == ep.clip_id).first()
    video = db.query(Video).filter(Video.id == clip.video_id).first() if clip else None
    if not clip or not video:
        return {"layout": "single"}

    cfg = ep.edit_configuration or {}
    mode = framing_mode or cfg.get("framing_mode", "smart_crop")
    ratio = aspect_ratio or cfg.get("aspect_ratio", "9:16")
    cam_preset = facecam_preset or cfg.get("facecam_preset", "auto")
    custom_cfg = dict(cfg.get("facecam_custom") or {})
    if facecam_cx is not None:
        custom_cfg["cx"] = facecam_cx
    if facecam_cy is not None:
        custom_cfg["cy"] = facecam_cy
    if facecam_zoom is not None:
        custom_cfg["zoom"] = facecam_zoom
    split_pct = float(facecam_split_pct if facecam_split_pct is not None else cfg.get("facecam_split_pct", 33.0))
    if mode not in ("smart_crop", "gaming_split", "podcast_split"):
        return {"layout": "single"}

    src_path, c_start, c_end, _segs, all_tracks, src_w, src_h, _has_audio = _resolve_clip_media(db, clip, video)
    clip_tracks = [
        ft for ft in all_tracks if c_start - 0.5 <= float(ft.get("time", 0.0)) <= c_end + 0.5 and ft.get("faces")
    ]
    expected_pts = max(4, int(clip.duration / 0.8))
    if (not _has_modern_yunet_tracks(clip_tracks) or len(clip_tracks) < expected_pts) and src_path.is_file():
        clip_tracks = visual_analyzer.track_clip_heads(
            src_path, c_start, c_end, interval_sec=0.5
        )
        # Cache refreshed YuNet tracks when reading raw video
        if clip_tracks and src_path == Path(video.file_path):
            ft_row = (
                db.query(VideoAnalysisCache)
                .filter(VideoAnalysisCache.video_id == video.id, VideoAnalysisCache.artifact_type == "face_tracks")
                .first()
            )
            merged_by_t = {round(float(t["time"]), 2): t for t in all_tracks if _has_modern_yunet_tracks([t])}
            for nt in clip_tracks:
                merged_by_t[round(float(nt["time"]), 2)] = nt
            merged_list = [merged_by_t[k] for k in sorted(merged_by_t.keys())]
            if ft_row:
                ft_row.payload = merged_list
            else:
                db.add(VideoAnalysisCache(video_id=video.id, artifact_type="face_tracks", payload=merged_list))
            db.commit()

    out_w, out_h = resolve_output_dimensions(ratio, "720p")
    return compute_split_layout_boxes(
        src_w or 1920,
        src_h or 1080,
        out_w,
        out_h,
        mode,
        clip_tracks,
        c_start,
        c_end,
        facecam_preset=cam_preset,
        facecam_custom=custom_cfg or None,
        facecam_split_pct=split_pct,
    )


@router.get("/editing-projects/{project_id}/captions")
def get_editing_project_captions(
    project_id: str,
    censor: Optional[bool] = None,
    custom_words_csv: Optional[str] = None,
    db: Session = Depends(get_db),
):
    """Return clip-relative word-level caption chunks for live UI preview and auto-transcribe if empty."""
    ep = db.query(EditingProject).filter(EditingProject.id == project_id).first()
    if not ep:
        raise HTTPException(status_code=404, detail="Editing project not found")
    clip = db.query(Clip).filter(Clip.id == ep.clip_id).first()
    video = db.query(Video).filter(Video.id == clip.video_id).first() if clip else None
    if not clip or not video:
        return {"chunks": [], "mute_intervals": [], "preset": {}}

    _src_path, c_start, c_end, segs, _tracks, _w, _h, _ha = _resolve_clip_media(db, clip, video)
    cfg_all = ep.edit_configuration or {}
    cap_cfg = cfg_all.get("captions") or {}
    audio_cfg = cfg_all.get("audio") or {}
    do_censor = bool(audio_cfg.get("censor_profanity", True)) if censor is None else censor
    custom_words = (
        [w.strip() for w in custom_words_csv.split(",") if w.strip()]
        if custom_words_csv is not None
        else (audio_cfg.get("custom_profanity_words") or [])
    )
    speed = max(0.25, min(4.0, float(cfg_all.get("speed", 1.0))))

    presets = get_caption_presets()
    style = dict(presets.get(cap_cfg.get("preset_id", "yellow_highlighted"), presets.get("yellow_highlighted", {})))
    style.update({k: v for k, v in cap_cfg.items() if v is not None})

    clip_words: List[Dict[str, Any]] = []
    for seg in segs:
        words = seg.get("words") or []
        if words:
            for w in words:
                ws, we = float(w["start"]), float(w["end"])
                if we >= c_start and ws <= c_end:
                    raw_word = str(w["word"]).strip()
                    clip_words.append(
                        {
                            "word": mask_profane_word(raw_word, custom_words) if do_censor else raw_word,
                            "start": round(max(0.0, ws - c_start), 3),
                            "end": round(max(0.05, min(clip.duration, we - c_start)), 3),
                        }
                    )
        else:
            st, et = float(seg["start_time"]), float(seg["end_time"])
            if et >= c_start and st <= c_end:
                parts = str(seg["text"]).split()
                step = max(0.05, (et - st) / max(1, len(parts)))
                for idx, pw in enumerate(parts):
                    ws = st + idx * step
                    we = min(et, ws + step)
                    if we >= c_start and ws <= c_end:
                        clip_words.append(
                            {
                                "word": mask_profane_word(pw, custom_words) if do_censor else pw,
                                "start": round(max(0.0, ws - c_start), 3),
                                "end": round(max(0.05, min(clip.duration, we - c_start)), 3),
                            }
                        )

    chunks = chunk_words_into_lines(
        clip_words,
        max_words_per_line=int(style.get("max_words_per_line", 4)),
        max_chars_per_line=int(style.get("max_chars_per_line", 24)),
    )
    mute_intervals = (
        extract_profanity_mute_intervals(segs, c_start, c_end, custom_words=custom_words, pad_sec=0.05, speed=speed)
        if do_censor
        else []
    )
    return {
        "chunks": [
            {
                "start": c[0]["start"],
                "end": c[-1]["end"],
                "words": c,
            }
            for c in chunks
            if c
        ],
        "mute_intervals": [{"start": s, "end": e} for s, e in mute_intervals],
        "preset": style,
    }


@router.post("/editing-projects/{project_id}/render")
def render_preview(project_id: str, db: Session = Depends(get_db)):
    """Synchronous preview render (720p fast) for immediate inspection inside Clip Editor."""
    ep = db.query(EditingProject).filter(EditingProject.id == project_id).first()
    if not ep:
        raise HTTPException(status_code=404, detail="Editing project not found")
    clip = db.query(Clip).filter(Clip.id == ep.clip_id).first()
    video = db.query(Video).filter(Video.id == clip.video_id).first() if clip else None
    if not clip or not video or not video.file_path:
        raise HTTPException(status_code=400, detail="Source media unavailable")

    src_path, c_start, c_end, segs, face_tracks, src_w, src_h, has_audio = _resolve_clip_media(db, clip, video)

    edit_cfg = dict(ep.edit_configuration or {})
    mus_id = (edit_cfg.get("audio") or {}).get("music_asset_id")
    mus_asset = db.query(MediaAsset).filter(MediaAsset.id == mus_id).first() if mus_id else None
    out_file = settings.cache_dir / f"preview_{ep.id}_v{ep.version}.mp4"

    render_editing_project(
        source_video_path=src_path,
        source_width=src_w,
        source_height=src_h,
        has_audio=has_audio,
        clip_start=c_start,
        clip_end=c_end,
        edit_cfg=edit_cfg,
        transcript_segments=segs,
        face_tracks=face_tracks,
        output_path=out_file,
        resolution="720p",
        music_file_path=Path(mus_asset.file_path) if mus_asset else None,
        meme_overlays=edit_cfg.get("memes") or [],
    )
    return {"preview_file": str(out_file), "stream_url": f"/api/v1/editing-projects/{project_id}/preview-stream"}


@router.get("/editing-projects/{project_id}/preview-stream")
def stream_preview(project_id: str, db: Session = Depends(get_db)):
    ep = db.query(EditingProject).filter(EditingProject.id == project_id).first()
    if not ep:
        raise HTTPException(status_code=404, detail="Editing project not found")
    out_file = settings.cache_dir / f"preview_{ep.id}_v{ep.version}.mp4"
    if not out_file.is_file():
        candidates = sorted(settings.cache_dir.glob(f"preview_{ep.id}_v*.mp4"), reverse=True)
        if not candidates:
            raise HTTPException(status_code=404, detail="No rendered preview available yet")
        out_file = candidates[0]
    return FileResponse(str(out_file), media_type="video/mp4")


# === Media Assets (Music, Memes, SFX, Background Images) ===

@router.get("/assets", response_model=List[MediaAssetOut])
def list_media_assets(asset_type: Optional[str] = None, category: Optional[str] = None, db: Session = Depends(get_db)):
    q = db.query(MediaAsset)
    if asset_type:
        q = q.filter(MediaAsset.asset_type == asset_type)
    if category:
        q = q.filter(MediaAsset.category == category)
    return q.order_by(MediaAsset.created_at.desc()).all()


@router.post("/assets/upload", response_model=MediaAssetOut, status_code=201)
async def upload_media_asset(
    file: UploadFile = File(...),
    asset_type: str = Form(...),
    name: str = Form(""),
    category: str = Form("general"),
    mood: str = Form(""),
    license_type: str = Form("user_owned"),
    attribution: str = Form(""),
    db: Session = Depends(get_db),
):
    sub_map = {"music": "music", "meme": "memes", "sfx": "sfx", "image": "images", "video_overlay": "video_overlays"}
    sub = sub_map.get(asset_type)
    if not sub:
        raise HTTPException(status_code=400, detail=f"Unsupported asset_type: {asset_type}")
    safe = f"{uuid.uuid4().hex[:8]}_{sanitize_filename(file.filename or 'asset')}"
    dest = settings.assets_dir / sub / safe
    with open(dest, "wb") as out:
        shutil.copyfileobj(file.file, out)

    asset = MediaAsset(
        asset_type=asset_type,
        name=name.strip() or Path(file.filename or safe).stem,
        category=category,
        mood=mood,
        file_path=str(dest),
        duration=0.0,
        source="user_upload",
        license_information={"license_type": license_type, "attribution": attribution},
        asset_metadata={"original_filename": file.filename},
    )
    db.add(asset)
    db.commit()
    db.refresh(asset)
    return asset


@router.post("/assets/import-url", response_model=MediaAssetOut, status_code=201)
def import_music_from_url(payload: Dict[str, Any], db: Session = Depends(get_db)):
    """Download an authorized YouTube / YT Music / audio URL into the Music Library via yt-dlp + FFmpeg."""
    url = str(payload.get("url") or "").strip()
    if not url or not url.startswith(("http://", "https://")):
        raise HTTPException(status_code=400, detail="Provide a valid http/https YouTube or YT Music URL")
    category = str(payload.get("category") or "general").strip()
    mood = str(payload.get("mood") or "background").strip()
    name_override = str(payload.get("name") or "").strip()

    try:
        import yt_dlp  # type: ignore
    except ImportError as exc:
        raise HTTPException(status_code=500, detail=f"yt-dlp unavailable: {exc}")

    from app.integrations.source_adapters import resolve_yt_dlp_base_opts

    track_uid = uuid.uuid4().hex[:8]
    out_tmpl = str(settings.assets_dir / "music" / f"ytm_{track_uid}_%(title).50s.%(ext)s")
    ydl_opts: Dict[str, Any] = {
        **resolve_yt_dlp_base_opts(),
        "outtmpl": out_tmpl,
        "format": "bestaudio/best",
        "postprocessors": [
            {
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "192",
            }
        ],
    }

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)
            title = name_override or info.get("title") or f"YT_Music_{track_uid}"
            dur = float(info.get("duration") or 0.0)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Failed downloading audio from URL: {str(exc)[:220]}")

    matches = sorted((settings.assets_dir / "music").glob(f"ytm_{track_uid}_*"))
    if not matches:
        raise HTTPException(status_code=500, detail="Audio extracted file not found after download")
    dest = matches[0]

    asset = MediaAsset(
        asset_type="music",
        name=title[:120],
        category=category,
        mood=mood,
        file_path=str(dest),
        duration=dur,
        source="youtube_music_url",
        license_information={"license_type": "User-provided URL (verify creator rights)", "source_url": url},
        asset_metadata={"instrumental": True, "has_vocals": False, "source_url": url},
    )
    db.add(asset)
    db.commit()
    db.refresh(asset)
    return asset


@router.get("/assets/{asset_id}/file")
def serve_asset_file(asset_id: str, db: Session = Depends(get_db)):
    asset = db.query(MediaAsset).filter(MediaAsset.id == asset_id).first()
    if not asset or not Path(asset.file_path).is_file():
        raise HTTPException(status_code=404, detail="Asset file not found")
    return FileResponse(asset.file_path)


@router.delete("/assets/{asset_id}")
def delete_asset(asset_id: str, db: Session = Depends(get_db)):
    asset = db.query(MediaAsset).filter(MediaAsset.id == asset_id).first()
    if not asset:
        raise HTTPException(status_code=404, detail="Asset not found")
    db.delete(asset)
    db.commit()
    return {"deleted": True, "asset_id": asset_id}


# === Batch Export Queue ===

def _run_export_worker(export_id: str, cancel_event: threading.Event) -> None:
    t0 = time.monotonic()

    def _broadcast(status: str, progress: float, speed: str = "", eta: Optional[float] = None, err: Optional[str] = None):
        ws_manager.broadcast_threadsafe(
            "export_progress",
            {
                "job_id": export_id,
                "status": status,
                "progress": round(progress, 1),
                "render_speed": speed,
                "eta_seconds": eta,
                "error_message": err,
            },
        )

    try:
        with SessionLocal() as db:
            exp = db.query(ExportJob).filter(ExportJob.id == export_id).first()
            if not exp:
                return
            ep = db.query(EditingProject).filter(EditingProject.id == exp.editing_project_id).first()
            clip = db.query(Clip).filter(Clip.id == ep.clip_id).first() if ep else None
            video = db.query(Video).filter(Video.id == clip.video_id).first() if clip else None
            if not ep or not clip or not video or not video.file_path or not Path(video.file_path).is_file():
                exp.status = "failed"
                exp.error_message = "Source video or editing project unavailable."
                exp.completed_at = datetime.now(timezone.utc)
                db.commit()
                _broadcast("failed", 0.0, err=exp.error_message)
                return

            exp.status = "rendering"
            exp.progress = 2.0
            db.commit()
            _broadcast("rendering", 2.0)

            edit_cfg = dict(ep.edit_configuration or {})
            opts = dict(exp.export_options or {})
            edit_cfg["aspect_ratio"] = exp.aspect_ratio
            if opts.get("editing_style"):
                presets = get_editing_presets()
                p = presets.get(opts["editing_style"])
                if p:
                    edit_cfg["editing_style"] = opts["editing_style"]
                    edit_cfg.setdefault("captions", {})["preset_id"] = p["caption_preset"]

            src_path, c_start, c_end, segs, face_tracks, src_w, src_h, has_audio = _resolve_clip_media(db, clip, video)
            mus_id = (edit_cfg.get("audio") or {}).get("music_asset_id")
            mus_asset = db.query(MediaAsset).filter(MediaAsset.id == mus_id).first() if mus_id else None
            out_path = Path(exp.output_path)
            res_str = exp.resolution
            custom_w = opts.get("custom_width")
            custom_h = opts.get("custom_height")
            codec = exp.codec
            fps = exp.fps
            v_bit = opts.get("video_bitrate", "8M")
            a_bit = opts.get("audio_bitrate", "192k")
            a_norm = bool(opts.get("audio_normalize", True))
            mus_path = Path(mus_asset.file_path) if mus_asset else None
            memes = edit_cfg.get("memes") or []

        last_update = [0.0]

        def _on_prog(pct: float, speed_str: str):
            now_m = time.monotonic()
            if now_m - last_update[0] < 0.35 and pct < 100.0:
                return
            last_update[0] = now_m
            elapsed = max(0.1, now_m - t0)
            eta = round(elapsed * ((100.0 - pct) / max(1.0, pct)), 1) if pct > 3 else None
            with SessionLocal() as db2:
                e2 = db2.query(ExportJob).filter(ExportJob.id == export_id).first()
                if e2:
                    e2.progress = round(pct, 1)
                    e2.render_speed = speed_str
                    e2.eta_seconds = eta
                    db2.commit()
            _broadcast("rendering", pct, speed_str, eta)

        render_editing_project(
            source_video_path=src_path,
            source_width=src_w,
            source_height=src_h,
            has_audio=has_audio,
            clip_start=c_start,
            clip_end=c_end,
            edit_cfg=edit_cfg,
            transcript_segments=segs,
            face_tracks=face_tracks,
            output_path=out_path,
            resolution=res_str,
            custom_width=custom_w,
            custom_height=custom_h,
            codec=codec,
            fps=fps,
            video_bitrate=v_bit,
            audio_bitrate=a_bit,
            audio_normalize=a_norm,
            music_file_path=mus_path,
            meme_overlays=memes,
            on_progress=_on_prog,
            cancel_check=cancel_event.is_set,
        )

        with SessionLocal() as db:
            exp = db.query(ExportJob).filter(ExportJob.id == export_id).first()
            if exp:
                exp.status = "completed"
                exp.progress = 100.0
                exp.eta_seconds = 0.0
                exp.completed_at = datetime.now(timezone.utc)
                db.commit()
        _broadcast("completed", 100.0)
    except InterruptedError:
        with SessionLocal() as db:
            exp = db.query(ExportJob).filter(ExportJob.id == export_id).first()
            if exp:
                exp.status = "cancelled"
                exp.completed_at = datetime.now(timezone.utc)
                db.commit()
        _broadcast("cancelled", 0.0)
    except Exception as exc:
        logger.exception("Export job %s failed: %s", export_id, exc)
        with SessionLocal() as db:
            exp = db.query(ExportJob).filter(ExportJob.id == export_id).first()
            if exp:
                exp.status = "failed"
                exp.error_message = str(exc)
                exp.completed_at = datetime.now(timezone.utc)
                db.commit()
        _broadcast("failed", 0.0, err=str(exc))


@router.post("/exports", response_model=List[ExportJobOut], status_code=202)
def enqueue_batch_exports(payload: BatchExportRequest, db: Session = Depends(get_db)):
    created_jobs: List[ExportJob] = []
    for idx, item in enumerate(payload.items, 1):
        ep = db.query(EditingProject).filter(EditingProject.id == item.editing_project_id).first()
        if not ep:
            raise HTTPException(status_code=404, detail=f"Editing project not found: {item.editing_project_id}")

        out_dir = validate_safe_path(item.output_dir) if item.output_dir else settings.exports_dir
        out_dir.mkdir(parents=True, exist_ok=True)
        ratio_tag = item.aspect_ratio.replace(":", "x")
        title_slug = sanitize_filename(ep.title.replace(" ", "_"), "Clip")[:45].strip("_") or "Clip"
        style_val = item.editing_style or (ep.edit_configuration or {}).get("editing_style", "normal")
        try:
            rendered_name = item.filename_template.format(
                title=title_slug,
                ratio=ratio_tag,
                style=style_val,
                index=f"{idx:02d}",
            )
        except Exception:
            rendered_name = f"{title_slug}_{ratio_tag}_{idx:02d}"
        safe_name = sanitize_filename(f"{rendered_name}_{uuid.uuid4().hex[:4]}.{item.format}")
        out_path = out_dir / safe_name

        job = ExportJob(
            editing_project_id=ep.id,
            output_path=str(out_path),
            format=item.format,
            codec=item.codec,
            resolution=item.resolution,
            aspect_ratio=item.aspect_ratio,
            fps=item.fps,
            export_options=item.model_dump(),
            status="waiting",
            progress=0.0,
        )
        db.add(job)
        created_jobs.append(job)

    db.commit()
    for job in created_jobs:
        db.refresh(job)
        job_manager.submit(job.id, lambda ev, jid=job.id: _run_export_worker(jid, ev))
    return created_jobs


@router.get("/exports", response_model=List[ExportJobOut])
def list_exports(db: Session = Depends(get_db)):
    return db.query(ExportJob).order_by(ExportJob.created_at.desc()).limit(200).all()


@router.get("/exports/{job_id}", response_model=ExportJobOut)
def get_export(job_id: str, db: Session = Depends(get_db)):
    job = db.query(ExportJob).filter(ExportJob.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Export job not found")
    return job


@router.post("/exports/{job_id}/cancel")
def cancel_export(job_id: str, db: Session = Depends(get_db)):
    job = db.query(ExportJob).filter(ExportJob.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Export job not found")
    signalled = job_manager.request_cancel(job_id)
    if job.status in ("waiting", "processing", "rendering") and not signalled:
        job.status = "cancelled"
        job.completed_at = datetime.now(timezone.utc)
        db.commit()
    return {"cancelled": True, "job_id": job_id}


@router.post("/exports/{job_id}/retry", response_model=ExportJobOut)
def retry_export(job_id: str, db: Session = Depends(get_db)):
    job = db.query(ExportJob).filter(ExportJob.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Export job not found")
    job.status = "waiting"
    job.progress = 0.0
    job.error_message = None
    job.completed_at = None
    db.commit()
    db.refresh(job)
    job_manager.submit(job.id, lambda ev, jid=job.id: _run_export_worker(jid, ev))
    return job
