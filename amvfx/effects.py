"""Effects & Colour section (John 2026-12-20): the 153 tools
(45 pass + 63 relight + 45 stage, plus the 64th relight slider)
reorganised into one DaVinci-style colour + AE-style effects
stack, shared by Generate Passes, Anime Relight and Stage &
Looks. Registry is generated from the existing sources of truth
(pass_tools.OPS/PARAM_SPECS, relight settings/ranges,
character_stage options) so no legacy id is orphaned; stacks
compile back to the flat dicts the engines already consume.
New nodes: lift/gamma/gain wheels, curves, hue-vs-sat/lum,
qualifier, bloom, drop shadow, cleaning (deband/despeckle/
edge clean). Scopes: histogram, waveform, parade, vectorscope.
"""
import json
import math
import os

import numpy as np

from . import character_stage, pass_tools, relight

CATEGORIES = ["Colour", "Blur/Sharpen", "Glow/Bloom", "Shadow",
              "Cleaning", "Distortion", "Stylize"]

# Category mapping from the 2026-12-20 audit (153/153 + 64th).
_PASS_CAT = {}
for _c, _names in {
    "Colour": "invert levels gamma clahe equalize normalize "
              "grayscale sepia hue_shift saturation brightness "
              "contrast temperature swap_red_blue isolate_red "
              "isolate_green isolate_blue",
    "Blur/Sharpen": "blur sharpen",
    "Cleaning": "denoise dilate erode open close median bilateral "
                "alpha_from_luma",
    "Distortion": "flip_horizontal flip_vertical rotate_90 "
                  "rotate_180 rotate_270 transpose crop_center "
                  "pad_border resize_half resize_double",
    "Stylize": "edge_detect emboss threshold posterize vignette "
               "grain pixelate solarize",
}.items():
    for _n in _names.split():
        _PASS_CAT[_n] = _c

_RELIGHT_CAT = {}
for _c, _names in {
    "Colour": "saturation vibrance temperature tint highlights "
              "shadows_lift whites blacks gamma lift gain hue_shift "
              "split_shadow_strength split_highlight_strength "
              "duotone_strength sepia bleach_bypass teal_orange "
              "cross_process exposure ambient_intensity "
              "ambient_color fill_color rim_color back_color "
              "diffuse_mix",
    "Blur/Sharpen": "sharpen blur_amount depth_blur focal_depth "
                    "clarity",
    "Glow/Bloom": "halation diffusion light_wrap edge_glow "
                  "glow_threshold rim_strength rim_power",
    "Shadow": "ao_strength fog_strength fog_color",
    "Cleaning": "cel_softness normal_strength roughness_scale "
                "metallic_scale depth_strength depth_black "
                "depth_white depth_gamma lineart_preserve dehaze",
    "Distortion": "fill_intensity rim_intensity back_intensity "
                  "key_distance key_radius key_wrap",
    "Stylize": "vignette_strength vignette_size "
               "vignette_protect_subject grain_amount "
               "chromatic_aberration outline_strength posterize_mix",
}.items():
    for _n in _names.split():
        _RELIGHT_CAT[_n] = _c

_STAGE_CAT = {}
for _c, _names in {
    "Colour": "color_match temperature_match brightness_match "
              "contrast_match saturation_match backdrop_dim "
              "backdrop_saturation character_saturation "
              "character_brightness character_contrast "
              "character_temperature blend_screen blend_multiply "
              "blend_overlay opacity",
    "Blur/Sharpen": "depth_blur backdrop_blur character_sharpen "
                    "character_blur reflection_blur",
    "Glow/Bloom": "glow_strength rim_width rim_color_mix light_wrap",
    "Shadow": "shadow_offset_x shadow_offset_y shadow_blur_extra "
              "shadow_color_mix contact_radius ambient_occlusion "
              "ground_darkening fog_strength reflection_opacity "
              "reflection_offset",
    "Cleaning": "feather erode_alpha dilate_alpha",
    "Distortion": "scale_x scale_y rotation_deg flip_horizontal",
    "Stylize": "outline_width outline_strength grain_match vignette",
}.items():
    for _n in _names.split():
        _STAGE_CAT[_n] = _c

