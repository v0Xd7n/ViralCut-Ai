from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class ProjectCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    description: str = ""
    project_settings: Dict[str, Any] = Field(default_factory=dict)


class ProjectUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=255)
    description: Optional[str] = None
    project_settings: Optional[Dict[str, Any]] = None


class ProjectOut(BaseModel):
    id: str
    name: str
    description: str
    project_settings: Dict[str, Any]
    created_at: datetime
    updated_at: datetime
    video_count: int = 0
    clip_count: int = 0

    model_config = {"from_attributes": True}


class VideoImportRequest(BaseModel):
    project_id: Optional[str] = None
    paths: List[str] = Field(..., min_length=1)


class SourceImportRequest(BaseModel):
    project_id: Optional[str] = None
    source_type: str = Field(..., pattern="^(youtube|twitch|kick|url|web|google_drive)$")
    source_reference: str = Field(..., min_length=1)
    download_permitted: bool = False
    options: Dict[str, Any] = Field(default_factory=dict)


class VideoOut(BaseModel):
    id: str
    project_id: str
    filename: str
    source_type: str
    source_reference: str
    file_path: str
    duration: float
    width: int
    height: int
    fps: float
    codec: str
    audio_codec: str
    has_audio: bool
    file_size: int
    thumbnail_path: str
    processing_status: str
    source_notes: str
    created_at: datetime
    moments_count: int = 0
    clips_count: int = 0

    model_config = {"from_attributes": True}


class AnalysisStartRequest(BaseModel):
    mode: str = Field(default="streamer", pattern="^(streamer|podcast|general)$")
    creator_profile_id: Optional[str] = None
    categories: List[str] = Field(default_factory=list)
    sensitivities: Dict[str, float] = Field(default_factory=dict)
    priorities: Dict[str, str] = Field(default_factory=dict)
    min_duration: float = Field(default=15.0, ge=3.0, le=300.0)
    max_duration: float = Field(default=60.0, ge=5.0, le=600.0)
    min_viral_score: float = Field(default=45.0, ge=0.0, le=100.0)
    max_clips: int = Field(default=15, ge=1, le=100)
    duplicate_strategy: str = Field(default="keep_best", pattern="^(remove|keep_best|keep_all)$")
    ai_routing: Optional[str] = Field(default=None, pattern="^(local_only|cloud_only|hybrid_auto)$")
    whisper_model_size: Optional[str] = None
    chunk_minutes: float = Field(default=10.0, ge=1.0, le=30.0)
    parallel_workers: int = Field(default=3, ge=1, le=6)
    speed_preset: str = Field(default="turbo", pattern="^(turbo|accurate)$")
    frame_sample_interval_sec: float = Field(default=2.0, ge=0.5, le=15.0)
    scoring_weights: Optional[Dict[str, float]] = None


class AnalysisJobOut(BaseModel):
    id: str
    video_id: str
    status: str
    progress: float
    current_stage: str
    analysis_mode: str
    creator_profile_id: Optional[str]
    config: Dict[str, Any]
    logs: List[str]
    started_at: Optional[datetime]
    completed_at: Optional[datetime]
    error_message: Optional[str]
    created_at: datetime
    elapsed_seconds: float = 0.0
    eta_seconds: Optional[float] = None

    model_config = {"from_attributes": True}


class TranscriptWord(BaseModel):
    word: str
    start: float
    end: float
    confidence: float = 1.0
    speaker_id: str = "SPEAKER_00"
    language: str = "en"


class TranscriptSegmentOut(BaseModel):
    id: str
    video_id: str
    speaker_id: str
    start_time: float
    end_time: float
    text: str
    words: List[Dict[str, Any]]
    language: str
    confidence: float

    model_config = {"from_attributes": True}


class TranscriptSegmentUpdate(BaseModel):
    text: Optional[str] = None
    start_time: Optional[float] = Field(default=None, ge=0.0)
    end_time: Optional[float] = Field(default=None, gt=0.0)
    speaker_id: Optional[str] = None
    words: Optional[List[Dict[str, Any]]] = None


class DetectedMomentOut(BaseModel):
    id: str
    video_id: str
    analysis_job_id: Optional[str]
    start_time: float
    end_time: float
    duration: float
    primary_category: str
    secondary_categories: List[str]
    viral_score: float
    hook_strength: float
    emotional_intensity: float
    score_breakdown: Dict[str, Any]
    context_summary: str
    transcript: str
    speaker_info: Dict[str, Any]
    hook_suggestions: List[Dict[str, Any]]
    suggested_title: str
    suggested_hook: str
    suggested_caption_style: str
    music_mood: str
    editing_style: str
    confidence: float
    selection_reason: List[str]
    is_favorite: bool
    is_rejected: bool
    duplicate_group_id: Optional[str]
    created_at: datetime

    model_config = {"from_attributes": True}


class MomentUpdate(BaseModel):
    start_time: Optional[float] = Field(default=None, ge=0.0)
    end_time: Optional[float] = Field(default=None, gt=0.0)
    primary_category: Optional[str] = None
    suggested_title: Optional[str] = None
    suggested_hook: Optional[str] = None
    editing_style: Optional[str] = None
    is_favorite: Optional[bool] = None
    is_rejected: Optional[bool] = None


