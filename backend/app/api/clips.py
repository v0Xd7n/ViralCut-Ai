from __future__ import annotations

import uuid
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.api.videos import stream_file_range
from app.core.config import settings
from app.core.security import sanitize_filename, validate_safe_path
from app.database.session import get_db
from app.models.db_models import Clip, DetectedMoment, TranscriptSegment, Video, VideoAnalysisCache
from app.schemas.common import (
    ClipOut,
    DirectClipImportRequest,
    GenerateClipRequest,
    MashupPlanOut,
    MashupPlanPartOut,
    MergeClipsRequest,
)
from app.services.video_service import get_or_default_project, import_local_videos
from app.video.ffmpeg_service import ffmpeg_service

router = APIRouter(tags=["clips"])


@router.post("/moments/{moment_id}/generate-clip", response_model=ClipOut, status_code=201)
def generate_clip_from_moment(
    moment_id: str,
    payload: GenerateClipRequest,
    db: Session = Depends(get_db),
):
    moment = db.query(DetectedMoment).filter(DetectedMoment.id == moment_id).first()
    if not moment:
        raise HTTPException(status_code=404, detail="Detected moment not found")
    video = db.query(Video).filter(Video.id == moment.video_id).first()
    if not video or not video.file_path or not Path(video.file_path).is_file():
        raise HTTPException(status_code=400, detail="Source video file missing on disk")

    story_parts = (moment.speaker_info or {}).get("story_parts") or []
    use_story_parts = (
        len(story_parts) >= 2
        and payload.duration_preset is None
        and (payload.start_time is None or abs(payload.start_time - moment.start_time) < 0.05)
        and (payload.end_time is None or abs(payload.end_time - moment.end_time) < 0.05)
    )

    clip_id = str(uuid.uuid4())
    safe_base = sanitize_filename(payload.name or moment.suggested_title or f"clip_{clip_id[:6]}")
    out_file = settings.clips_dir / f"{clip_id}_{safe_base}_{payload.variation_type}.mp4"
    thumb_file = settings.thumbnails_dir / f"clip_{clip_id}.jpg"
    bundle = None

    if use_story_parts:
        max_v_dur = video.duration if video.duration > 0 else 86400.0
        spans = [
            (
                round(max(0.0, min(max_v_dur - 0.5, float(p["start_time"]))), 3),
                round(min(max_v_dur, max(float(p["start_time"]) + 0.4, float(p["end_time"]))), 3),
            )
            for p in story_parts
        ]
        ffmpeg_service.extract_and_merge_clips(Path(video.file_path), out_file, spans, has_audio=video.has_audio)
        try:
            probed = ffmpeg_service.probe_video(out_file)
            actual_dur = probed.duration if probed.duration > 0 else sum(e - s for s, e in spans)
        except Exception:
            actual_dur = sum(e - s for s, e in spans)
        start_t, end_t = 0.0, round(actual_dur, 3)

        full_segs = (
            db.query(TranscriptSegment)
            .filter(TranscriptSegment.video_id == video.id)
            .order_by(TranscriptSegment.start_time.asc())
            .all()
        )
        ft_row = (
            db.query(VideoAnalysisCache)
            .filter(VideoAnalysisCache.video_id == video.id, VideoAnalysisCache.artifact_type == "face_tracks")
            .first()
        )
        full_tracks = ft_row.payload if ft_row and isinstance(ft_row.payload, list) else []
        bundle = _slice_merged_bundle(spans, full_segs, full_tracks)
    else:
        start_t = payload.start_time if payload.start_time is not None else moment.start_time
        end_t = payload.end_time if payload.end_time is not None else moment.end_time
        if payload.duration_preset is not None:
            end_t = min(video.duration or (start_t + payload.duration_preset), start_t + payload.duration_preset)
        start_t = max(0.0, start_t)
        end_t = min(video.duration if video.duration > 0 else end_t, max(start_t + 0.5, end_t))
        ffmpeg_service.extract_clip(Path(video.file_path), out_file, start_t, end_t, reencode=True)

    try:
        ffmpeg_service.generate_thumbnail(out_file, thumb_file, timestamp=min(0.5, (end_t - start_t) * 0.25))
        thumb_str = str(thumb_file)
    except Exception:
        thumb_str = video.thumbnail_path

    clip = Clip(
        id=clip_id,
        moment_id=moment.id,
        video_id=video.id,
        project_id=video.project_id,
        name=payload.name or moment.suggested_title or f"{moment.primary_category} Clip",
        start_time=round(start_t, 3),
        end_time=round(end_t, 3),
        duration=round(end_t - start_t, 3),
        aspect_ratio=payload.aspect_ratio,
        variation_type=payload.variation_type,
        opening_style=payload.opening_style,
        status="ready",
        source_file=str(out_file),
        thumbnail_path=thumb_str,
    )
    db.add(clip)
    if bundle is not None:
        db.add(VideoAnalysisCache(video_id=video.id, artifact_type=f"clip_bundle:{clip_id}", payload=bundle))
    db.commit()
    db.refresh(clip)
    return clip