# Pass requirements (pass-aware badges / honest degradation).
_PASS_NEEDS = {
    "relight.depth_blur": ["depth"], "relight.focal_depth": ["depth"],
    "relight.light_wrap": ["alpha"], "relight.edge_glow": ["alpha"],
    "relight.outline_strength": ["alpha", "depth", "normal"],
    "relight.halation": ["specular"], "relight.dehaze": ["depth"],
    "relight.fog_strength": ["depth"],
    "relight.ao_strength": ["ao"],
    "relight.normal_strength": ["normal"],
    "relight.roughness_scale": ["roughness"],
    "relight.metallic_scale": ["metallic"],
    "relight.diffuse_mix": ["basecolor"],
    "fx.bloom": ["specular"], "fx.drop_shadow": ["alpha"],
    "clean.edge_clean": ["alpha"],
    "stage.depth_blur": ["depth"], "stage.light_wrap": ["alpha"],
}

_NEW_EFFECTS = [
    # id, label, category, params {name: (min, max, default)}
    ("colour.lift_gamma_gain", "Lift / Gamma / Gain wheels",
     "Colour", {"lift_r": (-0.5, 0.5, 0), "lift_g": (-0.5, 0.5, 0),
                "lift_b": (-0.5, 0.5, 0), "gamma_r": (0.2, 3, 1),
                "gamma_g": (0.2, 3, 1), "gamma_b": (0.2, 3, 1),
                "gain_r": (0, 3, 1), "gain_g": (0, 3, 1),
                "gain_b": (0, 3, 1)}),
    ("colour.curves", "Curves (master + RGB)", "Colour",
     {"master": (0, 1, None), "red": (0, 1, None),
      "green": (0, 1, None), "blue": (0, 1, None)}),
    ("colour.hue_vs_sat", "Hue vs Saturation", "Colour",
     {"points": (0, 1, None)}),
    ("colour.hue_vs_lum", "Hue vs Luminance", "Colour",
     {"points": (0, 1, None)}),
    ("colour.qualifier", "Qualifier (hue range grade)", "Colour",
     {"hue_center": (0, 360, 0), "hue_width": (5, 180, 60),
      "saturation": (0, 3, 1), "brightness": (-1, 1, 0),
      "softness": (0, 1, 0.5)}),
    ("fx.bloom", "Bloom", "Glow/Bloom",
     {"threshold": (0, 1, 0.6), "radius": (1, 64, 16),
      "strength": (0, 2, 0.6)}),
    ("fx.drop_shadow", "Drop shadow", "Shadow",
     {"offset_x": (-128, 128, 12), "offset_y": (-128, 128, 16),
      "blur": (0, 64, 12), "opacity": (0, 1, 0.55)}),
    ("clean.deband", "Deband", "Cleaning",
     {"strength": (0, 1, 0.5), "grain": (0, 1, 0.3)}),
    ("clean.despeckle", "Despeckle", "Cleaning",
     {"strength": (0, 1, 0.7)}),
    ("clean.edge_clean", "Edge clean (matte)", "Cleaning",
     {"erode": (0, 8, 1), "feather": (0, 8, 1),
      "decontaminate": (0, 1, 0.6)}),
]


def _label(legacy):
    return legacy.replace("_", " ").title()


def registry():
    """All effect descriptors, generated from sources of truth."""
    out = []
    for name, (label, _fn) in pass_tools.OPS.items():
        spec = pass_tools.PARAM_SPECS.get(name, {})
        out.append({
            "id": f"pass.{name}", "legacy_id": name, "source": "pass",
            "label": label, "category": _PASS_CAT.get(name, "Stylize"),
            "params": {k: {"min": v[0], "max": v[1],
                           "integer": bool(v[2])}
                       for k, v in spec.items()},
            "needs": _PASS_NEEDS.get(f"pass.{name}", []),
            "ui_element_id": "gen-pass-tool"})
    defaults = relight.RelightSettings()
    for name, cat in _RELIGHT_CAT.items():
        lo_hi = relight._SETTING_RANGES.get(name)
        default = getattr(defaults, name, None)
        params = {}
        if isinstance(default, str):  # colour
            params = {"value": {"type": "color", "default": default}}
        elif lo_hi:
            params = {"value": {"min": lo_hi[0], "max": lo_hi[1],
                                "default": default}}
        else:
            params = {"value": {"min": 0, "max": 4,
                                "default": default}}
        out.append({
            "id": f"relight.{name}", "legacy_id": name,
            "source": "relight", "label": _label(name),
            "category": cat, "params": params,
            "needs": _PASS_NEEDS.get(f"relight.{name}", []),
            "ui_element_id": f"rel-x-{name}"})
    for name, cat in _STAGE_CAT.items():
        lo, hi = character_stage.STAGE_OPTION_RANGES[name]
        out.append({
            "id": f"stage.{name}", "legacy_id": name,
            "source": "stage", "label": _label(name),
            "category": cat,
            "params": {"value": {"min": lo, "max": hi,
                                 "default": character_stage
                                 .STAGE_OPTION_DEFAULTS[name]}},
            "needs": _PASS_NEEDS.get(f"stage.{name}", []),
            "ui_element_id": f"stage-x-{name}"})
    for eid, label, cat, params in _NEW_EFFECTS:
        out.append({
            "id": eid, "legacy_id": eid.split(".", 1)[1],
            "source": eid.split(".", 1)[0], "label": label,
            "category": cat,
            "params": {k: {"min": v[0], "max": v[1],
                           "default": v[2]}
                       for k, v in params.items()},
            "needs": _PASS_NEEDS.get(eid, []),
            "ui_element_id": None})
    return out


