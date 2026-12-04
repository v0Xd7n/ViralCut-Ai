from __future__ import annotations

import os
import re
import threading
import time
import wave
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np

from app.ai.gpu_manager import gpu_manager
from app.core.config import settings
from app.core.logging import logger


def _read_wav_pcm(wav_path: Path) -> Tuple[np.ndarray, int]:
    with wave.open(str(wav_path), "rb") as wf:
        sr = wf.getframerate()
        n_frames = wf.getnframes()
        raw = wf.readframes(n_frames)
        samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
        return samples, sr


def detect_voice_activity(wav_path: Path, frame_ms: int = 30, min_speech_ms: int = 240) -> List[Dict[str, float]]:
    """Energy + zero-crossing Voice Activity Detection returning speech intervals in seconds."""
    if not wav_path.is_file():
        return []
    samples, sr = _read_wav_pcm(wav_path)
    if len(samples) == 0:
        return []

    frame_len = max(1, int(sr * frame_ms / 1000))
    n_frames = len(samples) // frame_len
    if n_frames == 0:
        return []

    frames = samples[: n_frames * frame_len].reshape(n_frames, frame_len)
    rms = np.sqrt(np.mean(frames ** 2, axis=1) + 1e-12)
    noise_floor = float(np.percentile(rms, 20))
    threshold = max(0.008, noise_floor * 2.5)

    active = rms > threshold
    regions: List[Dict[str, float]] = []
    start_idx: Optional[int] = None
    hangover = 4
    silence_count = 0

    for idx, is_speech in enumerate(active):
        if is_speech:
            if start_idx is None:
                start_idx = idx
            silence_count = 0
        else:
            if start_idx is not None:
                silence_count += 1
                if silence_count >= hangover:
                    end_idx = idx - hangover + 1
                    dur_ms = (end_idx - start_idx) * frame_ms
                    if dur_ms >= min_speech_ms:
                        regions.append(
                            {
                                "start": round(start_idx * frame_ms / 1000.0, 3),
                                "end": round(end_idx * frame_ms / 1000.0, 3),
                            }
                        )
                    start_idx = None
                    silence_count = 0

    if start_idx is not None:
        end_idx = n_frames
        if (end_idx - start_idx) * frame_ms >= min_speech_ms:
            regions.append(
                {
                    "start": round(start_idx * frame_ms / 1000.0, 3),
                    "end": round(end_idx * frame_ms / 1000.0, 3),
                }
            )
    return regions


def _detect_hinglish_hint(text: str, base_lang: str) -> str:
    """Detect code-mixed Hinglish tokens in Latin script transcripts."""
    hinglish_markers = {
        "bhai", "yaar", "kya", "nahi", "haan", "arre", "accha", "matlab",
        "lekin", "kyunki", "samjhe", "dekho", "chalo", "bahut", "paisa",
        "zindagi", "mehnat", "karo", "mera", "tera", "tum", "hum", "aur",
    }
    tokens = set(re.findall(r"[a-zA-Z]+", text.lower()))
    hits = len(tokens & hinglish_markers)
    if hits >= 2 and base_lang in ("en", "hi", "ur"):
        return "hi-en"
    return base_lang


