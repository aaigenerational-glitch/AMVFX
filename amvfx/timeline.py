"""Timeline model + compositing (v0.252.0).

A timeline is plain JSON (dicts/lists) so the desktop UI, the
library, host panels and the CLI all read the same document:

    {"kind": "amvfx-timeline", "schema": 1, "name": ..., 
     "job_dir": ..., "fps": 24.0, "frames": N,
     "width": W, "height": H, "scene_cuts": [frame, ...],
     "markers": [{"id", "frame", "name", "color"}, ...],
     "layers": [layer, ...],          # bottom -> top
     "lights": [...], "ambient": {"color": ..., "intensity": ...},
     "relight_settings": {...}, "warnings": [...],
     "missing": [{"pass": name, "reason": ...}, ...]}

Layer:

    {"id", "name", "kind": source|pass|relight|effect|overlay|
     light|adjustment, "media": relative path inside job_dir or
     None, "pass": pass name or None, "start_frame", "in_frame",
     "duration_frames", "enabled", "guide", "blend", "opacity"
     (0..100), "effects": [{"type", "params"}], 
     "relight_settings": {...} or None,
     "keyframes": [{"frame", "property", "value", "easing"}],
     "transition_in": {"type": cross_dissolve|dip_to_black|
     dip_to_white, "duration_frames", "easing"} or None,
     "overlay": {...} (overlay layers), "light": {...} (light
     layers)}

Transitions (bundle 17) live on the INCOMING layer and run
over its first ``duration_frames``: a cross dissolve ramps the
incoming layer's opacity over whatever is below it (overlap
the previous clip under it for a true dissolve; with nothing
below it fades up from black), a dip first fades the stack
below to black/white, then fades the incoming layer up from
that colour. Markers are named frames for navigation; ripple
trimming shifts everything downstream (layers, their absolute
keyframes, markers, scene cuts, total length) so an edit
keeps sync instead of opening a gap.

Frame conventions: a layer is active on timeline frames
``start_frame <= f < start_frame + duration_frames`` and shows
media frame ``in_frame + (f - start_frame)``. Keyframe frames are
absolute timeline frames. ``guide`` layers (the generated passes)
never render; they exist so a UI can show/reference them.

``build_timeline`` is manifest-exclusive: only passes the job's
manifest.json claims become layers, with frames/fps/resolution/
scene cuts from the manifest -- a stray folder on disk is not
silently promoted into the edit, and a claimed pass with no media
on disk is named in ``missing`` instead of rendering black.

This module must not import amvfx.relight at module level:
relight imports blend_frame/render_overlay/clean_overlays from
here for its overlay composite, so every relight use below is a
lazy in-function import (no circular import either way).
"""
import copy
import json
import math
import os
import re
import tempfile

import numpy as np

TIMELINE_KIND = "amvfx-timeline"
TIMELINE_SCHEMA = 1

LAYER_KINDS = ("source", "pass", "relight", "effect", "overlay",
               "light", "adjustment", "media", "audio")
MEDIA_KINDS = ("video", "image", "audio")
KEY_MODES = ("none", "chroma", "ai_alpha")
BLEND_MODES = ("normal", "multiply", "screen", "overlay", "add",
               "subtract", "divide", "soft_light", "hard_light",
               "color_dodge", "color_burn", "linear_dodge",
               "darken", "lighten", "difference")
EASINGS = ("linear", "smooth", "hold", "ease_in", "ease_out",
           "ease_in_out")
TRANSITION_TYPES = ("cross_dissolve", "dip_to_black",
                    "dip_to_white")
MARKER_COLOR_DEFAULT = "#ffd76a"
OVERLAY_SOURCES = ("image", "gradient", "solid")
# Post-chain setting names an effect/adjustment layer (or a layer
# effect) may drive. Kept in sync with relight._POST_STAGE_FIELDS
# by test; contrast/glow_threshold etc. are not post-chain fields.
POST_EFFECT_TYPES = (
    "temperature", "tint", "saturation", "vibrance", "hue_shift",
    "highlights", "shadows_lift", "whites", "blacks", "lift",
    "gain", "gamma", "split_shadow_strength",
    "split_highlight_strength", "teal_orange", "sepia",
    "bleach_bypass", "cross_process", "duotone_strength",
    "posterize_mix", "dehaze", "clarity", "sharpen",
    "outline_strength", "light_wrap", "edge_glow", "depth_blur",
    "blur_amount", "diffusion", "halation", "glow_strength",
    "chromatic_aberration", "vignette_strength", "grain_amount")
SIMPLE_EFFECT_TYPES = ("invert", "grayscale")
EFFECT_TYPES = POST_EFFECT_TYPES + SIMPLE_EFFECT_TYPES

_ID_SAFE = re.compile(r"[^A-Za-z0-9_.-]+")


# ------------------------------------------------------------------
# small helpers
def _is_int(value):
    return isinstance(value, (int, np.integer)) and \
        not isinstance(value, bool)


def _finite(value):
    if isinstance(value, bool) or value is None:
        return None
    try:
        out = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return out if math.isfinite(out) else None


def _slug(text, fallback="layer"):
    slug = _ID_SAFE.sub("-", str(text or "").strip()).strip("-.")
    return slug or fallback


def _unique_id(tl, base):
    taken = {layer.get("id") for layer in tl.get("layers") or []}
    candidate = _slug(base)
    if candidate not in taken:
        return candidate
    n = 2
    while f"{candidate}-{n}" in taken:
        n += 1
    return f"{candidate}-{n}"


def hex_to_rgb(value):
    """'#ff8800' / 'ff8800' / (r,g,b) floats -> (r,g,b) in [0,1].

    Local copy of relight.hex_to_rgb's contract (this module may
    not import relight at module level); raises ValueError."""
    if isinstance(value, (list, tuple)):
        if len(value) != 3 or any(
                isinstance(c, (bool, str, bytes)) for c in value):
            raise ValueError(f"colour needs 3 numbers, got {value!r}")
        out = tuple(_finite(c) for c in value)
        if any(c is None for c in out):
            raise ValueError(f"colour channels must be finite, "
                             f"got {value!r}")
        return tuple(float(min(1.0, max(0.0, c))) for c in out)
    if not isinstance(value, str):
        raise ValueError(f"bad hex colour: {value!r}")
    s = value.strip().lstrip("#")
    if len(s) == 3:
        s = "".join(c * 2 for c in s)
    if len(s) != 6:
        raise ValueError(f"bad hex colour: {value!r}")
    try:
        return tuple(int(s[i:i + 2], 16) / 255.0
                     for i in (0, 2, 4))
    except ValueError:
        raise ValueError(f"bad hex colour: {value!r}") from None


def rgb_to_hex(rgb):
    vals = hex_to_rgb(rgb)
    return "#" + "".join(
        f"{int(round(min(1.0, max(0.0, c)) * 255)):02x}"
        for c in vals)


def new_layer(layer_id, name, kind, duration_frames, **kw):
    """One layer dict with every schema field present."""
    layer = {
        "id": str(layer_id), "name": str(name), "kind": kind,
        "media": kw.pop("media", None),
        "pass": kw.pop("pass", None),
        "start_frame": int(kw.pop("start_frame", 0)),
        "in_frame": int(kw.pop("in_frame", 0)),
        "duration_frames": int(duration_frames),
        "enabled": bool(kw.pop("enabled", True)),
        "guide": bool(kw.pop("guide", False)),
        "blend": kw.pop("blend", "normal"),
        "opacity": kw.pop("opacity", 100),
        "effects": kw.pop("effects", []) or [],
        "relight_settings": kw.pop("relight_settings", None),
        "keyframes": kw.pop("keyframes", []) or [],
        "transition_in": kw.pop("transition_in", None),
        "transform": kw.pop("transform", None),
        "key": kw.pop("key", None),
        "unmult": kw.pop("unmult", None),
    }
    layer.update(kw)  # overlay/light payloads
    return layer


def get_layer(tl, layer_id):
    for layer in tl.get("layers") or []:
        if layer.get("id") == layer_id:
            return layer
    raise ValueError(f"no layer with id {layer_id!r}")


def layer_active_at(layer, frame):
    start = layer.get("start_frame", 0)
    return start <= frame < start + layer.get("duration_frames", 0)


def layer_source_frame(layer, frame):
    """Media frame a layer shows on timeline frame ``frame``."""
    return int(layer.get("in_frame", 0)) + \
        (int(frame) - int(layer.get("start_frame", 0)))


def active_layers(tl, frame):
    """Enabled, non-guide layers active at ``frame``, bottom->top."""
    return [layer for layer in tl.get("layers") or []
            if layer.get("enabled", True)
            and not layer.get("guide", False)
            and layer_active_at(layer, frame)]


# ------------------------------------------------------------------
# transitions + markers (bundle 17)
def clean_transition(raw, label="transition"):
    """Transition dict -> schema dict, or None; ValueError on
    junk (a typo'd type must not silently render as a cut)."""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ValueError(f"{label} must be an object or null")
    ttype = raw.get("type")
    if ttype not in TRANSITION_TYPES:
        raise ValueError(
            f"{label} type {ttype!r} must be one of "
            f"{', '.join(TRANSITION_TYPES)}")
    duration = raw.get("duration_frames")
    if not _is_int(duration) or duration <= 0:
        raise ValueError(
            f"{label} duration_frames {duration!r} must be a "
            "positive integer")
    easing = raw.get("easing", "smooth")
    if easing not in EASINGS:
        raise ValueError(
            f"{label} easing {easing!r} must be one of "
            f"{', '.join(EASINGS)}")
    return {"type": ttype, "duration_frames": int(duration),
            "easing": easing}


def transition_at(layer, frame):
    """Transition state at ``frame`` or None when not running.

    Returns {type, t, opacity_scale, dip_color, dip_amount}:
    cross dissolve scales the incoming opacity 0->1; a dip
    holds the incoming layer out while the stack below fades
    to the dip colour (dip_amount 0->1 over the first half),
    then scales the incoming opacity 0->1 over the colour.
    ``t`` samples the frame centre so a 1-frame transition is
    half-way, never a duplicate of either side."""
    raw = layer.get("transition_in")
    if not raw:
        return None
    try:
        trans = clean_transition(raw)
    except ValueError:
        return None
    local = int(frame) - int(layer.get("start_frame", 0))
    duration = trans["duration_frames"]
    if local < 0 or local >= duration:
        return None
    t = _ease((local + 0.5) / duration, trans["easing"]) \
        if trans["easing"] != "hold" else (local + 0.5) / duration
    if trans["type"] == "cross_dissolve":
        return {"type": trans["type"], "t": t,
                "opacity_scale": t, "dip_color": None,
                "dip_amount": 0.0}
    color = (0.0, 0.0, 0.0) if trans["type"] == "dip_to_black" \
        else (1.0, 1.0, 1.0)
    if t < 0.5:
        return {"type": trans["type"], "t": t,
                "opacity_scale": 0.0, "dip_color": color,
                "dip_amount": t * 2.0}
    return {"type": trans["type"], "t": t,
            "opacity_scale": (t - 0.5) * 2.0,
            "dip_color": color, "dip_amount": 1.0}


