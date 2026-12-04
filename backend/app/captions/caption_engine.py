from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

from app.audio.profanity import mask_profane_word
from app.services.preset_loader import get_aspect_ratios, get_caption_presets


def _hex_to_ass_bgr(hex_color: str, alpha: int = 0) -> str:
    """Convert #RRGGBB to ASS &HAABBGGRR format."""
    c = hex_color.lstrip("#")
    if len(c) != 6:
        c = "FFFFFF"
    r, g, b = c[0:2], c[2:4], c[4:6]
    return f"&H{alpha:02X}{b}{g}{r}".upper()


def _format_ass_time(sec: float) -> str:
    cs = int(round(max(0.0, sec) * 100))
    h, rem = divmod(cs, 360000)
    m, rem = divmod(rem, 6000)
    s, cs_rem = divmod(rem, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs_rem:02d}"


def chunk_words_into_lines(
    words: List[Dict[str, Any]],
    max_words_per_line: int = 4,
    max_chars_per_line: int = 24,
) -> List[List[Dict[str, Any]]]:
    """Group word timestamps into readable short-form caption phrases."""
    chunks: List[List[Dict[str, Any]]] = []
    current: List[Dict[str, Any]] = []
    char_len = 0

    for w in words:
        w_text = str(w.get("word", "")).strip()
        if not w_text:
            continue
        projected_chars = char_len + len(w_text) + (1 if current else 0)
        if current and (
            len(current) >= max_words_per_line
            or projected_chars > max_chars_per_line
            or (w["start"] - current[-1]["end"]) > 0.65
        ):
            chunks.append(current)
            current = []
            char_len = 0
        current.append(w)
        char_len += len(w_text) + (1 if len(current) > 1 else 0)

    if current:
        chunks.append(current)
    return chunks


def generate_ass_subtitles(
    segments: List[Dict[str, Any]],
    clip_start: float,
    clip_end: float,
    canvas_width: int,
    canvas_height: int,
    aspect_ratio: str = "9:16",
    preset_id: str = "yellow_highlighted",
    overrides: Optional[Dict[str, Any]] = None,
) -> str:
    """Generate ASS subtitle script with per-word active color highlighting & safe-zone placement."""
    presets = get_caption_presets()
    style = dict(presets.get(preset_id, presets.get("yellow_highlighted", {})))
    if overrides:
        style.update({k: v for k, v in overrides.items() if v is not None})

    ratios = get_aspect_ratios()
    ratio_info = ratios.get(aspect_ratio, ratios.get("9:16", {}))
    safe_zone = ratio_info.get("safe_zone", {"bottom": 0.20, "top": 0.14, "left": 0.06, "right": 0.10})
    cap_region = ratio_info.get("caption_region", {"y": 0.72, "h": 0.14})

    pos = style.get("position", "lower_middle")
    seam_ratio = float(style.get("seam_ratio", 0.335))
    pos_y_map = {
        "top": int(canvas_height * 0.16),
        "upper_middle": int(canvas_height * 0.28),
        "gaming_seam": int(canvas_height * seam_ratio),
        "center": int(canvas_height * 0.50),
        "lower_middle": int(canvas_height * 0.76),
        "bottom": int(canvas_height * 0.85),
    }
    target_y = int(style.get("custom_y") or pos_y_map.get(pos, pos_y_map["lower_middle"]))
    target_x = int(style.get("custom_x") or (canvas_width * 0.5))

    _LIBASS_FONT_ALIASES = {
        "Inter Black": "Arial Black",
        "Montserrat": "Arial Black",
        "Poppins": "Roboto",
    }
    raw_font = str(style.get("font_family") or "Arial").strip()
    font_name = _LIBASS_FONT_ALIASES.get(raw_font, raw_font)
    font_size = int(round(float(style.get("font_size", 52)) * 1.12 * (canvas_width / 1080.0)))
    font_size = max(18, font_size)
    bold_flag = -1 if int(style.get("font_weight", 700)) >= 600 else 0

    primary_ass = _hex_to_ass_bgr(style.get("text_color", "#FFFFFF"))
    highlight_ass = _hex_to_ass_bgr(style.get("highlight_color", "#FFE600"))
    outline_ass = _hex_to_ass_bgr(style.get("outline_color", "#000000"))
    bg_alpha = int((1.0 - float(style.get("background_opacity", 0.65 if style.get("background_box") else 0.0))) * 255)
    back_ass = _hex_to_ass_bgr(style.get("background_color", "#09090B"), alpha=max(0, min(240, bg_alpha)))
    use_box = bool(style.get("background_box"))
    stroke_w = max(0, int(style.get("stroke_width", 3)))
    shadow_d = max(0, int(style.get("shadow_depth", 2)))
    spacing = float(style.get("letter_spacing", 0))

    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {canvas_width}
