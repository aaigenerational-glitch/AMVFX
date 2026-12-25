"""Effects & Colour engine v2 (John 2026-12-20).

The v1 registry listed 164 single-slider entries (45 pass + 64
relight + 45 stage + 10 new); 124 had one param, 32 had none, 27
relight entries were silent no-ops in the stack preview (non-post
fields and pseudo light fields compiled to flat keys the post
chain ignores), all 45 stage entries were skipped in preview,
and compile_stack dropped colour/fx/clean layers, collapsed
duplicates last-wins and discarded mix.

V2 merges singleton groups into compound effects with grouped,
typed parameters (float/int/color/points/enum/bool/text, each
with default, neutral, min/max, step and group). Every legacy
effect_id is an alias that migrates saved stacks/presets onto
the compound effect (other params filled neutral, so a legacy
stack renders as it did). Layer schema v2 is
{uid, effect_id, name, enabled, opacity, blend, params, target,
locked}; legacy mix migrates to opacity. apply_stack renders
each layer to its own buffer and composites it with
timeline.blend_frame (15 modes), so duplicates are meaningful
and bypass/opacity/blend/target all do what they say.

Every registry entry is executable in the stack preview, or
honestly excluded: descriptor previewable=False with a reason
(shape-changing geometry and alpha-producing matte ops, which
belong in the pass chain, not a colour stack). Non-post relight
fields render as defined approximations against the supplied
passes (noted per layer); stage effects composite the subject
over a plate (supplied background/plate pass, else a derived
dimmed/blurred backdrop, noted). compile_stack preserves every
layer (ordered sections + full layer list) and additionally
emits the flat relight/stage dicts the engines consume, with
notes for params the flat dicts cannot carry.
"""
import json
import math
import os
import re
import uuid

import numpy as np

from . import character_stage, relight
from .timeline import BLEND_MODES, blend_frame

SCHEMA = 2
CATEGORIES = ["Colour", "Blur/Sharpen", "Glow/Bloom", "Shadow",
              "Cleaning", "Distortion", "Stylize"]
# MBL-style chain stages each effect belongs to.
STAGES = ["Subject", "Matte", "Lens", "Camera", "Post"]
TARGETS = ("frame", "subject", "background")
# Colour management (MBL Input/Output blocks, v0.311.0): the
# chain grades in sRGB-encoded values (as it always has); the
# fixed Input block declares what the incoming frame values
# are and the fixed Output block what the rendered values
# should be. Only transfer functions differ -- Rec.709 shares
# sRGB primaries, so no gamut mapping is claimed or faked.
COLOUR_SPACES = ("srgb", "linear", "rec709")
DEFAULT_COLOUR_MGMT = {"input": "srgb", "output": "srgb"}


def validate_colour_mgmt(mgmt):
    """Cleaned {input, output} colour management or ValueError.

    None / missing keys default to sRGB (the historical,
    identity behaviour). Unknown spaces or keys are refused
    by name -- a typo must never silently grade as sRGB."""
    if mgmt is None:
        return dict(DEFAULT_COLOUR_MGMT)
    if not isinstance(mgmt, dict):
        raise ValueError(
            "colour_mgmt must be an object {input, output}, "
            f"got {mgmt!r}")
    unknown = sorted(set(mgmt) - {"input", "output"})
    if unknown:
        raise ValueError(
            "colour_mgmt unknown key(s) "
            + ", ".join(unknown) + " (input/output only)")
    out = {}
    for key in ("input", "output"):
        value = mgmt.get(key, "srgb")
        if not isinstance(value, str) or \
                value.lower() not in COLOUR_SPACES:
            raise ValueError(
                f"colour_mgmt {key} must be one of "
                f"{', '.join(COLOUR_SPACES)}, got {value!r}")
        out[key] = value.lower()
    return out


def stack_colour_mgmt(stack, colour_mgmt=None):
    """Effective colour management: explicit argument wins,
    else a stack document's colour_mgmt, else sRGB identity."""
    if colour_mgmt is not None:
        return validate_colour_mgmt(colour_mgmt)
    if isinstance(stack, dict) and "colour_mgmt" in stack:
        return validate_colour_mgmt(stack.get("colour_mgmt"))
    return dict(DEFAULT_COLOUR_MGMT)


def _srgb_encode(linear):
    linear = np.clip(linear, 0.0, 1.0)
    return np.where(linear <= 0.0031308, linear * 12.92,
                    1.055 * linear ** (1.0 / 2.4) - 0.055)


def _srgb_decode(encoded):
    encoded = np.clip(encoded, 0.0, 1.0)
    return np.where(encoded <= 0.04045, encoded / 12.92,
                    ((encoded + 0.055) / 1.055) ** 2.4)


def _rec709_encode(linear):
    linear = np.clip(linear, 0.0, 1.0)
    return np.where(linear < 0.018, linear * 4.5,
                    1.099 * linear ** 0.45 - 0.099)


def _rec709_decode(encoded):
    encoded = np.clip(encoded, 0.0, 1.0)
    return np.where(encoded < 0.081, encoded / 4.5,
                    ((encoded + 0.099) / 1.099) ** (1.0 / 0.45))


def colour_mgmt_input(img, mgmt):
    """Declared-input frame values -> sRGB working values."""
    space = validate_colour_mgmt(mgmt)["input"]
    a = np.clip(np.asarray(img, np.float32), 0.0, 1.0)
    if space == "srgb":
        return a
    linear = a if space == "linear" else _rec709_decode(a)
    return _srgb_encode(linear).astype(np.float32)


def colour_mgmt_output(img, mgmt):
    """sRGB working values -> declared-output frame values."""
    space = validate_colour_mgmt(mgmt)["output"]
    a = np.clip(np.asarray(img, np.float32), 0.0, 1.0)
    if space == "srgb":
        return a
    linear = _srgb_decode(a)
    out = linear if space == "linear" else _rec709_encode(linear)
    return np.clip(out, 0.0, 1.0).astype(np.float32)

_HEX = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")


_UNSET = object()


def _p(default, neutral=_UNSET, lo=None, hi=None, step=None,
       group="Effect", options=None, preview=True, x_range=None,
       y_range=None):
    """One typed parameter spec. ``default`` is the visible
    starting point when the effect is added; ``neutral`` is the
    identity value (defaults to ``default``)."""
    if neutral is _UNSET:
        neutral = default
    if options is not None:
        ptype = "enum"
    elif isinstance(default, bool):
        ptype = "bool"
    elif isinstance(default, str) and default.startswith("#"):
        ptype = "color"
    elif isinstance(default, str):
        ptype = "text"
    elif default is None or isinstance(default, list):
        ptype = "points"
    elif isinstance(default, int):
        ptype = "int"
    else:
        ptype = "float"
    spec = {"type": ptype, "default": default, "neutral": neutral,
            "group": group, "preview": preview}
    if ptype in ("float", "int"):
        spec["min"] = lo
        spec["max"] = hi
        spec["step"] = step if step is not None else (
            1 if ptype == "int" else 0.01)
        spec["integer"] = ptype == "int"
    if options is not None:
        spec["options"] = list(options)
    if ptype == "points":
        spec["x_range"] = list(x_range or (0.0, 1.0))
        spec["y_range"] = list(y_range or (0.0, 1.0))
    return spec


def _fx(eid, label, category, stage, params, needs=(), aliases=(),
        note=None, previewable=True, geometry=None,
        neutral_identity=True):
    return {
        "id": eid, "legacy_id": eid.split(".", 1)[1],
        "source": eid.split(".", 1)[0], "label": label,
        "category": category, "stage": stage, "params": params,
        "needs": list(needs), "aliases": list(aliases),
        "ui_element_id": None, "previewable": previewable,
        "preview_note": note, "geometry": geometry,
        "neutral_identity": neutral_identity,
    }


def _light_params(intensity_default, intensity_neutral, azimuth,
                  elevation, distance, radius, color, wrap,
                  enabled_default=True, enabled_neutral=True):
    g = "Light"
    return {
        "enabled": _p(enabled_default, enabled_neutral, group=g),
        "intensity": _p(intensity_default, intensity_neutral,
                        0.0, 10.0, 0.05, g),
        "color": _p(color, color, group=g),
        "azimuth": _p(float(azimuth), float(azimuth),
                      -360.0, 360.0, 1.0, g),
        "elevation": _p(float(elevation), float(elevation),
                        -90.0, 90.0, 1.0, g),
        "distance": _p(float(distance), float(distance),
                       0.05, 20.0, 0.05, "Falloff"),
        "radius": _p(float(radius), float(radius),
                     0.05, 20.0, 0.05, "Falloff"),
        "wrap": _p(float(wrap), float(wrap), 0.0, 1.0, 0.01,
                   "Falloff"),
        "kind": _p("point", "point", group="Shape",
                   options=("point", "spot", "rim"), preview=False),
        "x": _p(0.0, 0.0, -10.0, 10.0, 0.05, "Shape",
                preview=False),
        "y": _p(0.0, 0.0, -10.0, 10.0, 0.05, "Shape",
                preview=False),
        "cone_angle": _p(60.0, 60.0, 1.0, 180.0, 1.0, "Shape",
                         preview=False),
        "cone_softness": _p(0.5, 0.5, 0.0, 1.0, 0.01, "Shape",
                            preview=False),
        "link": _p("both", "both", group="Shape",
                   options=("both", "subject", "background"),
                   preview=False),
    }


_LIGHT_NOTE = ("Preview is a directional-gradient approximation "
               "of the light's change from its engine default; "
               "the full shading runs in Anime Relight. kind/x/y/"
               "cone/link compile to the nested light only.")