class FeedbackCreate(BaseModel):
    feedback_type: str
    creator_profile_id: Optional[str] = None
    feedback_value: Dict[str, Any] = Field(default_factory=dict)


class GenerateClipRequest(BaseModel):
    start_time: Optional[float] = None
    end_time: Optional[float] = None
    duration_preset: Optional[float] = None
    aspect_ratio: str = "9:16"
    variation_type: str = Field(default="clean", pattern="^(clean|fast_paced|meme|cinematic|podcast)$")
    opening_style: str = Field(
        default="chronological",
        pattern="^(chronological|natural_hook|question|curiosity|bold_statement|context_first)$",
    )
    name: Optional[str] = None


class DirectClipImportRequest(BaseModel):
    project_id: Optional[str] = None
    file_path: str
    name: Optional[str] = None
    aspect_ratio: str = "9:16"


class MergeClipPart(BaseModel):
    moment_id: Optional[str] = None
    start_time: float = Field(ge=0.0)
    end_time: float = Field(gt=0.0)


class MergeClipsRequest(BaseModel):
    video_id: str
    parts: List[MergeClipPart] = Field(..., min_length=1, max_length=15)
    name: Optional[str] = None
    aspect_ratio: str = "9:16"
    variation_type: str = Field(default="fast_paced", pattern="^(clean|fast_paced|meme|cinematic|podcast)$")
    opening_style: str = Field(
        default="natural_hook",
        pattern="^(chronological|natural_hook|question|curiosity|bold_statement|context_first)$",
    )


class MashupPlanPartOut(BaseModel):
    moment_id: Optional[str] = None
    start_time: float
    end_time: float
    duration: float
    role: str
    viral_score: float
    label: str
    transcript: str


class MashupPlanOut(BaseModel):
    video_id: str
    title: str
    total_duration: float
    parts: List[MashupPlanPartOut]


class ClipOut(BaseModel):
    id: str
    moment_id: Optional[str]
    video_id: str
    project_id: str
    name: str
    start_time: float
    end_time: float
    duration: float
    aspect_ratio: str
    variation_type: str
    opening_style: str
    status: str
    source_file: str
    thumbnail_path: str
    created_at: datetime

    model_config = {"from_attributes": True}


class EditingProjectCreate(BaseModel):
    clip_id: str
    title: Optional[str] = None
    editing_style: str = "normal"
    aspect_ratio: str = "9:16"


class EditingProjectUpdate(BaseModel):
    title: Optional[str] = None
    edit_configuration: Optional[Dict[str, Any]] = None
    timeline_configuration: Optional[Dict[str, Any]] = None
    is_autosave: bool = False


class EditingProjectOut(BaseModel):
    id: str
    clip_id: str
    title: str
    edit_configuration: Dict[str, Any]
    timeline_configuration: Dict[str, Any]
    version: int
    autosave_snapshot: Optional[Dict[str, Any]] = None
    updated_at: datetime

    model_config = {"from_attributes": True}


class ExportItemRequest(BaseModel):
    editing_project_id: str
    aspect_ratio: str = "9:16"
    editing_style: Optional[str] = None
    resolution: str = "1080p"
    custom_width: Optional[int] = None
    custom_height: Optional[int] = None
    format: str = Field(default="mp4", pattern="^(mp4|mov)$")
    codec: str = Field(default="h264", pattern="^(h264|h265)$")
    fps: float = Field(default=30.0, ge=15.0, le=120.0)
    video_bitrate: str = "8M"
    audio_bitrate: str = "192k"
    audio_normalize: bool = True
    output_dir: Optional[str] = None
    filename_template: str = "{title}_{ratio}"


class BatchExportRequest(BaseModel):
    items: List[ExportItemRequest] = Field(..., min_length=1)


class ExportJobOut(BaseModel):
    id: str
    editing_project_id: str
    output_path: str
    format: str
    codec: str
    resolution: str
    aspect_ratio: str
    fps: float
    export_options: Dict[str, Any]
    status: str
    progress: float
    render_speed: str
    eta_seconds: Optional[float]
    error_message: Optional[str]
    created_at: datetime
    completed_at: Optional[datetime]

    model_config = {"from_attributes": True}


class CreatorProfileCreate(BaseModel):
    creator_name: str = Field(..., min_length=1, max_length=255)
    creator_type: str = "streamer"
    preferences: Dict[str, Any] = Field(default_factory=dict)
    category_weights: Dict[str, Any] = Field(default_factory=dict)
    editing_presets: Dict[str, Any] = Field(default_factory=dict)


class CreatorProfileOut(BaseModel):
    id: str
    creator_name: str
    creator_type: str
    preferences: Dict[str, Any]
    category_weights: Dict[str, Any]
    editing_presets: Dict[str, Any]
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class MediaAssetOut(BaseModel):
    id: str
    asset_type: str
    name: str
    category: str
    mood: str
    file_path: str
    duration: float
    bpm: Optional[int]
    source: str
    license_information: Dict[str, Any]
    asset_metadata: Dict[str, Any]
    created_at: datetime

    model_config = {"from_attributes": True}
