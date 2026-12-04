# ViralCut AI — Database Schema (SQLite + SQLAlchemy)

Database location: `storage/viralcut.db` (configurable via `DATABASE_URL`).  
Foreign keys enforced via `PRAGMA foreign_keys=ON`. Schema migrations managed via `backend/app/database/migrations.py`.

## Tables & Indexes

### 1. `projects`
- `id` TEXT PK (UUID)
- `name` TEXT NOT NULL
- `description` TEXT DEFAULT ''
- `project_settings` JSON NOT NULL DEFAULT `{}`
- `created_at` DATETIME NOT NULL
- `updated_at` DATETIME NOT NULL

### 2. `videos`
- `id` TEXT PK (UUID)
- `project_id` TEXT FK -> `projects.id` ON DELETE CASCADE (indexed)
- `filename` TEXT NOT NULL
- `source_type` TEXT NOT NULL (`local`, `youtube`, `twitch`, `kick`, `google_drive`)
- `source_reference` TEXT DEFAULT ''
- `file_path` TEXT DEFAULT ''
- `duration` REAL DEFAULT 0.0
- `width` INTEGER DEFAULT 0
- `height` INTEGER DEFAULT 0
- `fps` REAL DEFAULT 0.0
- `codec` TEXT DEFAULT ''
- `audio_codec` TEXT DEFAULT ''
- `has_audio` BOOLEAN DEFAULT 1
- `file_size` INTEGER DEFAULT 0
- `thumbnail_path` TEXT DEFAULT ''
- `processing_status` TEXT DEFAULT 'imported' (`imported`, `analyzing`, `analyzed`, `failed`)
- `source_notes` TEXT DEFAULT ''
- `created_at` DATETIME NOT NULL (indexed)

### 3. `analysis_jobs`
- `id` TEXT PK (UUID)
- `video_id` TEXT FK -> `videos.id` ON DELETE CASCADE (indexed)
- `status` TEXT NOT NULL (`pending`, `running`, `completed`, `failed`, `cancelled`)
- `progress` REAL DEFAULT 0.0
- `current_stage` TEXT DEFAULT ''
- `analysis_mode` TEXT NOT NULL (`streamer`, `podcast`, `general`)
- `creator_profile_id` TEXT NULL
- `config` JSON NOT NULL DEFAULT `{}`
- `logs` JSON NOT NULL DEFAULT `[]`
- `started_at` DATETIME NULL
- `completed_at` DATETIME NULL
- `error_message` TEXT NULL
- `created_at` DATETIME NOT NULL

### 4. `transcripts`
- `id` TEXT PK (UUID)
- `video_id` TEXT FK -> `videos.id` ON DELETE CASCADE (indexed)
- `speaker_id` TEXT DEFAULT 'SPEAKER_00'
- `start_time` REAL NOT NULL (indexed)
- `end_time` REAL NOT NULL
- `text` TEXT NOT NULL
- `words` JSON NOT NULL DEFAULT `[]` (list of `{word, start, end, confidence, speaker_id, language}`)
- `language` TEXT DEFAULT 'en'
- `confidence` REAL DEFAULT 0.0

### 5. `video_analysis_cache` (auxiliary cache for scene cuts, audio events, face tracks)
- `id` TEXT PK (UUID)
- `video_id` TEXT FK -> `videos.id` ON DELETE CASCADE (unique per `video_id` + `artifact_type`)
- `artifact_type` TEXT NOT NULL (`scenes`, `audio_events`, `speakers`, `face_tracks`)
- `payload` JSON NOT NULL
- `created_at` DATETIME NOT NULL

### 6. `detected_moments`
- `id` TEXT PK (UUID)
- `video_id` TEXT FK -> `videos.id` ON DELETE CASCADE (indexed)
- `analysis_job_id` TEXT FK -> `analysis_jobs.id` ON DELETE SET NULL
- `start_time` REAL NOT NULL
- `end_time` REAL NOT NULL
- `duration` REAL NOT NULL
- `primary_category` TEXT NOT NULL (indexed)
- `secondary_categories` JSON NOT NULL DEFAULT `[]`
- `viral_score` REAL NOT NULL (indexed)
- `hook_strength` REAL DEFAULT 0.0
- `emotional_intensity` REAL DEFAULT 0.0
- `score_breakdown` JSON NOT NULL DEFAULT `{}`
- `context_summary` TEXT NOT NULL
- `transcript` TEXT NOT NULL
- `speaker_info` JSON NOT NULL DEFAULT `{}`
- `hook_suggestions` JSON NOT NULL DEFAULT `[]`
- `suggested_title` TEXT DEFAULT ''
- `suggested_hook` TEXT DEFAULT ''
- `suggested_caption_style` TEXT DEFAULT 'bold_podcast'
- `music_mood` TEXT DEFAULT 'ambient'
- `editing_style` TEXT DEFAULT 'normal'
- `confidence` REAL DEFAULT 0.0
- `selection_reason` JSON NOT NULL DEFAULT `[]`
- `is_favorite` BOOLEAN DEFAULT 0
- `is_rejected` BOOLEAN DEFAULT 0
- `duplicate_group_id` TEXT NULL
- `created_at` DATETIME NOT NULL

