from __future__ import annotations

import uuid
from datetime import datetime, timezone
from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship

from app.database.session import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_uuid() -> str:
    return str(uuid.uuid4())


class Project(Base):
    __tablename__ = "projects"

    id = Column(String(36), primary_key=True, default=new_uuid)
    name = Column(String(255), nullable=False)
    description = Column(Text, default="", nullable=False)
    project_settings = Column(JSON, default=dict, nullable=False)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    videos = relationship("Video", back_populates="project", cascade="all, delete-orphan")
    clips = relationship("Clip", back_populates="project", cascade="all, delete-orphan")


class Video(Base):
    __tablename__ = "videos"

    id = Column(String(36), primary_key=True, default=new_uuid)
    project_id = Column(String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    filename = Column(String(512), nullable=False)
    source_type = Column(String(32), default="local", nullable=False)
    source_reference = Column(Text, default="", nullable=False)
    file_path = Column(Text, default="", nullable=False)
    duration = Column(Float, default=0.0, nullable=False)
    width = Column(Integer, default=0, nullable=False)
    height = Column(Integer, default=0, nullable=False)
    fps = Column(Float, default=0.0, nullable=False)
    codec = Column(String(64), default="", nullable=False)
    audio_codec = Column(String(64), default="", nullable=False)
    has_audio = Column(Boolean, default=True, nullable=False)
    file_size = Column(Integer, default=0, nullable=False)
    thumbnail_path = Column(Text, default="", nullable=False)
    processing_status = Column(String(32), default="imported", nullable=False)
    source_notes = Column(Text, default="", nullable=False)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False, index=True)

    project = relationship("Project", back_populates="videos")
    analysis_jobs = relationship("AnalysisJob", back_populates="video", cascade="all, delete-orphan")
    transcripts = relationship("TranscriptSegment", back_populates="video", cascade="all, delete-orphan")
    moments = relationship("DetectedMoment", back_populates="video", cascade="all, delete-orphan")
    clips = relationship("Clip", back_populates="video", cascade="all, delete-orphan")


class AnalysisJob(Base):
    __tablename__ = "analysis_jobs"

    id = Column(String(36), primary_key=True, default=new_uuid)
    video_id = Column(String(36), ForeignKey("videos.id", ondelete="CASCADE"), nullable=False, index=True)
    status = Column(String(32), default="pending", nullable=False)
    progress = Column(Float, default=0.0, nullable=False)
    current_stage = Column(String(128), default="queued", nullable=False)
    analysis_mode = Column(String(32), default="streamer", nullable=False)
    creator_profile_id = Column(String(36), nullable=True)
    config = Column(JSON, default=dict, nullable=False)
    logs = Column(JSON, default=list, nullable=False)
    started_at = Column(DateTime(timezone=True), nullable=True)
    completed_at = Column(DateTime(timezone=True), nullable=True)
    error_message = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    video = relationship("Video", back_populates="analysis_jobs")


class TranscriptSegment(Base):
    __tablename__ = "transcripts"

    id = Column(String(36), primary_key=True, default=new_uuid)
    video_id = Column(String(36), ForeignKey("videos.id", ondelete="CASCADE"), nullable=False, index=True)
    speaker_id = Column(String(64), default="SPEAKER_00", nullable=False)
    start_time = Column(Float, nullable=False, index=True)
    end_time = Column(Float, nullable=False)
    text = Column(Text, nullable=False)
    words = Column(JSON, default=list, nullable=False)
    language = Column(String(16), default="en", nullable=False)
    confidence = Column(Float, default=0.0, nullable=False)

    video = relationship("Video", back_populates="transcripts")


