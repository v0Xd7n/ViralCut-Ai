from __future__ import annotations

import gc
import os
import subprocess
import sys
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from app.core.config import settings
from app.core.logging import logger


def register_cuda_dll_paths() -> None:
    """Expose pip-installed nvidia-cublas-cu12 / nvidia-cudnn-cu12 DLL directories on Windows."""
    if os.name != "nt":
        return
    for sp in sys.path:
        nvidia_dir = Path(sp) / "nvidia"
        if not nvidia_dir.is_dir():
            continue
        for sub in ("cublas", "cudnn", "cuda_nvrtc", "cuda_runtime"):
            bin_dir = nvidia_dir / sub / "bin"
            if bin_dir.is_dir():
                bin_str = str(bin_dir)
                if bin_str not in os.environ.get("PATH", ""):
                    os.environ["PATH"] = bin_str + os.pathsep + os.environ.get("PATH", "")
                if hasattr(os, "add_dll_directory"):
                    try:
                        os.add_dll_directory(bin_str)
                    except OSError:
                        pass


register_cuda_dll_paths()


@dataclass
class GPUStatus:
    cuda_available: bool
    device_name: str
    total_vram_mb: int
    free_vram_mb: int
    used_vram_mb: int
    driver_version: str
    active_device: str  # "cuda" | "cpu"


def _probe_nvidia_smi() -> Optional[Dict[str, Any]]:
    try:
        res = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=name,memory.total,memory.free,memory.used,driver_version",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if res.returncode != 0 or not res.stdout.strip():
            return None
        first_line = res.stdout.strip().splitlines()[0]
        parts = [p.strip() for p in first_line.split(",")]
        if len(parts) >= 5:
            return {
                "name": parts[0],
                "total_mb": int(float(parts[1])),
                "free_mb": int(float(parts[2])),
                "used_mb": int(float(parts[3])),
                "driver": parts[4],
            }
    except Exception:
        pass
    return None


class GPUManager:
    """Tracks CUDA/VRAM availability, manages sequential model loading, and handles CPU fallback."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._loaded_models: Dict[str, Any] = {}

    def get_status(self) -> GPUStatus:
        cuda_ok = False
        device_name = "CPU"
        total_mb = 0
        free_mb = 0
        used_mb = 0
        driver = ""

        # Check torch.cuda if installed
        try:
            import torch  # type: ignore

            if torch.cuda.is_available():
                cuda_ok = True
                device_name = torch.cuda.get_device_name(0)
                free_b, total_b = torch.cuda.mem_get_info(0)
                total_mb = int(total_b / (1024 * 1024))
                free_mb = int(free_b / (1024 * 1024))
                used_mb = max(0, total_mb - free_mb)
        except Exception:
            pass

        # Enrich or fallback probe via nvidia-smi (also detects ctranslate2 CUDA capability)
        smi = _probe_nvidia_smi()
        if smi:
            device_name = smi["name"]
            total_mb = smi["total_mb"]
            free_mb = smi["free_mb"]
            used_mb = smi["used_mb"]
            driver = smi["driver"]
            if not cuda_ok:
                try:
                    import ctypes
                    import ctranslate2  # type: ignore

                    if ctranslate2.get_cuda_device_count() > 0:
                        # Verify CUDA 12 cuBLAS runtime is actually loadable before claiming CTranslate2 CUDA ready
                        try:
                            ctypes.WinDLL("cublas64_12.dll")
                            cuda_ok = True
                        except OSError:
                            cuda_ok = False
                except Exception:
                    pass

        active = "cuda" if (cuda_ok and settings.prefer_cuda) else "cpu"
        return GPUStatus(
            cuda_available=cuda_ok,
            device_name=device_name,
            total_vram_mb=total_mb,
            free_vram_mb=free_mb,
            used_vram_mb=used_mb,
            driver_version=driver,
            active_device=active,
        )

    def can_fit_vram(self, estimated_mb: int) -> bool:
        status = self.get_status()
        if status.active_device != "cuda":
            return False
        budget = status.free_vram_mb * settings.max_vram_usage_ratio
        return estimated_mb <= budget

    def select_device_for_model(self, estimated_vram_mb: int = 1200) -> str:
        status = self.get_status()
        if status.active_device != "cuda":
            return "cpu"
        if self.can_fit_vram(estimated_vram_mb):
            return "cuda"
        logger.warning(
            "Insufficient free VRAM (%d MB free, need ~%d MB); unloading cached models",
            status.free_vram_mb,
            estimated_vram_mb,
        )
        self.unload_all()
        if self.can_fit_vram(estimated_vram_mb):
            return "cuda"
        logger.warning("Falling back to CPU due to VRAM budget constraint")
        return "cpu"

    def run_with_oom_fallback(
        self,
        model_key: str,
        estimated_vram_mb: int,
        fn_cuda: Callable[[], Any],
        fn_cpu: Callable[[], Any],
    ) -> Any:
        with self._lock:
            device = self.select_device_for_model(estimated_vram_mb)
            if device == "cuda":
                try:
                    return fn_cuda()
                except Exception as exc:
                    msg = str(exc).lower()
                    if "out of memory" in msg or "cuda" in msg or "cublas" in msg or "cudnn" in msg:
                        logger.warning("CUDA error for %s (%s); falling back to CPU", model_key, exc)
                        self.unload_all()
                        return fn_cpu()
                    raise
            return fn_cpu()

    def register_model(self, key: str, model: Any) -> None:
        with self._lock:
            self._loaded_models[key] = model

    def unload_model(self, key: str) -> None:
        with self._lock:
            model = self._loaded_models.pop(key, None)
            if model is not None:
                del model
        self._release_memory()

    def unload_all(self) -> None:
        with self._lock:
            self._loaded_models.clear()
        self._release_memory()

    @staticmethod
    def _release_memory() -> None:
        gc.collect()
        try:
            import torch  # type: ignore

            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        except Exception:
            pass


gpu_manager = GPUManager()