def registry_by_id():
    return {e["id"]: e for e in registry()}


def validate_stack(stack):
    """Cleaned stack list or ValueError. Entry: {effect_id,
    enabled, mix 0..1, params, target?}. Unknown ids refused."""
    if stack is None:
        return []
    if isinstance(stack, dict):
        stack = stack.get("stack", [])
    if not isinstance(stack, list):
        raise ValueError("effects stack must be a list")
    known = registry_by_id()
    out = []
    for i, entry in enumerate(stack):
        if not isinstance(entry, dict):
            raise ValueError(f"stack entry {i} must be an object")
        eid = entry.get("effect_id") or entry.get("id")
        if eid not in known:
            raise ValueError(f"unknown effect {eid!r} in stack")
        mix = entry.get("mix", 1.0)
        if isinstance(mix, bool) or not isinstance(mix, (int, float)) \
                or not math.isfinite(mix):
            raise ValueError(f"stack entry {i} mix must be a number")
        params = entry.get("params") or {}
        if not isinstance(params, dict):
            raise ValueError(f"stack entry {i} params must be object")
        out.append({
            "uid": str(entry.get("uid") or f"fx{i}"),
            "effect_id": eid,
            "enabled": bool(entry.get("enabled", True)),
            "mix": max(0.0, min(1.0, float(mix))),
            "params": params,
            "target": entry.get("target"),
        })
    return out


def stack_move(stack, uid, direction):
    """Reorder helper (AE stack up/down). Returns new stack."""
    stack = validate_stack(stack)
    idx = next((i for i, e in enumerate(stack) if e["uid"] == uid),
               None)
    if idx is None:
        raise ValueError(f"no stack entry {uid!r}")
    j = idx + (1 if direction > 0 else -1)
    if 0 <= j < len(stack):
        stack[idx], stack[j] = stack[j], stack[idx]
    return stack


def compile_stack(stack):
    """Compile to the flat dicts engines consume. Duplicate
    relight/stage effects: last wins + note (flat dicts cannot
    stack). Pass effects stay an ordered op chain."""
    stack = validate_stack(stack)
    relight_dict, stage_dict, pass_chain, notes = {}, {}, [], []
    for entry in stack:
        if not entry["enabled"] or entry["mix"] == 0:
            continue
        eid, params = entry["effect_id"], entry["params"]
        source, legacy = eid.split(".", 1)
        if source == "pass":
            pass_chain.append({"op": legacy, "params": params,
                               "mix": entry["mix"],
                               "target": entry["target"]})
        elif source == "relight":
            if legacy in relight_dict:
                notes.append(
                    f"{eid} appears twice; flat relight settings "
                    "keep the last value")
            relight_dict[legacy] = params.get("value", params)
        elif source == "stage":
            if legacy in stage_dict:
                notes.append(
                    f"{eid} appears twice; flat stage options "
                    "keep the last value")
            stage_dict[legacy] = params.get("value", params)
    return {"relight": relight_dict, "stage_options": stage_dict,
            "pass_chain": pass_chain, "notes": notes}


# --- new effect implementations -------------------------------------

def _rgb(img):
    a = np.asarray(img, np.float32)
    if a.ndim == 2:
        a = np.repeat(a[..., None], 3, axis=2)
    return np.clip(a[..., :3], 0, 1)


def _curve_lut(points):
    """points: [[x,y],...] 0..1 -> 256 LUT (linear interp)."""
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