class SpeechTranscriber:
    """Real speech transcription using faster-whisper with GPU/CPU fallback and word timestamps."""

    def is_whisper_installed(self) -> bool:
        try:
            import faster_whisper  # noqa: F401
            return True
        except ImportError:
            return False

    def transcribe(
        self,
        wav_path: Path,
        model_size: Optional[str] = None,
        cancel_check: Optional[Callable[[], bool]] = None,
        on_log: Optional[Callable[[str], None]] = None,
        on_progress: Optional[Callable[[float, Optional[str]], None]] = None,
        chunk_duration_sec: float = 600.0,
        parallel_workers: int = 3,
        beam_size: int = 1,
    ) -> Dict[str, Any]:
        wav_path = Path(wav_path)
        vad_regions = detect_voice_activity(wav_path)
        if not vad_regions:
            if on_log:
                on_log("No speech activity detected in audio track.")
            return {"segments": [], "language": "unknown", "vad_regions": [], "engine": "vad_empty"}

        if not self.is_whisper_installed():
            msg = (
                "faster-whisper is not installed in the Python environment; "
                "cannot perform speech-to-text transcription. Returning empty transcript without fabricating speech."
            )
            logger.warning(msg)
            if on_log:
                on_log(msg)
            return {"segments": [], "language": "unknown", "vad_regions": vad_regions, "engine": "unavailable"}

        chosen_size = model_size or settings.whisper_model_size or "base"
        samples, sr_val = _read_wav_pcm(wav_path)
        audio_dur = max(0.5, len(samples) / max(1, sr_val))

        def _fmt_ts(sec: float) -> str:
            s = int(max(0.0, sec))
            h, rem = divmod(s, 3600)
            m, r = divmod(rem, 60)
            return f"{h:02d}:{m:02d}:{r:02d}" if h > 0 else f"{m:02d}:{r:02d}"

        # Build 10-minute (configurable, min 5s) chunks with boundary overlap so long videos run in parallel batches
        chunk_sec = max(5.0, float(chunk_duration_sec))
        overlap_sec = min(1.0, chunk_sec * 0.15) if audio_dur > chunk_sec else 0.0
        chunk_lbl = f"{int(chunk_sec // 60)}m" if chunk_sec >= 60 else f"{int(chunk_sec)}s"
        chunks: List[Tuple[int, float, float, float, float]] = []
        t_cur = 0.0
        idx_c = 0
        while t_cur < audio_dur:
            own_start = t_cur
            own_end = min(audio_dur, t_cur + chunk_sec)
            read_start = max(0.0, own_start - (overlap_sec if idx_c > 0 else 0.0))
            read_end = min(audio_dur, own_end + (overlap_sec if own_end < audio_dur else 0.0))
            chunks.append((idx_c, own_start, own_end, read_start, read_end))
            if own_end >= audio_dur:
                break
            t_cur = own_end
            idx_c += 1

        def _split_segment_by_words(
            raw_text: str,
            raw_start: float,
            raw_end: float,
            words_list: List[Dict[str, Any]],
            seg_lang: str,
            fallback_conf: float,
        ) -> List[Dict[str, Any]]:
            if not words_list or (raw_end - raw_start <= 7.0 and len(words_list) <= 18):
                return [
                    {
                        "start_time": raw_start,
                        "end_time": raw_end,
                        "text": raw_text,
                        "words": words_list,
                        "language": seg_lang,
                        "confidence": fallback_conf,
                        "speaker_id": "SPEAKER_00",
                    }
                ]
            clauses: List[Dict[str, Any]] = []
            cur: List[Dict[str, Any]] = []
            for idx_w, w in enumerate(words_list):
                cur.append(w)
                next_w = words_list[idx_w + 1] if idx_w + 1 < len(words_list) else None
                dur_cur = w["end"] - cur[0]["start"]
                gap_next = (next_w["start"] - w["end"]) if next_w else 9.9
                punct_end = w["word"].endswith((".", "!", "?")) and len(cur) >= 3
                should_split = (
                    next_w is None
                    or punct_end
                    or gap_next >= 0.55
                    or len(cur) >= 14
                    or dur_cur >= 6.5
                )
                if should_split and cur:
                    c_txt = " ".join(x["word"] for x in cur).strip()
                    if c_txt:
                        avg_c = round(sum(x["confidence"] for x in cur) / len(cur), 3)
                        clauses.append(
                            {
                                "start_time": cur[0]["start"],
                                "end_time": cur[-1]["end"],
                                "text": c_txt,
                                "words": cur,
                                "language": _detect_hinglish_hint(c_txt, seg_lang),
                                "confidence": avg_c,
                                "speaker_id": "SPEAKER_00",
                            }
                        )
                    cur = []
            return clauses

        def _run_on_device(device: str, compute_type: str) -> Dict[str, Any]:
            from faster_whisper import WhisperModel  # type: ignore

            try:
                from faster_whisper import BatchedInferencePipeline  # type: ignore
            except ImportError:
                BatchedInferencePipeline = None  # type: ignore

            use_batched = BatchedInferencePipeline is not None
            batch_sz = 16 if device == "cuda" else 8
            max_dev_workers = 1 if use_batched else (2 if device == "cuda" else min(4, max(1, (os.cpu_count() or 4) // 4)))
            workers = max(1, min(len(chunks), parallel_workers, max_dev_workers))
            cpu_threads = max(4, (os.cpu_count() or 4) // workers) if device == "cpu" else 4

            if on_log:
                mode_lbl = f"GPU batched bs={batch_sz}" if (use_batched and device == "cuda") else f"batched bs={batch_sz}" if use_batched else f"{workers} parallel worker(s)"
                on_log(
                    f"[Whisper Batch] Splitting {_fmt_ts(audio_dur)} into {len(chunks)} batch(es) "
                    f"({chunk_lbl} each, {mode_lbl} on {device}/{compute_type}, beam={beam_size})..."
                )

            try:
                model = WhisperModel(
                    chosen_size,
                    device=device,
                    compute_type=compute_type,
                    num_workers=workers,
                    cpu_threads=cpu_threads,
                    local_files_only=True,
                )
            except Exception:
                model = WhisperModel(
                    chosen_size,
                    device=device,
                    compute_type=compute_type,
                    num_workers=workers,
                    cpu_threads=cpu_threads,
                )

            batched_pipe = BatchedInferencePipeline(model=model) if use_batched else None
            gpu_manager.register_model("faster_whisper", model)
            detected_lang_hint: Optional[str] = None
            completed_lock = threading.Lock()
            completed_count = [0]

            try:
                def _transcribe_chunk(ch: Tuple[int, float, float, float, float]) -> Tuple[int, List[Dict[str, Any]], str]:
                    nonlocal detected_lang_hint
                    c_idx, own_s, own_e, read_s, read_e = ch
                    if cancel_check and cancel_check():
                        raise InterruptedError("Transcription cancelled by user")
                    t0 = time.monotonic()
                    s_sample = int(read_s * sr_val)
                    e_sample = int(read_e * sr_val)
                    chunk_audio = samples[s_sample:e_sample]

                    if batched_pipe is not None:
                        segments_iter, info = batched_pipe.transcribe(
                            chunk_audio,
                            batch_size=batch_sz,
                            language=detected_lang_hint,
                            word_timestamps=True,
                            vad_filter=True,
                            vad_parameters={"min_silence_duration_ms": 350},
                            beam_size=max(1, int(beam_size)),
                        )
                    else:
                        segments_iter, info = model.transcribe(
                            chunk_audio,
                            language=detected_lang_hint,
                            word_timestamps=True,
                            vad_filter=True,
                            vad_parameters={"min_silence_duration_ms": 350},
                            beam_size=max(1, int(beam_size)),
                        )
                    c_lang = getattr(info, "language", "en") or "en"
                    if detected_lang_hint is None and c_lang:
                        detected_lang_hint = c_lang
                    c_segs: List[Dict[str, Any]] = []
                    last_rep = -10.0

                    for seg in segments_iter:
                        if cancel_check and cancel_check():
                            raise InterruptedError("Transcription cancelled by user")
                        seg_text = (seg.text or "").strip()
                        if not seg_text:
                            continue

                        abs_start = round(float(seg.start) + read_s, 3)
                        abs_end = round(float(seg.end) + read_s, 3)
                        seg_lang = _detect_hinglish_hint(seg_text, c_lang)
                        words_list: List[Dict[str, Any]] = []
                        for w in getattr(seg, "words", None) or []:
                            w_text = (w.word or "").strip()
                            if not w_text:
                                continue
                            words_list.append(
                                {
                                    "word": w_text,
                                    "start": round(float(w.start) + read_s, 3),
                                    "end": round(float(w.end) + read_s, 3),
                                    "confidence": round(float(getattr(w, "probability", 0.9)), 3),
                                    "speaker_id": "SPEAKER_00",
                                    "language": seg_lang,
                                }
                            )
                        avg_conf = (
                            round(sum(x["confidence"] for x in words_list) / len(words_list), 3)
                            if words_list
                            else round(float(max(0.0, min(1.0, 1.0 + getattr(seg, "avg_logprob", -0.3)))), 3)
                        )
                        for sub_seg in _split_segment_by_words(seg_text, abs_start, abs_end, words_list, seg_lang, avg_conf):
                            mid = (sub_seg["start_time"] + sub_seg["end_time"]) * 0.5
                            if len(chunks) > 1:
                                if c_idx > 0 and mid < own_s:
                                    continue
                                if c_idx < len(chunks) - 1 and mid >= own_e:
                                    continue
                            c_segs.append(sub_seg)

                        if len(chunks) == 1 and on_progress and (float(seg.end) - last_rep >= 4.0 or len(c_segs) == 1):
                            last_rep = float(seg.end)
                            frac = min(1.0, max(0.0, abs_end / audio_dur))
                            on_progress(frac, f"[Whisper] {_fmt_ts(abs_end)}/{_fmt_ts(audio_dur)} ({int(frac * 100)}%) — \"{seg_text[:65]}\"")

                    with completed_lock:
                        completed_count[0] += 1
                        done_now = completed_count[0]
                    if on_progress and len(chunks) > 1:
                        dt_c = round(time.monotonic() - t0, 1)
                        on_progress(
                            done_now / len(chunks),
                            f"[Whisper Batch] Batch {c_idx + 1}/{len(chunks)} ({_fmt_ts(own_s)}–{_fmt_ts(own_e)}) finished in {dt_c}s ({len(c_segs)} segments)",
                        )
                    return c_idx, c_segs, c_lang

                all_chunk_results: List[Tuple[int, List[Dict[str, Any]], str]] = []
                if workers == 1:
                    for ch in chunks:
                        all_chunk_results.append(_transcribe_chunk(ch))
                else:
                    with ThreadPoolExecutor(max_workers=workers) as pool:
                        futs = [pool.submit(_transcribe_chunk, ch) for ch in chunks]
                        for fut in as_completed(futs):
                            all_chunk_results.append(fut.result())

                all_chunk_results.sort(key=lambda r: r[0])
                parsed_segments: List[Dict[str, Any]] = []
                detected_lang = "en"
                for _, segs_part, lang_part in all_chunk_results:
                    if segs_part:
                        detected_lang = lang_part
                    parsed_segments.extend(segs_part)

                parsed_segments.sort(key=lambda s: s["start_time"])
                engine_tag = f"batched_{batch_sz}" if use_batched else f"x{workers}"
                return {
                    "segments": parsed_segments,
                    "language": detected_lang,
                    "vad_regions": vad_regions,
                    "engine": f"faster_whisper:{chosen_size}:{device}:{engine_tag}",
                }
            finally:
                gpu_manager.unload_model("faster_whisper")

        vram_est = {"tiny": 650, "base": 1100, "small": 2200, "medium": 3800, "large-v3": 5200}.get(
            chosen_size, 1400
        )
        return gpu_manager.run_with_oom_fallback(
            model_key="faster_whisper",
            estimated_vram_mb=vram_est,
            fn_cuda=lambda: _run_on_device("cuda", "float16"),
            fn_cpu=lambda: _run_on_device("cpu", "int8"),
        )


def segments_to_srt(segments: List[Dict[str, Any]]) -> str:
    def _fmt(sec: float) -> str:
        ms = int(round(max(0.0, sec) * 1000))
        h, rem = divmod(ms, 3600000)
        m, rem = divmod(rem, 60000)
        s, ms_rem = divmod(rem, 1000)
        return f"{h:02d}:{m:02d}:{s:02d},{ms_rem:03d}"

    lines: List[str] = []
    for idx, seg in enumerate(segments, 1):
        lines.append(str(idx))
        lines.append(f"{_fmt(seg['start_time'])} --> {_fmt(seg['end_time'])}")
        lines.append(seg["text"].strip())
        lines.append("")
    return "\n".join(lines)


def segments_to_vtt(segments: List[Dict[str, Any]]) -> str:
    def _fmt(sec: float) -> str:
        ms = int(round(max(0.0, sec) * 1000))
        h, rem = divmod(ms, 3600000)
        m, rem = divmod(rem, 60000)
        s, ms_rem = divmod(rem, 1000)
        return f"{h:02d}:{m:02d}:{s:02d}.{ms_rem:03d}"

    lines: List[str] = ["WEBVTT", ""]
    for seg in segments:
        lines.append(f"{_fmt(seg['start_time'])} --> {_fmt(seg['end_time'])}")
        lines.append(seg["text"].strip())
        lines.append("")
    return "\n".join(lines)


def parse_srt_or_vtt(content: str) -> List[Dict[str, Any]]:
    """Parse SRT or WebVTT caption files into transcript segments."""
    time_re = re.compile(
        r"(\d{1,2}:)?(\d{2}):(\d{2})[,.](\d{3})\s*-->\s*(\d{1,2}:)?(\d{2}):(\d{2})[,.](\d{3})"
    )

    def _to_sec(h_part: Optional[str], m: str, s: str, ms: str) -> float:
        h = int(h_part[:-1]) if h_part else 0
        return h * 3600 + int(m) * 60 + int(s) + int(ms) / 1000.0

    blocks = re.split(r"\r?\n\s*\r?\n", content.strip())
    parsed: List[Dict[str, Any]] = []
    for block in blocks:
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        if not lines or lines[0].upper().startswith("WEBVTT"):
            continue
        match = None
        text_start_idx = 0
        for idx, ln in enumerate(lines):
            m = time_re.search(ln)
            if m:
                match = m
                text_start_idx = idx + 1
                break
        if not match:
            continue
        start = _to_sec(match.group(1), match.group(2), match.group(3), match.group(4))
        end = _to_sec(match.group(5), match.group(6), match.group(7), match.group(8))
        text = " ".join(lines[text_start_idx:]).strip()
        if not text:
            continue
        words_raw = text.split()
        step = max(0.05, (end - start) / max(1, len(words_raw)))
        words = [
            {
                "word": w,
                "start": round(start + i * step, 3),
                "end": round(min(end, start + (i + 1) * step), 3),
                "confidence": 1.0,
                "speaker_id": "SPEAKER_00",
                "language": "en",
            }
            for i, w in enumerate(words_raw)
        ]
        parsed.append(
            {
                "start_time": round(start, 3),
                "end_time": round(end, 3),
                "text": text,
                "words": words,
                "language": "en",
                "confidence": 1.0,
                "speaker_id": "SPEAKER_00",
            }
        )
    return parsed


speech_transcriber = SpeechTranscriber()
