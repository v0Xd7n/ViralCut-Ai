from __future__ import annotations

from fastapi import APIRouter

from app.services.preset_loader import (
    get_aspect_ratios,
    get_caption_presets,
    get_editing_presets,
    get_scoring_weights,
)

router = APIRouter(prefix="/presets", tags=["presets"])


@router.get("")
def list_all_presets():
    return {
        "caption_presets": get_caption_presets(),
        "editing_presets": get_editing_presets(),
        "scoring_weights": get_scoring_weights(),
        "aspect_ratios": get_aspect_ratios(),
    }
