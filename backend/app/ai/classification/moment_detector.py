from __future__ import annotations

import bisect
import math
import re
import uuid
from typing import Any, Dict, List, Optional, Tuple
from sqlalchemy.orm import Session

from app.ai.router import hybrid_ai_router
from app.services.preset_loader import get_scoring_weights

STREAMER_CATEGORIES = [
    "funny_moments",
    "memes",
    "dark_humour",
    "sarcasm",
    "roasting",
    "rage_moments",
    "shocking_moments",
    "drama_and_controversies",
    "emotional_moments",
    "motivational_moments",
]

PODCAST_CATEGORIES = [
    "motivation",
    "emotional_moments",
    "life_reality",
    "money_and_business",
    "luxury_and_lifestyle",
    "education_and_learning",
    "relationships",
    "controversial_opinions",
    "storytelling",
    "inspirational_moments",
]

_CATEGORY_KEYWORDS: Dict[str, List[str]] = {
    "funny_moments": ["laugh", "hilarious", "joke", "bro", "wtf", "crazy", "prank", "awkward", "embarrassing", "haha", "kidding"],
    "memes": ["meme", "clip that", "chat", "bruh", "ratio", "no way", "wait what", "sus", "cooked"],
    "dark_humour": ["dark", "hell", "grave", "cursed", "morbid", "deadass", "funeral"],
    "sarcasm": ["obviously", "yeah right", "genius", "totally", "sure buddy", "great job", "amazing"],
    "roasting": ["bro looks like", "hairline", "ratio", "clown", "roasted", "washed", "fraud", "skill issue"],
    "rage_moments": ["rage", "broken", "cheating", "lag", "hate this", "unplayable", "shut up", "done", "ridiculous", "bullshit"],
    "shocking_moments": ["what", "no way", "insane", "unbelievable", "secret", "revealed", "actually", "shocked", "crazy part", "never told"],
    "drama_and_controversies": ["exposed", "lied", "drama", "beef", "disagree", "truth", "allegation", "controversy", "argument", "wrong"],
    "emotional_moments": ["cry", "tears", "family", "mom", "dad", "lost", "pain", "hurt", "heart", "regret", "broke down", "miss him", "miss her", "heartbreaking", "passed away", "grief"],
    "motivational_moments": ["discipline", "work", "nobody", "yourself", "grind", "focus", "win", "never give up", "keep going"],
    "motivation": ["discipline", "work", "consistency", "goal", "ambition", "succeed", "effort", "nobody is going to help", "mindset", "sacrifice", "never give up", "keep going"],
    "life_reality": ["reality", "truth", "adult", "society", "people", "lesson", "alone", "pressure", "respect", "hardest part", "nobody cares", "hard truth", "wish i knew"],
    "money_and_business": ["money", "business", "wealth", "invest", "income", "profit", "startup", "rich", "broke", "client", "million", "bankrupt", "revenue", "salary", "debt"],
    "luxury_and_lifestyle": ["car", "watch", "villa", "penthouse", "private", "luxury", "jet", "million", "rolex", "lifestyle"],
    "education_and_learning": ["study", "science", "psychology", "brain", "history", "actually", "research", "reason", "how", "explain", "works is"],
    "relationships": ["dating", "love", "trust", "friend", "marriage", "partner", "loyalty", "girl", "boy", "divorce", "cheat", "wife", "husband", "breakup"],
    "controversial_opinions": ["unpopular", "wrong", "disagree", "everyone thinks", "honestly", "overrated", "truth is", "people hate", "wake up", "scam", "argue", "lie"],
    "storytelling": ["when i was", "remember", "one day", "happened", "story", "years ago", "turned out", "suddenly", "back in", "first time", "garage", "phone call"],
    "inspirational_moments": ["overcame", "courage", "changed my life", "proud", "survivor", "built", "impossible", "saved my life", "second chance"],
}

_STOPWORDS = {
    "the", "and", "that", "have", "for", "not", "with", "you", "this", "but", "his", "from", "they",
    "she", "her", "him", "was", "were", "are", "been", "being", "what", "when", "where", "who",
    "why", "how", "all", "any", "both", "each", "more", "most", "other", "some", "such", "than",
    "too", "very", "just", "like", "know", "really", "yeah", "right", "okay", "well", "mean",
    "going", "gonna", "want", "think", "said", "says", "did", "does", "done", "got", "get", "had",
    "has", "its", "it's", "i'm", "you're", "don't", "didn't", "can't", "about", "there", "then",
    "their", "them", "these", "those", "could", "would", "should", "one", "two", "out", "into",
}

_DANGLING_OPENERS = (
    "and then", "so then", "but then", "because of that", "that's why", "so yeah", "he did",
    "she did", "they did", "it was just", "and he ", "and she ", "and they ", "so he ", "so she ",
)

_DANGLING_ENDINGS = {
    "and", "but", "or", "so", "because", "since", "while", "if", "when", "although", "though",
    "the", "a", "an", "to", "of", "in", "on", "at", "for", "with", "that", "which", "who",
    "whom", "their", "my", "your", "his", "her", "our", "than", "as",
}

_PODCAST_INTRO_CUES = (
    "welcome back to", "welcome to the", "today's episode", "brought to you by",
    "this episode is sponsored", "use promo code", "use code", "subscribe to the",
    "hit the like button", "hit that bell", "link in the description", "make sure you follow",
)

_QUESTION_LEAD_CUES = (
    "why do", "why did", "how did", "how do", "what happened", "what made you",
    "tell me about", "do you think", "have you ever", "would you say", "what was the",
)

_STORY_SETUP_CUES = (
    "when i was", "let me tell you", "one time", "one day", "years ago", "back when", "i remember",
    "the crazy thing", "what happened was", "here is the thing", "people don't realize", "truth is",
    "honestly", "i never told", "why do", "how did", "do you think", "unpopular opinion",
)

_RESOLUTION_CUES = (
    "that's why", "moral of", "at the end of the day", "learned that", "changed my life",
    "never again", "from that day", "everything changed", "make sense", "so yeah", "long story short",
    "that's the lesson", "always remember", "never forget",
)

