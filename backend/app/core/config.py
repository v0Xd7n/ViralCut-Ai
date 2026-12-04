from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Optional
from pydantic_settings import BaseSettings, SettingsConfigDict


def _find_repo_root() -> Path:
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / "backend").is_dir() and (parent / "shared").is_dir():
            return parent
    return here.parents[3]


REPO_ROOT = _find_repo_root()


def find_ffmpeg_binary(name: str = "ffmpeg", configured: str = "") -> Optional[str]:
    """Locate ffmpeg/ffprobe from explicit config, PATH, or WinGet package directory."""
    if configured and Path(configured).is_file():
        return configured
    found = shutil.which(name)
    if found:
        return found
    # Check WinGet Gyan.FFmpeg package paths on Windows
    local_app = os.environ.get("LOCALAPPDATA", "")
    if local_app:
        winget_dir = Path(local_app) / "Microsoft" / "WinGet" / "Packages"
        if winget_dir.is_dir():
            exe_name = f"{name}.exe" if os.name == "nt" else name
            for candidate in winget_dir.glob(f"*FFmpeg*/**/{exe_name}"):
                if candidate.is_file():
                    return str(candidate)
        links_dir = Path(local_app) / "Microsoft" / "WinGet" / "Links"
        link_exe = links_dir / (f"{name}.exe" if os.name == "nt" else name)
        if link_exe.is_file():
            return str(link_exe)
    for common in [
        Path("C:/ffmpeg/bin") / f"{name}.exe",
        Path("C:/Program Files/ffmpeg/bin") / f"{name}.exe",
    ]:
        if common.is_file():
            return str(common)
    return None


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(REPO_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    viralcut_host: str = "127.0.0.1"
    viralcut_port: int = 8765
    viralcut_debug: bool = False

    viralcut_storage_dir: str = str(REPO_ROOT / "storage")
    viralcut_database_url: str = ""

    ffmpeg_path: str = ""
    ffprobe_path: str = ""

    ai_routing_mode: str = "local_only"  # local_only | cloud_only | hybrid_auto
    cloud_upload_consent: bool = False

    prefer_cuda: bool = True
    max_vram_usage_ratio: float = 0.80
    whisper_model_size: str = "base"
    whisper_compute_type: str = "auto"

    openai_api_key: str = ""
    gemini_api_key: str = ""
    anthropic_api_key: str = ""

    youtube_api_key: str = ""
    twitch_client_id: str = ""
    twitch_client_secret: str = ""
    google_drive_client_id: str = ""
    google_drive_client_secret: str = ""

    @property
    def storage_dir(self) -> Path:
        p = Path(self.viralcut_storage_dir)
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def database_url(self) -> str:
        if self.viralcut_database_url:
            return self.viralcut_database_url
        db_path = (self.storage_dir / "viralcut.db").resolve()
        return f"sqlite:///{db_path.as_posix()}"

    @property
    def projects_dir(self) -> Path:
        d = self.storage_dir / "projects"
        d.mkdir(parents=True, exist_ok=True)
        return d

    @property
    def thumbnails_dir(self) -> Path:
        d = self.storage_dir / "thumbnails"
        d.mkdir(parents=True, exist_ok=True)
        return d

    @property
    def transcripts_dir(self) -> Path:
        d = self.storage_dir / "transcripts"
        d.mkdir(parents=True, exist_ok=True)
        return d

    @property
    def clips_dir(self) -> Path:
        d = self.storage_dir / "clips"
        d.mkdir(parents=True, exist_ok=True)
        return d

    @property
    def cache_dir(self) -> Path:
        d = self.storage_dir / "cache"
        d.mkdir(parents=True, exist_ok=True)
        return d

    @property
    def assets_dir(self) -> Path:
        d = self.storage_dir / "assets"
        for sub in ("music", "memes", "sfx", "images", "video_overlays"):
            (d / sub).mkdir(parents=True, exist_ok=True)
        return d

    @property
    def exports_dir(self) -> Path:
        d = self.storage_dir / "exports"
        d.mkdir(parents=True, exist_ok=True)
        return d

    @property
    def presets_dir(self) -> Path:
        return REPO_ROOT / "shared" / "presets"

    def resolve_ffmpeg(self) -> Optional[str]:
        return find_ffmpeg_binary("ffmpeg", self.ffmpeg_path)

    def resolve_ffprobe(self) -> Optional[str]:
        return find_ffmpeg_binary("ffprobe", self.ffprobe_path)


settings = Settings()
