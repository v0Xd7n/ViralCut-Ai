from __future__ import annotations

import re
import subprocess
import threading
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import cv2
import numpy as np

from app.core.config import settings
from app.core.logging import logger

_YUNET_URL = (
    "https://github.com/opencv/opencv_zoo/raw/main/models/"
    "face_detection_yunet/face_detection_yunet_2023mar.onnx"
)
_YUNET_LOCK = threading.Lock()


def ensure_yunet_model() -> Optional[Path]:
    """Return local YuNet ONNX path if cached (or download once when online)."""
    model_path = settings.cache_dir / "models" / "face_detection_yunet_2023mar.onnx"
    if model_path.is_file() and model_path.stat().st_size > 100_000:
        return model_path
    with _YUNET_LOCK:
        if model_path.is_file() and model_path.stat().st_size > 100_000:
            return model_path
        try:
            import httpx

            model_path.parent.mkdir(parents=True, exist_ok=True)
            resp = httpx.get(_YUNET_URL, follow_redirects=True, timeout=15.0)
            if resp.status_code == 200 and len(resp.content) > 100_000:
                model_path.write_bytes(resp.content)
                logger.info("Cached YuNet face detection model (%d bytes)", len(resp.content))
                return model_path
        except Exception as exc:
            logger.debug("Could not fetch YuNet ONNX model (offline?): %s", exc)
    return None


def detect_scenes(video_path: Path, threshold: float = 27.0) -> List[Dict[str, float]]:
    """Detect scene cut boundaries quickly via single-pass keyframe histogram analysis."""
    res = visual_analyzer.analyze_with_scenes(video_path, sample_interval_sec=2.0, detect_faces=False)
    return res.get("scenes", [])