PlayResY: {canvas_height}
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Box,{font_name},{font_size},&HFF000000,{back_ass},{back_ass},&HFF000000,{bold_flag},0,0,0,100,100,{spacing},0,3,14,0,5,40,40,30,1
Style: Default,{font_name},{font_size},{primary_ass},{highlight_ass},{outline_ass},&H99000000,{bold_flag},0,0,0,100,100,{spacing},0,1,{stroke_w},{shadow_d},5,40,40,30,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""

    speed = max(0.25, min(4.0, float(style.get("speed", 1.0))))
    clip_dur = max(0.1, (clip_end - clip_start) / speed)

    # Collect words inside [clip_start, clip_end] shifted to clip-relative time
    clip_words: List[Dict[str, Any]] = []
    for seg in segments:
        words = seg.get("words") or []
        if words:
            for w in words:
                ws = float(w["start"])
                we = float(w["end"])
                if we >= clip_start and ws <= clip_end:
                    rel_s = max(0.0, (ws - clip_start) / speed)
                    rel_e = max(rel_s + 0.04, min(clip_dur, (we - clip_start) / speed))
                    clip_words.append(
                        {
                            "word": str(w["word"]).strip(),
                            "start": rel_s,
                            "end": rel_e,
                        }
                    )
        else:
            s_t = float(seg["start_time"])
            e_t = float(seg["end_time"])
            if e_t >= clip_start and s_t <= clip_end:
                parts = str(seg["text"]).split()
                step = max(0.05, (e_t - s_t) / max(1, len(parts)))
                for idx, p_word in enumerate(parts):
                    ws = s_t + idx * step
                    we = min(e_t, ws + step)
                    if we >= clip_start and ws <= clip_end:
                        rel_s = max(0.0, (ws - clip_start) / speed)
                        rel_e = max(rel_s + 0.04, min(clip_dur, (we - clip_start) / speed))
                        clip_words.append(
                            {
                                "word": p_word,
                                "start": rel_s,
                                "end": rel_e,
                            }
                        )

    chunks = chunk_words_into_lines(
        clip_words,
        max_words_per_line=int(style.get("max_words_per_line", 4)),
        max_chars_per_line=int(style.get("max_chars_per_line", 24)),
    )

    events: List[str] = []
    upper = bool(style.get("uppercase", False))
    censor = bool(style.get("censor_profanity", True))
    custom_words = style.get("custom_profanity_words") or []
    animation = str(style.get("animation") or "pop").strip().lower()
    anim_speed = max(0.4, min(3.0, float(style.get("animation_speed", 1.0))))
    ms_fast = max(45, int(round(120 / anim_speed)))
    ms_half = max(25, ms_fast // 2)

    def _safe_word_txt(tok: Dict[str, Any]) -> str:
        raw_w = mask_profane_word(tok["word"], custom_words) if censor else tok["word"]
        txt = raw_w.upper() if upper else raw_w
        return txt.replace("{", "(").replace("}", ")")

    for chunk in chunks:
        chunk_start = chunk[0]["start"]
        chunk_end = max(chunk_start + 0.15, chunk[-1]["end"])

        if animation == "karaoke_fill":
            k_tokens = []
            for tok in chunk:
                txt = _safe_word_txt(tok)
                dur_cs = max(4, int(round(max(0.05, tok["end"] - tok["start"]) * 100 / anim_speed)))
                k_tokens.append(f"{{\\1c{highlight_ass}\\2c{primary_ass}\\kf{dur_cs}}}{txt}")
            pos_k = f"{{\\an5\\pos({target_x},{target_y})\\fad(60,40)}}"
            if use_box:
                box_plain = " ".join(_safe_word_txt(tok) for tok in chunk)
                events.append(
                    f"Dialogue: 0,{_format_ass_time(chunk_start)},{_format_ass_time(chunk_end)},Box,,0,0,0,,{{\\an5\\pos({target_x},{target_y})\\1a&HFF&\\fad(60,40)}}{box_plain}"
                )
            events.append(
                f"Dialogue: 1,{_format_ass_time(chunk_start)},{_format_ass_time(chunk_end)},Default,,0,0,0,,{pos_k}" + " ".join(k_tokens)
            )
            continue

        # Render one Dialogue line per active word in the chunk so the active word animates dynamically
        for active_idx, active_word in enumerate(chunk):
            w_start = active_word["start"]
            w_end = chunk[active_idx + 1]["start"] if active_idx + 1 < len(chunk) else chunk_end
            w_end = max(w_start + 0.04, w_end)
            rendered_tokens = []
            box_tokens = []
            for j, tok in enumerate(chunk):
                txt = _safe_word_txt(tok)
                if animation == "typewriter" and j > active_idx:
                    rendered_tokens.append(f"{{\\alpha&HFF&}}{txt}{{\\alpha&H00&}}")
                    box_tokens.append(f"{{\\alpha&HFF&}}{txt}")
                elif animation == "dim_reveal" and j > active_idx:
                    rendered_tokens.append(f"{{\\alpha&H85&}}{txt}{{\\alpha&H00&}}")
                    box_tokens.append(txt)
                elif j == active_idx:
                    if animation == "bounce_pop":
                        tag = f"\\c{highlight_ass}\\fscx128\\fscy128\\t(0,{ms_fast},\\fscx106\\fscy106)"
                    elif animation == "slam":
                        tilt = -4 if active_idx % 2 == 0 else 4
                        tag = f"\\c{highlight_ass}\\fscx148\\fscy148\\frz{tilt}\\t(0,{ms_fast},\\fscx108\\fscy108\\frz0)"
                    elif animation == "glow_pulse":
                        glow_b = stroke_w + 4
                        tag = f"\\c{highlight_ass}\\blur7\\bord{glow_b}\\fscx114\\fscy114\\t(0,{ms_fast},\\blur2\\bord{stroke_w}\\fscx106\\fscy106)"
                    elif animation == "shake":
                        deg = 4 if active_idx % 2 == 0 else -4
                        tag = f"\\c{highlight_ass}\\frz{deg}\\fscx122\\fscy122\\t(0,{ms_half},\\frz{-deg})\\t({ms_half},{ms_fast},\\frz0\\fscx108\\fscy108)"
                    elif animation == "highlight_box":
                        box_b = stroke_w + 5
                        tag = f"\\c&H09090B&\\3c{highlight_ass}\\bord{box_b}\\fscx112\\fscy112"
                    elif animation == "glitch":
                        tag = f"\\c{highlight_ass}\\3c&HFF0055&\\fscx128\\fscy90\\t(0,{ms_half},\\fscx96\\fscy112)\\t({ms_half},{ms_fast},\\fscx106\\fscy106\\3c{outline_ass})"
                    elif animation == "typewriter":
                        tag = f"\\alpha&H00&\\c{highlight_ass}\\fscx116\\fscy116\\t(0,{ms_fast},\\fscx102\\fscy102)"
                    elif animation == "dim_reveal":
                        tag = f"\\alpha&H00&\\c{highlight_ass}\\fscx114\\fscy114\\t(0,{ms_fast},\\fscx106\\fscy106)"
                    elif animation == "focus_blur":
                        tag = f"\\c{highlight_ass}\\blur9\\fscx120\\fscy120\\t(0,{ms_fast},\\blur0\\fscx106\\fscy106)"
                    elif animation == "zoom_drop":
                        tag = f"\\c{highlight_ass}\\fscx142\\fscy142\\alpha&H70&\\t(0,{ms_fast},\\fscx104\\fscy104\\alpha&H00&)"
                    elif animation == "letter_expand":
                        tag = f"\\c{highlight_ass}\\fsp5\\fscx112\\fscy108\\t(0,{ms_fast},\\fsp{spacing}\\fscx104\\fscy104)"
                    elif animation == "wave_bounce":
                        tag = f"\\c{highlight_ass}\\fscy126\\fscx110\\t(0,{ms_fast},\\fscy104\\fscx104)"
                    else:
                        # Classic pop & slide_up word emphasis
                        tag = f"\\c{highlight_ass}\\fscx116\\fscy116\\t(0,{ms_fast},\\fscx108\\fscy108)"
                    reset_tag = f"\\c{primary_ass}\\3c{outline_ass}\\bord{stroke_w}\\blur0\\frz0\\fsp{spacing}\\fscx100\\fscy100"
                    rendered_tokens.append(f"{{{tag}}}{txt}{{{reset_tag}}}")
                    box_tokens.append(txt)
                else:
                    rendered_tokens.append(txt)
                    box_tokens.append(txt)

            if animation == "slide_up" and active_idx == 0:
                pos_tag = f"\\an5\\move({target_x},{target_y + 22},{target_x},{target_y},0,{ms_fast})\\alpha&HAA&\\t(0,{ms_fast},\\alpha&H00&)"
            else:
                pos_tag = f"\\an5\\pos({target_x},{target_y})"
            if use_box:
                events.append(
                    f"Dialogue: 0,{_format_ass_time(w_start)},{_format_ass_time(w_end)},Box,,0,0,0,,{{{pos_tag}\\1a&HFF&}}" + " ".join(box_tokens)
                )
            line_text = f"{{{pos_tag}}}" + " ".join(rendered_tokens)
            events.append(
                f"Dialogue: 1,{_format_ass_time(w_start)},{_format_ass_time(w_end)},Default,,0,0,0,,{line_text}"
            )

    return header + "\n".join(events) + "\n"
