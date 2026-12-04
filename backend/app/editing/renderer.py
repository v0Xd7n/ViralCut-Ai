from __future__ import annotations

import textwrap
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from PIL import Image, ImageDraw, ImageFont

from app.audio.profanity import extract_profanity_mute_intervals
from app.captions.caption_engine import generate_ass_subtitles
from app.core.config import settings
from app.core.logging import logger
from app.services.preset_loader import get_aspect_ratios
from app.video.ffmpeg_service import ffmpeg_service


def resolve_output_dimensions(
    aspect_ratio: str,
    resolution: str = "1080p",
    custom_width: Optional[int] = None,
    custom_height: Optional[int] = None,
) -> Tuple[int, int]:
    if custom_width and custom_height:
        # Ensure even dimensions for H.264/H.265
        return (custom_width // 2) * 2, (custom_height // 2) * 2

    ratios = get_aspect_ratios()
    r_info = ratios.get(aspect_ratio)
    if r_info and resolution.lower() in r_info.get("resolutions", {}):
        w, h = r_info["resolutions"][resolution.lower()]
        return int(w), int(h)

    # Custom ratio string "W:H"
    base_map = {"720p": 720, "1080p": 1080, "1440p": 1440, "4k": 2160}
    short_side = base_map.get(resolution.lower(), 1080)
    try:
        wr, hr = [float(x) for x in aspect_ratio.split(":")]
    except Exception:
        wr, hr = 9.0, 16.0
    if wr <= hr:
        w = short_side
        h = int(round(short_side * (hr / wr)))
    else:
        h = short_side
        w = int(round(short_side * (wr / hr)))
    return (w // 2) * 2, (h // 2) * 2


def compute_smooth_face_crop_center(
    face_tracks: List[Dict[str, Any]],
    clip_start: float,
    clip_end: float,
) -> float:
    """Compute smoothed horizontal focus center (0.0..1.0) from tracked face coordinates."""
    xs: List[float] = []
    for ft in face_tracks:
        if clip_start <= ft.get("time", 0.0) <= clip_end and ft.get("faces"):
            xs.append(float(ft["faces"][0]["cx"]))
    if not xs:
        return 0.5
    return max(0.15, min(0.85, round(sum(xs) / len(xs), 3)))


def _compute_pane_crop_box(
    src_w: int,
    src_h: int,
    pane_w: int,
    pane_h: int,
    cx: float,
    cy: float,
    fw: float,
    fh: float,
    num_faces: int = 1,
    tight_facecam: bool = False,
    zoom: float = 1.0,
) -> Tuple[int, int, int, int]:
    """Compute distortion-free (crop_w, crop_h, x0, y0) centered on a speaker's head/shoulders."""
    pane_ar = pane_w / max(1, pane_h)
    zoom_val = max(0.5, min(3.5, float(zoom or 1.0)))
    if tight_facecam:
        # Tight corner/webcam zoom for gaming streams (zoom scales crop inversely: larger zoom = bigger face)
        desired_h = max(int(src_h * 0.30), int(fh * src_h * 2.15))
        crop_h = int(round(min(int(src_h * 0.50), desired_h) / zoom_val))
        crop_w = int(round(crop_h * pane_ar))
        max_w = int((src_w * 0.42) / max(0.75, zoom_val))
        if crop_w > max_w:
            crop_w = max_w
            crop_h = int(round(crop_w / pane_ar))
        if crop_w > src_w:
            crop_w = src_w
            crop_h = int(round(crop_w / pane_ar))
        if crop_h > src_h:
            crop_h = src_h
            crop_w = int(round(crop_h * pane_ar))
    else:
        max_w_ratio = 0.92 if num_faces <= 1 else (0.52 if num_faces == 2 else 0.44)
        max_crop_w = int(src_w * max_w_ratio)
        desired_h = int(src_h * (0.85 if num_faces <= 1 else 0.72))
        desired_h = max(desired_h, int(fh * src_h * 2.5))
        crop_h = int(round(min(src_h, desired_h) / zoom_val))
        crop_w = int(round(crop_h * pane_ar))

        if crop_w > max_crop_w and zoom_val >= 1.0:
            crop_w = max_crop_w
            crop_h = int(round(crop_w / pane_ar))
        if crop_h > src_h:
            crop_h = src_h
            crop_w = int(round(crop_h * pane_ar))
        if crop_w > src_w:
            crop_w = src_w
            crop_h = int(round(crop_w / pane_ar))

    crop_w = max(64, (crop_w // 2) * 2)
    crop_h = max(64, (crop_h // 2) * 2)

    center_px_x = cx * src_w
    center_px_y = (cy + fh * 0.12) * src_h
    x0 = int(round(max(0, min(src_w - crop_w, center_px_x - crop_w / 2))))
    y0 = int(round(max(0, min(src_h - crop_h, center_px_y - crop_h / 2))))
    return crop_w, crop_h, x0, y0


def _has_modern_yunet_tracks(tracks: List[Dict[str, Any]]) -> bool:
    for ft in tracks:
        faces = ft.get("faces") or []
        if faces and ("confidence" in faces[0] or faces[0].get("detector") == "yunet"):
            return True
    return False


def _pick_representative_faces(
    clip_tracks: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Aggregate persistent speaker heads across the clip without mixing camera-cut shots into fake 3rd speakers."""
    if not clip_tracks:
        return []

    # True simultaneous speaker count: require >=2 frames (or >=1 if short) actually showing K faces at once
    counts_per_frame = sorted([len(ft.get("faces", [])) for ft in clip_tracks if ft.get("faces")], reverse=True)
    if not counts_per_frame:
        return []
    simultaneous_cap = counts_per_frame[1] if len(counts_per_frame) >= 2 else counts_per_frame[0]
    simultaneous_cap = max(1, min(3, simultaneous_cap))

    # Prefer clustering from frames that actually show simultaneous speakers when simultaneous_cap >= 2
    target_frames = [ft for ft in clip_tracks if len(ft.get("faces", [])) >= simultaneous_cap] or clip_tracks

    clusters: List[Dict[str, Any]] = []
    for ft in target_frames:
        for f in ft.get("faces", []):
            conf = float(f.get("confidence", 0.8))
            lip = float(f.get("lip_activity", 0.0))
            matched = None
            for cl in clusters:
                if abs(cl["cx"] - f["cx"]) < 0.14 and abs(cl["cy"] - f["cy"]) < 0.14:
                    matched = cl
                    break
            if matched:
                n = matched["count"]
                matched["cx"] = (matched["cx"] * n + f["cx"]) / (n + 1)
                matched["cy"] = (matched["cy"] * n + f["cy"]) / (n + 1)
                matched["w"] = max(matched["w"], f.get("w", 0.12))
                matched["h"] = max(matched["h"], f.get("h", 0.18))
                matched["count"] += 1
                matched["score"] += conf + lip * 4.0
            else:
                clusters.append(
                    {
                        "cx": float(f["cx"]),
                        "cy": float(f["cy"]),
                        "w": float(f.get("w", 0.12)),
                        "h": float(f.get("h", 0.18)),
                        "count": 1,
                        "score": conf + lip * 4.0,
                    }
                )

    min_hits = 2 if len(target_frames) >= 4 else 1
    persistent = [c for c in clusters if c["count"] >= min_hits] or clusters
    persistent.sort(key=lambda c: c["score"], reverse=True)
    return persistent[:simultaneous_cap]


def _resolve_facecam_preset(
    preset: str,
    detected_faces: List[Dict[str, Any]],
    facecam_custom: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    preset_map = {
        "bottom_left": {"cx": 0.18, "cy": 0.78, "w": 0.14, "h": 0.22, "is_side_strip": False},
        "bottom_right": {"cx": 0.82, "cy": 0.78, "w": 0.14, "h": 0.22, "is_side_strip": False},
        "top_left": {"cx": 0.16, "cy": 0.20, "w": 0.14, "h": 0.22, "is_side_strip": False},
        "top_right": {"cx": 0.84, "cy": 0.20, "w": 0.14, "h": 0.22, "is_side_strip": False},
        "left_strip": {"cx": 0.14, "cy": 0.46, "w": 0.18, "h": 0.28, "is_side_strip": True},
        "right_strip": {"cx": 0.86, "cy": 0.46, "w": 0.18, "h": 0.28, "is_side_strip": True},
    }
    if preset == "custom" or (facecam_custom and facecam_custom.get("cx") is not None and facecam_custom.get("cy") is not None):
        cx = max(0.05, min(0.95, float((facecam_custom or {}).get("cx", 0.18))))
        cy = max(0.05, min(0.95, float((facecam_custom or {}).get("cy", 0.50))))
        zoom = max(0.5, min(3.5, float((facecam_custom or {}).get("zoom", 1.0))))
        return {"cx": cx, "cy": cy, "w": 0.15, "h": 0.24, "zoom": zoom, "is_side_strip": False}
    if preset in preset_map:
        z = max(0.5, min(3.5, float((facecam_custom or {}).get("zoom", 1.0))))
        return {**preset_map[preset], "zoom": z}
    if detected_faces:
        # Prefer larger persistent faces positioned in streamer webcam zones (edges/corners) over tiny gameplay NPCs
        def _cam_priority(f: Dict[str, Any]) -> float:
            cx, cy, fw = float(f.get("cx", 0.5)), float(f.get("cy", 0.5)), float(f.get("w", 0.08))
            in_edge_zone = 1.0 if (cx < 0.34 or cx > 0.66 or cy > 0.60 or cy < 0.28) else 0.0
            size_score = fw * 10.0 if fw >= 0.055 else fw * 2.0
            return in_edge_zone * 2.0 + size_score + float(f.get("score", 0.5))

        f = max(detected_faces, key=_cam_priority)
        is_strip = 0.34 <= f["cy"] <= 0.66 and (f["cx"] < 0.24 or f["cx"] > 0.76)
        z = max(0.5, min(3.5, float((facecam_custom or {}).get("zoom", 1.0))))
        return {**f, "zoom": z, "is_side_strip": is_strip}
    return {"cx": 0.18, "cy": 0.78, "w": 0.14, "h": 0.22, "zoom": 1.0, "is_side_strip": False}


def build_podcast_timeline_segments(
    src_w: int,
    src_h: int,
    out_w: int,
    out_h: int,
    clip_tracks: List[Dict[str, Any]],
    clip_start: float,
    clip_end: float,
    speed: float = 1.0,
) -> Dict[str, Any]:
    """Segment a clip into time intervals that auto-switch between single-person, 2-person, and 3-person layouts."""
    duration = max(0.5, (clip_end - clip_start) / max(0.25, speed))
    top_h = ((out_h // 2) // 2) * 2
    bot_h = out_h - top_h
    half_w = ((out_w // 2) // 2) * 2

    def _norm(cw: int, ch: int, x0: int, y0: int) -> Dict[str, float]:
        return {
            "x": round(x0 / max(1, src_w), 4),
            "y": round(y0 / max(1, src_h), 4),
            "w": round(cw / max(1, src_w), 4),
            "h": round(ch / max(1, src_h), 4),
            "px_x": x0, "px_y": y0, "px_w": cw, "px_h": ch,
        }

    in_range = [
        ft for ft in clip_tracks
        if clip_start - 0.5 <= float(ft.get("time", 0.0)) <= clip_end + 0.5 and ft.get("faces")
    ]
    if not in_range:
        return {"layout": "single", "segments": [{"start": 0.0, "end": round(duration, 2), "layout": "single"}], "detected_faces": []}

    # Build raw timeline points (rel_t, n_mode, faces)
    raw_pts: List[Tuple[float, str, List[Dict[str, Any]]]] = []
    for ft in in_range:
        rel_t = max(0.0, min(duration, (float(ft["time"]) - clip_start) / max(0.25, speed)))
        faces = ft["faces"]
        mode = "podcast_3" if len(faces) >= 3 else ("podcast_2" if len(faces) == 2 else "single")
        raw_pts.append((rel_t, mode, faces))

    # Group contiguous points of identical mode (and split single-speaker groups on camera cuts > 0.16)
    groups: List[Dict[str, Any]] = []
    for rel_t, mode, faces in raw_pts:
        if groups and groups[-1]["layout"] == mode:
            should_split_cut = (
                mode == "single"
                and abs(float(faces[0]["cx"]) - float(groups[-1].get("anchor_cx", faces[0]["cx"]))) > 0.16
            )
            if not should_split_cut:
                groups[-1]["tracks"].append({"time": rel_t, "faces": faces})
                groups[-1]["raw_end"] = rel_t
                continue
        groups.append(
            {
                "layout": mode,
                "anchor_cx": float(faces[0]["cx"]),
                "raw_start": rel_t,
                "raw_end": rel_t,
                "tracks": [{"time": rel_t, "faces": faces}],
            }
        )

    # Convert midpoint boundaries into contiguous [0, duration] intervals
    for i in range(len(groups)):
        groups[i]["start"] = 0.0 if i == 0 else round((groups[i - 1]["raw_end"] + groups[i]["raw_start"]) * 0.5, 2)
    for i in range(len(groups)):
        groups[i]["end"] = round(duration, 2) if i == len(groups) - 1 else groups[i + 1]["start"]

    # Suppress tiny < 0.75s flickers by merging only matching/nearby-position neighbors
    cleaned: List[Dict[str, Any]] = []
    for g in groups:
        if cleaned and (g["end"] - g["start"]) < 0.75 and len(groups) > 1:
            cleaned[-1]["end"] = g["end"]
            cleaned[-1]["tracks"].extend(g["tracks"])
        elif cleaned and cleaned[-1]["layout"] == g["layout"] and (
            g["layout"] != "single"
            or abs(float(g.get("anchor_cx", 0.5)) - float(cleaned[-1].get("anchor_cx", 0.5))) <= 0.16
        ):
            cleaned[-1]["end"] = g["end"]
            cleaned[-1]["tracks"].extend(g["tracks"])
        else:
            cleaned.append(g)
    if cleaned:
        cleaned[0]["start"] = 0.0
        cleaned[-1]["end"] = round(duration, 2)

    # Compute exact crop boxes for each segment
    p2_tracks_all: List[Dict[str, Any]] = []
    p3_tracks_all: List[Dict[str, Any]] = []
    segments_out: List[Dict[str, Any]] = []

    for g in cleaned:
        lay = g["layout"]
        trks = g["tracks"]
        if lay == "podcast_3":
            p3_tracks_all.extend(trks)
            rep = _pick_representative_faces(trks)
            if len(rep) >= 3:
                top_f = rep[0]
                bot_f = sorted(rep[1:3], key=lambda f: f["cx"])
                tw, th, tx0, ty0 = _compute_pane_crop_box(src_w, src_h, out_w, top_h, top_f["cx"], top_f["cy"], top_f["w"], top_f["h"], 3)
                bw1, bh1, bx1, by1 = _compute_pane_crop_box(src_w, src_h, half_w, bot_h, bot_f[0]["cx"], bot_f[0]["cy"], bot_f[0]["w"], bot_f[0]["h"], 3)
                bw2, bh2, bx2, by2 = _compute_pane_crop_box(src_w, src_h, out_w - half_w, bot_h, bot_f[1]["cx"], bot_f[1]["cy"], bot_f[1]["w"], bot_f[1]["h"], 3)
                segments_out.append({
                    "start": g["start"], "end": g["end"], "layout": "podcast_3",
                    "top": _norm(tw, th, tx0, ty0),
                    "bottom_left": _norm(bw1, bh1, bx1, by1),
                    "bottom_right": _norm(bw2, bh2, bx2, by2),
                })
                continue
            lay = "podcast_2" if len(rep) == 2 else "single"

        if lay == "podcast_2":
            p2_tracks_all.extend(trks)
            rep = _pick_representative_faces(trks)
            if len(rep) >= 2:
                f1, f2 = rep[0], rep[1]
                c1w, c1h, x1, y1 = _compute_pane_crop_box(src_w, src_h, out_w, top_h, f1["cx"], f1["cy"], f1["w"], f1["h"], 2)
                c2w, c2h, x2, y2 = _compute_pane_crop_box(src_w, src_h, out_w, bot_h, f2["cx"], f2["cy"], f2["w"], f2["h"], 2)
                segments_out.append({
                    "start": g["start"], "end": g["end"], "layout": "podcast_2",
                    "top": _norm(c1w, c1h, x1, y1),
                    "bottom": _norm(c2w, c2h, x2, y2),
                })
                continue

        # Single-person full-frame crop centered on the visible speaker
        avg_cx = sum(t["faces"][0]["cx"] for t in trks) / max(1, len(trks))
        avg_cy = sum(t["faces"][0]["cy"] for t in trks) / max(1, len(trks))
        avg_w = sum(t["faces"][0].get("w", 0.16) for t in trks) / max(1, len(trks))
        avg_h = sum(t["faces"][0].get("h", 0.25) for t in trks) / max(1, len(trks))
        sw, sh, sx0, sy0 = _compute_pane_crop_box(src_w, src_h, out_w, out_h, avg_cx, avg_cy, avg_w, avg_h, num_faces=1)
        segments_out.append({
            "start": g["start"], "end": g["end"], "layout": "single",
            "top": _norm(sw, sh, sx0, sy0),
        })

    # Also provide canonical composite boxes for FFmpeg overlay layers
    p2_boxes = None
    if p2_tracks_all:
        rep2 = _pick_representative_faces(p2_tracks_all)
        if len(rep2) >= 2:
            c1w, c1h, x1, y1 = _compute_pane_crop_box(src_w, src_h, out_w, top_h, rep2[0]["cx"], rep2[0]["cy"], rep2[0]["w"], rep2[0]["h"], 2)
            c2w, c2h, x2, y2 = _compute_pane_crop_box(src_w, src_h, out_w, bot_h, rep2[1]["cx"], rep2[1]["cy"], rep2[1]["w"], rep2[1]["h"], 2)
            p2_boxes = {"top": _norm(c1w, c1h, x1, y1), "bottom": _norm(c2w, c2h, x2, y2)}

    p3_boxes = None
    if p3_tracks_all:
        rep3 = _pick_representative_faces(p3_tracks_all)
        if len(rep3) >= 3:
            bf = sorted(rep3[1:3], key=lambda f: f["cx"])
            tw, th, tx0, ty0 = _compute_pane_crop_box(src_w, src_h, out_w, top_h, rep3[0]["cx"], rep3[0]["cy"], rep3[0]["w"], rep3[0]["h"], 3)
            bw1, bh1, bx1, by1 = _compute_pane_crop_box(src_w, src_h, half_w, bot_h, bf[0]["cx"], bf[0]["cy"], bf[0]["w"], bf[0]["h"], 3)
            bw2, bh2, bx2, by2 = _compute_pane_crop_box(src_w, src_h, out_w - half_w, bot_h, bf[1]["cx"], bf[1]["cy"], bf[1]["w"], bf[1]["h"], 3)
            p3_boxes = {"top": _norm(tw, th, tx0, ty0), "bottom_left": _norm(bw1, bh1, bx1, by1), "bottom_right": _norm(bw2, bh2, bx2, by2)}

    primary = segments_out[0] if segments_out else {"layout": "single"}
    return {
        "layout": primary["layout"],
        "top": primary.get("top"),
        "bottom": primary.get("bottom"),
        "bottom_left": primary.get("bottom_left"),
        "bottom_right": primary.get("bottom_right"),
        "segments": segments_out,
        "p2_boxes": p2_boxes,
        "p3_boxes": p3_boxes,
    }


def build_smart_crop_timeline_segments(
    src_w: int,
    src_h: int,
    out_w: int,
    out_h: int,
    face_tracks: List[Dict[str, Any]],
    clip_start: float,
    clip_end: float,
    speed: float = 1.0,
) -> Dict[str, Any]:
    """Build exact normalized [0..1] per-segment crop boxes for live smart_crop preview matching FFmpeg."""
    duration = max(0.5, (clip_end - clip_start) / max(0.25, speed))
    out_ar = out_w / max(1, out_h)
    crop_h = src_h
    crop_w = int(round(crop_h * out_ar))
    if crop_w > src_w:
        crop_w = src_w
        crop_h = int(round(crop_w / out_ar))
    crop_w = max(64, (crop_w // 2) * 2)
    crop_h = max(64, (crop_h // 2) * 2)

    def _box_for(cx: float, cy: float) -> Dict[str, float]:
        cx_c = max(0.05, min(0.95, cx))
        cy_c = max(0.15, min(0.80, cy))
        x0 = int(round(max(0, min(src_w - crop_w, cx_c * src_w - crop_w / 2))))
        y0 = int(round(max(0, min(src_h - crop_h, cy_c * src_h - crop_h / 2))))
        return {
            "x": round(x0 / max(1, src_w), 4),
            "y": round(y0 / max(1, src_h), 4),
            "w": round(crop_w / max(1, src_w), 4),
            "h": round(crop_h / max(1, src_h), 4),
            "px_x": x0, "px_y": y0, "px_w": crop_w, "px_h": crop_h,
        }

    pts: List[Tuple[float, float, float]] = []
    for ft in face_tracks:
        t_abs = float(ft.get("time", 0.0))
        if clip_start - 0.5 <= t_abs <= clip_end + 0.5 and ft.get("faces"):
            rel_t = max(0.0, min(duration, (t_abs - clip_start) / max(0.25, speed)))
            f0 = ft["faces"][0]
            pts.append((rel_t, float(f0["cx"]), float(f0.get("cy", 0.42))))

    if not pts:
        fallback = _box_for(0.5, 0.45)
        return {
            "layout": "single",
            "top": fallback,
            "segments": [{"start": 0.0, "end": round(duration, 2), "layout": "single", "top": fallback}],
            "detected_faces": [],
        }

    groups: List[Dict[str, Any]] = []
    for rel_t, cx, cy in pts:
        if groups and abs(cx - groups[-1]["anchor_cx"]) <= 0.12:
            groups[-1]["cxs"].append(cx)
            groups[-1]["cys"].append(cy)
            groups[-1]["raw_end"] = rel_t
        else:
            groups.append({"anchor_cx": cx, "cxs": [cx], "cys": [cy], "raw_start": rel_t, "raw_end": rel_t})

    for i in range(len(groups)):
        groups[i]["start"] = 0.0 if i == 0 else round((groups[i - 1]["raw_end"] + groups[i]["raw_start"]) * 0.5, 2)
    for i in range(len(groups)):
        groups[i]["end"] = round(duration, 2) if i == len(groups) - 1 else groups[i + 1]["start"]

    segs_out: List[Dict[str, Any]] = []
    for g in groups:
        avg_cx = sum(g["cxs"]) / len(g["cxs"])
        avg_cy = sum(g["cys"]) / len(g["cys"])
        segs_out.append({
            "start": g["start"],
            "end": g["end"],
            "layout": "single",
            "top": _box_for(avg_cx, avg_cy),
        })

    return {
        "layout": "single",
        "top": segs_out[0]["top"],
        "segments": segs_out,
        "detected_faces": _pick_representative_faces(face_tracks),
    }


def compute_split_layout_boxes(
    src_w: int,
    src_h: int,
    out_w: int,
    out_h: int,
    framing_mode: str,
    face_tracks: List[Dict[str, Any]],
    clip_start: float,
    clip_end: float,
    facecam_preset: str = "auto",
    facecam_custom: Optional[Dict[str, Any]] = None,
    facecam_split_pct: float = 33.0,
) -> Dict[str, Any]:
    """Compute exact normalized [0..1] crop boxes for backend FFmpeg and frontend live split preview."""
    rep_faces = _pick_representative_faces(face_tracks)
    top_h = ((out_h // 2) // 2) * 2
    bot_h = out_h - top_h
    half_w = ((out_w // 2) // 2) * 2

    def _norm(cw: int, ch: int, x0: int, y0: int) -> Dict[str, float]:
        return {
            "x": round(x0 / max(1, src_w), 4),
            "y": round(y0 / max(1, src_h), 4),
            "w": round(cw / max(1, src_w), 4),
            "h": round(ch / max(1, src_h), 4),
            "px_x": x0, "px_y": y0, "px_w": cw, "px_h": ch,
        }

    if framing_mode == "gaming_split":
        # Gaming / ScreenShare Split: Customizable top facecam height (default 33%) + full-bleed gameplay bottom
        split_pct = max(20.0, min(60.0, float(facecam_split_pct or 33.0)))
        g_top_h = ((int(out_h * (split_pct / 100.0))) // 2) * 2
        g_bot_h = out_h - g_top_h
        cam = _resolve_facecam_preset(facecam_preset, rep_faces, facecam_custom=facecam_custom)
        cam_zoom = float(cam.get("zoom", 1.0))
        cw, ch, x0, y0 = _compute_pane_crop_box(
            src_w, src_h, out_w, g_top_h,
            cam["cx"], cam["cy"], cam.get("w", 0.14), cam.get("h", 0.22),
            num_faces=2, tight_facecam=not cam.get("is_side_strip", False), zoom=cam_zoom,
        )
        if cam.get("is_side_strip") and cam["cx"] < 0.28:
            gx0 = int(src_w * min(0.30, cam["cx"] + cam.get("w", 0.18) * 0.7))
            avail_w, avail_h, gy0 = ((src_w - gx0) // 2) * 2, (src_h // 2) * 2, 0
        elif cam.get("is_side_strip") and cam["cx"] > 0.72:
            gx0, gy0 = 0, 0
            avail_w, avail_h = (int(src_w * max(0.70, cam["cx"] - cam.get("w", 0.18) * 0.7)) // 2) * 2, (src_h // 2) * 2
        else:
            gx0, gy0, avail_w, avail_h = 0, 0, (src_w // 2) * 2, (src_h // 2) * 2

        # Center-crop gameplay to match g_bot_h aspect ratio (fill edge-to-edge, zero black bars!)
        bot_ar = out_w / max(1, g_bot_h)
        g_crop_h = avail_h
        g_crop_w = int(round(g_crop_h * bot_ar))
        if g_crop_w > avail_w:
            g_crop_w = avail_w
            g_crop_h = int(round(g_crop_w / bot_ar))
        g_crop_w = max(64, (g_crop_w // 2) * 2)
        g_crop_h = max(64, (g_crop_h // 2) * 2)
        gx_center = gx0 + (avail_w - g_crop_w) // 2
        gy_center = gy0 + (avail_h - g_crop_h) // 2

        return {
            "layout": "gaming_split",
            "top_pct": round(split_pct, 1),
            "bot_pct": round(100.0 - split_pct, 1),
            "facecam_cx": round(float(cam["cx"]), 4),
            "facecam_cy": round(float(cam["cy"]), 4),
            "facecam_zoom": round(cam_zoom, 2),
            "top": _norm(cw, ch, x0, y0),
            "bottom": _norm(g_crop_w, g_crop_h, gx_center, gy_center),
            "detected_faces": rep_faces,
        }

    if framing_mode == "podcast_split":
        return build_podcast_timeline_segments(
            src_w, src_h, out_w, out_h, face_tracks, clip_start, clip_end, speed=1.0
        )

    if framing_mode == "smart_crop":
        return build_smart_crop_timeline_segments(
            src_w, src_h, out_w, out_h, face_tracks, clip_start, clip_end, speed=1.0
        )

    return {"layout": "single", "detected_faces": rep_faces}


def build_dynamic_head_crop_expr(
    face_tracks: List[Dict[str, Any]],
    clip_start: float,
    clip_end: float,
    speed: float = 1.0,
) -> Tuple[str, str]:
    """Build smooth piecewise-linear FFmpeg crop center expressions (cx(t), cy(t)) tracking the talking head."""
    pts: List[Tuple[float, float, float]] = []
    for ft in face_tracks:
        t_abs = float(ft.get("time", 0.0))
        if clip_start - 0.5 <= t_abs <= clip_end + 0.5 and ft.get("faces"):
            rel_t = max(0.0, (t_abs - clip_start) / max(0.25, speed))
            face = ft["faces"][0]
            cx = max(0.05, min(0.95, float(face["cx"])))
            cy = max(0.15, min(0.80, float(face.get("cy", 0.42))))
            pts.append((round(rel_t, 2), round(cx, 3), round(cy, 3)))

    if not pts:
        return "0.500", "0.450"

    # Merge nearby points that barely moved (< 4% horizontal shift) to keep pans smooth and jitter-free
    smoothed: List[Tuple[float, float, float]] = [pts[0]]
    for t_val, cx, cy in pts[1:]:
        pt_prev_t, prev_cx, prev_cy = smoothed[-1]
        if abs(cx - prev_cx) >= 0.04 or abs(cy - prev_cy) >= 0.06 or (t_val - pt_prev_t) >= 2.5:
            # Exponential smoothing for small drift, direct transition for speaker switch
            if abs(cx - prev_cx) < 0.12:
                cx = round(prev_cx * 0.4 + cx * 0.6, 3)
            smoothed.append((t_val, cx, cy))

    # Downsample if needed so FFmpeg filtergraph stays compact
    if len(smoothed) > 22:
        step = max(1, len(smoothed) // 20)
        smoothed = smoothed[::step] + [smoothed[-1]]

    if len(smoothed) == 1:
        return f"{smoothed[0][1]:.3f}", f"{smoothed[0][2]:.3f}"

    def _build_piecewise(vals: List[Tuple[float, float]]) -> str:
        # Build nested if(lt(t, t_{i+1}), lerp, ...)
        expr = f"{vals[-1][1]:.3f}"
        for i in range(len(vals) - 2, -1, -1):
            t0, v0 = vals[i]
            t1, v1 = vals[i + 1]
            dt = max(0.05, t1 - t0)
            # Snap fast on hard camera cuts (>= 0.18 shift) and pan smoothly on small speaker movement
            pan_win = 0.14 if abs(v1 - v0) >= 0.18 else 0.50
            pan_start = max(t0, t1 - pan_win)
            if abs(v1 - v0) < 0.01:
                seg_expr = f"{v0:.3f}"
            else:
                p_dt = max(0.05, t1 - pan_start)
                seg_expr = (
                    f"if(lt(t\\,{pan_start:.2f})\\,{v0:.3f}\\,"
                    f"{v0:.3f}+({v1 - v0:.4f})*(t-{pan_start:.2f})/{p_dt:.2f})"
                )
            expr = f"if(lt(t\\,{t1:.2f})\\,{seg_expr}\\,{expr})"
        return expr

    cx_expr = _build_piecewise([(t, cx) for t, cx, _ in smoothed])
    cy_expr = _build_piecewise([(t, cy) for t, _, cy in smoothed])
    return cx_expr, cy_expr


def render_title_banner_png(
    title_text: str,
    canvas_w: int,
    canvas_h: int,
    aspect_ratio: str,
    title_cfg: Dict[str, Any],
    output_png: Path,
) -> Optional[Path]:
    """Render adaptive crisp RGBA title overlay positioned for the target aspect ratio."""
    text = (title_text or "").strip()
    if not text or title_cfg.get("enabled") is False:
        return None

    ratios = get_aspect_ratios()
    r_info = ratios.get(aspect_ratio, ratios.get("9:16", {}))
    default_reg = r_info.get("title_region", {"x": 0.08, "y": 0.12, "w": 0.84, "h": 0.12})

    img = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    font_size = max(24, int(float(title_cfg.get("font_size", 46)) * (canvas_w / 1080.0)))
    font = None
    for candidate in [
        "C:/Windows/Fonts/arialbd.ttf",
        "C:/Windows/Fonts/segoeui.ttf",
        "C:/Windows/Fonts/arial.ttf",
    ]:
        if Path(candidate).is_file():
            try:
                font = ImageFont.truetype(candidate, font_size)
                break
            except Exception:
                pass
    if font is None:
        font = ImageFont.load_default()

    auto_place = title_cfg.get("auto_placement", True)
    box_x = int(canvas_w * (default_reg["x"] if auto_place else float(title_cfg.get("x", default_reg["x"]))))
    box_y = int(canvas_h * (default_reg["y"] if auto_place else float(title_cfg.get("y", default_reg["y"]))))
    box_w = int(canvas_w * float(title_cfg.get("w", default_reg["w"])))

    wrapped = textwrap.wrap(text, width=max(14, int(box_w / max(12, font_size * 0.56))))[:3]
    text_block = "\n".join(wrapped)
    bbox = draw.multiline_textbbox((0, 0), text_block, font=font, align="center", spacing=6)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]

    pad_x, pad_y = int(font_size * 0.45), int(font_size * 0.3)
    align = title_cfg.get("alignment", "center")
    if align == "left":
        rect_x = box_x
    elif align == "right":
        rect_x = max(20, box_x + box_w - tw - pad_x * 2)
    else:
        rect_x = max(20, int(box_x + (box_w - tw) * 0.5 - pad_x))
    rect_y = max(16, box_y)

    if title_cfg.get("show_background", True):
        bg_hex = str(title_cfg.get("background_color", "#0F172A")).lstrip("#")
        bg_rgb = tuple(int(bg_hex[i : i + 2], 16) for i in (0, 2, 4)) if len(bg_hex) == 6 else (15, 23, 42)
        bg_alpha = int(float(title_cfg.get("background_opacity", 0.78)) * 255)
        draw.rounded_rectangle(
            [rect_x, rect_y, rect_x + tw + pad_x * 2, rect_y + th + pad_y * 2],
            radius=14,
            fill=(*bg_rgb, bg_alpha),
        )

    fg_hex = str(title_cfg.get("color", "#FFFFFF")).lstrip("#")
    fg_rgb = tuple(int(fg_hex[i : i + 2], 16) for i in (0, 2, 4)) if len(fg_hex) == 6 else (255, 255, 255)
    draw.multiline_text(
        (rect_x + pad_x, rect_y + pad_y),
        text_block,
        font=font,
        fill=(*fg_rgb, 255),
        align=align if align in ("left", "center", "right") else "center",
        spacing=6,
        stroke_width=2,
        stroke_fill=(0, 0, 0, 220),
    )

    output_png.parent.mkdir(parents=True, exist_ok=True)
    img.save(output_png, format="PNG")
    return output_png


def _ffmpeg_escape_filter_path(p: Path) -> str:
    s = p.resolve().as_posix()
    # Escape special FFmpeg filtergraph characters (colon, comma, brackets, semicolon, apostrophe)
    if len(s) >= 2 and s[1] == ":":
        s = s[0] + "\\:" + s[2:]
    for ch in (",", ";", "[", "]"):
        s = s.replace(ch, f"\\{ch}")
    return s.replace("'", "\\'")


def render_editing_project(
    source_video_path: Path,
    source_width: int,
    source_height: int,
    has_audio: bool,
    clip_start: float,
    clip_end: float,
    edit_cfg: Dict[str, Any],
    transcript_segments: List[Dict[str, Any]],
    face_tracks: List[Dict[str, Any]],
    output_path: Path,
    resolution: str = "1080p",
    custom_width: Optional[int] = None,
    custom_height: Optional[int] = None,
    codec: str = "h264",
    fps: float = 30.0,
    video_bitrate: str = "8M",
    audio_bitrate: str = "192k",
    audio_normalize: bool = True,
    music_file_path: Optional[Path] = None,
    meme_overlays: Optional[List[Dict[str, Any]]] = None,
    on_progress: Optional[Callable[[float, str], None]] = None,
    cancel_check: Optional[Callable[[], bool]] = None,
) -> Path:
    """Compile non-destructive edit graph into a single FFmpeg render pass without stretching."""
    aspect_ratio = str(edit_cfg.get("aspect_ratio", "9:16"))
    out_w, out_h = resolve_output_dimensions(aspect_ratio, resolution, custom_width, custom_height)
    duration = max(0.5, clip_end - clip_start)

    speed = max(0.25, min(4.0, float(edit_cfg.get("speed", 1.0))))
    effective_dur = duration / speed

    # Use pure alphanumeric temp dir so titles with commas/apostrophes never break FFmpeg filtergraphs
    work_dir = settings.cache_dir / f"render_{uuid.uuid4().hex[:12]}"
    work_dir.mkdir(parents=True, exist_ok=True)

    caption_cfg = dict(edit_cfg.get("captions") or {})
    caption_cfg["speed"] = speed
    audio_cfg_for_cap = edit_cfg.get("audio") or {}
    if "censor_profanity" not in caption_cfg:
        caption_cfg["censor_profanity"] = audio_cfg_for_cap.get("censor_profanity", True)
    if "custom_profanity_words" not in caption_cfg:
        caption_cfg["custom_profanity_words"] = audio_cfg_for_cap.get("custom_profanity_words", [])
    framing_mode_for_cap = str(edit_cfg.get("framing_mode", "smart_crop"))
    if framing_mode_for_cap == "gaming_split":
        split_pct_cap = max(20.0, min(60.0, float(edit_cfg.get("facecam_split_pct", 33.0))))
        caption_cfg["seam_ratio"] = round(split_pct_cap / 100.0 + 0.005, 3)
        if caption_cfg.get("position") in (None, "", "auto"):
            caption_cfg["position"] = "gaming_seam"
    elif framing_mode_for_cap == "podcast_split" and caption_cfg.get("position") in (None, "", "auto"):
        caption_cfg["position"] = "center"
    ass_path: Optional[Path] = None
    if caption_cfg.get("enabled", True) and transcript_segments:
        ass_text = generate_ass_subtitles(
            segments=transcript_segments,
            clip_start=clip_start,
            clip_end=clip_end,
            canvas_width=out_w,
            canvas_height=out_h,
            aspect_ratio=aspect_ratio,
            preset_id=caption_cfg.get("preset_id", "yellow_highlighted"),
            overrides=caption_cfg,
        )
        ass_path = work_dir / "captions.ass"
        ass_path.write_text(ass_text, encoding="utf-8")

    # Title overlay is disabled by default (per user preference: no title banner on video)
    title_cfg = edit_cfg.get("title") or {}
    title_png: Optional[Path] = None
    if title_cfg.get("enabled") is True:
        title_png = render_title_banner_png(
            title_text=str(title_cfg.get("text", "")),
            canvas_w=out_w,
            canvas_h=out_h,
            aspect_ratio=aspect_ratio,
            title_cfg=title_cfg,
            output_png=work_dir / "title_overlay.png",
        )

    inputs: List[str] = ["-ss", f"{max(0.0, clip_start):.3f}", "-t", f"{duration:.3f}", "-i", str(source_video_path)]
    next_input_idx = 1

    title_input_idx: Optional[int] = None
    if title_png and title_png.is_file():
        inputs.extend(["-loop", "1", "-t", f"{effective_dur:.3f}", "-i", str(title_png)])
        title_input_idx = next_input_idx
        next_input_idx += 1

    approved_memes = [
        m for m in (meme_overlays or []) if m.get("approved") and m.get("asset_path") and Path(m["asset_path"]).is_file()
    ]
    meme_input_indices: List[Tuple[int, Dict[str, Any]]] = []
    for m in approved_memes:
        m_path = Path(m["asset_path"])
        if m_path.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"):
            inputs.extend(["-loop", "1", "-t", f"{effective_dur:.3f}", "-i", str(m_path)])
        else:
            inputs.extend(["-stream_loop", "-1", "-t", f"{effective_dur:.3f}", "-i", str(m_path)])
        meme_input_indices.append((next_input_idx, m))
        next_input_idx += 1

    music_input_idx: Optional[int] = None
    if music_file_path and music_file_path.is_file():
        music_offset = max(0.0, float((edit_cfg.get("audio") or {}).get("music_offset", 0.0)))
        inputs.extend(["-stream_loop", "-1", "-ss", f"{music_offset:.3f}", "-t", f"{effective_dur:.3f}", "-i", str(music_file_path)])
        music_input_idx = next_input_idx
        next_input_idx += 1

    # Video composition filtergraph (never stretches source!)
    filter_parts: List[str] = []
    effects_cfg = edit_cfg.get("effects") or {}
    brightness = max(-0.5, min(0.5, float(effects_cfg.get("brightness", 0.0))))
    contrast = max(0.5, min(2.0, float(effects_cfg.get("contrast", 1.0))))
    saturation = max(0.0, min(2.0, float(effects_cfg.get("saturation", 1.0))))
    if effects_cfg.get("black_and_white"):
        saturation = 0.0

    color_grade = str(effects_cfg.get("color_grade") or "none").strip().lower()
    clarity = max(0.0, min(1.0, float(effects_cfg.get("clarity", 0.55 if effects_cfg.get("sharpen") else 0.0))))
    glow = max(0.0, min(1.0, float(effects_cfg.get("glow", 0.0))))
    chromatic_ab = max(0.0, min(1.0, float(effects_cfg.get("chromatic_aberration", 0.0))))
    film_grain = max(0.0, min(1.0, float(effects_cfg.get("film_grain", 0.0))))
    camera_motion = str(effects_cfg.get("camera_motion") or "none").strip().lower()
    hook_flash = bool(effects_cfg.get("hook_flash", False))
    letterbox = bool(effects_cfg.get("letterbox", False))

    pre_filters = []
    if abs(speed - 1.0) > 0.01:
        pre_filters.append(f"setpts={1.0 / speed:.4f}*PTS")

    grade_map = {
        "teal_orange": "colorbalance=rs=-0.08:gs=-0.01:bs=0.10:rm=-0.02:bm=0.03:rh=0.12:gh=0.04:bh=-0.09",
        "moody_dark": "eq=contrast=1.12:brightness=-0.03:saturation=0.86,colorbalance=rs=-0.06:gs=-0.02:bs=0.08:rh=-0.02:bh=0.06",
        "warm_luxury": "colorbalance=rs=0.05:gs=0.02:bs=-0.05:rm=0.04:gm=0.01:bm=-0.04:rh=0.11:gh=0.06:bh=-0.07",
        "vibrant_pop": "eq=contrast=1.10:saturation=1.24,colorbalance=rs=-0.02:gs=0.01:bs=0.04:rh=0.04:gh=0.03:bh=-0.02",
        "cyber_neon": "eq=contrast=1.14:saturation=1.28,colorbalance=rs=0.04:gs=-0.06:bs=0.14:rh=0.10:gh=-0.05:bh=0.12",
        "vintage_film": "eq=contrast=0.94:brightness=0.03:saturation=0.82,colorbalance=rs=0.07:gs=0.03:bs=-0.06:rh=0.08:gh=0.04:bh=-0.08",
    }
    pre_filters.append(f"eq=brightness={brightness:.2f}:contrast={contrast:.2f}:saturation={saturation:.2f}")
    if color_grade in grade_map and not effects_cfg.get("black_and_white"):
        pre_filters.append(grade_map[color_grade])
    if clarity > 0.01 or effects_cfg.get("sharpen"):
        sharp_amt = round(0.45 + clarity * 1.15, 2)
        pre_filters.append(f"unsharp=5:5:{sharp_amt}:5:5:0.0")
    if chromatic_ab > 0.02:
        px_shift = max(1, int(round(chromatic_ab * 7)))
        pre_filters.append(f"rgbashift=rh={px_shift}:bh={-px_shift}:rv=1:bv=-1")
    if film_grain > 0.02:
        grain_str = max(2, int(round(film_grain * 18)))
        pre_filters.append(f"noise=alls={grain_str}:allf=t+u")
    if effects_cfg.get("vignette"):
        pre_filters.append("vignette=angle=PI/4")

    if glow > 0.02:
        sigma = int(round(12 + glow * 16))
        bloom_op = round(0.12 + glow * 0.38, 2)
        filter_parts.append(f"[0:v]{','.join(pre_filters)},split=2[v_ae_base][v_ae_g0]")
        filter_parts.append(f"[v_ae_g0]gblur=sigma={sigma},eq=brightness=-0.10:contrast=1.25[v_ae_glow]")
        filter_parts.append(f"[v_ae_base][v_ae_glow]blend=all_mode=screen:all_opacity={bloom_op}[v_prep]")
    else:
        filter_parts.append(f"[0:v]{','.join(pre_filters)}[v_prep]")

    framing_mode = str(edit_cfg.get("framing_mode", "smart_crop"))  # smart_crop | gaming_split | podcast_split | fit | split_screen
    bg_cfg = edit_cfg.get("background") or {}
    bg_mode = str(bg_cfg.get("mode", "blurred_video"))
    blur_sigma = max(4, min(45, int(bg_cfg.get("blur_intensity", 20))))

    if framing_mode in ("gaming_split", "podcast_split"):
        from app.ai.vision.visual_analyzer import visual_analyzer

        clip_tracks = [
            ft for ft in face_tracks if clip_start - 0.5 <= float(ft.get("time", 0.0)) <= clip_end + 0.5 and ft.get("faces")
        ]
        if not _has_modern_yunet_tracks(clip_tracks) or len(clip_tracks) < max(3, int(duration / 1.5)):
            dense_tracks = visual_analyzer.track_clip_heads(source_video_path, clip_start, clip_end, interval_sec=0.4)
            if dense_tracks:
                clip_tracks = dense_tracks

        facecam_preset = str(edit_cfg.get("facecam_preset", "auto"))
        facecam_custom = edit_cfg.get("facecam_custom")
        facecam_split_pct = float(edit_cfg.get("facecam_split_pct", 33.0))
        boxes = compute_split_layout_boxes(
            source_width, source_height, out_w, out_h,
            framing_mode, clip_tracks, clip_start, clip_end,
            facecam_preset=facecam_preset,
            facecam_custom=facecam_custom,
            facecam_split_pct=facecam_split_pct,
        )
        top_h = ((out_h // 2) // 2) * 2
        bot_h = out_h - top_h
        half_w = ((out_w // 2) // 2) * 2

        if boxes["layout"] == "gaming_split":
            t_b, b_b = boxes["top"], boxes["bottom"]
            g_top_h = ((int(out_h * (float(boxes.get("top_pct", 33.0)) / 100.0))) // 2) * 2
            g_bot_h = out_h - g_top_h
            filter_parts.append(
                f"[v_prep]split=2[v_cam_in][v_game_in];"
                f"[v_cam_in]crop={t_b['px_w']}:{t_b['px_h']}:{t_b['px_x']}:{t_b['px_y']},scale={out_w}:{g_top_h}[v_top];"
                f"[v_game_in]crop={b_b['px_w']}:{b_b['px_h']}:{b_b['px_x']}:{b_b['px_y']},scale={out_w}:{g_bot_h}[v_bot];"
                f"[v_top][v_bot]vstack=inputs=2[v_comp]"
            )
            v_cur = "[v_comp]"

        elif framing_mode == "podcast_split":
            # Auto-switching per-segment layout: 1-person full screen <-> 2-person stacked <-> 3-person split
            segs_layout = boxes.get("segments") or []
            p2_intervals = [s for s in segs_layout if s["layout"] == "podcast_2"]
            p3_intervals = [s for s in segs_layout if s["layout"] == "podcast_3"]
            p2_boxes = boxes.get("p2_boxes")
            p3_boxes = boxes.get("p3_boxes")

            cx_expr, cy_expr = build_dynamic_head_crop_expr(clip_tracks, clip_start, clip_end, speed=speed)

            split_inputs = ["[v_single_in]"]
            if p2_intervals and p2_boxes:
                split_inputs.append("[v_p2_src]")
            if p3_intervals and p3_boxes:
                split_inputs.append("[v_p3_src]")

            if len(split_inputs) == 1:
                filter_parts.append(
                    f"[v_prep]scale={out_w}:{out_h}:force_original_aspect_ratio=increase,"
                    f"crop={out_w}:{out_h}:'max(0\\,min(iw-{out_w}\\,iw*({cx_expr})-{out_w}/2))':'max(0\\,min(ih-{out_h}\\,ih*({cy_expr})-{out_h}/2))'[v_comp]"
                )
                v_cur = "[v_comp]"
            else:
                filter_parts.append(f"[v_prep]split={len(split_inputs)}{''.join(split_inputs)}")
                filter_parts.append(
                    f"[v_single_in]scale={out_w}:{out_h}:force_original_aspect_ratio=increase,"
                    f"crop={out_w}:{out_h}:'max(0\\,min(iw-{out_w}\\,iw*({cx_expr})-{out_w}/2))':'max(0\\,min(ih-{out_h}\\,ih*({cy_expr})-{out_h}/2))'[v_base]"
                )
                v_cur = "[v_base]"

                if p2_intervals and p2_boxes:
                    t_b, b_b = p2_boxes["top"], p2_boxes["bottom"]
                    en_p2 = "+".join(f"between(t\\,{s['start']:.2f}\\,{s['end']:.2f})" for s in p2_intervals)
                    filter_parts.append(
                        f"[v_p2_src]split=2[v_p2_1][v_p2_2];"
                        f"[v_p2_1]crop={t_b['px_w']}:{t_b['px_h']}:{t_b['px_x']}:{t_b['px_y']},scale={out_w}:{top_h}[v_p2_t];"
                        f"[v_p2_2]crop={b_b['px_w']}:{b_b['px_h']}:{b_b['px_x']}:{b_b['px_y']},scale={out_w}:{bot_h}[v_p2_b];"
                        f"[v_p2_t][v_p2_b]vstack=inputs=2[v_p2];"
                        f"{v_cur}[v_p2]overlay=0:0:enable='{en_p2}'[v_after_p2]"
                    )
                    v_cur = "[v_after_p2]"

                if p3_intervals and p3_boxes:
                    t_b, bl_b, br_b = p3_boxes["top"], p3_boxes["bottom_left"], p3_boxes["bottom_right"]
                    en_p3 = "+".join(f"between(t\\,{s['start']:.2f}\\,{s['end']:.2f})" for s in p3_intervals)
                    filter_parts.append(
                        f"[v_p3_src]split=3[v_p3_1][v_p3_2][v_p3_3];"
                        f"[v_p3_1]crop={t_b['px_w']}:{t_b['px_h']}:{t_b['px_x']}:{t_b['px_y']},scale={out_w}:{top_h}[v_p3_t];"
                        f"[v_p3_2]crop={bl_b['px_w']}:{bl_b['px_h']}:{bl_b['px_x']}:{bl_b['px_y']},scale={half_w}:{bot_h}[v_p3_bl];"
                        f"[v_p3_3]crop={br_b['px_w']}:{br_b['px_h']}:{br_b['px_x']}:{br_b['px_y']},scale={out_w - half_w}:{bot_h}[v_p3_br];"
                        f"[v_p3_bl][v_p3_br]hstack=inputs=2[v_p3_bot];"
                        f"[v_p3_t][v_p3_bot]vstack=inputs=2[v_p3];"
                        f"{v_cur}[v_p3]overlay=0:0:enable='{en_p3}'[v_after_p3]"
                    )
                    v_cur = "[v_after_p3]"

        else:
            # Single speaker fallback -> smooth active head tracking
            cx_expr, cy_expr = build_dynamic_head_crop_expr(clip_tracks, clip_start, clip_end, speed=speed)
            filter_parts.append(
                f"[v_prep]scale={out_w}:{out_h}:force_original_aspect_ratio=increase,"
                f"crop={out_w}:{out_h}:'max(0\\,min(iw-{out_w}\\,iw*({cx_expr})-{out_w}/2))':'max(0\\,min(ih-{out_h}\\,ih*({cy_expr})-{out_h}/2))'[v_comp]"
            )
            v_cur = "[v_comp]"

    elif framing_mode in ("fit", "split_screen"):
        # Preserve full horizontal frame inside canvas with chosen background
        if bg_mode == "solid_white":
            filter_parts.append(f"color=c=white:s={out_w}x{out_h}:d={effective_dur:.3f}[v_bg]")
        elif bg_mode == "solid_black":
            filter_parts.append(f"color=c=black:s={out_w}x{out_h}:d={effective_dur:.3f}[v_bg]")
        elif bg_mode == "sharp_video":
            filter_parts.append(
                f"[v_prep]split=2[v_fg_in][v_bg_in];"
                f"[v_bg_in]scale={out_w}:{out_h}:force_original_aspect_ratio=increase,crop={out_w}:{out_h}[v_bg]"
            )
        else:
            filter_parts.append(
                f"[v_prep]split=2[v_fg_in][v_bg_in];"
                f"[v_bg_in]scale={out_w}:{out_h}:force_original_aspect_ratio=increase,crop={out_w}:{out_h},gblur=sigma={blur_sigma}[v_bg]"
            )

        if bg_mode in ("solid_white", "solid_black"):
            filter_parts.append(f"[v_prep]scale={out_w}:{out_h}:force_original_aspect_ratio=decrease[v_fg]")
        else:
            filter_parts.append(f"[v_fg_in]scale={out_w}:{out_h}:force_original_aspect_ratio=decrease[v_fg]")
        filter_parts.append(f"[v_bg][v_fg]overlay=(W-w)/2:(H-h)/2[v_comp]")
        v_cur = "[v_comp]"
    else:
        # Dynamic active-speaker head-tracked crop over time without distortion
        from app.ai.vision.visual_analyzer import visual_analyzer

        clip_tracks = [
            ft for ft in face_tracks if clip_start - 0.5 <= float(ft.get("time", 0.0)) <= clip_end + 0.5 and ft.get("faces")
        ]
        # Run dense 0.4s active-speaker head tracking whenever cached tracks are legacy or sparse (< ~1.2 samples/sec)
        if not _has_modern_yunet_tracks(clip_tracks) or len(clip_tracks) < max(4, int(duration / 0.8)):
            dense_tracks = visual_analyzer.track_clip_heads(source_video_path, clip_start, clip_end, interval_sec=0.4)
            if dense_tracks:
                clip_tracks = dense_tracks

        cx_expr, cy_expr = build_dynamic_head_crop_expr(clip_tracks, clip_start, clip_end, speed=speed)
        filter_parts.append(
            f"[v_prep]scale={out_w}:{out_h}:force_original_aspect_ratio=increase,"
            f"crop={out_w}:{out_h}:'max(0\\,min(iw-{out_w}\\,iw*({cx_expr})-{out_w}/2))':'max(0\\,min(ih-{out_h}\\,ih*({cy_expr})-{out_h}/2))'[v_comp]"
        )
        v_cur = "[v_comp]"

    # AE Camera Motion & Cinema Matte / Flash Hook (applied cleanly on composited out_w x out_h frame)
    if camera_motion == "slow_zoom_in":
        dur_safe = max(0.5, effective_dur)
        filter_parts.append(
            f"{v_cur}scale=w='trunc({out_w}*(1+0.12*min(1\\,t/{dur_safe:.2f}))/2)*2':"
            f"h='trunc({out_h}*(1+0.12*min(1\\,t/{dur_safe:.2f}))/2)*2':eval=frame:flags=bilinear,"
            f"crop={out_w}:{out_h}:'(iw-{out_w})/2':'(ih-{out_h})/2'[v_cam]"
        )
        v_cur = "[v_cam]"
    elif camera_motion == "zoom_pulse":
        filter_parts.append(
            f"{v_cur}scale=w='trunc({out_w}*(1+0.045*(0.5+0.5*sin(2*PI*t/0.85)))/2)*2':"
            f"h='trunc({out_h}*(1+0.045*(0.5+0.5*sin(2*PI*t/0.85)))/2)*2':eval=frame:flags=bilinear,"
            f"crop={out_w}:{out_h}:'(iw-{out_w})/2':'(ih-{out_h})/2'[v_cam]"
        )
        v_cur = "[v_cam]"
    elif camera_motion == "handheld_drift":
        up_w = (int(round(out_w * 1.08)) // 2) * 2
        up_h = (int(round(out_h * 1.08)) // 2) * 2
        filter_parts.append(
            f"{v_cur}scale={up_w}:{up_h}:flags=bilinear,"
            f"crop={out_w}:{out_h}:'(iw-{out_w})/2+(iw-{out_w})*0.42*sin(t*1.8)':'(ih-{out_h})/2+(ih-{out_h})*0.42*cos(t*1.3)'[v_cam]"
        )
        v_cur = "[v_cam]"

    if letterbox:
        bar_h = max(24, (int(round(out_h * 0.095)) // 2) * 2)
        filter_parts.append(
            f"{v_cur}drawbox=x=0:y=0:w={out_w}:h={bar_h}:color=black@0.98:t=fill,"
            f"drawbox=x=0:y={out_h - bar_h}:w={out_w}:h={bar_h}:color=black@0.98:t=fill[v_lbox]"
        )
        v_cur = "[v_lbox]"

    # Fade in / Fade out & AE Hook Flash Open
    fade_in_d = float(effects_cfg.get("fade_in", 0.0))
    fade_out_d = float(effects_cfg.get("fade_out", 0.0))
    if hook_flash or fade_in_d > 0 or fade_out_d > 0:
        fades = []
        if hook_flash:
            fades.append("fade=t=in:st=0:d=0.18:color=white")
        elif fade_in_d > 0:
            fades.append(f"fade=t=in:st=0:d={fade_in_d:.2f}")
        if fade_out_d > 0 and effective_dur > fade_out_d:
            fades.append(f"fade=t=out:st={effective_dur - fade_out_d:.2f}:d={fade_out_d:.2f}")
        if fades:
            filter_parts.append(f"{v_cur}{','.join(fades)}[v_faded]")
            v_cur = "[v_faded]"

    # Meme overlays
    for idx, (in_idx, m_item) in enumerate(meme_input_indices):
        ts = max(0.0, float(m_item.get("timestamp", 0.5)))
        dur_m = max(0.2, float(m_item.get("duration", 1.5)))
        scale_w = max(80, int(out_w * float(m_item.get("scale", 0.28))))
        px = int(out_w * float(m_item.get("x", 0.72)) - scale_w / 2)
        py = int(out_h * float(m_item.get("y", 0.24)))
        next_lbl = f"[v_m{idx}]"
        filter_parts.append(f"[{in_idx}:v]scale={scale_w}:-1[m_scaled_{idx}]")
        filter_parts.append(
            f"{v_cur}[m_scaled_{idx}]overlay={px}:{py}:enable='between(t,{ts:.2f},{ts + dur_m:.2f})'{next_lbl}"
        )
        v_cur = next_lbl

    # Subtitles burn-in
    if ass_path and ass_path.is_file():
        esc_ass = _ffmpeg_escape_filter_path(ass_path)
        filter_parts.append(f"{v_cur}ass='{esc_ass}'[v_sub]")
        v_cur = "[v_sub]"

    # Adaptive title overlay
    if title_input_idx is not None:
        filter_parts.append(f"{v_cur}[{title_input_idx}:v]overlay=0:0[v_titled]")
        v_cur = "[v_titled]"

    filter_parts.append(f"{v_cur}format=yuv420p[v_out]")

    # Audio mixing, profanity muting & speech-first ducking
    audio_cfg = edit_cfg.get("audio") or {}
    orig_vol = float(audio_cfg.get("original_volume", 1.0))
    music_vol = float(audio_cfg.get("music_volume", 0.5))
    speech_ducking = bool(audio_cfg.get("speech_ducking", True))
    censor_profanity = bool(audio_cfg.get("censor_profanity", True))
    custom_profanity = audio_cfg.get("custom_profanity_words") or []

    censor_filter = ""
    if has_audio and censor_profanity and transcript_segments:
        mute_ivs = extract_profanity_mute_intervals(
            transcript_segments, clip_start, clip_end, custom_words=custom_profanity, pad_sec=0.05, speed=speed
        )
        if mute_ivs:
            en_mute = "+".join(f"between(t\\,{s:.3f}\\,{e:.3f})" for s, e in mute_ivs)
            censor_filter = f"volume='if({en_mute}\\,0\\,1)':eval=frame,"

    audio_map: List[str] = []
    if has_audio:
        a_speed = f"atempo={min(2.0, max(0.5, speed)):.3f}," if abs(speed - 1.0) > 0.01 else ""
        norm_filter = "loudnorm=I=-14:TP=-1.5:LRA=11," if audio_normalize else ""
        if music_input_idx is not None:
            voice_chain = f"[0:a]{a_speed}{censor_filter}{norm_filter}volume={orig_vol:.2f},aformat=sample_rates=44100:channel_layouts=stereo"
            music_chain = (
                f"[{music_input_idx}:a]aformat=sample_rates=44100:channel_layouts=stereo,"
                f"volume={music_vol:.2f},"
                f"afade=t=in:st=0:d=0.4,afade=t=out:st={max(0.0, effective_dur - 0.6):.2f}:d=0.6[a_mus]"
            )
            if speech_ducking:
                filter_parts.append(f"{voice_chain},asplit=2[a_voice][a_sc]")
                filter_parts.append(music_chain)
                filter_parts.append(
                    "[a_mus][a_sc]sidechaincompress=threshold=0.025:ratio=6:attack=40:release=350[a_mus_ducked];"
                    "[a_voice][a_mus_ducked]amix=inputs=2:duration=first:dropout_transition=0[a_out]"
                )
            else:
                filter_parts.append(f"{voice_chain}[a_voice]")
                filter_parts.append(music_chain)
                filter_parts.append("[a_voice][a_mus]amix=inputs=2:duration=first:dropout_transition=0[a_out]")
            audio_map = ["-map", "[a_out]"]
        else:
            filter_parts.append(f"[0:a]{a_speed}{censor_filter}{norm_filter}volume={orig_vol:.2f}[a_out]")
            audio_map = ["-map", "[a_out]"]
    elif music_input_idx is not None:
        filter_parts.append(f"[{music_input_idx}:a]volume={music_vol:.2f}[a_out]")
        audio_map = ["-map", "[a_out]"]

    # Choose encoder (prefer NVENC when H.264/H.265 hardware encoding is available)
    use_nvenc = ffmpeg_service.has_nvenc() and settings.prefer_cuda
    if codec == "h265":
        v_codec = "hevc_nvenc" if use_nvenc else "libx265"
    else:
        v_codec = "h264_nvenc" if use_nvenc else "libx264"

    output_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = (
        inputs
        + ["-filter_complex", ";".join(filter_parts), "-map", "[v_out]"]
        + audio_map
        + [
            "-c:v", v_codec,
            "-b:v", video_bitrate,
            "-r", str(fps),
            "-c:a", "aac",
            "-b:a", audio_bitrate,
            "-movflags", "+faststart",
            str(output_path),
        ]
    )

    try:
        ffmpeg_service.run_with_progress(cmd, effective_dur, on_progress=on_progress, cancel_check=cancel_check)
    except RuntimeError as exc:
        # Automatic fallback to software x264/x265 if NVENC fails at runtime
        if use_nvenc:
            logger.warning("NVENC render failed (%s), retrying with software encoder", exc)
            fallback_codec = "libx265" if codec == "h265" else "libx264"
            idx_c = cmd.index("-c:v") + 1
            cmd[idx_c] = fallback_codec
            ffmpeg_service.run_with_progress(cmd, effective_dur, on_progress=on_progress, cancel_check=cancel_check)
        else:
            raise
    return output_path