def _hue_deg(img):
    import cv2
    hsv = cv2.cvtColor((img * 255).astype(np.uint8),
                       cv2.COLOR_RGB2HSV).astype(np.float32)
    return hsv, hsv[..., 0] * 2.0


def _hue_curve_weight(hue, points):
    """points [[hue_deg, value]...] -> per-pixel value, wrapped."""
    if not points:
        return np.ones_like(hue)
    pts = sorted((float(h) % 360, float(v)) for h, v in points)
    xs = [p[0] - 360 for p in pts] + [p[0] for p in pts] + \
        [p[0] + 360 for p in pts]
    ys = [p[1] for p in pts] * 3
    return np.interp(hue.ravel(), xs, ys).reshape(hue.shape) \
        .astype(np.float32)


def _blur(img, radius):
    import cv2
    k = max(1, int(radius)) * 2 + 1
    return cv2.GaussianBlur(img, (k, k), 0)


def apply_new_effect(img, effect_id, params, passes=None):
    """Apply one colour.*/fx.*/clean.* effect. Pass-aware where
    relevant (bloom uses specular pass, drop shadow/edge clean
    use alpha); missing passes degrade with a note."""
    passes = passes or {}
    notes = []
    p = params or {}
    out = _rgb(img)
    if effect_id == "colour.lift_gamma_gain":
        lift = np.array([p.get("lift_r", 0), p.get("lift_g", 0),
                         p.get("lift_b", 0)], np.float32)
        gamma = np.array([p.get("gamma_r", 1), p.get("gamma_g", 1),
                          p.get("gamma_b", 1)], np.float32)
        gain = np.array([p.get("gain_r", 1), p.get("gain_g", 1),
                         p.get("gain_b", 1)], np.float32)
        out = np.clip(out, 0, 1) ** (1.0 / np.maximum(gamma, 0.05))
        out = out * gain + lift * (1.0 - out)
    elif effect_id == "colour.curves":
        out = _apply_curve(out, _curve_lut(p.get("master")))
        for ch, key in enumerate(("red", "green", "blue")):
            if p.get(key):
                out[..., ch] = _apply_curve(
                    out[..., ch], _curve_lut(p[key]))
    elif effect_id in ("colour.hue_vs_sat", "colour.hue_vs_lum"):
        import cv2
        hsv, hue = _hue_deg(out)
        weight = _hue_curve_weight(hue, p.get("points"))
        if effect_id.endswith("sat"):
            hsv[..., 1] = np.clip(hsv[..., 1] * weight, 0, 255)
        else:
            hsv[..., 2] = np.clip(hsv[..., 2] * weight, 0, 255)
        out = cv2.cvtColor(hsv.astype(np.uint8),
                           cv2.COLOR_HSV2RGB).astype(np.float32) / 255
    elif effect_id == "colour.qualifier":
        import cv2
        hsv, hue = _hue_deg(out)
        centre = float(p.get("hue_center", 0)) % 360
        width = max(float(p.get("hue_width", 60)), 1.0)
        dist = np.abs((hue - centre + 180) % 360 - 180)
        soft = max(float(p.get("softness", 0.5)), 0.01)
        mask = np.clip(1.0 - (dist - width / 2) / (width * soft),
                       0, 1)
        graded = hsv.copy()
        graded[..., 1] = np.clip(
            graded[..., 1] * float(p.get("saturation", 1)), 0, 255)
        graded[..., 2] = np.clip(
            graded[..., 2] + float(p.get("brightness", 0)) * 255,
            0, 255)
        graded_rgb = cv2.cvtColor(
            graded.astype(np.uint8),
            cv2.COLOR_HSV2RGB).astype(np.float32) / 255
        out = out * (1 - mask[..., None]) + graded_rgb * mask[..., None]
    elif effect_id == "fx.bloom":
        lum = out @ np.array([0.2126, 0.7152, 0.0722], np.float32)
        spec = passes.get("specular")
        if spec is not None:
            lum = np.maximum(lum, np.asarray(spec, np.float32)
                             .reshape(lum.shape))
        else:
            notes.append("bloom: no specular pass, using luminance")
        mask = np.clip((lum - float(p.get("threshold", 0.6)))
                       / max(1 - float(p.get("threshold", 0.6)),
                             0.01), 0, 1)
        glow = _blur(out * mask[..., None],
                     float(p.get("radius", 16)))
        out = 1 - (1 - out) * (1 - np.clip(
            glow * float(p.get("strength", 0.6)), 0, 1))
    elif effect_id == "fx.drop_shadow":
        alpha = passes.get("alpha")
        if alpha is None:
            alpha = (out.mean(axis=2) > 0.05).astype(np.float32)
            notes.append("drop shadow: no alpha pass, "
                         "using luminance matte")
        shadow = character_stage._shift(
            np.asarray(alpha, np.float32),
            int(round(float(p.get("offset_y", 16)))),
            int(round(float(p.get("offset_x", 12)))))
        shadow = _blur(shadow, float(p.get("blur", 12)))
        shadow = np.clip(shadow * float(p.get("opacity", 0.55))
                         * (1 - np.asarray(alpha, np.float32)), 0, 1)
        out = out * (1 - shadow[..., None])
    elif effect_id == "clean.deband":
        smooth = _blur(out, 4)
        strength = float(p.get("strength", 0.5))
        out = out * (1 - strength) + smooth * strength
        grain = float(p.get("grain", 0.3))
        if grain:
            rng = np.random.default_rng(3)
            out = out + rng.normal(
                0, 0.012 * grain, out.shape[:2]).astype(
                    np.float32)[..., None]
    elif effect_id == "clean.despeckle":
        import cv2
        u8 = (out * 255).astype(np.uint8)
        med = cv2.medianBlur(u8, 3).astype(np.float32) / 255
        s = float(p.get("strength", 0.7))
        out = out * (1 - s) + med * s
    elif effect_id == "clean.edge_clean":
        alpha = passes.get("alpha")
        if alpha is None:
            notes.append("edge clean: no alpha pass, skipped")
            return np.clip(out, 0, 1), notes
        import cv2
        a = np.asarray(alpha, np.float32)
        erode = int(round(float(p.get("erode", 1))))
        if erode > 0:
            a = cv2.erode(a, np.ones((3, 3), np.uint8),
                          iterations=erode)
        feather = int(round(float(p.get("feather", 1))))
        if feather > 0:
            a = _blur(a, feather)
        # Decontaminate: pull edge pixels toward interior colour.
        interior = _blur(out, 6)
        edge = np.clip(a * (1 - a) * 4, 0, 1)
        decon = float(p.get("decontaminate", 0.6))
        out = out * (1 - edge[..., None] * decon) \
            + interior * edge[..., None] * decon
        out = out * a[..., None] + out * (1 - a[..., None]) * 0 \
            + (1 - a[..., None]) * out  # keep bg; alpha in passes
        passes["alpha_cleaned"] = a
    else:
        raise ValueError(f"unknown new effect {effect_id!r}")
    return np.clip(out, 0, 1).astype(np.float32), notes


