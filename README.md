# ViralCut AI — Desktop Video Clipping & Editing Studio

ViralCut AI is a production-oriented desktop studio (Electron + React + TypeScript + Python/FastAPI + FFmpeg + Hybrid AI) for analyzing long-form streamer and podcast videos, detecting context-preserving viral moments, and turning them into multi-aspect-ratio short-form clips with word-by-word captions, adaptive titles, mood-matched ducked music, meme/SFX overlays, and full non-destructive timeline editing.

---

## Architecture & Documentation

- [PRODUCT_REQUIREMENTS.md](docs/PRODUCT_REQUIREMENTS.md)
- [SYSTEM_ARCHITECTURE.md](docs/SYSTEM_ARCHITECTURE.md)
- [DEVELOPMENT_ROADMAP.md](docs/DEVELOPMENT_ROADMAP.md)
- [DATABASE_SCHEMA.md](docs/DATABASE_SCHEMA.md)
- [API_SPECIFICATION.md](docs/API_SPECIFICATION.md)
- [TASK_TRACKER.md](docs/TASK_TRACKER.md)

---

## Prerequisites (Windows 10/11)

1. **Python 3.11 – 3.14** (`python --version`)
2. **Node.js 20+** and npm (`node --version`)
3. **FFmpeg & FFprobe** (on `PATH` or installed via WinGet `winget install Gyan.FFmpeg`)
4. **Optional GPU Acceleration:** NVIDIA GPU with up-to-date CUDA drivers for `faster-whisper` CUDA inference and `h264_nvenc` / `hevc_nvenc` hardware encoding (automatic CPU fallback is built in).

---

## Setup & Installation

### 1. Environment Configuration
Copy `.env.example` to `.env` if you want custom ports, storage directories, or API keys (API keys can also be configured securely in **Settings** inside the app, encrypted at rest):
```powershell
copy .env.example .env
```

### 2. Backend Setup (Python + FastAPI + AI Stack)
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install --upgrade pip
pip install -r requirements.txt
```

### 3. Frontend & Electron Setup
```powershell
cd desktop
npm.cmd install
# If npm install scripts were skipped by npm allowScripts policy:
node node_modules\esbuild\install.js
node node_modules\electron\install.js
```

---

## Running ViralCut AI

### Option A: Desktop Application (Production Build)
```powershell
cd desktop
npm.cmd run build
npm.cmd start
```
Electron automatically launches the FastAPI backend sidecar on `http://127.0.0.1:8765` and closes it cleanly on exit.

### Option B: Development Mode (Hot Reload)
Terminal 1 — Backend:
```powershell
cd backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8765 --reload
```
Terminal 2 — Vite Dev Server:
```powershell
cd desktop
npm.cmd run dev:vite
```
Terminal 3 — Electron pointing to Vite:
```powershell
cd desktop
$env:VITE_DEV_SERVER_URL="http://localhost:5173"
$env:VIRALCUT_EXTERNAL_BACKEND="1"
npx electron dist-electron/main.js
```

### Building the Windows Installer
```powershell
cd desktop
npm.cmd run package:win
```
Installer outputs are generated in `desktop/release/`.

---

## Running Automated Tests

```powershell
backend\.venv\Scripts\python.exe -m pytest tests\ -v
```
Tests generate real synthetic media via FFmpeg, verify local import, metadata probing, caption ASS/SRT/VTT generation, Streamer/Podcast moment detection, Title Studio quality checks, clip extraction + variations, autosave, encrypted settings, and multi-ratio FFmpeg batch exports (9:16 and 1:1).

---

## Troubleshooting

- **PowerShell `npm.ps1` execution policy error:** Run `npm.cmd` instead of `npm` in PowerShell.
- **FFmpeg not found:** Install via `winget install --id Gyan.FFmpeg --exact` or set `FFMPEG_PATH` / `FFPROBE_PATH` in `.env`.
- **CUDA OOM on 4–6 GB GPUs:** ViralCut AI monitors free VRAM and sequentially unloads models or falls back to CPU `int8` automatically. You can also lower `WHISPER_MODEL_SIZE` to `tiny` or `base` in Settings.
- **Third-Party Sources (YouTube / Twitch / Kick / Google Drive):** ViralCut AI never bypasses DRM, private restrictions, or platform protections. Twitch Helix and Google Drive OAuth require configuring your own API client credentials in Settings.
