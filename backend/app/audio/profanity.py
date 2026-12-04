from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

# Default root stems & exact words commonly flagged by short-form moderation / demonetization
DEFAULT_PROFANITY_STEMS = (
    "fuck",
    "motherfuck",
    "nigg",
    "shit",
    "bitch",
    "asshole",
    "bastard",
    "cunt",
    "whore",
    "slut",
)

DEFAULT_PROFANITY_EXACT = {
    "dick",
    "dicks",
    "cock",
    "cocks",
    "pussy",
    "pussies",
    "wtf",
    "stfu",
    "bullshit",
    "dipshit",
    "dumbass",
    "jackass",
    "faggot",
    "fag",
    "retard",
    "retarded",
}

_PUNCT_STRIP_RE = re.compile(r"^([^A-Za-z0-9]*)([A-Za-z0-9'’_-]+?)([^A-Za-z0-9]*)$")


def _split_token(token: str) -> Tuple[str, str, str]:
    m = _PUNCT_STRIP_RE.match(token)
    if not m:
        return "", token, ""
    return m.group(1), m.group(2), m.group(3)


def is_profane_word(word: str, custom_words: Optional[List[str]] = None) -> bool:
    _, core, _ = _split_token(word.strip())
    low = re.sub(r"[^a-z0-9]", "", core.lower())
    if not low:
        return False

    extra = {re.sub(r"[^a-z0-9]", "", w.lower()) for w in (custom_words or []) if w.strip()}
    if low in DEFAULT_PROFANITY_EXACT or low in extra:
        return True

    for stem in DEFAULT_PROFANITY_STEMS:
        if low.startswith(stem):
            return True
    for cw in extra:
        if len(cw) >= 4 and low.startswith(cw):
            return True
    return False


def mask_profane_word(word: str, custom_words: Optional[List[str]] = None) -> str:
    if not is_profane_word(word, custom_words):
        return word
    lead, core, trail = _split_token(word)
    if len(core) <= 1:
        return f"{lead}*{trail}"
    return f"{lead}{core[0]}{'*' * (len(core) - 1)}{trail}"


def mask_profane_text(text: str, custom_words: Optional[List[str]] = None) -> str:
    return " ".join(mask_profane_word(tok, custom_words) for tok in text.split())


def extract_profanity_mute_intervals(
    segments: List[Dict[str, Any]],
    clip_start: float,
    clip_end: float,
    custom_words: Optional[List[str]] = None,
    pad_sec: float = 0.05,
    speed: float = 1.0,
) -> List[Tuple[float, float]]:
    """Return merged clip-relative (start, end) intervals in seconds for every flagged spoken word."""
    clip_dur = max(0.2, (clip_end - clip_start) / max(0.25, speed))
    raw_intervals: List[Tuple[float, float]] = []

    for seg in segments:
        words = seg.get("words") or []
        if words:
            for w in words:
                txt = str(w.get("word", ""))
                if not is_profane_word(txt, custom_words):
                    continue
                ws, we = float(w["start"]), float(w["end"])
                if we < clip_start or ws > clip_end:
                    continue
                rs = max(0.0, (ws - clip_start) / max(0.25, speed) - pad_sec)
                re_t = min(clip_dur, (we - clip_start) / max(0.25, speed) + pad_sec)
                if re_t > rs:
                    raw_intervals.append((round(rs, 3), round(re_t, 3)))
        else:
            st, et = float(seg["start_time"]), float(seg["end_time"])
            if et < clip_start or st > clip_end:
                continue
            parts = str(seg.get("text", "")).split()
            if not parts:
                continue
            step = max(0.05, (et - st) / len(parts))
            for idx, pw in enumerate(parts):
                if not is_profane_word(pw, custom_words):
                    continue
                ws = st + idx * step
                we = min(et, ws + step)
                if we < clip_start or ws > clip_end:
                    continue
                rs = max(0.0, (ws - clip_start) / max(0.25, speed) - pad_sec)
                re_t = min(clip_dur, (we - clip_start) / max(0.25, speed) + pad_sec)
                if re_t > rs:
                    raw_intervals.append((round(rs, 3), round(re_t, 3)))

    if not raw_intervals:
        return []

    raw_intervals.sort(key=lambda iv: iv[0])
    merged: List[Tuple[float, float]] = [raw_intervals[0]]
    for s, e in raw_intervals[1:]:
        if s - merged[-1][1] <= 0.14:
            merged[-1] = (merged[-1][0], max(merged[-1][1], e))
        else:
            merged.append((s, e))
    return merged