def _slice_merged_bundle(
    parts_spans: List[tuple[float, float]],
    full_segs: List[TranscriptSegment],
    full_tracks: List[dict],
) -> dict:
    """Remap transcript word timestamps and face tracks across stitched clip parts onto 0..total_dur."""
    remapped_segs: List[dict] = []
    remapped_tracks: List[dict] = []
    out_parts: List[dict] = []
    offset = 0.0

    for p_start, p_end in parts_spans:
        p_dur = max(0.3, p_end - p_start)
        shift = offset - p_start
        out_parts.append({"start": round(p_start, 3), "end": round(p_end, 3), "offset": round(offset, 3)})

        for s in full_segs:
            if s.end_time < p_start or s.start_time > p_end:
                continue
            words_remapped = []
            for w in (s.words or []):
                ws, we = float(w["start"]), float(w["end"])
                if we >= p_start and ws <= p_end:
                    nw = dict(w)
                    nw["start"] = round(offset + max(0.0, ws - p_start), 3)
                    nw["end"] = round(offset + max(0.05, min(p_dur, we - p_start)), 3)
                    words_remapped.append(nw)
            st_new = round(offset + max(0.0, s.start_time - p_start), 3)
            en_new = round(offset + max(0.05, min(p_dur, s.end_time - p_start)), 3)
            txt = " ".join(w["word"] for w in words_remapped).strip() if words_remapped else s.text
            if en_new > st_new and txt:
                remapped_segs.append(
                    {
                        "start_time": st_new,
                        "end_time": en_new,
                        "text": txt,
                        "words": words_remapped,
                        "language": s.language,
                        "confidence": s.confidence,
                        "speaker_id": s.speaker_id,
                    }
                )

        for ft in full_tracks:
            t = float(ft.get("time", -1.0))
            if p_start - 0.3 <= t <= p_end + 0.3 and ft.get("faces"):
                ft_new = dict(ft)
                ft_new["time"] = round(max(offset, min(offset + p_dur, t + shift)), 3)
                remapped_tracks.append(ft_new)

        offset += p_dur

    remapped_tracks.sort(key=lambda x: x["time"])
    return {
        "is_merged": True,
        "parts": out_parts,
        "segments": remapped_segs,
        "face_tracks": remapped_tracks,
    }


@router.post("/videos/{video_id}/suggest-mashup", response_model=MashupPlanOut)
def suggest_smart_mashup(video_id: str, db: Session = Depends(get_db)):
    """Suggest a cohesive Hook + Highlights + Climax multi-part mashup from distinct parts of the video."""
    video = db.query(Video).filter(Video.id == video_id).first()
    if not video:
        raise HTTPException(status_code=404, detail="Video not found")

    moments = (
        db.query(DetectedMoment)
        .filter(DetectedMoment.video_id == video_id, DetectedMoment.is_rejected == False)  # noqa: E712
        .order_by(DetectedMoment.viral_score.desc())
        .all()
    )
    if not moments:
        raise HTTPException(status_code=400, detail="No detected moments found for this video yet")

    # Part 1: Best punchy Hook (6s-9s)
    hook_src = max(moments, key=lambda m: (m.hook_strength, m.viral_score))
    h_start = round(hook_src.start_time, 2)
    h_end = round(min(hook_src.end_time, h_start + 8.5), 2)
    if h_end - h_start < 3.0:
        h_end = round(hook_src.end_time, 2)

    chosen_parts: List[MashupPlanPartOut] = [
        MashupPlanPartOut(
            moment_id=hook_src.id,
            start_time=h_start,
            end_time=h_end,
            duration=round(h_end - h_start, 2),
            role="HOOK",
            viral_score=hook_src.viral_score,
            label=hook_src.suggested_hook or hook_src.suggested_title or "Opening Hook",
            transcript=(hook_src.transcript or "")[:160],
        )
    ]

    # Subsequent parts: non-overlapping peaks from distinct parts of the video, targeting ~30-42s total
    total_dur = h_end - h_start
    for m in moments:
        if len(chosen_parts) >= 4 or total_dur >= 38.0:
            break
        # Require >= 8s separation from any already chosen span so parts come from different video regions
        if any(max(m.start_time, p.start_time - 8.0) < min(m.end_time, p.end_time + 8.0) for p in chosen_parts):
            continue
        p_dur_max = 12.0 if len(chosen_parts) < 3 else 10.0
        if m.duration <= p_dur_max:
            ps, pe = round(m.start_time, 2), round(m.end_time, 2)
        else:
            # Take core middle/peak portion rather than raw full window
            mid = (m.start_time + m.end_time) * 0.5
            ps = round(max(m.start_time, mid - p_dur_max * 0.5), 2)
            pe = round(min(m.end_time, ps + p_dur_max), 2)
        role = "CLIMAX" if len(chosen_parts) >= 2 and m.emotional_intensity >= 65 else "HIGHLIGHT"
        chosen_parts.append(
            MashupPlanPartOut(
                moment_id=m.id,
                start_time=ps,
                end_time=pe,
                duration=round(pe - ps, 2),
                role=role,
                viral_score=m.viral_score,
                label=m.suggested_title or m.primary_category.replace("_", " ").title(),
                transcript=(m.transcript or "")[:160],
            )
        )
        total_dur += pe - ps

    return MashupPlanOut(
        video_id=video_id,
        title=f"{(hook_src.suggested_title or video.filename)[:42]} (Viral Mashup)",
        total_duration=round(sum(p.duration for p in chosen_parts), 2),
        parts=chosen_parts,
    )


