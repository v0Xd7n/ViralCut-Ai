export type NavSection =
  | 'dashboard'
  | 'library'
  | 'import'
  | 'analyzer'
  | 'moments'
  | 'editor'
  | 'music'
  | 'memes'
  | 'export'
  | 'profiles'
  | 'history'
  | 'settings';

export interface Project {
  id: string;
  name: string;
  description: string;
  project_settings: Record<string, unknown>;
  created_at: string;
  updated_at: string;
  video_count: number;
  clip_count: number;
}

export interface Video {
  id: string;
  project_id: string;
  filename: string;
  source_type: string;
  source_reference: string;
  file_path: string;
  duration: number;
  width: number;
  height: number;
  fps: number;
  codec: string;
  audio_codec: string;
  has_audio: boolean;
  file_size: number;
  thumbnail_path: string;
  processing_status: string;
  source_notes: string;
  created_at: string;
  moments_count: number;
  clips_count: number;
}

export interface AnalysisJob {
  id: string;
  video_id: string;
  status: string;
  progress: number;
  current_stage: string;
  analysis_mode: string;
  creator_profile_id: string | null;
  config: Record<string, unknown>;
  logs: string[];
  started_at: string | null;
  completed_at: string | null;
  error_message: string | null;
  created_at: string;
  elapsed_seconds?: number;
  eta_seconds?: number | null;
}

export interface TranscriptSegment {
  id: string;
  video_id: string;
  speaker_id: string;
  start_time: number;
  end_time: number;
  text: string;
  words: Array<{
    word: string;
    start: number;
    end: number;
    confidence: number;
    speaker_id: string;
    language: string;
  }>;
  language: string;
  confidence: number;
}

export interface DetectedMoment {
  id: string;
  video_id: string;
  analysis_job_id: string | null;
  start_time: number;
  end_time: number;
  duration: number;
  primary_category: string;
  secondary_categories: string[];
  viral_score: number;
  hook_strength: number;
  emotional_intensity: number;
  score_breakdown: Record<string, number>;
  context_summary: string;
  transcript: string;
  speaker_info: Record<string, unknown>;
  hook_suggestions: Array<{
    style: string;
    length_type: string;
    text: string;
    quality?: Record<string, unknown>;
  }>;
  suggested_title: string;
  suggested_hook: string;
  suggested_caption_style: string;
  music_mood: string;
  editing_style: string;
  confidence: number;
  selection_reason: string[];
  is_favorite: boolean;
  is_rejected: boolean;
  duplicate_group_id: string | null;
  created_at: string;
}

export interface Clip {
  id: string;
  moment_id: string | null;
  video_id: string;
  project_id: string;
  name: string;
  start_time: number;
  end_time: number;
  duration: number;
  aspect_ratio: string;
  variation_type: string;
  opening_style: string;
  status: string;
  source_file: string;
  thumbnail_path: string;
  created_at: string;
}

export interface EditingProject {
  id: string;
  clip_id: string;
  title: string;
  edit_configuration: Record<string, any>;
  timeline_configuration: Record<string, any>;
  version: number;
  autosave_snapshot?: Record<string, any> | null;
  updated_at: string;
}

export interface MediaAsset {
  id: string;
  asset_type: string;
  name: string;
  category: string;
  mood: string;
  file_path: string;
  duration: number;
  bpm: number | null;
  source: string;
  license_information: Record<string, any>;
  asset_metadata: Record<string, any>;
  created_at: string;
}

export interface ExportJob {
  id: string;
  editing_project_id: string;
  output_path: string;
  format: string;
  codec: string;
  resolution: string;
  aspect_ratio: string;
  fps: number;
  export_options: Record<string, any>;
  status: string;
  progress: number;
  render_speed: string;
  eta_seconds: number | null;
  error_message: string | null;
  created_at: string;
  completed_at: string | null;
}

export interface CreatorProfile {
  id: string;
  creator_name: string;
  creator_type: string;
  preferences: Record<string, any>;
  category_weights: Record<string, string>;
  editing_presets: Record<string, any>;
  created_at: string;
  updated_at: string;
}

export interface SystemHealth {
  status: string;
  ffmpeg_available: boolean;
  ffmpeg_path: string;
  nvenc_available: boolean;
  gpu: {
    cuda_available: boolean;
    device_name: string;
    total_vram_mb: number;
    free_vram_mb: number;
    used_vram_mb: number;
    driver_version: string;
    active_device: string;
  };
  storage: {
    dir: string;
    free_gb: number;
    total_gb: number;
  };
}

export interface DashboardStats {
  total_imported_videos: number;
  total_analyzed_hours: number;
  total_detected_moments: number;
  total_generated_clips: number;
  pending_jobs: number;
  completed_exports: number;
  recent_projects: Array<{ id: string; name: string; description: string; updated_at: string }>;
  recent_activity: Array<{ type: string; title: string; status: string; progress?: number; timestamp: string }>;
}