def clean_markers(raw, frames=None):
    """Marker list -> schema list sorted by frame; ValueError
    on junk (duplicate ids, frames outside the timeline)."""
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ValueError("markers must be a list")
    out, seen = [], set()
    for i, marker in enumerate(raw):
        if not isinstance(marker, dict):
            raise ValueError(f"marker {i + 1} must be an object")
        frame = marker.get("frame")
        if not _is_int(frame) or frame < 0:
            raise ValueError(
                f"marker {i + 1} frame {frame!r} must be a "
                "non-negative integer")
        if frames and frame >= frames:
            raise ValueError(
                f"marker {i + 1} at frame {frame} is outside "
                f"the {frames}-frame timeline")
        mid = marker.get("id") or f"marker-{i + 1}"
        if not isinstance(mid, str) or not mid.strip():
            raise ValueError(f"marker {i + 1} id must be text")
        if mid in seen:
            raise ValueError(f"duplicate marker id {mid!r}")
        seen.add(mid)
        name = marker.get("name") or f"Marker {i + 1}"
        if not isinstance(name, str) or len(name) > 120:
            raise ValueError(
                f"marker {i + 1} name must be text (max 120)")
        color = marker.get("color") or MARKER_COLOR_DEFAULT
        try:
            color = rgb_to_hex(hex_to_rgb(color))
        except ValueError:
            raise ValueError(
                f"marker {i + 1} colour {color!r} is not a "
                "hex colour") from None
        out.append({"id": mid, "frame": int(frame),
                    "name": name, "color": color})
    return sorted(out, key=lambda m: (m["frame"], m["id"]))


def add_marker(tl, frame, name=None, color=None):
    """New timeline with a marker at ``frame`` (input
    untouched). The name defaults to ``Marker N``."""
    out = copy.deepcopy(tl)
    markers = clean_markers(out.get("markers"),
                            frames=out.get("frames") or None)
    taken = {m["id"] for m in markers}
    n = len(markers) + 1
    while f"marker-{n}" in taken:
        n += 1
    markers.append({"id": f"marker-{n}", "frame": frame,
                    "name": name or f"Marker {n}",
                    "color": color or MARKER_COLOR_DEFAULT})
    out["markers"] = clean_markers(
        markers, frames=out.get("frames") or None)
    return out


def delete_marker(tl, marker_id):
    out = copy.deepcopy(tl)
    markers = clean_markers(out.get("markers"))
    kept = [m for m in markers if m["id"] != marker_id]
    if len(kept) == len(markers):
        raise ValueError(f"no marker with id {marker_id!r}")
    out["markers"] = kept
    return out


def apply_transition(tl, layer_id, transition_type,
                     duration_frames, easing="smooth",
                     extend_previous=True):
    """Set ``transition_in`` on a layer; returns (timeline,
    info). With ``extend_previous`` the topmost layer below it
    that ends exactly at its start is extended under the
    transition, so a cross dissolve/dip has the outgoing clip
    to blend from -- info names what happened (or that nothing
    was below, so it fades from black)."""
    out = copy.deepcopy(tl)
    layer = get_layer(out, layer_id)
    trans = clean_transition(
        {"type": transition_type,
         "duration_frames": duration_frames, "easing": easing})
    if trans["duration_frames"] > layer["duration_frames"]:
        raise ValueError(
            f"transition of {trans['duration_frames']} frames "
            f"is longer than layer {layer_id!r} "
            f"({layer['duration_frames']} frames)")
    layer["transition_in"] = trans
    info = {"extended": None,
            "note": "the transition fades from what is below "
                    "(black if nothing)"}
    if extend_previous:
        start = layer["start_frame"]
        index = out["layers"].index(layer)
        for below in reversed(out["layers"][:index]):
            end = below["start_frame"] + below["duration_frames"]
            if end == start and not below.get("guide"):
                below["duration_frames"] += \
                    trans["duration_frames"]
                info["extended"] = below["id"]
                info["note"] = (
                    f"extended {below.get('name', below['id'])!r} "
                    f"by {trans['duration_frames']} frame(s) "
                    "under the transition")
                break
        if info["extended"] is None:
            info["note"] = ("no clip ends where this layer "
                            "starts; the transition fades "
                            "from what is below (black if "
                            "nothing)")
    return out, info


def ripple_trim(tl, layer_id, edge="tail", delta_frames=None,
                duration_frames=None):
    """Ripple trim: change a layer's duration by
    ``delta_frames`` (or to ``duration_frames``) and shift
    everything downstream by the same amount -- layers
    starting at/after the old end, their absolute keyframes,
    markers, scene cuts and the total length -- so following
    clips keep sync instead of leaving a gap/overlap.
    ``edge="head"`` keeps the layer's start fixed and moves
    its in-point (negative delta trims the head); ``"tail"``
    keeps the in-point. Returns a NEW timeline."""
    if edge not in ("head", "tail"):
        raise ValueError(
            f"ripple edge {edge!r} must be 'head' or 'tail'")
    out = copy.deepcopy(tl)
    layer = get_layer(out, layer_id)
    old_duration = int(layer["duration_frames"])
    if duration_frames is not None:
        if not _is_int(duration_frames) or duration_frames <= 0:
            raise ValueError(
                f"duration_frames {duration_frames!r} must be "
                "a positive integer")
        delta = int(duration_frames) - old_duration
    elif _is_int(delta_frames):
        delta = int(delta_frames)
    else:
        raise ValueError(
            "ripple_trim needs delta_frames or duration_frames")
    if old_duration + delta <= 0:
        raise ValueError(
            f"ripple would leave layer {layer_id!r} with "
            f"{old_duration + delta} frames")
    if edge == "head":
        new_in = int(layer.get("in_frame", 0)) - delta
        if new_in < 0:
            raise ValueError(
                f"ripple head trim of layer {layer_id!r} "
                f"would need media frame {new_in}; the clip "
                "has no earlier handle")
        layer["in_frame"] = new_in
    old_end = int(layer["start_frame"]) + old_duration
    layer["duration_frames"] = old_duration + delta
    if delta:
        for other in out["layers"]:
            if other is layer:
                continue
            start = int(other.get("start_frame", 0))
            trans = other.get("transition_in") or {}
            # A clip overlapping only for its transition is
            # downstream of the cut even though it starts
            # before the extended outgoing clip ends.
            downstream = start >= old_end or (
                start > int(layer["start_frame"])
                and _is_int(trans.get("duration_frames"))
                and start + trans["duration_frames"] >= old_end)
            if downstream:
                other["start_frame"] = \
                    int(other["start_frame"]) + delta
                for kf in other.get("keyframes") or []:
                    if _is_int(kf.get("frame")) and \
                            kf["frame"] >= old_end:
                        kf["frame"] = int(kf["frame"]) + delta
        markers = []
        for marker in clean_markers(out.get("markers")):
            if marker["frame"] >= old_end:
                marker["frame"] += delta
            markers.append(marker)
        frames = int(out.get("frames") or 0) + delta
        if frames <= 0:
            raise ValueError(
                "ripple would leave the timeline with no frames")
        out["frames"] = frames
        out["markers"] = clean_markers(markers, frames=frames)
        cuts = []
        for cut in out.get("scene_cuts") or []:
            moved = int(cut) + delta if int(cut) >= old_end \
                else int(cut)
            if 0 < moved < frames:
                cuts.append(moved)
        out["scene_cuts"] = sorted(set(cuts))
    return out


# ------------------------------------------------------------------
# blend modes
def _blend_rgb(base, top, mode):
    b, t = base, top
    if mode == "normal":
        return t
    if mode == "multiply":
        return b * t
    if mode == "screen":
        return 1.0 - (1.0 - b) * (1.0 - t)
    if mode == "overlay":
        return np.where(b < 0.5, 2.0 * b * t,
                        1.0 - 2.0 * (1.0 - b) * (1.0 - t))
    if mode in ("add", "linear_dodge"):
        return b + t
    if mode == "subtract":
        return b - t
    if mode == "divide":
        return b / np.maximum(t, 1e-6)
    if mode == "soft_light":
        # Pegtop soft light.
        return (1.0 - 2.0 * t) * b * b + 2.0 * t * b
    if mode == "hard_light":
        return np.where(t < 0.5, 2.0 * b * t,
                        1.0 - 2.0 * (1.0 - b) * (1.0 - t))
    if mode == "color_dodge":
        return b / np.maximum(1.0 - t, 1e-6)
    if mode == "color_burn":
        return 1.0 - (1.0 - b) / np.maximum(t, 1e-6)
    if mode == "darken":
        return np.minimum(b, t)
    if mode == "lighten":
        return np.maximum(b, t)
    if mode == "difference":
        return np.abs(b - t)
    raise ValueError(f"unknown blend mode {mode!r}; choose from "
                     f"{', '.join(BLEND_MODES)}")


def blend_frame(base, top, mode="normal", opacity=100):
    """Blend ``top`` over ``base`` (float [0,1] images).

    ``opacity`` is 0..100. ``top`` may be (H,W,3) or (H,W,4)
    (its alpha scales the effective opacity) or (H,W) grey;
    ``base`` (H,W,3)/(H,W,4)/(H,W). The result keeps base's
    shape/channels and is clipped to [0,1]. Shapes must match
    spatially -- silently resizing a layer would hide an edit
    mistake, so a mismatch is a ValueError naming both shapes.
    """
    if mode not in BLEND_MODES:
        raise ValueError(f"unknown blend mode {mode!r}; choose "
                         f"from {', '.join(BLEND_MODES)}")
    op = _finite(opacity)
    if op is None or not 0.0 <= op <= 100.0:
        raise ValueError(f"opacity must be 0..100, got {opacity!r}")
    base = np.asarray(base, dtype=np.float32)
    top = np.asarray(top, dtype=np.float32)
    if base.ndim not in (2, 3) or top.ndim not in (2, 3):
        raise ValueError(f"blend needs (H,W[,C]) images, got "
                         f"{base.shape} and {top.shape}")
    if base.shape[:2] != top.shape[:2]:
        raise ValueError(f"blend shape mismatch: base "
                         f"{base.shape} vs top {top.shape}")
    base_rgb = base[..., None] if base.ndim == 2 else base[..., :3]
    if base_rgb.shape[2] == 1:
        base_rgb = np.repeat(base_rgb, 3, axis=2)
    if top.ndim == 2:
        top_rgb = np.repeat(top[..., None], 3, axis=2)
        top_alpha = None
    else:
        top_rgb = top[..., :3]
        if top_rgb.shape[2] == 1:
            top_rgb = np.repeat(top_rgb, 3, axis=2)
        top_alpha = top[..., 3:4] if top.shape[2] >= 4 else None
    base_rgb = np.clip(np.nan_to_num(base_rgb), 0.0, 1.0)
    top_rgb = np.clip(np.nan_to_num(top_rgb), 0.0, 1.0)
    blended = np.clip(_blend_rgb(base_rgb, top_rgb, mode), 0.0, 1.0)
    alpha = op / 100.0
    if top_alpha is not None:
        alpha = alpha * np.clip(np.nan_to_num(top_alpha), 0.0, 1.0)
    out = base_rgb * (1.0 - alpha) + blended * alpha
    out = np.clip(out, 0.0, 1.0).astype(np.float32)
    if base.ndim == 2:
        return out[..., 0]
    if base.shape[2] >= 4:
        return np.concatenate([out, base[..., 3:4]], axis=2)
    if base.shape[2] == 1:
        return out[..., :1]
    return out


# ------------------------------------------------------------------
# overlays (shared by timeline overlay layers + relight settings)
OVERLAY_DEFAULTS = {
    "id": "overlay", "source": "solid", "path": "",
    "color": "#ffffff", "color2": "#000000",
    "gradient": "linear", "angle": 90.0, "blend": "normal",
    "opacity": 100.0, "scale": 1.0, "x": 0.5, "y": 0.5,
    "rotation": 0.0, "enabled": True,
}
_OVERLAY_RANGES = {"opacity": (0.0, 100.0), "scale": (0.01, 8.0),
                   "x": (-1.0, 2.0), "y": (-1.0, 2.0),
                   "rotation": (-3600.0, 3600.0),
                   "angle": (-3600.0, 3600.0)}