@router.post("/clips/merge-moments", response_model=ClipOut, status_code=201)
def merge_parts_into_clip(payload: MergeClipsRequest, db: Session = Depends(get_db)):
    """Select multiple moments/timestamps from different parts of a video, merge them, and save as one clip."""
    video = db.query(Video).filter(Video.id == payload.video_id).first()
    if not video or not video.file_path or not Path(video.file_path).is_file():
        raise HTTPException(status_code=400, detail="Source video file missing on disk")

    max_v_dur = video.duration if video.duration > 0 else 86400.0
    spans: List[tuple[float, float]] = []
    primary_moment_id: Optional[str] = None
    for part in payload.parts:
        s = max(0.0, min(max_v_dur - 0.5, float(part.start_time)))
        e = min(max_v_dur, max(s + 0.4, float(part.end_time)))
        spans.append((round(s, 3), round(e, 3)))
        if not primary_moment_id and part.moment_id:
            primary_moment_id = part.moment_id

    clip_id = str(uuid.uuid4())
    clip_name = (payload.name or f"Merged Highlight ({len(spans)} parts)").strip()
    safe_base = sanitize_filename(clip_name[:64] or f"merged_{clip_id[:6]}")
    out_file = settings.clips_dir / f"{clip_id}_{safe_base}_{payload.variation_type}.mp4"
    thumb_file = settings.thumbnails_dir / f"clip_{clip_id}.jpg"

    ffmpeg_service.extract_and_merge_clips(
        Path(video.file_path), out_file, spans, has_audio=video.has_audio
    )
    try:
        probed = ffmpeg_service.probe_video(out_file)
        actual_dur = probed.duration if probed.duration > 0 else sum(e - s for s, e in spans)
    except Exception:
        actual_dur = sum(e - s for s, e in spans)

    try:
        ffmpeg_service.generate_thumbnail(out_file, thumb_file, timestamp=min(0.5, actual_dur * 0.2))
        thumb_str = str(thumb_file)
    except Exception:
        thumb_str = video.thumbnail_path

    # Build remapped captions & face tracks across the stitched parts so Editor/Export match 1:1
    full_segs = (
        db.query(TranscriptSegment)
        .filter(TranscriptSegment.video_id == video.id)
        .order_by(TranscriptSegment.start_time.asc())
        .all()
    )
    ft_row = (
        db.query(VideoAnalysisCache)
        .filter(VideoAnalysisCache.video_id == video.id, VideoAnalysisCache.artifact_type == "face_tracks")
        .first()
    )
    full_tracks = ft_row.payload if ft_row and isinstance(ft_row.payload, list) else []
    bundle = _slice_merged_bundle(spans, full_segs, full_tracks)

    clip = Clip(
        id=clip_id,
        moment_id=primary_moment_id,
        video_id=video.id,
        project_id=video.project_id,
        name=clip_name,
        start_time=0.0,
        end_time=round(actual_dur, 3),
        duration=round(actual_dur, 3),
        aspect_ratio=payload.aspect_ratio,
        variation_type=payload.variation_type,
        opening_style=payload.opening_style,
        status="ready",
        source_file=str(out_file),
        thumbnail_path=thumb_str,
    )
    db.add(clip)
    db.add(VideoAnalysisCache(video_id=video.id, artifact_type=f"clip_bundle:{clip_id}", payload=bundle))
    db.commit()
    db.refresh(clip)
    return clip