def apply_stack(img, stack, passes=None, frame_index=0):
    """Apply an effects stack to an RGB frame in stack order.
    Pass-aware: passes dict may carry depth/alpha/normal/
    specular/ao/roughness/metallic/basecolor. Returns
    (image, notes). Bypassed entries and mix are honoured."""
    stack = validate_stack(stack)
    passes = dict(passes or {})
    out = _rgb(img)
    notes = []
    for entry in stack:
        if not entry["enabled"] or entry["mix"] == 0:
            continue
        eid, params = entry["effect_id"], entry["params"]
        before = out
        if eid.startswith("pass."):
            result = pass_tools.apply_op(
                out, eid.split(".", 1)[1], params)
            out = _rgb(result)
        elif eid.startswith("relight."):
            legacy = eid.split(".", 1)[1]
            settings = relight.RelightSettings.from_dict(
                {legacy: params.get("value", params)})
            components = {}
            for key in ("depth", "alpha", "normal", "ao",
                        "specular", "roughness", "metallic"):
                if passes.get(key) is not None:
                    components[key] = np.asarray(
                        passes[key], np.float32)
            if passes.get("basecolor") is not None:
                components["albedo"] = _rgb(passes["basecolor"])
            chain_notes = []
            out = relight.apply_post_chain(
                out, settings, frame_index=frame_index,
                notes=chain_notes, components=components)
            notes += chain_notes
        elif eid.startswith("stage."):
            notes.append(
                f"{eid} compiles to stage options; applied in "
                "Character Stage composite, not this preview")
            continue
        else:
            out, fx_notes = apply_new_effect(out, eid, params,
                                             passes)
            notes += fx_notes
        if entry["mix"] < 1.0:
            out = before * (1 - entry["mix"]) + out * entry["mix"]
        out = np.clip(out, 0, 1).astype(np.float32)
    return out, notes


