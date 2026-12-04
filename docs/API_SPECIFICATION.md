# ViralCut AI — API Specification (`/api/v1`)

Base URL: `http://127.0.0.1:8765/api/v1`  
WebSocket URL: `ws://127.0.0.1:8765/ws/jobs`  
Interactive OpenAPI docs available at `/docs`.

---

## Health & System
- `GET /health` — Backend health, FFmpeg availability, GPU/CUDA status, VRAM stats, disk free space.
- `GET /dashboard/stats` — Real DB aggregates (videos, analyzed hours, moments, clips, pending jobs, completed exports, recent activity).

## Projects
- `POST /projects` — Create a project (`{ name, description, project_settings }`).
- `GET /projects` — List projects sorted by `updated_at` desc.
- `GET /projects/{project_id}` — Get single project + counts.
- `PUT /projects/{project_id}` — Update project.
- `DELETE /projects/{project_id}` — Delete project reference (never deletes original source media).

## Videos & Imports
- `POST /videos/import` — Import local file(s) or folder (`{ project_id, paths: string[] }`) or multipart upload.
- `POST /videos/import/source` — Import via YouTube / Twitch / Kick / Google Drive adapter (`{ project_id, source_type, url_or_id, options }`).
- `GET /videos` — List videos (filters: `project_id`, `source_type`, `status`, `min_duration`, `max_duration`, `search`, `sort`).
- `GET /videos/{video_id}` — Detailed video record, streams/thumbnails, linked moments & clips count.
- `DELETE /videos/{video_id}` — Remove video reference from library (preserves source file on disk).
- `GET /videos/{video_id}/stream` — Range-supported HTTP video streaming for preview player.
- `GET /videos/{video_id}/thumbnail` — Serve generated thumbnail image.
- `GET /videos/{video_id}/waveform` — Serve/compute audio waveform peaks for timeline.

## AI Analysis & Transcripts
- `POST /videos/{video_id}/analyze` — Start analysis job (`{ mode, creator_profile_id, categories, sensitivities, priorities, min_duration, max_duration, min_viral_score, max_clips, duplicate_strategy, ai_routing }`).
- `GET /analysis/{job_id}` — Get analysis job status, progress, current stage, logs.
- `POST /analysis/{job_id}/cancel` — Cancel running analysis job cleanly.
- `GET /videos/{video_id}/transcript` — Get word-level & sentence-level transcript + speaker timeline.
- `PUT /videos/{video_id}/transcript/{segment_id}` — Manually edit transcript text, timings, or speaker ID.
- `GET /videos/{video_id}/transcript/export?format=srt|vtt` — Export transcript/captions.
- `POST /videos/{video_id}/transcript/import` — Import SRT/VTT captions.

## Detected Moments
- `GET /videos/{video_id}/moments` — List detected moments (filters: `category`, `min_score`, `include_rejected`, `deduplicate`).
- `GET /moments/{moment_id}` — Get moment detail.
- `PATCH /moments/{moment_id}` — Edit timestamps, category, favorite, rejected, title, hook.
- `POST /moments/{moment_id}/feedback` — Submit user feedback (`good_clip`, `bad_clip`, `wrong_category`, `weak_hook`, `bad_music`, `too_much_editing`, `too_little_editing`, `cut_too_early`, `missing_context`, `good_meme_placement`).
- `POST /moments/{moment_id}/titles` — Generate/regenerate 10+ AI hooks & titles with quality checks.

## Clips & Variations
- `POST /moments/{moment_id}/generate-clip` — Extract clip (`{ start_time, end_time, aspect_ratio, variation_type, opening_style, editing_style }`).
- `POST /clips/import-direct` — Import pre-cut clip directly into editor without running AI analysis.
- `POST /clips/{clip_id}/variations` — Generate variations (`clean`, `fast_paced`, `meme`, `cinematic`, `podcast`).
- `GET /clips` — List generated/imported clips (`project_id`, `video_id`, `moment_id`).
- `GET /clips/{clip_id}/stream` — Range-supported clip video stream.

## Editing Projects & Rendering
- `POST /editing-projects` — Create editing project for a clip (auto-initializes captions, title placement, music mood, safe zones).
- `GET /editing-projects/{project_id}` — Load full editing & timeline state.
- `PUT /editing-projects/{project_id}` — Save/autosave editing & timeline state (increments version).
- `POST /editing-projects/{project_id}/apply-preset` — Apply `clean`, `normal`, `aggressive`, or `cinematic` preset.
- `POST /editing-projects/{project_id}/suggest-memes` — Get context-aware meme/GIF/SFX placements (unapproved by default).
- `POST /editing-projects/{project_id}/suggest-music` — Match background music tracks by mood + vocal-free preference.
- `POST /editing-projects/{project_id}/render` — Render preview or intermediate file.

## Media Assets (Music & Memes)
- `GET /assets?asset_type=music|meme|sfx|image` — List music/meme/SFX/background assets with license metadata.
- `POST /assets/upload` — Upload user music/meme/SFX/background file with license info.
- `GET /assets/{asset_id}/file` — Stream/serve asset file.
- `DELETE /assets/{asset_id}` — Remove uploaded asset.

## Batch Export Center
- `POST /exports` — Enqueue single or batch export (`{ items: [{ editing_project_id, aspect_ratio, editing_style, resolution, format, codec, fps, video_bitrate, audio_bitrate, audio_normalize, output_dir, filename_template }] }`).
- `GET /exports` — List all export jobs.
- `GET /exports/{job_id}` — Get export job progress, ETA, speed, output path.
- `POST /exports/{job_id}/cancel` — Cancel waiting/running export.
- `POST /exports/{job_id}/retry` — Retry failed/cancelled export.

## Creator Profiles & Settings
- `POST /creator-profiles` / `GET /creator-profiles` / `PUT /creator-profiles/{id}` / `DELETE /creator-profiles/{id}`
- `GET /settings` — Get settings (secrets masked).
- `PUT /settings` — Update settings (AI keys encrypted at rest, routing mode, GPU/VRAM cap, storage paths, defaults, scoring weights).
- `GET /integrations/status` — Status of YouTube, Twitch, Kick, Google Drive adapters.
- `POST /integrations/google-drive/auth-url` / `POST /integrations/google-drive/disconnect` / `GET /integrations/google-drive/files`
- `POST /integrations/twitch/auth-url` / `POST /integrations/twitch/disconnect`
