from __future__ import annotations

import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File
from fastapi.responses import PlainTextResponse
from sqlalchemy.orm import Session

from app.ai.classification.moment_detector import moment_detector
from app.ai.diarization.speaker_diarizer import speaker_diarizer
from app.ai.emotion.audio_analyzer import audio_event_analyzer
from app.ai.recommendations.title_studio import generate_titles_and_hooks
from app.ai.transcription.transcriber import (
    parse_srt_or_vtt,
    segments_to_srt,
    segments_to_vtt,
    speech_transcriber,
)
from app.ai.vision.visual_analyzer import visual_analyzer
from app.core.config import settings
from app.core.logging import logger
from app.core.ws_manager import ws_manager
from app.database.session import SessionLocal, get_db
from app.models.db_models import (
    AnalysisJob,
    CreatorProfile,
    DetectedMoment,
    TranscriptSegment,
    UserFeedback,
    Video,
    VideoAnalysisCache,
)
from app.schemas.common import (
    AnalysisJobOut,
    AnalysisStartRequest,
    DetectedMomentOut,
    FeedbackCreate,
    MomentUpdate,
    TranscriptSegmentOut,
    TranscriptSegmentUpdate,
)
from app.video.ffmpeg_service import ffmpeg_service
from app.workers.job_manager import job_manager

router = APIRouter(tags=["analysis"])


def _upsert_cache(db: Session, video_id: str, artifact_type: str, payload: Any) -> None:
    row = (
        db.query(VideoAnalysisCache)
        .filter(VideoAnalysisCache.video_id == video_id, VideoAnalysisCache.artifact_type == artifact_type)
        .first()
    )
    if row:
        row.payload = payload
    else:
        db.add(VideoAnalysisCache(video_id=video_id, artifact_type=artifact_type, payload=payload))
    db.commit()


def _get_cache(db: Session, video_id: str, artifact_type: str) -> Any:
    row = (
        db.query(VideoAnalysisCache)
        .filter(VideoAnalysisCache.video_id == video_id, VideoAnalysisCache.artifact_type == artifact_type)
        .first()
    )
    return row.payload if row else None


def _compute_job_timing(job: AnalysisJob) -> tuple[float, Optional[float]]:
    if not job.started_at:
        return 0.0, None
    start_dt = job.started_at if job.started_at.tzinfo else job.started_at.replace(tzinfo=timezone.utc)
    end_ref = (
        (job.completed_at if job.completed_at.tzinfo else job.completed_at.replace(tzinfo=timezone.utc))
        if job.completed_at
        else datetime.now(timezone.utc)
    )
    elapsed = max(0.0, round((end_ref - start_dt).total_seconds(), 1))
    if job.status == "completed":
        return elapsed, 0.0
    if job.status == "running" and job.progress >= 3.0:
        eta = max(0.0, round(elapsed * ((100.0 - job.progress) / job.progress), 1))
        return elapsed, eta
    return elapsed, None


def _serialize_analysis_job(job: AnalysisJob) -> AnalysisJobOut:
    elapsed, eta = _compute_job_timing(job)
    return AnalysisJobOut(
        id=job.id,
        video_id=job.video_id,
        status=job.status,
        progress=job.progress,
        current_stage=job.current_stage,
        analysis_mode=job.analysis_mode,
        creator_profile_id=job.creator_profile_id,
        config=job.config,
        logs=job.logs,
        started_at=job.started_at,
        completed_at=job.completed_at,
        error_message=job.error_message,
        created_at=job.created_at,
        elapsed_seconds=elapsed,
        eta_seconds=eta,
    )