_EFFECTS = [
    # --- Colour -------------------------------------------------
    _fx("colour.balance", "Colour balance", "Colour", "Subject", {
        "temperature": _p(0.25, 0.0, -1.0, 1.0, group="White balance"),
        "tint": _p(0.0, 0.0, -1.0, 1.0, group="White balance"),
        "saturation": _p(1.3, 1.0, 0.0, 3.0, group="Colour"),
        "vibrance": _p(0.0, 0.0, -1.0, 1.0, group="Colour"),
        "hue_shift": _p(0.0, 0.0, -180.0, 180.0, 1.0, "Colour"),
    }, aliases=("relight.temperature", "relight.tint",
                "relight.saturation", "relight.vibrance",
                "relight.hue_shift", "pass.saturation",
                "pass.hue_shift", "pass.temperature",
                "pass.grayscale")),
    _fx("colour.exposure", "Exposure / contrast", "Colour",
        "Subject", {
            "exposure": _p(1.25, 1.0, 0.0, 4.0, group="Tone"),
            "contrast": _p(1.15, 1.0, 0.0, 3.0, group="Tone"),
            "offset": _p(0.0, 0.0, -0.5, 0.5, group="Tone"),
            "pivot": _p(0.5, 0.5, 0.0, 1.0, group="Tone"),
        }, aliases=("relight.exposure", "relight.contrast",
                    "pass.brightness", "pass.contrast")),
    _fx("colour.tone", "Highlights / shadows", "Colour", "Subject", {
        "highlights": _p(0.3, 0.0, -1.0, 1.0, group="Ranges"),
        "shadows_lift": _p(0.3, 0.0, -1.0, 1.0, group="Ranges"),
        "whites": _p(0.0, 0.0, -1.0, 1.0, group="Ranges"),
        "blacks": _p(0.0, 0.0, -1.0, 1.0, group="Ranges"),
        "highlight_pivot": _p(0.6, 0.6, 0.0, 1.0, group="Pivots"),
        "shadow_pivot": _p(0.4, 0.4, 0.0, 1.0, group="Pivots"),
        "white_pivot": _p(0.75, 0.75, 0.0, 1.0, group="Pivots"),
        "black_pivot": _p(0.25, 0.25, 0.0, 1.0, group="Pivots"),
    }, needs=("specular", "ao"),
        aliases=("relight.highlights", "relight.shadows_lift",
                 "relight.whites", "relight.blacks")),
    _fx("colour.lift_gamma_gain", "Lift / Gamma / Gain / Offset",
        "Colour", "Subject", {
            "lift_r": _p(0.0, 0.0, -0.5, 0.5, group="Lift"),
            "lift_g": _p(0.0, 0.0, -0.5, 0.5, group="Lift"),
            "lift_b": _p(0.03, 0.0, -0.5, 0.5, group="Lift"),
            "gamma_r": _p(1.0, 1.0, 0.2, 3.0, group="Gamma"),
            "gamma_g": _p(1.0, 1.0, 0.2, 3.0, group="Gamma"),
            "gamma_b": _p(1.0, 1.0, 0.2, 3.0, group="Gamma"),
            "gain_r": _p(1.12, 1.0, 0.0, 3.0, group="Gain"),
            "gain_g": _p(1.0, 1.0, 0.0, 3.0, group="Gain"),
            "gain_b": _p(1.0, 1.0, 0.0, 3.0, group="Gain"),
            "offset_r": _p(0.0, 0.0, -0.5, 0.5, group="Offset"),
            "offset_g": _p(0.0, 0.0, -0.5, 0.5, group="Offset"),
            "offset_b": _p(0.0, 0.0, -0.5, 0.5, group="Offset"),
        }, aliases=("relight.lift", "relight.gamma", "relight.gain",
                    "pass.gamma")),
    _fx("colour.curves", "Curves (master + RGB)", "Colour",
        "Subject", {
            "master": _p([[0.0, 0.05], [0.5, 0.55], [1.0, 0.95]],
                         None, group="Curves"),
            "red": _p(None, None, group="Curves"),
            "green": _p(None, None, group="Curves"),
            "blue": _p(None, None, group="Curves"),
        }),
    _fx("colour.hue_vs", "Hue vs Sat / Lum", "Colour", "Subject", {
        "sat_points": _p([[0.0, 1.3], [120.0, 0.8], [240.0, 1.2]],
                         None, group="Hue curves",
                         x_range=(0.0, 360.0), y_range=(0.0, 3.0)),
        "lum_points": _p(None, None, group="Hue curves",
                         x_range=(0.0, 360.0), y_range=(0.0, 3.0)),
    }, aliases=("colour.hue_vs_sat", "colour.hue_vs_lum")),
    _fx("colour.qualifier", "Qualifier (HSL range grade)", "Colour",
        "Subject", {
            "hue_center": _p(35.0, 35.0, 0.0, 360.0, 1.0, "Range"),
            "hue_width": _p(70.0, 70.0, 5.0, 360.0, 1.0, "Range"),
            "sat_min": _p(0.0, 0.0, 0.0, 1.0, group="Range"),
            "sat_max": _p(1.0, 1.0, 0.0, 1.0, group="Range"),
            "lum_min": _p(0.0, 0.0, 0.0, 1.0, group="Range"),
            "lum_max": _p(1.0, 1.0, 0.0, 1.0, group="Range"),
            "softness": _p(0.5, 0.5, 0.0, 1.0, group="Range"),
            "saturation": _p(1.4, 1.0, 0.0, 3.0, group="Grade"),
            "brightness": _p(0.05, 0.0, -1.0, 1.0, group="Grade"),
            "hue_shift": _p(0.0, 0.0, -180.0, 180.0, 1.0, "Grade"),
            "show_mask": _p(False, False, group="Grade"),
        }),
    _fx("colour.lut", "LUT (.cube)", "Colour", "Subject", {
        "strength": _p(1.0, 0.0, 0.0, 1.0, group="LUT"),
        "interpolation": _p("trilinear", "trilinear", group="LUT",
                            options=("trilinear", "nearest")),
    }, note="The .cube table rides on the layer (layer.lut); "
            "an empty LUT layer renders identity and says so."),
    _fx("colour.soft_clip", "Soft clip (HDR roll-off)", "Colour",
        "Subject", {
            "strength": _p(0.7, 0.0, 0.0, 1.0, group="Roll-off"),
            "highlight_knee": _p(0.8, 0.8, 0.3, 0.99, 0.01,
                                 "Roll-off"),
            "shadow_knee": _p(0.15, 0.15, 0.01, 0.6, 0.01,
                              "Roll-off"),
            "mode": _p("both", "both", group="Roll-off",
                       options=("both", "highlights", "shadows")),
        }, note="Knee roll-off for HDR/wide-gamut sources decoded "
                "to 8-bit SDR: values past the knee compress "
                "toward the rail instead of hard-clipping, so "
                "highlight hue survives. Below the knee the "
                "image is untouched; strength 0 is identity."),
    _fx("colour.split_toning", "Split toning", "Colour", "Subject", {
        "shadow_strength": _p(0.5, 0.0, 0.0, 1.0, group="Toning"),
        "highlight_strength": _p(0.4, 0.0, 0.0, 1.0, group="Toning"),
        "shadow_color": _p("#3355aa", "#3355aa", group="Toning"),
        "highlight_color": _p("#ffaa33", "#ffaa33", group="Toning"),
        "balance": _p(0.0, 0.0, -1.0, 1.0, group="Toning"),
        "pivot": _p(0.5, 0.5, 0.0, 1.0, group="Toning"),
    }, aliases=("relight.split_shadow_strength",
                "relight.split_highlight_strength")),
    _fx("colour.look", "Look (duotone / sepia / film)", "Colour",
        "Subject", {
            "duotone_strength": _p(0.0, 0.0, 0.0, 1.0, group="Duotone"),
            "duotone_shadow": _p("#14204d", "#14204d", group="Duotone"),
            "duotone_highlight": _p("#ffd9a0", "#ffd9a0",
                                    group="Duotone"),
            "sepia": _p(0.0, 0.0, 0.0, 1.0, group="Film"),
            "bleach_bypass": _p(0.0, 0.0, 0.0, 1.0, group="Film"),
            "teal_orange": _p(0.5, 0.0, 0.0, 1.0, group="Film"),
            "cross_process": _p(0.0, 0.0, 0.0, 1.0, group="Film"),
        }, aliases=("relight.duotone_strength", "relight.sepia",
                    "relight.bleach_bypass", "relight.teal_orange",
                    "relight.cross_process", "pass.sepia")),
    _fx("colour.channels", "Channels (swap / isolate / grey)",
        "Colour", "Subject", {
            "mode": _p("swap_rb", "swap_rb", group="Channels",
                       options=("swap_rb", "isolate_red",
                                "isolate_green", "isolate_blue",
                                "grayscale")),
            "amount": _p(1.0, 0.0, 0.0, 1.0, group="Channels"),
        }, aliases=("pass.swap_red_blue", "pass.isolate_red",
                    "pass.isolate_green", "pass.isolate_blue")),
    _fx("pass.levels", "Levels", "Colour", "Subject", {
        "black": _p(0.08, 0.0, 0.0, 1.0, group="Levels"),
        "white": _p(0.92, 1.0, 0.0, 1.0, group="Levels"),
        "gamma": _p(1.0, 1.0, 0.05, 10.0, group="Levels"),
        "midpoint": _p(0.5, 0.5, 0.05, 0.95, group="Levels"),
        "out_black": _p(0.0, 0.0, 0.0, 1.0, group="Output"),
        "out_white": _p(1.0, 1.0, 0.0, 1.0, group="Output"),
        "amount": _p(1.0, 1.0, 0.0, 1.0, group="Output"),
    }, aliases=("pass.levels",)),
    _fx("pass.contrast_stretch", "CLAHE / equalize / normalize",
        "Colour", "Subject", {
            "mode": _p("clahe", "clahe", group="Stretch",
                       options=("clahe", "equalize", "normalize")),
            "clip_limit": _p(2.0, 2.0, 0.5, 8.0, 0.1, "CLAHE"),
            "tiles_x": _p(8, 8, 1, 32, group="CLAHE"),
            "tiles_y": _p(8, 8, 1, 32, group="CLAHE"),
            "amount": _p(1.0, 0.0, 0.0, 1.0, group="Stretch"),
            "luminance_only": _p(True, True, group="Stretch"),
        }, aliases=("pass.clahe", "pass.equalize", "pass.normalize")),
    _fx("pass.invert", "Invert", "Colour", "Post", {
        "amount": _p(1.0, 0.0, 0.0, 1.0, group="Invert"),
        "channels": _p("all", "all", group="Invert",
                       options=("all", "red", "green", "blue",
                                "luma")),
    }, aliases=("pass.invert",)),
    # --- Blur / sharpen ------------------------------------------
    _fx("fx.blur", "Blur", "Blur/Sharpen", "Lens", {
        "radius": _p(6.0, 0.0, 0.0, 64.0, 0.5, "Blur"),
        "amount": _p(0.8, 0.0, 0.0, 1.0, group="Blur"),
        "mode": _p("gaussian", "gaussian", group="Blur",
                   options=("gaussian", "box", "motion")),
        "angle": _p(0.0, 0.0, -180.0, 180.0, 1.0, "Motion"),
    }, aliases=("relight.blur_amount", "pass.blur")),
    _fx("fx.detail", "Sharpen / clarity / dehaze", "Blur/Sharpen",
        "Subject", {
            "sharpen": _p(0.6, 0.0, 0.0, 2.0, group="Detail"),
            "sharpen_radius": _p(1.0, 1.0, 0.5, 8.0, 0.5, "Detail"),
            "clarity": _p(0.4, 0.0, -1.0, 1.0, group="Detail"),
            "clarity_radius": _p(6.0, 6.0, 1.0, 32.0, 0.5, "Detail"),
            "dehaze": _p(0.3, 0.0, 0.0, 1.0, group="Atmosphere"),
            "threshold": _p(0.0, 0.0, 0.0, 0.5, group="Detail"),
        }, needs=("depth", "alpha"),
        aliases=("relight.sharpen", "relight.clarity",
                 "relight.dehaze", "pass.sharpen")),
    _fx("fx.depth_blur", "Depth blur / DOF", "Blur/Sharpen", "Lens", {
        "strength": _p(0.7, 0.0, 0.0, 1.0, group="DOF"),
        "focal_depth": _p(0.7, 0.7, 0.0, 1.0, group="DOF"),
        "focal_range": _p(0.25, 0.25, 0.01, 1.0, group="DOF"),
        "max_radius": _p(18.0, 18.0, 1.0, 64.0, 0.5, "DOF"),
        "edge_protect": _p(True, True, group="DOF"),
    }, needs=("depth",),
        aliases=("relight.depth_blur", "relight.focal_depth")),
    # --- Glow / bloom ---------------------------------------------
    _fx("fx.bloom", "Bloom", "Glow/Bloom", "Lens", {
        "threshold": _p(0.6, 0.6, 0.0, 1.0, group="Source"),
        "knee": _p(0.25, 0.25, 0.0, 1.0, group="Source"),
        "spec_mix": _p(0.7, 0.7, 0.0, 1.0, group="Source"),
        "radius": _p(16.0, 16.0, 1.0, 64.0, 0.5, "Glow"),
        "strength": _p(0.6, 0.0, 0.0, 2.0, group="Glow"),
        "tint": _p("#ffffff", "#ffffff", group="Glow"),
        "anamorphic": _p(0.0, 0.0, -1.0, 1.0, group="Glow"),
        "iterations": _p(3, 3, 1, 6, group="Glow"),
    }, needs=("specular",),
        aliases=("relight.glow_strength", "relight.glow_threshold")),
    _fx("fx.halation", "Halation", "Glow/Bloom", "Lens", {
        "strength": _p(0.6, 0.0, 0.0, 2.0, group="Halation"),
        "threshold": _p(0.65, 0.65, 0.0, 1.0, group="Halation"),
        "radius": _p(10.0, 10.0, 1.0, 64.0, 0.5, "Halation"),
        "tint": _p("#ff6633", "#ff6633", group="Halation"),
        "spec_mix": _p(0.5, 0.5, 0.0, 1.0, group="Halation"),
    }, needs=("specular",), aliases=("relight.halation",)),
    _fx("fx.diffusion", "Diffusion", "Glow/Bloom", "Lens", {
        "strength": _p(0.5, 0.0, 0.0, 1.0, group="Diffusion"),
        "radius": _p(12.0, 12.0, 1.0, 64.0, 0.5, "Diffusion"),
        "threshold": _p(0.4, 0.4, 0.0, 1.0, group="Diffusion"),
        "highlight_mix": _p(0.7, 0.7, 0.0, 1.0, group="Diffusion"),
    }, aliases=("relight.diffusion",)),
    _fx("fx.edge_glow", "Edge glow", "Glow/Bloom", "Lens", {
        "strength": _p(0.8, 0.0, 0.0, 2.0, group="Glow"),
        "radius": _p(4.0, 4.0, 0.5, 32.0, 0.5, "Glow"),
        "color": _p("#ffffff", "#ffffff", group="Glow"),
        "threshold": _p(0.0, 0.0, 0.0, 1.0, group="Glow"),
    }, needs=("alpha",), aliases=("relight.edge_glow",)),
    _fx("fx.light_wrap", "Light wrap", "Glow/Bloom", "Lens", {
        "strength": _p(0.6, 0.0, 0.0, 1.0, group="Wrap"),
        "radius": _p(8.0, 8.0, 0.5, 32.0, 0.5, "Wrap"),
        "color": _p("#ffffff", "#ffffff", group="Wrap"),
        "color_mix": _p(0.5, 0.5, 0.0, 1.0, group="Wrap"),
    }, needs=("alpha",), aliases=("relight.light_wrap",)),
    _fx("relight.rim", "Rim light (fresnel)", "Glow/Bloom",
        "Subject", {
            "rim_strength": _p(0.8, 0.35, 0.0, 10.0, group="Rim"),
            "rim_power": _p(3.0, 3.0, 0.0, 64.0, 0.1, "Rim"),
            "rim_color": _p("#ffffff", "#ffffff", group="Rim"),
            "width": _p(3.0, 3.0, 0.5, 32.0, 0.5, "Rim"),
        }, needs=("alpha", "normal"),
        aliases=("relight.rim_strength", "relight.rim_power",
                 "relight.rim_color"),
        note="Preview approximates the fresnel rim from the "
             "alpha/normal edge; full rim shading runs in "
             "Anime Relight."),
    _fx("relight.god_rays", "God rays", "Glow/Bloom", "Lens", {
        "strength": _p(0.6, 0.0, 0.0, 4.0, group="Rays"),
        "falloff": _p(1.0, 1.0, 0.05, 10.0, group="Rays"),
        "source_x": _p(0.5, 0.5, 0.0, 1.0, group="Source"),
        "source_y": _p(0.25, 0.25, 0.0, 1.0, group="Source"),
        "threshold": _p(0.6, 0.6, 0.0, 1.0, group="Source"),
        "color": _p("#ffe9b0", "#ffe9b0", group="Rays"),
        "samples": _p(12, 12, 2, 32, group="Rays"),
        "cone_strength": _p(0.6, 0.0, 0.0, 2.0, group="Volumetric cone"),
        "cone_angle": _p(35.0, 35.0, 5.0, 90.0, 1.0,
                         "Volumetric cone"),
    }, needs=("depth",),
        aliases=("relight.god_rays_strength",
                 "relight.god_rays_falloff",
                 "relight.volumetric_cone_strength"),
        note="Volumetric cone: a visible light cone from the "
             "source point toward frame centre, depth/alpha "
             "occluded in Anime Relight; the stack preview "
             "draws the same cone wedge."),
    # --- Shadow ----------------------------------------------------
    _fx("fx.drop_shadow", "Drop shadow", "Shadow", "Matte", {
        "offset_x": _p(12.0, 12.0, -128.0, 128.0, 1.0, "Shadow"),
        "offset_y": _p(16.0, 16.0, -128.0, 128.0, 1.0, "Shadow"),
        "blur": _p(12.0, 12.0, 0.0, 64.0, 0.5, "Shadow"),
        "spread": _p(0.0, 0.0, 0.0, 32.0, 0.5, "Shadow"),
        "opacity": _p(0.55, 0.0, 0.0, 1.0, group="Shadow"),
        "color": _p("#000000", "#000000", group="Shadow"),
    }, needs=("alpha",)),
    _fx("relight.shadow", "Cast shadow + tint", "Shadow", "Matte", {
        "shadow_strength": _p(0.7, 0.45, 0.0, 1.0, group="Shadow"),
        "shadow_tint": _p("#3355aa", "#3355aa", group="Tint"),
        "shadow_tint_strength": _p(0.4, 0.0, 0.0, 1.0, group="Tint"),
        "softness": _p(6.0, 6.0, 0.0, 32.0, 0.5, "Shadow"),
        "direction_deg": _p(315.0, 315.0, 0.0, 360.0, 1.0,
                            "Shadow"),
    }, needs=("depth", "alpha"),
        aliases=("relight.shadow_strength", "relight.shadow_tint",
                 "relight.shadow_tint_strength"),
        note="Preview darkens/tints a depth/alpha-derived cast "
             "mask relative to the engine default strength; the "
             "screen-space cast shadow runs in Anime Relight."),
    _fx("relight.fog", "Fog", "Shadow", "Post", {
        "fog_strength": _p(0.5, 0.0, 0.0, 1.0, group="Fog"),
        "fog_color": _p("#1a2030", "#1a2030", group="Fog"),
        "depth_start": _p(0.0, 0.0, 0.0, 1.0, group="Fog"),
        "depth_end": _p(1.0, 1.0, 0.0, 1.0, group="Fog"),
    }, needs=("depth",),
        aliases=("relight.fog_strength", "relight.fog_color")),
    _fx("relight.ao", "Ambient occlusion", "Shadow", "Matte", {
        "ao_strength": _p(0.5, 0.85, 0.0, 1.0, group="AO"),
        "radius": _p(8.0, 8.0, 0.5, 32.0, 0.5, "AO"),
        "color": _p("#000000", "#000000", group="AO"),
    }, needs=("ao",), aliases=("relight.ao_strength",),
        note="Preview rescales the AO pass relative to the "
             "engine default strength (0.85 = identity)."),
    _fx("relight.gobo", "Gobo shadow pattern", "Shadow", "Lens", {
        "pattern": _p("blinds", "none", group="Gobo",
                      options=("none", "blinds", "foliage",
                               "caustics", "custom")),
        "strength": _p(0.6, 0.0, 0.0, 1.0, group="Gobo"),
        "angle": _p(0.0, 0.0, -360.0, 360.0, 1.0, "Gobo"),
        "scale": _p(1.0, 1.0, 0.05, 20.0, 0.05, "Gobo"),
        "softness": _p(0.35, 0.35, 0.0, 1.0, group="Gobo"),
        "image": _p("", "", group="Gobo"),
        "invert": _p(False, False, group="Gobo"),
    }, aliases=("relight.gobo_pattern", "relight.gobo_strength",
                "relight.gobo_angle", "relight.gobo_scale",
                "relight.gobo_softness", "relight.gobo_image")),
    # --- Cleaning --------------------------------------------------
    _fx("clean.denoise", "Denoise / despeckle", "Cleaning", "Post", {
        "method": _p("median", "median", group="Denoise",
                     options=("median", "bilateral", "despeckle",
                              "nlm")),
        "strength": _p(0.7, 0.0, 0.0, 1.0, group="Denoise"),
        "kernel": _p(3, 3, 3, 15, group="Denoise"),
        "sigma_color": _p(0.15, 0.15, 0.01, 1.0, group="Bilateral"),
        "sigma_space": _p(5.0, 5.0, 0.5, 32.0, 0.5, "Bilateral"),
        "iterations": _p(1, 1, 1, 8, group="Denoise"),
    }, aliases=("pass.denoise", "pass.median", "pass.bilateral",
                "clean.despeckle")),
    _fx("clean.deband", "Deband", "Cleaning", "Post", {
        "strength": _p(0.5, 0.0, 0.0, 1.0, group="Deband"),
        "radius": _p(4.0, 4.0, 0.5, 32.0, 0.5, "Deband"),
        "threshold": _p(0.05, 0.05, 0.0, 0.5, group="Deband"),
        "grain": _p(0.3, 0.3, 0.0, 1.0, group="Deband"),
    }),
    _fx("clean.morphology", "Morphology (matte grow/shrink)",
        "Cleaning", "Matte", {
            "mode": _p("dilate", "dilate", group="Morphology",
                       options=("dilate", "erode", "open", "close")),
            "iterations": _p(1, 1, 0, 50, group="Morphology"),
            "kernel": _p(3, 3, 3, 15, group="Morphology"),
            "amount": _p(1.0, 0.0, 0.0, 1.0, group="Morphology"),
        }, aliases=("pass.dilate", "pass.erode", "pass.open",
                    "pass.close")),
    _fx("clean.edge_clean", "Edge clean (matte)", "Cleaning",
        "Matte", {
            "erode": _p(1.0, 0.0, 0.0, 8.0, 0.5, "Matte"),
            "feather": _p(1.0, 0.0, 0.0, 8.0, 0.5, "Matte"),
            "decontaminate": _p(0.6, 0.0, 0.0, 1.0, group="Colour"),
            "spill_strength": _p(0.0, 0.0, 0.0, 1.0, group="Colour"),
        }, needs=("alpha",)),
    _fx("pass.matte_from_luma", "Alpha from luma", "Cleaning",
        "Matte", {
            "amount": _p(1.0, 1.0, 0.0, 1.0, group="Matte"),
            "invert": _p(False, False, group="Matte"),
            "threshold": _p(0.0, 0.0, 0.0, 1.0, group="Matte"),
            "softness": _p(0.5, 0.5, 0.0, 1.0, group="Matte"),
        }, aliases=("pass.alpha_from_luma",), previewable=False,
        note="Produces an alpha channel, not an RGB grade; "
             "compiles to the pass chain (pass.alpha_from_luma) "
             "and is refused in the colour-stack preview."),
    _fx("relight.depth_cleanup", "Depth / normal cleanup",
        "Cleaning", "Matte", {
            "depth_black": _p(0.05, 0.0, 0.0, 1.0, group="Depth"),
            "depth_white": _p(0.95, 1.0, 0.0, 1.0, group="Depth"),
            "depth_gamma": _p(1.1, 1.0, 0.05, 10.0, group="Depth"),
            "depth_strength": _p(1.3, 1.0, -10.0, 10.0, 0.05,
                                 "Relief"),
            "normal_strength": _p(1.3, 1.0, -4.0, 4.0, 0.05,
                                  "Relief"),
        }, needs=("depth", "normal"),
        aliases=("relight.depth_black", "relight.depth_white",
                 "relight.depth_gamma", "relight.depth_strength",
                 "relight.normal_strength"),
        note="Preview shows relief shading from the depth/normal "
             "passes scaled by the deviation from engine "
             "defaults; the cleaned passes feed Anime Relight."),
    _fx("relight.lineart", "Lineart preserve", "Cleaning",
        "Subject", {
            "lineart_preserve": _p(0.95, 0.8, 0.0, 1.0,
                                   group="Lineart"),
            "threshold": _p(0.25, 0.25, 0.0, 1.0, group="Lineart"),
            "radius": _p(1.0, 1.0, 0.5, 8.0, 0.5, "Lineart"),
        }, aliases=("relight.lineart_preserve",),
        note="Preview darkens/brightens dark line pixels "
             "relative to the engine default preserve (0.8)."),
    # --- Relight material / scene ---------------------------------
    _fx("relight.cel", "Cel shading", "Stylize", "Subject", {
        "cel_steps": _p(4, 0, 0, 6, group="Cel"),
        "cel_softness": _p(0.25, 0.25, 0.0, 1.0, group="Cel"),
        "preserve_chroma": _p(True, True, group="Cel"),
    }, aliases=("relight.cel_steps", "relight.cel_softness"),
        note="Preview bands frame luminance; cel banding of the "
             "shading term runs in Anime Relight."),
    _fx("relight.specular", "Specular / roughness / metallic",
        "Glow/Bloom", "Subject", {
            "specular_strength": _p(1.6, 1.0, 0.0, 10.0, 0.05,
                                    "Material"),
            "roughness_scale": _p(1.4, 1.0, 0.0, 10.0, 0.05,
                                  "Material"),
            "metallic_scale": _p(1.4, 1.0, 0.0, 10.0, 0.05,
                                 "Material"),
            "highlight_tint": _p("#ffffff", "#ffffff",
                                 group="Material"),
        }, needs=("specular", "roughness", "metallic"),
        aliases=("relight.specular_strength",
                 "relight.roughness_scale",
                 "relight.metallic_scale"),
        note="Preview scales the specular-pass highlight and "
             "roughness/metallic responses relative to engine "
             "defaults; full PBR shading runs in Anime Relight."),
    _fx("relight.diffuse", "Diffuse / basecolor mix", "Colour",
        "Subject", {
            "diffuse_mix": _p(0.5, 1.0, 0.0, 1.0, group="Diffuse"),
            "albedo_saturation": _p(1.2, 1.0, 0.0, 3.0,
                                    group="Diffuse"),
            "detail_preserve": _p(0.3, 0.0, 0.0, 1.0,
                                  group="Diffuse"),
        }, needs=("basecolor",), aliases=("relight.diffuse_mix",),
        note="Preview mixes the frame toward the basecolor "
             "pass (1 = basecolor albedo in the relight "
             "engine); without one it approximates with a "
             "desaturated, blurred plate."),
    _fx("relight.ambient", "Ambient light", "Colour", "Subject", {
        "ambient_intensity": _p(0.45, 0.22, 0.0, 10.0, 0.01,
                                "Ambient"),
        "ambient_color": _p("#8899bb", "#8899bb", group="Ambient"),
    }, aliases=("relight.ambient_intensity",
                "relight.ambient_color"),
        note="Preview adds ambient colour relative to the "
             "engine default intensity (0.22 = identity)."),
    _fx("relight.style", "Relight style / composite", "Stylize",
        "Subject", {
            "style": _p("anime", "realistic", group="Style",
                        options=("anime", "realistic")),
            "composite_alpha": _p(True, True, group="Style",
                                  preview=False),
        }, aliases=("relight.style", "relight.composite_alpha"),
        note="Anime preview = cel banding + line darkening; "
             "realistic is identity. composite_alpha compiles "
             "to relight settings only (it selects subject vs "
             "whole-scene relight, no single-frame preview)."),
    _fx("relight.key_light", "Key light", "Colour", "Subject",
        _light_params(3.0, 2.2, 315, 45, 2.2, 2.5, "#ffd9a8",
                      0.35),
        aliases=("relight.key_distance", "relight.key_radius",
                 "relight.key_wrap", "relight.key_intensity",
                 "relight.key_color"), note=_LIGHT_NOTE),
    _fx("relight.fill_light", "Fill light", "Colour", "Subject",
        _light_params(1.0, 0.55, 45, 20, 2.4, 3.0, "#a8c8ff",
                      0.6),
        aliases=("relight.fill_intensity", "relight.fill_color"),
        note=_LIGHT_NOTE),
    _fx("relight.rim_light", "Rim light (rig)", "Colour", "Subject",
        _light_params(1.6, 1.1, 180, 35, 2.0, 2.2, "#ffffff",
                      0.15),
        aliases=("relight.rim_intensity",), note=_LIGHT_NOTE),
    _fx("relight.back_light", "Back light", "Colour", "Subject",
        _light_params(1.4, 0.8, 180, 10, 2.6, 3.0, "#ff88cc",
                      0.5, enabled_default=True,
                      enabled_neutral=False),
        aliases=("relight.back_intensity", "relight.back_color"),
        note=_LIGHT_NOTE),
    # --- Lens / camera / stylize ----------------------------------
    _fx("fx.vignette", "Vignette", "Stylize", "Lens", {
        "strength": _p(0.55, 0.0, 0.0, 1.0, group="Vignette"),
        "size": _p(0.7, 0.7, 0.1, 1.5, group="Vignette"),
        "feather": _p(0.35, 0.35, 0.0, 1.0, group="Vignette"),
        "roundness": _p(0.7, 0.7, 0.0, 1.0, group="Shape"),
        "centre_x": _p(0.5, 0.5, 0.0, 1.0, group="Shape"),
        "centre_y": _p(0.5, 0.5, 0.0, 1.0, group="Shape"),
        "colour": _p("#000000", "#000000", group="Vignette"),
        "protect_subject": _p(0.75, 0.75, 0.0, 1.0, group="Vignette"),
    }, needs=("alpha",),
        aliases=("relight.vignette_strength", "relight.vignette_size",
                 "relight.vignette_protect_subject", "pass.vignette")),
    _fx("fx.grain", "Film grain", "Stylize", "Camera", {
        "amount": _p(0.5, 0.0, 0.0, 1.0, group="Grain"),
        "size": _p(1.0, 1.0, 0.5, 8.0, 0.5, "Grain"),
        "mono": _p(True, True, group="Grain"),
        "shadow_weight": _p(0.5, 0.5, 0.0, 1.0, group="Grain"),
    }, aliases=("relight.grain_amount", "pass.grain")),
    _fx("fx.chromatic_aberration", "Chromatic aberration",
        "Distortion", "Lens", {
            "amount": _p(0.6, 0.0, 0.0, 1.0, group="Aberration"),
            "mode": _p("radial", "radial", group="Aberration",
                       options=("radial", "linear")),
            "angle": _p(0.0, 0.0, -180.0, 180.0, 1.0, "Linear"),
            "centre_x": _p(0.5, 0.5, 0.0, 1.0, group="Radial"),
            "centre_y": _p(0.5, 0.5, 0.0, 1.0, group="Radial"),
            "falloff": _p(1.0, 1.0, 0.0, 3.0, group="Radial"),
        }, needs=("depth",),
        aliases=("relight.chromatic_aberration",)),
    _fx("fx.posterize", "Posterize", "Stylize", "Post", {
        "steps": _p(6, 6, 2, 256, group="Posterize"),
        "mix": _p(0.85, 0.0, 0.0, 1.0, group="Posterize"),
        "softness": _p(0.0, 0.0, 0.0, 1.0, group="Posterize"),
        "luminance_only": _p(False, False, group="Posterize"),
    }, aliases=("relight.posterize_mix", "pass.posterize")),
    _fx("fx.outline", "Outline", "Stylize", "Subject", {
        "strength": _p(0.8, 0.0, 0.0, 1.0, group="Outline"),
        "width": _p(2.0, 2.0, 0.5, 16.0, 0.5, "Outline"),
        "color": _p("#101018", "#101018", group="Outline"),
        "threshold": _p(0.2, 0.2, 0.0, 1.0, group="Outline"),
        "source": _p("auto", "auto", group="Outline",
                     options=("auto", "alpha", "luminance",
                              "depth")),
    }, needs=("alpha", "depth", "normal"),
        aliases=("relight.outline_strength",)),
    _fx("fx.stylize", "Stylize (edge / emboss / pixelate)",
        "Stylize", "Post", {
            "mode": _p("edge_detect", "edge_detect", group="Stylize",
                       options=("edge_detect", "emboss", "solarize",
                                "pixelate", "threshold")),
            "amount": _p(1.0, 0.0, 0.0, 1.0, group="Stylize"),
            "level": _p(0.5, 0.5, 0.0, 1.0, group="Threshold"),
            "pixel_size": _p(12, 12, 2, 128, group="Pixelate"),
            "edge_gain": _p(4.0, 4.0, 0.5, 16.0, 0.5, "Edge"),
            "invert": _p(False, False, group="Stylize"),
        }, aliases=("pass.edge_detect", "pass.emboss",
                    "pass.solarize", "pass.pixelate",
                    "pass.threshold")),
    _fx("pass.geometry", "Geometry (flip / rotate / resize)",
        "Distortion", "Post", {
            "mode": _p("flip_horizontal", "flip_horizontal",
                       group="Geometry",
                       options=("flip_horizontal", "flip_vertical",
                                "rotate_90", "rotate_180",
                                "rotate_270", "transpose",
                                "crop_center", "pad_border",
                                "resize_half", "resize_double")),
            "crop_fraction": _p(0.8, 0.8, 0.1, 1.0, group="Crop"),
            "pad_pixels": _p(16, 16, 0, 512, group="Pad"),
            "scale": _p(0.5, 0.5, 0.05, 8.0, 0.05, "Resize"),
        }, aliases=("pass.flip_horizontal", "pass.flip_vertical",
                    "pass.rotate_90", "pass.rotate_180",
                    "pass.rotate_270", "pass.transpose",
                    "pass.crop_center", "pass.pad_border",
                    "pass.resize_half", "pass.resize_double"),
        previewable=False, geometry="shape",
        note="Shape-changing geometry cannot composite in a "
             "colour stack (layer buffers must match the frame); "
             "compiles to the pass chain and is refused in the "
             "stack preview. Use Pass Tools or Stage transform."),
    # --- Stage compounds -------------------------------------------
    _fx("stage.transform", "Stage transform", "Distortion",
        "Matte", {
            "scale_x": _p(1.1, 1.0, 0.1, 4.0, 0.01, "Transform"),
            "scale_y": _p(1.0, 1.0, 0.1, 4.0, 0.01, "Transform"),
            "rotation_deg": _p(8.0, 0.0, -180.0, 180.0, 0.5,
                               "Transform"),
            "flip_horizontal": _p(False, False, group="Transform"),
            "opacity": _p(0.9, 1.0, 0.0, 1.0, group="Transform"),
        }, needs=("alpha",), geometry="transform",
        neutral_identity=False,
        aliases=("stage.scale_x", "stage.scale_y",
                 "stage.rotation_deg", "stage.flip_horizontal",
                 "stage.opacity")),
    _fx("stage.matte", "Stage matte (feather / erode / dilate)",
        "Cleaning", "Matte", {
            "feather": _p(3.0, 0.0, 0.0, 64.0, 0.5, "Matte"),
            "erode_alpha": _p(0.0, 0.0, 0.0, 64.0, 0.5, "Matte"),
            "dilate_alpha": _p(0.0, 0.0, 0.0, 64.0, 0.5, "Matte"),
        }, needs=("alpha",), neutral_identity=False,
        aliases=("stage.feather", "stage.erode_alpha",
                 "stage.dilate_alpha")),
    _fx("stage.outline_glow", "Stage outline / glow / rim",
        "Glow/Bloom", "Matte", {
            "outline_width": _p(3.0, 0.0, 0.0, 64.0, 0.5, "Outline"),
            "outline_strength": _p(0.7, 0.0, 0.0, 1.0, group="Outline"),
            "glow_strength": _p(0.4, 0.0, 0.0, 1.0, group="Glow"),
            "rim_width": _p(3.0, 0.0, 0.0, 64.0, 0.5, "Rim"),
            "rim_color_mix": _p(0.5, 0.0, 0.0, 1.0, group="Rim"),
            "light_wrap": _p(0.4, 0.0, 0.0, 1.0, group="Rim"),
        }, needs=("alpha",), neutral_identity=False,
        aliases=("stage.outline_width", "stage.outline_strength",
                 "stage.glow_strength", "stage.rim_width",
                 "stage.rim_color_mix", "stage.light_wrap")),
    _fx("stage.shadow", "Stage shadow / grounding", "Shadow",
        "Matte", {
            "shadow_offset_x": _p(10.0, 0.0, -128.0, 128.0, 1.0,
                                  "Shadow"),
            "shadow_offset_y": _p(12.0, 0.0, -128.0, 128.0, 1.0,
                                  "Shadow"),
            "shadow_blur_extra": _p(6.0, 0.0, 0.0, 64.0, 0.5,
                                    "Shadow"),
            "shadow_color_mix": _p(0.4, 0.0, 0.0, 1.0, group="Shadow"),
            "shadow_length": _p(1.4, 1.0, 0.05, 4.0, 0.05,
                                group="Shadow"),
            "shadow_direction": _p(20.0, 0.0, -360.0, 360.0, 1.0,
                                   group="Shadow"),
            "shadow_contact": _p(1.4, 1.0, 0.0, 2.0, 0.05,
                                 group="Ground"),
            "shadow_floor": _p(0.05, 0.0, -0.5, 1.0, 0.01,
                               group="Ground"),
            "contact_radius": _p(8.0, 0.0, 0.0, 64.0, 0.5, "Ground"),
            "ambient_occlusion": _p(0.4, 0.0, 0.0, 1.0, group="Ground"),
            "ground_darkening": _p(0.3, 0.0, 0.0, 1.0, group="Ground"),
        }, needs=("alpha",), neutral_identity=False,
        aliases=("stage.shadow_offset_x", "stage.shadow_offset_y",
                 "stage.shadow_blur_extra", "stage.shadow_color_mix",
                 "stage.shadow_length", "stage.shadow_direction",
                 "stage.shadow_contact", "stage.shadow_floor",
                 "stage.contact_radius", "stage.ambient_occlusion",
                 "stage.ground_darkening")),
    _fx("stage.reflection", "Stage reflection", "Shadow", "Matte", {
        "reflection_opacity": _p(0.45, 0.0, 0.0, 1.0,
                                 group="Reflection"),
        "reflection_blur": _p(4.0, 0.0, 0.0, 64.0, 0.5,
                              "Reflection"),
        "reflection_offset": _p(6.0, 0.0, 0.0, 64.0, 0.5,
                                "Reflection"),
    }, needs=("alpha",), neutral_identity=False,
        aliases=("stage.reflection_opacity", "stage.reflection_blur",
                 "stage.reflection_offset")),
    _fx("stage.match", "Stage plate match", "Colour", "Subject", {
        "color_match": _p(0.6, 0.0, 0.0, 1.0, group="Match"),
        "temperature_match": _p(0.3, 0.0, -1.0, 1.0, group="Match"),
        "brightness_match": _p(0.1, 0.0, -1.0, 1.0, group="Match"),
        "contrast_match": _p(0.2, 0.0, -1.0, 1.0, group="Match"),
        "saturation_match": _p(0.2, 0.0, -1.0, 1.0, group="Match"),
    }, needs=("alpha",), neutral_identity=False,
        aliases=("stage.color_match", "stage.temperature_match",
                 "stage.brightness_match", "stage.contrast_match",
                 "stage.saturation_match")),
    _fx("stage.character_colour", "Stage character colour",
        "Colour", "Subject", {
            "character_saturation": _p(1.2, 1.0, 0.0, 2.0,
                                       group="Character"),
            "character_brightness": _p(0.05, 0.0, -1.0, 1.0,
                                       group="Character"),
            "character_contrast": _p(1.1, 1.0, 0.0, 2.0,
                                     group="Character"),
            "character_temperature": _p(0.2, 0.0, -1.0, 1.0,
                                        group="Character"),
            "character_sharpen": _p(0.5, 0.0, 0.0, 2.0,
                                    group="Detail"),
            "character_blur": _p(0.2, 0.0, 0.0, 1.0, group="Detail"),
        }, needs=("alpha",), neutral_identity=False,
        aliases=("stage.character_saturation",
                 "stage.character_brightness",
                 "stage.character_contrast",
                 "stage.character_temperature",
                 "stage.character_sharpen", "stage.character_blur")),
    _fx("stage.backdrop", "Stage backdrop", "Blur/Sharpen", "Post", {
        "backdrop_blur": _p(6.0, 0.0, 0.0, 64.0, 0.5, "Backdrop"),
        "backdrop_dim": _p(0.3, 0.0, 0.0, 1.0, group="Backdrop"),
        "backdrop_saturation": _p(0.8, 1.0, 0.0, 2.0,
                                  group="Backdrop"),
        "fog_strength": _p(0.3, 0.0, 0.0, 1.0, group="Backdrop"),
        "depth_blur": _p(4.0, 0.0, 0.0, 64.0, 0.5, "Backdrop"),
    }, needs=("alpha",), neutral_identity=False,
        aliases=("stage.backdrop_blur", "stage.backdrop_dim",
                 "stage.backdrop_saturation", "stage.fog_strength",
                 "stage.depth_blur")),
    _fx("stage.finish", "Stage finish (grain / vignette / blend)",
        "Stylize", "Post", {
            "grain_match": _p(0.4, 0.0, 0.0, 1.0, group="Finish"),
            "vignette": _p(0.5, 0.0, 0.0, 1.0, group="Finish"),
            "blend_screen": _p(0.3, 0.0, 0.0, 1.0, group="Blend"),
            "blend_multiply": _p(0.0, 0.0, 0.0, 1.0, group="Blend"),
            "blend_overlay": _p(0.0, 0.0, 0.0, 1.0, group="Blend"),
        }, needs=("alpha",), neutral_identity=False,
        aliases=("stage.grain_match", "stage.vignette",
                 "stage.blend_screen", "stage.blend_multiply",
                 "stage.blend_overlay")),
]

