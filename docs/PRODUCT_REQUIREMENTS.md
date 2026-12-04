# ViralCut AI — Product Requirements Document (PRD)

**Version:** 1.0  
**Target Platform:** Windows 10/11 Desktop (Electron + React + TypeScript + Python/FastAPI + FFmpeg)  
**Hardware Target:** NVIDIA CUDA GPU (e.g., RTX 3050 6GB VRAM) with automatic CPU fallback  

---

## 1. Product Vision & Scope

ViralCut AI is a local-first, hybrid-AI desktop video clipping and editing studio engineered for long-form creators (live streamers, gaming creators, IRL streamers, podcasters, interviewers, educators, and motivational speakers). Unlike simple subtitle overlays or cloud-only wrappers, ViralCut AI performs multimodal analysis (speech transcription, speaker diarization, audio events, scene cuts, facial expressions, and semantic conversation context) to discover complete, context-preserving moments and transform them into multi-aspect-ratio short-form videos with automatic captions, adaptive titles, music matching, meme/GIF suggestions, and full manual timeline editing.

### Core Principles
1. **Real & Non-Destructive:** Zero fake AI outputs or hardcoded analysis. Original source media is never overwritten. Every AI decision (timestamps, categories, scores, hooks, captions, titles, memes, music, reframing) is inspectable and manually editable.
2. **Offline-Capable Hybrid AI:** Local pipelines (`faster-whisper`, VAD, PySceneDetect, OpenCV/MediaPipe, librosa, heuristic/local LLM context) operate fully offline. Cloud LLM/multimodal providers (OpenAI / Gemini / Anthropic-compatible) run only when explicitly configured and consented by the user.
3. **VRAM-Safe Execution:** Explicitly probes CUDA availability and VRAM capacity (e.g., 6 GB budget), loads/unloads heavy models sequentially, uses candidate-gated deep analysis, and falls back gracefully to CPU.
4. **Stage-Agnostic Entry:** Users can run the full pipeline from a raw 2-hour VOD or import pre-clipped videos directly into the Clip Editor or Export Center.
5. **Compliance & Security:** API keys and OAuth tokens are never exposed to the renderer or written to logs. Platform adapters (YouTube, Twitch, Kick, Google Drive) strictly honor authorized access and surface clear compatibility/permission states without bypassing DRM or restrictions.

---

## 2. Functional Requirements Matrix