@router.post("/clips/import-direct", response_model=ClipOut, status_code=201)
def import_clip_directly(payload: DirectClipImportRequest, db: Session = Depends(get_db)):
    """Allow users to jump straight into the Clip Editor with an already-cut clip without AI analysis."""
    p = validate_safe_path(payload.file_path, must_exist=True)
    imported, errors = import_local_videos(db, [str(p)], payload.project_id)
    if not imported:
        raise HTTPException(status_code=400, detail=errors[0]["error"] if errors else "Import failed")
    vid = imported[0]
    clip = Clip(
        id=str(uuid.uuid4()),
        moment_id=None,
        video_id=vid.id,
        project_id=vid.project_id,
        name=payload.name or p.stem,
        start_time=0.0,
        end_time=vid.duration,
        duration=vid.duration,
        aspect_ratio=payload.aspect_ratio,
        variation_type="clean",
        opening_style="chronological",
        status="ready",
        source_file=vid.file_path,
        thumbnail_path=vid.thumbnail_path,
    )
    db.add(clip)
    db.commit()
    db.refresh(clip)
    return clip


@router.post("/clips/{clip_id}/variations", response_model=List[ClipOut], status_code=201)
def create_clip_variations(
    clip_id: str,
    variations: Optional[List[str]] = None,
    db: Session = Depends(get_db),
):
    base = db.query(Clip).filter(Clip.id == clip_id).first()
    if not base:
        raise HTTPException(status_code=404, detail="Base clip not found")
    target_vars = variations or ["clean", "fast_paced", "meme", "cinematic", "podcast"]
    created: List[Clip] = []
    for var_type in target_vars:
        if var_type == base.variation_type:
            continue
        new_id = str(uuid.uuid4())
        c = Clip(
            id=new_id,
            moment_id=base.moment_id,
            video_id=base.video_id,
            project_id=base.project_id,
            name=f"{base.name} ({var_type.replace('_', ' ').title()})",
            start_time=base.start_time,
            end_time=base.end_time,
            duration=base.duration,
            aspect_ratio=base.aspect_ratio,
            variation_type=var_type,
            opening_style=base.opening_style,
            status="ready",
            source_file=base.source_file,
            thumbnail_path=base.thumbnail_path,
        )
        db.add(c)
        created.append(c)
    db.commit()
    for c in created:
        db.refresh(c)
    return created


@router.get("/clips", response_model=List[ClipOut])
def list_clips(
    project_id: Optional[str] = None,
    video_id: Optional[str] = None,
    moment_id: Optional[str] = None,
    db: Session = Depends(get_db),
):
    q = db.query(Clip)
    if project_id:
        q = q.filter(Clip.project_id == project_id)
    if video_id:
        q = q.filter(Clip.video_id == video_id)
    if moment_id:
        q = q.filter(Clip.moment_id == moment_id)
    return q.order_by(Clip.created_at.desc()).all()


@router.get("/clips/{clip_id}", response_model=ClipOut)
def get_clip(clip_id: str, db: Session = Depends(get_db)):
    c = db.query(Clip).filter(Clip.id == clip_id).first()
    if not c:
        raise HTTPException(status_code=404, detail="Clip not found")
    return c


@router.get("/clips/{clip_id}/stream")
def stream_clip(clip_id: str, request: Request, db: Session = Depends(get_db)):
    c = db.query(Clip).filter(Clip.id == clip_id).first()
    if not c or not c.source_file:
        raise HTTPException(status_code=404, detail="Clip media missing")
    return stream_file_range(Path(c.source_file), request)


@router.get("/clips/{clip_id}/thumbnail")
def get_clip_thumbnail(clip_id: str, db: Session = Depends(get_db)):
    c = db.query(Clip).filter(Clip.id == clip_id).first()
    if not c or not c.thumbnail_path or not Path(c.thumbnail_path).is_file():
        raise HTTPException(status_code=404, detail="Clip thumbnail missing")
    return FileResponse(c.thumbnail_path, media_type="image/jpeg")
