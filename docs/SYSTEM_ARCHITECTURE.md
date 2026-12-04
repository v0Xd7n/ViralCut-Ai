# ViralCut AI — System Architecture

## 1. Architectural Overview

ViralCut AI uses a clean, decoupled **3-tier desktop architecture**:

```
┌──────────────────────────────────────────────────────────────────────┐
│ Electron Main Process (Node.js)                                      │
│  - BrowserWindow (contextIsolation: true, nodeIntegration: false)    │
│  - Preload IPC Bridge (validated file dialogs, backend health/port)  │
│  - Python FastAPI sidecar lifecycle & graceful shutdown              │
└───────────────────────────────┬──────────────────────────────────────┘
                                │ HTTP REST (/api/v1/*) + WebSocket (/ws/*)
┌───────────────────────────────▼──────────────────────────────────────┐
│ React + TypeScript Renderer (Vite + Zustand)                         │
│  - 12 Workspace Views + Modular Clip Editor & Multi-Track Timeline   │
│  - Real-time job progress store via WebSocket                        │
│  - Zero direct filesystem/secret access; communicates via REST/IPC   │
└───────────────────────────────┬──────────────────────────────────────┘
                                │
┌───────────────────────────────▼──────────────────────────────────────┐
│ Python FastAPI Backend (Async + Thread/Process Worker Pool)          │
│  ├── api/          Versioned REST routes + WebSocket progress hub    │
│  ├── core/         Config, logging (redacted), security/secrets      │
│  ├── database/     SQLAlchemy ORM + SQLite + schema migrations       │
│  ├── workers/      Persistent job queue, cancellation, recovery      │
│  ├── integrations/ YouTube, Twitch, Kick, Google Drive adapters      │
│  ├── ai/           Hybrid Router + CUDA/VRAM Manager                 │
│  │    ├── transcription/  faster-whisper + Silero/energy VAD         │
│  │    ├── diarization/    Speaker segmentation & face association    │
│  │    ├── emotion/        Audio events & prosody (librosa/numpy)     │
│  │    ├── vision/         PySceneDetect + OpenCV/MediaPipe/YOLO      │
│  │    ├── context/        Local heuristic + Cloud LLM analyzer       │
│  │    ├── classification/ Streamer (10) & Podcast (10) classifiers   │
│  │    ├── scoring/        Weighted 0-100 scorer & deduplicator       │
│  │    └── recommendations/Titles, hooks, memes, music matching       │
│  ├── video/        FFprobe, thumbnails, waveforms, smart reframing   │
│  ├── captions/     Word-level ASS/SRT/VTT generator & safe-zones     │
│  ├── music/        Mood catalog, ducking filtergraph builder         │
│  ├── memes/        Overlay library & positioning engine              │
│  └── editing/      Non-destructive edit graph -> FFmpeg render pipe  │
└──────────────────────────────────────────────────────────────────────┘
```

## 2. Key Architectural Decisions

### 2.1 Hybrid AI Routing & GPU/VRAM Management
- **GPU Manager (`backend/app/ai/gpu_manager.py`):** Queries `torch.cuda` / `nvidia-smi` for device name, total VRAM, and free VRAM. Enforces a configurable VRAM safety ceiling (default 80% of free VRAM, e.g., ~4.5 GB on an RTX 3050 6 GB).
- **Sequential Model Lifecycle:** Heavy models (e.g., `faster-whisper`, vision detectors) are loaded on demand via a lock-guarded model registry and explicitly unloaded (`del model; torch.cuda.empty_cache(); gc.collect()`) before switching stages so small GPUs never OOM.
- **CPU Fallback:** If CUDA is unavailable, fails initialization, or encounters `CUDA out of memory`, the manager automatically retries on CPU (`int8` for faster-whisper) and records the fallback event in job logs.
- **Hybrid Router (`backend/app/ai/router.py`):** Supports `local_only`, `cloud_only`, and `hybrid_auto`. Cloud calls (OpenAI-compatible or Gemini API) require explicit user consent (`cloud_upload_consent = True`) and an encrypted/stored API key. Only text transcripts/metadata (or explicitly consented frames) are sent—never raw video files without consent.

### 2.2 Non-Destructive Editing & FFmpeg Render Pipeline
- AI analysis writes immutable transcripts, speaker timelines, face-tracking keyframes, and detected moments to SQLite + cached JSON artifacts in `storage/`.
- Every clip produces an `EditingProject` containing JSON `edit_configuration` (source trim, aspect ratio, crop/tracking mode, background mode, title style & position, caption preset & overrides, music track + ducking, meme overlays, effects, speed) and `timeline_configuration` (multi-track items & keyframes).
- Changing caption styles, titles, music, or effects **never** triggers re-analysis.
- On render/export, `editing/renderer.py` compiles the `EditingProject` into a deterministic FFmpeg `filter_complex` pipeline:
  1. Source trim + speed/freeze/color/zoom transforms
  2. Aspect-ratio canvas + background mode (blur/sharp duplicate, solid, gradient, image/video)
  3. Face-tracked or split-screen foreground placement
  4. Meme/GIF/PNG overlays with timestamps, opacity, fades, and transforms
  5. ASS subtitle burn-in with word-level `\k` / active-word color highlighting and safe-zone margins
  6. Adaptive title overlay (drawn via PIL/FFmpeg `overlay` or `drawtext` with exact aspect-ratio geometry)
  7. Audio mix: original speech (with normalization) + ducked background music (`sidechaincompress` / speech-envelope volume curve) + SFX overlays
  8. Hardware-accelerated encode (`h264_nvenc` / `hevc_nvenc` when supported, automatic fallback to `libx264` / `libx265`).

### 2.3 Security & Data Protection
- Electron runs with `contextIsolation: true`, `nodeIntegration: false`, `sandbox: true`, and strict `preload.ts` channel allowlists.
- Backend binds exclusively to `127.0.0.1` on a configured port.
- API keys & OAuth tokens are encrypted at rest using Fernet (key derived/stored in OS user local app data / Windows DPAPI where available) and masked (`sk-...xxxx`) in API responses and completely omitted from logs.
- All file paths are canonicalized and validated against allowed roots or explicit user-selected files to prevent path traversal.