| Domain | Requirements |
|---|---|
| **Import Center & Library** | Drag-and-drop, multi-file & folder import (MP4, MOV, MKV, AVI, WEBM, M4V, etc.); FFprobe metadata (duration, resolution, FPS, video/audio codecs, file size); thumbnail generation; unified `Video` record; search, filter (source, duration, status), sort; safe delete (library reference only); source adapters for YouTube, Twitch, Kick, Google Drive OAuth. |
| **AI Analysis Engine** | Word-level & sentence-level transcription (`faster-whisper`, multilingual + Hinglish/English, confidence scores, manual correction); speaker identification/diarization & manual speaker assignment; audio event detection (laughter, shouting/screaming, silence/pauses, applause, excitement); scene detection & frame sampling; facial expression/face tracking (OpenCV/MediaPipe); conversation context understanding. |
| **Intelligence Modes** | **Streamer Mode:** 10 categories (Funny, Memes, Dark Humour, Sarcasm, Roasting, Rage, Shocking, Drama/Controversies, Emotional, Motivational) + sensitivity sliders + category priority weights.<br>**Podcast Mode:** 10 categories (Motivation, Emotional, Life Reality, Money & Business, Luxury & Lifestyle, Education & Learning, Relationships, Controversial Opinions, Storytelling, Inspirational) + thought-completeness scoring. |
| **Universal Moment Engine** | Candidate pre-filtering -> deep multimodal analysis -> configurable 0–100 viral scoring (9 weighted parameters, mode-adjusted) -> full structured JSON output -> transcript/overlap duplicate detection (remove / keep best / keep all). |
| **Intelligent Clipping** | Presets (10s, 15s, 20s, 30s, 45s, 60s, 90s, 120s, custom); sentence/punchline-aware boundary snapping; opening styles (chronological, natural hook, question, curiosity, bold, context-first); 5 edit variations (Clean, Fast-paced, Meme, Cinematic, Podcast). |
| **Title Studio** | 1-word, 3-word, 5-word hooks + 8 title styles (curiosity, emotional, motivational, funny, controversial, story, question, shock); >=10 options per clip; accuracy/clickbait/readability checks. |
| **Caption Engine** | Word-by-word active-word highlighting; 10 presets; full typography/box/animation controls; safe-zone positioning; manual transcript/timing edit, merge/split segments, speaker labels, SRT/VTT import & export. |
| **Meme & Music Engines** | Context-triggered meme/GIF/SFX suggestions with approval gate, asset library (GIF/PNG/JPEG/WEBP/transparent video), transform & fade controls, license tracking. Mood-matched instrumental music library, license metadata, speech-first ducking, independent original/music/SFX volume sliders (50% default music preset), fade/offset/normalization. |
| **Composition & Backgrounds** | Aspect ratios (9:16, 1:1, 4:3, 16:9, 4:5, 3:4, custom); smart face/speaker tracking, split-screen/stacked multi-speaker, fit/fill; ratio-adaptive automatic title layout engine + manual drag/resize override; 9 background modes (solid black/white, blurred/sharp duplicate video, custom image/video, gradient, brand, transparent). |
| **Professional Editor** | 4-panel workspace (Assets, Preview+Safe Zones, Multi-Track Timeline, Inspector); drag-drop, trim, split, delete, duplicate, snap, zoom, undo/redo, frame step, waveform, keyframes, track lock/mute/solo/hide; non-destructive effects (zoom, punch-in, freeze frame, speed/slow-mo, fades, transitions, color grading, blur/sharpen/vignette); 4 customizable presets (Clean, Normal, Aggressive, Cinematic); autosave & crash recovery. |
| **Batch Export & Profiles** | Multi-clip × multi-ratio × multi-style batch queue; MP4/MOV (H.264/H.265/AAC); 720p/1080p/1440p/4K/custom; naming templates; queue status, ETA, speed, cancel, retry; Creator Profiles + User Feedback loop. |

---

## 3. Navigation & Workspace Screens

1. **Dashboard** — Real DB metrics (imported videos, analyzed hours, detected moments, generated clips, pending jobs, completed exports, recent projects & activity).
2. **Video Library** — Searchable, filterable unified catalog of imported media and linked clips.
3. **Import Center** — Local drag-and-drop/folder queue + YouTube, Twitch, Kick, and Google Drive adapters.
4. **AI Analyzer** — Video preview, mode/profile selector, category priorities, sensitivity/duration/score controls, real-time WebSocket progress & logs, cancellation.
5. **Detected Moments** — Moment cards with thumbnail, timestamps, viral breakdown, summary, hook, transcript preview, inline editing, duplicate controls, clip generation & variations.
6. **Clip Editor** — Full 4-panel non-destructive video editor with live preview, safe-zone overlay, multi-track timeline, title/caption/meme/music/background/effects inspectors.
7. **Music Library** — Mood-tagged tracks, license metadata, preview player, upload custom tracks.
8. **Meme Library** — Categorized reaction GIFs/images/SFX, upload custom assets, license tracking.
9. **Export Center** — Batch builder, encoding presets, naming templates, live render queue with retry/cancel.
10. **Creator Profiles** — Unlimited creator presets + feedback analytics.
11. **Project History** — Saved projects, autosave snapshots, recovery.
12. **Settings** — Hybrid AI routing (Local / Cloud / Hybrid), encrypted API keys, GPU/CUDA & VRAM limits, storage & cache management, defaults, account connections, privacy.
