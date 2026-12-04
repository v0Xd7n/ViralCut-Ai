from __future__ import annotations

import re
from typing import Any, Dict, List, Optional
from sqlalchemy.orm import Session

from app.ai.router import hybrid_ai_router

_STOPWORDS = {
    "the", "a", "an", "and", "or", "but", "is", "are", "was", "were", "to", "of", "in",
    "on", "for", "with", "that", "this", "it", "you", "i", "we", "they", "he", "she",
    "at", "by", "from", "as", "be", "have", "has", "had", "do", "does", "did", "just",
}

_CLICKBAIT_TERMS = {"gone wrong", "you won't believe", "100% guaranteed", "cops called", "illuminati"}


def _extract_keywords(transcript: str) -> List[str]:
    words = re.findall(r"[A-Za-z0-9']+", transcript)
    freq: Dict[str, int] = {}
    for w in words:
        wl = w.lower().strip("'")
        if len(wl) < 3 or wl in _STOPWORDS:
            continue
        freq[wl] = freq.get(wl, 0) + 1
    ranked = sorted(freq.items(), key=lambda kv: (kv[1], len(kv[0])), reverse=True)
    return [k for k, _ in ranked[:10]]


def evaluate_title_quality(title: str, transcript: str, seen_titles: set[str]) -> Dict[str, Any]:
    words = title.split()
    length_ok = 1 <= len(words) <= 14 and len(title) <= 85
    lower = title.lower()
    t_tokens = set(re.findall(r"\w+", transcript.lower()))
    title_tokens = set(re.findall(r"\w+", lower)) - _STOPWORDS
    relevance = 1.0 if not t_tokens or (title_tokens & t_tokens) else 0.45
    clickbait_risk = "high" if any(cb in lower for cb in _CLICKBAIT_TERMS) else "low"
    is_duplicate = lower in seen_titles
    seen_titles.add(lower)
    readability = round(min(1.0, max(0.3, 1.0 - max(0, len(title) - 55) * 0.015)), 2)
    return {
        "relevance_score": round(relevance, 2),
        "readability": readability,
        "length_chars": len(title),
        "word_count": len(words),
        "length_ok": length_ok,
        "clickbait_risk": clickbait_risk,
        "is_duplicate": is_duplicate,
        "misrepresentation_risk": "low" if relevance >= 0.7 else "review",
    }


def generate_titles_and_hooks(
    transcript: str,
    category: str,
    context_summary: str = "",
    db: Optional[Session] = None,
) -> List[Dict[str, Any]]:
    """Generate >= 10 context-grounded hooks (1/3/5-word) and 8 title styles with quality checks."""
    keywords = _extract_keywords(transcript)
    k1 = (keywords[0] if len(keywords) > 0 else category.split("_")[0]).upper()
    k2 = (keywords[1] if len(keywords) > 1 else "MOMENT").capitalize()
    k3 = (keywords[2] if len(keywords) > 2 else "TRUTH").capitalize()

    sentences = [s.strip() for s in re.split(r"[.!?]+", transcript) if len(s.strip().split()) >= 3]
    anchor_phrase = " ".join((sentences[0] if sentences else transcript or category).split()[:5]).strip()
    short_3 = " ".join((sentences[0] if sentences else f"{k1.title()} {k2}").split()[:3]).title()
    short_5 = " ".join((sentences[-1] if sentences else f"The Truth About {k1.title()}").split()[:5]).title()

    candidates = [
        {"style": "one_word_hook", "length_type": "1_word", "text": k1},
        {"style": "one_word_hook", "length_type": "1_word", "text": category.split("_")[0].upper()},
        {"style": "three_word_hook", "length_type": "3_word", "text": short_3 or f"{k1.title()} Changes Everything"},
        {"style": "three_word_hook", "length_type": "3_word", "text": f"{k1.title()} Hits Different"},
        {"style": "five_word_hook", "length_type": "5_word", "text": short_5 or f"What Happens Next With {k1.title()}"},
        {"style": "five_word_hook", "length_type": "5_word", "text": f"The Reality Behind {k1.title()} {k2}"},
        {"style": "curiosity", "length_type": "title", "text": f"Why {k1.title()} Matters More Than {k2}"},
        {"style": "emotional", "length_type": "title", "text": f"An Honest Moment About {k1.title()}"},
        {"style": "motivational", "length_type": "title", "text": f"Focus On {k1.title()} When Nobody Watches"},
        {"style": "funny", "length_type": "title", "text": f"Wait Until You Hear What Happened With {k1.title()}"},
        {"style": "controversial", "length_type": "title", "text": f"The Unpopular Perspective On {k1.title()}"},
        {"style": "story_based", "length_type": "title", "text": f"How {k1.title()} Changed The Conversation"},
        {"style": "question_based", "length_type": "title", "text": f"Is {k1.title()} Really Worth {k2}?"},
        {"style": "shock_based", "length_type": "title", "text": f"Nobody Saw This {k2} Shift Coming"},
    ]
    if anchor_phrase and len(anchor_phrase.split()) >= 3:
        candidates.insert(6, {"style": "quote_hook", "length_type": "title", "text": f'"{anchor_phrase}..."'})

    if hybrid_ai_router.can_use_cloud(db):
        cloud = hybrid_ai_router.complete_json(
            system_prompt=(
                "Generate 12 accurate, non-misleading short-form video hooks/titles in JSON: "
                "{options: [{style, length_type, text}]}. Include 1_word, 3_word, 5_word hooks and titles."
            ),
            user_prompt=f"Category: {category}\nSummary: {context_summary}\nTranscript: {transcript[:1200]}",
            db=db,
        )
        if cloud and isinstance(cloud.get("options"), list) and len(cloud["options"]) >= 8:
            candidates = [
                {
                    "style": str(o.get("style", "title")),
                    "length_type": str(o.get("length_type", "title")),
                    "text": str(o.get("text", "")).strip(),
                }
                for o in cloud["options"]
                if str(o.get("text", "")).strip()
            ]

    seen: set[str] = set()
    results: List[Dict[str, Any]] = []
    for item in candidates:
        txt = item["text"].strip()
        if not txt:
            continue
        qc = evaluate_title_quality(txt, transcript, seen)
        if not qc["is_duplicate"]:
            results.append({**item, "quality": qc})
    return results
