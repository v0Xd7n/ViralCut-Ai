from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from app.core.config import settings
from app.core.logging import logger


SUPPORTED_VIDEO_EXTENSIONS = {
    ".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v", ".flv", ".wmv", ".ts", ".mts", ".3gp"
}


@dataclass
class VideoMetadata:
    duration: float
    width: int
    height: int
    fps: float
    video_codec: str
    audio_codec: str
    has_audio: bool
    file_size: int
    raw: Dict[str, Any]


def _parse_fps(rate_str: str) -> float:
    if not rate_str or rate_str == "0/0":
        return 0.0
    if "/" in rate_str:
        num, den = rate_str.split("/", 1)
        try:
            d = float(den)
            return round(float(num) / d, 3) if d != 0 else 0.0
        except ValueError:
            return 0.0
    try:
        return round(float(rate_str), 3)
    except ValueError:
        return 0.0


class FFmpegService:
    """Thin, safe wrapper around FFmpeg and FFprobe subprocess invocations."""

    @property
    def ffmpeg(self) -> str:
        path = settings.resolve_ffmpeg()
        if not path:
            raise RuntimeError("FFmpeg binary not found. Please install FFmpeg or set FFMPEG_PATH.")
        return path

    @property
    def ffprobe(self) -> str:
        path = settings.resolve_ffprobe()
        if not path:
            raise RuntimeError("FFprobe binary not found. Please install FFmpeg/FFprobe or set FFPROBE_PATH.")
        return path

    def is_available(self) -> bool:
        return bool(settings.resolve_ffmpeg() and settings.resolve_ffprobe())

    def has_nvenc(self) -> bool:
        if not self.is_available():
            return False
        try:
            res = subprocess.run(
                [self.ffmpeg, "-hide_banner", "-encoders"],
                capture_output=True,
                text=True,
                timeout=10,
            )
            return "h264_nvenc" in res.stdout
        except Exception:
            return False

    def probe_video(self, file_path: Path) -> VideoMetadata:
        if not file_path.is_file():
            raise FileNotFoundError(f"Video file not found: {file_path}")
        cmd = [
            self.ffprobe,
            "-v", "quiet",
            "-analyzeduration", "5000000",
            "-probesize", "5000000",
            "-print_format", "json",
            "-show_format",
            "-show_streams",
            str(file_path),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        if res.returncode != 0:
            raise RuntimeError(f"FFprobe failed for {file_path.name}: {res.stderr.strip()}")
        data = json.loads(res.stdout or "{}")
        streams = data.get("streams", [])
        fmt = data.get("format", {})
        video_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
        if not video_stream:
            raise ValueError(f"No video stream found in {file_path.name}")
        audio_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)

        duration = float(fmt.get("duration") or video_stream.get("duration") or 0.0)
        width = int(video_stream.get("width") or 0)
        height = int(video_stream.get("height") or 0)
        fps = _parse_fps(video_stream.get("r_frame_rate") or video_stream.get("avg_frame_rate") or "0/0")
        video_codec = str(video_stream.get("codec_name") or "")
        audio_codec = str(audio_stream.get("codec_name") or "") if audio_stream else ""
        has_audio = audio_stream is not None
        file_size = int(fmt.get("size") or file_path.stat().st_size)

        return VideoMetadata(
            duration=round(duration, 3),
            width=width,
            height=height,
            fps=fps,
            video_codec=video_codec,
            audio_codec=audio_codec,
            has_audio=has_audio,
            file_size=file_size,
            raw=data,
        )

    def generate_thumbnail(
        self,
        video_path: Path,
        output_path: Path,
        timestamp: float = 1.0,
        width: int = 480,
    ) -> Path:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        cmd = [
            self.ffmpeg,
            "-y",
            "-noaccurate_seek",
            "-ss", f"{max(0.0, timestamp):.3f}",
            "-i", str(video_path),
            "-vframes", "1",
            "-vf", f"scale={width}:-2",
            "-q:v", "3",
            str(output_path),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=45)
        if res.returncode != 0 or not output_path.is_file():
            # Retry at 0.0s in case video is shorter than timestamp
            cmd[4] = "0.000"
            res2 = subprocess.run(cmd, capture_output=True, text=True, timeout=45)
            if res2.returncode != 0 or not output_path.is_file():
                raise RuntimeError(f"Thumbnail generation failed: {res2.stderr.strip()}")
        return output_path

    def extract_audio_wav(
        self,
        video_path: Path,
        output_wav: Path,
        sample_rate: int = 16000,
    ) -> Path:
        output_wav.parent.mkdir(parents=True, exist_ok=True)
        cmd = [
            self.ffmpeg,
            "-y",
            "-i", str(video_path),
            "-vn",
            "-acodec", "pcm_s16le",
            "-ar", str(sample_rate),
            "-ac", "1",
            str(output_wav),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)
        if res.returncode != 0:
            raise RuntimeError(f"Audio extraction failed: {res.stderr.strip()}")
        return output_wav

    def extract_clip(
        self,
        source_path: Path,
        output_path: Path,
        start_time: float,
        end_time: float,
        reencode: bool = True,
    ) -> Path:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        duration = max(0.2, end_time - start_time)
        cmd = [
            self.ffmpeg,
            "-y",
            "-ss", f"{max(0.0, start_time):.3f}",
            "-i", str(source_path),
            "-t", f"{duration:.3f}",
        ]
        if reencode:
            cmd.extend([
                "-c:v", "libx264",
                "-preset", "veryfast",
                "-crf", "20",
                "-c:a", "aac",
                "-b:a", "192k",
                "-movflags", "+faststart",
            ])
        else:
            cmd.extend(["-c", "copy"])
        cmd.append(str(output_path))
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
        if res.returncode != 0:
            raise RuntimeError(f"Clip extraction failed: {res.stderr.strip()}")
        return output_path

    def extract_and_merge_clips(
        self,
        source_path: Path,
        output_path: Path,
        parts: List[tuple[float, float]],
        has_audio: bool = True,
    ) -> Path:
        """Cut multiple non-contiguous time spans and concatenate them seamlessly into one clip."""
        if not parts:
            raise ValueError("At least one clip part is required")
        if len(parts) == 1:
            return self.extract_clip(source_path, output_path, parts[0][0], parts[0][1], reencode=True)

        output_path.parent.mkdir(parents=True, exist_ok=True)
        inputs: List[str] = []
        filter_nodes: List[str] = []
        concat_streams: List[str] = []
        for idx, (st, en) in enumerate(parts):
            dur = max(0.3, en - st)
            inputs.extend(["-ss", f"{max(0.0, st):.3f}", "-t", f"{dur:.3f}", "-i", str(source_path)])
            filter_nodes.append(f"[{idx}:v]fps=30,scale=trunc(iw/2)*2:trunc(ih/2)*2,setsar=1,format=yuv420p[v{idx}]")
            if has_audio:
                filter_nodes.append(f"[{idx}:a]aresample=44100,aformat=sample_rates=44100:channel_layouts=stereo[a{idx}]")
                concat_streams.append(f"[v{idx}][a{idx}]")
            else:
                concat_streams.append(f"[v{idx}]")

        if has_audio:
            filter_nodes.append(f"{''.join(concat_streams)}concat=n={len(parts)}:v=1:a=1[vout][aout]")
            maps = ["-map", "[vout]", "-map", "[aout]", "-c:a", "aac", "-b:a", "192k"]
        else:
            filter_nodes.append(f"{''.join(concat_streams)}concat=n={len(parts)}:v=1:a=0[vout]")
            maps = ["-map", "[vout]"]

        cmd = (
            [self.ffmpeg, "-y"]
            + inputs
            + ["-filter_complex", ";".join(filter_nodes)]
            + maps
            + ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-movflags", "+faststart", str(output_path)]
        )
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
        if res.returncode != 0:
            raise RuntimeError(f"Clip merge failed: {res.stderr.strip()[-600:]}")
        return output_path

    def run_with_progress(
        self,
        cmd: List[str],
        total_duration: float,
        on_progress: Optional[Callable[[float, str], None]] = None,
        cancel_check: Optional[Callable[[], bool]] = None,
    ) -> None:
        """Execute an FFmpeg command streaming `-progress pipe:1` metrics without stderr pipe deadlock."""
        import threading
        from collections import deque

        full_cmd = [self.ffmpeg, "-y", "-progress", "pipe:1", "-nostats"] + cmd
        logger.info("Running FFmpeg render command: %s", " ".join(full_cmd[:12]))
        proc = subprocess.Popen(
            full_cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        stderr_tail: deque[str] = deque(maxlen=40)

        def _drain_stderr():
            if proc.stderr:
                for err_line in proc.stderr:
                    stderr_tail.append(err_line)

        err_thread = threading.Thread(target=_drain_stderr, daemon=True)
        err_thread.start()

        speed_str = ""
        try:
            assert proc.stdout is not None
            for line in proc.stdout:
                if cancel_check and cancel_check():
                    proc.terminate()
                    raise InterruptedError("FFmpeg job cancelled by user")
                line = line.strip()
                if line.startswith("speed="):
                    speed_str = line.split("=", 1)[1].strip()
                elif line.startswith("out_time_ms=") and total_duration > 0:
                    try:
                        out_sec = float(line.split("=", 1)[1]) / 1_000_000.0
                        pct = min(99.5, max(0.0, (out_sec / total_duration) * 100.0))
                        if on_progress:
                            on_progress(pct, speed_str)
                    except ValueError:
                        pass
            ret = proc.wait()
            err_thread.join(timeout=2)
            if ret != 0:
                stderr_out = "".join(stderr_tail)
                raise RuntimeError(f"FFmpeg render failed (exit {ret}): {stderr_out[-600:]}")
            if on_progress:
                on_progress(100.0, speed_str)
        finally:
            if proc.poll() is None:
                proc.kill()


ffmpeg_service = FFmpegService()
