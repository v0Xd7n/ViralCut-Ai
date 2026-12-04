from __future__ import annotations

from typing import Any, Dict, List
from sqlalchemy.orm import Session

from app.models.db_models import MediaAsset


_TRIGGER_RULES = [
    {
        "keywords": ["what", "no way", "actually", "wait", "bro", "wtf", "insane", "shocked"],
        "audio_events": ["loud_reaction", "shouting_or_scream"],
        "meme_category": "shocked_reactions",
        "sfx_mood": "dramatic",
        "animation": "pop_zoom",
        "reason": "Sudden reaction or disbelief cue detected",
    },
    {
        "keywords": ["haha", "laugh", "funny", "joke", "hilarious", "clown", "lol"],
        "audio_events": ["laughter_burst"],
        "meme_category": "laughing_reactions",
        "sfx_mood": "comedic",
        "animation": "bounce",
        "reason": "Comedic delivery or laughter cue detected",
    },
    {
        "keywords": ["confused", "huh", "wait what", "makes no sense", "why"],
        "audio_events": ["dramatic_pause"],
        "meme_category": "confused_reactions",
        "sfx_mood": "transition",
        "animation": "slide_in",
        "reason": "Puzzling statement or dramatic pause detected",
    },
    {
        "keywords": ["rage", "broken", "unbelievable", "serious", "stop", "truth"],
        "audio_events": ["shouting_or_scream"],
        "meme_category": "dramatic_reactions",
        "sfx_mood": "dramatic",
        "animation": "shake",
        "reason": "High-intensity reaction peak detected",
    },
]


def suggest_memes_for_clip(
    db: Session,
    segments: List[Dict[str, Any]],
    audio_events: List[Dict[str, Any]],
    clip_start: float,
    clip_end: float,
) -> List[Dict[str, Any]]:
    """Recommend context-aware meme overlays & SFX (user approval required by default)."""
    memes = db.query(MediaAsset).filter(MediaAsset.asset_type == "meme").all()
    sfx_list = db.query(MediaAsset).filter(MediaAsset.asset_type == "sfx").all()
    if not memes:
        return []

    meme_by_cat = {m.category: m for m in memes}
    sfx_by_mood = {s.mood: s for s in sfx_list}

    suggestions: List[Dict[str, Any]] = []
    used_times: List[float] = []

    for seg in segments:
        if seg["end_time"] < clip_start or seg["start_time"] > clip_end:
            continue
        rel_time = max(0.3, round(seg["start_time"] - clip_start + 0.4, 2))
        if any(abs(rel_time - ut) < 4.0 for ut in used_times):
            continue

        txt = seg["text"].lower()
        seg_events = [
            e["type"]
            for e in audio_events
            if e["end"] >= seg["start_time"] and e["start"] <= seg["end_time"]
        ]

        for rule in _TRIGGER_RULES:
            kw_hit = any(k in txt for k in rule["keywords"])
            ev_hit = any(ev in rule["audio_events"] for ev in seg_events)
            if kw_hit or ev_hit:
                asset = meme_by_cat.get(rule["meme_category"]) or memes[0]
                sfx = sfx_by_mood.get(rule["sfx_mood"]) or (sfx_list[0] if sfx_list else None)
                suggestions.append(
                    {
                        "id": f"meme_sug_{len(suggestions) + 1}",
                        "asset_id": asset.id,
                        "asset_name": asset.name,
                        "asset_path": asset.file_path,
                        "timestamp": rel_time,
                        "duration": 1.6,
                        "reason": rule["reason"],
                        "animation": rule["animation"],
                        "scale": 0.28,
                        "x": 0.72,
                        "y": 0.24,
                        "opacity": 0.95,
                        "rotation": 0.0,
                        "fade_in": 0.15,
                        "fade_out": 0.2,
                        "sfx_asset_id": sfx.id if sfx else None,
                        "sfx_name": sfx.name if sfx else None,
                        "approved": False,  # User must approve meme insertions by default
                    }
                )
                used_times.append(rel_time)
                break
        if len(suggestions) >= 4:
            break

    return suggestions