def _note(notes, message):
    if notes is not None:
        notes.append(message)


# ------------------------------------------------------------------
# layer tools (v0.316.0): transform / unmult / keying / media bin
# AE/CapCut basics on every image-bearing layer. All three payloads
# are optional dicts on the layer; absent = identity, so old
# timelines render byte-identical.
TRANSFORM_DEFAULTS = {"x": 0.0, "y": 0.0, "scale": 1.0,
                      "rotation": 0.0}
_TRANSFORM_RANGES = {"x": (-2.0, 2.0), "y": (-2.0, 2.0),
                     "scale": (0.01, 8.0),
                     "rotation": (-360.0, 360.0)}
KEY_DEFAULTS = {"mode": "none", "color": "#00ff00",
                "similarity": 0.25, "smoothness": 0.15,
                "despill": 1.0}
UNMULT_DEFAULTS = {"enabled": False, "color": "#000000",
                   "strength": 1.0}
MEDIA_IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".gif", ".webp",
                    ".bmp", ".avif", ".tif", ".tiff")
MEDIA_VIDEO_EXTS = (".mp4", ".mov", ".mkv", ".webm", ".m4v",
                    ".avi")
MEDIA_AUDIO_EXTS = (".mp3", ".wav", ".m4a", ".aac", ".ogg",
                    ".flac", ".opus")


def _clean_numeric_dict(raw, defaults, ranges, label, notes):
    out = dict(defaults)
    if raw is None:
        return out
    if not isinstance(raw, dict):
        _note(notes, f"{label} {raw!r:.60} is not an object; "
                     "using defaults")
        return out
    for key, (lo, hi) in ranges.items():
        if key not in raw:
            continue
        value = _finite(raw[key])
        if value is None:
            _note(notes, f"{label} {key} {raw[key]!r:.40} is "
                         f"not a number; using {out[key]:g}")
            continue
        clamped = min(hi, max(lo, value))
        if clamped != value:
            _note(notes, f"{label} {key} {value:g} is outside "
                         f"{lo:g}..{hi:g}; using {clamped:g}")
        out[key] = clamped
    return out


def clean_transform(raw, notes=None):
    """{x, y, scale, rotation}: x/y are centre offsets as a
    fraction of canvas width/height (0 = centred), scale
    multiplies the contain-fit size, rotation degrees CCW."""
    return _clean_numeric_dict(raw, TRANSFORM_DEFAULTS,
                               _TRANSFORM_RANGES, "transform",
                               notes)


def clean_key(raw, notes=None):
    """Green-screen key payload: mode none|chroma|ai_alpha.
    chroma = classic difference key + despill (keying.py);
    ai_alpha = the alpha model matte (BiRefNet) as the key, so
    any background comes out, not just a green screen."""
    out = _clean_numeric_dict(
        raw, KEY_DEFAULTS,
        {"similarity": (0.0, 1.0), "smoothness": (0.0, 1.0),
         "despill": (0.0, 1.0)}, "key", notes)
    if isinstance(raw, dict):
        mode = raw.get("mode", "none")
        if mode in KEY_MODES:
            out["mode"] = mode
        else:
            _note(notes, f"key mode {mode!r:.40} is not "
                         f"{'/'.join(KEY_MODES)}; using 'none'")
        if raw.get("color") is not None:
            try:
                out["color"] = rgb_to_hex(raw["color"])
            except ValueError:
                _note(notes, f"key colour {raw['color']!r:.40} "
                             "is not a colour; using #00ff00")
    return out


def clean_unmult(raw, notes=None):
    """Unmult payload (AE's Unmult): recover alpha + straight
    colour from an image premultiplied over a solid background
    (black by default -- glow/fire/smoke on black)."""
    out = _clean_numeric_dict(raw, UNMULT_DEFAULTS,
                              {"strength": (0.0, 1.0)},
                              "unmult", notes)
    if isinstance(raw, dict):
        enabled = raw.get("enabled", False)
        if isinstance(enabled, bool):
            out["enabled"] = enabled
        else:
            _note(notes, f"unmult enabled {enabled!r:.40} is "
                         "not true/false; using False")
        if raw.get("color") is not None:
            try:
                out["color"] = rgb_to_hex(raw["color"])
            except ValueError:
                _note(notes, f"unmult colour "
                             f"{raw['color']!r:.40} is not a "
                             "colour; using #000000")
    return out


def unmult_frame(image, color="#000000", strength=1.0):
    """RGBA from an image composited over solid ``color``.

    Alpha is the largest per-channel distance from the
    background, normalised by the largest distance that channel
    can reach (black bg: alpha = max(R,G,B), the classic
    unmult; white bg: alpha = 1 - min(R,G,B)); colour is then
    un-premultiplied. ``strength`` 0..1 blends the recovered
    alpha back toward opaque. An existing alpha channel
    multiplies the recovered one."""
    img = np.asarray(image, dtype=np.float32)
    if img.ndim == 2:
        img = np.repeat(img[..., None], 3, axis=2)
    rgb = np.clip(np.nan_to_num(img[..., :3]), 0.0, 1.0)
    bg = np.array(hex_to_rgb(color), np.float32)
    reach = np.maximum(bg, 1.0 - bg)
    reach = np.where(reach < 1e-6, 1.0, reach)
    alpha = np.max(np.abs(rgb - bg) / reach, axis=2)
    alpha = np.clip(alpha, 0.0, 1.0)
    s = float(min(1.0, max(0.0, strength)))
    alpha = 1.0 - (1.0 - alpha) * s
    straight = np.where(
        alpha[..., None] > 1e-6,
        (rgb - bg * (1.0 - alpha[..., None]))
        / np.maximum(alpha[..., None], 1e-6), 0.0)
    if img.shape[2] >= 4:
        alpha = alpha * np.clip(
            np.nan_to_num(img[..., 3]), 0.0, 1.0)
    return np.concatenate(
        [np.clip(straight, 0.0, 1.0).astype(np.float32),
         alpha[..., None].astype(np.float32)], axis=2)


def apply_layer_key(image, layer, alpha_matte=None, notes=None,
                    alpha_fn=None):
    """Apply a layer's unmult + key payloads -> RGBA.

    ``alpha_matte`` is a ready matte for ai_alpha (the job's
    alpha pass); ``alpha_fn(rgb) -> matte`` runs the alpha
    model when no matte is supplied. ai_alpha with neither is
    named in notes and the layer stays unkeyed -- never a
    silent chroma substitution."""
    img = np.asarray(image, dtype=np.float32)
    if img.ndim == 2:
        img = np.repeat(img[..., None], 3, axis=2)
    unmult = clean_unmult(layer.get("unmult"))
    if unmult["enabled"]:
        img = unmult_frame(img, unmult["color"],
                           unmult["strength"])
    key = clean_key(layer.get("key"))
    if key["mode"] == "none":
        return img
    rgb = np.clip(np.nan_to_num(img[..., :3]), 0.0, 1.0)
    existing = (np.clip(np.nan_to_num(img[..., 3]), 0.0, 1.0)
                if img.shape[2] >= 4
                else np.ones(rgb.shape[:2], np.float32))
    if key["mode"] == "chroma":
        from . import keying
        matte, rgb = keying.chroma_key(
            rgb, key=hex_to_rgb(key["color"]),
            similarity=key["similarity"],
            smoothness=key["smoothness"],
            despill_strength=key["despill"])
    else:  # ai_alpha
        matte = alpha_matte
        if matte is None and alpha_fn is not None:
            matte = alpha_fn(rgb)
        if matte is None:
            _note(notes,
                  f"layer {layer.get('id')!r} AI green-screen "
                  "needs the alpha model (Library > Models) "
                  "or a job alpha pass; shown unkeyed")
            return img
        matte = np.asarray(matte, dtype=np.float32)
        if matte.ndim == 3:
            matte = matte[..., 0]
        if matte.shape != rgb.shape[:2]:
            import cv2
            matte = cv2.resize(
                matte, (rgb.shape[1], rgb.shape[0]),
                interpolation=cv2.INTER_LINEAR)
        matte = np.clip(np.nan_to_num(matte), 0.0, 1.0)
        if key["despill"] > 0:
            from . import keying
            rgb = keying.despill(
                rgb, key=hex_to_rgb(key["color"]), alpha=matte,
                strength=key["despill"])
    alpha = existing * matte
    return np.concatenate(
        [rgb.astype(np.float32), alpha[..., None]], axis=2)


def transform_frame(image, transform, canvas_shape):
    """Place ``image`` on a canvas of ``canvas_shape`` (H, W):
    contain-fit (never squeezed), then scale/rotation about the
    centre, then the x/y centre offset. Premultiplied warp so
    edges do not bleed. Identity transform at canvas size
    returns the image untouched."""
    img = np.asarray(image, dtype=np.float32)
    if img.ndim == 2:
        img = np.repeat(img[..., None], 3, axis=2)
    if img.shape[2] == 3:
        img = np.concatenate(
            [img, np.ones(img.shape[:2] + (1,), np.float32)],
            axis=2)
    t = clean_transform(transform)
    ch, cw = int(canvas_shape[0]), int(canvas_shape[1])
    ih, iw = img.shape[:2]
    if (ih, iw) == (ch, cw) and t == TRANSFORM_DEFAULTS:
        return img
    import cv2
    fit = min(cw / max(iw, 1), ch / max(ih, 1))
    scale = fit * t["scale"]
    # Affine: image centre -> canvas centre + offset, rotated.
    rad = math.radians(t["rotation"])
    cos_r, sin_r = math.cos(rad) * scale, math.sin(rad) * scale
    # cv2 rotation is counter-clockwise for positive angles in
    # image coords (y down): build the same convention.
    m = np.array([[cos_r, sin_r, 0.0],
                  [-sin_r, cos_r, 0.0]], np.float64)
    dst_cx = cw / 2.0 + t["x"] * cw
    dst_cy = ch / 2.0 + t["y"] * ch
    m[0, 2] = dst_cx - (m[0, 0] * iw / 2.0 + m[0, 1] * ih / 2.0)
    m[1, 2] = dst_cy - (m[1, 0] * iw / 2.0 + m[1, 1] * ih / 2.0)
    premult = img.copy()
    premult[..., :3] *= premult[..., 3:4]
    warped = cv2.warpAffine(
        premult, m, (cw, ch), flags=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_CONSTANT, borderValue=0)
    alpha = np.clip(warped[..., 3:4], 0.0, 1.0)
    rgb = np.where(alpha > 1e-6,
                   warped[..., :3] / np.maximum(alpha, 1e-6),
                   0.0)
    return np.concatenate(
        [np.clip(rgb, 0, 1), alpha], axis=2).astype(np.float32)


def media_kind_for_path(path):
    ext = os.path.splitext(str(path or ""))[1].lower()
    if ext in MEDIA_IMAGE_EXTS:
        return "image"
    if ext in MEDIA_VIDEO_EXTS:
        return "video"
    if ext in MEDIA_AUDIO_EXTS:
        return "audio"
    return None


