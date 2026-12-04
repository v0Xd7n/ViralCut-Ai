from __future__ import annotations

from typing import Any, Dict, List, Optional
from sqlalchemy.orm import Session

from app.models.db_models import MediaAsset


_CATEGORY_TO_MOOD = {
    "motivation": "inspirational",
    "motivational_moments": "inspirational",
    "inspirational_moments": "inspirational",
    "emotional_moments": "soft_piano",
    "life_reality": "ambient_emotional",
    "luxury_and_lifestyle": "elegant_cinematic",
    "money_and_business": "premium_hiphop",
    "dark_humour": "dark_comedic",
    "roasting": "playful",
    "sarcasm": "playful",
    "rage_moments": "intense",
    "drama_and_controversies": "tension",
    "controversial_opinions": "tension",
    "shocking_moments": "dramatic",
    "funny_moments": "comedic",
    "memes": "comedic",
    "education_and_learning": "soft_ambient",
    "storytelling": "cinematic_storytelling",
    "relationships": "soft_piano",
}


def match_music_tracks(
    db: Session,
    category: str = "",
    mood_hint: str = "",
    limit: int = 5,
) -> List[Dict[str, Any]]:
    """Select mood-matched instrumental tracks, prioritizing vocal-free licensed beds."""
    target_mood = mood_hint or _CATEGORY_TO_MOOD.get(category, "inspirational")
    tracks = db.query(MediaAsset).filter(MediaAsset.asset_type == "music").all()
    scored: List[tuple[float, MediaAsset]] = []
    for t in tracks:
        score = 10.0
        if t.mood == target_mood:
            score += 60.0
        elif t.mood and target_mood and (t.mood in target_mood or target_mood in t.mood):
            score += 35.0
        if t.category == category:
            score += 25.0
        meta = t.asset_metadata or {}
        if meta.get("instrumental", True) and not meta.get("has_vocals", False):
            score += 20.0
        scored.append((score, t))

    scored.sort(key=lambda x: x[0], reverse=True)
    return [
        {
            "asset_id": t.id,
            "name": t.name,
            "mood": t.mood,
            "category": t.category,
            "duration": t.duration,
            "bpm": t.bpm,
            "source": t.source,
            "license_information": t.license_information,
            "match_score": round(sc, 1),
            "suggested_start_offset": 0.0,
        }
        for sc, t in scored[:limit]
    ]