def _run_analysis_worker(job_id: str, cancel_event: threading.Event) -> None:
    update_lock = threading.Lock()
    t_start = time.monotonic()
    highest_pct = [0.0]

    def _update(progress: float, stage: str, log_msg: Optional[str] = None, status: str = "running"):
        with update_lock:
            pct = max(highest_pct[0], min(100.0, round(progress, 1)))
            highest_pct[0] = pct
            elapsed_sec = round(time.monotonic() - t_start, 1)
            eta_sec = (
                0.0
                if status == "completed"
                else (round(elapsed_sec * ((100.0 - pct) / pct), 1) if status == "running" and pct >= 3.0 else None)
            )
            with SessionLocal() as db:
                job = db.query(AnalysisJob).filter(AnalysisJob.id == job_id).first()
                if not job:
                    return
                job.status = status
                job.progress = pct
                job.current_stage = stage
                if log_msg:
                    logs = list(job.logs or [])
                    logs.append(f"[{datetime.now().strftime('%H:%M:%S')}] {log_msg}")
                    job.logs = logs[-150:]
                db.commit()
                ws_manager.broadcast_threadsafe(
                    "analysis_progress",
                    {
                        "job_id": job_id,
                        "video_id": job.video_id,
                        "status": status,
                        "progress": job.progress,
                        "stage": stage,
                        "log": f"[{datetime.now().strftime('%H:%M:%S')}] {log_msg}" if log_msg else None,
                        "elapsed_seconds": elapsed_sec,
                        "eta_seconds": eta_sec,
                    },
                )

    def _check_cancel():
        return cancel_event.is_set()

    with SessionLocal() as db:
        job = db.query(AnalysisJob).filter(AnalysisJob.id == job_id).first()
        if not job:
            return
        video = db.query(Video).filter(Video.id == job.video_id).first()
        if not video or not video.file_path or not Path(video.file_path).is_file():
            job.status = "failed"
            job.error_message = "Local video file unavailable for analysis."
            job.completed_at = datetime.now(timezone.utc)
            db.commit()
            return
        job.started_at = datetime.now(timezone.utc)
        video.processing_status = "analyzing"
        db.commit()
        video_id = video.id
        video_path = Path(video.file_path)
        video_duration = video.duration
        has_audio = video.has_audio
        mode = job.analysis_mode
        cfg = dict(job.config or {})

    try:
        _update(5.0, "preparing_audio", f"Starting {mode} analysis on {video_path.name}")
        wav_path = settings.cache_dir / f"{video_id}_16k.wav"

        if _check_cancel():
            raise InterruptedError("Cancelled")

        # Stage 1: Audio extraction (needed before transcription/audio events)
        segments_data: List[Dict[str, Any]] = []
        audio_events_data: List[Dict[str, Any]] = []
        audio_res: Dict[str, Any] = {"events": [], "energy_curve": [], "mean_rms": 0.0}

        if has_audio and not wav_path.is_file():
            _update(12.0, "extracting_audio", "Extracting mono 16kHz PCM audio track...")
            ffmpeg_service.extract_audio_wav(video_path, wav_path, sample_rate=16000)

        if _check_cancel():
            raise InterruptedError("Cancelled")

        # Stage 2: Fast single-pass Audio + Hardware Vision/Scene analysis (zero CPU contention with Whisper)
        from concurrent.futures import ThreadPoolExecutor

        _update(18.0, "visual_and_scenes", "Running fast audio events, scene cuts, and YuNet face tracking...")
        sample_interval = float(cfg.get("frame_sample_interval_sec", 1.5))

        def _on_vis_prog(frac: float, msg: Optional[str]):
            _update(18.0 + frac * 18.0, "visual_and_scenes", msg)

        with ThreadPoolExecutor(max_workers=2) as pool:
            fut_audio = pool.submit(audio_event_analyzer.analyze, wav_path) if has_audio else None
            fut_vis_scenes = pool.submit(
                visual_analyzer.analyze_with_scenes, video_path, sample_interval, _check_cancel, _on_vis_prog
            )
            audio_res = fut_audio.result() if fut_audio else {"events": [], "energy_curve": [], "mean_rms": 0.0}
            audio_events_data = audio_res.get("events", [])
            vis_res = fut_vis_scenes.result()
            scenes = vis_res.get("scenes", [])

        _update(36.0, "audio_events", f"[Audio] Detected {len(audio_events_data)} audio reaction/energy event(s).")
        _update(38.0, "scene_detection", f"[Scenes] Detected {len(scenes)} scene cut(s) ({vis_res.get('engine', 'fast')}).")
        _update(40.0, "visual_analysis", f"[Vision] Completed: {len(vis_res.get('face_tracks', []))} face-tracked samples.")

        # Stage 3: Uncontended GPU Batched Whisper Transcription (10-min batches)
        def _on_tr_prog(frac: float, msg: Optional[str]):
            _update(42.0 + frac * 38.0, "transcribing", msg)

        if has_audio:
            with SessionLocal() as db:
                existing_segs = (
                    db.query(TranscriptSegment)
                    .filter(TranscriptSegment.video_id == video_id)
                    .order_by(TranscriptSegment.start_time.asc())
                    .all()
                )
                if existing_segs:
                    segments_data = [
                        {
                            "start_time": s.start_time,
                            "end_time": s.end_time,
                            "text": s.text,
                            "words": s.words,
                            "language": s.language,
                            "confidence": s.confidence,
                            "speaker_id": s.speaker_id,
                        }
                        for s in existing_segs
                    ]

            if not segments_data:
                _update(42.0, "transcribing", "Loading GPU batched Whisper engine...")
                beam_val = 1 if cfg.get("speed_preset", "turbo") == "turbo" else 5
                chunk_sec = float(cfg.get("chunk_minutes", 10.0)) * 60.0
                p_workers = int(cfg.get("parallel_workers", 3))
                tr_res = speech_transcriber.transcribe(
                    wav_path,
                    model_size=cfg.get("whisper_model_size"),
                    cancel_check=_check_cancel,
                    on_log=lambda m: _update(42.0, "transcribing", m),
                    on_progress=_on_tr_prog,
                    chunk_duration_sec=chunk_sec,
                    parallel_workers=p_workers,
                    beam_size=beam_val,
                )
                segments_data = tr_res.get("segments", [])
                _update(80.0, "transcribing", f"[Whisper] Completed: {len(segments_data)} speech segment(s) ({tr_res.get('engine')}).")
            else:
                _update(80.0, "transcribing", f"Using {len(segments_data)} cached transcript segment(s).")

        with SessionLocal() as db:
            if has_audio:
                _upsert_cache(db, video_id, "audio_events", audio_res)
            _upsert_cache(db, video_id, "scenes", scenes)
            _upsert_cache(db, video_id, "face_tracks", vis_res.get("face_tracks", []))
            _upsert_cache(db, video_id, "visual_events", vis_res.get("visual_events", []))

        if _check_cancel():
            raise InterruptedError("Cancelled")

        # Stage 5: Speaker diarization & face association
        if has_audio and segments_data:
            _update(82.0, "speaker_diarization", "Identifying distinct speakers and mapping face positions...")
            diar_res = speaker_diarizer.diarize(wav_path, segments_data, face_tracks=vis_res.get("face_tracks"))
            segments_data = diar_res.get("segments", segments_data)
            with SessionLocal() as db:
                _upsert_cache(db, video_id, "speakers", diar_res.get("speakers", []))
                # Persist fresh/diarized transcript segments
                db.query(TranscriptSegment).filter(TranscriptSegment.video_id == video_id).delete()
                for seg in segments_data:
                    db.add(
                        TranscriptSegment(
                            video_id=video_id,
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

        if _check_cancel():
            raise InterruptedError("Cancelled")

        # Stage 6: Universal viral moment detection + scoring + title studio
        _update(
            88.0,
            "moment_detection",
            "Analyzing complete conversation, Q&A setup/payoff arcs, and verifying timestamps..."
            if mode == "podcast"
            else "Scoring viral moments, context completeness, and hooks...",
        )
        with SessionLocal() as db:
            # Merge creator profile preferences if linked
            if cfg.get("creator_profile_id"):
                prof = db.query(CreatorProfile).filter(CreatorProfile.id == cfg["creator_profile_id"]).first()
                if prof and prof.category_weights and not cfg.get("priorities"):
                    cfg["priorities"] = prof.category_weights

            cfg["audio_energy_curve"] = audio_res.get("energy_curve", [])
            moments = moment_detector.detect(
                video_duration=video_duration,
                segments=segments_data,
                audio_events=audio_events_data,
                visual_analysis=vis_res,
                scenes=scenes,
                mode=mode,
                config=cfg,
                db=db,
            )

            # Clear previous non-favorite unedited moments from prior job runs? Keep cleanly per video
            db.query(DetectedMoment).filter(
                DetectedMoment.video_id == video_id,
                DetectedMoment.is_favorite == False,  # noqa: E712
            ).delete()

            for m in moments:
                titles = generate_titles_and_hooks(
                    transcript=m["transcript"],
                    category=m["primary_category"],
                    context_summary=m["context_summary"],
                    db=db,
                )
                db.add(
                    DetectedMoment(
                        id=m["moment_id"],
                        video_id=video_id,
                        analysis_job_id=job_id,
                        start_time=m["start_time"],
                        end_time=m["end_time"],
                        duration=m["duration"],
                        primary_category=m["primary_category"],
                        secondary_categories=m["secondary_categories"],
                        viral_score=m["viral_score"],
                        hook_strength=m["hook_strength"],
                        emotional_intensity=m["emotional_intensity"],
                        score_breakdown=m["score_breakdown"],
                        context_summary=m["context_summary"],
                        transcript=m["transcript"],
                        speaker_info=m["speaker_info"],
                        hook_suggestions=titles,
                        suggested_title=m["suggested_title"],
                        suggested_hook=m["suggested_hook"],
                        suggested_caption_style=m["suggested_caption_style"],
                        music_mood=m["music_mood"],
                        editing_style=m["editing_style"],
                        confidence=m["confidence"],
                        selection_reason=m["selection_reason"],
                        duplicate_group_id=m.get("duplicate_group_id"),
                    )
                )

            job = db.query(AnalysisJob).filter(AnalysisJob.id == job_id).first()
            video = db.query(Video).filter(Video.id == video_id).first()
            if job and video:
                job.status = "completed"
                job.progress = 100.0
                job.current_stage = "completed"
                job.completed_at = datetime.now(timezone.utc)
                logs = list(job.logs or [])
                logs.append(f"[{datetime.now(timezone.utc).strftime('%H:%M:%S')}] Completed: detected {len(moments)} viral moment(s).")
                job.logs = logs
                video.processing_status = "analyzed"
            db.commit()

        ws_manager.broadcast_threadsafe(
            "analysis_progress",
            {
                "job_id": job_id,
                "video_id": video_id,
                "status": "completed",
                "progress": 100.0,
                "stage": "completed",
                "moments_count": len(moments),
            },
        )
    except InterruptedError:
        with SessionLocal() as db:
            job = db.query(AnalysisJob).filter(AnalysisJob.id == job_id).first()
            video = db.query(Video).filter(Video.id == video_id).first()
            if job:
                job.status = "cancelled"
                job.current_stage = "cancelled"
                job.completed_at = datetime.now(timezone.utc)
            if video and video.processing_status == "analyzing":
                video.processing_status = "imported"
            db.commit()
        ws_manager.broadcast_threadsafe(
            "analysis_progress",
            {"job_id": job_id, "video_id": video_id, "status": "cancelled", "progress": 0.0, "stage": "cancelled"},
        )
    except Exception as exc:
        logger.exception("Analysis job %s failed: %s", job_id, exc)
        with SessionLocal() as db:
            job = db.query(AnalysisJob).filter(AnalysisJob.id == job_id).first()
            video = db.query(Video).filter(Video.id == video_id).first()
            if job:
                job.status = "failed"
                job.current_stage = "failed"
                job.error_message = str(exc)
                job.completed_at = datetime.now(timezone.utc)
            if video:
                video.processing_status = "failed"
            db.commit()
        ws_manager.broadcast_threadsafe(
            "analysis_progress",
            {"job_id": job_id, "video_id": video_id, "status": "failed", "error": str(exc)},
        )


@router.post("/videos/{video_id}/analyze", response_model=AnalysisJobOut, status_code=202)
def start_analysis(video_id: str, payload: AnalysisStartRequest, db: Session = Depends(get_db)):
    video = db.query(Video).filter(Video.id == video_id).first()
    if not video:
        raise HTTPException(status_code=404, detail="Video not found")
    if not video.file_path or not Path(video.file_path).is_file():
        raise HTTPException(status_code=400, detail="Video has no accessible local file to analyze")

    job = AnalysisJob(
        video_id=video_id,
        status="pending",
        progress=0.0,
        current_stage="queued",
        analysis_mode=payload.mode,
        creator_profile_id=payload.creator_profile_id,
        config=payload.model_dump(),
        logs=["Analysis job queued"],
    )
    db.add(job)
    db.commit()
    db.refresh(job)

    job_manager.submit(job.id, lambda ev: _run_analysis_worker(job.id, ev))
    return _serialize_analysis_job(job)


@router.get("/analysis/{job_id}", response_model=AnalysisJobOut)
def get_analysis_job(job_id: str, db: Session = Depends(get_db)):
    job = db.query(AnalysisJob).filter(AnalysisJob.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Analysis job not found")
    return _serialize_analysis_job(job)


@router.get("/videos/{video_id}/analysis-jobs", response_model=List[AnalysisJobOut])
def list_video_analysis_jobs(video_id: str, db: Session = Depends(get_db)):
    jobs = (
        db.query(AnalysisJob)
        .filter(AnalysisJob.video_id == video_id)
        .order_by(AnalysisJob.created_at.desc())
        .all()
    )
    return [_serialize_analysis_job(j) for j in jobs]


@router.post("/analysis/{job_id}/cancel")
def cancel_analysis_job(job_id: str, db: Session = Depends(get_db)):
    job = db.query(AnalysisJob).filter(AnalysisJob.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Analysis job not found")
    signalled = job_manager.request_cancel(job_id)
    if job.status in ("pending", "running") and not signalled:
        job.status = "cancelled"
        job.current_stage = "cancelled"
        job.completed_at = datetime.now(timezone.utc)
        db.commit()
    return {"cancelled": True, "job_id": job_id, "signalled_worker": signalled}


@router.get("/videos/{video_id}/transcript", response_model=List[TranscriptSegmentOut])
def get_transcript(video_id: str, db: Session = Depends(get_db)):
    return (
        db.query(TranscriptSegment)
        .filter(TranscriptSegment.video_id == video_id)
        .order_by(TranscriptSegment.start_time.asc())
        .all()
    )


@router.put("/videos/{video_id}/transcript/{segment_id}", response_model=TranscriptSegmentOut)
def update_transcript_segment(
    video_id: str,
    segment_id: str,
    payload: TranscriptSegmentUpdate,
    db: Session = Depends(get_db),
):
    seg = (
        db.query(TranscriptSegment)
        .filter(TranscriptSegment.id == segment_id, TranscriptSegment.video_id == video_id)
        .first()
    )
    if not seg:
        raise HTTPException(status_code=404, detail="Transcript segment not found")
    if payload.text is not None:
        seg.text = payload.text.strip()
        if payload.words is None:
            # Redistribute words evenly inside segment interval when text is manually edited
            tokens = seg.text.split()
            step = max(0.05, (seg.end_time - seg.start_time) / max(1, len(tokens)))
            seg.words = [
                {
                    "word": t,
                    "start": round(seg.start_time + i * step, 3),
                    "end": round(min(seg.end_time, seg.start_time + (i + 1) * step), 3),
                    "confidence": 1.0,
                    "speaker_id": payload.speaker_id or seg.speaker_id,
                    "language": seg.language,
                }
                for i, t in enumerate(tokens)
            ]
    if payload.start_time is not None:
        seg.start_time = payload.start_time
    if payload.end_time is not None:
        seg.end_time = payload.end_time
    if payload.speaker_id is not None:
        seg.speaker_id = payload.speaker_id
    if payload.words is not None:
        seg.words = payload.words
    db.commit()
    db.refresh(seg)
    return seg


@router.get("/videos/{video_id}/transcript/export")
def export_transcript(video_id: str, format: str = "srt", db: Session = Depends(get_db)):
    segs = (
        db.query(TranscriptSegment)
        .filter(TranscriptSegment.video_id == video_id)
        .order_by(TranscriptSegment.start_time.asc())
        .all()
    )
    data = [{"start_time": s.start_time, "end_time": s.end_time, "text": s.text} for s in segs]
    if format.lower() == "vtt":
        return PlainTextResponse(segments_to_vtt(data), media_type="text/vtt")
    return PlainTextResponse(segments_to_srt(data), media_type="application/x-subrip")


@router.post("/videos/{video_id}/transcript/import", response_model=List[TranscriptSegmentOut])
async def import_transcript(video_id: str, file: UploadFile = File(...), db: Session = Depends(get_db)):
    video = db.query(Video).filter(Video.id == video_id).first()
    if not video:
        raise HTTPException(status_code=404, detail="Video not found")
    content = (await file.read()).decode("utf-8", errors="replace")
    parsed = parse_srt_or_vtt(content)
    if not parsed:
        raise HTTPException(status_code=400, detail="Could not parse any subtitle cues from file")
    db.query(TranscriptSegment).filter(TranscriptSegment.video_id == video_id).delete()
    created: List[TranscriptSegment] = []
    for item in parsed:
        row = TranscriptSegment(video_id=video_id, **item)
        db.add(row)
        created.append(row)
    db.commit()
    for r in created:
        db.refresh(r)
    return created


@router.get("/videos/{video_id}/moments", response_model=List[DetectedMomentOut])
def list_video_moments(
    video_id: str,
    category: Optional[str] = None,
    min_score: Optional[float] = None,
    include_rejected: bool = False,
    db: Session = Depends(get_db),
):
    q = db.query(DetectedMoment).filter(DetectedMoment.video_id == video_id)
    if not include_rejected:
        q = q.filter(DetectedMoment.is_rejected == False)  # noqa: E712
    if category:
        q = q.filter(DetectedMoment.primary_category == category)
    if min_score is not None:
        q = q.filter(DetectedMoment.viral_score >= min_score)
    return q.order_by(DetectedMoment.viral_score.desc()).all()


@router.get("/moments", response_model=List[DetectedMomentOut])
def list_all_moments(
    category: Optional[str] = None,
    min_score: Optional[float] = None,
    favorites_only: bool = False,
    db: Session = Depends(get_db),
):
    q = db.query(DetectedMoment).filter(DetectedMoment.is_rejected == False)  # noqa: E712
    if category:
        q = q.filter(DetectedMoment.primary_category == category)
    if min_score is not None:
        q = q.filter(DetectedMoment.viral_score >= min_score)
    if favorites_only:
        q = q.filter(DetectedMoment.is_favorite == True)  # noqa: E712
    return q.order_by(DetectedMoment.viral_score.desc()).limit(200).all()


@router.get("/moments/{moment_id}", response_model=DetectedMomentOut)
def get_moment(moment_id: str, db: Session = Depends(get_db)):
    m = db.query(DetectedMoment).filter(DetectedMoment.id == moment_id).first()
    if not m:
        raise HTTPException(status_code=404, detail="Detected moment not found")
    return m


@router.patch("/moments/{moment_id}", response_model=DetectedMomentOut)
def update_moment(moment_id: str, payload: MomentUpdate, db: Session = Depends(get_db)):
    m = db.query(DetectedMoment).filter(DetectedMoment.id == moment_id).first()
    if not m:
        raise HTTPException(status_code=404, detail="Detected moment not found")
    if payload.start_time is not None:
        m.start_time = payload.start_time
    if payload.end_time is not None:
        m.end_time = payload.end_time
    m.duration = round(max(0.5, m.end_time - m.start_time), 3)
    if payload.primary_category is not None:
        m.primary_category = payload.primary_category
    if payload.suggested_title is not None:
        m.suggested_title = payload.suggested_title
    if payload.suggested_hook is not None:
        m.suggested_hook = payload.suggested_hook
    if payload.editing_style is not None:
        m.editing_style = payload.editing_style
    if payload.is_favorite is not None:
        m.is_favorite = payload.is_favorite
    if payload.is_rejected is not None:
        m.is_rejected = payload.is_rejected
    db.commit()
    db.refresh(m)
    return m


@router.post("/moments/{moment_id}/feedback")
def submit_moment_feedback(moment_id: str, payload: FeedbackCreate, db: Session = Depends(get_db)):
    m = db.query(DetectedMoment).filter(DetectedMoment.id == moment_id).first()
    if not m:
        raise HTTPException(status_code=404, detail="Moment not found")
    fb = UserFeedback(
        moment_id=moment_id,
        creator_profile_id=payload.creator_profile_id,
        feedback_type=payload.feedback_type,
        feedback_value=payload.feedback_value,
    )
    db.add(fb)
    if payload.feedback_type == "bad_clip":
        m.is_rejected = True
    elif payload.feedback_type == "good_clip":
        m.is_favorite = True
    db.commit()
    return {"saved": True, "feedback_id": fb.id}


@router.post("/moments/{moment_id}/titles")
def regenerate_moment_titles(moment_id: str, db: Session = Depends(get_db)):
    m = db.query(DetectedMoment).filter(DetectedMoment.id == moment_id).first()
    if not m:
        raise HTTPException(status_code=404, detail="Moment not found")
    options = generate_titles_and_hooks(
        transcript=m.transcript,
        category=m.primary_category,
        context_summary=m.context_summary,
        db=db,
    )
    m.hook_suggestions = options
    db.commit()
    return {"moment_id": moment_id, "options": options}