def probe_media(path):
    """One media-bin entry for a file: kind, size, frames/fps
    for video, waveform peaks for audio (and video audio).
    Raises ValueError naming the file when it is not readable
    media -- the bin never holds a mystery entry."""
    path = str(path or "")
    kind = media_kind_for_path(path)
    if kind is None:
        raise ValueError(
            f"{os.path.basename(path) or path!r} is not video, "
            "image or audio media AMVFX can place on a timeline")
    if not os.path.isfile(path):
        raise ValueError(f"media file not found: {path}")
    entry = {"id": _slug(os.path.splitext(
                 os.path.basename(path))[0], "media"),
             "name": os.path.basename(path), "path": path,
             "kind": kind, "width": 0, "height": 0,
             "frames": 1, "fps": None, "has_audio": False,
             "waveform": None, "thumb": None}
    if kind == "image":
        from . import io_utils
        info = io_utils.probe_image(path)
        entry.update(width=info["width"], height=info["height"],
                     thumb=path)
    elif kind == "video":
        import cv2
        cap = cv2.VideoCapture(path)
        try:
            if not cap.isOpened():
                raise ValueError(
                    f"could not open video {path!r}")
            entry["width"] = int(cap.get(
                cv2.CAP_PROP_FRAME_WIDTH) or 0)
            entry["height"] = int(cap.get(
                cv2.CAP_PROP_FRAME_HEIGHT) or 0)
            frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
            fps = float(cap.get(cv2.CAP_PROP_FPS) or 0)
            entry["frames"] = max(frames, 1)
            entry["fps"] = fps if fps > 0 else None
        finally:
            cap.release()
        from . import audio as audio_mod
        wave = audio_mod.waveform_peaks(path, buckets=240)
        entry["has_audio"] = bool(wave.get("has_audio"))
        if entry["has_audio"]:
            entry["waveform"] = {
                k: wave.get(k) for k in
                ("min", "max", "rms", "buckets", "duration")}
    else:  # audio
        from . import audio as audio_mod
        wave = audio_mod.waveform_peaks(path, buckets=240)
        if not wave.get("has_audio"):
            raise ValueError(
                f"could not decode audio in {path!r}: "
                f"{wave.get('note') or 'no audio track'}")
        entry["has_audio"] = True
        entry["waveform"] = {
            k: wave.get(k) for k in
            ("min", "max", "rms", "buckets", "duration")}
        duration = wave.get("duration") or 0
        entry["frames"] = max(1, int(round(duration * 24)))
    return entry


def add_media_to_bin(tl, entry):
    """Add a probed entry to tl['media_bin'] (deduped by path,
    id uniquified). Returns (timeline, entry)."""
    out = copy.deepcopy(tl)
    bin_list = out.setdefault("media_bin", [])
    for existing in bin_list:
        if existing.get("path") == entry.get("path"):
            return out, existing
    entry = copy.deepcopy(entry)
    taken = {e.get("id") for e in bin_list}
    base, n = entry.get("id") or "media", 2
    while entry.get("id") in taken:
        entry["id"] = f"{base}-{n}"
        n += 1
    bin_list.append(entry)
    return out, entry


def add_media_layer(tl, entry, start_frame=0, duration_frames=None):
    """Place a bin entry on the timeline at ``start_frame``:
    video/image -> media layer, audio -> audio lane layer
    (waveform reference; renders silent like the audio lane).
    Duration defaults to the media length, clamped to the
    timeline end. Returns (timeline, layer_id)."""
    frames = int(tl.get("frames") or 1)
    start = max(0, min(int(start_frame), frames - 1))
    if duration_frames is None:
        duration_frames = int(entry.get("frames") or frames)
    duration = max(1, min(int(duration_frames), frames - start))
    kind = "audio" if entry.get("kind") == "audio" else "media"
    layer = new_layer(
        entry.get("id") or "media",
        entry.get("name") or "Media", kind, duration,
        start_frame=start, media=entry.get("path"),
        media_kind=entry.get("kind"),
        waveform=entry.get("waveform"))
    out = add_layer(tl, layer)
    return out, out["layers"][-1]["id"]


def clean_overlay(raw, notes=None, index=0):
    """One overlay dict -> schema dict, clamping/falling back with
    a note for every value that had to move (never silent)."""
    label = f"overlay {index + 1}"
    if not isinstance(raw, dict):
        _note(notes, f"{label} {raw!r:.60} is not an object; "
                     "ignored")
        return None
    out = dict(OVERLAY_DEFAULTS)
    out["id"] = _slug(raw.get("id") or raw.get("name")
                      or f"overlay-{index + 1}", "overlay")
    source = raw.get("source", raw.get("kind", "solid"))
    if source in OVERLAY_SOURCES:
        out["source"] = source
    else:
        _note(notes, f"{label} source {source!r:.40} is not "
                     f"{'/'.join(OVERLAY_SOURCES)}; using 'solid'")
    path = raw.get("path", raw.get("media", ""))
    if isinstance(path, str):
        out["path"] = path
    elif path is not None:
        _note(notes, f"{label} path {path!r:.60} is not a path; "
                     "ignored")
    colours = raw.get("colours", raw.get("colors"))
    colour_values = {"color": raw.get("color"),
                     "color2": raw.get("color2")}
    if isinstance(colours, (list, tuple)):
        if len(colours) >= 1 and colour_values["color"] is None:
            colour_values["color"] = colours[0]
        if len(colours) >= 2 and colour_values["color2"] is None:
            colour_values["color2"] = colours[1]
    for key, value in colour_values.items():
        if value is None:
            continue
        try:
            out[key] = rgb_to_hex(value)
        except ValueError:
            _note(notes, f"{label} {key} {value!r:.40} is not a "
                         f"colour; using {out[key]}")
    gradient = raw.get("gradient", "linear")
    if gradient in ("linear", "radial"):
        out["gradient"] = gradient
    else:
        _note(notes, f"{label} gradient {gradient!r:.40} is not "
                     "linear/radial; using 'linear'")
    blend = raw.get("blend", "normal")
    if blend in BLEND_MODES:
        out["blend"] = blend
    else:
        _note(notes, f"{label} blend {blend!r:.40} is not a blend "
                     "mode; using 'normal'")
    for key, (lo, hi) in _OVERLAY_RANGES.items():
        if key not in raw:
            continue
        value = _finite(raw[key])
        if value is None:
            _note(notes, f"{label} {key} {raw[key]!r:.40} is not "
                         f"a number; using {out[key]:g}")
            continue
        clamped = min(hi, max(lo, value))
        if clamped != value:
            _note(notes, f"{label} {key} {value:g} is outside "
                         f"{lo:g}..{hi:g}; using {clamped:g}")
        out[key] = clamped
    enabled = raw.get("enabled", True)
    if isinstance(enabled, bool):
        out["enabled"] = enabled
    else:
        _note(notes, f"{label} enabled {enabled!r:.40} is not "
                     "true/false; using True")
    for key in raw:
        if key not in OVERLAY_DEFAULTS and key not in (
                "name", "kind", "media", "colours", "colors"):
            _note(notes, f"unknown {label} setting {key!r} ignored")
    return out


def clean_overlays(raw, notes=None):
    """Overlay list -> cleaned list (unique ids, junk dropped
    with a note). ``None`` -> []."""
    if raw is None:
        return []
    if not isinstance(raw, (list, tuple)):
        _note(notes, "overlays is not a list; ignored")
        return []
    out, seen = [], set()
    for i, item in enumerate(raw):
        overlay = clean_overlay(item, notes, i)
        if overlay is None:
            continue
        base, n = overlay["id"], 2
        while overlay["id"] in seen:
            overlay["id"] = f"{base}-{n}"
            n += 1
        seen.add(overlay["id"])
        out.append(overlay)
    return out


def overlays_are_clean(raw):
    """True when ``raw`` needs no cleaning (relight's per-frame
    fast path: a directly-constructed junk overlay must still be
    cleaned before it can poison a render)."""
    if raw is None:
        return True
    if not isinstance(raw, (list, tuple)):
        return False
    notes = []
    cleaned = clean_overlays(raw, notes)
    return not notes and cleaned == [dict(o) for o in raw]


def _overlay_canvas(overlay, shape, notes, base_dir):
    """Untransformed RGBA content for one overlay, or None (with
    a note naming the unreadable image) when it cannot render."""
    h, w = int(shape[0]), int(shape[1])
    source = overlay.get("source", "solid")
    if source == "image":
        path = overlay.get("path") or ""
        full = path
        if path and base_dir and not os.path.isabs(path):
            full = os.path.join(base_dir, path)
        img = None
        if full and os.path.isfile(full):
            try:
                import cv2
                img = cv2.imread(full, cv2.IMREAD_UNCHANGED)
            except Exception:
                img = None
        if img is None:
            _note(notes, f"overlay {overlay.get('id')!r} image "
                         f"{path or '(no path)'!r} is unreadable; "
                         "overlay skipped")
            return None
        if img.ndim == 2:
            rgba = np.repeat(img[..., None], 3, axis=2)
            alpha = np.full(img.shape, 255, np.uint8)
        elif img.shape[2] == 4:
            rgba = img[..., [2, 1, 0]]
            alpha = img[..., 3]
        else:
            rgba = img[..., [2, 1, 0]]
            alpha = np.full(img.shape[:2], 255, np.uint8)
        if rgba.dtype == np.uint16:
            rgba = (rgba / 257.0).astype(np.float32) / 255.0
            alpha = (alpha.astype(np.float32) / 65535.0)
        else:
            rgba = rgba.astype(np.float32) / 255.0
            alpha = alpha.astype(np.float32) / 255.0
        # Contain-fit inside the frame; scale/rotation/position
        # are applied by the shared warp in render_overlay.
        ih, iw = rgba.shape[:2]
        fit = min(w / max(iw, 1), h / max(ih, 1))
        if abs(fit - 1.0) > 1e-6:
            import cv2
            size = (max(1, round(iw * fit)), max(1, round(ih * fit)))
            rgba = cv2.resize(rgba, size,
                              interpolation=cv2.INTER_AREA
                              if fit < 1 else cv2.INTER_LINEAR)
            alpha = cv2.resize(alpha, size,
                               interpolation=cv2.INTER_AREA
                               if fit < 1 else cv2.INTER_LINEAR)
        canvas = np.zeros((h, w, 4), np.float32)
        ch, cw = rgba.shape[:2]
        y0, x0 = (h - ch) // 2, (w - cw) // 2
        canvas[y0:y0 + ch, x0:x0 + cw, :3] = rgba
        canvas[y0:y0 + ch, x0:x0 + cw, 3] = alpha
        return canvas
    colour = np.array(hex_to_rgb(overlay.get("color", "#ffffff")),
                      np.float32)
    if source == "gradient":
        colour2 = np.array(
            hex_to_rgb(overlay.get("color2", "#000000")), np.float32)
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        if overlay.get("gradient") == "radial":
            cx, cy = w / 2.0, h / 2.0
            radius = max(math.hypot(cx, cy), 1.0)
            t = np.clip(np.hypot(xx - cx, yy - cy) / radius, 0, 1)
        else:
            angle = math.radians(float(overlay.get("angle", 90.0)))
            dx, dy = math.cos(angle), -math.sin(angle)
            proj = (xx - w / 2.0) * dx + (yy - h / 2.0) * dy
            span = max(abs(w * dx) + abs(h * dy), 1.0)
            t = np.clip(proj / span + 0.5, 0, 1)
        rgb = colour[None, None, :] * (1.0 - t[..., None]) + \
            colour2[None, None, :] * t[..., None]
    else:  # solid
        rgb = np.broadcast_to(colour, (h, w, 3)).copy()
    canvas = np.zeros((h, w, 4), np.float32)
    canvas[..., :3] = rgb
    canvas[..., 3] = 1.0
    return canvas


