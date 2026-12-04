from __future__ import annotations

import json
import math
import struct
import wave
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict

from PIL import Image, ImageDraw, ImageFont
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.db_models import CreatorProfile, MediaAsset, Project


@lru_cache(maxsize=8)
def load_preset_file(filename: str) -> Dict[str, Any]:
    path = settings.presets_dir / filename
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def get_caption_presets() -> Dict[str, Any]:
    return load_preset_file("caption_presets.json")


def get_editing_presets() -> Dict[str, Any]:
    return load_preset_file("editing_presets.json")


def get_scoring_weights() -> Dict[str, Any]:
    return load_preset_file("scoring_weights.json")


def get_aspect_ratios() -> Dict[str, Any]:
    return load_preset_file("aspect_ratios.json")


def _synthesize_wav(path: Path, freq_hz: float, duration_sec: float, style: str = "ambient") -> None:
    """Create a smooth, warm studio-filtered instrumental WAV bed or SFX asset."""
    if path.is_file():
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    sr = 22050
    n_samples = int(sr * duration_sec)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        frames = bytearray()
        lp = 0.0
        for i in range(n_samples):
            t = i / sr
            if style == "sfx_pop":
                env = math.exp(-t * 18.0)
                val = math.sin(2 * math.pi * (freq_hz + 420 * math.exp(-t * 25)) * t) * env
            elif style == "sfx_impact":
                env = math.exp(-t * 5.0)
                val = (0.7 * math.sin(2 * math.pi * 65 * t) + 0.3 * math.sin(2 * math.pi * 130 * t)) * env
            elif style == "sfx_whoosh":
                env = math.sin(math.pi * min(1.0, t / duration_sec))
                val = 0.45 * math.sin(2 * math.pi * (180 + 260 * (t / duration_sec)) * t) * env
            elif style == "energetic":
                # Warm chord progression (changes every 3s) + soft sub-kick pulse
                step = int(t // 3.0) % 4
                root = freq_hz * (1.0, 0.8909, 1.1225, 0.7492)[step]
                pad = (
                    0.50 * math.sin(2 * math.pi * root * 0.5 * t)
                    + 0.30 * math.sin(2 * math.pi * root * t)
                    + 0.20 * math.sin(2 * math.pi * root * 1.498 * t)
                )
                beat_phase = (t * 2.0) % 1.0
                kick = 0.25 * math.sin(2 * math.pi * (55 + 80 * math.exp(-beat_phase * 18)) * beat_phase) * math.exp(-beat_phase * 10)
                fade = min(1.0, t / 0.5, (duration_sec - t) / 0.6)
                raw = (pad * 0.38 + kick) * fade
                lp = lp * 0.65 + raw * 0.35
                val = lp
            else:
                # Warm lush ambient Rhodes-style pad chord progression
                step = int(t // 3.0) % 4
                root = freq_hz * (1.0, 0.8909, 0.7492, 0.9438)[step]
                pad = (
                    0.45 * math.sin(2 * math.pi * root * 0.5 * t)
                    + 0.32 * math.sin(2 * math.pi * root * t)
                    + 0.18 * math.sin(2 * math.pi * root * 1.2599 * t)
                    + 0.12 * math.sin(2 * math.pi * root * 1.4983 * t)
                )
                lfo = 0.82 + 0.18 * math.sin(2 * math.pi * 0.35 * t)
                fade = min(1.0, t / 0.6, (duration_sec - t) / 0.7)
                raw = pad * lfo * fade * 0.35
                lp = lp * 0.75 + raw * 0.25
                val = lp
            sample = max(-32767, min(32767, int(val * 32767)))
            frames.extend(struct.pack("<h", sample))
        wf.writeframes(bytes(frames))


def _create_starter_meme_png(path: Path, title: str, bg_rgb: tuple[int, int, int]) -> None:
    if path.is_file():
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGBA", (320, 180), (*bg_rgb, 220))
    draw = ImageDraw.Draw(img)
    draw.rectangle([4, 4, 315, 175], outline=(255, 255, 255, 230), width=4)
    font = ImageFont.load_default()
    draw.text((28, 76), title, fill=(255, 255, 255, 255), font=font)
    img.save(path, format="PNG")


def seed_initial_data(db: Session) -> None:
    """Seed default project, creator profiles, and built-in royalty-free starter assets."""
    if db.query(Project).count() == 0:
        db.add(
            Project(
                name="Default Studio Workspace",
                description="Primary workspace for imported streams, podcasts, and clips.",
                project_settings={"default_aspect_ratio": "9:16", "default_editing_style": "normal"},
            )
        )

    if db.query(CreatorProfile).count() == 0:
        starter_profiles = [
            CreatorProfile(
                creator_name="High-Energy Streamer",
                creator_type="streamer",
                preferences={
                    "preferred_editing_style": "aggressive",
                    "preferred_caption_style": "large_streamer",
                    "preferred_music_genres": ["comedic", "intense", "playful"],
                    "preferred_duration": 30,
                    "min_viral_score": 55,
                    "preferred_hook_style": "shock",
                    "preferred_aspect_ratio": "9:16",
                    "excluded_categories": [],
                    "custom_instructions": "Prioritize explosive reactions, comedic timing, and meme-able pauses.",
                },
                category_weights={
                    "funny_moments": "high",
                    "memes": "high",
                    "rage_moments": "high",
                    "shocking_moments": "high",
                    "roasting": "medium",
                    "sarcasm": "medium",
                },
                editing_presets={"style": "aggressive", "caption_preset": "large_streamer"},
            ),
            CreatorProfile(
                creator_name="Motivational & Business Podcast",
                creator_type="podcast",
                preferences={
                    "preferred_editing_style": "clean",
                    "preferred_caption_style": "bold_podcast",
                    "preferred_music_genres": ["inspirational", "cinematic_storytelling", "soft_piano"],
                    "preferred_duration": 45,
                    "min_viral_score": 50,
                    "preferred_hook_style": "five_word",
                    "preferred_aspect_ratio": "9:16",
                    "excluded_categories": ["dark_humour"],
                    "custom_instructions": "Preserve complete argument setups and natural conclusions.",
                },
                category_weights={
                    "motivation": "high",
                    "money_and_business": "high",
                    "life_reality": "high",
                    "storytelling": "high",
                    "controversial_opinions": "medium",
                },
                editing_presets={"style": "clean", "caption_preset": "bold_podcast"},
            ),
        ]
        db.add_all(starter_profiles)

    if db.query(MediaAsset).count() == 0:
        music_specs = [
            ("Inspirational Rise (Instrumental)", "motivation", "inspirational", 261.63, 12.0, 118, "ambient"),
            ("Soft Emotional Piano Pad", "emotional", "soft_piano", 220.00, 12.0, 76, "ambient"),
            ("Luxury Hip-Hop Groove", "money", "premium_hiphop", 196.00, 12.0, 94, "energetic"),
            ("Tension & Suspense Pulse", "suspense", "tension", 146.83, 12.0, 110, "energetic"),
            ("Playful Comedic Bounce", "funny_moments", "comedic", 329.63, 12.0, 124, "energetic"),
            ("Cinematic Storytelling Bed", "storytelling", "cinematic_storytelling", 246.94, 12.0, 88, "ambient"),
        ]
        for idx, (name, cat, mood, freq, dur, bpm, style) in enumerate(music_specs, 1):
            p = settings.assets_dir / "music" / f"starter_track_{idx}.wav"
            _synthesize_wav(p, freq, dur, style=style)
            db.add(
                MediaAsset(
                    asset_type="music",
                    name=name,
                    category=cat,
                    mood=mood,
                    file_path=str(p),
                    duration=dur,
                    bpm=bpm,
                    source="viralcut_builtin_synth",
                    license_information={
                        "license_type": "CC0 / Built-in Royalty-Free",
                        "attribution_required": False,
                        "commercial_use": True,
                    },
                    asset_metadata={"instrumental": True, "has_vocals": False},
                )
            )

        sfx_specs = [
            ("Comedic Pop", "funny_reactions", "comedic", 520.0, 0.45, "sfx_pop"),
            ("Dramatic Boom Impact", "shocked_reactions", "dramatic", 90.0, 0.9, "sfx_impact"),
            ("Transition Whoosh", "suspense", "transition", 220.0, 0.55, "sfx_whoosh"),
        ]
        for idx, (name, cat, mood, freq, dur, style) in enumerate(sfx_specs, 1):
            p = settings.assets_dir / "sfx" / f"starter_sfx_{idx}.wav"
            _synthesize_wav(p, freq, dur, style=style)
            db.add(
                MediaAsset(
                    asset_type="sfx",
                    name=name,
                    category=cat,
                    mood=mood,
                    file_path=str(p),
                    duration=dur,
                    bpm=None,
                    source="viralcut_builtin_synth",
                    license_information={"license_type": "CC0 / Built-in Royalty-Free", "attribution_required": False},
                    asset_metadata={},
                )
            )

        meme_specs = [
            ("SHOCKED REACTION", "shocked_reactions", "shock", (220, 38, 38)),
            ("WAIT WHAT?!", "confused_reactions", "confused", (217, 119, 6)),
            ("HAHAHA NO WAY", "laughing_reactions", "funny", (22, 163, 74)),
            ("DRAMATIC ZOOM", "dramatic_reactions", "dramatic", (79, 70, 229)),
        ]
        for idx, (title, cat, mood, rgb) in enumerate(meme_specs, 1):
            p = settings.assets_dir / "memes" / f"starter_meme_{idx}.png"
            _create_starter_meme_png(p, title, rgb)
            db.add(
                MediaAsset(
                    asset_type="meme",
                    name=title.title(),
                    category=cat,
                    mood=mood,
                    file_path=str(p),
                    duration=2.0,
                    bpm=None,
                    source="viralcut_builtin_pack",
                    license_information={"license_type": "CC0 / Built-in Overlay", "attribution_required": False},
                    asset_metadata={"width": 320, "height": 180, "format": "png"},
                )
            )

    db.commit()
