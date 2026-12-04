from __future__ import annotations

import wave
from pathlib import Path
from typing import Any, Dict, List

import numpy as np


class AudioEventAnalyzer:
    """Detects acoustic reactions, energy spikes, laughter bursts, shouting, and dramatic pauses."""

    def analyze(self, wav_path: Path, window_sec: float = 0.5) -> Dict[str, Any]:
        if not wav_path.is_file():
            return {"events": [], "energy_curve": [], "mean_rms": 0.0}

        with wave.open(str(wav_path), "rb") as wf:
            sr = wf.getframerate()
            raw = wf.readframes(wf.getnframes())
            samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0

        if len(samples) < sr * 0.5:
            return {"events": [], "energy_curve": [], "mean_rms": 0.0}

        win_len = max(1, int(sr * window_sec))
        n_wins = len(samples) // win_len
        if n_wins == 0:
            return {"events": [], "energy_curve": [], "mean_rms": 0.0}

        trimmed = samples[: n_wins * win_len].reshape(n_wins, win_len)
        rms = np.sqrt(np.mean(trimmed ** 2, axis=1) + 1e-12)
        zcr = np.mean(np.abs(np.diff(np.signbit(trimmed).astype(np.float32), axis=1)), axis=1)

        # Spectral centroid per window
        freqs = np.fft.rfftfreq(win_len, 1.0 / sr)
        mags = np.abs(np.fft.rfft(trimmed * np.hanning(win_len), axis=1)) + 1e-9
        centroids = np.sum(mags * freqs[None, :], axis=1) / np.sum(mags, axis=1)

        # Short-term modulation inside each window (helps distinguish laughter bursts from steady tone)
        sub_len = max(1, win_len // 5)
        sub_rms = np.sqrt(
            np.mean(trimmed[:, : sub_len * 5].reshape(n_wins, 5, sub_len) ** 2, axis=2) + 1e-12
        )
        modulation = np.std(sub_rms, axis=1) / (np.mean(sub_rms, axis=1) + 1e-6)

        mean_rms = float(np.mean(rms))
        std_rms = float(np.std(rms)) + 1e-6
        median_rms = float(np.median(rms))
        mean_centroid = float(np.mean(centroids))

        events: List[Dict[str, Any]] = []
        energy_curve: List[Dict[str, float]] = []

        for i in range(n_wins):
            t_start = round(i * window_sec, 2)
            t_end = round((i + 1) * window_sec, 2)
            r = float(rms[i])
            c = float(centroids[i])
            mod = float(modulation[i])
            z = float(zcr[i])
            z_score = (r - mean_rms) / std_rms

            energy_curve.append({"time": t_start, "rms": round(r, 4), "z_score": round(z_score, 2)})

            if z_score > 2.2 and c > max(1400.0, mean_centroid * 1.25):
                events.append(
                    {
                        "type": "shouting_or_scream",
                        "start": t_start,
                        "end": t_end,
                        "confidence": round(min(0.95, 0.55 + 0.1 * z_score), 2),
                        "intensity": round(min(1.0, z_score / 4.0), 2),
                    }
                )
            elif z_score > 1.1 and mod > 0.45 and 0.04 < z < 0.25:
                events.append(
                    {
                        "type": "laughter_burst",
                        "start": t_start,
                        "end": t_end,
                        "confidence": round(min(0.9, 0.5 + 0.25 * mod), 2),
                        "intensity": round(min(1.0, mod), 2),
                    }
                )
            elif z_score > 1.6:
                events.append(
                    {
                        "type": "loud_reaction",
                        "start": t_start,
                        "end": t_end,
                        "confidence": round(min(0.9, 0.5 + 0.12 * z_score), 2),
                        "intensity": round(min(1.0, z_score / 3.5), 2),
                    }
                )
            elif i > 0 and rms[i - 1] > median_rms * 1.5 and r < max(0.008, median_rms * 0.25):
                events.append(
                    {
                        "type": "dramatic_pause",
                        "start": t_start,
                        "end": t_end,
                        "confidence": 0.72,
                        "intensity": 0.65,
                    }
                )

        # Merge adjacent identical event types
        merged: List[Dict[str, Any]] = []
        for ev in events:
            if merged and merged[-1]["type"] == ev["type"] and ev["start"] - merged[-1]["end"] <= 0.6:
                merged[-1]["end"] = ev["end"]
                merged[-1]["confidence"] = max(merged[-1]["confidence"], ev["confidence"])
                merged[-1]["intensity"] = max(merged[-1]["intensity"], ev["intensity"])
            else:
                merged.append(ev)

        return {
            "events": merged,
            "energy_curve": energy_curve,
            "mean_rms": round(mean_rms, 5),
        }


audio_event_analyzer = AudioEventAnalyzer()