def render_overlay(overlay, shape, notes=None, base_dir=None):
    """RGBA (H,W,4) float [0,1] for one overlay at frame
    ``shape`` (H,W), honouring scale/x/y/rotation, or None when
    an image overlay is unreadable (named in ``notes``).

    x/y are the overlay centre as a fraction of frame width/
    height (0.5/0.5 = centred); scale multiplies the contain-fit
    size; rotation is degrees counter-clockwise."""
    overlay = clean_overlay(overlay, notes) \
        if not overlays_are_clean([overlay]) else dict(overlay)
    if overlay is None:
        return None
    canvas = _overlay_canvas(overlay, shape, notes, base_dir)
    if canvas is None:
        return None
    h, w = int(shape[0]), int(shape[1])
    scale = float(overlay.get("scale", 1.0))
    rotation = float(overlay.get("rotation", 0.0))
    cx = float(overlay.get("x", 0.5)) * w
    cy = float(overlay.get("y", 0.5)) * h
    if scale == 1.0 and rotation == 0.0 and \
            abs(cx - w / 2.0) < 0.5 and abs(cy - h / 2.0) < 0.5:
        return canvas
    import cv2
    # Warp about the frame centre for scale/rotation, then shift
    # the centre to (cx, cy): one affine, premultiplied so edge
    # pixels do not bleed colour into transparent areas.
    matrix = cv2.getRotationMatrix2D((w / 2.0, h / 2.0),
                                     rotation, scale)
    matrix[0, 2] += cx - w / 2.0
    matrix[1, 2] += cy - h / 2.0
    premult = canvas.copy()
    premult[..., :3] *= premult[..., 3:4]
    warped = cv2.warpAffine(premult, matrix, (w, h),
                            flags=cv2.INTER_LINEAR,
                            borderMode=cv2.BORDER_CONSTANT,
                            borderValue=0)
    alpha = np.clip(warped[..., 3:4], 0.0, 1.0)
    rgb = np.where(alpha > 1e-6,
                   warped[..., :3] / np.maximum(alpha, 1e-6), 0.0)
    out = np.concatenate([np.clip(rgb, 0, 1), alpha], axis=2)
    return out.astype(np.float32)


def apply_overlays(image, overlays, notes=None, base_dir=None):
    """Composite enabled overlays over ``image`` (H,W,3) in list
    order, each with its blend mode + opacity. No overlays (or
    none enabled) returns the image untouched."""
    out = np.asarray(image, dtype=np.float32)
    for overlay in overlays or []:
        if not isinstance(overlay, dict) or \
                not overlay.get("enabled", True):
            continue
        rgba = render_overlay(overlay, out.shape[:2], notes,
                              base_dir)
        if rgba is None:
            continue
        out = blend_frame(out, rgba, overlay.get("blend", "normal"),
                          overlay.get("opacity", 100))
    return out


# ------------------------------------------------------------------
# build from a job
def _manifest(job_dir):
    path = os.path.join(job_dir, "manifest.json")
    if not os.path.isfile(path):
        raise ValueError(
            f"{job_dir} has no manifest.json -- a timeline is "
            "built from a generated job folder, not a bare "
            "directory of images")
    try:
        with open(path, "rb") as f:
            data = json.loads(f.read())
    except Exception as exc:
        raise ValueError(f"{path} is unreadable/corrupt: {exc}") \
            from None
    if not isinstance(data, dict):
        raise ValueError(f"{path} is not a job manifest")
    return data


def _pass_media(job_dir, name):
    """Relative media ref for a pass + on-disk frame count.

    Sequence folder wins, then pass video, then the multi-layer
    EXR folder -- the same read order relight.read_pass_frame
    uses, so the layer ref names what will actually be read."""
    from . import relight
    folder = os.path.join(job_dir, name)
    if os.path.isdir(folder) and any(
            f.lower().endswith(relight._SEQ_EXTS)
            for f in os.listdir(folder)):
        return name, relight.pass_frame_count(job_dir, name)
    for ext in relight._VIDEO_EXTS:
        if os.path.isfile(os.path.join(job_dir, name + ext)):
            return name + ext, relight.pass_frame_count(job_dir,
                                                        name)
    if relight._exr_files(job_dir):
        count = relight.pass_frame_count(job_dir, name)
        if count:
            return "exr", count
    return name, 0


def _clean_relight_settings(value):
    from . import relight
    if value is None:
        settings = relight.RelightSettings()
    elif isinstance(value, relight.RelightSettings):
        settings = relight.RelightSettings.from_dict(value.to_dict())
    elif isinstance(value, dict):
        settings = relight.RelightSettings.from_dict(value)
    else:
        raise ValueError("relight_settings must be a dict or "
                         "RelightSettings, got "
                         f"{type(value).__name__}")
    return settings


def build_timeline(job_dir, relight_settings=None, name=None):
    """Timeline for a generated job, manifest-exclusive.

    Layers bottom->top: one guide layer per generated pass
    (manifest order, source excluded -- it is the hero), the
    source hero layer, then the relight layer carrying
    ``relight_settings`` (defaults when not given). Lights and
    ambient are mirrored at timeline level from those settings.
    """
    from . import relight
    job_dir = os.path.abspath(str(job_dir))
    manifest = _manifest(job_dir)
    frames = manifest.get("frames")
    if not _is_int(frames) or frames <= 0:
        raise ValueError(
            f"manifest in {job_dir} claims no frames "
            f"(frames={frames!r}); cannot build a timeline")
    passes = manifest.get("passes")
    if not isinstance(passes, list) or not all(
            isinstance(p, str) for p in passes):
        raise ValueError(
            f"manifest in {job_dir} has a corrupt pass list "
            f"({passes!r:.80})")
    fps = relight.job_fps(job_dir)
    resolution = manifest.get("resolution") or [0, 0]
    width = int(resolution[0]) if len(resolution) > 0 and \
        _finite(resolution[0]) else 0
    height = int(resolution[1]) if len(resolution) > 1 and \
        _finite(resolution[1]) else 0
    cuts = sorted({int(c) for c in manifest.get("scene_cuts") or []
                   if _is_int(c) and 0 < c < frames})
    warnings = [str(w) for w in manifest.get("warnings") or []]
    settings = _clean_relight_settings(relight_settings)
    warnings += [f"relight settings adjusted: {note}"
                 for note in settings.adjustments]
    settings_dict = settings.to_dict()

    layers, missing = [], []
    for pass_name in passes:
        media, count = _pass_media(job_dir, pass_name)
        if count == 0:
            missing.append({
                "pass": pass_name,
                "reason": "manifest claims this pass but no "
                          "sequence, video or EXR layer for it "
                          "is on disk"})
        if pass_name == "source":
            continue
        layers.append(new_layer(
            f"pass-{pass_name}", pass_name, "pass", frames,
            media=media, **{"pass": pass_name}, guide=True))
    for pass_name in relight.PASS_NAMES:
        if pass_name not in passes:
            missing.append({"pass": pass_name,
                            "reason": "not generated by this job"})
    if "source" in passes:
        media, _count = _pass_media(job_dir, "source")
    else:
        media = "source"
        warnings.append("manifest does not claim a source pass; "
                        "the hero layer points at source/ anyway")
    layers.append(new_layer("source", "Source", "source", frames,
                            media=media, **{"pass": "source"}))
    layers.append(new_layer(
        "relight", "Relight", "relight", frames,
        relight_settings=copy.deepcopy(settings_dict)))
    tl = {
        "kind": TIMELINE_KIND, "schema": TIMELINE_SCHEMA,
        "name": str(name or os.path.basename(
            job_dir.rstrip(os.sep)) or "timeline"),
        "job_dir": job_dir, "fps": float(fps),
        "frames": int(frames), "width": width, "height": height,
        "scene_cuts": cuts, "markers": [], "layers": layers,
        "lights": copy.deepcopy(settings_dict.get("lights") or []),
        "ambient": {"color": settings_dict.get("ambient_color"),
                    "intensity": settings_dict.get(
                        "ambient_intensity")},
        "relight_settings": settings_dict,
        "warnings": warnings, "missing": missing,
    }
    return tl


# ------------------------------------------------------------------
# validation
def _media_inside_job(media, job_dir):
    """True when ``media`` resolves inside ``job_dir`` (relative
    refs are taken from the job folder)."""
    if not job_dir:
        return True
    root = os.path.realpath(job_dir)
    candidate = media if os.path.isabs(media) else \
        os.path.join(root, media)
    candidate = os.path.realpath(candidate)
    return candidate == root or \
        candidate.startswith(root + os.sep)