class VideoAnalysisCache(Base):
    __tablename__ = "video_analysis_cache"
    __table_args__ = (UniqueConstraint("video_id", "artifact_type", name="uq_video_artifact"),)

    id = Column(String(36), primary_key=True, default=new_uuid)
    video_id = Column(String(36), ForeignKey("videos.id", ondelete="CASCADE"), nullable=False, index=True)
    artifact_type = Column(String(64), nullable=False)
    payload = Column(JSON, default=dict, nullable=False)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class DetectedMoment(Base):
    __tablename__ = "detected_moments"

    id = Column(String(36), primary_key=True, default=new_uuid)
    video_id = Column(String(36), ForeignKey("videos.id", ondelete="CASCADE"), nullable=False, index=True)
    analysis_job_id = Column(String(36), ForeignKey("analysis_jobs.id", ondelete="SET NULL"), nullable=True)
    start_time = Column(Float, nullable=False)
    end_time = Column(Float, nullable=False)
    duration = Column(Float, nullable=False)
    primary_category = Column(String(64), nullable=False, index=True)
    secondary_categories = Column(JSON, default=list, nullable=False)
    viral_score = Column(Float, nullable=False, index=True)
    hook_strength = Column(Float, default=0.0, nullable=False)
    emotional_intensity = Column(Float, default=0.0, nullable=False)
    score_breakdown = Column(JSON, default=dict, nullable=False)
    context_summary = Column(Text, default="", nullable=False)
    transcript = Column(Text, default="", nullable=False)
    speaker_info = Column(JSON, default=dict, nullable=False)
    hook_suggestions = Column(JSON, default=list, nullable=False)
    suggested_title = Column(String(255), default="", nullable=False)
    suggested_hook = Column(String(255), default="", nullable=False)
    suggested_caption_style = Column(String(64), default="bold_podcast", nullable=False)
    music_mood = Column(String(64), default="ambient", nullable=False)
    editing_style = Column(String(32), default="normal", nullable=False)
    confidence = Column(Float, default=0.0, nullable=False)
    selection_reason = Column(JSON, default=list, nullable=False)
    is_favorite = Column(Boolean, default=False, nullable=False)
    is_rejected = Column(Boolean, default=False, nullable=False)
    duplicate_group_id = Column(String(36), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    video = relationship("Video", back_populates="moments")
    clips = relationship("Clip", back_populates="moment")


class Clip(Base):
    __tablename__ = "clips"

    id = Column(String(36), primary_key=True, default=new_uuid)
    moment_id = Column(String(36), ForeignKey("detected_moments.id", ondelete="SET NULL"), nullable=True, index=True)
    video_id = Column(String(36), ForeignKey("videos.id", ondelete="CASCADE"), nullable=False, index=True)
    project_id = Column(String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(255), nullable=False)
    start_time = Column(Float, nullable=False)
    end_time = Column(Float, nullable=False)
    duration = Column(Float, nullable=False)
    aspect_ratio = Column(String(16), default="9:16", nullable=False)
    variation_type = Column(String(32), default="clean", nullable=False)
    opening_style = Column(String(32), default="chronological", nullable=False)
    status = Column(String(32), default="ready", nullable=False)
    source_file = Column(Text, default="", nullable=False)
    thumbnail_path = Column(Text, default="", nullable=False)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    moment = relationship("DetectedMoment", back_populates="clips")
    video = relationship("Video", back_populates="clips")
    project = relationship("Project", back_populates="clips")
    editing_projects = relationship("EditingProject", back_populates="clip", cascade="all, delete-orphan")


class EditingProject(Base):
    __tablename__ = "editing_projects"

    id = Column(String(36), primary_key=True, default=new_uuid)
    clip_id = Column(String(36), ForeignKey("clips.id", ondelete="CASCADE"), nullable=False, index=True)
    title = Column(String(255), nullable=False)
    edit_configuration = Column(JSON, default=dict, nullable=False)
    timeline_configuration = Column(JSON, default=dict, nullable=False)
    version = Column(Integer, default=1, nullable=False)
    autosave_snapshot = Column(JSON, nullable=True)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    clip = relationship("Clip", back_populates="editing_projects")
    export_jobs = relationship("ExportJob", back_populates="editing_project", cascade="all, delete-orphan")


class MediaAsset(Base):
    __tablename__ = "media_assets"

    id = Column(String(36), primary_key=True, default=new_uuid)
    asset_type = Column(String(32), nullable=False, index=True)
    name = Column(String(255), nullable=False)
    category = Column(String(64), default="general", nullable=False)
    mood = Column(String(64), default="", nullable=False)
    file_path = Column(Text, nullable=False)
    duration = Column(Float, default=0.0, nullable=False)
    bpm = Column(Integer, nullable=True)
    source = Column(String(128), default="user_upload", nullable=False)
    license_information = Column(JSON, default=dict, nullable=False)
    asset_metadata = Column("metadata", JSON, default=dict, nullable=False)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class ExportJob(Base):
    __tablename__ = "export_jobs"

    id = Column(String(36), primary_key=True, default=new_uuid)
    editing_project_id = Column(String(36), ForeignKey("editing_projects.id", ondelete="CASCADE"), nullable=False, index=True)
    output_path = Column(Text, nullable=False)
    format = Column(String(16), default="mp4", nullable=False)
    codec = Column(String(32), default="h264", nullable=False)
    resolution = Column(String(16), default="1080p", nullable=False)
    aspect_ratio = Column(String(16), default="9:16", nullable=False)
    fps = Column(Float, default=30.0, nullable=False)
    export_options = Column(JSON, default=dict, nullable=False)
    status = Column(String(32), default="waiting", nullable=False, index=True)
    progress = Column(Float, default=0.0, nullable=False)
    render_speed = Column(String(32), default="", nullable=False)
    eta_seconds = Column(Float, nullable=True)
    error_message = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    completed_at = Column(DateTime(timezone=True), nullable=True)

    editing_project = relationship("EditingProject", back_populates="export_jobs")


class CreatorProfile(Base):
    __tablename__ = "creator_profiles"

    id = Column(String(36), primary_key=True, default=new_uuid)
    creator_name = Column(String(255), nullable=False, unique=True)
    creator_type = Column(String(64), default="streamer", nullable=False)
    preferences = Column(JSON, default=dict, nullable=False)
    category_weights = Column(JSON, default=dict, nullable=False)
    editing_presets = Column(JSON, default=dict, nullable=False)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)


class UserFeedback(Base):
    __tablename__ = "user_feedback"

    id = Column(String(36), primary_key=True, default=new_uuid)
    moment_id = Column(String(36), ForeignKey("detected_moments.id", ondelete="CASCADE"), nullable=False, index=True)
    creator_profile_id = Column(String(36), ForeignKey("creator_profiles.id", ondelete="SET NULL"), nullable=True)
    feedback_type = Column(String(64), nullable=False)
    feedback_value = Column(JSON, default=dict, nullable=False)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class AppSetting(Base):
    __tablename__ = "app_settings"

    key = Column(String(128), primary_key=True)
    value = Column(JSON, default=dict, nullable=False)
    is_secret = Column(Boolean, default=False, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)


Index("ix_moments_video_score", DetectedMoment.video_id, DetectedMoment.viral_score.desc())