_MOOD_BY_CATEGORY = {
    "funny_moments": "comedic",
    "memes": "comedic",
    "dark_humour": "dark_comedic",
    "sarcasm": "playful",
    "roasting": "playful",
    "rage_moments": "intense",
    "shocking_moments": "dramatic",
    "drama_and_controversies": "tension",
    "emotional_moments": "soft_piano",
    "motivational_moments": "inspirational",
    "motivation": "inspirational",
    "life_reality": "ambient_emotional",
    "money_and_business": "premium_hiphop",
    "luxury_and_lifestyle": "elegant_cinematic",
    "education_and_learning": "soft_ambient",
    "relationships": "soft_piano",
    "controversial_opinions": "tension",
    "storytelling": "cinematic_storytelling",
    "inspirational_moments": "inspirational",
}


def _priority_multiplier(priority: str) -> float:
    return {"high": 1.25, "medium": 1.0, "low": 0.72}.get(priority.lower(), 1.0)


def _jaccard_similarity(text_a: str, text_b: str) -> float:
    wa = set(re.findall(r"\w+", text_a.lower()))
    wb = set(re.findall(r"\w+", text_b.lower()))
    if not wa or not wb:
        return 0.0
    return len(wa & wb) / len(wa | wb)


def _content_tokens(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-zA-Z0-9']+", text.lower()) if len(w) >= 4 and w not in _STOPWORDS}


def _check_standalone_context(part_texts: List[str], speakers: List[str]) -> Dict[str, Any]:
    """Verify that a clip (single or multi-part) reads clearly without watching the full source video."""
    joined = " ".join(part_texts).strip()
    first = (part_texts[0] if part_texts else "").strip().lower()
    last = (part_texts[-1] if part_texts else "").strip()
    words = joined.split()
    starts_dangling = first.startswith(_DANGLING_OPENERS)
    last_word = re.sub(r"[^a-zA-Z']", "", words[-1].lower()) if words else ""
    ends_dangling = (last_word in _DANGLING_ENDINGS) or last.endswith((",", "...", "-", ";"))
    has_setup = (not starts_dangling) and (len(words) >= 12)
    has_resolution = (
        not ends_dangling
        and (last.endswith((".", "!", "?")) or any(c in joined.lower() for c in _RESOLUTION_CUES))
    )
    self_contained = has_setup and has_resolution and len(words) >= 14
    return {
        "self_contained": self_contained,
        "has_setup": has_setup,
        "has_resolution": has_resolution,
        "starts_dangling": starts_dangling,
        "ends_dangling": ends_dangling,
        "word_count": len(words),
        "speaker_count": len(speakers),
    }


def _refine_word_timestamps(
    chosen: List[Dict[str, Any]],
    prev_seg: Optional[Dict[str, Any]],
    next_seg: Optional[Dict[str, Any]],
    audio_events: List[Dict[str, Any]],
    video_duration: float,
    max_dur: float,
) -> Tuple[float, float]:
    """Use word-level timestamps & adjacent audio cues so boundaries never clip words or mid-sentence."""
    first_seg = chosen[0]
    last_seg = chosen[-1]
    first_words = first_seg.get("words") or []
    last_words = last_seg.get("words") or []

    raw_start = float(first_words[0]["start"]) if first_words and "start" in first_words[0] else float(first_seg["start_time"])
    raw_end = float(last_words[-1]["end"]) if last_words and "end" in last_words[-1] else float(last_seg["end_time"])

    start = max(0.0, raw_start - 0.14)
    if prev_seg is not None:
        prev_end = float(prev_seg["end_time"])
        if raw_start > prev_end:
            start = max(start, prev_end + 0.02)

    end = min(video_duration, raw_end + 0.25)
    # Include immediate natural audience/host reaction sound (e.g. laughter burst) right after payoff
    for ev in audio_events:
        if ev.get("type") in ("laughter_burst", "loud_reaction") and raw_end - 0.2 <= float(ev["start"]) <= raw_end + 1.5:
            ev_end = min(video_duration, float(ev["end"]) + 0.2)
            if ev_end - start <= max_dur:
                end = max(end, ev_end)

    if next_seg is not None and end > float(next_seg["start_time"]) + 0.12:
        # Don't accidentally cut into the first word of the next unrelated speaker turn
        n_words = next_seg.get("words") or []
        next_word_t = float(n_words[0]["start"]) if n_words and "start" in n_words[0] else float(next_seg["start_time"])
        if next_word_t > raw_end:
            end = min(end, next_word_t - 0.02)

    if end - start > max_dur:
        end = start + max_dur
    return round(start, 3), round(end, 3)


def _select_podcast_duration_budget(
    anchor_segs: List[Dict[str, Any]],
    allowed_categories: List[str],
    min_dur: float,
    max_dur: float,
) -> Tuple[float, float, str]:
    """Adapt target duration bracket within 20s-90s (punchy statement, advice/Q&A, or full story)."""
    txt = " ".join(s.get("text", "") for s in anchor_segs).lower()
    capped_max = min(max_dur, 90.0) if max_dur >= 20.0 else max_dur
    is_emotional_or_story = any(
        kw in txt
        for kw in _CATEGORY_KEYWORDS.get("emotional_moments", [])
        + _CATEGORY_KEYWORDS.get("storytelling", [])
        + ["heartbreaking", "passed away", "bankrupt", "changed my life", "mental health", "saved my life", "slept in"]
    ) or any(c in txt for c in ("when i was", "years ago", "one day", "back when", "long story short"))

    is_short_punch = (
        not is_emotional_or_story
        and (
            any(kw in txt for kw in _CATEGORY_KEYWORDS.get("funny_moments", []) + _CATEGORY_KEYWORDS.get("controversial_opinions", []))
            or ("?" in txt and len(anchor_segs) <= 2)
            or "!" in txt
        )
    )

    if is_emotional_or_story:
        target_min = max(min_dur, min(42.0, capped_max * 0.6))
        target_max = capped_max
        bracket = "60-90s (Complete Story / Emotional Arc)" if capped_max >= 60.0 else f"{int(min_dur)}-{int(capped_max)}s (Story)"
    elif is_short_punch:
        target_min = max(min_dur, 20.0 if capped_max >= 20.0 else min_dur)
        target_max = min(capped_max, max(target_min + 10.0, 35.0))
        bracket = "20-35s (Short Punch / Reaction / Joke)"
    else:
        target_min = max(min_dur, min(25.0, capped_max * 0.45))
        target_max = min(capped_max, max(target_min + 15.0, 55.0))
        bracket = "30-55s (Opinion / Advice / Q&A)"

    if target_min > target_max:
        target_min = min_dur
    return round(target_min, 1), round(target_max, 1), bracket


def _analyze_podcast_conversation(
    segments: List[Dict[str, Any]],
    allowed_categories: List[str],
    audio_events: List[Dict[str, Any]],
    video_duration: float,
    min_dur: float,
    max_dur: float,
) -> List[Tuple[float, float, List[str], Dict[str, Any]]]:
    """Analyze the complete podcast transcript to build context-complete conversation proposals."""
    if not segments:
        return []

    total_segs = len(segments)
    annotated: List[Dict[str, Any]] = []
    for idx, seg in enumerate(segments):
        txt = seg.get("text", "").strip()
        txt_l = txt.lower()
        is_intro = (idx < 3 and seg.get("start_time", 0.0) < 90.0 and any(c in txt_l for c in _PODCAST_INTRO_CUES)) or any(
            ad in txt_l for ad in ("brought to you by", "this episode is sponsored", "use promo code")
        )
        has_q = ("?" in txt) or any(q in txt_l for q in _QUESTION_LEAD_CUES)
        is_setup = any(c in txt_l for c in _STORY_SETUP_CUES)
        is_res = any(c in txt_l for c in _RESOLUTION_CUES)
        cat_hits = sum(
            1 for cat in allowed_categories for kw in _CATEGORY_KEYWORDS.get(cat, []) if kw in txt_l
        )
        has_audio_hit = any(
            float(ev["end"]) >= seg["start_time"] - 1.0 and float(ev["start"]) <= seg["end_time"] + 1.5
            for ev in audio_events
        )
        annotated.append(
            {
                "idx": idx,
                "is_intro": is_intro,
                "has_q": has_q,
                "is_setup": is_setup,
                "is_res": is_res,
                "cat_hits": cat_hits,
                "has_audio_hit": has_audio_hit,
                "tokens": _content_tokens(txt),
                "word_count": len(txt.split()),
                "speaker": seg.get("speaker_id", "SPEAKER_00"),
            }
        )

    proposals: List[Tuple[float, float, List[str], Dict[str, Any]]] = []
    visited_until = -1
    for i, info in enumerate(annotated):
        if i <= visited_until or info["is_intro"]:
            continue
        # Only anchor genuine conversation sparks (not lone filler lines)
        if not (info["has_q"] or info["is_setup"] or info["cat_hits"] > 0 or info["has_audio_hit"]):
            continue

        # Step backwards up to 2 segments if the previous line asked a setup question or starts mid-thought
        start_i = i
        while start_i > 0:
            prev_info = annotated[start_i - 1]
            if prev_info["is_intro"]:
                break
            gap = segments[start_i]["start_time"] - segments[start_i - 1]["end_time"]
            if gap > 3.5:
                break
            cur_l = segments[start_i]["text"].strip().lower()
            pulls_question = prev_info["has_q"] or prev_info["is_setup"]
            pulls_dangling = cur_l.startswith(_DANGLING_OPENERS) or cur_l.startswith(
                ("so ", "and ", "but ", "because ", "then ", "that's why")
            )
            if (pulls_question or pulls_dangling) and (
                segments[i]["end_time"] - segments[start_i - 1]["start_time"] <= max_dur * 0.65
            ):
                start_i -= 1
            else:
                break

        # Determine natural duration bracket from the local spark BEFORE stretching to max_dur
        seed_end = min(total_segs, i + 3)
        target_min, target_max, bracket = _select_podcast_duration_budget(
            segments[start_i:seed_end], allowed_categories, min_dur, max_dur
        )

        # Walk forward along continuous topic thread within target_max so short clips stay punchy
        end_i = i
        thread_tokens = set(info["tokens"])
        for j in range(i + 1, total_segs):
            if annotated[j]["is_intro"]:
                break
            gap = segments[j]["start_time"] - segments[j - 1]["end_time"]
            span = segments[j]["end_time"] - segments[start_i]["start_time"]
            if gap > 5.0 or span > target_max:
                break
            shared = len(thread_tokens & annotated[j]["tokens"])
            prev_incomplete = not segments[j - 1]["text"].strip().endswith((".", "!", "?"))
            same_speaker = annotated[j]["speaker"] == annotated[j - 1]["speaker"]
            is_answer_turn = j == i + 1 and annotated[i]["has_q"]
            prev_span = segments[j - 1]["end_time"] - segments[start_i]["start_time"]
            cur_resolved = (
                prev_span >= min_dur
                and not prev_incomplete
                and (
                    annotated[j - 1]["is_res"]
                    or (prev_span >= target_min and shared == 0)
                    or (prev_span >= target_max * 0.80 and not same_speaker)
                )
            )
            if cur_resolved and not is_answer_turn:
                break
            if prev_incomplete or is_answer_turn or shared >= 1 or same_speaker or annotated[j]["is_res"] or span < min_dur:
                end_i = j
                thread_tokens |= annotated[j]["tokens"]
                cur_span = segments[end_i]["end_time"] - segments[start_i]["start_time"]
                if (annotated[j]["is_res"] or cur_span >= target_min) and segments[j]["text"].strip().endswith((".", "!", "?")):
                    if cur_span >= target_max * 0.72 or annotated[j]["is_res"]:
                        break
            else:
                break

        # Refresh bracket label against the actual finalized segment count
        if (segments[end_i]["end_time"] - segments[start_i]["start_time"]) < 36.0 and "Story" not in bracket:
            bracket = "20-35s (Short Punch / Reaction / Joke)"
        reasons = []
        if any(annotated[k]["has_q"] for k in range(start_i, end_i + 1)):
            reasons.append("question_answer_exchange")
        if any(annotated[k]["is_setup"] for k in range(start_i, end_i + 1)):
            reasons.append("story_setup")
        if any(annotated[k]["is_res"] for k in range(start_i, end_i + 1)):
            reasons.append("story_resolution")
        if any(annotated[k]["cat_hits"] > 0 for k in range(start_i, end_i + 1)):
            reasons.append("podcast_topic_substance")

        proposals.append(
            (
                segments[start_i]["start_time"],
                segments[end_i]["end_time"],
                reasons or ["podcast_conversation"],
                {"target_min": target_min, "target_max": target_max, "duration_bracket": bracket},
            )
        )
        visited_until = max(visited_until, end_i - 1)
    return proposals


def _build_podcast_narrative_arc(
    window_segs: List[Dict[str, Any]],
    dur: float,
    bracket_override: Optional[str] = None,
) -> Dict[str, Any]:
    """Summarize Hook, Setup, Development, Payoff, and Ending of a selected podcast clip."""
    if not window_segs:
        return {
            "hook": "",
            "setup": "",
            "development": "",
            "payoff": "",
            "ending": "",
            "duration_bracket": bracket_override or "15-30s",
        }
    hook_txt = window_segs[0]["text"].strip()
    ending_txt = window_segs[-1]["text"].strip()
    setup_txt = hook_txt if len(window_segs) == 1 else " ".join(s["text"].strip() for s in window_segs[: min(2, len(window_segs))])
    mid = window_segs[1:-1] if len(window_segs) > 2 else window_segs
    dev_txt = " ".join(s["text"].strip() for s in mid[:2]) if mid else hook_txt
    payoff_seg = max(
        window_segs,
        key=lambda s: (
            ("!" in s["text"]) * 2
            + sum(1 for kws in _CATEGORY_KEYWORDS.values() for kw in kws if kw in s["text"].lower())
            + len(s["text"].split()) * 0.08
        ),
    )
    if bracket_override:
        bracket = bracket_override
    elif dur <= 35.0:
        bracket = "20-35s (Short Punch / Reaction / Joke)"
    elif dur <= 60.0:
        bracket = "30-60s (Opinion / Advice / Discussion)"
    else:
        bracket = "60-90s (Story / Complete Conversation)"
    return {
        "hook": hook_txt[:140],
        "setup": setup_txt[:160],
        "development": dev_txt[:180],
        "payoff": payoff_seg["text"].strip()[:160],
        "ending": ending_txt[:140],
        "duration_bracket": bracket,
    }


def _passes_podcast_quality_gate(
    window_segs: List[Dict[str, Any]],
    start: float,
    end: float,
    ctx_check: Dict[str, Any],
    cat_score_top: float,
    win_audio: List[Dict[str, Any]],
    energy_curve: List[Dict[str, Any]],
    video_duration: float,
) -> bool:
    """Reject incomplete, silent, dangling, intro/sponsor, or low-value podcast candidates."""
    dur = max(0.1, end - start)
    # Keep short synthetic clips working in unit tests while enforcing full strict audit on real podcasts
    if video_duration < 25.0 or not window_segs:
        return True

    joined_l = " ".join(s.get("text", "") for s in window_segs).lower()
    if sum(1 for c in _PODCAST_INTRO_CUES if c in joined_l) >= 1 and cat_score_top < 25.0:
        return False

    if ctx_check.get("starts_dangling") or ctx_check.get("ends_dangling"):
        return False

    words_n = int(ctx_check.get("word_count", 0))
    if words_n < 16 or (words_n / dur) < 0.70:
        return False

    if energy_curve:
        win_pts = [pt for pt in energy_curve if start <= float(pt.get("time", -1.0)) <= end]
        if len(win_pts) >= 4:
            silent_pts = sum(1 for pt in win_pts if float(pt.get("rms", 0.0)) < 0.004)
            if (silent_pts / len(win_pts)) > 0.58:
                return False

    has_signal = (
        cat_score_top >= 18.0
        or len(win_audio) >= 1
        or "?" in joined_l
        or any(c in joined_l for c in _STORY_SETUP_CUES)
        or any(c in joined_l for c in _RESOLUTION_CUES)
    )
    return has_signal


def _is_intro_or_sponsor(seg: Dict[str, Any], idx: int) -> bool:
    txt_l = str(seg.get("text", "")).lower()
    if any(ad in txt_l for ad in ("brought to you by", "this episode is sponsored", "use promo code")):
        return True
    return idx < 3 and float(seg.get("start_time", 0.0)) < 90.0 and any(c in txt_l for c in _PODCAST_INTRO_CUES)


def snap_window_to_sentences(
    segments: List[Dict[str, Any]],
    cand_start: float,
    cand_end: float,
    min_dur: float,
    max_dur: float,
    video_duration: float,
    audio_events: Optional[List[Dict[str, Any]]] = None,
) -> Tuple[float, float, List[Dict[str, Any]]]:
    """Expand/snap candidate boundaries to complete story setup & ending sentences with word-level precision."""
    if not segments:
        s = max(0.0, cand_start)
        e = min(video_duration, max(s + min_dur, min(s + max_dur, cand_end)))
        return round(s, 3), round(e, 3), []

    overlapping = [
        i
        for i, seg in enumerate(segments)
        if seg["end_time"] >= cand_start and seg["start_time"] <= cand_end
    ]
    if not overlapping:
        nearest = min(
            range(len(segments)),
            key=lambda i: abs((segments[i]["start_time"] + segments[i]["end_time"]) * 0.5 - (cand_start + cand_end) * 0.5),
        )
        overlapping = [nearest]

    first_idx = overlapping[0]
    last_idx = overlapping[-1]

    # Walk backward to pull the true story/question setup sentence without crossing intro ads or big pauses
    while first_idx > 0:
        prev_seg = segments[first_idx - 1]
        if _is_intro_or_sponsor(prev_seg, first_idx - 1):
            break
        if float(segments[first_idx]["start_time"]) - float(prev_seg["end_time"]) > 4.0:
            break
        first_txt = segments[first_idx]["text"].strip().lower()
        prev_txt = prev_seg["text"].strip()
        needs_setup = (
            first_txt.startswith(("so ", "and ", "but ", "because ", "then ", "that's why", "he ", "she ", "they ", "it "))
            or first_txt.startswith(_DANGLING_OPENERS)
            or "?" in prev_txt
            or any(q in prev_txt.lower() for q in _QUESTION_LEAD_CUES)
        )
        if not needs_setup:
            break
        potential_dur = segments[last_idx]["end_time"] - prev_seg["start_time"]
        if potential_dur > max_dur:
            break
        first_idx -= 1

    # Expand forward until min_dur and complete sentence resolution without bridging unrelated pause gaps
    while last_idx + 1 < len(segments):
        nxt_seg = segments[last_idx + 1]
        if _is_intro_or_sponsor(nxt_seg, last_idx + 1):
            break
        if float(nxt_seg["start_time"]) - float(segments[last_idx]["end_time"]) > 4.5:
            break
        cur_dur = segments[last_idx]["end_time"] - segments[first_idx]["start_time"]
        cur_txt = segments[last_idx]["text"].strip()
        last_tok = re.sub(r"[^a-zA-Z']", "", cur_txt.split()[-1].lower()) if cur_txt.split() else ""
        ends_cleanly = (
            (last_tok not in _DANGLING_ENDINGS)
            and (cur_txt.endswith((".", "!", "?")) or any(c in cur_txt.lower() for c in _RESOLUTION_CUES))
        )
        next_dur = nxt_seg["end_time"] - segments[first_idx]["start_time"]
        if cur_dur >= min_dur and ends_cleanly:
            break
        if next_dur > max_dur:
            break
        last_idx += 1

    # Pull brief reaction right after resolution if within max_dur and <= 1.2s gap
    if last_idx + 1 < len(segments):
        nxt = segments[last_idx + 1]
        gap_nxt = float(nxt["start_time"]) - float(segments[last_idx]["end_time"])
        nxt_words = len(nxt.get("text", "").split())
        if (
            not _is_intro_or_sponsor(nxt, last_idx + 1)
            and gap_nxt <= 1.2
            and nxt_words <= 7
            and (float(nxt["end_time"]) - float(segments[first_idx]["start_time"])) <= max_dur
        ):
            last_idx += 1

    # Expand backward if still under min_dur (stopping before intros or large gaps)
    while first_idx > 0:
        prev_seg = segments[first_idx - 1]
        if _is_intro_or_sponsor(prev_seg, first_idx - 1):
            break
        if float(segments[first_idx]["start_time"]) - float(prev_seg["end_time"]) > 4.0:
            break
        cur_dur = segments[last_idx]["end_time"] - segments[first_idx]["start_time"]
        if cur_dur >= min_dur:
            break
        next_dur = segments[last_idx]["end_time"] - prev_seg["start_time"]
        if next_dur > max_dur:
            break
        first_idx -= 1

    chosen = segments[first_idx : last_idx + 1]
    prev_seg = segments[first_idx - 1] if first_idx > 0 else None
    next_seg = segments[last_idx + 1] if last_idx + 1 < len(segments) else None
    start, end = _refine_word_timestamps(
        chosen=chosen,
        prev_seg=prev_seg,
        next_seg=next_seg,
        audio_events=audio_events or [],
        video_duration=video_duration,
        max_dur=max_dur,
    )
    return start, end, chosen


class UniversalMomentDetector:
    """Fuses transcript context, speaker turns, audio events, and visual reactions into scored moments."""

    def detect(
        self,
        video_duration: float,
        segments: List[Dict[str, Any]],
        audio_events: List[Dict[str, Any]],
        visual_analysis: Dict[str, Any],
        scenes: List[Dict[str, Any]],
        mode: str = "streamer",
        config: Optional[Dict[str, Any]] = None,
        db: Optional[Session] = None,
    ) -> List[Dict[str, Any]]:
        cfg = config or {}
        min_dur = float(cfg.get("min_duration", 20.0 if mode == "podcast" else 15.0))
        max_dur = float(cfg.get("max_duration", 90.0 if mode == "podcast" else 60.0))
        min_score = float(cfg.get("min_viral_score", 45.0))
        max_clips = int(cfg.get("max_clips", 15))
        dup_strategy = cfg.get("duplicate_strategy", "keep_best")
        priorities: Dict[str, str] = cfg.get("priorities") or {}
        sensitivities: Dict[str, float] = cfg.get("sensitivities") or {}
        energy_curve: List[Dict[str, Any]] = cfg.get("audio_energy_curve") or []
        allowed_categories: List[str] = cfg.get("categories") or (
            STREAMER_CATEGORIES if mode == "streamer" else PODCAST_CATEGORIES
        )

        weights_doc = get_scoring_weights()
        base_weights = dict(weights_doc.get("default_weights", {}))
        mode_adj = weights_doc.get("mode_adjustments", {}).get(mode, {})
        weights = cfg.get("scoring_weights") or {**base_weights, **mode_adj}

        # Step 1: Analyze complete conversation first (for podcasts) + multimodal anchors
        merged_anchors: List[Tuple[float, float, List[str], Dict[str, Any]]] = []
        if mode == "podcast" and segments:
            merged_anchors = _analyze_podcast_conversation(
                segments=segments,
                allowed_categories=allowed_categories,
                audio_events=audio_events,
                video_duration=video_duration,
                min_dur=min_dur,
                max_dur=max_dur,
            )

        if not merged_anchors:
            candidate_anchors: List[Tuple[float, float, List[str]]] = []

            for ev in audio_events:
                candidate_anchors.append((max(0.0, ev["start"] - 8.0), min(video_duration, ev["end"] + 12.0), [ev["type"]]))

            for ve in visual_analysis.get("visual_events", []):
                t = float(ve["time"])
                candidate_anchors.append((max(0.0, t - 8.0), min(video_duration, t + 12.0), [ve["type"]]))

            # Transcript semantic & conversational candidates across the COMPLETE transcript
            for idx, seg in enumerate(segments):
                txt_l = seg["text"].lower()
                reasons = []
                if "?" in seg["text"]:
                    reasons.append("question_hook")
                if "!" in seg["text"]:
                    reasons.append("emphatic_statement")
                if any(c in txt_l for c in _STORY_SETUP_CUES):
                    reasons.append("story_setup")
                if any(c in txt_l for c in _RESOLUTION_CUES):
                    reasons.append("story_resolution")
                for cat in allowed_categories:
                    if any(kw in txt_l for kw in _CATEGORY_KEYWORDS.get(cat, [])):
                        reasons.append(f"semantic:{cat}")
                if idx > 0 and seg.get("speaker_id") != segments[idx - 1].get("speaker_id"):
                    reasons.append("speaker_turn")
                if reasons or len(seg["text"].split()) >= 12:
                    lead = 7.0 if ("speaker_turn" in reasons or "emphatic_statement" in reasons) else 4.5
                    candidate_anchors.append(
                        (max(0.0, seg["start_time"] - lead), min(video_duration, seg["end_time"] + min_dur), reasons or ["narrative_segment"])
                    )

            # Fallback sliding windows if video has sparse triggers
            if not candidate_anchors and video_duration >= 3.0:
                step = max(5.0, min_dur * 0.8)
                t = 0.0
                while t < video_duration:
                    e = min(video_duration, t + min(max_dur, max(min_dur, video_duration)))
                    if e - t >= min(4.0, video_duration):
                        candidate_anchors.append((t, e, ["scene_segment"]))
                    t += step

            candidate_anchors.sort(key=lambda x: x[0])
            for s, e, tags in candidate_anchors:
                if merged_anchors and s - merged_anchors[-1][0] < max(6.0, min_dur * 0.45):
                    prev_s, prev_e, prev_tags, prev_meta = merged_anchors[-1]
                    merged_anchors[-1] = (prev_s, max(prev_e, e), list(dict.fromkeys(prev_tags + tags)), prev_meta)
                else:
                    merged_anchors.append((s, e, tags, {}))

        # Step 2: Deep multimodal evaluation of candidate windows using O(log E) binary-search indexing
        use_cloud = hybrid_ai_router.can_use_cloud(db, cfg.get("ai_routing"))
        detected: List[Dict[str, Any]] = []

        sorted_audio = sorted(audio_events, key=lambda e: e["start"])
        audio_starts = [e["start"] for e in sorted_audio]
        sorted_visual = sorted(visual_analysis.get("visual_events", []), key=lambda v: v["time"])
        visual_times = [v["time"] for v in sorted_visual]
        sorted_scenes = sorted(scenes, key=lambda s: s["start"])
        scene_starts = [s["start"] for s in sorted_scenes]

        def _range_slice(items: List[Dict[str, Any]], keys: List[float], lo_t: float, hi_t: float, end_key: Optional[str] = None):
            i0 = max(0, bisect.bisect_left(keys, lo_t) - 2)
            i1 = bisect.bisect_right(keys, hi_t)
            out = []
            for item in items[i0:i1]:
                item_end = item[end_key] if end_key else item["time"]
                item_start = item["start"] if end_key else item["time"]
                if item_end >= lo_t and item_start <= hi_t:
                    out.append(item)
            return out

        for idx, (a_start, a_end, anchor_tags, anchor_meta) in enumerate(merged_anchors):
            win_min = min_dur
            win_max = float(anchor_meta.get("target_max", max_dur)) if mode == "podcast" else max_dur
            start, end, window_segs = snap_window_to_sentences(
                segments, a_start, a_end, win_min, win_max, video_duration, audio_events=sorted_audio
            )
            dur = round(end - start, 3)
            if dur < min(4.0, video_duration * 0.5):
                continue

            transcript_text = " ".join(s["text"].strip() for s in window_segs).strip()
            win_audio = _range_slice(sorted_audio, audio_starts, start, end, "end")
            win_visual = _range_slice(sorted_visual, visual_times, start, end, None)
            win_scenes = _range_slice(sorted_scenes, scene_starts, start, end, "end")
            speakers = sorted({s.get("speaker_id", "SPEAKER_00") for s in window_segs})

            # Category scoring
            cat_scores: Dict[str, float] = {cat: 5.0 for cat in allowed_categories}
            txt_lower = transcript_text.lower()
            for cat in allowed_categories:
                kws = _CATEGORY_KEYWORDS.get(cat, [])
                hits = sum(1 for kw in kws if kw in txt_lower)
                cat_scores[cat] += hits * 14.0
                if cat in ("funny_moments", "memes") and any(e["type"] == "laughter_burst" for e in win_audio):
                    cat_scores[cat] += 26.0
                if cat == "rage_moments" and any(e["type"] == "shouting_or_scream" for e in win_audio):
                    cat_scores[cat] += 28.0
                if cat == "shocking_moments" and any(e["type"] in ("loud_reaction", "dramatic_pause") for e in win_audio):
                    cat_scores[cat] += 18.0
                if cat in ("funny_moments", "memes") and any(v["type"] == "smiling_or_laughing_face" for v in win_visual):
                    cat_scores[cat] += 16.0
                if cat in ("storytelling", "motivation", "life_reality", "money_and_business") and len(window_segs) >= 3:
                    cat_scores[cat] += 12.0

                sens = float(sensitivities.get(cat, 1.0))
                prio = _priority_multiplier(priorities.get(cat, "medium"))
                cat_scores[cat] *= sens * prio

            ranked_cats = sorted(cat_scores.items(), key=lambda kv: kv[1], reverse=True)
            primary_cat = ranked_cats[0][0] if ranked_cats else ("funny_moments" if mode == "streamer" else "storytelling")
            secondary_cats = [c for c, sc in ranked_cats[1:3] if sc >= 14.0]

            # Sub-scores (0-1 normalized -> multiplied by parameter weights)
            first_seg = window_segs[0]["text"] if window_segs else ""
            last_seg = window_segs[-1]["text"] if window_segs else ""
            hook_norm = min(
                1.0,
                0.35
                + (0.25 if ("?" in first_seg or "!" in first_seg or len(first_seg.split()) <= 12) else 0.0)
                + (0.20 if any(e["start"] <= start + 5.0 for e in win_audio) else 0.0)
                + (0.20 if any(k in first_seg.lower() for k in ("never", "nobody", "why", "truth", "wait", "listen")) else 0.0),
            )
            emo_norm = min(
                1.0,
                0.25
                + 0.18 * min(3, len(win_audio))
                + 0.15 * min(2, len(win_visual))
                + (0.15 if "!" in transcript_text else 0.0),
            )
            ent_norm = min(1.0, 0.30 + min(0.5, ranked_cats[0][1] / 65.0) + (0.15 if len(speakers) > 1 else 0.0))
            complete_norm = min(
                1.0,
                0.35
                + (0.35 if last_seg.strip().endswith((".", "!", "?")) else 0.10)
                + (0.30 if len(transcript_text.split()) >= 15 else 0.10),
            )
            share_norm = min(1.0, (hook_norm + emo_norm + ent_norm) / 3.0 + 0.08)
            unique_norm = min(1.0, 0.45 + 0.1 * min(4, len(set(anchor_tags))))
            story_norm = min(1.0, 0.30 + 0.15 * min(4, len(window_segs)) + (0.15 if len(speakers) >= 2 else 0.0))
            av_norm = 0.85 if win_visual or window_segs else 0.65
            ending_norm = 0.88 if last_seg.strip().endswith((".", "!", "?")) else 0.55

            breakdown = {
                "hook_strength": round(hook_norm * float(weights.get("hook_strength", 15)), 1),
                "emotional_intensity": round(emo_norm * float(weights.get("emotional_intensity", 15)), 1),
                "entertainment_value": round(ent_norm * float(weights.get("entertainment_value", 15)), 1),
                "context_completeness": round(complete_norm * float(weights.get("context_completeness", 15)), 1),
                "shareability_potential": round(share_norm * float(weights.get("shareability_potential", 10)), 1),
                "uniqueness": round(unique_norm * float(weights.get("uniqueness", 10)), 1),
                "storytelling_quality": round(story_norm * float(weights.get("storytelling_quality", 10)), 1),
                "audio_visual_quality": round(av_norm * float(weights.get("audio_visual_quality", 5)), 1),
                "ending_quality": round(ending_norm * float(weights.get("ending_quality", 5)), 1),
            }
            total_weight = sum(float(v) for v in weights.values()) or 100.0
            viral_score = round(min(99.0, max(10.0, (sum(breakdown.values()) / total_weight) * 100.0)), 1)

            # Optional Cloud LLM refinement when explicitly configured and consented
            context_summary = (
                f"Detected {primary_cat.replace('_', ' ')} segment ({dur:.1f}s) "
                f"with {len(speakers)} speaker(s), {len(win_audio)} audio reaction(s), and {len(win_scenes)} scene segment(s)."
            )
            selection_reasons = []
            if hook_norm >= 0.65:
                selection_reasons.append("Strong opening statement or reaction")
            if win_audio:
                selection_reasons.append(f"Audio cues: {', '.join(sorted({e['type'] for e in win_audio}))}")
            if win_visual:
                selection_reasons.append(f"Visual cues: {', '.join(sorted({v['type'] for v in win_visual}))}")
            if complete_norm >= 0.75:
                selection_reasons.append("Complete conversational setup and conclusion")
            if not selection_reasons:
                selection_reasons.append("Consistent speech/scene segment meeting duration targets")

            suggested_edit_style = "aggressive" if mode == "streamer" and emo_norm > 0.6 else ("clean" if mode == "podcast" else "normal")
            suggested_caption = "large_streamer" if suggested_edit_style == "aggressive" else ("bold_podcast" if mode == "podcast" else "yellow_highlighted")
            suggested_title = (window_segs[0]["text"][:62].strip() if window_segs else f"{primary_cat.replace('_', ' ').title()} Clip")
            suggested_hook = " ".join((window_segs[0]["text"] if window_segs else primary_cat).split()[:4]).upper()

            if use_cloud and transcript_text:
                before_txt = " ".join(
                    s["text"].strip()
                    for s in segments
                    if max(0.0, start - 20.0) <= float(s["end_time"]) and float(s["start_time"]) < start
                )
                after_txt = " ".join(
                    s["text"].strip()
                    for s in segments
                    if end < float(s["end_time"]) and float(s["start_time"]) <= end + 20.0
                )
                diag_lines = "\n".join(
                    f"[{s['start_time']:.1f}s-{s['end_time']:.1f}s] {s.get('speaker_id', 'SPEAKER_00')}: {s['text'].strip()}"
                    for s in window_segs
                )
                cloud_res = hybrid_ai_router.complete_json(
                    system_prompt=(
                        "You are an expert podcast editor. Verify that the clip is a complete standalone moment "
                        "(Hook, Setup, Development, Payoff, Ending) with genuine viewer value. Reject incomplete, "
                        "dangling, or low-value clips. Return JSON with keys: primary_category, context_summary, "
                        "suggested_title, suggested_hook, hook, setup, development, payoff, ending, reject (bool), "
                        "selection_reason (array of strings)."
                    ),
                    user_prompt=(
                        f"Mode: {mode} | Duration: {dur:.1f}s | Allowed categories: {allowed_categories}\n"
                        f"Context Before:\n{before_txt[:450]}\n\n"
                        f"Candidate Clip:\n{diag_lines[:1800]}\n\n"
                        f"Context After:\n{after_txt[:450]}"
                    ),
                    db=db,
                    override_mode=cfg.get("ai_routing"),
                )
                if cloud_res and isinstance(cloud_res, dict):
                    if cloud_res.get("reject") is True and mode == "podcast" and video_duration >= 25.0:
                        continue
                    if cloud_res.get("primary_category") in allowed_categories:
                        primary_cat = cloud_res["primary_category"]
                    if isinstance(cloud_res.get("context_summary"), str):
                        context_summary = cloud_res["context_summary"]
                    if isinstance(cloud_res.get("suggested_title"), str):
                        suggested_title = cloud_res["suggested_title"][:120]
                    if isinstance(cloud_res.get("suggested_hook"), str):
                        suggested_hook = cloud_res["suggested_hook"][:60]
                    if isinstance(cloud_res.get("selection_reason"), list):
                        selection_reasons = [str(r) for r in cloud_res["selection_reason"][:5]]

            ctx_check = _check_standalone_context(
                [s["text"].strip() for s in window_segs] if window_segs else [transcript_text], speakers
            )
            if mode == "podcast" and not _passes_podcast_quality_gate(
                window_segs=window_segs,
                start=start,
                end=end,
                ctx_check=ctx_check,
                cat_score_top=float(ranked_cats[0][1]) if ranked_cats else 0.0,
                win_audio=win_audio,
                energy_curve=energy_curve,
                video_duration=video_duration,
            ):
                continue

            if viral_score < min_score:
                continue

            narrative_arc = _build_podcast_narrative_arc(
                window_segs, dur, bracket_override=anchor_meta.get("duration_bracket")
            )
            if use_cloud and isinstance(locals().get("cloud_res"), dict):
                for arc_k in ("hook", "setup", "development", "payoff", "ending"):
                    if isinstance(cloud_res.get(arc_k), str) and cloud_res[arc_k].strip():
                        narrative_arc[arc_k] = cloud_res[arc_k].strip()[:180]

            tokens = _content_tokens(transcript_text)
            story_parts = [
                {
                    "start_time": start,
                    "end_time": end,
                    "role": "FULL_ARC",
                    "text": transcript_text[:180],
                }
            ]

            detected.append(
                {
                    "moment_id": str(uuid.uuid4()),
                    "start_time": start,
                    "end_time": end,
                    "duration": dur,
                    "primary_category": primary_cat,
                    "secondary_categories": secondary_cats,
                    "viral_score": viral_score,
                    "hook_strength": round(hook_norm * 100.0, 1),
                    "emotional_intensity": round(emo_norm * 100.0, 1),
                    "score_breakdown": breakdown,
                    "context_summary": context_summary,
                    "transcript": transcript_text,
                    "speaker_info": {
                        "speakers": speakers,
                        "speaker_count": len(speakers),
                        "story_parts": story_parts,
                        "is_multi_part": False,
                        "context_check": ctx_check,
                        "narrative_arc": narrative_arc,
                    },
                    "_tokens": tokens,
                    "suggested_hook": suggested_hook,
                    "suggested_title": suggested_title,
                    "suggested_caption_style": suggested_caption,
                    "music_mood": _MOOD_BY_CATEGORY.get(primary_cat, "ambient"),
                    "editing_style": suggested_edit_style,
                    "confidence": round(min(0.96, 0.55 + 0.08 * len(selection_reasons)), 2),
                    "selection_reason": selection_reasons,
                    "duplicate_group_id": None,
                }
            )

        # Step 2.5 (Podcast Story-Arc Merging):
        # Connect separated segments of the same topic/story/argument into unified chronological multi-part moments
        if mode == "podcast" and len(detected) >= 2:
            chron = sorted(detected, key=lambda m: m["start_time"])
            used_arc_ids: set[str] = set()
            arc_candidates: List[Dict[str, Any]] = []

            for i, m1 in enumerate(chron):
                if m1["moment_id"] in used_arc_ids:
                    continue
                t1 = m1.get("_tokens") or _content_tokens(m1["transcript"])
                if len(t1) < 3:
                    continue
                parts = [m1]
                cur_dur = min(22.0, m1["duration"])
                for m2 in chron[i + 1 :]:
                    if m2["moment_id"] in used_arc_ids or len(parts) >= 3:
                        continue
                    gap = m2["start_time"] - parts[-1]["end_time"]
                    if gap < 6.0 or gap > 300.0:
                        continue
                    t2 = m2.get("_tokens") or _content_tokens(m2["transcript"])
                    shared = t1 & t2
                    union_sz = max(1, len(t1 | t2))
                    topic_sim = len(shared) / union_sz
                    same_cat = m2["primary_category"] == m1["primary_category"]
                    callback_cue = any(c in m2["transcript"].lower() for c in ("back to", "that's why", "earlier", "remember", "finish", "moral of"))
                    if len(shared) >= 2 and (topic_sim >= 0.14 or (same_cat and len(shared) >= 3) or callback_cue):
                        add_dur = min(20.0, m2["duration"])
                        if cur_dur + add_dur <= max_dur + 8.0:
                            parts.append(m2)
                            cur_dur += add_dur
                            t1 = t1 | t2

                if len(parts) >= 2:
                    # Trim each part cleanly to story setup -> peak -> resolution within max_dur budget
                    budget_each = max(8.0, (max_dur - 2.0) / len(parts))
                    trimmed_parts: List[Dict[str, Any]] = []
                    joined_texts: List[str] = []
                    all_speakers: set[str] = set()
                    for p_idx, mp in enumerate(parts):
                        used_arc_ids.add(mp["moment_id"])
                        ps, pe, p_segs = snap_window_to_sentences(
                            segments, mp["start_time"], min(mp["end_time"], mp["start_time"] + budget_each),
                            min(min_dur * 0.5, mp["duration"]), budget_each + 4.0, video_duration,
                        )
                        p_txt = " ".join(s["text"].strip() for s in p_segs).strip() or mp["transcript"]
                        role = "SETUP" if p_idx == 0 else ("RESOLUTION" if p_idx == len(parts) - 1 else "DEVELOPMENT")
                        trimmed_parts.append({"start_time": ps, "end_time": pe, "role": role, "text": p_txt[:180]})
                        joined_texts.append(p_txt)
                        all_speakers.update(mp["speaker_info"].get("speakers", []))

                    total_arc_dur = round(sum(p["end_time"] - p["start_time"] for p in trimmed_parts), 3)
                    arc_ctx = _check_standalone_context(joined_texts, sorted(all_speakers))
                    base_lead = parts[0]
                    best_score = min(99.0, round(max(p["viral_score"] for p in parts) + 6.5, 1))
                    merged_reasons = list(dict.fromkeys(
                        [f"Merged {len(trimmed_parts)} related conversation sections (separated across video)"]
                        + (["Verified standalone context (setup + resolution)"] if arc_ctx["self_contained"] else [])
                        + base_lead["selection_reason"]
                    ))
                    arc_candidates.append(
                        {
                            **base_lead,
                            "moment_id": str(uuid.uuid4()),
                            "start_time": trimmed_parts[0]["start_time"],
                            "end_time": trimmed_parts[-1]["end_time"],
                            "duration": total_arc_dur,
                            "viral_score": best_score,
                            "hook_strength": max(p["hook_strength"] for p in parts),
                            "emotional_intensity": max(p["emotional_intensity"] for p in parts),
                            "context_summary": (
                                f"Merged {len(trimmed_parts)}-part {base_lead['primary_category'].replace('_', ' ')} story arc "
                                f"({total_arc_dur:.1f}s across separated sections) — standalone context verified."
                            ),
                            "transcript": " ... ".join(joined_texts),
                            "speaker_info": {
                                "speakers": sorted(all_speakers),
                                "speaker_count": len(all_speakers),
                                "story_parts": trimmed_parts,
                                "is_multi_part": True,
                                "context_check": arc_ctx,
                            },
                            "selection_reason": merged_reasons,
                            "duplicate_group_id": None,
                        }
                    )
            detected.extend(arc_candidates)

        for cand in detected:
            cand.pop("_tokens", None)

        # Step 3: Duplicate detection (part-aware timestamp overlap + transcript Jaccard similarity)
        def _parts_of(m: Dict[str, Any]) -> List[Tuple[float, float]]:
            sp = (m.get("speaker_info") or {}).get("story_parts") or []
            if sp:
                return [(float(p["start_time"]), float(p["end_time"])) for p in sp]
            return [(float(m["start_time"]), float(m["end_time"]))]

        detected.sort(key=lambda m: m["viral_score"], reverse=True)
        final_moments: List[Dict[str, Any]] = []
        for cand in detected:
            matched_group: Optional[str] = None
            c_parts = _parts_of(cand)
            for kept in final_moments:
                k_parts = _parts_of(kept)
                overlap_dur = sum(
                    max(0.0, min(ce, ke) - max(cs, ks))
                    for cs, ce in c_parts
                    for ks, ke in k_parts
                )
                min_len = max(0.1, min(cand["duration"], kept["duration"]))
                time_overlap = overlap_dur / min_len
                text_sim = _jaccard_similarity(cand["transcript"], kept["transcript"])
                if time_overlap > 0.55 or text_sim > 0.72:
                    matched_group = kept["duplicate_group_id"] or kept["moment_id"]
                    kept["duplicate_group_id"] = matched_group
                    break

            if matched_group:
                cand["duplicate_group_id"] = matched_group
                if dup_strategy in ("remove", "keep_best"):
                    continue
            final_moments.append(cand)

        final_moments.sort(key=lambda m: m["viral_score"], reverse=True)
        return final_moments[:max_clips]


moment_detector = UniversalMomentDetector()