def validate_timeline(tl, job_dir=None):
    """{"ok", "errors", "warnings"} for a timeline dict.

    Errors are structural (bad kind/schema/blend, out-of-range
    frames/opacity, duplicate ids, media escaping the job
    folder); warnings are renderable-but-suspicious (a layer
    running past the timeline end, unknown effect types)."""
    errors, warnings = [], []
    if not isinstance(tl, dict):
        return {"ok": False,
                "errors": [f"timeline is not an object "
                           f"({type(tl).__name__})"],
                "warnings": []}
    if tl.get("kind") != TIMELINE_KIND:
        errors.append(f"kind {tl.get('kind')!r} is not "
                      f"{TIMELINE_KIND!r}")
    if tl.get("schema") != TIMELINE_SCHEMA:
        errors.append(f"schema {tl.get('schema')!r} is not "
                      f"{TIMELINE_SCHEMA} (this build reads "
                      f"schema {TIMELINE_SCHEMA})")
    frames = tl.get("frames")
    if not _is_int(frames) or frames <= 0:
        errors.append(f"frames {frames!r} must be a positive "
                      "integer")
        frames = 0
    fps = _finite(tl.get("fps"))
    if fps is None or not 0 < fps <= 1000:
        errors.append(f"fps {tl.get('fps')!r} must be in (0, 1000]")
    for key in ("width", "height"):
        value = tl.get(key, 0)
        if not _is_int(value) or value < 0:
            errors.append(f"{key} {value!r} must be a "
                          "non-negative integer")
    cuts = tl.get("scene_cuts") or []
    if not isinstance(cuts, list) or not all(
            _is_int(c) and 0 <= c < max(frames, 1) for c in cuts):
        errors.append(f"scene_cuts {cuts!r:.80} must be frame "
                      "numbers inside the timeline")
    try:
        clean_markers(tl.get("markers"),
                      frames=frames or None)
    except ValueError as exc:
        errors.append(str(exc))
    root = job_dir or tl.get("job_dir")
    layers = tl.get("layers")
    if not isinstance(layers, list):
        errors.append("layers must be a list")
        layers = []
    seen_ids = set()
    for i, layer in enumerate(layers):
        label = f"layer {i + 1}"
        if not isinstance(layer, dict):
            errors.append(f"{label} is not an object")
            continue
        lid = layer.get("id")
        if not isinstance(lid, str) or not lid.strip():
            errors.append(f"{label} has no usable id")
        elif lid in seen_ids:
            errors.append(f"duplicate layer id {lid!r}")
        else:
            seen_ids.add(lid)
            label = f"layer {lid!r}"
        if layer.get("kind") not in LAYER_KINDS:
            errors.append(f"{label} kind {layer.get('kind')!r} "
                          f"is not one of {', '.join(LAYER_KINDS)}")
        if layer.get("blend", "normal") not in BLEND_MODES:
            errors.append(f"{label} blend "
                          f"{layer.get('blend')!r} is not one of "
                          f"{', '.join(BLEND_MODES)}")
        opacity = _finite(layer.get("opacity", 100))
        if opacity is None or not 0 <= opacity <= 100:
            errors.append(f"{label} opacity "
                          f"{layer.get('opacity')!r} must be 0..100")
        start = layer.get("start_frame", 0)
        in_frame = layer.get("in_frame", 0)
        duration = layer.get("duration_frames")
        for key, value in (("start_frame", start),
                           ("in_frame", in_frame),
                           ("duration_frames", duration)):
            if not _is_int(value):
                errors.append(f"{label} {key} {value!r} must be "
                              "an integer")
        if _is_int(start) and start < 0:
            errors.append(f"{label} start_frame {start} is "
                          "negative")
        if _is_int(in_frame) and in_frame < 0:
            errors.append(f"{label} in_frame {in_frame} is "
                          "negative")
        if _is_int(duration) and duration <= 0:
            errors.append(f"{label} duration_frames {duration} "
                          "must be positive")
        if frames and _is_int(start) and start >= frames:
            errors.append(f"{label} starts at frame {start}, at "
                          f"or past the {frames}-frame timeline end")
        elif frames and _is_int(start) and _is_int(duration) and \
                start + duration > frames:
            warnings.append(
                f"{label} runs to frame {start + duration}, past "
                f"the {frames}-frame timeline end; the tail "
                "never renders")
        for key in ("enabled", "guide"):
            if key in layer and not isinstance(layer[key], bool):
                errors.append(f"{label} {key} {layer[key]!r} is "
                              "not true/false")
        media = layer.get("media")
        if media is not None:
            if not isinstance(media, str) or not media:
                errors.append(f"{label} media {media!r:.60} is "
                              "not a path")
            elif layer.get("kind") in ("media", "audio"):
                pass  # bin media lives wherever the user keeps it
            elif root and not _media_inside_job(media, root):
                errors.append(
                    f"{label} media {media!r} escapes the job "
                    f"folder {root!r}; layer media must live "
                    "inside the job (copy the file in first)")
        overlay = layer.get("overlay")
        if layer.get("kind") == "overlay":
            if not isinstance(overlay, dict):
                errors.append(f"{label} is an overlay layer "
                              "without an overlay object")
            else:
                notes = []
                clean_overlay(overlay, notes)
                warnings += [f"{label}: {n}" for n in notes]
                path = overlay.get("path") or ""
                if path and root and \
                        not _media_inside_job(path, root):
                    errors.append(
                        f"{label} overlay image {path!r} escapes "
                        f"the job folder {root!r}; copy the "
                        "image into the job first")
        effects = layer.get("effects") or []
        if not isinstance(effects, list):
            errors.append(f"{label} effects must be a list")
        else:
            for effect in effects:
                if isinstance(effect, dict) and \
                        effect.get("effect_id"):
                    # Compound Color Correction stack layer.
                    from . import effects as _fx
                    try:
                        _fx.validate_stack([effect])
                    except ValueError as exc:
                        errors.append(
                            f"{label} colour stack layer "
                            f"{effect.get('effect_id')!r}: {exc}")
                    continue
                if not isinstance(effect, dict) or \
                        not isinstance(effect.get("type"), str):
                    errors.append(f"{label} effect {effect!r:.60} "
                                  "needs a type")
                elif effect["type"] not in EFFECT_TYPES:
                    warnings.append(
                        f"{label} effect {effect['type']!r} is "
                        "not a known post effect; it will be "
                        "skipped at render")
                if isinstance(effect, dict) and \
                        not isinstance(effect.get("params", {}),
                                       dict):
                    errors.append(f"{label} effect "
                                  f"{effect.get('type')!r} params "
                                  "must be an object")
        keyframes = layer.get("keyframes") or []
        if not isinstance(keyframes, list):
            errors.append(f"{label} keyframes must be a list")
        else:
            for kf in keyframes:
                if not isinstance(kf, dict) or \
                        not _is_int(kf.get("frame")) or \
                        not isinstance(kf.get("property"), str):
                    errors.append(f"{label} keyframe {kf!r:.60} "
                                  "needs an integer frame and a "
                                  "property")
                    continue
                if frames and not 0 <= kf["frame"] < frames:
                    warnings.append(
                        f"{label} keyframe at frame {kf['frame']} "
                        f"is outside the {frames}-frame timeline")
                if kf.get("easing", "linear") not in EASINGS:
                    errors.append(
                        f"{label} keyframe easing "
                        f"{kf.get('easing')!r} is not one of "
                        f"{', '.join(EASINGS)}")
        if layer.get("transition_in") is not None:
            try:
                trans = clean_transition(
                    layer["transition_in"],
                    f"{label} transition_in")
            except ValueError as exc:
                errors.append(str(exc))
            else:
                if _is_int(duration) and \
                        trans["duration_frames"] > duration:
                    warnings.append(
                        f"{label} transition runs "
                        f"{trans['duration_frames']} frames, "
                        f"longer than the {duration}-frame "
                        "layer; it never finishes")
        settings = layer.get("relight_settings")
        if settings is not None and not isinstance(settings, dict):
            errors.append(f"{label} relight_settings must be an "
                          "object or null")
        for payload, cleaner in (("transform", clean_transform),
                                 ("key", clean_key),
                                 ("unmult", clean_unmult)):
            if layer.get(payload) is not None:
                if not isinstance(layer[payload], dict):
                    errors.append(
                        f"{label} {payload} must be an object "
                        "or null")
                else:
                    notes = []
                    cleaner(layer[payload], notes)
                    warnings += [f"{label}: {n}" for n in notes]
        if layer.get("kind") in ("media", "audio") and \
                not layer.get("media"):
            errors.append(f"{label} is a {layer.get('kind')} "
                          "layer without a media path")
    if tl.get("relight_settings") is not None and \
            not isinstance(tl.get("relight_settings"), dict):
        errors.append("relight_settings must be an object or null")
    media_bin = tl.get("media_bin")
    if media_bin is not None:
        if not isinstance(media_bin, list):
            errors.append("media_bin must be a list")
        else:
            for i, entry in enumerate(media_bin):
                if not isinstance(entry, dict) or \
                        not entry.get("path"):
                    errors.append(
                        f"media_bin entry {i + 1} needs a path")
                elif entry.get("kind") not in MEDIA_KINDS:
                    warnings.append(
                        f"media_bin entry {i + 1} kind "
                        f"{entry.get('kind')!r} is not "
                        f"{'/'.join(MEDIA_KINDS)}")
    return {"ok": not errors, "errors": errors,
            "warnings": warnings}


def _require_valid(tl):
    report = validate_timeline(tl)
    if not report["ok"]:
        raise ValueError("invalid timeline: " +
                         "; ".join(report["errors"]))
    return report


# ------------------------------------------------------------------
# editing operations (each returns a NEW timeline; input untouched)
def split_layer(tl, layer_id, frame):
    """Split a layer at absolute timeline ``frame`` (strictly
    inside it). The right segment keeps media sync (in_frame
    advances), gets its own id and a deep copy of effects/
    relight_settings, so the two segments can carry different
    looks -- the scene-cut workflow. Keyframes stay at their
    absolute frames on whichever side they fall."""
    out = copy.deepcopy(tl)
    layer = get_layer(out, layer_id)
    start, duration = layer["start_frame"], layer["duration_frames"]
    if not _is_int(frame) or not start < frame < start + duration:
        raise ValueError(
            f"split frame {frame!r} must be strictly inside "
            f"layer {layer_id!r} (frames {start}.."
            f"{start + duration - 1})")
    right = copy.deepcopy(layer)
    right["id"] = _unique_id(out, f"{layer_id}-b")
    right["name"] = f"{layer.get('name', layer_id)} (2)"
    right["start_frame"] = int(frame)
    right["in_frame"] = int(layer.get("in_frame", 0)) + \
        (int(frame) - start)
    right["duration_frames"] = start + duration - int(frame)
    # The right segment is a continuation, not an entrance:
    # inheriting transition_in would dissolve mid-clip.
    right["transition_in"] = None
    layer["duration_frames"] = int(frame) - start
    layer["keyframes"] = [kf for kf in layer.get("keyframes") or []
                          if kf.get("frame", 0) < frame]
    right["keyframes"] = [kf for kf in right.get("keyframes") or []
                          if kf.get("frame", 0) >= frame]
    index = out["layers"].index(layer)
    out["layers"].insert(index + 1, right)
    return out


def trim_layer(tl, layer_id, start_frame=None, duration_frames=None,
               in_frame=None, end_frame=None):
    """Trim a layer. Moving ``start_frame`` alone keeps media
    sync (in_frame shifts by the same delta, duration shrinks
    from the head); pass ``in_frame`` explicitly to slip the
    media instead. ``end_frame`` is exclusive."""
    out = copy.deepcopy(tl)
    layer = get_layer(out, layer_id)
    old_start = layer["start_frame"]
    if start_frame is not None:
        if not _is_int(start_frame) or start_frame < 0:
            raise ValueError(f"start_frame {start_frame!r} must "
                             "be a non-negative integer")
        delta = int(start_frame) - old_start
        layer["start_frame"] = int(start_frame)
        if in_frame is None:
            layer["in_frame"] = int(layer.get("in_frame", 0)) + delta
            if layer["in_frame"] < 0:
                raise ValueError(
                    f"trimming layer {layer_id!r} to frame "
                    f"{start_frame} would need media frame "
                    f"{layer['in_frame']}; slip in_frame instead")
        if duration_frames is None and end_frame is None:
            layer["duration_frames"] = \
                int(layer["duration_frames"]) - delta
    if in_frame is not None:
        if not _is_int(in_frame) or in_frame < 0:
            raise ValueError(f"in_frame {in_frame!r} must be a "
                             "non-negative integer")
        layer["in_frame"] = int(in_frame)
    if end_frame is not None:
        if not _is_int(end_frame):
            raise ValueError(f"end_frame {end_frame!r} must be "
                             "an integer")
        duration_frames = int(end_frame) - layer["start_frame"]
    if duration_frames is not None:
        if not _is_int(duration_frames) or duration_frames <= 0:
            raise ValueError(
                f"duration_frames {duration_frames!r} must be a "
                "positive integer")
        layer["duration_frames"] = int(duration_frames)
    if layer["duration_frames"] <= 0:
        raise ValueError(f"trim would leave layer {layer_id!r} "
                         "with no frames")
    frames = out.get("frames") or 0
    if frames and layer["start_frame"] >= frames:
        raise ValueError(f"layer {layer_id!r} would start at "
                         f"{layer['start_frame']}, past the "
                         f"{frames}-frame timeline")
    return out


def duplicate_layer(tl, layer_id, name=None):
    """Copy a layer directly above the original (new id)."""
    out = copy.deepcopy(tl)
    layer = get_layer(out, layer_id)
    dup = copy.deepcopy(layer)
    dup["id"] = _unique_id(out, f"{layer_id}-copy")
    dup["name"] = name or f"{layer.get('name', layer_id)} copy"
    out["layers"].insert(out["layers"].index(layer) + 1, dup)
    return out


def delete_layer(tl, layer_id):
    out = copy.deepcopy(tl)
    layer = get_layer(out, layer_id)
    out["layers"].remove(layer)
    return out