_STAGE_NOTE = ("Stage preview composites the subject (alpha pass, "
               "else a derived matte) over a plate (background/"
               "plate pass, else a derived dimmed/blurred "
               "backdrop) with a contact shadow, so even neutral "
               "stage params re-composite rather than identity.")
for _e in _EFFECTS:
    if _e["source"] == "stage":
        _e["preview_note"] = _STAGE_NOTE

_BY_ID = {e["id"]: e for e in _EFFECTS}

# Legacy alias migration: legacy_id -> (effect_id, {param: source})
# source is a constant, ("value",) for legacy params["value"], or
# ("param", name) for a legacy named param. Params not listed are
# filled neutral, preserving the legacy single-slider render.
_V = ("value",)


def _alias(effect_id, **mapping):
    return (effect_id, mapping)


ALIASES = {
    # relight post fields
    "relight.temperature": _alias("colour.balance", temperature=_V),
    "relight.tint": _alias("colour.balance", tint=_V),
    "relight.saturation": _alias("colour.balance", saturation=_V),
    "relight.vibrance": _alias("colour.balance", vibrance=_V),
    "relight.hue_shift": _alias("colour.balance", hue_shift=_V),
    "relight.exposure": _alias("colour.exposure", exposure=_V),
    "relight.contrast": _alias("colour.exposure", contrast=_V),
    "relight.highlights": _alias("colour.tone", highlights=_V),
    "relight.shadows_lift": _alias("colour.tone", shadows_lift=_V),
    "relight.whites": _alias("colour.tone", whites=_V),
    "relight.blacks": _alias("colour.tone", blacks=_V),
    "relight.lift": _alias("colour.lift_gamma_gain", lift_r=_V,
                           lift_g=_V, lift_b=_V),
    "relight.gamma": _alias("colour.lift_gamma_gain", gamma_r=_V,
                            gamma_g=_V, gamma_b=_V),
    "relight.gain": _alias("colour.lift_gamma_gain", gain_r=_V,
                           gain_g=_V, gain_b=_V),
    "relight.split_shadow_strength": _alias(
        "colour.split_toning", shadow_strength=_V),
    "relight.split_highlight_strength": _alias(
        "colour.split_toning", highlight_strength=_V),
    "relight.duotone_strength": _alias("colour.look",
                                       duotone_strength=_V),
    "relight.sepia": _alias("colour.look", sepia=_V),
    "relight.bleach_bypass": _alias("colour.look",
                                    bleach_bypass=_V),
    "relight.teal_orange": _alias("colour.look", teal_orange=_V),
    "relight.cross_process": _alias("colour.look",
                                    cross_process=_V),
    "relight.sharpen": _alias("fx.detail", sharpen=_V),
    "relight.clarity": _alias("fx.detail", clarity=_V),
    "relight.dehaze": _alias("fx.detail", dehaze=_V),
    "relight.blur_amount": _alias("fx.blur", amount=_V, radius=4.0),
    "relight.depth_blur": _alias("fx.depth_blur", strength=_V),
    "relight.focal_depth": _alias("fx.depth_blur", focal_depth=_V,
                                  strength=0.7),
    "relight.halation": _alias("fx.halation", strength=_V),
    "relight.diffusion": _alias("fx.diffusion", strength=_V),
    "relight.light_wrap": _alias("fx.light_wrap", strength=_V),
    "relight.edge_glow": _alias("fx.edge_glow", strength=_V),
    "relight.glow_strength": _alias("fx.bloom", strength=_V),
    "relight.glow_threshold": _alias("fx.bloom", threshold=_V,
                                     strength=0.6),
    "relight.vignette_strength": _alias("fx.vignette", strength=_V),
    "relight.vignette_size": _alias("fx.vignette", size=_V,
                                    strength=0.55),
    "relight.vignette_protect_subject": _alias(
        "fx.vignette", protect_subject=_V, strength=0.55),
    "relight.grain_amount": _alias("fx.grain", amount=_V),
    "relight.chromatic_aberration": _alias(
        "fx.chromatic_aberration", amount=_V),
    "relight.outline_strength": _alias("fx.outline", strength=_V),
    "relight.posterize_mix": _alias("fx.posterize", mix=_V),
    # relight non-post fields (were no-ops in v1 preview)
    "relight.ambient_intensity": _alias("relight.ambient",
                                        ambient_intensity=_V),
    "relight.ambient_color": _alias("relight.ambient",
                                    ambient_color=_V),
    "relight.diffuse_mix": _alias("relight.diffuse",
                                  diffuse_mix=_V),
    "relight.cel_steps": _alias("relight.cel", cel_steps=_V),
    "relight.cel_softness": _alias("relight.cel", cel_softness=_V,
                                   cel_steps=4),
    "relight.specular_strength": _alias("relight.specular",
                                        specular_strength=_V),
    "relight.roughness_scale": _alias("relight.specular",
                                      roughness_scale=_V),
    "relight.metallic_scale": _alias("relight.specular",
                                     metallic_scale=_V),
    "relight.ao_strength": _alias("relight.ao", ao_strength=_V),
    "relight.rim_strength": _alias("relight.rim", rim_strength=_V),
    "relight.rim_power": _alias("relight.rim", rim_power=_V,
                                rim_strength=0.8),
    "relight.rim_color": _alias("relight.rim", rim_color=_V,
                                rim_strength=0.8),
    "relight.depth_strength": _alias("relight.depth_cleanup",
                                     depth_strength=_V),
    "relight.normal_strength": _alias("relight.depth_cleanup",
                                      normal_strength=_V),
    "relight.depth_black": _alias("relight.depth_cleanup",
                                  depth_black=_V),
    "relight.depth_white": _alias("relight.depth_cleanup",
                                  depth_white=_V),
    "relight.depth_gamma": _alias("relight.depth_cleanup",
                                  depth_gamma=_V),
    "relight.shadow_strength": _alias("relight.shadow",
                                      shadow_strength=_V),
    "relight.shadow_tint": _alias("relight.shadow",
                                  shadow_tint=_V,
                                  shadow_tint_strength=0.4),
    "relight.shadow_tint_strength": _alias(
        "relight.shadow", shadow_tint_strength=_V),
    "relight.fog_strength": _alias("relight.fog", fog_strength=_V),
    "relight.fog_color": _alias("relight.fog", fog_color=_V,
                                fog_strength=0.5),
    "relight.lineart_preserve": _alias("relight.lineart",
                                       lineart_preserve=_V),
    "relight.gobo_pattern": _alias("relight.gobo", pattern=_V,
                                   strength=0.6),
    "relight.gobo_strength": _alias("relight.gobo", strength=_V,
                                    pattern="blinds"),
    "relight.gobo_angle": _alias("relight.gobo", angle=_V,
                                 pattern="blinds", strength=0.6),
    "relight.gobo_scale": _alias("relight.gobo", scale=_V,
                                 pattern="blinds", strength=0.6),
    "relight.gobo_softness": _alias("relight.gobo", softness=_V,
                                    pattern="blinds", strength=0.6),
    "relight.gobo_image": _alias("relight.gobo", image=_V,
                                 pattern="custom", strength=0.6),
    "relight.god_rays_strength": _alias("relight.god_rays",
                                        strength=_V),
    "relight.god_rays_falloff": _alias("relight.god_rays",
                                       falloff=_V, strength=0.6),
    "relight.volumetric_cone_strength": _alias(
        "relight.god_rays", cone_strength=_V),
    "relight.style": _alias("relight.style", style=_V),
    "relight.composite_alpha": _alias("relight.style",
                                      composite_alpha=_V),
    # pseudo light fields -> nested lights (were ignored flat keys)
    "relight.key_intensity": _alias("relight.key_light",
                                    intensity=_V),
    "relight.key_color": _alias("relight.key_light", color=_V),
    "relight.key_distance": _alias("relight.key_light",
                                   distance=_V),
    "relight.key_radius": _alias("relight.key_light", radius=_V),
    "relight.key_wrap": _alias("relight.key_light", wrap=_V),
    "relight.fill_intensity": _alias("relight.fill_light",
                                     intensity=_V),
    "relight.fill_color": _alias("relight.fill_light", color=_V),
    "relight.rim_intensity": _alias("relight.rim_light",
                                    intensity=_V),
    "relight.back_intensity": _alias("relight.back_light",
                                     intensity=_V, enabled=True),
    "relight.back_color": _alias("relight.back_light", color=_V,
                                 enabled=True),
    # pass ops
    "pass.saturation": _alias(
        "colour.balance", saturation=("param", "amount")),
    "pass.hue_shift": _alias(
        "colour.balance", hue_shift=("param", "degrees")),
    "pass.temperature": _alias("colour.balance", temperature=0.5),
    "pass.grayscale": _alias("colour.balance", saturation=0.0),
    "pass.brightness": _alias("colour.exposure",
                              offset=("param", "amount")),
    "pass.contrast": _alias("colour.exposure",
                            contrast=("param", "amount")),
    "pass.gamma": _alias("pass.levels", gamma=("param", "gamma")),
    "pass.sepia": _alias("colour.look", sepia=1.0),
    "pass.swap_red_blue": _alias("colour.channels",
                                 mode="swap_rb", amount=1.0),
    "pass.isolate_red": _alias("colour.channels",
                               mode="isolate_red", amount=1.0),
    "pass.isolate_green": _alias("colour.channels",
                                 mode="isolate_green", amount=1.0),
    "pass.isolate_blue": _alias("colour.channels",
                                mode="isolate_blue", amount=1.0),
    "pass.clahe": _alias("pass.contrast_stretch", mode="clahe",
                         amount=1.0),
    "pass.equalize": _alias("pass.contrast_stretch",
                            mode="equalize", amount=1.0),
    "pass.normalize": _alias("pass.contrast_stretch",
                             mode="normalize", amount=1.0),
    "pass.blur": _alias("fx.blur", radius=("param", "kernel"),
                        amount=1.0),
    "pass.sharpen": _alias("fx.detail",
                           sharpen=("param", "amount")),
    "pass.vignette": _alias("fx.vignette", strength=0.7),
    "pass.grain": _alias("fx.grain", amount=0.5),
    "pass.posterize": _alias("fx.posterize",
                             steps=("param", "steps"), mix=1.0),
    "pass.threshold": _alias("fx.stylize", mode="threshold",
                             level=("param", "level"), amount=1.0),
    "pass.edge_detect": _alias("fx.stylize", mode="edge_detect",
                               amount=1.0),
    "pass.emboss": _alias("fx.stylize", mode="emboss", amount=1.0),
    "pass.solarize": _alias("fx.stylize", mode="solarize",
                            amount=1.0),
    "pass.pixelate": _alias("fx.stylize", mode="pixelate",
                            amount=1.0),
    "pass.denoise": _alias("clean.denoise", method="median",
                           kernel=5, strength=1.0),
    "pass.median": _alias("clean.denoise", method="median",
                          kernel=3, strength=1.0),
    "pass.bilateral": _alias("clean.denoise", method="bilateral",
                             strength=1.0),
    "clean.despeckle": _alias("clean.denoise", method="despeckle",
                              strength=("param", "strength")),
    "pass.dilate": _alias("clean.morphology", mode="dilate",
                          iterations=("param", "iterations"),
                          amount=1.0),
    "pass.erode": _alias("clean.morphology", mode="erode",
                         iterations=("param", "iterations"),
                         amount=1.0),
    "pass.open": _alias("clean.morphology", mode="open",
                        amount=1.0),
    "pass.close": _alias("clean.morphology", mode="close",
                         amount=1.0),
    "pass.alpha_from_luma": _alias("pass.matte_from_luma",
                                   amount=1.0),
    # Colour wheels (bundle 9): the wheels UI name for the
    # lift/gamma/gain/offset compound; params pass through and
    # missing ones fill neutral like other aliases.
    "colour.wheels": _alias(
        "colour.lift_gamma_gain",
        lift_r=("param", "lift_r"), lift_g=("param", "lift_g"),
        lift_b=("param", "lift_b"), gamma_r=("param", "gamma_r"),
        gamma_g=("param", "gamma_g"), gamma_b=("param", "gamma_b"),
        gain_r=("param", "gain_r"), gain_g=("param", "gain_g"),
        gain_b=("param", "gain_b"), offset_r=("param", "offset_r"),
        offset_g=("param", "offset_g"),
        offset_b=("param", "offset_b")),
    "colour.hue_vs_sat": _alias(
        "colour.hue_vs", sat_points=("param", "points")),
    "colour.hue_vs_lum": _alias(
        "colour.hue_vs", lum_points=("param", "points")),
}
for _mode in ("flip_horizontal", "flip_vertical", "rotate_90",
              "rotate_180", "rotate_270", "transpose",
              "crop_center", "resize_half", "resize_double"):
    ALIASES[f"pass.{_mode}"] = _alias("pass.geometry", mode=_mode)
ALIASES["pass.pad_border"] = _alias(
    "pass.geometry", mode="pad_border",
    pad_pixels=("param", "pixels"))
# Stage options -> stage compounds (param name unchanged).
_STAGE_ALIAS_TARGET = {}
for _e in _EFFECTS:
    if _e["source"] == "stage":
        for _name in _e["params"]:
            _STAGE_ALIAS_TARGET[_name] = _e["id"]
for _name, _target in _STAGE_ALIAS_TARGET.items():
    if f"stage.{_name}" != _target:
        ALIASES[f"stage.{_name}"] = _alias(_target, **{_name: _V})
# pass.levels / pass.invert keep their ids (now compound).
for _e in _EFFECTS:
    _e["aliases"] = sorted(a for a, (t, _m) in ALIASES.items()
                           if t == _e["id"])
    _legacy = [a for a in _e["aliases"]
               if a.startswith(("relight.", "stage."))]
    if _legacy:
        _src, _name = _legacy[0].split(".", 1)
        _e["ui_element_id"] = f"{'rel' if _src == 'relight' else 'stage'}-x-{_name}"


_BY_ID["colour.balance"]["ui_element_id"] = "rel-x-saturation"
_BY_ID["stage.matte"]["ui_element_id"] = "stage-x-feather"


def registry():
    """All v2 effect descriptors (compound effects; legacy ids
    are in each descriptor's ``aliases``)."""
    import copy
    return copy.deepcopy(_EFFECTS)


def registry_by_id():
    return {e["id"]: e for e in registry()}


def resolve_effect_id(effect_id):
    """Canonical v2 id for a v2 or legacy alias id, else None."""
    if effect_id in _BY_ID:
        return effect_id
    alias = ALIASES.get(effect_id)
    return alias[0] if alias else None


def default_params(effect_id):
    desc = _BY_ID[resolve_effect_id(effect_id)]
    return {k: (list(v["default"]) if isinstance(v["default"], list)
                else v["default"])
            for k, v in desc["params"].items()}


def neutral_params(effect_id):
    desc = _BY_ID[resolve_effect_id(effect_id)]
    return {k: (list(v["neutral"]) if isinstance(v["neutral"], list)
                else v["neutral"])
            for k, v in desc["params"].items()}


# --- validation / layer schema v2 ----------------------------------

def _validate_param(effect_id, name, spec, value):
    label = f"{effect_id} param {name}"
    ptype = spec["type"]
    if ptype in ("float", "int"):
        if isinstance(value, (bool, np.bool_, str, bytes)) or (
                isinstance(value, np.ndarray) and value.ndim > 0):
            raise ValueError(f"{label} must be a number")
        try:
            v = float(value)
        except (TypeError, ValueError, OverflowError):
            raise ValueError(f"{label} must be a finite number") \
                from None
        if not math.isfinite(v):
            raise ValueError(f"{label} must be a finite number")
        lo, hi = spec["min"], spec["max"]
        v = max(lo, min(hi, v))  # clamp into the renderable range
        if ptype == "int":
            if v != int(v):
                raise ValueError(
                    f"{label} must be a whole number, got {v:g}")
            return int(v)
        return v
    if ptype == "bool":
        if isinstance(value, bool):
            return value
        if isinstance(value, (int, float)) and value in (0, 1):
            return bool(value)  # legacy stage flip 0/1
        raise ValueError(f"{label} must be true or false")
    if ptype == "color":
        if not isinstance(value, str) or not _HEX.match(value):
            raise ValueError(
                f"{label} must be a #rgb/#rrggbb colour")
        v = value.lower()
        if len(v) == 4:
            v = "#" + "".join(c * 2 for c in v[1:])
        return v
    if ptype == "enum":
        if value not in spec["options"]:
            raise ValueError(
                f"{label} must be one of "
                f"{'/'.join(spec['options'])}, got {value!r}")
        return value
    if ptype == "text":
        if not isinstance(value, str) or len(value) > 512:
            raise ValueError(f"{label} must be text (max 512 chars)")
        return value
    if ptype == "points":
        if value is None:
            return None
        if not isinstance(value, (list, tuple)) or len(value) > 32:
            raise ValueError(
                f"{label} must be a list of [x, y] points")
        xlo, xhi = spec["x_range"]
        ylo, yhi = spec["y_range"]
        pts = []
        for pt in value:
            if not isinstance(pt, (list, tuple)) or len(pt) != 2:
                raise ValueError(
                    f"{label} points must be [x, y] pairs")
            x, y = pt
            for coord in (x, y):
                if isinstance(coord, (bool, str)) or not isinstance(
                        coord, (int, float)) or not math.isfinite(
                        coord):
                    raise ValueError(
                        f"{label} point coordinates must be "
                        "finite numbers")
            pts.append([max(xlo, min(xhi, float(x))),
                        max(ylo, min(yhi, float(y)))])
        return sorted(pts)
    raise ValueError(f"{label} has unknown type {ptype!r}")


def _migrate_params(effect_id, raw_params):
    """Raw params for a v2 or legacy id -> full validated v2
    params. Missing params fill with the descriptor default
    (v1 partial-params semantics); for a legacy alias id they
    fill neutral instead, so a migrated single-slider layer
    renders as it did, with explicit v2 params overlaying."""
    canonical = resolve_effect_id(effect_id)
    desc = _BY_ID[canonical]
    params = neutral_params(canonical) if effect_id in ALIASES \
        else default_params(canonical)
    raw = dict(raw_params or {})
    if effect_id in ALIASES:
        _target, mapping = ALIASES[effect_id]
        consumed = set()
        for param, source in mapping.items():
            if source == _V:
                consumed.add("value")
                if "value" in raw:
                    params[param] = raw["value"]
            elif isinstance(source, tuple):
                consumed.add(source[1])
                if source[1] in raw:
                    params[param] = raw[source[1]]
            else:
                params[param] = source
        raw = {k: v for k, v in raw.items() if k not in consumed}
    unknown = set(raw) - set(desc["params"])
    if unknown:
        raise ValueError(
            f"unknown param(s) {sorted(map(str, unknown))} for "
            f"{effect_id}; allowed: {sorted(desc['params'])}")
    params.update(raw)
    return {name: _validate_param(canonical, name, spec,
                                  params[name])
            for name, spec in desc["params"].items()}



# --- power windows + LUT layers (bundle 14) -------------------------
# A power window is a per-layer gradient mask (ellipse/rectangle,
# feathered, invertible, rotatable) composited with the layer
# target mask in apply_stack. Position/size can be keyframed by
# frame (static keyframes, linearly interpolated, ends held) --
# there is no tracker, so a moving subject needs keyframes, and
# the UI says exactly that. A LUT layer carries its .cube table on
# the layer (size + flat RGB data, red fastest) so stacks/presets
# stay self-contained.
WINDOW_SHAPES = ("ellipse", "rectangle")
WINDOW_DEFAULT = {"enabled": True, "shape": "ellipse", "cx": 0.5,
                  "cy": 0.5, "w": 0.5, "h": 0.5, "feather": 0.35,
                  "rotation": 0.0, "invert": False, "keyframes": []}