### 7. `clips`
- `id` TEXT PK (UUID)
- `moment_id` TEXT FK -> `detected_moments.id` ON DELETE SET NULL (indexed)
- `video_id` TEXT FK -> `videos.id` ON DELETE CASCADE (indexed)
- `project_id` TEXT FK -> `projects.id` ON DELETE CASCADE (indexed)
- `name` TEXT NOT NULL
- `start_time` REAL NOT NULL
- `end_time` REAL NOT NULL
- `duration` REAL NOT NULL
- `aspect_ratio` TEXT DEFAULT '9:16'
- `variation_type` TEXT DEFAULT 'clean' (`clean`, `fast_paced`, `meme`, `cinematic`, `podcast`)
- `opening_style` TEXT DEFAULT 'chronological'
- `status` TEXT DEFAULT 'ready' (`pending`, `extracting`, `ready`, `failed`)
- `source_file` TEXT DEFAULT ''
- `thumbnail_path` TEXT DEFAULT ''
- `created_at` DATETIME NOT NULL

### 8. `editing_projects`
- `id` TEXT PK (UUID)
- `clip_id` TEXT FK -> `clips.id` ON DELETE CASCADE (indexed)
- `title` TEXT NOT NULL
- `edit_configuration` JSON NOT NULL DEFAULT `{}`
- `timeline_configuration` JSON NOT NULL DEFAULT `{}`
- `version` INTEGER DEFAULT 1
- `autosave_snapshot` JSON NULL
- `updated_at` DATETIME NOT NULL

### 9. `media_assets`
- `id` TEXT PK (UUID)
- `asset_type` TEXT NOT NULL (`music`, `meme`, `sfx`, `image`, `video_overlay`) (indexed)
- `name` TEXT NOT NULL
- `category` TEXT DEFAULT 'general'
- `mood` TEXT DEFAULT ''
- `file_path` TEXT NOT NULL
- `duration` REAL DEFAULT 0.0
- `bpm` INTEGER NULL
- `source` TEXT DEFAULT 'user_upload'
- `license_information` JSON NOT NULL DEFAULT `{}`
- `metadata` JSON NOT NULL DEFAULT `{}`
- `created_at` DATETIME NOT NULL

### 10. `export_jobs`
- `id` TEXT PK (UUID)
- `editing_project_id` TEXT FK -> `editing_projects.id` ON DELETE CASCADE (indexed)
- `output_path` TEXT NOT NULL
- `format` TEXT DEFAULT 'mp4'
- `codec` TEXT DEFAULT 'h264'
- `resolution` TEXT DEFAULT '1080p'
- `aspect_ratio` TEXT DEFAULT '9:16'
- `fps` REAL DEFAULT 30.0
- `status` TEXT NOT NULL (`waiting`, `processing`, `rendering`, `completed`, `failed`, `cancelled`) (indexed)
- `progress` REAL DEFAULT 0.0
- `render_speed` TEXT DEFAULT ''
- `eta_seconds` REAL NULL
- `error_message` TEXT NULL
- `created_at` DATETIME NOT NULL
- `completed_at` DATETIME NULL

### 11. `creator_profiles`
- `id` TEXT PK (UUID)
- `creator_name` TEXT NOT NULL UNIQUE
- `creator_type` TEXT NOT NULL (`streamer`, `podcast`, `gaming`, `educational`, `motivational`, `other`)
- `preferences` JSON NOT NULL DEFAULT `{}`
- `category_weights` JSON NOT NULL DEFAULT `{}`
- `editing_presets` JSON NOT NULL DEFAULT `{}`
- `created_at` DATETIME NOT NULL
- `updated_at` DATETIME NOT NULL

### 12. `user_feedback`
- `id` TEXT PK (UUID)
- `moment_id` TEXT FK -> `detected_moments.id` ON DELETE CASCADE (indexed)
- `creator_profile_id` TEXT FK -> `creator_profiles.id` ON DELETE SET NULL
- `feedback_type` TEXT NOT NULL
- `feedback_value` JSON NOT NULL DEFAULT `{}`
- `created_at` DATETIME NOT NULL

### 13. `app_settings`
- `key` TEXT PK
- `value` JSON NOT NULL
- `is_secret` BOOLEAN DEFAULT 0
- `updated_at` DATETIME NOT NULL