def reorder_layer(tl, layer_id, new_index):
    """Move a layer to ``new_index`` in the bottom->top stack
    (0 = bottom). Out-of-range is an error, not a clamp -- a UI
    drag that lands nowhere should say so."""
    out = copy.deepcopy(tl)
    layer = get_layer(out, layer_id)
    count = len(out["layers"])
    if not _is_int(new_index) or not 0 <= new_index < count:
        raise ValueError(f"new_index {new_index!r} must be "
                         f"0..{count - 1}")
    out["layers"].remove(layer)
    out["layers"].insert(int(new_index), layer)
    return out


def add_layer(tl, layer, index=None):
    """Insert a layer dict (id uniquified) at ``index`` (default
    top). Returns the new timeline; the inserted id is the last
    layer's / layer at index -- read it back if it collided."""
    out = copy.deepcopy(tl)
    layer = copy.deepcopy(layer)
    if layer.get("kind") not in LAYER_KINDS:
        raise ValueError(f"layer kind {layer.get('kind')!r} is "
                         f"not one of {', '.join(LAYER_KINDS)}")
    layer.setdefault("id", _slug(layer.get("name", "layer")))
    layer["id"] = _unique_id(out, layer["id"])
    for key, default in (("start_frame", 0), ("in_frame", 0),
                         ("duration_frames", out.get("frames", 1)),
                         ("enabled", True), ("guide", False),
                         ("blend", "normal"), ("opacity", 100),
                         ("effects", []), ("relight_settings", None),
                         ("keyframes", []), ("media", None),
                         ("pass", None), ("transform", None),
                         ("key", None), ("unmult", None)):
        layer.setdefault(key, default)
    if index is None:
        out["layers"].append(layer)
    else:
        if not _is_int(index) or not 0 <= index <= len(out["layers"]):
            raise ValueError(f"index {index!r} must be "
                             f"0..{len(out['layers'])}")
        out["layers"].insert(int(index), layer)
    return out


def add_overlay(tl, overlay, name=None, start_frame=0,
                duration_frames=None, index=None):
    """Add an overlay layer (image/gradient/solid) on top (or at
    ``index``). ``overlay`` is the overlay dict; its blend/
    opacity become the layer's, so the layer controls and the
    overlay payload never disagree."""
    notes = []
    cleaned = clean_overlay(overlay, notes)
    if cleaned is None:
        raise ValueError("; ".join(notes) or "bad overlay")
    frames = int(tl.get("frames") or 1)
    layer = new_layer(
        cleaned["id"], name or cleaned["id"], "overlay",
        duration_frames if duration_frames is not None
        else frames - int(start_frame),
        start_frame=int(start_frame), blend=cleaned["blend"],
        opacity=cleaned["opacity"], overlay=cleaned,
        media=cleaned["path"] or None)
    return add_layer(tl, layer, index=index)


# ------------------------------------------------------------------
# keyframes
def _ease(t, easing):
    if easing == "hold":
        return 0.0
    if easing == "smooth" or easing == "ease_in_out":
        return t * t * (3.0 - 2.0 * t)
    if easing == "ease_in":
        return t * t
    if easing == "ease_out":
        return 1.0 - (1.0 - t) * (1.0 - t)
    return t


def evaluate_keyframes(layer, frame):
    """{property: value} at ``frame``: numeric keyframes
    interpolate (easing of the earlier keyframe governs the
    segment); before the first / after the last the nearest
    value holds. Non-numeric values hold until replaced."""
    by_property = {}
    for kf in layer.get("keyframes") or []:
        if isinstance(kf, dict) and _is_int(kf.get("frame")):
            by_property.setdefault(kf.get("property"), []).append(kf)
    out = {}
    for prop, kfs in by_property.items():
        kfs = sorted(kfs, key=lambda k: k["frame"])
        if frame <= kfs[0]["frame"]:
            out[prop] = kfs[0].get("value")
            continue
        if frame >= kfs[-1]["frame"]:
            out[prop] = kfs[-1].get("value")
            continue
        for a, b in zip(kfs, kfs[1:]):
            if a["frame"] <= frame < b["frame"]:
                va, vb = _finite(a.get("value")), \
                    _finite(b.get("value"))
                if va is None or vb is None:
                    out[prop] = a.get("value")
                else:
                    t = (frame - a["frame"]) / \
                        max(b["frame"] - a["frame"], 1)
                    out[prop] = va + (vb - va) * _ease(
                        t, a.get("easing", "linear"))
                break
    return out


# ------------------------------------------------------------------
# compositing
def _effect_settings(effects, notes):
    """Effect list -> (post settings dict, simple effect names).

    A post effect's params are {"value": x} or the setting name
    itself ({"saturation": 0.5}); both spellings occur in UIs."""
    post, simple = {}, []
    for effect in effects or []:
        if not isinstance(effect, dict):
            continue
        if effect.get("effect_id"):
            continue  # compound stack layer: apply_effects runs it
        etype = effect.get("type")
        params = effect.get("params") or {}
        if etype in SIMPLE_EFFECT_TYPES:
            simple.append(etype)
        elif etype in POST_EFFECT_TYPES:
            value = params.get("value", params.get(etype))
            if _finite(value) is None:
                _note(notes, f"effect {etype!r} has no numeric "
                             "value; skipped")
            else:
                post[etype] = float(value)
        else:
            _note(notes, f"unknown effect {etype!r} skipped")
    return post, simple


def apply_effects(image, effects, frame_index=0, notes=None,
                  components=None):
    """Apply a layer's named post-effect subset (+ invert/
    grayscale) to an image via the relight post chain."""
    post, simple = _effect_settings(effects, notes)
    out = np.asarray(image, dtype=np.float32)
    # Color Correction stack layers (schema-v2 entries with
    # effect_id) run in list order through the same apply_stack
    # the CC tab previews/exports with, interleaved honestly:
    # they grade first, then the legacy simple/post subset.
    stack = [e for e in (effects or [])
             if isinstance(e, dict) and e.get("effect_id")]
    if stack:
        from . import effects as effects_mod
        try:
            out, stack_notes = effects_mod.apply_stack(
                out, stack, frame_index=int(frame_index))
        except ValueError as exc:
            _note(notes, f"colour stack layer skipped: {exc}")
        else:
            for note in stack_notes:
                _note(notes, note)
    for name in simple:
        if name == "invert":
            out = 1.0 - np.clip(out, 0, 1)
        elif name == "grayscale":
            grey = out.mean(axis=2, keepdims=True)
            out = np.repeat(grey, 3, axis=2).astype(np.float32)
    if post:
        from . import relight
        settings = relight.RelightSettings.from_dict(post)
        for note in settings.adjustments:
            _note(notes, f"effect adjusted: {note}")
        out = relight.apply_post_chain(
            out, settings, components=components,
            frame_index=int(frame_index), notes=notes)
    return np.clip(out, 0, 1).astype(np.float32)


def _layer_image(layer, frame, layer_images, relight_fn, notes):
    """Image for an image-bearing layer, or None (noted)."""
    source_frame = layer_source_frame(layer, frame)
    if layer_images is not None:
        for key in (layer.get("id"), layer.get("pass")):
            if key is not None and key in layer_images:
                value = layer_images[key]
                if callable(value):
                    return value(layer, source_frame)
                return value
    if layer.get("kind") == "relight" and relight_fn is not None:
        return relight_fn(layer, frame, source_frame)
    return None


def composite_timeline(tl, frame_index, layer_images=None,
                       relight_fn=None, notes=None, base_dir=None,
                       alpha_fn=None, alpha_mattes=None):
    """Composite one timeline frame (H,W,3) float [0,1].

    ``layer_images`` maps layer id (or pass name) to an array or
    a callable(layer, source_frame) -> array; ``relight_fn``
    (layer, frame, source_frame) -> array renders relight layers
    when no image is supplied for them. Layers render bottom->
    top honouring active range, blend, (keyframed) opacity and
    per-layer effects; effect/adjustment layers grade the stack
    below them; overlay layers render their overlay payload;
    light layers render a radial colour wash. The canvas starts
    black at the timeline size (or the first image's size)."""
    if not _is_int(frame_index) or frame_index < 0:
        raise ValueError(f"frame_index {frame_index!r} must be a "
                         "non-negative integer")
    frame = int(frame_index)
    width, height = int(tl.get("width") or 0), \
        int(tl.get("height") or 0)
    canvas = np.zeros((height, width, 3), np.float32) \
        if width and height else None
    for layer in active_layers(tl, frame):
        kind = layer.get("kind")
        keyframed = evaluate_keyframes(layer, frame)
        opacity = keyframed.get("opacity", layer.get("opacity", 100))
        trans = transition_at(layer, frame)
        dip_applied = False
        if trans is not None:
            opacity = float(opacity) * trans["opacity_scale"]
            if trans["dip_amount"] and canvas is not None:
                color = np.array(trans["dip_color"],
                                 np.float32)
                canvas = canvas.copy()
                canvas[..., :3] = (
                    canvas[..., :3] * (1.0 - trans["dip_amount"])
                    + color * trans["dip_amount"])
                dip_applied = True
        if kind == "audio":
            _note(notes, f"audio layer {layer.get('id')!r} is a "
                         "waveform reference; timeline renders "
                         "silent")
            continue
        if kind in ("effect", "adjustment"):
            if canvas is None:
                _note(notes, f"{kind} layer {layer.get('id')!r} "
                             "has nothing below it; skipped")
                continue
            graded = apply_effects(
                canvas, layer.get("effects") or [], frame, notes)
            settings = layer.get("relight_settings") or {}
            post = {k: v for k, v in settings.items()
                    if k in POST_EFFECT_TYPES}
            if post:
                graded = apply_effects(
                    graded,
                    [{"type": k, "params": {"value": v}}
                     for k, v in post.items()], frame, notes)
            canvas = blend_frame(canvas, graded, "normal", opacity)
            continue
        if kind == "overlay":
            shape = canvas.shape[:2] if canvas is not None else \
                (height, width)
            if not shape[0] or not shape[1]:
                _note(notes, f"overlay layer {layer.get('id')!r} "
                             "needs a timeline size or a layer "
                             "below it; skipped")
                continue
            image = _layer_image(layer, frame, layer_images,
                                 relight_fn, notes)
            if image is None:
                image = render_overlay(
                    layer.get("overlay") or {}, shape, notes,
                    base_dir or tl.get("job_dir"))
            if image is None:
                continue
        elif kind == "light":
            shape = canvas.shape[:2] if canvas is not None else \
                (height, width)
            if not shape[0] or not shape[1]:
                continue
            light = layer.get("light") or {}
            image = _layer_image(layer, frame, layer_images,
                                 relight_fn, notes)
            if image is None:
                image = render_overlay({
                    "id": layer.get("id"), "source": "gradient",
                    "gradient": "radial",
                    "color": light.get("color", "#ffffff"),
                    "color2": "#000000",
                    "x": light.get("x", 0.5),
                    "y": light.get("y", 0.5),
                    "scale": light.get("scale", 1.0),
                }, shape, notes)
            if image is None:
                continue
        else:  # source / pass / relight / media
            image = _layer_image(layer, frame, layer_images,
                                 relight_fn, notes)
            if image is None:
                _note(notes, f"layer {layer.get('id')!r} "
                             f"({kind}) has no image for frame "
                             f"{frame}; skipped")
                continue
        image = np.asarray(image, dtype=np.float32)
        if image.ndim == 2:
            image = np.repeat(image[..., None], 3, axis=2)
        if canvas is None:
            canvas = np.zeros(image.shape[:2] + (3,), np.float32)
        if trans is not None and trans["dip_amount"] and \
                not dip_applied:
            # Nothing below: the dip colour is the backdrop
            # the incoming layer fades up from.
            color = np.array(trans["dip_color"], np.float32)
            canvas = canvas.copy()
            canvas[..., :3] = (
                canvas[..., :3] * (1.0 - trans["dip_amount"])
                + color * trans["dip_amount"])
        if layer.get("effects"):
            rgb = image[..., :3]
            graded = apply_effects(rgb, layer["effects"], frame,
                                   notes)
            image = np.concatenate([graded, image[..., 3:]],
                                   axis=2) if image.shape[2] >= 4 \
                else graded
        # Unmult + green-screen key (v0.316.0), then transform.
        # Media layers contain-fit to the canvas; pass/source
        # layers keep the strict size contract unless a
        # transform is set (then the transform places them).
        matte = (alpha_mattes or {}).get(layer.get("id"))
        image = apply_layer_key(image, layer, alpha_matte=matte,
                                notes=notes, alpha_fn=alpha_fn)
        transform = clean_transform(layer.get("transform"))
        if image.shape[:2] != canvas.shape[:2] or \
                transform != TRANSFORM_DEFAULTS:
            if kind in ("media", "overlay", "light") or \
                    transform != TRANSFORM_DEFAULTS:
                image = transform_frame(
                    image, transform, canvas.shape[:2])
            else:
                raise ValueError(
                    f"layer {layer.get('id')!r} image is "
                    f"{image.shape[1]}x{image.shape[0]}, timeline "
                    f"canvas is {canvas.shape[1]}x"
                    f"{canvas.shape[0]}")
        canvas = blend_frame(canvas, image,
                             layer.get("blend", "normal"), opacity)
    if canvas is None:
        raise ValueError(
            f"no active layer renders frame {frame} and the "
            "timeline has no width/height to make a canvas")
    return np.clip(canvas, 0, 1).astype(np.float32)