def _finite_clamp(value, lo, hi, label):
    if isinstance(value, (bool, str)) or not isinstance(
            value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{label} must be a finite number")
    return max(lo, min(hi, float(value)))


def validate_window(raw, label="power window"):
    """Cleaned power-window dict or ValueError (None stays None)."""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ValueError(f"{label} must be an object")
    unknown = set(raw) - set(WINDOW_DEFAULT)
    if unknown:
        raise ValueError(
            f"{label} has unknown field(s) {sorted(map(str, unknown))}")
    out = dict(WINDOW_DEFAULT)
    out.update(raw)
    for flag in ("enabled", "invert"):
        if not isinstance(out[flag], bool):
            raise ValueError(f"{label} {flag} must be true or false")
    if out["shape"] not in WINDOW_SHAPES:
        raise ValueError(
            f"{label} shape must be one of {'/'.join(WINDOW_SHAPES)}, "
            f"got {out['shape']!r}")
    out["cx"] = _finite_clamp(out["cx"], -0.5, 1.5, f"{label} cx")
    out["cy"] = _finite_clamp(out["cy"], -0.5, 1.5, f"{label} cy")
    out["w"] = _finite_clamp(out["w"], 0.01, 2.0, f"{label} w")
    out["h"] = _finite_clamp(out["h"], 0.01, 2.0, f"{label} h")
    out["feather"] = _finite_clamp(out["feather"], 0.0, 1.0,
                                   f"{label} feather")
    out["rotation"] = _finite_clamp(out["rotation"], -180.0, 180.0,
                                    f"{label} rotation")
    kfs = out["keyframes"] or []
    if not isinstance(kfs, list) or len(kfs) > 64:
        raise ValueError(f"{label} keyframes must be a list (max 64)")
    clean, seen = [], set()
    for kf in kfs:
        if not isinstance(kf, dict) or set(kf) - {
                "frame", "cx", "cy", "w", "h"}:
            raise ValueError(
                f"{label} keyframe must be {{frame, cx, cy[, w, h]}}")
        frame = kf.get("frame")
        if isinstance(frame, bool) or not isinstance(frame, int) \
                or frame < 0:
            raise ValueError(
                f"{label} keyframe frame must be an integer >= 0")
        if frame in seen:
            raise ValueError(
                f"{label} has two keyframes at frame {frame}")
        seen.add(frame)
        entry = {"frame": frame,
                 "cx": _finite_clamp(kf.get("cx", out["cx"]), -0.5,
                                     1.5, f"{label} keyframe cx"),
                 "cy": _finite_clamp(kf.get("cy", out["cy"]), -0.5,
                                     1.5, f"{label} keyframe cy")}
        for key in ("w", "h"):
            if key in kf:
                entry[key] = _finite_clamp(
                    kf[key], 0.01, 2.0, f"{label} keyframe {key}")
        clean.append(entry)
    out["keyframes"] = sorted(clean, key=lambda k: k["frame"])
    return out


def window_at_frame(window, frame_index=0):
    """Window geometry at a frame: keyframed cx/cy (and w/h when
    keyframed) interpolate linearly between keyframes and hold
    outside them; no keyframes = the static geometry."""
    win = validate_window(window)
    if win is None:
        return None
    kfs = win["keyframes"]
    if not kfs:
        return win
    frame = max(0, int(frame_index or 0))
    if frame <= kfs[0]["frame"]:
        src = kfs[0]
        win.update({k: src[k] for k in ("cx", "cy", "w", "h")
                    if k in src})
        return win
    if frame >= kfs[-1]["frame"]:
        src = kfs[-1]
        win.update({k: src[k] for k in ("cx", "cy", "w", "h")
                    if k in src})
        return win
    for a, b in zip(kfs, kfs[1:]):
        if a["frame"] <= frame <= b["frame"]:
            u = (frame - a["frame"]) / (b["frame"] - a["frame"])
            for key in ("cx", "cy", "w", "h"):
                va = a.get(key, win[key])
                vb = b.get(key, win[key])
                win[key] = va + (vb - va) * u
            return win
    return win  # pragma: no cover - bracketed above


def power_window_mask(shape_hw, window, frame_index=0):
    """Float32 HxW gradient mask (1 inside the window) or None
    when the window is absent/disabled."""
    win = window_at_frame(window, frame_index)
    if win is None or not win["enabled"]:
        return None
    height, width = int(shape_hw[0]), int(shape_hw[1])
    xs = (np.arange(width, dtype=np.float32) + 0.5) / width
    ys = (np.arange(height, dtype=np.float32) + 0.5) / height
    dx = xs[None, :] - win["cx"]
    dy = ys[:, None] - win["cy"]
    if win["rotation"]:
        rad = math.radians(win["rotation"])
        cos_r, sin_r = math.cos(rad), math.sin(rad)
        dx, dy = dx * cos_r + dy * sin_r, -dx * sin_r + dy * cos_r
    nx = np.abs(dx) / (win["w"] / 2.0)
    ny = np.abs(dy) / (win["h"] / 2.0)
    if win["shape"] == "ellipse":
        dist = np.sqrt(nx * nx + ny * ny)
    else:
        dist = np.maximum(nx, ny)
    feather = win["feather"]
    if feather <= 0:
        mask = (dist <= 1.0).astype(np.float32)
    else:
        mask = np.clip((1.0 + feather / 2.0 - dist) / feather,
                       0.0, 1.0)
        mask = (mask * mask * (3.0 - 2.0 * mask)).astype(np.float32)
    if win["invert"]:
        mask = 1.0 - mask
    return np.ascontiguousarray(mask, np.float32)


def validate_lut(raw, label="LUT"):
    """Cleaned {name, size, data} LUT or ValueError (None stays
    None). Data is flat RGB, red fastest, size**3 entries."""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ValueError(f"{label} must be an object")
    unknown = set(raw) - {"name", "size", "data",
                          "domain_min", "domain_max"}
    if unknown:
        raise ValueError(
            f"{label} has unknown field(s) {sorted(map(str, unknown))}")
    size = raw.get("size")
    if isinstance(size, bool) or not isinstance(size, int) \
            or not 2 <= size <= 64:
        raise ValueError(f"{label} size must be an integer in [2, 64]")
    data = raw.get("data")
    want = size ** 3 * 3
    if not isinstance(data, (list, tuple)) or len(data) != want:
        raise ValueError(
            f"{label} data must hold {want} numbers for a "
            f"{size}^3 table, got "
            f"{len(data) if isinstance(data, (list, tuple)) else type(data).__name__}")
    clean = []
    for value in data:
        if isinstance(value, (bool, str)) or not isinstance(
                value, (int, float)) or not math.isfinite(value):
            raise ValueError(f"{label} data must be finite numbers")
        clean.append(max(0.0, min(1.0, float(value))))
    name = raw.get("name") or "Imported LUT"
    if not isinstance(name, str) or len(name) > 120:
        raise ValueError(f"{label} name must be text (max 120)")
    out = {"name": name, "size": size, "data": clean}
    for key, default in (("domain_min", 0.0), ("domain_max", 1.0)):
        if key in raw:
            out[key] = _finite_clamp(raw[key], -4.0, 4.0,
                                     f"{label} {key}")
    if out.get("domain_max", 1.0) <= out.get("domain_min", 0.0):
        raise ValueError(f"{label} domain_max must exceed domain_min")
    return out


GROUP_MAX_DEPTH = 4


def validate_stack(stack, refuse_geometry=False, _depth=0,
                   _seen=None):
    """Cleaned layer-schema-v2 stack or ValueError.

    Entry: {uid, effect_id, name, enabled, opacity, blend,
    params, target, locked}. Legacy entries ({effect_id, mix,
    params:{value}}) migrate: mix -> opacity, legacy effect ids
    resolve through ALIASES. Numeric params clamp to their
    spec range; wrong types, unknown ids/params, duplicate
    uids and blend/target outside the allowlists are refused.
    ``refuse_geometry`` also refuses shape-changing geometry
    layers (apply_stack always does for enabled layers).

    Group (folder) entries (bundle 17): {uid, group: true,
    name, enabled, opacity, blend, locked, collapsed,
    children: [entries]}. Children render as a sub-stack and
    the result blends over the input at the group's opacity/
    blend, so bypassing/strengthening a folder is one control.
    Groups nest to GROUP_MAX_DEPTH; uids are unique across the
    whole tree."""
    if stack is None:
        return []
    if isinstance(stack, dict):
        stack = stack.get("layers", stack.get("stack", []))
    if not isinstance(stack, list):
        raise ValueError("effects stack must be a list")
    out = []
    seen_uids = _seen if _seen is not None else set()
    for i, entry in enumerate(stack):
        if not isinstance(entry, dict):
            raise ValueError(f"stack entry {i} must be an object")
        if entry.get("group") is True or "children" in entry:
            if _depth >= GROUP_MAX_DEPTH:
                raise ValueError(
                    f"stack entry {i} group nests deeper than "
                    f"{GROUP_MAX_DEPTH} folders")
            children = entry.get("children")
            if not isinstance(children, list):
                raise ValueError(
                    f"stack entry {i} group children must be "
                    "a list")
            for extra in ("window", "lut", "params"):
                if entry.get(extra):
                    raise ValueError(
                        f"stack entry {i} group cannot carry "
                        f"{extra}; put it on a child layer")
            uid = entry.get("uid")
            if uid is None:
                uid = f"grp{i}"
                suffix = 1
                while uid in seen_uids:
                    uid = f"grp{i}_{suffix}"
                    suffix += 1
            uid = str(uid)
            if not uid or uid in seen_uids:
                raise ValueError(
                    f"duplicate stack uid {uid!r}")
            seen_uids.add(uid)
            opacity = entry.get("opacity", entry.get("mix", 1.0))
            if isinstance(opacity, (bool, str)) or not \
                    isinstance(opacity, (int, float)) or \
                    not math.isfinite(opacity):
                raise ValueError(
                    f"stack entry {i} group opacity must be "
                    "a number")
            blend = entry.get("blend", "normal")
            if blend not in BLEND_MODES:
                raise ValueError(
                    f"stack entry {i} group blend must be one "
                    f"of {', '.join(BLEND_MODES)}, got {blend!r}")
            for flag in ("enabled", "locked", "collapsed"):
                if flag in entry and not isinstance(
                        entry[flag], bool):
                    raise ValueError(
                        f"stack entry {i} group {flag} must "
                        "be true or false")
            name = entry.get("name") or "Group"
            if not isinstance(name, str) or len(name) > 120:
                raise ValueError(
                    f"stack entry {i} group name must be text "
                    "(max 120)")
            out.append({
                "uid": uid, "group": True, "effect_id": None,
                "name": name,
                "enabled": bool(entry.get("enabled", True)),
                "opacity": max(0.0, min(1.0, float(opacity))),
                "mix": max(0.0, min(1.0, float(opacity))),
                "blend": blend, "target": "frame",
                "locked": bool(entry.get("locked", False)),
                "collapsed": bool(entry.get("collapsed", False)),
                "children": validate_stack(
                    children, refuse_geometry=refuse_geometry,
                    _depth=_depth + 1, _seen=seen_uids),
            })
            continue
        eid = entry.get("effect_id") or entry.get("id")
        canonical = resolve_effect_id(eid) if isinstance(
            eid, str) else None
        if canonical is None:
            raise ValueError(f"unknown effect {eid!r} in stack")
        desc = _BY_ID[canonical]
        if refuse_geometry and desc["geometry"] == "shape":
            raise ValueError(
                f"{eid} is shape-changing geometry and is "
                "refused in a colour stack; it compiles to the "
                "pass chain instead")
        uid = entry.get("uid")
        if uid is None:
            uid = f"fx{i}"
            suffix = 1
            while uid in seen_uids:
                uid = f"fx{i}_{suffix}"
                suffix += 1
        uid = str(uid)
        if not uid:
            raise ValueError(f"stack entry {i} uid must not be empty")
        if uid in seen_uids:
            raise ValueError(f"duplicate stack uid {uid!r}")
        seen_uids.add(uid)
        if "opacity" in entry and "mix" in entry and \
                entry["opacity"] != entry["mix"]:
            raise ValueError(
                f"stack entry {i} has both opacity and legacy "
                "mix with different values; keep opacity only")
        opacity = entry.get("opacity", entry.get("mix", 1.0))
        if isinstance(opacity, (bool, str)) or not isinstance(
                opacity, (int, float)) or not math.isfinite(opacity):
            raise ValueError(
                f"stack entry {i} opacity must be a number")
        opacity = max(0.0, min(1.0, float(opacity)))
        blend = entry.get("blend", "normal")
        if blend not in BLEND_MODES:
            raise ValueError(
                f"stack entry {i} blend must be one of "
                f"{', '.join(BLEND_MODES)}, got {blend!r}")
        target = entry.get("target") or "frame"
        if target not in TARGETS:
            raise ValueError(
                f"stack entry {i} target must be one of "
                f"{'/'.join(TARGETS)}, got {target!r}")
        for flag in ("enabled", "locked"):
            if flag in entry and not isinstance(entry[flag], bool):
                raise ValueError(
                    f"stack entry {i} {flag} must be true or false")
        name = entry.get("name") or desc["label"]
        if not isinstance(name, str) or len(name) > 120:
            raise ValueError(
                f"stack entry {i} name must be text (max 120)")
        params = entry.get("params") or {}
        if not isinstance(params, dict):
            raise ValueError(f"stack entry {i} params must be object")
        layer_out = {
            "uid": uid, "effect_id": canonical, "name": name,
            "enabled": bool(entry.get("enabled", True)),
            "opacity": opacity, "mix": opacity, "blend": blend,
            "params": _migrate_params(eid, params),
            "target": target,
            "locked": bool(entry.get("locked", False)),
            "geometry": desc["geometry"],
            "previewable": desc["previewable"],
        }
        if entry.get("window") is not None:
            layer_out["window"] = validate_window(
                entry["window"], f"stack entry {i} power window")
        if entry.get("lut") is not None:
            layer_out["lut"] = validate_lut(
                entry["lut"], f"stack entry {i} LUT")
        out.append(layer_out)
    return out


def flatten_stack(stack, enabled_only=False):
    """Effect entries of a stack in execution order, groups
    unfolded. With ``enabled_only``, bypassed/zero-opacity
    groups and layers drop out (their children never run)."""
    out = []
    for entry in validate_stack(stack):
        if entry.get("group"):
            if enabled_only and (not entry["enabled"]
                                 or entry["opacity"] == 0):
                continue
            out.extend(flatten_stack(entry["children"],
                                     enabled_only=enabled_only))
        elif not enabled_only or (entry["enabled"]
                                  and entry["opacity"] > 0):
            out.append(entry)
    return out


def stack_move(stack, uid, direction):
    """Reorder helper (AE stack up/down). Locked layers refuse."""
    stack = validate_stack(stack)
    idx = next((i for i, e in enumerate(stack) if e["uid"] == uid),
               None)
    if idx is None:
        raise ValueError(f"no stack entry {uid!r}")
    if stack[idx]["locked"]:
        raise ValueError(f"stack entry {uid!r} is locked")
    j = idx + (1 if direction > 0 else -1)
    if 0 <= j < len(stack):
        if stack[j]["locked"]:
            raise ValueError(
                f"stack entry {stack[j]['uid']!r} is locked")
        stack[idx], stack[j] = stack[j], stack[idx]
    return stack


# --- compile ---------------------------------------------------------
# Param -> flat relight field, for params the relight engine can
# carry. Anything else lives in the ordered layer sections (and
# is noted when it differs from neutral).
_RELIGHT_COMPILE = {
    "colour.balance": {"temperature": "temperature", "tint": "tint",
                       "saturation": "saturation",
                       "vibrance": "vibrance",
                       "hue_shift": "hue_shift"},
    "colour.exposure": {"exposure": "exposure",
                        "contrast": "contrast", "offset": "lift"},
    "colour.tone": {"highlights": "highlights",
                    "shadows_lift": "shadows_lift",
                    "whites": "whites", "blacks": "blacks"},
    "colour.split_toning": {
        "shadow_strength": "split_shadow_strength",
        "highlight_strength": "split_highlight_strength"},
    "colour.look": {"duotone_strength": "duotone_strength",
                    "sepia": "sepia",
                    "bleach_bypass": "bleach_bypass",
                    "teal_orange": "teal_orange",
                    "cross_process": "cross_process"},
    "fx.blur": {"amount": "blur_amount"},
    "fx.detail": {"sharpen": "sharpen", "clarity": "clarity",
                  "dehaze": "dehaze"},
    "fx.depth_blur": {"strength": "depth_blur",
                      "focal_depth": "focal_depth"},
    "fx.bloom": {"strength": "glow_strength",
                 "threshold": "glow_threshold"},
    "fx.halation": {"strength": "halation"},
    "fx.diffusion": {"strength": "diffusion"},
    "fx.edge_glow": {"strength": "edge_glow"},
    "fx.light_wrap": {"strength": "light_wrap"},
    "fx.vignette": {"strength": "vignette_strength",
                    "size": "vignette_size",
                    "protect_subject": "vignette_protect_subject"},
    "fx.grain": {"amount": "grain_amount"},
    "fx.chromatic_aberration": {"amount": "chromatic_aberration"},
    "fx.posterize": {"mix": "posterize_mix"},
    "fx.outline": {"strength": "outline_strength"},
    "relight.rim": {"rim_strength": "rim_strength",
                    "rim_power": "rim_power",
                    "rim_color": "rim_color"},
    "relight.shadow": {"shadow_strength": "shadow_strength",
                       "shadow_tint": "shadow_tint",
                       "shadow_tint_strength":
                       "shadow_tint_strength"},
    "relight.fog": {"fog_strength": "fog_strength",
                    "fog_color": "fog_color"},
    "relight.ao": {"ao_strength": "ao_strength"},
    "relight.gobo": {"pattern": "gobo_pattern",
                     "strength": "gobo_strength",
                     "angle": "gobo_angle", "scale": "gobo_scale",
                     "softness": "gobo_softness",
                     "image": "gobo_image"},
    "relight.god_rays": {"strength": "god_rays_strength",
                         "falloff": "god_rays_falloff",
                         "cone_strength":
                             "volumetric_cone_strength"},
    "relight.cel": {"cel_steps": "cel_steps",
                    "cel_softness": "cel_softness"},
    "relight.specular": {"specular_strength": "specular_strength",
                         "roughness_scale": "roughness_scale",
                         "metallic_scale": "metallic_scale"},
    "relight.diffuse": {"diffuse_mix": "diffuse_mix"},
    "relight.ambient": {"ambient_intensity": "ambient_intensity",
                        "ambient_color": "ambient_color"},
    "relight.style": {"style": "style",
                      "composite_alpha": "composite_alpha"},
    "relight.depth_cleanup": {"depth_black": "depth_black",
                              "depth_white": "depth_white",
                              "depth_gamma": "depth_gamma",
                              "depth_strength": "depth_strength",
                              "normal_strength": "normal_strength"},
    "relight.lineart": {"lineart_preserve": "lineart_preserve"},
}
_LIGHT_COMPILE = {"relight.key_light": "key",
                  "relight.fill_light": "fill",
                  "relight.rim_light": "rim",
                  "relight.back_light": "back"}


def _sparse_params(entry):
    desc = _BY_ID[entry["effect_id"]]
    return {k: v for k, v in entry["params"].items()
            if v != desc["params"][k]["neutral"]}


def compile_stack(stack):
    """Compile a stack for the engines without dropping anything.

    Returns schema-2 layers plus ordered per-section layer lists
    (colour/fx/clean/pass_chain/relight_layers/stage_layers,
    duplicates and opacity/blend/target preserved) and the flat
    ``relight`` / ``stage_options`` dicts the engines consume
    (sparse: only non-neutral params; duplicate flat fields keep
    the last value and are noted; pseudo light fields compile to
    nested ``key``/``fill``/``rim``/``back`` light dicts that
    RelightSettings.from_dict consumes). Params with no flat
    field are named in notes, never silently dropped."""
    stack = validate_stack(stack)
    relight_dict, stage_dict, notes = {}, {}, []
    sections = {"colour": [], "fx": [], "clean": [],
                "pass_chain": [], "relight_layers": [],
                "stage_layers": []}
    flat_sources = {}

    def _walk(entries):
        for entry in entries:
            if entry.get("group"):
                if not entry["enabled"] or \
                        entry["opacity"] == 0:
                    continue
                if entry["opacity"] < 1.0 or \
                        entry["blend"] != "normal":
                    notes.append(
                        f"group {entry['uid']} "
                        f"({entry['name']!r}): folder "
                        "opacity/blend apply in the stack "
                        "render; flat engine settings have "
                        "no equivalent")
                yield from _walk(entry["children"])
            else:
                yield entry

    for entry in _walk(stack):
        if not entry["enabled"] or entry["opacity"] == 0:
            continue
        eid = entry["effect_id"]
        desc = _BY_ID[eid]
        sparse = _sparse_params(entry)
        layer = {"uid": entry["uid"], "effect_id": eid,
                 "name": entry["name"], "opacity": entry["opacity"],
                 "blend": entry["blend"], "target": entry["target"],
                 "params": dict(entry["params"])}
        for extra in ("window", "lut"):
            if entry.get(extra) is not None:
                layer[extra] = entry[extra]
        if (entry.get("window") or {}).get("enabled"):
            notes.append(
                f"{entry['uid']} ({eid}): power window masks the "
                "layer in the stack render; flat engine settings "
                "cannot carry it")
        if entry.get("lut") is not None:
            notes.append(
                f"{entry['uid']} ({eid}): LUT table "
                f"({entry['lut']['size']}^3) renders in the stack; "
                "flat engine settings cannot carry it")
        source = desc["source"]
        if source in ("colour", "fx", "clean"):
            sections[source].append(layer)
        elif source == "pass":
            op = entry["params"].get("mode", desc["legacy_id"])
            if eid == "pass.matte_from_luma":
                op = "alpha_from_luma"
            sections["pass_chain"].append(
                dict(layer, op=op))
        elif source == "relight":
            sections["relight_layers"].append(layer)
        elif source == "stage":
            sections["stage_layers"].append(layer)
        if not desc["previewable"]:
            notes.append(
                f"{eid} is compile-only in a colour stack "
                f"({desc['preview_note']})")
        # Flat relight fields.
        mapping = _RELIGHT_COMPILE.get(eid, {})
        for param, field in mapping.items():
            if param in sparse:
                if field in flat_sources:
                    notes.append(
                        f"relight field {field} set by both "
                        f"{flat_sources[field]} and {entry['uid']}; "
                        "flat settings keep the last value "
                        "(both layers still render in the stack)")
                flat_sources[field] = entry["uid"]
                relight_dict[field] = sparse[param]
        if eid == "colour.lift_gamma_gain" and sparse:
            for group, field in (("lift", "lift"), ("gamma", "gamma"),
                                 ("gain", "gain")):
                values = [entry["params"][f"{group}_{c}"]
                          for c in "rgb"]
                neutral = _BY_ID[eid]["params"][
                    f"{group}_r"]["neutral"]
                if any(v != neutral for v in values):
                    relight_dict[field] = sum(values) / 3.0
                    if len(set(values)) > 1:
                        notes.append(
                            f"{entry['uid']}: per-channel {group} "
                            "has no flat relight field; compiled "
                            f"as the channel average for {field}")
            if any(k.startswith("offset_") for k in sparse):
                notes.append(
                    f"{entry['uid']}: lift/gamma/gain offset is "
                    "preview/layer-only (no flat relight field)")
        if eid in _LIGHT_COMPILE and sparse:
            light_name = _LIGHT_COMPILE[eid]
            nested = relight_dict.setdefault(light_name, {})
            for param, value in sparse.items():
                if param in nested:
                    notes.append(
                        f"light {light_name}.{param} set twice; "
                        "flat settings keep the last value")
                nested[param] = value
        if source == "stage":
            for param, value in sparse.items():
                if param in stage_dict:
                    notes.append(
                        f"stage option {param} set twice; flat "
                        "options keep the last value (both layers "
                        "still render in the stack)")
                stage_dict[param] = (1.0 if value else 0.0) \
                    if isinstance(value, bool) else value
        # Preview-only params (no flat field) that are set.
        carried = set(mapping)
        if eid in _LIGHT_COMPILE or source == "stage":
            carried = set(entry["params"])
        if eid == "colour.lift_gamma_gain":
            carried = {k for k in entry["params"]
                       if not k.startswith("offset_")}
        preview_only = [k for k in sparse if k not in carried]
        if preview_only and (mapping or eid in _RELIGHT_COMPILE):
            notes.append(
                f"{entry['uid']} ({eid}): "
                f"{', '.join(sorted(preview_only))} render in "
                "the stack preview/layers; flat relight settings "
                "cannot carry them")
        if (entry["opacity"] < 1.0 or entry["blend"] != "normal"
                or entry["target"] != "frame") and (
                mapping or source in ("relight", "stage")):
            notes.append(
                f"{entry['uid']} ({eid}): opacity/blend/target "
                "apply in the stack render; flat engine settings "
                "have no equivalent")
    return {"schema": SCHEMA, "layers": stack,
            "relight": relight_dict, "stage_options": stage_dict,
            "notes": notes, **sections}


# --- rendering -------------------------------------------------------

def _rgb(img):
    a = np.asarray(img, np.float32)
    if a.ndim == 2:
        a = np.repeat(a[..., None], 3, axis=2)
    if a.ndim != 3 or a.shape[2] < 3 or 0 in a.shape:
        raise ValueError(
            f"effects frame must be HxW or HxWx3+, got {a.shape}")
    return np.clip(a[..., :3], 0, 1).astype(np.float32)


def _lum(img):
    return img @ np.array([0.2126, 0.7152, 0.0722], np.float32)


def _hex_rgb(value):
    return np.array(relight.hex_to_rgb(value), np.float32)


def _blur(img, radius, mode="gaussian", angle=0.0):
    radius = float(radius)
    if radius <= 0:
        return img.copy()
    import cv2
    k = max(1, int(round(radius))) * 2 + 1
    if mode == "box":
        return cv2.blur(img, (k, k))
    if mode == "motion":
        kernel = np.zeros((k, k), np.float32)
        centre = k // 2
        rad = math.radians(float(angle))
        for t in range(-centre, centre + 1):
            x = int(round(centre + t * math.cos(rad)))
            y = int(round(centre + t * math.sin(rad)))
            if 0 <= x < k and 0 <= y < k:
                kernel[y, x] += 1.0
        kernel /= max(kernel.sum(), 1.0)
        return cv2.filter2D(img, -1, kernel)
    return cv2.GaussianBlur(img, (k, k), 0)


def _gray_pass(passes, name, shape):
    value = (passes or {}).get(name)
    if value is None:
        return None
    a = np.asarray(value, np.float32)
    if a.ndim == 3:
        a = a[..., 3] if name == "alpha" and a.shape[2] >= 4 \
            else a[..., :3].mean(axis=2)
    if a.shape != shape:
        raise ValueError(
            f"{name} pass shape {a.shape} does not match frame "
            f"{shape}")
    return np.clip(a, 0, 1).astype(np.float32)


def _alpha(passes, img, notes, effect_id):
    alpha = _gray_pass(passes, "alpha", img.shape[:2])
    if alpha is None:
        notes.append(
            f"{effect_id}: no alpha pass; using a luminance "
            "matte approximation")
        lum = _lum(img)
        alpha = np.clip((lum - 0.08) / 0.5, 0, 1).astype(np.float32)
    return alpha


def _depth(passes, img, notes, effect_id):
    depth = _gray_pass(passes, "depth", img.shape[:2])
    if depth is None:
        notes.append(
            f"{effect_id}: no depth pass; using luminance as a "
            "depth approximation")
        depth = _lum(img).astype(np.float32)
    return depth


def _spec_mask(passes, img, notes, effect_id, spec_mix=1.0):
    """Highlight source: specular pass mixed with luminance."""
    lum = _lum(img)
    spec = _gray_pass(passes, "specular", img.shape[:2])
    if spec is None:
        notes.append(
            f"{effect_id}: no specular pass, using luminance")
        return lum
    return np.maximum(lum * (1.0 - spec_mix), spec * spec_mix
                      + lum * (1.0 - spec_mix)).astype(np.float32)


def _post(img, fields, passes, notes, frame_index=0):
    """Run relight post-chain fields (exact engine semantics)."""
    settings = relight.RelightSettings.from_dict(fields)
    components = {}
    for key in ("depth", "alpha", "ao", "roughness", "metallic"):
        value = _gray_pass(passes, key, img.shape[:2])
        if value is not None:
            components[key] = value
    spec = _gray_pass(passes, "specular", img.shape[:2])
    if spec is not None:
        components["f0"] = np.repeat(spec[..., None], 3, axis=2)
    normal = (passes or {}).get("normal")
    if normal is not None:
        n = np.asarray(normal, np.float32)
        if n.shape[:2] != img.shape[:2] or n.ndim != 3:
            raise ValueError("normal pass shape does not match frame")
        n = n[..., :3]
        if n.min() >= 0:
            n = n * 2.0 - 1.0
        components["normal"] = n
    basecolor = (passes or {}).get("basecolor")
    if basecolor is not None:
        components["albedo"] = _rgb(basecolor)
    components["used"] = [k for k in (passes or {})]
    return relight.apply_post_chain(
        img, settings, frame_index=frame_index, notes=notes,
        components=components)


def _curve_lut(points):
    if not points:
        return np.linspace(0, 1, 256, dtype=np.float32)
    pts = sorted((float(x), float(y)) for x, y in points)
    xs = [0.0] + [p[0] for p in pts] + [1.0]
    ys = [pts[0][1] if pts[0][0] == 0 else 0.0] + \
        [p[1] for p in pts] + \
        [pts[-1][1] if pts[-1][0] == 1 else 1.0]
    return np.interp(np.linspace(0, 1, 256), xs, ys).astype(np.float32)


def _apply_curve(img, lut):
    idx = np.clip((img * 255).round().astype(int), 0, 255)
    return lut[idx]


def _hue_curve_weight(hue, points):
    if not points:
        return np.ones_like(hue)
    pts = sorted((float(h) % 360, float(v)) for h, v in points)
    xs = [p[0] - 360 for p in pts] + [p[0] for p in pts] + \
        [p[0] + 360 for p in pts]
    ys = [p[1] for p in pts] * 3
    return np.interp(hue.ravel(), xs, ys).reshape(hue.shape) \
        .astype(np.float32)


def _hsv(img):
    import cv2
    return cv2.cvtColor((np.clip(img, 0, 1) * 255).astype(np.uint8),
                        cv2.COLOR_RGB2HSV).astype(np.float32)


def _from_hsv(hsv):
    import cv2
    return cv2.cvtColor(
        np.clip(hsv, 0, 255).astype(np.uint8),
        cv2.COLOR_HSV2RGB).astype(np.float32) / 255.0


def _soft_mask(values, lo, hi, softness):
    """1 inside [lo, hi], feathered outside by softness span."""
    span = max(softness * max(hi - lo, 0.05), 1e-3)
    below = np.clip((values - (lo - span)) / span, 0, 1)
    above = np.clip(((hi + span) - values) / span, 0, 1)
    return np.minimum(below, above).astype(np.float32)


# Colour renderers ----------------------------------------------------

def _r_balance(img, p, passes, frame_index, notes):
    return _post(img, {k: p[k] for k in (
        "temperature", "tint", "saturation", "vibrance",
        "hue_shift")}, passes, notes, frame_index)


def _r_exposure(img, p, passes, frame_index, notes):
    out = (img + p["offset"] - p["pivot"]) * p["contrast"] \
        + p["pivot"]
    return out * p["exposure"]


def _r_tone(img, p, passes, frame_index, notes):
    lum = _lum(img)[..., None]
    out = img.copy()
    hp, sp = p["highlight_pivot"], p["shadow_pivot"]
    wp, bp = p["white_pivot"], p["black_pivot"]
    out = out + p["highlights"] * 0.3 * np.clip(
        (lum - hp) / max(1.0 - hp, 0.01), 0, 1)
    out = out + p["shadows_lift"] * 0.3 * np.clip(
        (sp - lum) / max(sp, 0.01), 0, 1)
    out = out + p["whites"] * 0.2 * np.clip(
        (lum - wp) / max(1.0 - wp, 0.01), 0, 1) ** 2
    out = out - p["blacks"] * 0.2 * np.clip(
        (bp - lum) / max(bp, 0.01), 0, 1) ** 2
    return out


def _r_lgg(img, p, passes, frame_index, notes):
    lift = np.array([p["lift_r"], p["lift_g"], p["lift_b"]],
                    np.float32)
    gamma = np.array([p["gamma_r"], p["gamma_g"], p["gamma_b"]],
                     np.float32)
    gain = np.array([p["gain_r"], p["gain_g"], p["gain_b"]],
                    np.float32)
    offset = np.array([p["offset_r"], p["offset_g"],
                       p["offset_b"]], np.float32)
    out = np.clip(img, 0, 1) ** (1.0 / np.maximum(gamma, 0.05))
    return out * gain + lift * (1.0 - out) + offset


def _r_curves(img, p, passes, frame_index, notes):
    out = _apply_curve(img, _curve_lut(p["master"]))
    for ch, key in enumerate(("red", "green", "blue")):
        if p[key]:
            out[..., ch] = _apply_curve(out[..., ch],
                                        _curve_lut(p[key]))
    return out


def _r_hue_vs(img, p, passes, frame_index, notes):
    hsv = _hsv(img)
    hue = hsv[..., 0] * 2.0
    if p["sat_points"]:
        hsv[..., 1] = np.clip(
            hsv[..., 1] * _hue_curve_weight(hue, p["sat_points"]),
            0, 255)
    if p["lum_points"]:
        hsv[..., 2] = np.clip(
            hsv[..., 2] * _hue_curve_weight(hue, p["lum_points"]),
            0, 255)
    return _from_hsv(hsv)


def _r_qualifier(img, p, passes, frame_index, notes):
    hsv = _hsv(img)
    hue = hsv[..., 0] * 2.0
    dist = np.abs((hue - p["hue_center"] + 180) % 360 - 180)
    half = p["hue_width"] / 2.0
    span = max(p["softness"] * half, 1.0)
    mask = np.clip(1.0 - (dist - half) / span, 0, 1)
    mask = mask * _soft_mask(hsv[..., 1] / 255.0, p["sat_min"],
                             p["sat_max"], p["softness"])
    mask = mask * _soft_mask(hsv[..., 2] / 255.0, p["lum_min"],
                             p["lum_max"], p["softness"])
    if p["show_mask"]:
        return np.repeat(mask[..., None], 3, axis=2)
    graded = hsv.copy()
    graded[..., 0] = (graded[..., 0] + p["hue_shift"] / 2.0) % 180
    graded[..., 1] = np.clip(graded[..., 1] * p["saturation"],
                             0, 255)
    graded[..., 2] = np.clip(graded[..., 2]
                             + p["brightness"] * 255, 0, 255)
    graded_rgb = _from_hsv(graded)
    return img * (1 - mask[..., None]) + graded_rgb * mask[..., None]


def soft_clip_values(values, strength=0.7, highlight_knee=0.8,
                     shadow_knee=0.15, mode="both"):
    """Knee soft-clip curve (bundle 18), per channel.

    Identity below the highlight knee / above the shadow knee.
    Past a knee the curve compresses with a tanh shoulder that
    leaves the knee at slope 1 (no visible kink) and bends
    toward the rail: strength 0 is identity everywhere,
    strength 1 flattens hardest but stays monotonic and never
    reaches the rail, so a 1.0 highlight
    keeps separation from a 0.95 one instead of both clipping
    to white. Inputs above 1 (a hot grade upstream) compress
    through the same shoulder instead of slamming the rail.
    """
    x = np.asarray(values, dtype=np.float64)
    s = float(np.clip(strength, 0.0, 1.0))
    if s <= 0.0 or mode not in ("both", "highlights", "shadows"):
        return np.clip(x, 0.0, 1.0).astype(np.float32)
    out = x.copy()
    if mode in ("both", "highlights"):
        knee = float(np.clip(highlight_knee, 0.3, 0.99))
        span = 1.0 - knee
        over = x > knee
        if np.any(over):
            t = (x[over] - knee) / span
            # tanh shoulder blended with the identity line by
            # strength; slope 1 at the knee either way.
            out[over] = knee + span * (
                (1.0 - s) * t + s * np.tanh(t))
    if mode in ("both", "shadows"):
        knee = float(np.clip(shadow_knee, 0.01, 0.6))
        under = out < knee
        if np.any(under):
            t = (knee - out[under]) / knee
            out[under] = knee - knee * (
                (1.0 - s) * t + s * np.tanh(t))
    return np.clip(out, 0.0, 1.0).astype(np.float32)


def _r_soft_clip(img, p, passes, frame_index, notes):
    return soft_clip_values(img, p["strength"],
                            p["highlight_knee"], p["shadow_knee"],
                            p["mode"])


def _r_split_toning(img, p, passes, frame_index, notes):
    lum = _lum(img)[..., None]
    pivot = min(max(p["pivot"] + p["balance"] * 0.25, 0.05), 0.95)
    shadow_w = np.clip((pivot - lum) / pivot, 0, 1) ** 1.5
    highlight_w = np.clip((lum - pivot) / (1.0 - pivot), 0, 1) ** 1.5
    return img + (_hex_rgb(p["shadow_color"])
                  * p["shadow_strength"] * 0.35 * shadow_w
                  + _hex_rgb(p["highlight_color"])
                  * p["highlight_strength"] * 0.35 * highlight_w)


def _r_look(img, p, passes, frame_index, notes):
    out = img
    lum = _lum(out)[..., None]
    if p["duotone_strength"]:
        duo = _hex_rgb(p["duotone_shadow"]) * (1 - lum) \
            + _hex_rgb(p["duotone_highlight"]) * lum
        out = out * (1 - p["duotone_strength"]) \
            + duo * p["duotone_strength"]
    if p["sepia"]:
        m = np.array([[0.393, 0.769, 0.189], [0.349, 0.686, 0.168],
                      [0.272, 0.534, 0.131]], np.float32)
        out = out * (1 - p["sepia"]) + (out @ m.T) * p["sepia"]
    if p["bleach_bypass"]:
        lum = _lum(out)[..., None]
        out = out * (1 - p["bleach_bypass"]) + np.clip(
            lum * 1.4 - 0.2, 0, 1) * p["bleach_bypass"]
    if p["teal_orange"]:
        lum = _lum(out)[..., None]
        grade = out.copy()
        grade[..., 0] += 0.12 * lum[..., 0]
        grade[..., 2] += 0.12 * (1 - lum[..., 0])
        out = out * (1 - p["teal_orange"]) + grade * p["teal_orange"]
    if p["cross_process"]:
        cp = out.copy()
        cp[..., 0] = np.clip(cp[..., 0] * 1.2, 0, 1)
        cp[..., 1] = cp[..., 1] ** 1.3
        cp[..., 2] = np.clip(cp[..., 2] * 0.85 + 0.08, 0, 1)
        out = out * (1 - p["cross_process"]) \
            + cp * p["cross_process"]
    return out


def _r_channels(img, p, passes, frame_index, notes):
    mode = p["mode"]
    if mode == "swap_rb":
        target = img[..., [2, 1, 0]]
    elif mode == "grayscale":
        target = np.repeat(_lum(img)[..., None], 3, axis=2)
    else:
        ch = {"isolate_red": 0, "isolate_green": 1,
              "isolate_blue": 2}[mode]
        target = np.repeat(img[..., ch:ch + 1], 3, axis=2)
    return img * (1 - p["amount"]) + target * p["amount"]


def _r_levels(img, p, passes, frame_index, notes):
    if p["black"] >= p["white"]:
        raise ValueError(
            "pass.levels black point must be below white point")
    out = np.clip((img - p["black"]) / (p["white"] - p["black"]),
                  0, 1)
    # Midpoint bends the curve: gamma from midpoint position.
    gamma = p["gamma"] * (math.log(0.5)
                          / math.log(max(p["midpoint"], 0.01))) \
        if p["midpoint"] != 0.5 else p["gamma"]
    out = out ** (1.0 / max(gamma, 0.01))
    out = p["out_black"] + out * (p["out_white"] - p["out_black"])
    return img * (1 - p["amount"]) + out * p["amount"]


def _r_contrast_stretch(img, p, passes, frame_index, notes):
    import cv2
    if p["luminance_only"]:
        source = _lum(img)
        channels = [source]
    else:
        channels = [img[..., c] for c in range(3)]
    stretched = []
    for channel in channels:
        u8 = (np.clip(channel, 0, 1) * 255).astype(np.uint8)
        if p["mode"] == "clahe":
            result = cv2.createCLAHE(
                clipLimit=float(p["clip_limit"]),
                tileGridSize=(int(p["tiles_x"]),
                              int(p["tiles_y"]))).apply(u8)
            stretched.append(result.astype(np.float32) / 255.0)
        elif p["mode"] == "equalize":
            stretched.append(
                cv2.equalizeHist(u8).astype(np.float32) / 255.0)
        else:
            lo, hi = float(channel.min()), float(channel.max())
            stretched.append((channel - lo) / max(hi - lo, 1e-6))
    if p["luminance_only"]:
        ratio = stretched[0] / np.maximum(_lum(img), 1e-4)
        target = np.clip(img * ratio[..., None], 0, 1)
    else:
        target = np.dstack(stretched)
    return img * (1 - p["amount"]) + target * p["amount"]


def _r_invert(img, p, passes, frame_index, notes):
    target = img.copy()
    if p["channels"] == "all":
        target = 1.0 - img
    elif p["channels"] == "luma":
        lum = _lum(img)[..., None]
        target = np.clip(img + (1.0 - 2.0 * lum), 0, 1)
    else:
        ch = {"red": 0, "green": 1, "blue": 2}[p["channels"]]
        target[..., ch] = 1.0 - img[..., ch]
    return img * (1 - p["amount"]) + target * p["amount"]


# Lens / glow / stylize renderers -------------------------------------

def _r_blur(img, p, passes, frame_index, notes):
    blurred = _blur(img, p["radius"], p["mode"], p["angle"])
    return img * (1 - p["amount"]) + blurred * p["amount"]


def _r_detail(img, p, passes, frame_index, notes):
    out = img
    if p["dehaze"]:
        depth = _gray_pass(passes, "depth", img.shape[:2])
        if depth is None:
            notes.append("fx.detail: no depth pass; uniform dehaze")
            amount = p["dehaze"]
        else:
            amount = (p["dehaze"] * (0.2 + 0.8 * (1.0 - depth)))[
                ..., None]
        out = np.clip((out - 0.08 * amount)
                      / np.maximum(1 - 0.16 * amount, 0.1), 0, 1)
    for amount_key, radius_key in (("clarity", "clarity_radius"),
                                   ("sharpen", "sharpen_radius")):
        amount = p[amount_key]
        if amount:
            detail = out - _blur(out, p[radius_key])
            if p["threshold"]:
                gate = np.clip(
                    (np.abs(detail).max(axis=2, keepdims=True)
                     - p["threshold"]) / max(p["threshold"], 0.01),
                    0, 1)
                detail = detail * gate
            out = out + detail * amount
    return out


def _r_depth_blur(img, p, passes, frame_index, notes):
    depth = _depth(passes, img, notes, "fx.depth_blur")
    coc = np.clip((np.abs(depth - p["focal_depth"])
                   - p["focal_range"] / 2.0)
                  / max(1.0 - p["focal_range"] / 2.0, 0.05),
                  0, 1) * p["strength"]
    if p["edge_protect"]:
        alpha = _gray_pass(passes, "alpha", img.shape[:2])
        if alpha is not None:
            edge = np.clip(np.abs(alpha - _blur(alpha, 2)) * 4, 0, 1)
            coc = coc * (1.0 - 0.7 * edge)
    out = img
    for i, fraction in enumerate((0.25, 0.6, 1.0)):
        tier = _blur(img, max(p["max_radius"] * fraction, 0.5))
        mix = np.clip(coc * 3 - i, 0, 1)[..., None]
        out = out * (1 - mix) + tier * mix
    return out


def _bright_mask(img, p, passes, notes, effect_id):
    source = _spec_mask(passes, img, notes, effect_id,
                        p.get("spec_mix", 0.0))
    knee = max(p.get("knee", 0.1), 0.01)
    threshold = p["threshold"]
    mask = np.clip((source - (threshold - knee)) / (2 * knee),
                   0, 1)
    return mask * mask * (3 - 2 * mask)  # smoothstep


def _r_bloom(img, p, passes, frame_index, notes):
    mask = _bright_mask(img, p, passes, notes, "fx.bloom")
    glow = img * mask[..., None]
    radius_x = p["radius"] * (1.0 + max(p["anamorphic"], 0) * 3)
    radius_y = p["radius"] * (1.0 + max(-p["anamorphic"], 0) * 3)
    import cv2
    for i in range(int(p["iterations"])):
        scale = 0.5 ** i
        kx = max(1, int(round(radius_x * scale))) * 2 + 1
        ky = max(1, int(round(radius_y * scale))) * 2 + 1
        glow = cv2.GaussianBlur(glow, (kx, ky), 0)
    glow = glow * _hex_rgb(p["tint"]) * p["strength"]
    return 1 - (1 - img) * (1 - np.clip(glow, 0, 1))


def _r_halation(img, p, passes, frame_index, notes):
    mask = _bright_mask(img, dict(p, knee=0.15), passes, notes,
                        "fx.halation")
    halo = _blur(img * mask[..., None], p["radius"])
    return img + halo * _hex_rgb(p["tint"]) * p["strength"]


def _r_diffusion(img, p, passes, frame_index, notes):
    blurred = _blur(img, p["radius"])
    lum = _lum(img)
    highlight = np.clip((lum - p["threshold"])
                        / max(1.0 - p["threshold"], 0.01), 0, 1)
    mix = p["strength"] * ((1 - p["highlight_mix"])
                           + p["highlight_mix"] * highlight)
    return img * (1 - mix[..., None]) + blurred * mix[..., None]


def _edge_band(alpha, radius, outside=True):
    blurred = _blur(alpha, radius)
    band = blurred - alpha if outside else alpha - blurred
    return np.clip(band * 2.0, 0, 1)


def _r_edge_glow(img, p, passes, frame_index, notes):
    alpha = _alpha(passes, img, notes, "fx.edge_glow")
    band = _edge_band(alpha, p["radius"], outside=True)
    if p["threshold"]:
        band = np.clip((band - p["threshold"])
                       / max(1 - p["threshold"], 0.01), 0, 1)
    return img + band[..., None] * _hex_rgb(p["color"]) \
        * p["strength"] * 0.6


def _r_light_wrap(img, p, passes, frame_index, notes):
    alpha = _alpha(passes, img, notes, "fx.light_wrap")
    band = _edge_band(alpha, p["radius"], outside=False)
    bg_w = 1.0 - alpha
    sample = _blur(img * bg_w[..., None], p["radius"]) \
        / np.maximum(_blur(bg_w, p["radius"]), 1e-4)[..., None]
    sample = sample * (1 - p["color_mix"]) \
        + _hex_rgb(p["color"]) * p["color_mix"] * _lum(sample)[
            ..., None]
    mix = (band * p["strength"])[..., None]
    return img * (1 - mix) + np.clip(sample, 0, 1) * mix


def _r_drop_shadow(img, p, passes, frame_index, notes):
    alpha = _alpha(passes, img, notes, "fx.drop_shadow")
    shadow = alpha
    if p["spread"]:
        import cv2
        shadow = cv2.dilate(
            shadow, np.ones((3, 3), np.uint8),
            iterations=max(1, int(round(p["spread"]))))
    shadow = character_stage._shift(
        shadow, int(round(p["offset_y"])),
        int(round(p["offset_x"])))
    shadow = _blur(shadow, p["blur"])
    shadow = np.clip(shadow * p["opacity"] * (1 - alpha), 0, 1)
    return img * (1 - shadow[..., None]) \
        + _hex_rgb(p["color"]) * shadow[..., None]


def _r_vignette(img, p, passes, frame_index, notes):
    h, w = img.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    dx = (xx / max(w - 1, 1) - p["centre_x"]) * 2
    dy = (yy / max(h - 1, 1) - p["centre_y"]) * 2
    # Roundness blends circular and rectangular (Chebyshev) falloff.
    circular = np.hypot(dx, dy)
    rectangular = np.maximum(np.abs(dx), np.abs(dy)) * 1.25
    dist = circular * p["roundness"] \
        + rectangular * (1 - p["roundness"])
    feather = max(p["feather"], 0.01)
    vig = np.clip((dist - p["size"]) / feather, 0, 1)
    vig = vig * vig * (3 - 2 * vig)
    if p["protect_subject"]:
        alpha = _gray_pass(passes, "alpha", img.shape[:2])
        if alpha is None:
            notes.append("fx.vignette: no alpha pass; no subject "
                         "protection")
        else:
            vig = vig * (1.0 - p["protect_subject"] * alpha)
    amount = (vig * p["strength"])[..., None]
    return img * (1 - amount) + _hex_rgb(p["colour"]) * amount


def _r_grain(img, p, passes, frame_index, notes):
    rng = np.random.default_rng(12345 + int(frame_index))
    shape = img.shape[:2] if p["mono"] else img.shape
    noise = rng.normal(0, 0.08 * p["amount"], shape).astype(
        np.float32)
    if p["size"] > 1.0:
        noise = _blur(noise, p["size"] - 1.0)
        noise = noise * p["size"]  # restore energy after blur
    lum = _lum(img)
    weight = (1 - p["shadow_weight"]) \
        + p["shadow_weight"] * (0.35 + 0.65 * (1.0 - lum))
    if p["mono"]:
        return img + (noise * weight)[..., None]
    return img + noise * weight[..., None]


def _r_ca(img, p, passes, frame_index, notes):
    import cv2
    h, w = img.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    if p["mode"] == "linear":
        rad = math.radians(p["angle"])
        off_x = np.full_like(xx, math.cos(rad) * p["amount"] * 6)
        off_y = np.full_like(yy, math.sin(rad) * p["amount"] * 6)
    else:
        rx = (xx - p["centre_x"] * (w - 1)) / max(w / 2.0, 1.0)
        ry = (yy - p["centre_y"] * (h - 1)) / max(h / 2.0, 1.0)
        radial = np.hypot(rx, ry)
        amount = p["amount"] * 6 * radial ** max(p["falloff"], 0.0)
        unit_x = np.where(radial > 1e-6,
                          rx / np.maximum(radial, 1e-6), 0)
        unit_y = np.where(radial > 1e-6,
                          ry / np.maximum(radial, 1e-6), 0)
        off_x, off_y = unit_x * amount, unit_y * amount
    depth = _gray_pass(passes, "depth", img.shape[:2])
    if depth is not None:
        defocus = np.clip(np.abs(depth - 0.7) * 2, 0, 1)
        factor = 0.3 + 0.7 * defocus
        off_x, off_y = off_x * factor, off_y * factor
    red = cv2.remap(img[..., 0], xx + off_x, yy + off_y,
                    cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    blue = cv2.remap(img[..., 2], xx - off_x, yy - off_y,
                     cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    return np.dstack([red, img[..., 1], blue]).astype(np.float32)


def _r_posterize(img, p, passes, frame_index, notes):
    steps = max(int(p["steps"]), 2)
    if p["luminance_only"]:
        lum = _lum(img)
        band = np.round(np.clip(lum, 0, 1) * steps) / steps
        if p["softness"]:
            band = band * (1 - p["softness"]) \
                + lum * p["softness"]
        target = np.clip(
            img * (band / np.maximum(lum, 1e-4))[..., None], 0, 1)
    else:
        band = np.round(np.clip(img, 0, 1) * steps) / steps
        target = band * (1 - p["softness"]) + img * p["softness"]
    return img * (1 - p["mix"]) + target * p["mix"]


def _r_outline(img, p, passes, frame_index, notes):
    source = p["source"]
    edge = None
    if source in ("auto", "alpha"):
        alpha = _gray_pass(passes, "alpha", img.shape[:2])
        if alpha is not None:
            import cv2
            dilated = cv2.dilate(
                alpha, np.ones((3, 3), np.uint8),
                iterations=max(1, int(round(p["width"]))))
            edge = np.clip(dilated - alpha, 0, 1)
    if edge is None and source in ("auto", "depth"):
        depth = _gray_pass(passes, "depth", img.shape[:2])
        if depth is not None:
            gy, gx = np.gradient(depth)
            edge = np.clip(np.hypot(gx, gy) * 6 * p["width"], 0, 1)
    if edge is None:
        if source != "luminance":
            notes.append("fx.outline: no alpha/depth pass; "
                         "luminance edges only")
        lum = _lum(img)
        gy, gx = np.gradient(lum)
        edge = np.clip(np.hypot(gx, gy) * 6 * p["width"], 0, 1)
    if p["threshold"]:
        edge = np.clip((edge - p["threshold"])
                       / max(1 - p["threshold"], 0.01), 0, 1)
    amount = (edge * p["strength"])[..., None]
    return img * (1 - amount) + _hex_rgb(p["color"]) * amount


def _r_stylize(img, p, passes, frame_index, notes):
    import cv2
    mode = p["mode"]
    if mode == "edge_detect":
        lum = _lum(img)
        gy, gx = np.gradient(lum)
        target = np.repeat(
            np.clip(np.hypot(gx, gy) * p["edge_gain"], 0, 1)[..., None],
            3, axis=2)
    elif mode == "emboss":
        lum = _lum(img)
        shifted = np.roll(lum, 1, axis=1)
        target = np.repeat(
            np.clip(0.5 + (lum - shifted) * p["edge_gain"] / 2, 0, 1)[
                ..., None], 3, axis=2)
    elif mode == "solarize":
        target = np.where(img > p["level"], 1 - img, img)
    elif mode == "threshold":
        target = (img > p["level"]).astype(np.float32)
    else:  # pixelate
        h, w = img.shape[:2]
        size = max(int(p["pixel_size"]), 1)
        small = cv2.resize(
            img, (max(1, w // size), max(1, h // size)),
            interpolation=cv2.INTER_AREA)
        target = cv2.resize(small, (w, h),
                            interpolation=cv2.INTER_NEAREST)
    if p["invert"]:
        target = 1.0 - target
    return img * (1 - p["amount"]) + target * p["amount"]


# Cleaning renderers ---------------------------------------------------

def _r_denoise(img, p, passes, frame_index, notes):
    import cv2
    out = img
    for _ in range(int(p["iterations"])):
        if p["method"] in ("median", "despeckle"):
            kernel = int(p["kernel"]) | 1
            u8 = (np.clip(out, 0, 1) * 255).astype(np.uint8)
            cleaned = cv2.medianBlur(
                u8, min(kernel, 15)).astype(np.float32) / 255.0
            if p["method"] == "despeckle":
                # Only replace pixels that deviate strongly
                # (speckles), keep real detail.
                deviation = np.abs(out - cleaned).max(axis=2)
                gate = np.clip(deviation * 6, 0, 1)[..., None]
                cleaned = out * (1 - gate) + cleaned * gate
        elif p["method"] == "bilateral":
            cleaned = cv2.bilateralFilter(
                out, int(p["kernel"]) | 1,
                float(p["sigma_color"]), float(p["sigma_space"]))
        else:  # nlm
            u8 = (np.clip(out, 0, 1) * 255).astype(np.uint8)
            cleaned = cv2.fastNlMeansDenoisingColored(
                u8, None, float(p["sigma_color"]) * 60,
                float(p["sigma_color"]) * 60, 7, 21
            ).astype(np.float32) / 255.0
        out = out * (1 - p["strength"]) + cleaned * p["strength"]
    return out


def _r_deband(img, p, passes, frame_index, notes):
    smooth = _blur(img, p["radius"])
    # Blend only where the local gradient is small (banding
    # lives in smooth gradients, not at real edges).
    lum = _lum(img)
    gy, gx = np.gradient(lum)
    gradient = np.hypot(gx, gy)
    gate = np.clip(1.0 - gradient / max(p["threshold"], 0.005),
                   0, 1)
    mix = (p["strength"] * gate)[..., None]
    out = img * (1 - mix) + smooth * mix
    if p["grain"]:
        rng = np.random.default_rng(3 + int(frame_index))
        out = out + rng.normal(
            0, 0.012 * p["grain"], img.shape[:2]).astype(
                np.float32)[..., None]
    return out


def _r_morphology(img, p, passes, frame_index, notes):
    import cv2
    kernel = np.ones((int(p["kernel"]) | 1,) * 2, np.uint8)
    iterations = max(int(p["iterations"]), 0)
    if iterations == 0:
        return img
    fn = {"dilate": cv2.dilate, "erode": cv2.erode}[p["mode"]] \
        if p["mode"] in ("dilate", "erode") else None
    if fn is not None:
        target = fn(img, kernel, iterations=iterations)
    else:
        op = cv2.MORPH_OPEN if p["mode"] == "open" else cv2.MORPH_CLOSE
        target = cv2.morphologyEx(img, op, kernel,
                                  iterations=iterations)
    return img * (1 - p["amount"]) + target * p["amount"]


def _r_edge_clean(img, p, passes, frame_index, notes):
    alpha = _gray_pass(passes, "alpha", img.shape[:2])
    if alpha is None:
        notes.append("clean.edge_clean: no alpha pass; using a "
                     "luminance matte approximation")
        alpha = np.clip((_lum(img) - 0.08) / 0.5, 0, 1)
    import cv2
    cleaned = alpha
    if p["erode"]:
        cleaned = cv2.erode(
            cleaned, np.ones((3, 3), np.uint8),
            iterations=max(1, int(round(p["erode"]))))
    if p["feather"]:
        cleaned = _blur(cleaned, p["feather"])
    interior = _blur(img, 6)
    edge = np.clip(cleaned * (1 - cleaned) * 4, 0, 1)
    decon = p["decontaminate"]
    out = img * (1 - edge[..., None] * decon) \
        + interior * edge[..., None] * decon
    if p["spill_strength"]:
        # Pull edge saturation toward grey (colour spill removal).
        lum = _lum(out)[..., None]
        spill = edge[..., None] * p["spill_strength"]
        out = out * (1 - spill) + lum * spill
    if isinstance(passes, dict):
        passes["alpha_cleaned"] = cleaned
    return out


# Relight approximation renderers --------------------------------------
# Non-post relight fields: defined approximations against the
# supplied passes, relative to engine defaults so neutral params
# are identity. Full shading runs in Anime Relight; each
# descriptor's preview_note says so.

def _r_rim(img, p, passes, frame_index, notes):
    alpha = _alpha(passes, img, notes, "relight.rim")
    band = _edge_band(alpha, p["width"], outside=False)
    power_gate = np.clip(band * (1.0 + p["rim_power"] / 6.0), 0, 1)
    delta = p["rim_strength"] - 0.35
    return img + power_gate[..., None] * _hex_rgb(p["rim_color"]) \
        * delta * 0.6


def _r_shadow(img, p, passes, frame_index, notes):
    alpha = _alpha(passes, img, notes, "relight.shadow")
    depth = _gray_pass(passes, "depth", img.shape[:2])
    rad = math.radians(p["direction_deg"])
    dx = int(round(-math.sin(rad) * 10))
    dy = int(round(abs(math.cos(rad)) * 10 + 4))
    cast = character_stage._shift(_blur(alpha, p["softness"]),
                                  dy, dx)
    cast = np.clip(cast * (1 - alpha), 0, 1)
    if depth is not None:
        cast = cast * (0.4 + 0.6 * (1.0 - depth))
    delta = p["shadow_strength"] - 0.45
    out = img * (1.0 - cast[..., None] * delta)
    tint = p["shadow_tint_strength"]
    if tint:
        out = out * (1 - cast[..., None] * tint * 0.5) \
            + _hex_rgb(p["shadow_tint"]) * cast[..., None] \
            * tint * 0.35
    return out


def _r_fog(img, p, passes, frame_index, notes):
    depth = _depth(passes, img, notes, "relight.fog")
    span = max(p["depth_end"] - p["depth_start"], 0.01)
    fog = np.clip(((1.0 - depth) - p["depth_start"]) / span, 0, 1)
    amount = (fog * p["fog_strength"])[..., None]
    return img * (1 - amount) + _hex_rgb(p["fog_color"]) * amount


def _r_ao(img, p, passes, frame_index, notes):
    ao = _gray_pass(passes, "ao", img.shape[:2])
    if ao is None:
        notes.append("relight.ao: no ao pass; deriving occlusion "
                     "from blurred luminance/alpha")
        alpha = _gray_pass(passes, "alpha", img.shape[:2])
        base = alpha if alpha is not None else _lum(img)
        ao = np.clip(1.0 - np.abs(base - _blur(base, p["radius"]))
                     * 3, 0, 1)
    # Rescale relative to the engine default strength 0.85.
    factor = (1.0 - p["ao_strength"] * (1.0 - ao)) \
        / np.maximum(1.0 - 0.85 * (1.0 - ao), 0.05)
    tinted = img * factor[..., None]
    if p["color"] != "#000000":
        occlusion = np.clip(1.0 - factor, 0, 1)[..., None]
        tinted = tinted * (1 - occlusion) \
            + _hex_rgb(p["color"]) * occlusion
    return tinted


def _gobo_pattern(img, p, notes):
    h, w = img.shape[:2]
    if p["pattern"] == "custom" and p["image"]:
        import cv2
        raw = cv2.imread(p["image"], cv2.IMREAD_GRAYSCALE)
        if raw is not None:
            pattern = cv2.resize(raw, (w, h)).astype(np.float32) \
                / 255.0
            return _blur(pattern, p["softness"] * 8)
        notes.append("relight.gobo: custom image unreadable; "
                     "using blinds approximation")
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    rad = math.radians(p["angle"])
    u = (xx * math.cos(rad) + yy * math.sin(rad)) \
        * p["scale"] / max(min(h, w) / 8.0, 1.0)
    v = (-xx * math.sin(rad) + yy * math.cos(rad)) \
        * p["scale"] / max(min(h, w) / 8.0, 1.0)
    if p["pattern"] == "foliage":
        pattern = 0.5 + 0.5 * np.sin(u * 2.1 + np.sin(v * 1.7) * 2) \
            * np.cos(v * 1.3 + np.sin(u) * 2)
    elif p["pattern"] == "caustics":
        pattern = 0.5 + 0.5 * np.sin(
            u * 3 + np.sin(v * 2.4) * 3) * np.sin(
                v * 2.7 + np.cos(u * 1.9) * 3)
        pattern = np.clip(pattern * 1.6 - 0.3, 0, 1)
    else:  # blinds (and custom fallback)
        pattern = 0.5 + 0.5 * np.sign(np.sin(u * math.pi))
        pattern = np.clip(pattern, 0, 1)
    pattern = _blur(pattern.astype(np.float32), p["softness"] * 8)
    return 1.0 - pattern if p["invert"] else pattern


def _r_gobo(img, p, passes, frame_index, notes):
    if p["pattern"] == "none" or not p["strength"]:
        return img
    pattern = _gobo_pattern(img, p, notes)
    blocked = (1.0 - pattern) * p["strength"]
    return img * (1.0 - blocked[..., None] * 0.75)


def _r_god_rays(img, p, passes, frame_index, notes):
    lum = _lum(img)
    bright = np.clip((lum - p["threshold"])
                     / max(1.0 - p["threshold"], 0.01), 0, 1)
    depth = _gray_pass(passes, "depth", img.shape[:2])
    if depth is not None:
        bright = bright * (0.3 + 0.7 * (1.0 - depth))
    else:
        notes.append("relight.god_rays: no depth pass; rays not "
                     "depth-occluded in preview")
    h, w = img.shape[:2]
    source = img * bright[..., None]
    rays = np.zeros_like(img)
    samples = max(int(p["samples"]), 2)
    cx, cy = p["source_x"] * (w - 1), p["source_y"] * (h - 1)
    import cv2
    for i in range(samples):
        t = i / samples
        scale = 1.0 - t * 0.35
        m = np.array([[scale, 0, cx * (1 - scale)],
                      [0, scale, cy * (1 - scale)]], np.float32)
        weight = (1.0 - t) ** p["falloff"]
        rays += cv2.warpAffine(source, m, (w, h)) * weight
    rays /= max(sum((1.0 - i / samples) ** p["falloff"]
                    for i in range(samples)), 1e-6)
    out = img + rays * _hex_rgb(p["color"]) * p["strength"] * 0.8
    if p.get("cone_strength"):
        # Visible volumetric cone wedge: source -> frame centre
        # axis, angular falloff to cone_angle, radial fade,
        # alpha-occluded where the subject matte is supplied.
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        dx, dy = xx - cx, yy - cy
        axis = np.array([w / 2.0 - cx, h / 2.0 - cy], np.float32)
        axis /= (np.linalg.norm(axis) + 1e-6)
        dist = np.hypot(dx, dy)
        cosang = (dx * axis[0] + dy * axis[1]) / (dist + 1e-6)
        cos_outer = math.cos(math.radians(
            float(np.clip(p.get("cone_angle", 35.0), 5, 90))))
        cone = np.clip((cosang - cos_outer) /
                       max(1.0 - cos_outer, 1e-3), 0, 1) ** 1.5
        cone = cone / (1.0 + (dist / max(h, w) * 1.6) ** 2)
        alpha = _gray_pass(passes, "alpha", img.shape[:2])
        if alpha is not None:
            cone = cone * (1.0 - 0.85 * np.clip(alpha, 0, 1))
        out = out + _hex_rgb(p["color"]) * cone[..., None] \
            * float(p["cone_strength"]) * 0.45
    return out


def _r_depth_cleanup(img, p, passes, frame_index, notes):
    depth = _depth(passes, img, notes, "relight.depth_cleanup")
    span = max(p["depth_white"] - p["depth_black"], 1e-4)
    cleaned = np.clip((depth - p["depth_black"]) / span, 0, 1)
    if p["depth_gamma"] != 1.0:
        cleaned = cleaned ** p["depth_gamma"]
    if isinstance(passes, dict):
        passes["depth_cleaned"] = cleaned
    # Relief shading: depth/normal gradients scaled by deviation
    # from engine defaults (identity at defaults).
    gy, gx = np.gradient(cleaned)
    relief = np.clip((gx + gy) * 4, -1, 1)
    normal = (passes or {}).get("normal")
    if normal is not None:
        n = np.asarray(normal, np.float32)[..., :3]
        if n.min() >= 0:
            n = n * 2.0 - 1.0
        relief = relief + np.clip(n[..., 0] + n[..., 1], -1, 1) \
            * 0.5
    else:
        notes.append("relight.depth_cleanup: no normal pass; "
                     "relief from depth gradient only")
    amount = (p["depth_strength"] - 1.0) * 0.25 \
        + (p["normal_strength"] - 1.0) * 0.25 \
        + (p["depth_gamma"] - 1.0) * 0.1 \
        + (p["depth_black"] + (1.0 - p["depth_white"])) * 0.2
    return img * (1.0 + relief[..., None] * amount)


def _r_lineart(img, p, passes, frame_index, notes):
    lum = _lum(img)
    line = np.clip((p["threshold"] - lum)
                   / max(p["threshold"], 0.01), 0, 1)
    if p["radius"] > 0.5:
        line = np.maximum(line, _blur(line, p["radius"]) * 0.7)
    delta = p["lineart_preserve"] - 0.8
    return img * (1.0 - line[..., None] * delta * 0.8)


def _r_cel(img, p, passes, frame_index, notes):
    steps = int(p["cel_steps"])
    if steps <= 0:
        return img
    lum = _lum(img)
    banded = np.round(np.clip(lum, 0, 1) * steps) / steps
    soft = p["cel_softness"]
    banded = banded * (1 - soft * 0.5) + lum * soft * 0.5
    if p["preserve_chroma"]:
        return img * (banded / np.maximum(lum, 1e-4))[..., None]
    return np.repeat(banded[..., None], 3, axis=2)


def _r_specular(img, p, passes, frame_index, notes):
    out = img
    spec = _gray_pass(passes, "specular", img.shape[:2])
    if spec is None:
        notes.append("relight.specular: no specular pass; using "
                     "highlight luminance")
        spec = np.clip((_lum(img) - 0.5) * 2, 0, 1)
    delta = p["specular_strength"] - 1.0
    if delta:
        out = out + spec[..., None] * _hex_rgb(
            p["highlight_tint"]) * delta * 0.35
    roughness = _gray_pass(passes, "roughness", img.shape[:2])
    rough_delta = p["roughness_scale"] - 1.0
    if rough_delta:
        if roughness is None:
            notes.append("relight.specular: no roughness pass; "
                         "uniform roughness response")
            roughness = np.full(img.shape[:2], 0.55, np.float32)
        blurred = _blur(out, 6)
        mix = np.clip(roughness * rough_delta, -1, 1)[..., None]
        out = out * (1 - np.abs(mix) * 0.6) \
            + (blurred if rough_delta > 0 else
               out + (out - blurred)) * np.abs(mix) * 0.6
    metallic = _gray_pass(passes, "metallic", img.shape[:2])
    metal_delta = p["metallic_scale"] - 1.0
    if metal_delta:
        if metallic is None:
            notes.append("relight.specular: no metallic pass; "
                         "using specular as metallic proxy")
            metallic = spec
        lum = _lum(out)[..., None]
        saturated = lum + (out - lum) * (1.0 + metal_delta * 0.5)
        mix = np.clip(metallic * abs(metal_delta), 0, 1)[..., None]
        out = out * (1 - mix) + saturated * mix
    return out


def _r_diffuse(img, p, passes, frame_index, notes):
    basecolor = (passes or {}).get("basecolor")
    if basecolor is None:
        notes.append("relight.diffuse: no basecolor pass; "
                     "approximating albedo with desaturated, "
                     "blurred plate")
        lum = _lum(img)[..., None]
        albedo = _blur(lum + (img - lum) * 0.6, 3)
    else:
        albedo = _rgb(basecolor)
    if p["albedo_saturation"] != 1.0:
        lum = _lum(albedo)[..., None]
        albedo = lum + (albedo - lum) * p["albedo_saturation"]
    # diffuse_mix 1 = engine default (identity here); lower
    # mixes toward the albedo plate in preview.
    mix = 1.0 - p["diffuse_mix"]
    out = img * (1 - mix) + albedo * mix
    if p["detail_preserve"]:
        out = out + (img - _blur(img, 2)) * p["detail_preserve"]
    return out


def _r_ambient(img, p, passes, frame_index, notes):
    delta = p["ambient_intensity"] - 0.22
    return img + _hex_rgb(p["ambient_color"]) * delta * 0.6


def _r_style(img, p, passes, frame_index, notes):
    if p["style"] == "realistic":
        return img
    cel = _r_cel(img, {"cel_steps": 4, "cel_softness": 0.25,
                       "preserve_chroma": True},
                 passes, frame_index, notes)
    line = _r_lineart(cel, {"lineart_preserve": 0.95,
                            "threshold": 0.25, "radius": 1.0},
                      passes, frame_index, notes)
    return line


def _make_light_renderer(light_name, neutral_intensity):
    def render(img, p, passes, frame_index, notes):
        intensity = p["intensity"] if p["enabled"] else 0.0
        delta = intensity - neutral_intensity
        if delta == 0:
            return img
        h, w = img.shape[:2]
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        rad = math.radians(p["azimuth"])
        # Azimuth 0 = front, 90 = camera-right, 180 = behind.
        direction_x = math.sin(rad)
        direction_y = -math.sin(math.radians(p["elevation"]))
        gradient = 0.5 + 0.5 * (
            direction_x * (xx / max(w - 1, 1) - 0.5)
            + direction_y * (yy / max(h - 1, 1) - 0.5)) * 2
        gradient = np.clip(gradient, 0, 1)
        gradient = gradient * (1 - p["wrap"] * 0.5) \
            + 0.5 * p["wrap"]
        falloff = 1.0 / (1.0 + max(p["distance"] - 2.0, 0) * 0.15)
        alpha = _gray_pass(passes, "alpha", img.shape[:2])
        if alpha is not None and light_name in ("rim", "back"):
            gradient = gradient * np.clip(
                alpha - _blur(alpha, 3), 0, 1) * 3
        amount = gradient[..., None] * delta * 0.18 * falloff
        return img + _hex_rgb(p["color"]) * amount
    return render


# Stage renderer ---------------------------------------------------------

def _r_stage(effect_id):
    def render(img, p, passes, frame_index, notes):
        alpha = _gray_pass(passes, "alpha", img.shape[:2])
        if alpha is None:
            notes.append(
                f"{effect_id}: no alpha pass; using a derived "
                "luminance matte")
            alpha = np.clip((_lum(img) - 0.08) / 0.5, 0, 1)
        plate = (passes or {}).get("background")
        if plate is None:
            plate = (passes or {}).get("plate")
        if plate is None:
            notes.append(
                f"{effect_id}: no background/plate pass; preview "
                "backdrop is a derived dimmed/blurred frame")
            plate_rgb = _blur(img, 8) * 0.82
        else:
            plate_rgb = _rgb(plate)
        depth = _gray_pass(passes, "depth", img.shape[:2])
        shadow = character_stage.contact_shadow(alpha, depth=depth)
        options = dict(character_stage.STAGE_OPTION_DEFAULTS)
        for key, value in p.items():
            options[key] = (1.0 if value else 0.0) \
                if isinstance(value, bool) else value
        sample = character_stage.sample_plate(plate_rgb)
        image, _shadow = character_stage._apply_stage_options(
            img, alpha, plate_rgb, shadow, sample, options)
        return image
    return render



# --- LUT (.cube) apply / parse / bake (bundle 14) -------------------

def apply_lut(img, lut, interpolation="trilinear", strength=1.0):
    """Apply a validated LUT table to an RGB frame (trilinear or
    nearest), mixed by strength. Domain min/max scale the input
    into the table as .cube specifies."""
    lut = validate_lut(lut)
    if lut is None:
        return _rgb(img)
    size = lut["size"]
    table = np.asarray(lut["data"], np.float32).reshape(
        size, size, size, 3)  # [blue][green][red]
    src = _rgb(img)
    lo = lut.get("domain_min", 0.0)
    hi = lut.get("domain_max", 1.0)
    coords = np.clip((src - lo) / (hi - lo), 0.0, 1.0) * (size - 1)
    if interpolation == "nearest":
        idx = np.rint(coords).astype(int)
        out = table[idx[..., 2], idx[..., 1], idx[..., 0]]
    else:
        base = np.floor(coords).astype(int)
        base = np.minimum(base, size - 2)
        frac = coords - base
        out = np.zeros_like(src)
        for db in (0, 1):
            wb = frac[..., 2] if db else 1.0 - frac[..., 2]
            for dg in (0, 1):
                wg = frac[..., 1] if dg else 1.0 - frac[..., 1]
                for dr in (0, 1):
                    wr = frac[..., 0] if dr else 1.0 - frac[..., 0]
                    weight = (wb * wg * wr)[..., None]
                    out += weight * table[base[..., 2] + db,
                                          base[..., 1] + dg,
                                          base[..., 0] + dr]
    strength = max(0.0, min(1.0, float(strength)))
    return np.clip(src * (1.0 - strength) + out * strength,
                   0, 1).astype(np.float32)


def _r_lut(img, p, passes, frame_index, notes):
    lut = (passes or {}).get("_lut")
    if lut is None:
        notes.append(
            "colour.lut: no .cube table on this layer yet -- "
            "import one in the inspector; rendering identity")
        return img.copy()
    return apply_lut(img, lut, p["interpolation"], p["strength"])


def parse_cube(text, name=None):
    """Parse .cube text into a validated LUT dict. 3D tables
    only: a 1D LUT, a missing/short table or junk lines are named
    errors, never a silently wrong grade."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError("empty .cube file")
    if len(text) > 64 * 1024 * 1024:
        raise ValueError(".cube file is over 64 MB; refusing")
    size, title, domain_min, domain_max = None, None, None, None
    data = []
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        head = line.split(None, 1)[0].upper()
        if head == "TITLE":
            title = line.split(None, 1)[1].strip().strip('"') \
                if len(line.split(None, 1)) > 1 else None
        elif head == "LUT_3D_SIZE":
            try:
                size = int(line.split()[1])
            except (IndexError, ValueError):
                raise ValueError(
                    f".cube line {lineno}: bad LUT_3D_SIZE") from None
        elif head == "LUT_1D_SIZE":
            raise ValueError(
                "this is a 1D .cube LUT; AMVFX applies 3D LUTs -- "
                "export a 3D table (LUT_3D_SIZE) instead")
        elif head in ("DOMAIN_MIN", "DOMAIN_MAX"):
            parts = line.split()[1:]
            try:
                value = float(parts[0])
            except (IndexError, ValueError):
                raise ValueError(
                    f".cube line {lineno}: bad {head}") from None
            if len(parts) > 1 and any(
                    float(x) != value for x in parts[1:]):
                raise ValueError(
                    f".cube line {lineno}: per-channel {head} is "
                    "not supported; use one value for all channels")
            if head == "DOMAIN_MIN":
                domain_min = value
            else:
                domain_max = value
        elif head in ("LUT_3D_INPUT_RANGE", "LUT_1D_INPUT_RANGE"):
            continue  # informational in files that also set DOMAIN
        else:
            parts = line.split()
            if len(parts) != 3:
                raise ValueError(
                    f".cube line {lineno}: expected an RGB triple, "
                    f"got {line[:60]!r}")
            try:
                data.extend(float(x) for x in parts)
            except ValueError:
                raise ValueError(
                    f".cube line {lineno}: non-numeric table entry "
                    f"{line[:60]!r}") from None
    if size is None:
        raise ValueError(
            "no LUT_3D_SIZE in this .cube file; not a 3D LUT")
    lut = {"name": (name or title or "Imported LUT")[:120],
           "size": size, "data": data}
    if domain_min is not None:
        lut["domain_min"] = domain_min
    if domain_max is not None:
        lut["domain_max"] = domain_max
    return validate_lut(lut, ".cube LUT")


def format_cube(lut, title=None):
    """Serialise a LUT dict as .cube text (red fastest)."""
    lut = validate_lut(lut)
    if lut is None:
        raise ValueError("no LUT to write")
    lines = [f'TITLE "{(title or lut["name"]).replace(chr(34), "")}"',
             f"LUT_3D_SIZE {lut['size']}"]
    if lut.get("domain_min") not in (None, 0.0):
        v = lut["domain_min"]
        lines.append(f"DOMAIN_MIN {v:g} {v:g} {v:g}")
    if lut.get("domain_max") not in (None, 1.0):
        v = lut["domain_max"]
        lines.append(f"DOMAIN_MAX {v:g} {v:g} {v:g}")
    data = lut["data"]
    for i in range(0, len(data), 3):
        lines.append(f"{data[i]:.6f} {data[i + 1]:.6f} "
                     f"{data[i + 2]:.6f}")
    return "\n".join(lines) + "\n"


# Effects whose render is a pure per-pixel colour function, so a
# stack of them bakes exactly into a 3D LUT. Anything spatial
# (blur/glow/grain), pass-aware (relight/stage) or masked cannot.
COLOUR_ONLY_IDS = frozenset(
    e["id"] for e in _EFFECTS if e["source"] == "colour") | {
        "pass.levels", "pass.contrast_stretch", "pass.invert"}


def stack_colour_only_problems(stack):
    """Reasons a stack cannot bake to .cube (empty = it can)."""
    problems = []

    def _walk(entries):
        for entry in entries:
            if not entry["enabled"] or entry["opacity"] == 0:
                continue
            if entry.get("group"):
                if entry["blend"] != "normal":
                    problems.append(
                        f"group “{entry['name']}” blends "
                        f"{entry['blend']}; a LUT bakes "
                        "normal blending only")
                yield from _walk(entry["children"])
            else:
                yield entry

    for entry in _walk(validate_stack(stack)):
        label = f"“{entry['name']}” ({entry['effect_id']})"
        if entry["effect_id"] not in COLOUR_ONLY_IDS:
            problems.append(
                f"{label} is not a colour-only effect")
        if entry["target"] != "frame":
            problems.append(
                f"{label} targets {entry['target']}, not the frame")
        if entry["blend"] != "normal":
            problems.append(
                f"{label} blends {entry['blend']}; a LUT bakes "
                "normal blending only")
        if (entry.get("window") or {}).get("enabled"):
            problems.append(
                f"{label} has a power window; a LUT has no mask")
        if entry["params"].get("show_mask"):
            problems.append(
                f"{label} is showing its qualifier mask, not "
                "grading")
        if entry["effect_id"] == "colour.lut" and \
                entry.get("lut") is None:
            problems.append(f"{label} has no .cube table yet")
    return problems


def stack_to_cube(stack, size=33, title=None, colour_mgmt=None):
    """Bake a colour-only stack into .cube text by rendering the
    identity lattice through apply_stack (the same engine the
    preview uses, so the export matches what was graded)."""
    if isinstance(size, bool) or not isinstance(size, int) \
            or not 2 <= size <= 64:
        raise ValueError("LUT size must be an integer in [2, 64]")
    mgmt = stack_colour_mgmt(stack, colour_mgmt)
    stack = validate_stack(stack)
    if not flatten_stack(stack, enabled_only=True) and \
            mgmt == DEFAULT_COLOUR_MGMT:
        raise ValueError(
            "the chain has no enabled layer -- nothing to bake")
    problems = stack_colour_only_problems(stack)
    if problems:
        raise ValueError(
            "only a colour-only stack bakes to .cube: "
            + "; ".join(problems))
    axis = np.linspace(0.0, 1.0, size, dtype=np.float32)
    blue, green, red = np.meshgrid(axis, axis, axis, indexing="ij")
    lattice = np.stack([red, green, blue], axis=-1).reshape(
        size * size, size, 3)
    baked, _notes = apply_stack(lattice, stack, colour_mgmt=mgmt)
    lut = {"name": (title or "AMVFX grade")[:120], "size": size,
           "data": [float(v) for v in baked.reshape(-1)]}
    return {"cube": format_cube(lut, title=title), "size": size,
            "title": lut["name"],
            "colour_mgmt": mgmt,
           "layers": len(flatten_stack(stack,
                                        enabled_only=True))}


_RENDERERS = {
    "colour.balance": _r_balance,
    "colour.exposure": _r_exposure,
    "colour.tone": _r_tone,
    "colour.lift_gamma_gain": _r_lgg,
    "colour.curves": _r_curves,
    "colour.hue_vs": _r_hue_vs,
    "colour.qualifier": _r_qualifier,
    "colour.lut": _r_lut,
    "colour.soft_clip": _r_soft_clip,
    "colour.split_toning": _r_split_toning,
    "colour.look": _r_look,
    "colour.channels": _r_channels,
    "pass.levels": _r_levels,
    "pass.contrast_stretch": _r_contrast_stretch,
    "pass.invert": _r_invert,
    "fx.blur": _r_blur,
    "fx.detail": _r_detail,
    "fx.depth_blur": _r_depth_blur,
    "fx.bloom": _r_bloom,
    "fx.halation": _r_halation,
    "fx.diffusion": _r_diffusion,
    "fx.edge_glow": _r_edge_glow,
    "fx.light_wrap": _r_light_wrap,
    "fx.drop_shadow": _r_drop_shadow,
    "fx.vignette": _r_vignette,
    "fx.grain": _r_grain,
    "fx.chromatic_aberration": _r_ca,
    "fx.posterize": _r_posterize,
    "fx.outline": _r_outline,
    "fx.stylize": _r_stylize,
    "clean.denoise": _r_denoise,
    "clean.deband": _r_deband,
    "clean.morphology": _r_morphology,
    "clean.edge_clean": _r_edge_clean,
    "relight.rim": _r_rim,
    "relight.shadow": _r_shadow,
    "relight.fog": _r_fog,
    "relight.ao": _r_ao,
    "relight.gobo": _r_gobo,
    "relight.god_rays": _r_god_rays,
    "relight.depth_cleanup": _r_depth_cleanup,
    "relight.lineart": _r_lineart,
    "relight.cel": _r_cel,
    "relight.specular": _r_specular,
    "relight.diffuse": _r_diffuse,
    "relight.ambient": _r_ambient,
    "relight.style": _r_style,
    "relight.key_light": _make_light_renderer("key", 2.2),
    "relight.fill_light": _make_light_renderer("fill", 0.55),
    "relight.rim_light": _make_light_renderer("rim", 1.1),
    "relight.back_light": _make_light_renderer("back", 0.8),
}
for _e in _EFFECTS:
    if _e["source"] == "stage":
        _RENDERERS[_e["id"]] = _r_stage(_e["id"])


def _is_neutral(entry):
    desc = _BY_ID[entry["effect_id"]]
    return all(entry["params"][k] == spec["neutral"]
               for k, spec in desc["params"].items())


def apply_new_effect(img, effect_id, params, passes=None):
    """Apply one effect (v2 or legacy id) at full opacity.
    Kept for v1 callers; returns (image, notes)."""
    canonical = resolve_effect_id(effect_id)
    if canonical is None:
        raise ValueError(f"unknown effect {effect_id!r}")
    layer = validate_stack([{"effect_id": effect_id,
                             "params": params or {}}])[0]
    notes = []
    out = _render_layer(_rgb(img), layer, dict(passes or {}), 0,
                        notes)
    return np.clip(out, 0, 1).astype(np.float32), notes


def _render_layer(base, entry, passes, frame_index, notes):
    desc = _BY_ID[entry["effect_id"]]
    if not desc["previewable"]:
        raise ValueError(
            f"{entry['effect_id']} cannot render in a colour "
            f"stack preview: {desc['preview_note']}")
    if desc["neutral_identity"] and _is_neutral(entry):
        # Byte-identical neutral: no arithmetic, no clip drift.
        if entry["effect_id"] == "clean.edge_clean":
            alpha = _gray_pass(passes, "alpha", base.shape[:2])
            if alpha is not None and isinstance(passes, dict):
                passes["alpha_cleaned"] = alpha
        return base.copy()
    renderer = _RENDERERS.get(entry["effect_id"])
    if renderer is None:  # pragma: no cover - registry guard
        raise ValueError(
            f"no renderer for {entry['effect_id']}; registry "
            "entry would be a silent no-op")
    if desc["preview_note"] and desc["source"] in (
            "relight", "stage"):
        notes.append(f"{entry['effect_id']}: "
                     f"{desc['preview_note']}")
    if entry.get("lut") is not None:
        passes["_lut"] = entry["lut"]
    try:
        out = renderer(base, entry["params"], passes, frame_index,
                       notes)
    finally:
        passes.pop("_lut", None)
    out = np.asarray(out, np.float32)
    if out.shape != base.shape:
        raise ValueError(
            f"{entry['effect_id']} changed frame shape "
            f"{base.shape} -> {out.shape}")
    return np.clip(np.nan_to_num(out), 0, 1).astype(np.float32)


def apply_stack(img, stack, passes=None, frame_index=0,
                colour_mgmt=None):
    """Apply an effects stack to an RGB frame in stack order.

    Each enabled layer renders to its own buffer from the
    current composite, is masked to its target
    (frame/subject/background via the alpha pass, luminance
    matte approximation noted when missing), then composites
    with timeline.blend_frame at the layer opacity. Bypassed
    and zero-opacity layers are skipped; duplicates render
    independently. Shape-changing geometry and alpha-producing
    layers are refused with the descriptor's reason. Returns
    (image, notes)."""
    mgmt = stack_colour_mgmt(stack, colour_mgmt)
    stack = validate_stack(stack)
    passes = dict(passes or {})
    notes = []
    if mgmt != DEFAULT_COLOUR_MGMT:
        notes.append(
            f"colour management: input {mgmt['input']} -> "
            f"sRGB working -> output {mgmt['output']} "
            "(transfer only; Rec.709/sRGB share primaries)")
    out = _apply_entries(
        colour_mgmt_input(_rgb(img), mgmt), stack, passes,
        frame_index, notes)
    out = colour_mgmt_output(out, mgmt)
    # De-duplicate repeated approximation notes, keep order.
    seen = set()
    unique_notes = []
    for note in notes:
        if note not in seen:
            seen.add(note)
            unique_notes.append(note)
    return out, unique_notes


def _apply_entries(out, entries, passes, frame_index, notes):
    for entry in entries:
        if entry.get("group"):
            if not entry["enabled"] or entry["opacity"] == 0:
                continue
            rendered = _apply_entries(
                out.copy(), entry["children"], passes,
                frame_index, notes)
            out = blend_frame(out, rendered, entry["blend"],
                              entry["opacity"] * 100.0)
            out = np.clip(out, 0, 1).astype(np.float32)
            continue
        if not entry["enabled"] or entry["opacity"] == 0:
            continue
        desc = _BY_ID[entry["effect_id"]]
        if not desc["previewable"]:
            raise ValueError(
                f"{entry['effect_id']} is refused in a colour "
                f"stack: {desc['preview_note']}")
        rendered = _render_layer(out, entry, passes, frame_index,
                                 notes)
        mask = None
        if entry["target"] != "frame":
            alpha = _alpha(passes, out, notes, entry["effect_id"])
            mask = alpha if entry["target"] == "subject" \
                else 1.0 - alpha
        window_mask = power_window_mask(out.shape[:2],
                                        entry.get("window"),
                                        frame_index)
        if window_mask is not None:
            mask = window_mask if mask is None \
                else mask * window_mask
        if mask is not None:
            rendered = out * (1 - mask[..., None]) \
                + rendered * mask[..., None]
        out = blend_frame(out, rendered, entry["blend"],
                          entry["opacity"] * 100.0)
        out = np.clip(out, 0, 1).astype(np.float32)
    return out


# --- scopes -----------------------------------------------------------

def scopes(img, bins=64):
    """DaVinci-style scope data: RGB histogram, waveform (luma
    column density), parade (per-channel), vectorscope (Cb/Cr
    density). Returns JSON-able nested lists."""
    a = _rgb(img)
    # v0.317.2 live-preview latency: scopes ran on up to
    # 320x180 with np.add.at densities (~95ms at 480px, the
    # whole drag budget). Sample <=192x108 and count with
    # bincount; shapes/keys unchanged, percentages are
    # sampled estimates either way.
    small = a[::max(1, -(-a.shape[0] // 108)),
              ::max(1, -(-a.shape[1] // 192))]
    hist = []
    for ch in range(3):
        counts, _ = np.histogram(small[..., ch], bins=bins,
                                 range=(0, 1))
        hist.append([int(c) for c in counts])
    lum = _lum(small)

    def density(values, cols):
        col_idx = (np.arange(values.shape[1]) * cols
                   // max(values.shape[1], 1))
        row_idx = np.clip((1 - values) * bins, 0, bins - 1).astype(int)
        flat = (row_idx * cols
                + np.broadcast_to(col_idx, values.shape)).ravel()
        out = np.bincount(flat, minlength=bins * cols)
        return out.reshape(bins, cols).astype(np.int32).tolist()

    cols = min(96, small.shape[1])
    waveform = density(lum, cols)
    parade = [density(small[..., ch], cols // 3) for ch in range(3)]
    cb = np.clip(0.5 + (small[..., 2] - lum) * 0.564, 0, 1)
    cr = np.clip(0.5 + (small[..., 0] - lum) * 0.713, 0, 1)
    vec_flat = (np.clip((1 - cr) * bins, 0, bins - 1).astype(int)
                * bins
                + np.clip(cb * bins, 0, bins - 1).astype(int))
    vec = np.bincount(vec_flat.ravel(),
                      minlength=bins * bins).reshape(bins, bins)
    # Clipping indicators (bundle 15): share of sampled pixels
    # crushed to black / blown to white, per channel and any-
    # channel. Thresholds are the outer 1/255 step, so a merely
    # dark/bright pixel does not count as clipped.
    flat = small.reshape(-1, 3)
    total = max(1, flat.shape[0])
    def _pct(mask):
        return round(100.0 * float(np.count_nonzero(mask)) / total, 3)
    clipping = {
        "shadow_pct": _pct((flat <= 1.0 / 255.0).any(axis=1)),
        "highlight_pct": _pct((flat >= 254.0 / 255.0).any(axis=1)),
        "per_channel": [
            {"shadow_pct": _pct(flat[:, ch] <= 1.0 / 255.0),
             "highlight_pct": _pct(flat[:, ch] >= 254.0 / 255.0)}
            for ch in range(3)],
        "sampled_pixels": int(total),
    }
    # Gamut warning (bundle 18): in an sRGB pipeline nothing is
    # literally out of gamut after decode -- the visible damage
    # is a saturated colour pushed onto the gamut EDGE, where
    # one channel rails while the others do not and hue shifts.
    # A pixel counts when its channel spread is wide (>= 0.5)
    # AND a channel sits on a rail (outer 1/255 step, same as
    # clipping). Plain white/black/grey never counts.
    spread = flat.max(axis=1) - flat.min(axis=1)
    railed = (flat >= 254.0 / 255.0) | (flat <= 1.0 / 255.0)
    edge = (spread >= 0.5) & railed.any(axis=1)
    edge_img = edge.reshape(small.shape[:2])
    col_idx = (np.arange(small.shape[1]) * cols
               // max(small.shape[1], 1))
    density_cols = np.bincount(
        np.broadcast_to(col_idx, small.shape[:2]).ravel(),
        weights=edge_img.ravel().astype(np.float64),
        minlength=cols)
    gamut = {
        "edge_pct": _pct(edge),
        "per_channel_pct": [
            _pct((spread >= 0.5) & railed[:, ch])
            for ch in range(3)],
        # Per-column count of gamut-edge pixels, aligned with
        # the waveform scope's columns.
        "density": [int(c) for c in density_cols],
        "column_height": int(small.shape[0]),
        "definition": ("saturated pixels (channel spread "
                       ">= 0.5) with a channel on the rail — "
                       "the sRGB gamut edge, where hue shifts"),
    }
    return {"histogram": hist, "waveform": waveform,
            "parade": parade, "vectorscope": vec.tolist(),
            "bins": bins, "clipping": clipping, "gamut": gamut}


# --- stack presets + job-folder persistence ---------------------------

BUILTIN_STACK_PRESETS = {
    "Clean Anime": [
        {"effect_id": "clean.denoise",
         "params": {"method": "despeckle", "strength": 0.5}},
        {"effect_id": "clean.edge_clean",
         "params": {"erode": 1, "feather": 1,
                    "decontaminate": 0.6}},
        {"effect_id": "colour.lift_gamma_gain",
         "params": {"gain_r": 1.05, "gain_g": 1.02, "gain_b": 1.08}},
        {"effect_id": "fx.bloom",
         "params": {"threshold": 0.7, "strength": 0.4}},
    ],
    "Window Light": [
        {"effect_id": "fx.halation", "params": {"strength": 0.5}},
        {"effect_id": "fx.bloom",
         "params": {"threshold": 0.55, "strength": 0.7}},
        {"effect_id": "colour.qualifier",
         "params": {"hue_center": 35, "hue_width": 70,
                    "saturation": 1.3, "brightness": 0.05}},
    ],
    "Night Grade": [
        {"effect_id": "colour.lift_gamma_gain",
         "params": {"lift_b": 0.06, "gain_r": 0.9, "gain_b": 1.1}},
        {"effect_id": "colour.hue_vs",
         "params": {"sat_points": [[0, 0.7], [120, 0.8],
                                   [240, 1.3]]}},
        {"effect_id": "clean.deband", "params": {"strength": 0.5}},
    ],
    # Starter looks (bundle 9): categorised compound stacks.
    "Anime Clean": [
        {"effect_id": "clean.denoise",
         "params": {"method": "despeckle", "strength": 0.4}},
        {"effect_id": "colour.balance",
         "params": {"saturation": 1.15, "vibrance": 0.2}},
        {"effect_id": "colour.curves",
         "params": {"master": [[0, 0.02], [0.5, 0.52],
                               [1, 0.98]]}},
        {"effect_id": "fx.detail", "params": {"sharpen": 0.35}},
    ],
    "Neon Night": [
        {"effect_id": "colour.lift_gamma_gain",
         "params": {"lift_b": 0.08, "lift_r": 0.02,
                    "gain_r": 0.92, "gain_b": 1.18}},
        {"effect_id": "colour.qualifier",
         "params": {"hue_center": 300, "hue_width": 90,
                    "saturation": 1.6, "brightness": 0.04}},
        {"effect_id": "colour.qualifier",
         "params": {"hue_center": 190, "hue_width": 80,
                    "saturation": 1.5, "brightness": 0.03}},
        {"effect_id": "fx.bloom",
         "params": {"threshold": 0.45, "strength": 0.85,
                    "tint": "#ff66cc"}},
        {"effect_id": "clean.deband", "params": {"strength": 0.6}},
    ],
    "Sunset Film": [
        {"effect_id": "colour.balance",
         "params": {"temperature": 0.45, "saturation": 1.2}},
        {"effect_id": "colour.split_toning",
         "params": {"shadow_strength": 0.35,
                    "highlight_strength": 0.55,
                    "shadow_color": "#33477d",
                    "highlight_color": "#ffb347"}},
        {"effect_id": "colour.look",
         "params": {"sepia": 0.18, "teal_orange": 0.25}},
        {"effect_id": "fx.halation", "params": {"strength": 0.45}},
        {"effect_id": "fx.grain", "params": {"amount": 0.18}},
    ],
    "Horror": [
        {"effect_id": "colour.exposure",
         "params": {"exposure": 0.82, "contrast": 1.3}},
        {"effect_id": "colour.balance",
         "params": {"temperature": -0.35, "tint": 0.25,
                    "saturation": 0.55}},
        {"effect_id": "colour.tone",
         "params": {"shadows_lift": -0.35, "blacks": -0.3,
                    "highlights": -0.2}},
        {"effect_id": "fx.vignette",
         "params": {"strength": 0.75, "size": 0.55}},
        {"effect_id": "fx.grain", "params": {"amount": 0.3}},
    ],
    "Mono Ink": [
        {"effect_id": "colour.channels",
         "params": {"mode": "grayscale", "amount": 1.0}},
        {"effect_id": "colour.curves",
         "params": {"master": [[0, 0.0], [0.35, 0.28],
                               [0.7, 0.78], [1, 1.0]]}},
        {"effect_id": "fx.detail",
         "params": {"sharpen": 0.5, "clarity": 0.35}},
        {"effect_id": "fx.grain",
         "params": {"amount": 0.22, "mono": True}},
    ],
    "Pastel Dream": [
        {"effect_id": "colour.lift_gamma_gain",
         "params": {"lift_r": 0.05, "lift_g": 0.04,
                    "lift_b": 0.07, "gamma_r": 1.08,
                    "gamma_g": 1.08, "gamma_b": 1.08}},
        {"effect_id": "colour.balance",
         "params": {"saturation": 0.85, "vibrance": 0.3}},
        {"effect_id": "fx.diffusion", "params": {"strength": 0.4}},
        {"effect_id": "fx.bloom",
         "params": {"threshold": 0.6, "strength": 0.45}},
    ],
    "Golden Hour": [
        {"effect_id": "colour.balance",
         "params": {"temperature": 0.6, "saturation": 1.25,
                    "vibrance": 0.25}},
        {"effect_id": "colour.qualifier",
         "params": {"hue_center": 40, "hue_width": 80,
                    "saturation": 1.45, "brightness": 0.06}},
        {"effect_id": "fx.halation", "params": {"strength": 0.55}},
        {"effect_id": "fx.bloom",
         "params": {"threshold": 0.55, "strength": 0.5,
                    "tint": "#ffcc88"}},
    ],
    "Teal Blockbuster": [
        {"effect_id": "colour.look",
         "params": {"teal_orange": 0.65,
                    "bleach_bypass": 0.15}},
        {"effect_id": "colour.exposure",
         "params": {"contrast": 1.22}},
        {"effect_id": "colour.split_toning",
         "params": {"shadow_strength": 0.5,
                    "highlight_strength": 0.3,
                    "shadow_color": "#0f4c5c",
                    "highlight_color": "#f4a261"}},
        {"effect_id": "fx.vignette", "params": {"strength": 0.4}},
    ],
}

# Starter-look categories for the Looks browser chips. User
# presets have no entry and stay under "Stack presets".
BUILTIN_STACK_PRESET_CATEGORIES = {
    "Clean Anime": "Clean", "Anime Clean": "Clean",
    "Window Light": "Film", "Sunset Film": "Film",
    "Golden Hour": "Film", "Teal Blockbuster": "Film",
    "Night Grade": "Night", "Neon Night": "Night",
    "Horror": "Genre", "Pastel Dream": "Genre",
    "Mono Ink": "Mono",
}


def _stacks_path(user_dir):
    return os.path.join(user_dir, "effect_stacks.json")


def _read_preset_file(user_dir):
    path = _stacks_path(user_dir)
    if os.path.isfile(path):
        try:
            with open(path) as fh:
                data = json.load(fh)
            if isinstance(data, dict) and isinstance(
                    data.get("presets"), dict):
                return data
        except (OSError, ValueError):
            pass
    return {"presets": {}}


def _write_preset_file(user_dir, data):
    os.makedirs(user_dir, exist_ok=True)
    path = _stacks_path(user_dir)
    tmp = path + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(data, fh, indent=1)
    os.replace(tmp, path)


def load_stack_presets(user_dir):
    presets = {k: validate_stack(v)
               for k, v in BUILTIN_STACK_PRESETS.items()}
    for name, stack in _read_preset_file(user_dir)[
            "presets"].items():
        try:
            presets[name] = validate_stack(stack)
        except ValueError:
            continue  # one corrupt saved preset must not hide rest
    return presets


def load_stack_preset_colour_mgmt(user_dir):
    """{preset name: colour_mgmt} for saved presets that carry
    a non-default Input/Output declaration (built-ins and
    legacy list presets are sRGB identity)."""
    out = {}
    for name, stack in _read_preset_file(user_dir)[
            "presets"].items():
        try:
            mgmt = stack_colour_mgmt(stack)
        except ValueError:
            continue
        if mgmt != DEFAULT_COLOUR_MGMT:
            out[name] = mgmt
    return out


def save_stack_preset(user_dir, name, stack, colour_mgmt=None):
    if not name or not isinstance(name, str):
        raise ValueError("stack preset needs a name")
    mgmt = stack_colour_mgmt(stack, colour_mgmt)
    stack = validate_stack(stack)
    data = _read_preset_file(user_dir)
    # Document form only when colour management is non-default,
    # so existing preset files/tools see the same list shape.
    data["presets"][name] = (
        stack if mgmt == DEFAULT_COLOUR_MGMT else
        {"layers": stack, "colour_mgmt": mgmt})
    _write_preset_file(user_dir, data)
    return {"name": name, "stack": stack, "colour_mgmt": mgmt}


def delete_stack_preset(user_dir, name):
    """Delete a saved preset. Built-ins cannot be deleted."""
    if name in BUILTIN_STACK_PRESETS:
        raise ValueError(f"built-in preset {name!r} cannot be "
                         "deleted")
    data = _read_preset_file(user_dir)
    if name not in data["presets"]:
        raise ValueError(f"no saved stack preset {name!r}")
    del data["presets"][name]
    _write_preset_file(user_dir, data)
    return {"name": name, "deleted": True}


def stack_document(stack, name=None, colour_mgmt=None):
    """Serialisable schema-2 stack document."""
    return {"kind": "amvfx-effects-stack", "schema": SCHEMA,
            "name": name, "layers": validate_stack(stack),
            "colour_mgmt": stack_colour_mgmt(stack,
                                             colour_mgmt)}


def save_stack_to_job(job_dir, stack, name=None,
                      colour_mgmt=None):
    """Persist the stack as effects_stack.json in the job folder
    (atomic write; the job folder must already exist)."""
    if not isinstance(job_dir, (str, os.PathLike)) \
            or not os.path.isdir(job_dir):
        raise ValueError(f"job folder does not exist: {job_dir!r}")
    document = stack_document(stack, name=name,
                              colour_mgmt=colour_mgmt)
    path = os.path.join(os.fspath(job_dir), "effects_stack.json")
    tmp = path + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(document, fh, indent=1)
    os.replace(tmp, path)
    return {"path": path, "stack": document["layers"],
            "colour_mgmt": document["colour_mgmt"],
            "name": name}


def load_stack_from_job(job_dir):
    """Load effects_stack.json from a job folder (v1 documents
    with a bare stack list migrate through validate_stack)."""
    if not isinstance(job_dir, (str, os.PathLike)):
        raise ValueError(f"job_dir must be a path, got {job_dir!r}")
    path = os.path.join(os.fspath(job_dir), "effects_stack.json")
    if not os.path.isfile(path):
        raise ValueError(f"no effects_stack.json in {job_dir}")
    with open(path) as fh:
        document = json.load(fh)
    if isinstance(document, dict) and document.get("kind") not in (
            None, "amvfx-effects-stack"):
        raise ValueError(
            f"{path} is not an effects stack document")
    return {"path": path, "name": document.get("name")
            if isinstance(document, dict) else None,
            "colour_mgmt": stack_colour_mgmt(document),
            "stack": validate_stack(document)}


def new_uid():
    return "fx-" + uuid.uuid4().hex[:8]


# --- full-job render / export (v0.262.0) ---------------------------
# The Color Correction tab could preview one frame and save the
# stack, but never render it: the grade existed only as a preview
# PNG. render_stack_job applies the stack to every frame of a job
# (pass-aware, same apply_stack the preview uses) and exports via
# the Output Module rules -- exclusive sequence OR video, container/
# codec matrix validated before any frame renders, single-frame
# jobs forced to sequence, atomic publish so a cancel/failure
# leaves the previous colour render byte-identical.

_COLOR_VIDEO_EXTS = (".mp4", ".mov", ".mkv", ".webm")
_COLOR_SEQ_EXTS = (".png", ".jpg", ".jpeg", ".tif", ".tiff")
_COLOR_PASSES = ("alpha", "depth", "normal", "specular", "ao",
                 "roughness", "metallic", "basecolor")
COLOR_SOURCE_PASSES = ("source", "relit", "basecolor")


def render_stack_job(job_dir, stack, out_dir=None,
                     output_mode="sequence", image_format="png",
                     video_container="mp4", video_codec="h264",
                     video_crf=18, export_fps=0, source_pass="source",
                     progress=None, cancel_event=None,
                     frame_range=None, colour_mgmt=None):
    """Render a colour stack over every frame of a job folder.

    Writes <out>/color/frame_%04d.<ext> (sequence) or
    <out>/color.<container> (video) exclusively, plus
    effects_stack.json + color_render.json in the job folder so
    the grade is reproducible. Returns the render record."""
    import shutil
    import tempfile

    from . import io_utils, output_module
    if not isinstance(job_dir, (str, os.PathLike)) or \
            not os.path.isdir(job_dir):
        raise ValueError(f"job folder does not exist: {job_dir!r}")
    job_dir = os.fspath(job_dir)
    mgmt = stack_colour_mgmt(stack, colour_mgmt)
    stack = validate_stack(stack)
    if mgmt == DEFAULT_COLOUR_MGMT and not any(
            layer["enabled"] and layer["opacity"] > 0
            for layer in stack):
        raise ValueError(
            "the layer chain has no enabled layer -- add a tool "
            "or look (or un-bypass a layer) before rendering")
    source_pass = str(source_pass or "source").lower()
    if source_pass not in COLOR_SOURCE_PASSES:
        raise ValueError(
            f"source_pass must be one of {COLOR_SOURCE_PASSES}, "
            f"got {source_pass!r}")
    image_format = str(image_format or "png").lower()
    if image_format not in output_module.IMAGE_SPECS:
        raise ValueError(
            f"image_format must be one of "
            f"{tuple(output_module.IMAGE_SPECS)}, got {image_format!r}")
    video_container, video_codec = output_module.validate_video_combo(
        video_container, video_codec)
    if isinstance(video_crf, bool) or not isinstance(video_crf, int) \
            or not 0 <= video_crf <= 51:
        raise ValueError(
            f"video_crf must be an integer in [0, 51], "
            f"got {video_crf!r}")
    mode = str(output_mode or "sequence").lower()
    if mode not in ("sequence", "video"):
        raise ValueError(
            f"color output_mode must be 'sequence' or 'video', "
            f"got {output_mode!r}")
    count = relight.pass_frame_count(job_dir, source_pass)
    if not count and relight.read_pass_frame(
            job_dir, source_pass, 0) is None:
        raise RuntimeError(
            f"no {source_pass} frames in {job_dir} -- generate "
            "passes first, then render the colour stack")
    # A work-area relight's frames are job frames offset..end
    # (relight_settings.json frame_range), stored from slot 0.
    # Grading that pass must speak job frames: the work area is
    # validated against the JOB, colour names/animation/audio
    # keep original numbers, and the grade passes advance to
    # the same job frame. Counting relit slots from 0 made a
    # frames-49-60 work area error ("only 12 frames") or slice
    # the wrong frames with misaligned passes (v0.290.0).
    source_offset = 0
    if source_pass == "relit":
        try:
            with open(os.path.join(
                    job_dir, "relight_settings.json")) as fh:
                _rec = json.load(fh)
            _fr = _rec.get("frame_range") \
                if isinstance(_rec, dict) else None
            _start = _fr.get("start") \
                if isinstance(_fr, dict) else None
            if isinstance(_start, int) and \
                    not isinstance(_start, bool) and _start > 0:
                source_offset = _start
        except (OSError, ValueError):
            pass  # legacy/manual relit: slots are job frames
    job_count = (relight.pass_frame_count(job_dir, "source")
                 or (count + source_offset if count else 0))
    # Work area (bundle 24): same contract as relight_job --
    # original indices in sequence names, animation/power
    # windows still keyed to the original frame index.
    range_start, range_end, warnings = \
        relight.clean_frame_range(frame_range, job_count or None)
    if range_end is None and job_count:
        range_end = job_count - 1
    # Intersect with the frames the source pass actually has.
    eff_start = max(range_start, source_offset)
    eff_end = range_end
    if count:
        eff_end = min(
            eff_end if eff_end is not None else source_offset + count - 1,
            source_offset + count - 1)
    if count and eff_start > eff_end:
        raise ValueError(
            f"work area frames {range_start + 1}-"
            f"{(range_end + 1) if range_end is not None else 'end'} "
            f"do not overlap the {source_pass} frames "
            f"{source_offset + 1}-{source_offset + count} in "
            f"{job_dir} -- move the work area onto the "
            f"{source_pass} render, or re-render it over the "
            "work area first")
    if source_offset and (eff_start != range_start or
                          (range_end is not None and
                           eff_end != range_end)):
        warnings.append(
            f"{source_pass} render covers job frames "
            f"{source_offset + 1}-{source_offset + count}; "
            f"grading the overlap, frames {eff_start + 1}-"
            f"{eff_end + 1}")
    range_start, range_end = eff_start, eff_end
    range_total = (range_end - range_start + 1
                   if range_end is not None else None)
    if frame_range is not None:
        warnings.append(
            f"work area: rendering frames {range_start + 1}"
            + (f"-{range_end + 1}" if range_end is not None
               else "-end")
            + (f" of {job_count}" if job_count else "")
            + " (sequence names keep original frame numbers)")
    if mode == "video" and (count == 1 or range_total == 1):
        mode = "sequence"
        warnings.append("single-frame " +
                        ("work area" if range_total == 1
                         and count != 1 else "job") +
                        ": video output forced to "
                        "image sequence")
    if mode == "sequence" and image_format == "jpeg":
        warnings.append(
            "JPEG sequence is lossy 8-bit with no alpha: fine for "
            "previews, use PNG or 16-bit TIFF for compositing")
    fps = float(export_fps) if export_fps else relight.job_fps(job_dir)
    if not 0 < fps <= 240:
        raise ValueError("export_fps must be in (0, 240]")
    out_dir = os.fspath(out_dir) if out_dir else job_dir
    os.makedirs(out_dir, exist_ok=True)
    color_dir = os.path.join(out_dir, "color")
    video_path = os.path.join(out_dir, f"color.{video_container}")
    seq_ext = output_module.IMAGE_SPECS[image_format]["ext"]
    tmp_dir = tempfile.mkdtemp(prefix=".color_tmp_", dir=out_dir)
    holders = {}
    for name in _COLOR_PASSES:
        if relight.pass_frame_count(job_dir, name):
            holders[name] = relight._HoldLast(job_dir, name)
    for holder in holders.values():
        for _ in range(source_offset):
            holder.frame()
    notes_all, done, last_src = [], 0, None
    last_index = None
    published_names = []
    try:
        for _slot, src, src_path in \
                relight.iter_pass_frames_indexed(
                    job_dir, source_pass):
            i = source_offset + _slot  # job frame number
            if range_end is not None and i > range_end:
                break
            if i < range_start:
                if src is not None:
                    last_src = src
                for holder in holders.values():
                    holder.frame()
                continue
            if cancel_event is not None and cancel_event.is_set():
                from .pipeline import CancelledError
                raise CancelledError(
                    f"color render cancelled at frame {i + 1}")
            if src is None:
                if last_src is None:
                    raise RuntimeError(
                        f"{source_pass} frame {i} is unreadable/"
                        f"corrupt ({src_path}) and no earlier frame "
                        "can be held -- re-generate or remove that "
                        "file, then render again")
                warnings.append(
                    f"{source_pass} frame {i} unreadable "
                    f"({os.path.basename(src_path or '')}): "
                    "previous frame held so passes stay aligned")
                src = last_src
            else:
                last_src = src
            passes = {}
            for name, holder in holders.items():
                arr = holder.frame()
                if arr is None:
                    continue
                if arr.shape[:2] != src.shape[:2]:
                    import cv2
                    arr = cv2.resize(arr, (src.shape[1],
                                           src.shape[0]))
                if name == "depth":
                    # Depth-aware tools assume internal 1=near;
                    # a near-black export must flip back here or
                    # fog/DOF land inverted vs Relight/Stage/
                    # Timeline on the same job.
                    arr = relight.internal_depth_frame(job_dir, arr)
                passes[name] = arr[:, :, 0] if (
                    arr.ndim == 3 and name not in
                    ("normal", "basecolor")) else arr
            out, notes = apply_stack(src, stack, passes=passes,
                                     colour_mgmt=mgmt,
                                     frame_index=i)
            for note in notes:
                if note not in notes_all:
                    notes_all.append(note)
            if mode == "video":
                # Temp frames renumber from 0 so ffmpeg reads
                # the work area as a complete sequence.
                io_utils.save_image(
                    os.path.join(tmp_dir,
                                 f"frame_{done:04d}.png"),
                    out, "png")
            else:
                fn = f"frame_{i:04d}{seq_ext}"
                io_utils.save_image(
                    os.path.join(tmp_dir, fn),
                    out, fmt=image_format)
                published_names.append(fn)
            done += 1
            last_index = i
            if progress:
                total_frames = range_total or done
                progress(
                    f"Grading frame {done}/{total_frames}"
                    + (f" (job frame {i + 1})"
                       if frame_range is not None else ""),
                    done / total_frames if total_frames
                    else None)
        if not done:
            raise RuntimeError(
                f"no readable {source_pass} frames in {job_dir}")
        if count and frame_range is None and \
                done != min(count, range_total or count):
            warnings.append(
                f"{source_pass} frame count mismatch: header/"
                f"manifest said {count} frame(s) but {done} were "
                "decoded and rendered")
        if mode == "video":
            tmp_video = os.path.join(
                tmp_dir, f"color.{video_container}")
            if not io_utils.encode_video(
                    tmp_dir, tmp_video, fps,
                    container=video_container, codec=video_codec,
                    crf=video_crf):
                raise RuntimeError(
                    "color video encode failed: "
                    f"{io_utils.last_encode_error()} -- the "
                    "previous render was left untouched; retry "
                    "as sequence")
            os.replace(tmp_video, video_path)
            for ext in _COLOR_VIDEO_EXTS:
                other = os.path.join(out_dir, "color" + ext)
                if other != video_path and os.path.isfile(other):
                    os.remove(other)
            if os.path.isdir(color_dir):
                for fn in os.listdir(color_dir):
                    if fn.startswith("frame_") and \
                            fn.lower().endswith(_COLOR_SEQ_EXTS):
                        os.remove(os.path.join(color_dir, fn))
            note = io_utils.last_encode_note()
            if note and note not in warnings:
                warnings.append(note)
        else:
            os.makedirs(color_dir, exist_ok=True)
            published = set()
            for fn in published_names:
                os.replace(os.path.join(tmp_dir, fn),
                           os.path.join(color_dir, fn))
                published.add(fn)
            for fn in os.listdir(color_dir):
                if fn.startswith("frame_") and \
                        fn.lower().endswith(_COLOR_SEQ_EXTS) and \
                        fn not in published:
                    os.remove(os.path.join(color_dir, fn))
            for ext in _COLOR_VIDEO_EXTS:
                stale = os.path.join(out_dir, "color" + ext)
                if os.path.isfile(stale):
                    os.remove(stale)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
    # Audio passthrough (bundle 18): video renders carry the
    # job source movie's audio; sequences are silent. Named in
    # the record + warnings either way.
    if mode == "video":
        from . import audio as _audio
        audio_record = _audio.carry_job_audio(
            video_path, job_dir,
            duration=done / fps if fps else None,
            start=range_start / fps if fps else 0.0)
    else:
        audio_record = {"ok": False, "mode": "none",
                        "note": "image sequence export — no "
                                "audio track; render Video to "
                                "carry the source audio"}
    if mode == "video":
        warnings.append("audio: " + audio_record["note"])
    saved = save_stack_to_job(job_dir, stack, colour_mgmt=mgmt)
    record = {"frames": done, "fps": fps, "output_mode": mode,
              "frame_range": (
                  {"start": range_start, "end": last_index}
                  if frame_range is not None else None),
              "audio": audio_record,
              "image_format": image_format,
              "video_container": video_container,
              "video_codec": video_codec, "video_crf": video_crf,
              "source_pass": source_pass,
              "source_offset": source_offset,
              "layers": len(stack),
              "colour_mgmt": mgmt,
              "stack": stack, "notes": notes_all,
              "warnings": warnings,
              "color_dir": color_dir if mode == "sequence" else None,
              "first_frame": (os.path.join(
                                  color_dir, published_names[0])
                              if mode == "sequence"
                              and published_names else None),
              "color_video": video_path if mode == "video" else None,
              "stack_path": saved["path"]}
    record_path = os.path.join(job_dir, "color_render.json")
    tmp = record_path + ".tmp"
    with open(tmp, "w") as fh:
        json.dump({k: v for k, v in record.items()}, fh, indent=1)
    os.replace(tmp, record_path)
    record["record_path"] = record_path
    return record
