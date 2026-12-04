from __future__ import annotations

import bisect
import wave
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
from scipy.cluster.hierarchy import fcluster, linkage

from app.core.logging import logger


def _extract_segment_embedding(samples: np.ndarray, sr: int, start: float, end: float) -> Optional[np.ndarray]:
    """Compute lightweight spectral/pitch acoustic signature for speaker clustering."""
    s_idx = max(0, int(start * sr))
    e_idx = min(len(samples), int(end * sr))
    if e_idx - s_idx < int(sr * 0.25):
        return None
    chunk = samples[s_idx:e_idx]
    window_size = min(2048, len(chunk))
    n_hops = max(1, (len(chunk) - window_size) // 512 + 1)
    spec_feats = []
    hann = np.hanning(window_size)
    freqs = np.fft.rfftfreq(window_size, 1.0 / sr)
    for i in range(min(n_hops, 16)):
        pos = i * 512
        frame = chunk[pos : pos + window_size]
        if len(frame) < window_size:
            break
        mag = np.abs(np.fft.rfft(frame * hann)) + 1e-9
        total = np.sum(mag)
        centroid = float(np.sum(freqs * mag) / total)
        low_band = float(np.sum(mag[(freqs >= 80) & (freqs < 300)]) / total)
        mid_band = float(np.sum(mag[(freqs >= 300) & (freqs < 1500)]) / total)
        high_band = float(np.sum(mag[(freqs >= 1500) & (freqs < 4000)]) / total)
        zcr = float(np.mean(np.abs(np.diff(np.signbit(frame).astype(np.float32)))))
        spec_feats.append([centroid / 4000.0, low_band, mid_band, high_band, zcr])
    if not spec_feats:
        return None
    return np.mean(np.array(spec_feats, dtype=np.float32), axis=0)


def _fast_online_centroid_cluster(normed: np.ndarray, max_speakers: int = 4, threshold: float = 2.0) -> np.ndarray:
    """O(S * k) single-pass online centroid speaker clustering for long videos."""
    centroids: List[np.ndarray] = []
    counts: List[int] = []
    labels = np.zeros(len(normed), dtype=int)
    for i, vec in enumerate(normed):
        if not centroids:
            centroids.append(vec.copy())
            counts.append(1)
            labels[i] = 1
            continue
        dists = [float(np.linalg.norm(vec - c)) for c in centroids]
        best_idx = int(np.argmin(dists))
        if dists[best_idx] > threshold and len(centroids) < max_speakers:
            centroids.append(vec.copy())
            counts.append(1)
            labels[i] = len(centroids)
        else:
            c_idx = best_idx
            counts[c_idx] += 1
            centroids[c_idx] += (vec - centroids[c_idx]) / counts[c_idx]
            labels[i] = c_idx + 1
    return labels


class SpeakerDiarizer:
    """Identifies distinct speakers in O(S*k) + O(S log F) face-to-speaker alignment."""

    def diarize(
        self,
        wav_path: Path,
        segments: List[Dict[str, Any]],
        face_tracks: Optional[List[Dict[str, Any]]] = None,
        max_speakers: int = 4,
    ) -> Dict[str, Any]:
        if not segments:
            return {"speakers": [], "segments": segments}

        if not wav_path.is_file():
            return {"speakers": [{"speaker_id": "SPEAKER_00", "confidence": 0.5}], "segments": segments}

        with wave.open(str(wav_path), "rb") as wf:
            sr = wf.getframerate()
            raw = wf.readframes(wf.getnframes())
            samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0

        embeddings: List[np.ndarray] = []
        valid_indices: List[int] = []
        for idx, seg in enumerate(segments):
            emb = _extract_segment_embedding(samples, sr, seg["start_time"], seg["end_time"])
            if emb is not None:
                embeddings.append(emb)
                valid_indices.append(idx)

        if len(embeddings) < 2:
            for seg in segments:
                seg["speaker_id"] = "SPEAKER_00"
                for w in seg.get("words", []):
                    w["speaker_id"] = "SPEAKER_00"
            return {
                "speakers": [{"speaker_id": "SPEAKER_00", "confidence": 0.85, "segment_count": len(segments)}],
                "segments": segments,
            }

        mat = np.vstack(embeddings)
        std = np.std(mat, axis=0) + 1e-6
        normed = (mat - np.mean(mat, axis=0)) / std

        try:
            if len(normed) > 120:
                labels = _fast_online_centroid_cluster(normed, max_speakers=max_speakers)
            else:
                Z = linkage(normed, method="ward")
                labels = fcluster(Z, t=2.4, criterion="distance")
                if len(set(labels.tolist())) > max_speakers:
                    labels = fcluster(Z, t=max_speakers, criterion="maxclust")
        except Exception as exc:
            logger.warning("Speaker clustering fallback to single speaker: %s", exc)
            labels = np.ones(len(valid_indices), dtype=int)

        label_map: Dict[int, str] = {}
        for lbl in labels.tolist():
            if lbl not in label_map:
                label_map[lbl] = f"SPEAKER_{len(label_map):02d}"

        for pos, seg_idx in enumerate(valid_indices):
            spk = label_map[int(labels[pos])]
            segments[seg_idx]["speaker_id"] = spk
            for w in segments[seg_idx].get("words", []):
                w["speaker_id"] = spk

        last_spk = "SPEAKER_00"
        for seg in segments:
            if seg.get("speaker_id"):
                last_spk = seg["speaker_id"]
            else:
                seg["speaker_id"] = last_spk

        speaker_counts: Dict[str, int] = {}
        for seg in segments:
            s = seg["speaker_id"]
            speaker_counts[s] = speaker_counts.get(s, 0) + 1

        # O(S log F) binary-search alignment with sorted face tracks
        face_times = [ft["time"] for ft in face_tracks] if face_tracks else []
        speaker_summaries = []
        for spk_id, cnt in sorted(speaker_counts.items()):
            face_hint = "center"
            if face_tracks and face_times:
                xs = []
                for seg in segments:
                    if seg["speaker_id"] != spk_id:
                        continue
                    mid = (seg["start_time"] + seg["end_time"]) * 0.5
                    pos = bisect.bisect_left(face_times, mid)
                    cand_idx = pos if pos < len(face_times) else len(face_times) - 1
                    if pos > 0 and abs(face_times[pos - 1] - mid) < abs(face_times[cand_idx] - mid):
                        cand_idx = pos - 1
                    ft = face_tracks[cand_idx]
                    if ft.get("faces"):
                        xs.append(ft["faces"][0]["cx"])
                if xs:
                    avg_x = sum(xs) / len(xs)
                    face_hint = "left" if avg_x < 0.4 else ("right" if avg_x > 0.6 else "center")

            speaker_summaries.append(
                {
                    "speaker_id": spk_id,
                    "segment_count": cnt,
                    "confidence": round(min(0.95, 0.65 + 0.03 * min(cnt, 10)), 2),
                    "face_region_hint": face_hint,
                }
            )

        return {"speakers": speaker_summaries, "segments": segments}


speaker_diarizer = SpeakerDiarizer()