# ------------------------------------------------------------------
# rendering from a job folder
def _job_pass_frame(job_dir, name, index, cache):
    key = (name, int(index))
    if key not in cache:
        from . import relight
        frame = relight.read_pass_frame(job_dir, name, int(index))
        if frame is not None and name == "depth":
            frame = relight.internal_depth_frame(job_dir, frame)
        cache[key] = frame
    return cache[key]


def render_timeline_frame(tl, frame_index, job_dir=None,
                          notes=None, _cache=None):
    """Render one frame from the job's passes: source/pass layers
    read their pass, relight layers run the relight engine with
    THEIR segment settings (so a split at a scene cut changes
    look exactly at the boundary), overlays/effects composite
    over the top."""
    from . import relight
    job_dir = job_dir or tl.get("job_dir")
    needs_job = any(
        layer.get("kind") in ("source", "pass", "relight")
        for layer in tl.get("layers") or [])
    if not job_dir and needs_job:
        raise ValueError("timeline has no job_dir to render from")
    cache = _cache if _cache is not None else {}

    def media_image(layer, source_frame):
        """Bin media frame: still image, or video frame seeked
        by source_frame (capture cached per path)."""
        path = layer.get("media") or ""
        if not os.path.isfile(path):
            _note(notes, f"media layer {layer.get('id')!r} file "
                         f"{path or '(no path)'!r} is missing; "
                         "skipped")
            return None
        kind = layer.get("media_kind") or media_kind_for_path(path)
        if kind == "image":
            key = ("media-image", path)
            if key not in cache:
                from . import io_utils
                rgb, alpha = io_utils.load_image_rgba(path)
                cache[key] = np.concatenate(
                    [rgb, alpha[..., None]], axis=2)
            return cache[key]
        if kind == "video":
            import cv2
            cap_key = ("media-cap", path)
            cap = cache.get(cap_key)
            if cap is None:
                cap = cv2.VideoCapture(path)
                cache[cap_key] = cap
            if not cap.isOpened():
                _note(notes, f"media layer {layer.get('id')!r} "
                             f"video {path!r} would not open; "
                             "skipped")
                return None
            total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
            index = int(source_frame)
            if total > 0:
                index = max(0, min(index, total - 1))
            cap.set(cv2.CAP_PROP_POS_FRAMES, index)
            ok, frame = cap.read()
            if not ok or frame is None:
                _note(notes, f"media layer {layer.get('id')!r} "
                             f"has no frame {index}; skipped")
                return None
            return (frame[..., ::-1].astype(np.float32) / 255.0)
        return None

    # AI green-screen mattes: job alpha pass for job layers;
    # the alpha model (local files only -- a preview never
    # triggers a download) for bin media. Unavailable model =
    # named note via apply_layer_key, layer shown unkeyed.
    alpha_mattes = {}
    alpha_backend = []

    def alpha_fn(rgb):
        if not alpha_backend:
            try:
                from . import backends
                alpha_backend.append(backends.BiRefNetOnnx(
                    local_files_only=True))
            except Exception:
                alpha_backend.append(None)
        backend = alpha_backend[0]
        if backend is None:
            return None
        return backend.alpha(rgb)

    def layer_image(layer, source_frame):
        pass_name = layer.get("pass") or (
            "source" if layer.get("kind") == "source" else None)
        if not pass_name:
            return None
        return _job_pass_frame(job_dir, pass_name, source_frame,
                               cache)

    def relight_layer(layer, frame, source_frame):
        source = _job_pass_frame(job_dir, "source", source_frame,
                                 cache)
        if source is None:
            _note(notes, f"relight layer {layer.get('id')!r}: no "
                         f"source frame {source_frame} in "
                         f"{job_dir}; skipped")
            return None
        passes = {}
        for pass_name in relight.PASS_NAMES:
            if pass_name == "source":
                continue
            arr = _job_pass_frame(job_dir, pass_name, source_frame,
                                  cache)
            if arr is not None:
                passes[pass_name] = arr
        settings_dict = layer.get("relight_settings") or \
            tl.get("relight_settings") or {}
        settings = relight.RelightSettings.from_dict(settings_dict)
        # Keyframed light animation interpolates over the JOB
        # frames, exactly like the studio preview and the direct
        # relight render -- the timeline used to hold the start
        # look for every frame, silently dropping the animation.
        count = relight.pass_frame_count(job_dir, "source")
        settings = relight.interpolated_settings(
            settings,
            int(source_frame) / (count - 1) if count > 1 else 0.0)
        image, components = relight.relight_frame(
            source, passes, settings, return_components=True,
            frame_index=int(source_frame))
        for note in components.get("derived") or []:
            _note(notes, f"relight layer {layer.get('id')!r}: "
                         f"{note}")
        return image

    layer_images = {}
    for layer in tl.get("layers") or []:
        if layer.get("kind") in ("source", "pass"):
            layer_images[layer["id"]] = layer_image
        elif layer.get("kind") == "media":
            layer_images[layer["id"]] = media_image
        # Job alpha pass is the AI key matte for job layers.
        if job_dir and clean_key(layer.get("key"))["mode"] == \
                "ai_alpha" and layer.get("kind") in (
                "source", "pass", "relight"):
            src_frame = layer_source_frame(layer, frame_index)
            matte = _job_pass_frame(job_dir, "alpha", src_frame,
                                    cache)
            if matte is not None:
                alpha_mattes[layer["id"]] = matte
    return composite_timeline(tl, frame_index,
                              layer_images=layer_images,
                              relight_fn=relight_layer,
                              notes=notes, base_dir=job_dir,
                              alpha_fn=alpha_fn,
                              alpha_mattes=alpha_mattes)


def render_timeline(tl, out_dir, start_frame=0, end_frame=None,
                    job_dir=None, progress=None, cancel_event=None):
    """Render a frame sequence to ``out_dir``/frame_%04d.png
    (1-based names, timeline frame order). Returns a report
    {out_dir, frames, files, warnings}. Refuses to write into
    the job's pass folders."""
    from . import io_utils
    _require_valid(tl)
    total = int(tl["frames"])
    end = total if end_frame is None else int(end_frame)
    start = int(start_frame)
    if not 0 <= start < end <= total:
        raise ValueError(f"frame range {start}..{end} is outside "
                         f"the {total}-frame timeline")
    job = os.path.realpath(job_dir or tl.get("job_dir") or "")
    out = os.path.realpath(str(out_dir))
    if job and (out == job or out.startswith(job + os.sep)):
        # Rendering into the job would overwrite passes the
        # timeline itself reads (relight renders to <job>/relit
        # through its own snapshot machinery, not here).
        raise ValueError(
            f"timeline render output {out_dir!r} is inside the "
            f"job folder {job!r}; choose a folder outside it so "
            "the passes being read are never overwritten")
    os.makedirs(out, exist_ok=True)
    notes, files = [], []
    for frame in range(start, end):
        if cancel_event is not None and cancel_event.is_set():
            # Render-queue cancel (bundle 19): stop between
            # frames; frames already written stay, named as a
            # partial sequence by the queue history.
            from .pipeline import CancelledError
            raise CancelledError(
                f"timeline render cancelled at frame "
                f"{frame - start + 1}/{end - start}; "
                f"{len(files)} frame(s) already written in "
                f"{out} are a partial sequence")
        image = render_timeline_frame(tl, frame, job_dir=job or None,
                                      notes=notes, _cache={})
        path = os.path.join(out, f"frame_{frame + 1:04d}.png")
        io_utils.save_png(path, image)
        files.append(path)
        if progress is not None:
            progress(frame - start + 1, end - start)
    # Exclusive publish, like relight/CC: a work-area or shortened
    # re-render into the same folder used to leave the previous
    # render's frames outside the range, so importing the folder
    # composited two looks while the report named only the new
    # count. Only frame_*.png AMVFX writes are removed, and only
    # after a complete render (a cancel keeps its partial).
    produced = {os.path.basename(p) for p in files}
    stale_removed = 0
    for fn in sorted(os.listdir(out)):
        if fn.startswith("frame_") and fn.lower().endswith(".png") \
                and fn not in produced:
            try:
                os.unlink(os.path.join(out, fn))
                stale_removed += 1
            except OSError as exc:
                notes.append(
                    f"could not remove stale timeline frame {fn} "
                    f"from the previous render ({exc}) — it may "
                    "show the old look; delete it manually")
    if stale_removed:
        notes.append(
            f"removed {stale_removed} stale frame(s) from the "
            "previous timeline render outside this range")
    return {"out_dir": out, "frames": len(files), "files": files,
            "stale_frames_removed": stale_removed,
            "start_frame": start, "end_frame": end,
            "frame_range": {"start": start, "end": end - 1},
            "fps": tl.get("fps"),
            # Audio truth (bundle 18): the timeline renders a
            # PNG sequence, which cannot carry audio; the
            # waveform lane is for sync reference only.
            "audio": {"ok": False, "mode": "none",
                      "note": "timeline renders a PNG sequence "
                              "— silent by design; mux the "
                              "original audio in your editor "
                              "(the waveform lane is the sync "
                              "reference)"},
            "warnings": list(dict.fromkeys(notes))}


# ------------------------------------------------------------------
# JSON save/load
def save_timeline(tl, path):
    """Validate + atomically write timeline JSON."""
    _require_valid(tl)
    folder = os.path.dirname(os.path.abspath(str(path)))
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=".amvfx-",
                               suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(tl, f, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise
    return str(path)


def load_timeline(path):
    """Read + validate timeline JSON (a library entry wrapping a
    timeline is unwrapped)."""
    with open(path, "rb") as f:
        data = json.loads(f.read())
    if isinstance(data, dict) and \
            isinstance(data.get("timeline"), dict) and \
            data.get("kind") != TIMELINE_KIND:
        data = data["timeline"]
    _require_valid(data)
    return data