# --- scopes -----------------------------------------------------------

def scopes(img, bins=64):
    """DaVinci-style scope data: RGB histogram, waveform (luma
    column density), parade (per-channel), vectorscope (Cb/Cr
    density). Returns JSON-able nested lists."""
    a = _rgb(img)
    small = a[::max(1, a.shape[0] // 180), ::max(1, a.shape[1] // 320)]
    hist = []
    for ch in range(3):
        counts, _ = np.histogram(small[..., ch], bins=bins,
                                 range=(0, 1))
        hist.append([int(c) for c in counts])
    lum = small @ np.array([0.2126, 0.7152, 0.0722], np.float32)

    def density(values, cols):
        # values: HxW 0..1 -> bins x cols density (top = bright)
        out = np.zeros((bins, cols), np.int32)
        col_idx = (np.arange(values.shape[1]) * cols
                   // max(values.shape[1], 1))
        row_idx = np.clip((1 - values) * bins, 0, bins - 1).astype(int)
        np.add.at(out, (row_idx.ravel(),
                        np.broadcast_to(col_idx, values.shape).ravel()),
                  1)
        return out.tolist()

    cols = min(96, small.shape[1])
    waveform = density(lum, cols)
    parade = [density(small[..., ch], cols // 3) for ch in range(3)]
    cb = np.clip(0.5 + (small[..., 2] - lum) * 0.564, 0, 1)
    cr = np.clip(0.5 + (small[..., 0] - lum) * 0.713, 0, 1)
    vec = np.zeros((bins, bins), np.int32)
    np.add.at(vec, (np.clip((1 - cr) * bins, 0, bins - 1).astype(int)
                    .ravel(),
                    np.clip(cb * bins, 0, bins - 1).astype(int)
                    .ravel()), 1)
    return {"histogram": hist, "waveform": waveform,
            "parade": parade, "vectorscope": vec.tolist(),
            "bins": bins}


# --- stack presets ------------------------------------------------------

BUILTIN_STACK_PRESETS = {
    "Clean Anime": [
        {"effect_id": "clean.despeckle", "params": {"strength": 0.5}},
        {"effect_id": "clean.edge_clean", "params": {}},
        {"effect_id": "colour.lift_gamma_gain",
         "params": {"gain_r": 1.05, "gain_g": 1.02, "gain_b": 1.08}},
        {"effect_id": "fx.bloom",
         "params": {"threshold": 0.7, "strength": 0.4}},
    ],
    "Window Light": [
        {"effect_id": "relight.halation", "params": {"value": 0.5}},
        {"effect_id": "fx.bloom",
         "params": {"threshold": 0.55, "strength": 0.7}},
        {"effect_id": "colour.qualifier",
         "params": {"hue_center": 35, "hue_width": 70,
                    "saturation": 1.3, "brightness": 0.05}},
    ],
    "Night Grade": [
        {"effect_id": "colour.lift_gamma_gain",
         "params": {"lift_b": 0.06, "gain_r": 0.9, "gain_b": 1.1}},
        {"effect_id": "colour.hue_vs_sat",
         "params": {"points": [[0, 0.7], [120, 0.8], [240, 1.3]]}},
        {"effect_id": "clean.deband", "params": {}},
    ],
}


def _stacks_path(user_dir):
    return os.path.join(user_dir, "effect_stacks.json")


def load_stack_presets(user_dir):
    presets = {k: validate_stack(v)
               for k, v in BUILTIN_STACK_PRESETS.items()}
    path = _stacks_path(user_dir)
    if os.path.isfile(path):
        try:
            with open(path) as fh:
                data = json.load(fh)
            for name, stack in (data.get("presets") or {}).items():
                presets[name] = validate_stack(stack)
        except (OSError, ValueError):
            pass
    return presets


def save_stack_preset(user_dir, name, stack):
    if not name or not isinstance(name, str):
        raise ValueError("stack preset needs a name")
    stack = validate_stack(stack)
    os.makedirs(user_dir, exist_ok=True)
    path = _stacks_path(user_dir)
    data = {"presets": {}}
    if os.path.isfile(path):
        try:
            with open(path) as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            data = {"presets": {}}
    data.setdefault("presets", {})[name] = stack
    tmp = path + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(data, fh, indent=1)
    os.replace(tmp, path)
    return {"name": name, "stack": stack}