class VisualAnalyzer:
    """Linear-time frame analyzer using YuNet neural face/mouth tracking + active speaker estimation."""

    def __init__(self) -> None:
        self._yunet_path = ensure_yunet_model()
        cascade_cls = getattr(cv2, "CascadeClassifier", None)
        data_mod = getattr(cv2, "data", None)
        if cascade_cls and data_mod and hasattr(data_mod, "haarcascades"):
            self._face_cascade = cascade_cls(data_mod.haarcascades + "haarcascade_frontalface_default.xml")
        else:
            self._face_cascade = None

    def _create_yunet(self, width: int, height: int):
        if self._yunet_path is None:
            self._yunet_path = ensure_yunet_model()
        if self._yunet_path and hasattr(cv2, "FaceDetectorYN"):
            return cv2.FaceDetectorYN.create(str(self._yunet_path), "", (width, height), 0.55, 0.3, 10)
        return None

    def _detect_faces_with_speaking(
        self,
        bgr_small: np.ndarray,
        gray: np.ndarray,
        prev_gray: Optional[np.ndarray],
        yunet_det: Any,
    ) -> List[Dict[str, Any]]:
        sh, sw = gray.shape[:2]
        detected: List[Dict[str, Any]] = []

        if yunet_det is not None:
            _, raw_faces = yunet_det.detect(bgr_small)
            if raw_faces is not None:
                for f in raw_faces:
                    fx, fy, fw, fh = float(f[0]), float(f[1]), float(f[2]), float(f[3])
                    conf = float(f[14]) if len(f) > 14 else 0.9
                    if fw < 14 or fh < 14 or conf < 0.55:
                        continue
                    cx = max(0.05, min(0.95, (fx + fw * 0.5) / sw))
                    cy = max(0.05, min(0.95, (fy + fh * 0.5) / sh))
                    # YuNet landmarks: [10,11] mouth_right, [12,13] mouth_left
                    mx1 = int(max(0, min(sw - 1, min(f[10], f[12]) - fw * 0.12)))
                    mx2 = int(max(mx1 + 2, min(sw, max(f[10], f[12]) + fw * 0.12)))
                    my1 = int(max(0, min(sh - 1, min(f[11], f[13]) - fh * 0.10)))
                    my2 = int(max(my1 + 2, min(sh, max(f[11], f[13]) + fh * 0.16)))

                    lip_activity = 0.0
                    if prev_gray is not None:
                        cur_roi = gray[my1:my2, mx1:mx2]
                        prv_roi = prev_gray[my1:my2, mx1:mx2]
                        if cur_roi.size > 0 and cur_roi.shape == prv_roi.shape:
                            lip_activity = float(np.mean(cv2.absdiff(cur_roi, prv_roi))) / 255.0

                    detected.append(
                        {
                            "cx": round(cx, 3),
                            "cy": round(cy, 3),
                            "w": round(fw / sw, 3),
                            "h": round(fh / sh, 3),
                            "confidence": round(conf, 3),
                            "lip_activity": round(lip_activity, 4),
                            "detector": "yunet",
                            "smiling": False,
                        }
                    )
        elif self._face_cascade is not None and not self._face_cascade.empty():
            faces = self._face_cascade.detectMultiScale(gray, scaleFactor=1.15, minNeighbors=5, minSize=(28, 28))
            for (fx, fy, fw, fh) in faces:
                lip_activity = 0.0
                if prev_gray is not None:
                    my1, my2 = int(fy + fh * 0.55), int(fy + fh * 0.92)
                    mx1, mx2 = int(fx + fw * 0.2), int(fx + fw * 0.8)
                    cur_roi = gray[my1:my2, mx1:mx2]
                    prv_roi = prev_gray[my1:my2, mx1:mx2]
                    if cur_roi.size > 0 and cur_roi.shape == prv_roi.shape:
                        lip_activity = float(np.mean(cv2.absdiff(cur_roi, prv_roi))) / 255.0
                detected.append(
                    {
                        "cx": round((fx + fw * 0.5) / sw, 3),
                        "cy": round((fy + fh * 0.5) / sh, 3),
                        "w": round(fw / sw, 3),
                        "h": round(fh / sh, 3),
                        "confidence": 0.8,
                        "lip_activity": round(lip_activity, 4),
                        "smiling": False,
                    }
                )

        if not detected:
            return []

        # Primary face = active speaker (highest lip motion; tie-break by largest face area)
        detected.sort(key=lambda d: (d["lip_activity"] * 4.0 + d["w"] * d["h"]), reverse=True)
        return detected[:4]

    def _build_scenes_from_cuts(self, cut_times: List[float], duration: float) -> List[Dict[str, float]]:
        pts = sorted(set([0.0] + [round(t, 3) for t in cut_times if 0.0 < t < duration] + [round(duration, 3)]))
        return [
            {"scene_index": i, "start": pts[i], "end": pts[i + 1]}
            for i in range(len(pts) - 1)
            if pts[i + 1] > pts[i]
        ]

    def _analyze_ffmpeg_keyframes(
        self,
        video_path: Path,
        sw: int,
        sh: int,
        duration: float,
        sample_interval_sec: float,
        detect_faces: bool,
        cancel_check: Optional[Callable[[], bool]],
        on_progress: Optional[Callable[[float, Optional[str]], None]],
    ) -> Optional[Dict[str, Any]]:
        """Decode keyframes using FFmpeg hardware acceleration (NVDEC CUDA -> D3D11VA -> SW)."""
        ffmpeg_bin = settings.resolve_ffmpeg()
        if not ffmpeg_bin or duration < 20.0:
            return None

        hw_profiles = [
            (["-hwaccel", "cuda"], "cuda-nvdec"),
            (["-hwaccel", "d3d11va"], "d3d11va"),
            ([], "sw-nokey"),
        ]
        frame_bytes = sw * sh * 3
        yunet = self._create_yunet(sw, sh) if detect_faces else None

        for hw_args, label in hw_profiles:
            cmd = [
                ffmpeg_bin, "-hide_banner", "-loglevel", "info",
                *hw_args, "-skip_frame", "nokey", "-i", str(video_path),
                "-fps_mode", "passthrough", "-an", "-sn",
                "-vf", f"scale={sw}:{sh}:flags=fast_bilinear,showinfo",
                "-f", "rawvideo", "-pix_fmt", "bgr24", "-",
            ]
            pts_list: List[float] = []
            pts_lock = threading.Lock()
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

            def _drain_stderr(stream=proc.stderr, lock=pts_lock, out_pts=pts_list):
                if stream is None:
                    return
                for raw in stream:
                    line = raw.decode(errors="ignore")
                    m = re.search(r"pts_time:([0-9.]+)", line)
                    if m:
                        with lock:
                            out_pts.append(float(m.group(1)))

            t_err = threading.Thread(target=_drain_stderr, daemon=True)
            t_err.start()

            raw_face_items: List[Tuple[int, List[Dict[str, Any]]]] = []
            raw_vis_events: List[Tuple[int, str, float]] = []
            raw_cut_indices: List[int] = []
            prev_gray: Optional[np.ndarray] = None
            prev_hist = None
            max_faces = 0
            frame_idx = 0
            last_face_ts = -999.0
            last_pct_report = -20.0

            try:
                assert proc.stdout is not None
                while True:
                    if cancel_check and cancel_check():
                        proc.terminate()
                        raise InterruptedError("Visual analysis cancelled")
                    buf = proc.stdout.read(frame_bytes)
                    if len(buf) < frame_bytes:
                        break
                    small = np.frombuffer(buf, dtype=np.uint8).reshape((sh, sw, 3))
                    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)

                    with pts_lock:
                        est_ts = pts_list[frame_idx] if frame_idx < len(pts_list) else round(frame_idx * max(1.0, sample_interval_sec), 2)

                    hsv = cv2.cvtColor(cv2.resize(small, (160, 90)), cv2.COLOR_BGR2HSV)
                    hist = cv2.calcHist([hsv], [0, 1], None, [16, 16], [0, 180, 0, 256])
                    cv2.normalize(hist, hist)
                    if prev_hist is not None:
                        if cv2.compareHist(prev_hist, hist, cv2.HISTCMP_BHATTACHARYYA) > 0.42:
                            raw_cut_indices.append(frame_idx)
                    prev_hist = hist

                    if detect_faces and (est_ts - last_face_ts >= max(0.8, sample_interval_sec * 0.75) or frame_idx == 0):
                        last_face_ts = est_ts
                        if prev_gray is not None:
                            motion_score = float(np.mean(cv2.absdiff(gray, prev_gray))) / 255.0
                            if motion_score > 0.16:
                                raw_vis_events.append((frame_idx, "sudden_movement_or_cut", round(min(1.0, motion_score * 3.0), 2)))
                        detected_faces = self._detect_faces_with_speaking(small, gray, prev_gray, yunet)
                        prev_gray = gray
                        max_faces = max(max_faces, len(detected_faces))
                        if detected_faces:
                            raw_face_items.append((frame_idx, detected_faces))

                    if on_progress and duration > 0:
                        frac = min(1.0, est_ts / duration)
                        if frac * 100 - last_pct_report >= 20.0:
                            last_pct_report = frac * 100
                            on_progress(
                                frac,
                                f"[Vision/{label}] {int(frac * 100)}% ({frame_idx + 1} keyframes, up to {max_faces} face(s))",
                            )
                    frame_idx += 1

                proc.wait(timeout=10)
                t_err.join(timeout=3.0)
            except InterruptedError:
                proc.kill()
                raise
            except Exception as exc:
                logger.warning("FFmpeg keyframe decode failed on %s: %s", label, exc)
                proc.kill()
                continue

            min_expected = max(4, int(duration / 15.0))
            if proc.returncode == 0 and frame_idx >= min_expected:
                def _ts_for(idx: int) -> float:
                    if idx < len(pts_list):
                        return round(pts_list[idx], 3)
                    return round(idx * duration / max(1, frame_idx), 3)

                face_tracks = [{"time": round(_ts_for(i), 2), "faces": f} for i, f in raw_face_items]
                visual_events = [{"type": tp, "time": round(_ts_for(i), 2), "intensity": val} for i, tp, val in raw_vis_events]
                scenes = self._build_scenes_from_cuts([_ts_for(i) for i in raw_cut_indices], duration)
                return {
                    "face_tracks": face_tracks,
                    "visual_events": visual_events,
                    "max_faces": max_faces,
                    "multi_speaker_visual": max_faces >= 2,
                    "scenes": scenes,
                    "engine": f"ffmpeg:{label}:{frame_idx}kf",
                }

        return None

    def analyze_with_scenes(
        self,
        video_path: Path,
        sample_interval_sec: float = 1.5,
        cancel_check: Optional[Callable[[], bool]] = None,
        on_progress: Optional[Callable[[float, Optional[str]], None]] = None,
        detect_faces: bool = True,
    ) -> Dict[str, Any]:
        """Single-pass scene cut + YuNet face/mouth analyzer (CUDA keyframe stream with OpenCV fallback)."""
        cap = cv2.VideoCapture(str(video_path))
        if not cap.isOpened():
            return {"face_tracks": [], "visual_events": [], "max_faces": 0, "multi_speaker_visual": False, "scenes": []}

        fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 1280)
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 720)
        duration = total_frames / fps if total_frames > 0 and fps > 0 else 0.0
        sw = 480
        sh = max(180, (int(480 * height / max(1, width)) // 2) * 2)

        if duration >= 20.0:
            cap.release()
            fast_res = self._analyze_ffmpeg_keyframes(
                video_path, sw, sh, duration, sample_interval_sec, detect_faces, cancel_check, on_progress
            )
            if fast_res is not None:
                return fast_res
            cap = cv2.VideoCapture(str(video_path))
            if not cap.isOpened():
                return {"face_tracks": [], "visual_events": [], "max_faces": 0, "multi_speaker_visual": False, "scenes": []}

        step = max(1, int(round(fps * sample_interval_sec)))
        scene_step = max(1, int(round(fps * 0.5)))
        yunet = self._create_yunet(sw, sh) if detect_faces else None

        face_tracks: List[Dict[str, Any]] = []
        visual_events: List[Dict[str, Any]] = []
        cut_times: List[float] = []
        prev_gray: Optional[np.ndarray] = None
        prev_hist = None
        max_faces = 0
        frame_idx = 0
        sampled_count = 0
        last_pct_report = -10.0

        while True:
            if cancel_check and cancel_check():
                cap.release()
                raise InterruptedError("Visual analysis cancelled")
            if not cap.grab():
                break

            need_face = detect_faces and (frame_idx % step == 0)
            need_scene = frame_idx % scene_step == 0
            if need_face or need_scene:
                ret, frame = cap.retrieve()
                if not ret:
                    break
                t_sec = round(frame_idx / fps, 2)
                small = cv2.resize(frame, (sw, sh))

                if need_scene:
                    hsv = cv2.cvtColor(cv2.resize(small, (160, 90)), cv2.COLOR_BGR2HSV)
                    hist = cv2.calcHist([hsv], [0, 1], None, [16, 16], [0, 180, 0, 256])
                    cv2.normalize(hist, hist)
                    if prev_hist is not None and cv2.compareHist(prev_hist, hist, cv2.HISTCMP_BHATTACHARYYA) > 0.42:
                        cut_times.append(round(frame_idx / fps, 3))
                    prev_hist = hist

                if need_face:
                    sampled_count += 1
                    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
                    if prev_gray is not None:
                        motion_score = float(np.mean(cv2.absdiff(gray, prev_gray))) / 255.0
                        if motion_score > 0.16:
                            visual_events.append(
                                {
                                    "type": "sudden_movement_or_cut",
                                    "time": t_sec,
                                    "intensity": round(min(1.0, motion_score * 3.0), 2),
                                }
                            )

                    detected_faces = self._detect_faces_with_speaking(small, gray, prev_gray, yunet)
                    prev_gray = gray
                    max_faces = max(max_faces, len(detected_faces))
                    if detected_faces:
                        face_tracks.append({"time": t_sec, "faces": detected_faces})

                    if on_progress and total_frames > 0:
                        frac = min(1.0, frame_idx / total_frames)
                        if frac * 100 - last_pct_report >= 20.0:
                            last_pct_report = frac * 100
                            on_progress(
                                frac,
                                f"[Vision] Frame tracking {int(frac * 100)}% ({sampled_count} samples, up to {max_faces} face(s))",
                            )

            frame_idx += 1

        total_dur = duration or round(frame_idx / fps, 3)
        cap.release()
        return {
            "face_tracks": face_tracks,
            "visual_events": visual_events,
            "max_faces": max_faces,
            "multi_speaker_visual": max_faces >= 2,
            "scenes": self._build_scenes_from_cuts(cut_times, total_dur),
            "engine": "opencv",
        }

    def analyze(
        self,
        video_path: Path,
        sample_interval_sec: float = 1.5,
        cancel_check: Optional[Callable[[], bool]] = None,
        on_progress: Optional[Callable[[float, Optional[str]], None]] = None,
    ) -> Dict[str, Any]:
        """Linear/keyframe pass returning face tracks and visual events."""
        return self.analyze_with_scenes(
            video_path,
            sample_interval_sec=sample_interval_sec,
            cancel_check=cancel_check,
            on_progress=on_progress,
            detect_faces=True,
        )

    def track_clip_heads(
        self,
        video_path: Path,
        clip_start: float,
        clip_end: float,
        interval_sec: float = 0.4,
    ) -> List[Dict[str, Any]]:
        """Fast dense active-speaker head tracking over a single clip interval [clip_start, clip_end]."""
        cap = cv2.VideoCapture(str(video_path))
        if not cap.isOpened():
            return []

        fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 1280)
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 720)
        sw = 480
        sh = max(180, (int(480 * height / max(1, width)) // 2) * 2)
        yunet = self._create_yunet(sw, sh)

        cap.set(cv2.CAP_PROP_POS_MSEC, max(0.0, clip_start) * 1000.0)
        start_frame = int(round(max(0.0, clip_start) * fps))
        end_frame = int(round(max(clip_start + 0.5, clip_end) * fps))
        step = max(1, int(round(fps * interval_sec)))

        tracks: List[Dict[str, Any]] = []
        prev_gray: Optional[np.ndarray] = None
        last_cx: Optional[float] = None
        frame_idx = start_frame

        while frame_idx <= end_frame:
            if not cap.grab():
                break
            if (frame_idx - start_frame) % step == 0:
                ret, frame = cap.retrieve()
                if not ret:
                    break
                t_sec = round(frame_idx / fps, 2)
                small = cv2.resize(frame, (sw, sh))
                gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
                faces = self._detect_faces_with_speaking(small, gray, prev_gray, yunet)
                prev_gray = gray
                if faces:
                    # Hysteresis: prefer current tracked speaker unless another speaker has significantly higher lip activity
                    chosen = faces[0]
                    if last_cx is not None and len(faces) > 1:
                        near_prev = min(faces, key=lambda f: abs(f["cx"] - last_cx))
                        if abs(near_prev["cx"] - last_cx) < 0.14 and chosen["lip_activity"] < near_prev["lip_activity"] * 1.45 + 0.012:
                            chosen = near_prev
                    last_cx = chosen["cx"]
                    tracks.append({"time": t_sec, "faces": [chosen] + [f for f in faces if f is not chosen]})
            frame_idx += 1

        cap.release()
        return tracks


visual_analyzer = VisualAnalyzer()
