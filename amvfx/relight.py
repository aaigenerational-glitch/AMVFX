"""Anime relighting from ALL AMVFX passes (not depth alone).

Clean-room design inspired by the general depth-map relight workflow
shown in public AMV tutorials (e.g. AvoidAEP Studio's Relight feature,
youtube M3Jh5BTtKAw: generate a depth map, then add 3D lighting in AE).
AMVFX improves on a depth-only setup by shading with every pass the
pipeline already generates:

  source     line-art preservation + fallback albedo
  alpha      composite the relight over the plate / protect background
  depth      reconstruct a 2.5D position per pixel -> true point-light
             distance falloff, depth fog, screen-space cast shadows
  normal     wrapped/cel diffuse terminator + GGX specular + fresnel rim
  basecolor  diffuse albedo (the colour that actually gets lit)
  roughness  GGX lobe width (shiny hair/eyes vs matte cloth/skin)
  metallic   kills diffuse, tints specular (PBR energy split)
  specular   F0 reflectance, Schlick fresnel
  ao         ambient/diffuse occlusion so creases stay grounded

Missing passes degrade gracefully and are reported in ``used`` /
``derived`` so a lite job (source/alpha/depth/normal/ao) still relights,
while a gpu job gets the full PBR treatment. Pure numpy, no models.

Conventions: depth 1 = near, 0 = far (AMVFX disparity-style depth);
normals OpenGL (green up); light azimuth matches amvfx.lighting
(0 = front/camera side, 90 = camera-right, 315 = classic front-left
key), elevation may go negative for under-lighting (horror/neon).
"""
import json
import math
import re
import os
from dataclasses import asdict, dataclass, field, replace

import numpy as np

from . import geometry
# Timeline blend/overlay primitives (v0.252.0). timeline.py
# never imports relight at module level, so this is not circular.
from .timeline import apply_overlays, clean_overlays, \
    overlays_are_clean

PASS_NAMES = ("source", "alpha", "depth", "normal", "basecolor",
              "roughness", "metallic", "specular", "ao")


def hex_to_rgb(value):
    """'#ff8800' / 'ff8800' / (r,g,b) floats -> (r,g,b) floats in [0,1]."""
    if isinstance(value, (list, tuple)):
        if len(value) != 3:
            raise ValueError(f"colour needs 3 channels, got {value!r}")
        # bool/np.bool_/quoted channels float() silently into a
        # colour nobody asked for (True -> full red); refuse them
        # like looks.Look.validated refuses quoted numbers.
        if any(isinstance(c, (bool, np.bool_, str, bytes, bytearray,
                              memoryview)) or (
                isinstance(c, np.ndarray) and c.ndim > 0)
               for c in value):
            raise ValueError(
                f"colour channels must be numbers, got {value!r}")
        try:
            out = tuple(float(c) for c in value)
        except OverflowError:
            # Huge JSON int channel: clip by sign like any other
            # out-of-range channel instead of crashing.
            out = tuple(
                (math.inf if c > 0 else -math.inf)
                if isinstance(c, int) and not isinstance(c, bool)
                else float(c) for c in value)
            return tuple(float(np.clip(c, 0.0, 1.0)) for c in out)
        except (TypeError, ValueError):
            raise ValueError(
                f"colour channels must be numbers, got {value!r}"
            ) from None
        if not all(math.isfinite(c) for c in out):
            raise ValueError(f"colour channels must be finite, got {value!r}")
        return tuple(float(np.clip(c, 0.0, 1.0)) for c in out)
    if not isinstance(value, str):
        raise ValueError(f"bad hex colour: {value!r}")
    s = value.strip().lstrip("#")
    if len(s) == 3:
        s = "".join(c * 2 for c in s)
    if len(s) != 6:
        raise ValueError(f"bad hex colour: {value!r}")
    try:
        return tuple(int(s[i:i + 2], 16) / 255.0 for i in (0, 2, 4))
    except ValueError:
        raise ValueError(f"bad hex colour: {value!r}") from None


def rgb_to_hex(rgb):
    # Route through hex_to_rgb: it refuses bool/quoted channels and
    # clips a huge-int channel by sign, where a bare float() here
    # leaked a raw OverflowError (10**400) / coerced True to red.
    if isinstance(rgb, np.ndarray) and rgb.ndim == 1:
        rgb = rgb.tolist()
    if isinstance(rgb, str) or not isinstance(rgb, (list, tuple)):
        raise ValueError(f"colour needs 3 finite channels, got {rgb!r}")
    vals = hex_to_rgb(rgb)
    return "#" + "".join(f"{int(round(np.clip(c, 0, 1) * 255)):02x}"
                         for c in vals)


@dataclass
class Light:
    name: str = "key"
    enabled: bool = True
    azimuth: float = 315.0      # 0 front, 90 right, 180 back, 270 left
    elevation: float = 45.0     # -60..90 (negative = under-light)
    distance: float = 2.2       # scene units from plate centre
    radius: float = 2.5         # falloff radius (bigger = softer spread)
    color: str = "#ffd9a8"
    intensity: float = 1.6
    wrap: float = 0.35          # wrapped diffuse: soft anime terminator
    kind: str = "point"         # point | spot | sun | area | rim
    # Blender-style type (v0.316.1): sun = directional, no
    # distance falloff; area = softbox, size softens falloff +
    # terminator; spot = cone; point = omni. rim is the legacy
    # grazing-edge type. role = key | fill | rim | back |
    # custom ("" derives from the light name).
    role: str = ""
    area_size: float = 1.0      # area light extent (scene units)
    sun_angle: float = 5.0      # sun angular diameter, degrees
    # Per-light gobo (v0.316.1): pattern projected by THIS
    # light. The settings-level gobo_* fields remain the legacy
    # key-light gobo for old presets.
    gobo_pattern: str = "none"
    gobo_strength: float = 0.0
    gobo_angle: float = 0.0
    gobo_scale: float = 1.0
    gobo_softness: float = 0.35
    gobo_image: str = ""
    x: float = 0.0              # drag-in-preview offset, plate units
    y: float = 0.0
    cone_angle: float = 45.0    # spot cone half-angle, degrees
    cone_softness: float = 0.4
    # Light linking (bundle 18): both | subject | background.
    # Subject/background split on the alpha matte; without an
    # alpha pass the light is treated as both and the render
    # says so (derived notes), never silently half-applied.
    link: str = "both"

    def position(self):
        az, el = math.radians(self.azimuth), math.radians(self.elevation)
        d = max(float(self.distance), 0.05)
        return np.array([math.sin(az) * math.cos(el) * d + self.x,
                         math.sin(el) * d + self.y,
                         math.cos(az) * math.cos(el) * d], dtype=np.float32)


@dataclass
class RelightSettings:
    lights: list = field(default_factory=lambda: [
        Light("key", True, 315, 45, 2.2, 2.5, "#ffd9a8", 1.6, 0.35,
              role="key"),
        Light("fill", True, 45, 20, 2.4, 3.0, "#a8c8ff", 0.55, 0.6,
              role="fill"),
        Light("rim", True, 180, 35, 2.0, 2.2, "#ffffff", 1.1, 0.15,
              role="rim"),
        Light("back", False, 180, 10, 2.6, 3.0, "#ff88cc", 0.8, 0.5,
              role="back"),
    ])
    ambient_color: str = "#8899bb"
    ambient_intensity: float = 0.22
    exposure: float = 1.0
    # anime shading controls
    cel_steps: int = 0          # 0 = smooth, 2..6 = toon bands
    cel_softness: float = 0.25  # band edge softness 0..1
    normal_strength: float = 1.0
    diffuse_mix: float = 1.0    # 1 = basecolor albedo, 0 = source plate
    specular_strength: float = 1.0
    roughness_scale: float = 1.0
    metallic_scale: float = 1.0
    ao_strength: float = 0.85
    rim_strength: float = 0.35  # fresnel edge glow, tinted by rim light
    rim_power: float = 3.0
    depth_strength: float = 1.0  # 2.5D relief depth for positions
    shadow_strength: float = 0.45  # screen-space depth cast shadows
    fog_strength: float = 0.0
    fog_color: str = "#1a2030"
    lineart_preserve: float = 0.8  # keep dark anime line art dark
    composite_alpha: bool = True   # relight subject, keep background plate
    style: str = "anime"        # anime (cel bands, line art) | realistic
    contrast: float = 1.0       # Look tab
    glow_strength: float = 0.0  # Look tab bloom
    glow_threshold: float = 0.6
    depth_black: float = 0.0    # depth cleanup (Levels/Curves in video)
    depth_white: float = 1.0
    depth_gamma: float = 1.0
    # Gobo shadows (clean-room, 2026-12-20 reel reference): a
    # pattern projected from the key light -- blinds / foliage /
    # caustics procedural, or a custom image file (luminance =
    # open). Projected along the light direction: moving the key
    # (azimuth/elevation/drag) moves/shears the pattern.
    gobo_pattern: str = "none"  # none|blinds|foliage|caustics|custom
    gobo_strength: float = 0.0  # 0..1 how much pattern blocks light
    gobo_angle: float = 0.0     # pattern rotation, degrees
    gobo_scale: float = 1.0     # pattern frequency multiplier
    gobo_softness: float = 0.35  # edge blur 0..1
    gobo_image: str = ""        # custom pattern image path
    # God rays / volumetric shafts from the key light, depth-aware
    # (stronger over far background, occluded by near subject),
    # streaked through the gobo when one is on.
    god_rays_strength: float = 0.0
    god_rays_falloff: float = 1.0
    # Volumetric light cones (bundle 18): a visible cone volume
    # from every enabled light toward the plate centre, shaped
    # by the light's cone_angle/cone_softness (spot or not),
    # depth/alpha occluded, tinted by the light colour and
    # gated by its link. 0 = off (byte-identical legacy render).
    volumetric_cone_strength: float = 0.0
    # Shadow tint: colour cast into cast/gobo shadow instead of
    # neutral darkening (cool blue shade under warm window light).
    shadow_tint: str = "#3355aa"
    shadow_tint_strength: float = 0.0
    # Keyframed lights over time (start -> optional mid -> end): {"easing": "linear"|"smooth",
    # "end": {"key": {azimuth/elevation/intensity/color/...},
    #         "exposure": ..}} — start = the settings above, end is
    # reached on the last frame; azimuth takes the shortest arc.
    saturation: float = 1.0  # post chain (MBL-style tools)
    vibrance: float = 0.0  # post chain (MBL-style tools)
    temperature: float = 0.0  # post chain (MBL-style tools)
    tint: float = 0.0  # post chain (MBL-style tools)
    highlights: float = 0.0  # post chain (MBL-style tools)
    shadows_lift: float = 0.0  # post chain (MBL-style tools)
    whites: float = 0.0  # post chain (MBL-style tools)
    blacks: float = 0.0  # post chain (MBL-style tools)
    gamma: float = 1.0  # post chain (MBL-style tools)
    lift: float = 0.0  # post chain (MBL-style tools)
    gain: float = 1.0  # post chain (MBL-style tools)
    hue_shift: float = 0.0  # post chain (MBL-style tools)
    split_shadow_strength: float = 0.0  # post chain (MBL-style tools)
    split_highlight_strength: float = 0.0  # post chain (MBL-style tools)
    vignette_strength: float = 0.0  # post chain (MBL-style tools)
    vignette_size: float = 0.7  # post chain (MBL-style tools)
    # 0..1: how much the vignette spares the alpha/depth subject
    # (pass-aware post, v0.251.0); 0 = classic full-frame vignette.
    vignette_protect_subject: float = 0.75
    grain_amount: float = 0.0  # post chain (MBL-style tools)
    sharpen: float = 0.0  # post chain (MBL-style tools)
    blur_amount: float = 0.0  # post chain (MBL-style tools)
    chromatic_aberration: float = 0.0  # post chain (MBL-style tools)
    halation: float = 0.0  # post chain (MBL-style tools)
    diffusion: float = 0.0  # post chain (MBL-style tools)
    depth_blur: float = 0.0  # post chain (MBL-style tools)
    focal_depth: float = 0.7  # post chain (MBL-style tools)
    light_wrap: float = 0.0  # post chain (MBL-style tools)
    edge_glow: float = 0.0  # post chain (MBL-style tools)
    outline_strength: float = 0.0  # post chain (MBL-style tools)
    posterize_mix: float = 0.0  # post chain (MBL-style tools)
    duotone_strength: float = 0.0  # post chain (MBL-style tools)
    sepia: float = 0.0  # post chain (MBL-style tools)
    bleach_bypass: float = 0.0  # post chain (MBL-style tools)
    clarity: float = 0.0  # post chain (MBL-style tools)
    dehaze: float = 0.0  # post chain (MBL-style tools)
    teal_orange: float = 0.0  # post chain (MBL-style tools)
    cross_process: float = 0.0  # post chain (MBL-style tools)
    # Overlays (v0.252.0): image/gradient/solid layers composited
    # AFTER the post chain, each {id, source, path, color, color2,
    # gradient, angle, blend, opacity 0..100, scale, x, y,
    # rotation, enabled} -- see amvfx.timeline.clean_overlay.
    # Empty (default) renders byte-identical to before.
    overlays: list = field(default_factory=list)
    animation: dict = field(default_factory=dict)
    # Human-readable notes for values from_dict/apply_overrides had to
    # clamp into the renderable range (imported preset / API / CLI
    # settings). Not a setting: excluded from to_dict/serialisation.
    adjustments: list = field(default_factory=list, compare=False,
                              repr=False)

    def to_dict(self):
        out = asdict(self)
        out.pop("adjustments", None)
        return out

    @classmethod
    def from_dict(cls, data):
        """Build settings from imported JSON, sanitising every field:
        junk/non-finite numbers, bad colours, unknown styles/kinds fall
        back to defaults instead of crashing or poisoning the render,
        and the four canonical lights are always present. Every
        fallback, clamp, duplicate and unknown key is recorded in
        ``adjustments`` — a typo'd key ("exposuree") or a quoted
        number used to vanish silently, so the render differed from
        the settings asked for with no explanation."""
        adjustments = []
        if data is not None and not isinstance(data, dict):
            adjustments.append(
                f"settings {data!r:.60} is not an object; "
                "using defaults")
            data = {}
        data = dict(data or {})
        defaults = cls()
        lights = []
        raw_lights = data.pop("lights", None)
        if raw_lights is not None and not isinstance(raw_lights,
                                                      (list, tuple)):
            adjustments.append(
                "lights is not a list; using the default lights")
            raw_lights = []
        seen_names = set()
        for item in raw_lights or []:
            if not isinstance(item, dict):
                adjustments.append(
                    f"lights entry {item!r:.60} is not an object; "
                    "ignored")
                continue
            light = _clean_light(item, adjustments)
            if light.name in seen_names:
                # Duplicate names shadowed each other: light(name),
                # shadow maps and animation all saw only the first,
                # so the second light rendered but could never be
                # addressed. Keep the first, say so.
                adjustments.append(
                    f"duplicate light {light.name!r} ignored; "
                    "the first one wins")
                continue
            seen_names.add(light.name)
            lights.append(light)
        named = {}
        for lname in ("key", "fill", "rim", "back"):
            if lname in data:
                if isinstance(data[lname], dict):
                    named[lname] = data.pop(lname)
                else:
                    adjustments.append(
                        f"{lname} is not an object; ignored")
                    data.pop(lname)
        # alpha_bypass (John 2026-12-20): relight the WHOLE scene,
        # character + background, ignoring alpha isolation.
        # Alias for composite_alpha=False; explicit composite_alpha
        # wins when both are given.
        if "alpha_bypass" in data:
            bypass = data.pop("alpha_bypass")
            if isinstance(bypass, bool):
                if "composite_alpha" in data:
                    adjustments.append(
                        "alpha_bypass ignored; explicit "
                        "composite_alpha wins")
                data.setdefault("composite_alpha", not bypass)
            else:
                adjustments.append(
                    f"alpha_bypass {bypass!r:.60} is not true/false; "
                    "ignored")
        known = {}
        for k, v in data.items():
            if k in cls.__dataclass_fields__ and k not in (
                    "lights", "adjustments"):
                known[k] = v
            else:
                adjustments.append(f"unknown setting {k!r} ignored")
        out = cls()
        for k, v in known.items():
            if k in ("animation", "overlays"):
                continue
            setattr(out, k, _clean_setting(k, v, getattr(defaults, k),
                                           adjustments))
        if lights:
            seen = {l.name for l in lights}
            out.lights = lights + [l for l in defaults.lights
                                   if l.name not in seen]
        for lname, fields in named.items():
            light = out.light(lname)
            for k, v in fields.items():
                if k in Light.__dataclass_fields__ and k != "name":
                    setattr(light, k, _clean_light_field(
                        k, v, getattr(light, k), adjustments,
                        label=f"{lname}.{k}"))
                else:
                    adjustments.append(
                        f"unknown light setting {lname}.{k} ignored")
        out.animation = clean_animation(known.get("animation"),
                                        adjustments)
        out.overlays = clean_overlays(known.get("overlays"),
                                      adjustments)
        out.adjustments = adjustments
        return out

    def light(self, name):
        for item in self.lights:
            if item.name == name:
                return item
        raise KeyError(f"no light named {name!r}")


_LIGHT_NUMERIC = ("azimuth", "elevation", "distance", "radius",
                  "intensity", "wrap", "x", "y", "cone_angle",
                  "cone_softness", "area_size", "sun_angle",
                  "gobo_strength", "gobo_angle", "gobo_scale",
                  "gobo_softness")
_SETTING_NUMERIC = ("ambient_intensity", "exposure", "cel_softness",
                    "normal_strength", "diffuse_mix", "specular_strength",
                    "roughness_scale", "metallic_scale", "ao_strength",
                    "rim_strength", "rim_power", "depth_strength",
                    "shadow_strength", "fog_strength", "lineart_preserve",
                    "contrast", "glow_strength", "glow_threshold",
                    "depth_black", "depth_white", "depth_gamma",
                    "gobo_strength", "gobo_angle", "gobo_scale",
                    "gobo_softness", "god_rays_strength",
                    "god_rays_falloff", "volumetric_cone_strength",
                    "shadow_tint_strength",
                    "saturation", "vibrance", "temperature", "tint", "highlights", "shadows_lift", "whites", "blacks", "gamma", "lift", "gain", "hue_shift", "split_shadow_strength", "split_highlight_strength", "vignette_strength", "vignette_size", "vignette_protect_subject", "grain_amount", "sharpen", "blur_amount", "chromatic_aberration", "halation", "diffusion", "depth_blur", "focal_depth", "light_wrap", "edge_glow", "outline_strength", "posterize_mix", "duotone_strength", "sepia", "bleach_bypass", "clarity", "dehaze", "teal_orange", "cross_process")

# Renderable ranges for imported/API/CLI settings. Finite is not
# enough: intensity=1e308 overflowed float32 shading into NaN
# pixels, depth_gamma<=0 turned the depth cleanup into inf/NaN and
# crashed with a misleading "depth contains NaN/inf" error, and a
# negative rim_power washed the frame white. Bounds sit far beyond
# every slider and built-in preset, so legitimate looks never move;
# only values that cannot render sanely are pulled back, and every
# pull-back is recorded in settings.adjustments for the UI/CLI.
_LIGHT_RANGES = {
    "azimuth": (-3600.0, 3600.0), "elevation": (-90.0, 90.0),
    "distance": (0.05, 100.0), "radius": (0.05, 100.0),
    "intensity": (0.0, 100.0), "wrap": (0.0, 1.0),
    "x": (-10.0, 10.0), "y": (-10.0, 10.0),
    "cone_angle": (1.0, 180.0), "cone_softness": (0.0, 1.0),
    "area_size": (0.05, 20.0), "sun_angle": (0.0, 90.0),
    "gobo_strength": (0.0, 1.0), "gobo_angle": (-3600.0, 3600.0),
    "gobo_scale": (0.05, 20.0), "gobo_softness": (0.0, 1.0),
}
_SETTING_RANGES = {
    "ambient_intensity": (0.0, 10.0), "exposure": (0.0, 100.0),
    "cel_softness": (0.0, 1.0), "normal_strength": (-4.0, 4.0),
    "diffuse_mix": (0.0, 1.0), "specular_strength": (0.0, 10.0),
    "roughness_scale": (0.0, 10.0), "metallic_scale": (0.0, 10.0),
    "ao_strength": (0.0, 1.0), "rim_strength": (0.0, 10.0),
    "rim_power": (0.0, 64.0), "depth_strength": (-10.0, 10.0),
    "shadow_strength": (0.0, 1.0), "fog_strength": (0.0, 1.0),
    "lineart_preserve": (0.0, 1.0), "contrast": (0.0, 10.0),
    "glow_strength": (0.0, 10.0), "glow_threshold": (0.0, 1.0),
    "depth_black": (0.0, 1.0), "depth_white": (0.0, 1.0),
    "depth_gamma": (0.05, 10.0),
    "gobo_strength": (0.0, 1.0), "gobo_angle": (-3600.0, 3600.0),
    "gobo_scale": (0.05, 20.0), "gobo_softness": (0.0, 1.0),
    "god_rays_strength": (0.0, 4.0), "god_rays_falloff": (0.05, 10.0),
    "volumetric_cone_strength": (0.0, 2.0),
    "shadow_tint_strength": (0.0, 1.0),
    "saturation": (0, 3), "vibrance": (-1, 1), "temperature": (-1, 1), "tint": (-1, 1), "highlights": (-1, 1), "shadows_lift": (-1, 1), "whites": (-1, 1), "blacks": (-1, 1), "gamma": (0.2, 3), "lift": (-0.5, 0.5), "gain": (0, 3), "hue_shift": (-180, 180), "split_shadow_strength": (0, 1), "split_highlight_strength": (0, 1), "vignette_strength": (0, 1), "vignette_size": (0.1, 1.5), "vignette_protect_subject": (0, 1), "grain_amount": (0, 1), "sharpen": (0, 2), "blur_amount": (0, 1), "chromatic_aberration": (0, 1), "halation": (0, 1), "diffusion": (0, 1), "depth_blur": (0, 1), "focal_depth": (0, 1), "light_wrap": (0, 1), "edge_glow": (0, 2), "outline_strength": (0, 1), "posterize_mix": (0, 1), "duotone_strength": (0, 1), "sepia": (0, 1), "bleach_bypass": (0, 1), "clarity": (-1, 1), "dehaze": (0, 1), "teal_orange": (0, 1), "cross_process": (0, 1),
}
GOBO_PATTERNS = ("none", "blinds", "window", "foliage",
                 "caustics", "grid", "custom")
LIGHT_KINDS = ("point", "spot", "sun", "area", "rim")
LIGHT_ROLES = ("key", "fill", "rim", "back", "custom")
LIGHT_LINKS = ("both", "subject", "background")


def _note(adjustments, message):
    if adjustments is not None:
        adjustments.append(message)


def _finite_float(value, fallback, adjustments=None, label=None):
    # bool/np.bool_, a quoted "2.5", bytes and 1-element arrays all
    # float() silently into a real setting — the same traps
    # looks.Look.validated / character_stage._finite refuse. A
    # quoted number in imported settings is a type error, not a
    # value: fall back and record it instead of rendering with it.
    if isinstance(value, (bool, np.bool_, str, bytes, bytearray,
                          memoryview)) or (
            isinstance(value, np.ndarray) and value.ndim > 0):
        _note(adjustments,
              f"{label or 'value'} {value!r:.60} is not a number; "
              + ("ignored" if fallback is None
                 else f"using {fallback:g}"))
        return fallback
    try:
        out = float(value)
    except OverflowError:
        # Huge JSON int (10**400): return signed infinity so the
        # caller's clamp pulls it to the renderable bound and records
        # the adjustment, instead of a raw OverflowError escaping
        # past the desktop API's clean-400 handler.
        return math.inf if value > 0 else -math.inf
    except (TypeError, ValueError):
        _note(adjustments,
              f"{label or 'value'} {value!r:.60} is not a number; "
              + ("ignored" if fallback is None
                 else f"using {fallback:g}"))
        return fallback
    if not math.isfinite(out):
        _note(adjustments,
              f"{label or 'value'} {value!r:.60} is not finite; "
              + ("ignored" if fallback is None
                 else f"using {fallback:g}"))
        return fallback
    return out


def _clamped(value, ranges, key, label, adjustments):
    lo, hi = ranges[key]
    out = min(hi, max(lo, value))
    if out != value and adjustments is not None:
        adjustments.append(
            f"{label} {value:g} is outside the renderable range "
            f"{lo:g}..{hi:g}; using {out:g}")
    return out


def _clean_light_field(key, value, fallback, adjustments=None,
                       label=None):
    label = label or key
    if key in _LIGHT_NUMERIC:
        return _clamped(
            _finite_float(value, fallback, adjustments, label),
            _LIGHT_RANGES, key, label, adjustments)
    if key == "enabled":
        if isinstance(value, bool):
            return value
        _note(adjustments,
              f"{label} {value!r:.60} is not true/false; "
              f"using {fallback}")
        return fallback
    if key == "kind":
        if value in LIGHT_KINDS:
            return value
        _note(adjustments,
              f"{label} {value!r:.60} is not "
              f"{'/'.join(LIGHT_KINDS)}; using {fallback!r}")
        return fallback
    if key == "role":
        if value == "" or value in LIGHT_ROLES:
            return value
        _note(adjustments,
              f"{label} {value!r:.60} is not "
              f"{'/'.join(LIGHT_ROLES)}; using {fallback!r}")
        return fallback
    if key == "gobo_pattern":
        if value in GOBO_PATTERNS:
            return value
        _note(adjustments,
              f"{label} {value!r:.60} is not "
              f"{'/'.join(GOBO_PATTERNS)}; using {fallback!r}")
        return fallback
    if key == "gobo_image":
        if isinstance(value, str):
            return value
        _note(adjustments,
              f"{label} {value!r:.60} is not a path; ignored")
        return fallback
    if key == "link":
        if value in LIGHT_LINKS:
            return value
        _note(adjustments,
              f"{label} {value!r:.60} is not "
              f"{'/'.join(LIGHT_LINKS)}; using {fallback!r}")
        return fallback
    if key == "color":
        try:
            return rgb_to_hex(hex_to_rgb(value))
        except (TypeError, ValueError):
            _note(adjustments,
                  f"{label} {value!r:.60} is not a colour; "
                  f"using {fallback}")
            return fallback
    if key == "name":
        if isinstance(value, str) and value.strip():
            return value.strip()
        _note(adjustments,
              f"light name {value!r:.60} is not a name; "
              f"using {fallback!r}")
        return fallback
    return fallback


def _clean_light(item, adjustments=None):
    base = Light()
    name = item.get("name") if isinstance(item.get("name"), str) \
        and item.get("name").strip() else base.name
    for k in item:
        if k not in Light.__dataclass_fields__:
            _note(adjustments,
                  f"unknown light setting {name}.{k} ignored")
    light = Light(**{k: _clean_light_field(
        k, item.get(k, getattr(base, k)), getattr(base, k),
        adjustments, label=f"{name}.{k}")
        for k in Light.__dataclass_fields__})
    if not light.role:
        light.role = name if name in LIGHT_ROLES else "custom"
    return light


def _clean_setting(key, value, fallback, adjustments=None):
    if key in _SETTING_NUMERIC:
        return _clamped(
            _finite_float(value, fallback, adjustments, key),
            _SETTING_RANGES, key, key, adjustments)
    if key == "cel_steps":
        if isinstance(value, float) and math.isinf(value):
            out = 6 if value > 0 else 0
            _note(adjustments,
                  f"cel_steps {value:g} is not a whole step count "
                  f"in 0..6; using {out}")
            return out
        num = _finite_float(value, None, adjustments, key)
        if num is None:
            return fallback
        # _finite_float returns signed inf for a huge int so the
        # clamp can pull it back; int(inf) would crash instead.
        out = 6 if num == math.inf else 0 if num == -math.inf \
            else max(0, min(6, int(num)))
        if out != num:
            _note(adjustments,
                  f"cel_steps {num:g} is not a whole step count "
                  f"in 0..6; using {out}")
        return out
    if key in ("ambient_color", "fog_color", "shadow_tint"):
        try:
            return rgb_to_hex(hex_to_rgb(value))
        except (TypeError, ValueError):
            _note(adjustments,
                  f"{key} {value!r:.60} is not a colour; "
                  f"using {fallback}")
            return fallback
    if key == "style":
        if value in ("anime", "realistic"):
            return value
        _note(adjustments,
              f"style {value!r:.60} is not anime/realistic; "
              f"using {fallback!r}")
        return fallback
    if key == "gobo_pattern":
        if value in GOBO_PATTERNS:
            return value
        _note(adjustments,
              f"gobo_pattern {value!r:.60} is not "
              f"{'/'.join(GOBO_PATTERNS)}; using {fallback!r}")
        return fallback
    if key == "gobo_image":
        if isinstance(value, str):
            return value
        _note(adjustments,
              f"gobo_image {value!r:.60} is not a path; ignored")
        return fallback
    if key == "composite_alpha":
        if isinstance(value, bool):
            return value
        _note(adjustments,
              f"composite_alpha {value!r:.60} is not true/false; "
              f"using {fallback}")
        return fallback
    return fallback


_ANIM_LIGHT_FIELDS = ("azimuth", "elevation", "intensity", "distance",
                      "x", "y")
_ANIM_GLOBALS = ("exposure", "ambient_intensity")


def _clean_keyframe(raw, adjustments=None, label="animation"):
    """One keyframe dict ({light: {field: value}, exposure: ..}) cleaned.
    Unknown lights/fields and junk values are dropped WITH a note:
    a typo'd animated field used to produce a static render that
    still claimed to be animated."""
    end = {}
    if raw is None:
        return end
    if not isinstance(raw, dict):
        _note(adjustments, f"{label} is not an object; ignored")
        return end
    for name, fields in raw.items():
        if name in _ANIM_GLOBALS:
            val = _finite_float(fields, None, adjustments,
                                f"{label}.{name}")
            if val is not None:
                end[name] = _clamped(val, _SETTING_RANGES, name,
                                     f"{label}.{name}", adjustments)
        elif isinstance(name, str) and name.strip() and \
                isinstance(fields, dict):
            # Any rig light can keyframe (bundle 16), including
            # user-added lights -- not just key/fill/rim/back.
            # A name with no matching light is skipped at
            # interpolation time, never a crash.
            name = name.strip()[:64]
            clean = {}
            for k, v in fields.items():
                if k in _ANIM_LIGHT_FIELDS:
                    val = _finite_float(v, None, adjustments,
                                        f"{label}.{name}.{k}")
                    if val is not None:
                        clean[k] = _clamped(
                            val, _LIGHT_RANGES, k,
                            f"{label}.{name}.{k}", adjustments)
                elif k == "color":
                    try:
                        clean["color"] = rgb_to_hex(hex_to_rgb(v))
                    except (TypeError, ValueError):
                        _note(adjustments,
                              f"{label}.{name}.color {v!r:.60} "
                              "is not a colour; ignored")
                else:
                    _note(adjustments,
                          f"unknown animation field "
                          f"{label}.{name}.{k} ignored")
            if clean:
                end[name] = clean
        else:
            _note(adjustments,
                  f"unknown animation target {label}.{name} ignored")
    return end


def clean_animation(raw, adjustments=None):
    """Validate an animation dict from settings JSON; drop junk.

    Shape: {"easing": "linear"|"smooth", "end": {...},
    optional "mid": {...}, "mid_at": 0.5,
    optional "loop": "pingpong"} — start is the base settings, mid
    (when present) is a second keyframe reached at fraction mid_at
    of the clip, end is reached on the last frame. A mid with no end
    holds its values to the last frame. With loop="pingpong" the
    whole move plays out to the end values by the clip's midpoint
    and then plays back, so the last frame matches the first and the
    clip loops seamlessly (mid_at is a fraction of the outward leg).
    Non-finite values are dropped, never animated to; every drop,
    fallback and clamp is noted in ``adjustments`` when given."""
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        _note(adjustments, "animation is not an object; ignored")
        return {}
    for k in raw:
        if k not in ("easing", "end", "mid", "mid_at", "loop"):
            _note(adjustments, f"unknown animation key {k!r} ignored")
    end = _clean_keyframe(raw.get("end"), adjustments,
                          "animation.end")
    mid = _clean_keyframe(raw.get("mid"), adjustments,
                          "animation.mid")
    if not end and not mid:
        return {}
    easing = raw.get("easing", "linear")
    if easing not in ("linear", "smooth"):
        _note(adjustments,
              f"animation.easing {easing!r:.60} is not "
              "linear/smooth; using 'linear'")
        easing = "linear"
    out = {"easing": easing, "end": end}
    if mid:
        mid_at = _finite_float(raw.get("mid_at", 0.5), 0.5,
                               adjustments, "animation.mid_at")
        clamped = min(0.95, max(0.05, mid_at))
        if clamped != mid_at:
            _note(adjustments,
                  f"animation.mid_at {mid_at:g} is outside "
                  f"0.05..0.95; using {clamped:g}")
        out["mid"] = mid
        out["mid_at"] = clamped
    elif "mid_at" in raw:
        _note(adjustments,
              "animation.mid_at has no mid keyframe; ignored")
    loop = raw.get("loop")
    if loop == "pingpong":
        out["loop"] = "pingpong"
    elif loop not in (None, "once"):
        _note(adjustments,
              f"animation.loop {loop!r:.60} is not pingpong; "
              "playing once")
    return out


def interpolated_settings(settings, t):
    """Settings at fraction t (0=first frame, 1=last) of the keyframe
    animation; returns settings unchanged when nothing is animated.

    Each animated field follows its own timeline through the keyframes
    that set it (start -> mid -> end), easing applied per segment;
    azimuth takes the shortest arc on every segment. A field set only
    at mid holds after mid_at; one set only at end animates the whole
    clip even when other fields have a mid keyframe."""
    anim = clean_animation(getattr(settings, "animation", None))
    if not anim:
        return settings
    t = _finite_float(t, 0.0)
    t = min(1.0, max(0.0, t))
    if anim.get("loop") == "pingpong":
        # Out to the end values by the midpoint, back to the start
        # values on the last frame: first frame == last frame.
        t = 1.0 - abs(1.0 - 2.0 * t)
    out = RelightSettings.from_dict(settings.to_dict())
    out.animation = {}

    def eased(u):
        return u * u * (3.0 - 2.0 * u) if anim["easing"] == "smooth" else u

    def value_at(points, wrap_degrees=False, is_color=False):
        # points: [(time, value), ...] sorted, first at t=0
        if t <= points[0][0]:
            return points[0][1]
        for (t0, v0), (t1, v1) in zip(points, points[1:]):
            if t <= t1:
                u = eased((t - t0) / (t1 - t0)) if t1 > t0 else 1.0
                if is_color:
                    a, b = hex_to_rgb(v0), hex_to_rgb(v1)
                    return rgb_to_hex(tuple(x + (y - x) * u
                                            for x, y in zip(a, b)))
                if wrap_degrees:
                    delta = ((v1 - v0 + 180.0) % 360.0) - 180.0
                    return (v0 + delta * u) % 360.0
                return v0 + (v1 - v0) * u
        return points[-1][1]  # hold after the last keyframe that sets it

    mid, mid_at, end = anim.get("mid", {}), anim.get("mid_at", 0.5), anim["end"]
    names = set(mid) | set(end)
    for name in names:
        if name in _ANIM_GLOBALS:
            points = [(0.0, float(getattr(out, name)))]
            if name in mid:
                points.append((mid_at, mid[name]))
            if name in end:
                points.append((1.0, end[name]))
            setattr(out, name, value_at(points))
            continue
        try:
            light = out.light(name)
        except KeyError:
            continue  # keyframed light not in this rig
        fields = set(mid.get(name, {})) | set(end.get(name, {}))
        for k in fields:
            points = [(0.0, getattr(light, k))]
            if k in mid.get(name, {}):
                points.append((mid_at, mid[name][k]))
            if k in end.get(name, {}):
                points.append((1.0, end[name][k]))
            setattr(light, k, value_at(points,
                                       wrap_degrees=(k == "azimuth"),
                                       is_color=(k == "color")))
    return out




def solo_settings(settings, solo_name):
    """Preview-only solo (bundle 16): a copy of ``settings``
    with only ``solo_name`` contributing -- every other light
    disabled and ambient zeroed, so the preview shows that
    light's own contribution. The original settings (and any
    render/preset saved from them) are untouched; an unknown
    or empty solo name returns settings unchanged.
    """
    name = str(solo_name or "").strip()
    if not name or not any(l.name == name
                           for l in settings.lights):
        return settings
    out = RelightSettings.from_dict(settings.to_dict())
    for light in out.lights:
        light.enabled = light.name == name
    out.ambient_intensity = 0.0
    return out

def light_role(light):
    """Effective role: explicit role, else the canonical name,
    else custom."""
    role = getattr(light, "role", "") or ""
    if role in LIGHT_ROLES:
        return role
    return light.name if light.name in LIGHT_ROLES else "custom"


def key_light_of(settings):
    """The rig's key light: first enabled role=key, else the
    light named key, else first enabled. Drives gobos, god
    rays and the Stage shadow."""
    lights = [l for l in settings.lights if l.enabled]
    for light in lights:
        if light_role(light) == "key":
            return light
    for light in lights:
        if light.name == "key":
            return light
    return lights[0] if lights else None


def _preset(**kw):
    s = RelightSettings()
    for key, val in kw.items():
        if key in ("key", "fill", "rim", "back"):
            light = s.light(key)
            for lk, lv in val.items():
                setattr(light, lk, lv)
        else:
            setattr(s, key, val)
    return s


PRESETS = {
    "studio_anime": ("Studio Anime", lambda: _preset(cel_steps=3)),
    "sunset": ("Sunset", lambda: _preset(
        key=dict(azimuth=290, elevation=18, color="#ff9a3c", intensity=2.0),
        fill=dict(color="#5a6cff", intensity=0.4),
        rim=dict(color="#ffd23c", intensity=1.6),
        ambient_color="#664466", ambient_intensity=0.18, cel_steps=3,
        fog_strength=0.15, fog_color="#33182a")),
    "neon_night": ("Neon Night", lambda: _preset(
        key=dict(azimuth=300, elevation=25, color="#00e5ff", intensity=1.7),
        fill=dict(color="#ff2ea6", intensity=0.9),
        rim=dict(color="#ff2ea6", intensity=1.8),
        back=dict(enabled=True, color="#7a00ff", intensity=1.0),
        ambient_color="#101828", ambient_intensity=0.12, cel_steps=0,
        rim_strength=0.7, specular_strength=1.4)),
    "moonlight": ("Moonlight", lambda: _preset(
        key=dict(azimuth=330, elevation=60, color="#bcd4ff", intensity=1.3),
        fill=dict(color="#334466", intensity=0.25),
        rim=dict(color="#eaf2ff", intensity=1.4),
        ambient_color="#22304a", ambient_intensity=0.16, cel_steps=2,
        fog_strength=0.2, fog_color="#0c1424")),
    "horror_red": ("Horror Red", lambda: _preset(
        key=dict(azimuth=205, elevation=-25, color="#ff2211", intensity=1.9),
        fill=dict(azimuth=340, elevation=-35, color="#aa1100",
                  intensity=0.45),
        rim=dict(color="#ff5533", intensity=1.2),
        ambient_color="#2a0d0d", ambient_intensity=0.16, cel_steps=2,
        shadow_strength=0.7)),
    "anime_window": ("Anime Window", lambda: _preset(
        key=dict(azimuth=300, elevation=38, color="#ffe3b3",
                 intensity=2.1),
        fill=dict(color="#7a9cc6", intensity=0.35),
        rim=dict(color="#fff3d6", intensity=1.2),
        ambient_color="#54627e", ambient_intensity=0.2, cel_steps=3,
        gobo_pattern="blinds", gobo_strength=0.75, gobo_angle=-18,
        gobo_scale=1.0, gobo_softness=0.3,
        god_rays_strength=0.55, god_rays_falloff=1.2,
        shadow_tint="#3355aa", shadow_tint_strength=0.45,
        glow_strength=0.15)),
    "golden_hour": ("Golden Hour", lambda: _preset(
        key=dict(azimuth=260, elevation=22, color="#ffc46b", intensity=1.9),
        fill=dict(color="#ffe8d0", intensity=0.45),
        rim=dict(color="#fff0b0", intensity=1.3),
        ambient_color="#998877", ambient_intensity=0.25, cel_steps=0)),
    # Phase 5 wide-shot rigs (2026-12-24): original AMVFX
    # tunings for the stage/window/neon lighting setups wide
    # shots need; generic descriptive names, no copied values.
    "crimson_key": ("Crimson Key", lambda: _preset(
        key=dict(azimuth=300, elevation=30, color="#ff2a1a",
                 intensity=2.2),
        fill=dict(color="#2a3550", intensity=0.3),
        rim=dict(color="#ff6a55", intensity=1.4),
        ambient_color="#1c0f14", ambient_intensity=0.14, cel_steps=3,
        shadow_strength=0.65, shadow_tint="#40101c",
        shadow_tint_strength=0.4)),
    "stage_spot": ("Stage Spot", lambda: _preset(
        key=dict(azimuth=335, elevation=65, color="#fff2d8",
                 intensity=2.4),
        fill=dict(color="#33415e", intensity=0.25),
        rim=dict(color="#ffe9c4", intensity=1.5),
        ambient_color="#0e1220", ambient_intensity=0.1, cel_steps=2,
        god_rays_strength=0.7, god_rays_falloff=1.4,
        shadow_strength=0.7, glow_strength=0.2)),
    "night_rim": ("Night Rim", lambda: _preset(
        key=dict(azimuth=210, elevation=20, color="#5a7cc6",
                 intensity=0.7),
        fill=dict(color="#1c2742", intensity=0.3),
        rim=dict(color="#cfe4ff", intensity=2.2),
        back=dict(enabled=True, color="#8fb8ff", intensity=1.2),
        ambient_color="#0a1020", ambient_intensity=0.12, cel_steps=2,
        rim_strength=0.85, fog_strength=0.18, fog_color="#0a1226")),
    "dual_rim": ("Dual Rim", lambda: _preset(
        key=dict(azimuth=0, elevation=25, color="#e8ecf4",
                 intensity=0.8),
        fill=dict(azimuth=90, color="#ffb35c", intensity=1.1),
        rim=dict(azimuth=270, color="#4cc9ff", intensity=1.6),
        back=dict(enabled=True, azimuth=180, color="#ffffff",
                  intensity=0.9),
        ambient_color="#141824", ambient_intensity=0.12, cel_steps=3,
        rim_strength=0.8, specular_strength=1.2)),
    "neon_stage": ("Neon Stage", lambda: _preset(
        key=dict(azimuth=300, elevation=35, color="#ff2ea6",
                 intensity=1.9),
        fill=dict(azimuth=60, color="#00e5ff", intensity=1.0),
        rim=dict(color="#7a00ff", intensity=1.9),
        back=dict(enabled=True, color="#00ffb3", intensity=0.8),
        ambient_color="#0d0a1e", ambient_intensity=0.14, cel_steps=0,
        rim_strength=0.75, specular_strength=1.5,
        glow_strength=0.35)),
}


# Look-browser taxonomy for the desktop Relight Studio preset
# cards (bundle 10): every built-in preset carries a category and
# a one-line description, served in /api/status so the cards,
# category chips and search never invent their own grouping.
PRESET_CATEGORIES = {
    "studio_anime": "Clean",
    "anime_window": "Daylight",
    "golden_hour": "Daylight",
    "sunset": "Warm",
    "neon_night": "Night",
    "moonlight": "Night",
    "horror_red": "Genre",
    "crimson_key": "Stage",
    "stage_spot": "Stage",
    "night_rim": "Night",
    "dual_rim": "Stage",
    "neon_stage": "Neon",
}
PRESET_DESCRIPTIONS = {
    "studio_anime": "Neutral studio key with cel bands — the "
                    "clean starting point.",
    "anime_window": "Warm window key with blinds gobo, god rays "
                    "and a blue-tinted shadow.",
    "golden_hour": "Low warm sun, soft fill, gentle rim, no cel "
                   "banding.",
    "sunset": "Orange key against a blue fill with a dusky fog.",
    "neon_night": "Cyan key, magenta fill/rim and a purple back "
                  "light — specular, no cel bands.",
    "moonlight": "High cool key, faint blue ambient, thin fog.",
    "horror_red": "Low red uplight with a deep shadow — underlit "
                  "and uneasy.",
    "crimson_key": "Hard red key against a cold dim fill — "
                   "wide-shot stage drama.",
    "stage_spot": "High warm spot with god rays and a deep "
                  "shadow — concert-stage pool of light.",
    "night_rim": "Dim blue key, bright cool rim and back light "
                 "— night silhouette edge.",
    "dual_rim": "Warm rim from the right, cyan rim from the "
                "left, soft frontal key.",
    "neon_stage": "Magenta key, cyan fill, violet rim and bloom "
                  "— neon sign glow.",
}


def preset_names():
    return list(PRESETS)


def preset_category(name):
    if name not in PRESETS:
        raise ValueError(f"unknown relight preset {name!r}; "
                         f"choose from {sorted(PRESETS)}")
    return PRESET_CATEGORIES[name]


def preset_description(name):
    if name not in PRESETS:
        raise ValueError(f"unknown relight preset {name!r}; "
                         f"choose from {sorted(PRESETS)}")
    return PRESET_DESCRIPTIONS[name]


def preset_label(name):
    if name not in PRESETS:
        raise ValueError(f"unknown relight preset {name!r}; "
                       f"choose from {sorted(PRESETS)}")
    return PRESETS[name][0]


def preset_settings(name):
    if name not in PRESETS:
        raise ValueError(f"unknown relight preset {name!r}; "
                       f"choose from {sorted(PRESETS)}")
    return PRESETS[name][1]()


def merged_settings(preset, data):
    """Preset + settings overlay: settings fields win, the rest
    of the preset survives. Replacing the preset wholesale while
    still recording its name rendered Studio lights under a
    "sunset" record (simulation audit, 2026-12-19)."""
    base = preset_settings(preset).to_dict() if preset else {}
    if isinstance(data, dict):
        base.update(data.get("settings", data)
                    if isinstance(data.get("settings", data), dict)
                    else {})
    return RelightSettings.from_dict(base)


# ------------------------------------------------- AE comp-light rig
#
# Research #13: read the light layers already in an AE comp into
# AMVFX relight settings, and build an AE light rig back from
# relight settings, so a look can move between AE's 3D lights and
# Relight Studio. The JSX hosts mirror these exact formulas (they
# cannot import Python); this module is the canonical, tested
# version.
#
# Coordinate mapping (the one place it is defined):
#   * AE comp pixels, origin top-left, x right, y DOWN, z INTO the
#     screen (away from the camera).
#   * AMVFX plate units (Light.position): x right, y UP, z TOWARD
#     the camera (azimuth 0 = front/camera side, 90 = right,
#     180 = behind the plate); the plate spans y in [-1, 1].
#   * Scale: half the comp height = 1 plate unit, so a light one
#     comp-height above centre is elevation ~63 at distance ~2.24
#     before z is counted. Position is taken relative to the comp
#     centre [width/2, height/2, 0]:
#         px = (ae_x - width/2) / (height/2)
#         py = (height/2 - ae_y) / (height/2)     (y flips)
#         pz = -ae_z / (height/2)                  (z flips)
#         distance  = |(px, py, pz)|
#         elevation = asin(py / distance)
#         azimuth   = atan2(px, pz)   (0 front, 90 right, 180 back)
#     and the inverse places the AE light at centre +
#     [px, -py, -pz] * (height/2) from Light.position(), so the
#     drag offsets (x/y) are baked into the AE position and read
#     back as azimuth/elevation with x/y = 0.
#   * Intensity: AE percent / 100 (AE's default 100% = AMVFX 1.0;
#     the default key 1.6 builds as 160%). Negative AE intensity
#     ("nonlight") has no AMVFX equivalent: clamped to 0, noted.
#   * Type: AE point -> point, spot -> spot (AE cone angle is the
#     FULL cone, AMVFX cone_angle is the half-angle, so it halves;
#     cone feather percent / 100 = cone_softness), parallel ->
#     point (direction approximated by position, noted), ambient
#     -> ambient_color/ambient_intensity, environment/unknown ->
#     skipped, noted. AMVFX rim has no AE type: it builds as a
#     point light whose layer comment records kind=rim, and
#     reading that comment restores kind=rim.
#   * Radius: AE falloff-start radius in pixels / (height/2) =
#     AMVFX radius, when the host reports one; otherwise the
#     AMVFX default radius. Wrap has no AE property either: a
#     built rig records it in the layer comment (kind=.. wrap=..)
#     and reading parses it back; hand-made lights get the
#     per-kind default wrap.
#   * Names: a built rig layer is "AMVFX <name>"; reading strips
#     that prefix, so key/fill/rim/back survive the round trip.
#     Other names are sanitised to the panel's safe alphabet and
#     de-duplicated; at most 12 lights (the panel cap) are read.

AE_INTENSITY_PER_AMVFX = 100.0
AE_RIG_MAX_LIGHTS = 12
_AE_TYPES = ("point", "spot", "parallel", "ambient", "environment")


def _ae_comp_dims(comp_width, comp_height):
    dims = []
    for label, value in (("comp_width", comp_width),
                         ("comp_height", comp_height)):
        num = _finite_float(value, None)
        if num is None or num <= 0:
            raise ValueError(
                f"{label} must be a positive number of pixels, "
                f"got {value!r}")
        dims.append(float(num))
    return dims


def _ae_number(value, fallback, notes, label):
    num = _finite_float(value, None)
    if num is None:
        notes.append(f"{label} {value!r:.40} is not a number; "
                     f"using {fallback:g}")
        return float(fallback)
    return float(num)


def _ae_colour_hex(value, notes, label):
    try:
        return rgb_to_hex(hex_to_rgb(value))
    except (TypeError, ValueError):
        notes.append(f"{label} colour {value!r:.40} is not a "
                     "colour; using #ffffff")
        return "#ffffff"


def _ae_clean_name(raw, index, seen, notes):
    name = str(raw or "").strip()
    if name.lower().startswith("amvfx "):
        name = name[6:].strip()
    name = re.sub(r"[^A-Za-z0-9 _-]", "", name).strip()[:32]
    if not name:
        name = f"light{index + 1}"
        notes.append(f"light {index + 1} has no usable name; "
                     f"calling it {name!r}")
    base, suffix = name, 2
    while name in seen:
        name = f"{base}-{suffix}"[:32]
        suffix += 1
    if name != base:
        notes.append(f"duplicate light name {base!r} renamed "
                     f"to {name!r}")
    seen.add(name)
    return name


def _ae_comment_wrap(comment, kind):
    """Wrap has no AE light property; a built rig records it in
    the layer comment so the round trip keeps it. Hand-made AE
    lights get the per-kind default."""
    match = re.search(r"wrap=([0-9]*\.?[0-9]+)",
                      str(comment or "").lower())
    if match:
        return _clamped(float(match.group(1)), _LIGHT_RANGES,
                        "wrap", "wrap", None)
    return 0.15 if kind == "rim" else Light().wrap


def ae_light_to_amvfx(light, comp_width, comp_height, index=0,
                      seen=None):
    """One scanned AE light dict -> (amvfx light dict | None,
    notes). ``light`` is what the JSX host scans: {name, type,
    position [x, y, z] px, color [r, g, b] 0..1 (or hex),
    intensity percent, enabled, cone_angle (full, spot),
    cone_feather percent, radius px (falloff start),
    point_of_interest [x, y, z], parented, comment}. Ambient
    lights return None here; ae_lights_to_relight_settings maps
    them onto the ambient settings. Pure: no AE, no I/O."""
    width, height = _ae_comp_dims(comp_width, comp_height)
    notes = []
    if not isinstance(light, dict):
        return None, [f"light {index + 1} is not an object; "
                      "ignored"]
    seen = seen if seen is not None else set()
    name = _ae_clean_name(light.get("name"), index, seen, notes)
    raw_type = str(light.get("type") or "").strip().lower()
    comment = str(light.get("comment") or "")
    if raw_type == "ambient":
        return None, notes
    if raw_type not in ("point", "spot", "parallel"):
        notes.append(
            f"{name}: AE light type {raw_type or 'unknown'!r} has "
            "no AMVFX equivalent; skipped")
        return None, notes
    kind = "spot" if raw_type == "spot" else "point"
    compact = comment.replace(" ", "").lower()
    for recorded in ("rim", "sun", "area"):
        if f"kind={recorded}" in compact:
            kind = recorded
    if raw_type == "parallel" and kind == "point":
        kind = "sun"  # AE parallel == directional == sun
    if raw_type == "parallel":
        notes.append(
            f"{name}: AE parallel light read as a sun "
            "(directional) light")
    half_h = height / 2.0
    pos = light.get("position")
    if not isinstance(pos, (list, tuple)) or len(pos) < 2:
        notes.append(f"{name}: no usable position; placed at the "
                     "comp centre, front")
        pos = [width / 2.0, height / 2.0, 0.0]
    ae_x = _ae_number(pos[0], width / 2.0, notes, f"{name} x")
    ae_y = _ae_number(pos[1], height / 2.0, notes, f"{name} y")
    ae_z = _ae_number(pos[2] if len(pos) > 2 else 0.0, 0.0,
                      notes, f"{name} z")
    px = (ae_x - width / 2.0) / half_h
    py = (height / 2.0 - ae_y) / half_h
    pz = -ae_z / half_h
    distance = math.sqrt(px * px + py * py + pz * pz)
    if distance < 1e-6:
        azimuth, elevation = 0.0, 0.0
        notes.append(
            f"{name}: light sits at the comp centre, so its "
            "direction is undefined; read as front (azimuth 0, "
            "elevation 0)")
        distance = _LIGHT_RANGES["distance"][0]
    else:
        azimuth = math.degrees(math.atan2(px, pz)) % 360.0
        elevation = math.degrees(
            math.asin(max(-1.0, min(1.0, py / distance))))
    clamped = _clamped(distance, _LIGHT_RANGES, "distance",
                       f"{name} distance", notes)
    intensity_pct = _ae_number(light.get("intensity"), 100.0,
                               notes, f"{name} intensity")
    intensity = intensity_pct / AE_INTENSITY_PER_AMVFX
    if intensity < 0:
        notes.append(
            f"{name}: negative AE intensity ({intensity_pct:g}%, "
            "'nonlight') has no AMVFX equivalent; clamped to 0")
        intensity = 0.0
    intensity = _clamped(intensity, _LIGHT_RANGES, "intensity",
                         f"{name} intensity", notes)
    out = {
        "name": name,
        "enabled": light.get("enabled") is not False,
        "azimuth": azimuth,
        "elevation": elevation,
        "distance": clamped,
        "radius": Light().radius,
        "color": _ae_colour_hex(light.get("color"), notes, name),
        "intensity": intensity,
        "wrap": _ae_comment_wrap(comment, kind),
        "kind": kind,
        "x": 0.0, "y": 0.0,
        "cone_angle": Light().cone_angle,
        "cone_softness": Light().cone_softness,
    }
    if light.get("radius") is not None:
        radius_px = _finite_float(light.get("radius"), None)
        if radius_px is not None and radius_px > 0:
            out["radius"] = _clamped(
                radius_px / half_h, _LIGHT_RANGES, "radius",
                f"{name} radius", notes)
    if kind == "spot":
        if light.get("cone_angle") is not None:
            cone = _ae_number(light.get("cone_angle"),
                              Light().cone_angle * 2, notes,
                              f"{name} cone angle")
            out["cone_angle"] = _clamped(
                cone / 2.0, _LIGHT_RANGES, "cone_angle",
                f"{name} cone_angle", notes)
        if light.get("cone_feather") is not None:
            feather = _ae_number(light.get("cone_feather"), 40.0,
                                 notes, f"{name} cone feather")
            out["cone_softness"] = _clamped(
                feather / 100.0, _LIGHT_RANGES, "cone_softness",
                f"{name} cone_softness", notes)
        poi = light.get("point_of_interest")
        if isinstance(poi, (list, tuple)) and len(poi) >= 2:
            poi_x = _finite_float(poi[0], None)
            poi_y = _finite_float(poi[1], None)
            if poi_x is not None and poi_y is not None and (
                    abs(poi_x - width / 2.0) > 1.0
                    or abs(poi_y - height / 2.0) > 1.0):
                notes.append(
                    f"{name}: spot aims at ({poi_x:g}, {poi_y:g}), "
                    "not the comp centre; AMVFX spots aim at the "
                    "plate centre, so the cone is re-aimed there")
    if light.get("parented"):
        notes.append(
            f"{name}: light is parented, so its position is "
            "parent-relative; the read direction assumes the "
            "parent sits at the comp origin")
    return out, notes


def _rig_settings_dict(data):
    """Settings dict cleaned like from_dict, but WITHOUT its
    canonical-light completion: a rig with one light must stay
    one light (from_dict would resurrect fill/rim/back defaults
    the user deleted, and reading a comp with two hand-made
    lights would invent the other two)."""
    cleaned = RelightSettings.from_dict(data)
    out = cleaned.to_dict()
    raw = data.get("lights") if isinstance(data, dict) else None
    if isinstance(raw, (list, tuple)):
        lights, seen = [], set()
        for item in raw:
            if not isinstance(item, dict):
                continue
            light = _clean_light(item)
            if light.name in seen:
                continue
            seen.add(light.name)
            lights.append(asdict(light))
        out["lights"] = lights
    return out


def ae_lights_to_relight_settings(lights, comp_width, comp_height,
                                  base=None):
    """Scanned AE lights -> (settings dict, notes).

    The settings dict is a full relight settings JSON object (the
    shape RelightSettings.from_dict / the CEP panel consume):
    lights from the comp replace the base lights, an AE ambient
    light sets ambient_color/ambient_intensity, and every other
    look field comes from ``base`` (a settings dict / object, or
    the defaults). No usable lights raises ValueError naming the
    problem instead of silently returning the default rig."""
    width, height = _ae_comp_dims(comp_width, comp_height)
    if not isinstance(lights, (list, tuple)):
        raise ValueError(
            f"lights must be a list of scanned AE lights, "
            f"got {type(lights).__name__}")
    if base is None:
        settings = RelightSettings().to_dict()
    elif isinstance(base, RelightSettings):
        settings = base.to_dict()
    elif isinstance(base, dict):
        settings = _rig_settings_dict(base)
    else:
        raise ValueError(
            f"base must be relight settings or a dict, "
            f"got {type(base).__name__}")
    notes, seen, converted, ambient = [], set(), [], None
    for index, light in enumerate(lights):
        if isinstance(light, dict) and str(
                light.get("type") or "").strip().lower() \
                == "ambient":
            name = _ae_clean_name(light.get("name"), index,
                                  seen, notes)
            if ambient is not None:
                notes.append(
                    f"{name}: extra AE ambient light ignored "
                    "(the first ambient wins)")
                continue
            pct = _ae_number(light.get("intensity"), 100.0,
                             notes, f"{name} intensity")
            ambient = {
                "ambient_color": _ae_colour_hex(
                    light.get("color"), notes, name),
                "ambient_intensity": _clamped(
                    max(0.0, pct) / AE_INTENSITY_PER_AMVFX,
                    _SETTING_RANGES, "ambient_intensity",
                    f"{name} ambient_intensity", notes),
            }
            if pct < 0:
                notes.append(
                    f"{name}: negative AE ambient intensity "
                    f"({pct:g}%) clamped to 0")
            continue
        if len(converted) >= AE_RIG_MAX_LIGHTS:
            notes.append(
                f"more than {AE_RIG_MAX_LIGHTS} lights in the "
                "comp; the rest were not read")
            break
        out, light_notes = ae_light_to_amvfx(
            light, width, height, index=index, seen=seen)
        notes.extend(light_notes)
        if out is not None:
            converted.append(out)
    if not converted and ambient is None:
        raise ValueError(
            "no usable light layers in the comp (point/spot/"
            "parallel/ambient) -- add a light layer in After "
            "Effects first; relight settings were not changed")
    if converted:
        settings["lights"] = converted
    if ambient is not None:
        settings.update(ambient)
    # No from_dict round-trip here: it would resurrect the
    # canonical fill/rim/back lights a comp read just replaced.
    # Converted lights are already cleaned field by field and
    # the base look came through the sanitiser above.
    return settings, notes


def amvfx_light_to_ae(light, comp_width, comp_height):
    """One AMVFX light (Light or dict) -> AE rig light dict:
    {name (layer name), type point/spot, position [x, y, z] px,
    point_of_interest (comp centre), color [r, g, b], intensity
    percent, enabled, cone_angle full (spot), cone_feather
    percent, radius px, comment}. Inverse of ae_light_to_amvfx."""
    width, height = _ae_comp_dims(comp_width, comp_height)
    if isinstance(light, dict):
        light = _clean_light(light)
    if not isinstance(light, Light):
        raise ValueError(
            f"light must be a Light or a dict, "
            f"got {type(light).__name__}")
    half_h = height / 2.0
    px, py, pz = (float(v) for v in light.position())
    name = re.sub(r"[^A-Za-z0-9 _-]", "",
                  str(light.name or "light")).strip()[:32] \
        or "light"
    return {
        "name": f"AMVFX {name}",
        "type": "spot" if light.kind == "spot" else "point",
        "kind": light.kind,
        "position": [width / 2.0 + px * half_h,
                     height / 2.0 - py * half_h,
                     -pz * half_h],
        "point_of_interest": [width / 2.0, height / 2.0, 0.0],
        "color": list(hex_to_rgb(light.color)),
        "intensity": float(light.intensity)
        * AE_INTENSITY_PER_AMVFX,
        "enabled": bool(light.enabled),
        "cone_angle": min(180.0, float(light.cone_angle) * 2.0),
        "cone_feather": float(light.cone_softness) * 100.0,
        "radius": float(light.radius) * half_h,
        "comment": (f"AMVFX relight rig: kind={light.kind} "
                    f"wrap={float(light.wrap):g}"),
    }


def relight_settings_to_ae_lights(settings, comp_width,
                                  comp_height):
    """Relight settings (object or dict) -> AE rig light dicts
    for every light, plus an ambient light when ambient_intensity
    > 0 so the ambient look is represented in the comp too (and
    reads back as ambient). At most AE_RIG_MAX_LIGHTS rig lights
    + ambient, matching what reading accepts."""
    width, height = _ae_comp_dims(comp_width, comp_height)
    if isinstance(settings, dict):
        # No canonical-light completion (see _rig_settings_dict):
        # building a one-light rig must not invent three more.
        data = _rig_settings_dict(settings)
        lights = data["lights"]
        ambient_intensity = data["ambient_intensity"]
        ambient_color = data["ambient_color"]
    elif isinstance(settings, RelightSettings):
        lights = settings.lights
        ambient_intensity = settings.ambient_intensity
        ambient_color = settings.ambient_color
    else:
        raise ValueError(
            f"settings must be RelightSettings or a dict, "
            f"got {type(settings).__name__}")
    out = [amvfx_light_to_ae(light, width, height)
           for light in lights[:AE_RIG_MAX_LIGHTS]]
    if float(ambient_intensity) > 0:
        out.append({
            "name": "AMVFX ambient",
            "type": "ambient",
            "kind": "ambient",
            "position": [width / 2.0, height / 2.0, 0.0],
            "point_of_interest": [width / 2.0, height / 2.0, 0.0],
            "color": list(hex_to_rgb(ambient_color)),
            "intensity": float(ambient_intensity)
            * AE_INTENSITY_PER_AMVFX,
            "enabled": True,
            "cone_angle": 90.0,
            "cone_feather": 40.0,
            "radius": 0.0,
            "comment": "AMVFX relight rig: ambient",
        })
    return out


# ---------------------------------------------------------------- math

def _srgb_to_linear(a):
    return np.where(a <= 0.04045, a / 12.92,
                    ((a + 0.055) / 1.055) ** 2.4).astype(np.float32)


def _linear_to_srgb(a):
    a = np.clip(a, 0.0, None)
    return np.where(a <= 0.0031308, a * 12.92,
                    1.055 * a ** (1.0 / 2.4) - 0.055).astype(np.float32)


def _smoothstep(edge0, edge1, x):
    # works with edge1 < edge0 too (reversed ramp, e.g. line-art mask)
    denom = (edge1 - edge0) or 1e-8
    t = np.clip((x - edge0) / denom, 0.0, 1.0)
    return (t * t * (3.0 - 2.0 * t)).astype(np.float32)


def _cel(factor, steps, softness):
    """Quantise a diffuse factor into anime bands with soft edges."""
    if steps < 2:
        return factor
    scaled = np.clip(factor, 0.0, 1.5) * steps
    base = np.floor(scaled)
    frac = scaled - base
    edge = 0.5
    width = max(float(softness), 0.01) * 0.5
    band = base + _smoothstep(edge - width, edge + width, frac)
    return np.clip(band / steps, 0.0, 1.5).astype(np.float32)


def _shift(arr, dy, dx):
    """Shift a 2D array by (dy, dx) px with edge padding (no wrap)."""
    h, w = arr.shape
    padded = np.pad(arr, ((abs(dy), abs(dy)), (abs(dx), abs(dx))),
                    mode="edge")
    y0 = abs(dy) + dy
    x0 = abs(dx) + dx
    return padded[y0:y0 + h, x0:x0 + w]


def _cast_shadow(depth, light, strength):
    """Screen-space shadow: march toward the light in image space; a
    nearer (higher-depth) sample along the way occludes this pixel."""
    if strength <= 0:
        return np.ones_like(depth)
    az, el = math.radians(light.azimuth), math.radians(light.elevation)
    # Image-space direction toward the light (y down, so elevation
    # flips). The x component carries cos(el) — the same projection
    # Light.position uses: a near-overhead side light's shadow falls
    # mostly straight down, not diagonally, and a near-frontal light
    # casts a short shadow, not a full-length one. Normalising for
    # direction but scaling the march length by the projection
    # magnitude keeps both truths.
    dx, dy = math.sin(az) * math.cos(el), -math.sin(el)
    norm = math.hypot(dx, dy)
    if norm < 0.15:  # light almost straight at camera: no cast shadow
        return np.ones_like(depth)
    dx, dy = dx / norm, dy / norm
    h, w = depth.shape
    max_step = max(2, int(0.06 * max(h, w) * min(1.0, norm)))
    occlusion = np.zeros_like(depth)
    for i in range(1, 9):
        step = max_step * i / 8.0
        sample = _shift(depth, int(round(dy * step)), int(round(dx * step)))
        # occluder must be meaningfully nearer; tolerance grows with step
        occ = _smoothstep(0.02 + 0.01 * i, 0.10 + 0.02 * i, sample - depth)
        occlusion = np.maximum(occlusion, occ * (1.0 - 0.06 * i))
    return (1.0 - np.clip(occlusion, 0, 1) * float(strength)).astype(np.float32)


def _check_pass_shape(a, shape, name):
    if a.ndim not in (2, 3) or a.size == 0:
        raise ValueError(f"{name} pass must be a non-empty 2D/3D array, "
                         f"got shape {a.shape}")
    if shape is not None and tuple(a.shape[:2]) != tuple(shape):
        raise ValueError(f"{name} pass shape {a.shape[:2]} does not match "
                         f"the source frame {tuple(shape)} — passes must "
                         f"be rendered at the same resolution")


def _as_float_pixels(arr, name):
    """Pass pixels as float32 in [0, 1] with dtype truth.

    uint8/uint16 scale by their range (a uint8 plate used to clip
    every pixel above 1 to white); bool/complex/string/other-int
    arrays are refused plainly instead of silently coercing (a
    complex pass discarded its imaginary part with only a warning),
    and non-finite pixels name the pass instead of surfacing later
    as a misleading derived-pass error or black pixels."""
    a = np.asarray(arr)
    if np.iscomplexobj(a):
        raise ValueError(f"{name} pass must be real-valued, not complex")
    if a.dtype.kind not in "fiu":
        raise ValueError(
            f"{name} pass must be numeric pixels, got dtype {a.dtype}")
    if a.dtype == np.uint8:
        a = a.astype(np.float32) / 255.0
    elif a.dtype == np.uint16:
        a = a.astype(np.float32) / 65535.0
    elif a.dtype.kind in "iu":
        raise ValueError(
            f"{name} pass integer dtype {a.dtype} has no known "
            "range; use uint8, uint16 or float pixels in [0, 1]")
    a = np.asarray(a, dtype=np.float32)
    if a.size and not np.all(np.isfinite(a)):
        raise ValueError(f"{name} pass contains NaN/inf pixels")
    return a


def _as_rgb(arr, shape, name="source"):
    a = _as_float_pixels(arr, name)
    _check_pass_shape(a, shape, name)
    if a.ndim == 2:
        a = np.repeat(a[..., None], 3, axis=2)
    elif a.shape[2] == 1:
        a = np.repeat(a, 3, axis=2)
    elif a.shape[2] < 3:
        raise ValueError(f"{name} pass needs 1 or 3+ channels, "
                         f"got shape {a.shape}")
    return np.clip(a[..., :3], 0.0, 1.0)


def _as_gray(arr, shape=None, name="pass"):
    a = _as_float_pixels(arr, name)
    _check_pass_shape(a, shape, name)
    if a.ndim == 3:
        if a.shape[2] == 1:
            a = a[..., 0]
        elif a.shape[2] == 2:
            raise ValueError(f"{name} pass needs 1 or 3+ channels, "
                             f"got shape {a.shape}")
        elif name == "alpha" and a.shape[2] >= 4:
            # An RGBA matte's alpha is channel 3; averaging all
            # four channels diluted a full matte to 0.75 and
            # composited the plate through the subject.
            a = a[..., 3]
        else:
            a = a[..., :3].mean(axis=2)
    return np.clip(a, 0.0, 1.0)


_GOBO_CACHE = {}


def _blur2d(a, passes):
    for _ in range(max(0, int(passes))):
        a = (a + _shift(a, 0, 1) + _shift(a, 0, -1)
             + _shift(a, 1, 0) + _shift(a, -1, 0)) / 5.0
    return a.astype(np.float32)


def _value_noise(u, v, cells):
    """Deterministic smooth value noise in [0,1] (foliage blobs)."""
    gu, gv = u * cells, v * cells
    iu, iv = np.floor(gu), np.floor(gv)
    fu, fv = gu - iu, gv - iv
    su = fu * fu * (3 - 2 * fu); sv = fv * fv * (3 - 2 * fv)
    def h(i, j):
        return np.abs(np.sin(i * 127.1 + j * 311.7) * 43758.5453) % 1.0
    return ((h(iu, iv) * (1 - su) + h(iu + 1, iv) * su) * (1 - sv)
            + (h(iu, iv + 1) * (1 - su) + h(iu + 1, iv + 1) * su) * sv)


def gobo_pattern_map(settings, light, shape, derived=None,
                     depth=None):
    """Projected gobo openness map in [0,1] (1 = light passes).

    Coordinates rotate by gobo_angle, scale by gobo_scale, and are
    offset/sheared by the key light direction so dragging or
    keyframing the light moves the pattern like a real gobo in
    front of a lamp. With ``depth``, the pattern parallaxes by
    surface depth along the light direction (near surfaces shift
    against far ones, as a projected pattern does); flat 0.5
    depth is exactly the old map. Custom pattern: image
    luminance, tiled. Returns None when no gobo is active."""
    # Per-light gobo wins; the settings-level fields are the
    # legacy key-light gobo (old presets keep working).
    if getattr(light, "gobo_pattern", "none") not in (None, "none"):
        pattern = light.gobo_pattern
        strength = float(np.clip(light.gobo_strength, 0, 1))
        gobo_angle = light.gobo_angle
        gobo_scale = light.gobo_scale
        gobo_softness = light.gobo_softness
        gobo_image = light.gobo_image
    else:
        pattern = getattr(settings, "gobo_pattern", "none")
        strength = float(np.clip(settings.gobo_strength, 0, 1))
        gobo_angle = settings.gobo_angle
        gobo_scale = settings.gobo_scale
        gobo_softness = settings.gobo_softness
        gobo_image = settings.gobo_image
    if pattern == "none" or strength <= 0:
        return None
    h, w = shape
    aspect = w / max(h, 1)
    xs = np.linspace(-aspect, aspect, w, dtype=np.float32)[None, :]
    ys = np.linspace(1.0, -1.0, h, dtype=np.float32)[:, None]
    x = np.repeat(xs, h, axis=0); y = np.repeat(ys, w, axis=1)
    az = math.radians(light.azimuth); el = math.radians(light.elevation)
    # Project: pattern plane offset opposite the light, sheared by
    # elevation so a high window throws long slanted stripes.
    x = x + math.sin(az) * 0.6 + light.x * 0.5
    y = y + math.sin(el) * 0.4 + light.y * 0.5 + x * math.sin(el) * 0.25
    if depth is not None:
        # Depth parallax: the projected pattern lands displaced
        # by surface depth along the light's screen direction.
        parallax = (np.clip(np.asarray(depth, np.float32), 0, 1)
                    - 0.5) * 0.35
        x = x - parallax * math.sin(az)
        y = y - parallax * math.sin(el)
    ang = math.radians(float(gobo_angle))
    scale = max(float(gobo_scale), 0.05)
    u = (x * math.cos(ang) - y * math.sin(ang)) * scale
    v = (x * math.sin(ang) + y * math.cos(ang)) * scale
    if pattern == "blinds":
        # Slats: open bands with soft edges, slight per-slat falloff.
        frac = np.abs((v * 3.0) % 1.0 - 0.5) * 2.0
        open_map = _smoothstep(0.85, 0.35, frac)
    elif pattern == "foliage":
        n = (0.55 * _value_noise(u, v, 3.0)
             + 0.45 * _value_noise(u, v, 7.0))
        open_map = _smoothstep(0.32, 0.62, n.astype(np.float32))
    elif pattern == "caustics":
        c = (np.sin(u * 9.0 + np.sin(v * 7.0) * 2.0)
             + np.sin(v * 11.0 + np.sin(u * 5.0) * 2.0)
             + np.sin((u + v) * 6.0))
        open_map = _smoothstep(0.4, 2.2, np.abs(c).astype(np.float32))
        open_map = 0.25 + 0.75 * open_map
    elif pattern == "window":
        # Window frame: bright panes, dark mullions + border.
        pu = np.abs((u * 1.5) % 1.0 - 0.5) * 2.0
        pv = np.abs((v * 1.5) % 1.0 - 0.5) * 2.0
        pane = np.minimum(_smoothstep(0.98, 0.82, pu),
                          _smoothstep(0.98, 0.82, pv))
        frame = _smoothstep(1.6, 1.25, np.maximum(
            np.abs(u), np.abs(v)))
        open_map = pane * frame
    elif pattern == "grid":
        # Lattice / shoji grid.
        gu = np.abs((u * 4.0) % 1.0 - 0.5) * 2.0
        gv = np.abs((v * 4.0) % 1.0 - 0.5) * 2.0
        open_map = np.minimum(_smoothstep(0.95, 0.75, gu),
                              _smoothstep(0.95, 0.75, gv))
    elif pattern == "custom":
        path = (gobo_image or "").strip()
        img = None
        if path:
            try:
                stamp = os.path.getmtime(path)
            except OSError:
                stamp = None
            cached = _GOBO_CACHE.get(path)
            if cached and cached[0] == stamp:
                img = cached[1]
            elif stamp is not None:
                try:
                    from . import io_utils
                    img = io_utils.load_image(path)
                    _GOBO_CACHE[path] = (stamp, img)
                except Exception:
                    img = None
        if img is None:
            if derived is not None:
                derived.append(
                    "gobo=custom image unreadable "
                    f"({path or 'no path set'}); no pattern applied")
            return None
        gray = _as_gray(img, None, "gobo")
        gh, gw = gray.shape
        iu = ((u * 0.5 + 0.5) % 1.0 * (gw - 1)).astype(np.int32)
        iv = ((v * 0.5 + 0.5) % 1.0 * (gh - 1)).astype(np.int32)
        open_map = gray[iv, iu].astype(np.float32)
    else:
        return None
    soft = float(np.clip(gobo_softness, 0, 1))
    if soft > 0.02:
        open_map = _blur2d(open_map, int(round(soft * 6)))
    return np.clip(open_map, 0, 1).astype(np.float32)


def god_rays_map(settings, light, depth, gobo_map=None,
                 alpha=None):
    """Volumetric shaft intensity in [0,~1] from the key light.

    Angular streaks radiating from the light's screen position,
    radial falloff, depth-aware (near subject occludes, far
    background shows the shaft), alpha-occluded (the matte cuts
    the shaft where the subject actually is, not just where
    depth is near), and modulated by the gobo so rays come
    through the blinds/foliage gaps."""
    strength = float(settings.god_rays_strength)
    if strength <= 0:
        return None
    h, w = depth.shape
    aspect = w / max(h, 1)
    lpos = light.position()
    # Screen position of the light (may sit off-frame: rays then
    # rake across the frame, the classic window-light look).
    sx = (float(lpos[0]) / aspect * 0.5 + 0.5) * w
    sy = (0.5 - float(lpos[1]) * 0.5) * h
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    dx, dy = xx - sx, yy - sy
    dist = np.hypot(dx, dy) / max(h, w)
    ang = np.arctan2(dy, dx)
    streaks = 0.55 + 0.45 * np.sin(ang * 18.0
                                   + math.radians(settings.gobo_angle))
    falloff = float(np.clip(settings.god_rays_falloff, 0.05, 10.0))
    radial = 1.0 / (1.0 + (dist * 2.2 * falloff) ** 2)
    depth_term = 0.30 + 0.70 * (1.0 - depth)  # near occludes
    rays = streaks * radial * depth_term
    if alpha is not None:
        rays = rays * (1.0 - 0.85 * np.clip(
            np.asarray(alpha, np.float32), 0, 1))
    if gobo_map is not None:
        rays = rays * (0.25 + 0.75 * gobo_map)
    return (rays * strength).astype(np.float32)


def light_link_mask(light, alpha, shape=None):
    """(mask, note): where a linked light may land.

    both -> None (everywhere, legacy). subject -> alpha matte,
    background -> 1-alpha. Without an alpha pass there is no
    honest subject/background split, so the mask is None and
    the note names the fallback instead of guessing from depth.
    """
    link = getattr(light, "link", "both")
    if link not in ("subject", "background"):
        return None, None
    if alpha is None:
        return None, (f"light {light.name!r} links to "
                      f"{link} but the job has no alpha pass; "
                      "treated as both — generate the alpha "
                      "pass to link lights")
    a = np.clip(np.asarray(alpha, np.float32), 0, 1)
    return (a if link == "subject" else 1.0 - a), None


def volumetric_cone_map(settings, light, depth, alpha=None):
    """Visible cone volume for one light, intensity in [0, ~1].

    A cone from the light's screen position aimed at the plate
    centre: angular falloff across the light's cone_angle
    (softened by cone_softness), radial fade with distance,
    depth-aware (near subject occludes) and alpha-occluded,
    gated by the light's link. Returns None when the global
    volumetric strength is 0 or the light is off, so the
    legacy render stays byte-identical.
    """
    strength = float(getattr(settings,
                             "volumetric_cone_strength", 0.0))
    if strength <= 0 or not light.enabled or light.intensity <= 0:
        return None
    h, w = depth.shape
    aspect = w / max(h, 1)
    lpos = light.position()
    sx = (float(lpos[0]) / aspect * 0.5 + 0.5) * w
    sy = (0.5 - float(lpos[1]) * 0.5) * h
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    dx, dy = xx - sx, yy - sy
    dist = np.hypot(dx, dy)
    axis = np.array([w / 2.0 - sx, h / 2.0 - sy], np.float32)
    axis_len = float(np.linalg.norm(axis))
    if axis_len < 1e-3:
        # Light dead-centre: cone axis is toward camera, the
        # volume reads as a radial glow around the centre.
        cone = 1.0 / (1.0 + (dist / max(h, w) * 1.6) ** 2)
    else:
        axis = axis / axis_len
        cosang = (dx * axis[0] + dy * axis[1]) / (dist + 1e-6)
        half = float(np.clip(light.cone_angle, 1.0, 180.0))
        soft = float(np.clip(light.cone_softness, 0.0, 1.0))
        cos_outer = math.cos(math.radians(half))
        cos_inner = math.cos(math.radians(
            max(half * (1.0 - soft), 1.0)))
        cone = _smoothstep(cos_outer, cos_inner, cosang)
        cone = cone / (1.0 + (dist / max(h, w) * 1.6) ** 2)
    depth_term = 0.30 + 0.70 * (1.0 - np.clip(depth, 0, 1))
    cone = cone * depth_term
    if alpha is not None and getattr(light, "link", "both") \
            != "subject":
        # The subject occludes the volume behind it; a
        # subject-linked cone hangs in front of the subject,
        # so it is not occluded by its own matte.
        cone = cone * (1.0 - 0.85 * np.clip(
            np.asarray(alpha, np.float32), 0, 1))
    mask, _note_text = light_link_mask(light, alpha)
    if mask is not None:
        cone = cone * mask
    return (cone * strength).astype(np.float32)


def _blur_rgb(a, radius):
    import cv2
    k = max(1, int(radius)) * 2 + 1
    return cv2.GaussianBlur(a, (k, k), 0)


def _scaled_radius(base, shape):
    """Blur radius scaled by resolution: ``base`` px at a 256px
    short side, proportionally larger/smaller elsewhere, so a
    4K frame and a 256px preview get the same *look* instead of
    the same pixel count (fixed radii made every spatial tool
    vanish at production resolution)."""
    return max(1, int(round(float(base) * min(shape[:2]) / 256.0)))


# ------------------------------------------------------------------
# Pass-aware post chain (v0.251.0). Audit: docs/PASS_AWARE_EFFECTS.md
#
# The chain runs in three stages so background/lens effects are
# not discarded by the alpha composite (the old single chain ran
# entirely before compositing, so depth blur / grain / vignette /
# CA on the background plate were replaced by the raw plate):
#
#   subject   grade + detail on the relit subject, pre-composite
#   boundary  light wrap / edge glow, on the composited frame
#   lens      camera effects on the whole composited frame
#
# relight_frame runs subject -> lineart -> alpha composite ->
# boundary -> lens. apply_post_chain(stage="all") (the default,
# back-compatible single call) runs subject -> boundary -> lens
# on one image with no composite in between.
#
# Every spatial/material tool reads the components bundle (the
# passes + shading terms relight_frame already computed) instead
# of image luminance alone. Pure colour tools (temperature, tint,
# saturation, vibrance, hue, whites, blacks, lift, gain, gamma,
# teal/orange, sepia, bleach bypass, cross process, duotone)
# stay global by design: they are a grade, not a material or
# lens response, and pass-gating them would make the same look
# render differently per pass set. See the audit table in
# docs/PASS_AWARE_EFFECTS.md for the per-effect wiring/fallback.
_POST_STAGE_FIELDS = {
    "subject": ("temperature", "tint", "saturation", "vibrance",
                "hue_shift", "highlights", "shadows_lift", "whites",
                "blacks", "lift", "gain", "gamma",
                "split_shadow_strength", "split_highlight_strength",
                "teal_orange", "sepia", "bleach_bypass",
                "cross_process", "duotone_strength", "posterize_mix",
                "dehaze", "clarity", "sharpen", "outline_strength"),
    "boundary": ("light_wrap", "edge_glow"),
    "lens": ("depth_blur", "blur_amount", "diffusion", "halation",
             "glow_strength", "chromatic_aberration",
             "vignette_strength", "grain_amount"),
}
_POST_NEUTRAL = {
    "temperature": 0.0, "tint": 0.0, "saturation": 1.0,
    "vibrance": 0.0, "hue_shift": 0.0, "highlights": 0.0,
    "shadows_lift": 0.0, "whites": 0.0, "blacks": 0.0,
    "lift": 0.0, "gain": 1.0, "gamma": 1.0,
    "split_shadow_strength": 0.0, "split_highlight_strength": 0.0,
    "teal_orange": 0.0, "sepia": 0.0, "bleach_bypass": 0.0,
    "cross_process": 0.0, "duotone_strength": 0.0,
    "posterize_mix": 0.0, "dehaze": 0.0, "clarity": 0.0,
    "sharpen": 0.0, "outline_strength": 0.0,
    "light_wrap": 0.0, "edge_glow": 0.0,
    "depth_blur": 0.0, "blur_amount": 0.0, "diffusion": 0.0,
    "halation": 0.0, "glow_strength": 0.0,
    "chromatic_aberration": 0.0, "vignette_strength": 0.0,
    "grain_amount": 0.0,
}
# Components bundle keys. Gray maps are (H,W) in [0,1]; RGB maps
# are (H,W,3): normal signed [-1,1] (shading space, not the
# encoded pass), albedo sRGB, f0/specular/diffuse/rim linear,
# background the sRGB plate. ``used`` is pass provenance (names
# actually supplied, vs derived) so fallbacks can be noted.
_COMPONENT_GRAY = ("depth", "alpha", "ndv", "roughness",
                   "metallic", "ao", "shadow_amount")
_COMPONENT_RGB = ("normal", "albedo", "f0", "specular", "diffuse",
                  "rim", "background")
_COMPONENT_ALIASES = {"basecolor": "albedo",
                      "specular_light": "specular",
                      "diffuse_light": "diffuse",
                      "used_passes": "used",
                      "key_color": "key_colour",
                      "rim_color": "rim_colour"}


def _normalise_components(shape, components, explicit, notes):
    """Merge the components dict + explicit kwargs (kwargs win)
    into validated float32 maps. Unknown keys are noted, not
    silently swallowed (a typo'd "specualr" used to be the whole
    bug class this bundle fixes)."""
    raw = {}
    if components is not None:
        if not isinstance(components, dict):
            raise ValueError(
                f"components must be a dict, "
                f"got {type(components).__name__}")
        for key, value in components.items():
            canon = _COMPONENT_ALIASES.get(key, key)
            if canon in _COMPONENT_GRAY or canon in _COMPONENT_RGB \
                    or canon in ("used", "key_colour", "rim_colour"):
                raw[canon] = value
            elif notes is not None:
                notes.append(
                    f"post components: unknown key {key!r} ignored")
    for key, value in explicit.items():
        if value is not None:
            raw[key] = value
    comp = {}
    for name in _COMPONENT_GRAY:
        value = raw.get(name)
        comp[name] = None if value is None else _as_gray(
            value, shape, name)
    for name in _COMPONENT_RGB:
        value = raw.get(name)
        if value is None:
            comp[name] = None
        elif name == "normal":
            a = _as_float_pixels(value, name)
            _check_pass_shape(a, shape, name)
            if a.ndim == 2 or a.shape[2] < 3:
                raise ValueError(
                    f"normal component needs 3 channels, "
                    f"got shape {a.shape}")
            comp[name] = np.clip(a[..., :3], -1.0, 1.0)
        else:
            # _as_rgb clips to [0,1]: specular/diffuse/rim are
            # used as source magnitudes, where >1 saturating is
            # the intended response.
            comp[name] = _as_rgb(value, shape, name)
    used = raw.get("used")
    if used is None:
        comp["used"] = None
    elif isinstance(used, (list, tuple, set)):
        comp["used"] = {str(u) for u in used}
    else:
        raise ValueError(
            f"components 'used' must be a list of pass names, "
            f"got {type(used).__name__}")
    for name in ("key_colour", "rim_colour"):
        value = raw.get(name)
        comp[name] = None if value is None else np.array(
            hex_to_rgb(value), np.float32)
    return comp


# Components backed by a supplied pass (vs computed shading
# terms like ndv/specular/shadow_amount, which are always real).
_COMPONENT_PASS = {"depth": "depth", "alpha": "alpha",
                   "normal": "normal", "albedo": "basecolor",
                   "roughness": "roughness", "metallic": "metallic",
                   "f0": "specular", "ao": "ao"}


def _pass_state(comp, name, pass_name=None):
    """'present' | 'derived' | 'missing' for a component, using
    provenance when supplied: relight_frame always passes a depth
    array, but a derived flat depth is not a depth pass."""
    if comp.get(name) is None:
        return "missing"
    used = comp.get("used")
    backing = pass_name or _COMPONENT_PASS.get(name)
    if used is not None and backing is not None \
            and backing not in used:
        return "derived"
    return "present"


def _note_fallback(notes, effect, comp, name, fallback,
                   pass_name=None):
    if notes is None:
        return
    state = _pass_state(comp, name, pass_name)
    if state == "missing":
        notes.append(f"{effect}: no {pass_name or name} pass; "
                     f"{fallback}")
    elif state == "derived":
        notes.append(f"{effect}: {pass_name or name} pass derived, "
                     f"not supplied; {fallback}")


def _grad_mag(a):
    """Forward-difference gradient magnitude, (H,W) for a gray or
    RGB map. Safe on 1px axes (np.gradient is not)."""
    a = np.asarray(a, np.float32)
    gx = np.zeros_like(a)
    gy = np.zeros_like(a)
    if a.shape[1] > 1:
        gx[:, :-1] = a[:, 1:] - a[:, :-1]
    if a.shape[0] > 1:
        gy[:-1] = a[1:] - a[:-1]
    mag2 = gx * gx + gy * gy
    if a.ndim == 3:
        mag2 = mag2.sum(axis=2)
    return np.sqrt(mag2).astype(np.float32)


def _discontinuity(comp):
    """Alpha/depth/normal discontinuity map in [0,1]: where
    detail tools must not ring across a silhouette or crease."""
    disc = None
    for name, scale in (("alpha", 3.0), ("depth", 3.0),
                        ("normal", 2.0)):
        if comp.get(name) is not None:
            term = np.clip(_grad_mag(comp[name]) * scale, 0, 1)
            disc = term if disc is None else np.maximum(disc, term)
    return disc


def _normal_variation(comp):
    if comp.get("normal") is None:
        return None
    return np.clip(_grad_mag(comp["normal"]) * 2.0, 0, 1)


def _spec_source(comp):
    """Where specular energy lives, in [0,1], from the specular
    term / F0 / metallic (metal tints and strengthens specular).
    None when no material component was supplied at all."""
    terms = []
    if comp.get("specular") is not None:
        terms.append(np.clip(
            comp["specular"].mean(axis=2) * 1.5, 0, 1))
    if comp.get("f0") is not None:
        # Dielectric F0 ~0.04 -> 0.16 floor; metal F0 ~ albedo.
        terms.append(np.clip(comp["f0"].mean(axis=2) * 4.0, 0, 1))
    if comp.get("metallic") is not None:
        terms.append(comp["metallic"] * 0.8)
    if not terms:
        return None
    out = terms[0]
    for term in terms[1:]:
        out = np.maximum(out, term)
    return out.astype(np.float32)


def _fresnel_gate(comp):
    """Grazing-angle gate in [0.3,1] from NdotV, or None."""
    if comp.get("ndv") is None:
        return None
    return (0.3 + 0.7 * (1.0 - comp["ndv"])).astype(np.float32)


def _pass_aware_blur(out, radius, comp):
    """Alpha-premultiplied, depth-weighted blur.

    Subject and background are blurred as separate premultiplied
    layers and recomposited by the original alpha, so neither
    bleeds its colour across the silhouette (the old plain blur
    dragged background into hair edges and subject into the
    plate; recompositing by *blurred* alpha would be exactly
    the plain blur again). Depth weighting lets nearer surfaces
    dominate their layer. With no alpha/depth this is exactly
    the old plain blur."""
    alpha, depth = comp.get("alpha"), comp.get("depth")
    if alpha is None and depth is None:
        return _blur_rgb(out, radius)
    depth_w = (0.2 + 0.8 * depth) if depth is not None \
        else np.ones(out.shape[:2], np.float32)
    if alpha is None:
        w = depth_w
        return _blur_rgb(out * w[..., None], radius) / np.maximum(
            _blur_rgb(w, radius), 1e-6)[..., None]
    w_subj = alpha * depth_w
    w_bg = (1.0 - alpha) * depth_w
    blur_subj_w = _blur_rgb(w_subj, radius)
    blur_bg_w = _blur_rgb(w_bg, radius)
    subj = _blur_rgb(out * w_subj[..., None], radius) / np.maximum(
        blur_subj_w, 1e-4)[..., None]
    bg = _blur_rgb(out * w_bg[..., None], radius) / np.maximum(
        blur_bg_w, 1e-4)[..., None]
    return subj * alpha[..., None] + bg * (1.0 - alpha)[..., None]


def _roughness_blur(source, comp, tight_base, wide_base):
    """Blur whose radius follows roughness: smooth surfaces keep
    a tight halo, rough surfaces spread it. Plain mid blur when
    no roughness component was supplied."""
    shape = source.shape
    if comp.get("roughness") is None:
        return _blur_rgb(source, _scaled_radius(
            (tight_base + wide_base) / 2.0, shape))
    tight = _blur_rgb(source, _scaled_radius(tight_base, shape))
    wide = _blur_rgb(source, _scaled_radius(wide_base, shape))
    rough = comp["roughness"][..., None]
    return tight * (1.0 - rough) + wide * rough


def _post_subject(out, s, comp, notes):
    """Subject grade + detail (pre-composite stage)."""
    lum = out.mean(axis=2, keepdims=True)
    if s.temperature or s.tint:
        out = out * np.array([1 + 0.25 * s.temperature,
                              1 + 0.15 * s.tint,
                              1 - 0.25 * s.temperature], np.float32)
    if s.saturation != 1.0 or s.vibrance:
        sat = float(s.saturation) + float(s.vibrance) * (1 - lum)
        out = lum + (out - lum) * sat
    if s.hue_shift:
        # Float hue-rotation matrix: the old path quantised the
        # frame to uint8 HSV and back, banding smooth gradients
        # and making small shifts (<~1.4 degrees) vanish entirely.
        # Exact rotation about the grey axis (1,1,1): grey is
        # preserved exactly and 360 degrees is the identity.
        ang = math.radians(float(s.hue_shift))
        c, sn = math.cos(ang), math.sin(ang)
        u = 1.0 / math.sqrt(3.0)
        m = np.array([
            [c + (1 - c) / 3, (1 - c) / 3 - u * sn,
             (1 - c) / 3 + u * sn],
            [(1 - c) / 3 + u * sn, c + (1 - c) / 3,
             (1 - c) / 3 - u * sn],
            [(1 - c) / 3 - u * sn, (1 - c) / 3 + u * sn,
             c + (1 - c) / 3]], np.float32)
        out = out @ m.T
    lum = out.mean(axis=2, keepdims=True)
    spec = _spec_source(comp)
    if s.highlights:
        # Highlight recovery/boost follows specular energy (F0 /
        # metallic included), not just bright diffuse paint.
        if spec is None:
            _note_fallback(notes, "highlights", comp, "specular",
                           "luminance-only highlight mask")
            factor = 1.0
        else:
            factor = (0.35 + 0.65 * spec)[..., None]
        out = out + s.highlights * 0.3 * np.clip(
            lum - 0.6, 0, None) / 0.4 * factor
    if s.shadows_lift:
        # Lift cast shadow, not AO: creases (low AO) stay grounded
        # while a cast shadow across a lit surface opens up.
        if comp.get("shadow_amount") is None \
                and comp.get("ao") is None:
            _note_fallback(notes, "shadows_lift", comp,
                           "shadow_amount",
                           "luminance-only shadow mask")
            factor = 1.0
        else:
            cast = comp["shadow_amount"] \
                if comp.get("shadow_amount") is not None else 0.0
            ao = comp["ao"] if comp.get("ao") is not None else 1.0
            factor = ((0.15 + 0.85 * cast) * ao)[..., None]
        out = out + s.shadows_lift * 0.3 * np.clip(
            0.4 - lum, 0, None) / 0.4 * factor
    if s.whites:
        out = out + s.whites * 0.2 * lum ** 3
    if s.blacks:
        out = out + s.blacks * 0.2 * (1 - lum) ** 3 * -1
    if s.lift or s.gain != 1.0:
        out = out * float(s.gain) + float(s.lift)
    if s.gamma != 1.0:
        out = np.clip(out, 0, 1) ** (1.0 / float(s.gamma))
    if s.split_shadow_strength or s.split_highlight_strength:
        lum = out.mean(axis=2, keepdims=True)
        shadow_w = (1 - lum)
        if comp.get("shadow_amount") is not None \
                or comp.get("ao") is not None:
            occ = np.zeros(out.shape[:2], np.float32)
            if comp.get("shadow_amount") is not None:
                occ = np.maximum(occ, comp["shadow_amount"])
            if comp.get("ao") is not None:
                occ = np.maximum(occ, 1.0 - comp["ao"])
            shadow_w = shadow_w * (0.35 + 0.65 * occ)[..., None]
        else:
            _note_fallback(notes, "split_toning", comp,
                           "shadow_amount",
                           "luminance-only shadow/highlight masks")
        highlight_w = lum
        if spec is not None:
            highlight_w = lum * (0.35 + 0.65 * spec)[..., None]
        out = out + (np.array([0.05, 0.1, 0.25], np.float32)
                     * s.split_shadow_strength * shadow_w
                     + np.array([0.25, 0.15, 0.02], np.float32)
                     * s.split_highlight_strength * highlight_w)
    if s.teal_orange:
        lum = out.mean(axis=2, keepdims=True)
        grade = out.copy()
        grade[..., 0] += 0.12 * lum[..., 0]
        grade[..., 2] += 0.12 * (1 - lum[..., 0])
        out = out * (1 - s.teal_orange) + grade * s.teal_orange
    if s.sepia:
        m = np.array([[0.393, 0.769, 0.189], [0.349, 0.686, 0.168],
                      [0.272, 0.534, 0.131]], np.float32)
        out = out * (1 - s.sepia) + (out @ m.T) * s.sepia
    if s.bleach_bypass:
        lum = out.mean(axis=2, keepdims=True)
        out = out * (1 - s.bleach_bypass) + \
            np.clip(lum * 1.4 - 0.2, 0, 1) * s.bleach_bypass
    if s.cross_process:
        cp = out.copy()
        cp[..., 0] = np.clip(cp[..., 0] * 1.2, 0, 1)
        cp[..., 1] = cp[..., 1] ** 1.3
        cp[..., 2] = np.clip(cp[..., 2] * 0.85 + 0.08, 0, 1)
        out = out * (1 - s.cross_process) + cp * s.cross_process
    if s.duotone_strength:
        lum = out.mean(axis=2, keepdims=True)
        duo = (np.array([0.08, 0.1, 0.3], np.float32) * (1 - lum)
               + np.array([1.0, 0.85, 0.6], np.float32) * lum)
        out = out * (1 - s.duotone_strength) + duo * s.duotone_strength
    if s.posterize_mix:
        # Band on albedo luminance (the paint), preserving chroma
        # by scaling, and back off where specular lives so glossy
        # highlights do not band with the diffuse.
        if comp.get("albedo") is not None:
            _note_fallback(notes, "posterize", comp, "albedo",
                           "banding on derived albedo (source "
                           "plate)", pass_name="basecolor")
            band_lum = comp["albedo"].mean(axis=2)
        elif comp.get("diffuse") is not None:
            band_lum = np.clip(comp["diffuse"].mean(axis=2), 0, 1)
            _note_fallback(notes, "posterize", comp, "albedo",
                           "banding on diffuse luminance",
                           pass_name="basecolor")
        else:
            band_lum = out.mean(axis=2)
            _note_fallback(notes, "posterize", comp, "albedo",
                           "banding on image luminance",
                           pass_name="basecolor")
        band = np.round(np.clip(band_lum, 0, 1) * 5) / 5
        ratio = np.clip(band / np.maximum(band_lum, 1e-4), 0, 2)
        posterized = np.clip(out * ratio[..., None], 0, 1)
        mix = float(s.posterize_mix)
        if spec is not None:
            mix = (mix * (1.0 - 0.85 * spec))[..., None]
        out = out * (1 - mix) + posterized * mix
    if s.dehaze:
        # Haze accumulates with distance: dehaze far (low depth)
        # most, near subject least.
        if comp.get("depth") is not None:
            _note_fallback(notes, "dehaze", comp, "depth",
                           "uniform dehaze (derived depth is flat)")
            amount = float(s.dehaze) * (
                0.2 + 0.8 * (1.0 - comp["depth"]))
            amount = amount[..., None]
        else:
            _note_fallback(notes, "dehaze", comp, "depth",
                           "uniform dehaze")
            amount = float(s.dehaze)
        out = np.clip((out - 0.08 * amount)
                      / (1 - 0.16 * amount), 0, 1)
    if s.clarity or s.sharpen:
        disc = _discontinuity(comp)
        nvar = _normal_variation(comp)
        if disc is None:
            _note_fallback(notes, "clarity/sharpen", comp, "alpha",
                           "no discontinuity suppression")
        # Suppress ringing at alpha/depth/normal discontinuities,
        # boost real surface detail where normals vary.
        suppress = 1.0 if disc is None else (1.0 - 0.85 * disc)
        boost = 1.0 if nvar is None else (1.0 + 1.5 * nvar)
        if s.clarity:
            blur = _pass_aware_blur(
                out, _scaled_radius(6, out.shape), comp)
            gain = (float(s.clarity) * suppress * boost)[..., None] \
                if not np.isscalar(suppress) or not np.isscalar(boost) \
                else float(s.clarity)
            out = out + (out - blur) * gain
        if s.sharpen:
            blur = _pass_aware_blur(
                out, _scaled_radius(1, out.shape), comp)
            gain = (float(s.sharpen) * suppress
                    * (1.0 if nvar is None
                       else (1.0 + nvar)))[..., None] \
                if not np.isscalar(suppress) or nvar is not None \
                else float(s.sharpen)
            out = out + (out - blur) * gain
    if s.outline_strength:
        # Geometry outline: alpha silhouette + depth/normal
        # discontinuities, with luminance edges as the fallback
        # (a flat-coloured subject still gets its silhouette).
        lum2 = out.mean(axis=2)
        edge = np.clip(_grad_mag(lum2) * 4, 0, 1)
        geometry = False
        for name, scale in (("alpha", 2.5), ("depth", 2.5),
                            ("normal", 1.8)):
            if comp.get(name) is not None:
                geometry = True
                edge = np.maximum(
                    edge, np.clip(_grad_mag(comp[name]) * scale, 0, 1))
        if not geometry:
            _note_fallback(notes, "outline", comp, "alpha",
                           "luminance edges only")
        out = out * (1 - edge[..., None] * s.outline_strength)
    return out


def _extend_outward(values, alpha, radius):
    """Extend subject values (fresnel, F0) past the silhouette by
    alpha-premultiplied blur, for boundary effects that live
    just outside the matte where the passes describe background."""
    denom = np.maximum(_blur_rgb(alpha, radius), 1e-4)
    return _blur_rgb(values * alpha, radius) / denom


def _post_boundary(out, s, comp, notes):
    """Alpha-boundary effects on the composited frame."""
    alpha = comp.get("alpha")
    if s.light_wrap:
        if alpha is None:
            _note_fallback(notes, "light_wrap", comp, "alpha",
                           "skipped")
        else:
            radius = _scaled_radius(8, out.shape)
            edge = np.clip(
                alpha - _blur_rgb(alpha, _scaled_radius(4, out.shape)),
                0, 1)
            # Background-only sample: premultiplied by (1-alpha)
            # so subject colour never wraps onto itself.
            plate = comp["background"] \
                if comp.get("background") is not None else out
            bg_w = 1.0 - alpha
            sample = _blur_rgb(plate * bg_w[..., None], radius) \
                / np.maximum(_blur_rgb(bg_w, radius), 1e-4)[..., None]
            if comp.get("key_colour") is not None:
                key = comp["key_colour"]
                key = np.clip(key / max(float(key.mean()), 1e-4), 0, 2)
                sample = sample * (0.5 + 0.5 * key)
            gate = _fresnel_gate(comp)
            if gate is None:
                _note_fallback(notes, "light_wrap", comp, "ndv",
                               "no fresnel gate")
                gate = 1.0
            mix = (edge * float(s.light_wrap) * gate)[..., None]
            out = out * (1 - mix) + np.clip(sample, 0, 1) * mix
    if s.edge_glow:
        if alpha is None:
            _note_fallback(notes, "edge_glow", comp, "alpha",
                           "skipped")
        else:
            radius = _scaled_radius(2, out.shape)
            edge = np.clip(_blur_rgb(alpha, radius) - alpha, 0, 1)
            colour = comp.get("rim_colour")
            if colour is None:
                colour = comp.get("key_colour")
            if colour is None:
                colour = np.ones(3, np.float32)
            gate = 1.0
            if comp.get("ndv") is not None:
                grazing = _extend_outward(
                    1.0 - comp["ndv"], alpha, radius)
                gate = 0.3 + 0.7 * np.clip(grazing, 0, 1)
            else:
                _note_fallback(notes, "edge_glow", comp, "ndv",
                               "no fresnel gate")
            f0_factor = 1.0
            if comp.get("f0") is not None:
                f0_ext = _extend_outward(
                    comp["f0"].mean(axis=2), alpha, radius)
                f0_factor = 0.5 + np.clip(f0_ext * 3.0, 0, 1)
                if comp.get("metallic") is not None:
                    metal_ext = _extend_outward(
                        comp["metallic"], alpha, radius)
                    f0_factor = f0_factor + 0.5 * np.clip(
                        metal_ext, 0, 1)
            else:
                _note_fallback(notes, "edge_glow", comp, "f0",
                               "no F0 weighting", pass_name="specular")
            strength = edge * float(s.edge_glow) * 0.5 \
                * gate * f0_factor
            out = out + strength[..., None] * colour
    return out


def _chromatic_aberration(out, s, comp, notes):
    """Radial CA, scaled by defocus and depth edges: in-focus
    subject stays clean, defocused/edge regions fringe. The old
    uniform horizontal shift fringed the focal subject equally."""
    import cv2
    h, w = out.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    rx = (xx - (w - 1) / 2.0) / max(w / 2.0, 1.0)
    ry = (yy - (h - 1) / 2.0) / max(h / 2.0, 1.0)
    radial = np.hypot(rx, ry)
    if comp.get("depth") is not None:
        _note_fallback(notes, "chromatic_aberration", comp, "depth",
                       "radial-only aberration (derived depth "
                       "is flat)")
        defocus = np.clip(
            np.abs(comp["depth"] - float(s.focal_depth)) * 2, 0, 1)
        depth_edge = np.clip(_grad_mag(comp["depth"]) * 3, 0, 1)
        focus_factor = 0.3 + 0.7 * np.maximum(defocus, depth_edge)
    else:
        _note_fallback(notes, "chromatic_aberration", comp, "depth",
                       "radial-only aberration")
        focus_factor = 1.0
    amount = float(s.chromatic_aberration) \
        * _scaled_radius(6, out.shape) * radial * focus_factor
    unit_x = np.where(radial > 1e-6, rx / np.maximum(radial, 1e-6), 0)
    unit_y = np.where(radial > 1e-6, ry / np.maximum(radial, 1e-6), 0)
    off_x, off_y = unit_x * amount, unit_y * amount
    red = cv2.remap(out[..., 0], xx + off_x, yy + off_y,
                    cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    blue = cv2.remap(out[..., 2], xx - off_x, yy - off_y,
                     cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    return np.dstack([red, out[..., 1], blue]).astype(np.float32)


def _post_lens(out, s, comp, frame_index, notes):
    """Camera/lens effects on the whole composited frame, so
    background blur/grain/vignette survive the alpha composite."""
    if s.depth_blur:
        if comp.get("depth") is None:
            _note_fallback(notes, "depth_blur", comp, "depth",
                           "skipped")
        else:
            _note_fallback(notes, "depth_blur", comp, "depth",
                           "uniform blur (derived depth is flat)")
            # Multi-radius circle of confusion by |depth - focal|,
            # edge-aware via the premultiplied layer blur.
            coc = np.clip(
                np.abs(comp["depth"] - float(s.focal_depth)) * 2,
                0, 1) * float(s.depth_blur)
            tiers = [_pass_aware_blur(
                out, _scaled_radius(base, out.shape), comp)
                for base in (2, 5, 10)]
            result = out
            for i, tier in enumerate(tiers):
                mix = np.clip(coc * 3 - i, 0, 1)[..., None]
                result = result * (1 - mix) + tier * mix
            out = result
    if s.blur_amount:
        blur = _pass_aware_blur(
            out, _scaled_radius(4, out.shape), comp)
        out = out * (1 - s.blur_amount) + blur * s.blur_amount
    if s.diffusion:
        blur = _pass_aware_blur(
            out, _scaled_radius(8, out.shape), comp)
        out = out * (1 - 0.6 * s.diffusion) \
            + blur * 0.6 * s.diffusion
    spec = _spec_source(comp)
    if s.halation or s.glow_strength:
        if spec is None:
            _note_fallback(notes, "halation/glow", comp, "specular",
                           "luminance-only bright source")
        elif comp.get("f0") is not None:
            _note_fallback(notes, "halation/glow", comp, "f0",
                           "specular source from derived F0",
                           pass_name="specular")
        _note_fallback(notes, "halation/glow", comp, "roughness",
                       "fixed halo radius")
    if s.halation:
        bright = np.clip(out - 0.65, 0, None)
        if spec is not None:
            bright = bright * (0.35 + 0.65 * spec)[..., None]
        halo = _roughness_blur(bright, comp, 3, 10) \
            * np.array([1.0, 0.45, 0.2], np.float32)
        out = out + halo * float(s.halation)
    if s.glow_strength:
        bright = np.clip(out - float(s.glow_threshold), 0, None)
        if spec is not None:
            bright = bright * (0.35 + 0.65 * spec)[..., None]
        glow = _roughness_blur(bright, comp, 2, 8)
        out = out + glow * float(s.glow_strength)
    if s.chromatic_aberration:
        out = _chromatic_aberration(out, s, comp, notes)
    if s.vignette_strength:
        h, w = out.shape[:2]
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        dist = np.sqrt(((xx / max(w - 1, 1) - 0.5) * 2) ** 2
                       + ((yy / max(h - 1, 1) - 0.5) * 2) ** 2)
        vig = np.clip((dist - s.vignette_size) /
                      max(1.4 - s.vignette_size, 0.1), 0, 1)
        protect = float(np.clip(
            getattr(s, "vignette_protect_subject", 0.75), 0, 1))
        if protect > 0:
            # Alpha-protect the subject, gated by depth so a far
            # background subject still vignettes with the plate.
            subject = None
            if comp.get("alpha") is not None:
                subject = comp["alpha"]
                if comp.get("depth") is not None:
                    subject = subject * _smoothstep(
                        0.35, 0.75, comp["depth"])
            elif comp.get("depth") is not None:
                subject = _smoothstep(0.35, 0.75, comp["depth"])
            if subject is None:
                _note_fallback(notes, "vignette", comp, "alpha",
                               "no subject protection")
            else:
                vig = vig * (1.0 - protect * subject)
        out = out * (1 - vig[..., None] * s.vignette_strength)
    if s.grain_amount:
        rng = np.random.default_rng(12345 + int(frame_index))
        noise = rng.normal(0, 0.08 * s.grain_amount,
                           out.shape[:2]).astype(np.float32)
        # Film grain lives in shadows/mids and thickens in AO /
        # cast shadow; highlights stay cleaner.
        lum = out.mean(axis=2)
        weight = 0.35 + 0.65 * (1.0 - np.clip(lum, 0, 1))
        if comp.get("ao") is not None:
            weight = weight * (0.6 + 0.8 * (1.0 - comp["ao"]))
        if comp.get("shadow_amount") is not None:
            weight = weight * (1.0 + 0.6 * comp["shadow_amount"])
        if comp.get("ao") is None \
                and comp.get("shadow_amount") is None:
            _note_fallback(notes, "grain", comp, "ao",
                           "luminance-weighted grain only")
        elif comp.get("ao") is not None:
            _note_fallback(notes, "grain", comp, "ao",
                           "grain weighted by derived AO")
        out = out + (noise * weight * 1.3)[..., None]
    return out


def apply_post_chain(out, settings, depth=None, alpha=None,
                     frame_index=0, notes=None, components=None,
                     stage="all", normal=None, ndv=None, albedo=None,
                     roughness=None, metallic=None, f0=None, ao=None,
                     specular=None, diffuse=None, shadow_amount=None,
                     background=None, used=None, key_colour=None,
                     rim_colour=None):
    """Pass-aware post tools, each neutral at its default so an
    untouched look renders byte-identical to before.

    ``components`` is the bundle relight_frame computed (depth,
    alpha, normal, ndv, albedo, roughness, metallic, f0, ao,
    specular, diffuse, shadow_amount, background, used
    provenance, key/rim colour); the same names are accepted as
    explicit kwargs, which win over the dict. ``depth``/``alpha``
    keep their original positional meaning. ``stage`` is
    "subject" | "boundary" | "lens" | "all" (default: subject ->
    boundary -> lens on one image; relight_frame splits the
    stages around lineart + alpha composite so lens/background
    effects survive compositing).

    ``frame_index`` seeds grain per frame (deterministic for a
    given frame, different across frames -- a fixed seed froze
    the same noise pattern on every frame of a clip). ``notes``,
    when a list, receives warnings for tools whose pass is
    missing/derived instead of them silently degrading.
    Per-effect wiring: docs/PASS_AWARE_EFFECTS.md."""
    s = settings
    if isinstance(frame_index, bool) or \
            not isinstance(frame_index, (int, np.integer)) or \
            frame_index < 0:
        raise ValueError(
            f"frame_index must be a non-negative integer, "
            f"got {frame_index!r}")
    if stage not in ("all", "subject", "boundary", "lens"):
        raise ValueError(
            f"stage must be all/subject/boundary/lens, "
            f"got {stage!r}")
    fields = [f for name, group in _POST_STAGE_FIELDS.items()
              if stage in ("all", name) for f in group]
    if all(getattr(s, k, _POST_NEUTRAL[k]) == _POST_NEUTRAL[k]
           for k in fields):
        # Neutral stage: return untouched, WITHOUT the clip the
        # active chain applies -- exposure>1 highlights used to be
        # clipped here even when no post tool was on. Per-stage
        # neutrality matters: grain-only must not clip the subject
        # before the composite.
        return np.asarray(out, dtype=np.float32)
    out = np.asarray(out, dtype=np.float32)
    if out.ndim != 3 or out.shape[2] != 3 or out.size == 0:
        raise ValueError(
            f"post chain input must be a non-empty (H,W,3) image, "
            f"got shape {out.shape}")
    comp = _normalise_components(out.shape[:2], components, {
        "depth": depth, "alpha": alpha, "normal": normal,
        "ndv": ndv, "albedo": albedo, "roughness": roughness,
        "metallic": metallic, "f0": f0, "ao": ao,
        "specular": specular, "diffuse": diffuse,
        "shadow_amount": shadow_amount, "background": background,
        "used": used, "key_colour": key_colour,
        "rim_colour": rim_colour}, notes)
    out = np.clip(out, 0, 1).astype(np.float32)
    if stage in ("all", "subject"):
        out = np.clip(_post_subject(out, s, comp, notes), 0, 1)
    if stage in ("all", "boundary"):
        out = np.clip(_post_boundary(out, s, comp, notes), 0, 1)
    if stage in ("all", "lens"):
        out = _post_lens(out, s, comp, frame_index, notes)
    return np.clip(out, 0, 1).astype(np.float32)


def _relight_frame_fast(source, passes, settings):
    """Drag-preview relight (v0.316.1): diffuse + ambient + rim
    only, no post chain / god rays / cones / GGX specular, at
    whatever (downscaled) size the caller passes. Full frame at
    640px measured ~730ms synthetic on the build VM -- far past
    a drag; this path targets <100ms at 480px so light handles
    track the pointer, and the full render replaces it on
    release. Components name the simplification honestly."""
    src = _as_rgb(source, None)
    h, w = src.shape[:2]
    passes = dict(passes or {})
    used, derived = ["source"], [
        "fast drag preview (diffuse only; full render on release)"]
    depth = (_as_gray(passes["depth"], (h, w), "depth")
             if "depth" in passes
             else np.full((h, w), 0.5, np.float32))
    if "depth" in passes:
        used.append("depth")
    if "normal" in passes:
        n = _as_rgb(passes["normal"], (h, w), "normal") * 2.0 - 1.0
        used.append("normal")
    else:
        n = geometry.depth_to_normal(depth, strength=8.0) * 2.0 - 1.0
    n = n / (np.sqrt((n * n).sum(axis=2, keepdims=True)) + 1e-8)
    albedo = _srgb_to_linear(
        _as_rgb(passes["basecolor"], (h, w), "basecolor")
        if "basecolor" in passes else src)
    alpha = (_as_gray(passes["alpha"], (h, w), "alpha")
             if "alpha" in passes else None)
    if alpha is not None:
        used.append("alpha")
    aspect = w / max(h, 1)
    xs = np.linspace(-aspect, aspect, w, dtype=np.float32)[None, :]
    ys = np.linspace(1.0, -1.0, h, dtype=np.float32)[:, None]
    pos = np.stack([np.repeat(xs, h, axis=0),
                    np.repeat(ys, w, axis=1),
                    (depth - 0.5) * float(settings.depth_strength)],
                   axis=2).astype(np.float32)
    ambient = (_srgb_to_linear(np.array(
        hex_to_rgb(settings.ambient_color), np.float32))
        * float(settings.ambient_intensity))
    diffuse_light = np.broadcast_to(ambient, (h, w, 3)).copy()
    key_light = key_light_of(settings)
    for light in settings.lights:
        if not light.enabled or light.intensity <= 0:
            continue
        wrap_boost = 0.0
        if light.kind == "sun":
            az_r = math.radians(light.azimuth)
            el_r = math.radians(light.elevation)
            direction = np.array(
                [math.sin(az_r) * math.cos(el_r), math.sin(el_r),
                 math.cos(az_r) * math.cos(el_r)], np.float32)
            ndl = np.sum(n * direction, axis=2)
            atten = 1.0
            wrap_boost = min(0.5, float(light.sun_angle) / 90.0)
        else:
            lpos = light.position()
            to_light = lpos - pos
            dist = np.sqrt((to_light * to_light).sum(axis=2))
            ldir = to_light / (dist[..., None] + 1e-8)
            ndl = np.sum(n * ldir, axis=2)
            reach = max(float(light.radius)
                        + (float(light.area_size)
                           if light.kind == "area" else 0.0), 0.05)
            atten = 1.0 / (1.0 + (dist / reach) ** 2)
            if light.kind == "area":
                wrap_boost = min(0.45,
                                 float(light.area_size) * 0.09)
            elif light.kind == "spot":
                axis = -lpos / (np.linalg.norm(lpos) + 1e-8)
                cosang = np.sum(-ldir * axis, axis=2)
                cos_inner = math.cos(math.radians(max(
                    light.cone_angle
                    * (1 - light.cone_softness), 1)))
                cos_outer = math.cos(
                    math.radians(light.cone_angle))
                atten = atten * _smoothstep(
                    cos_outer, cos_inner, cosang)
            elif light.kind == "rim":
                ndv = np.clip(n[..., 2], 0.0, 1.0)
                atten = atten * (1.0 - ndv) ** 1.5
        wrap = float(np.clip(light.wrap + wrap_boost, 0.0, 1.0))
        wrapped = np.clip((ndl + wrap) / (1.0 + wrap), 0.0, 1.0)
        gobo = None
        gobo_strength = 0.0
        if getattr(light, "gobo_pattern", "none") not in (None,
                                                          "none"):
            gobo = gobo_pattern_map(settings, light, (h, w),
                                    depth=depth)
            gobo_strength = float(np.clip(light.gobo_strength,
                                          0, 1))
        elif light is key_light and settings.gobo_pattern != "none":
            gobo = gobo_pattern_map(settings, light, (h, w),
                                    depth=depth)
            gobo_strength = float(np.clip(settings.gobo_strength,
                                          0, 1))
        if gobo is not None and gobo_strength > 0:
            wrapped = wrapped * (1.0 - gobo_strength
                                 * (1.0 - gobo))
        mask, _note_text = light_link_mask(light, alpha)
        energy = wrapped * atten
        if mask is not None:
            energy = energy * mask
        colour = _srgb_to_linear(np.array(
            hex_to_rgb(light.color), np.float32))
        diffuse_light += (colour * float(light.intensity)
                          * energy[..., None])
    out = _linear_to_srgb(
        albedo * diffuse_light * float(settings.exposure))
    if settings.contrast != 1.0:
        out = np.clip((out - 0.5) * float(settings.contrast)
                      + 0.5, 0, 1)
    if alpha is not None and settings.composite_alpha:
        out = out * alpha[..., None] + src * (1.0 - alpha[..., None])
    out = np.clip(out, 0, 1).astype(np.float32)
    components = {"used_passes": used, "derived": derived,
                  "fast_preview": True}
    return out, components


def relight_frame(source, passes=None, settings=None,
                  return_components=False, frame_index=0,
                  fast_preview=False):
    """Relight one frame.

    source: (H,W,3) float [0,1] plate. passes: dict of pass arrays
    (any subset of PASS_NAMES; 'source' inside passes is ignored in
    favour of the explicit plate). Returns (H,W,3) float [0,1], or
    (image, components) with per-term debug maps + used/derived lists.
    """
    if isinstance(settings, dict):
        settings = RelightSettings.from_dict(settings)
    settings = settings or RelightSettings()
    if fast_preview and isinstance(settings, RelightSettings):
        img, components = _relight_frame_fast(
            source, passes, settings)
        return (img, components) if return_components else img
    if not isinstance(settings, RelightSettings):
        raise ValueError(
            f"settings must be RelightSettings or a dict, "
            f"got {type(settings).__name__}")
    # Directly-constructed settings (sliders, code) bypass from_dict
    # clamping; an out-of-range value would overflow float32 shading
    # (warnings, NaN pixels), and a junk colour/style/cel_steps/
    # kind/enabled crashed mid-render (or silently mis-rendered)
    # where the same value via from_dict fell back cleanly.
    # Re-clean only when something is invalid, so the normal
    # per-frame path costs one scan.
    def _needs_clean():
        for k, (lo, hi) in _SETTING_RANGES.items():
            v = _finite_float(getattr(settings, k, None), None)
            if v is None or not lo <= v <= hi:
                return True
        cel = settings.cel_steps
        if isinstance(cel, bool) or not isinstance(
                cel, (int, np.integer)) or not 0 <= cel <= 6:
            return True
        if settings.style not in ("anime", "realistic"):
            return True
        if settings.gobo_pattern not in GOBO_PATTERNS:
            return True
        if not isinstance(settings.gobo_image, str):
            return True
        if not isinstance(settings.composite_alpha, bool):
            return True
        for colour in (settings.ambient_color, settings.fog_color,
                       settings.shadow_tint):
            try:
                hex_to_rgb(colour)
            except (TypeError, ValueError):
                return True
        if not overlays_are_clean(
                getattr(settings, "overlays", [])):
            return True
        if not isinstance(settings.lights, (list, tuple)):
            return True
        names = []
        for light in settings.lights:
            if not isinstance(light, Light):
                return True
            names.append(light.name)
            if not isinstance(light.name, str) \
                    or not light.name.strip():
                return True
            if not isinstance(light.enabled, bool):
                return True
            if light.kind not in LIGHT_KINDS:
                return True
            if getattr(light, "role", "") not in ("",) + LIGHT_ROLES:
                return True
            if getattr(light, "gobo_pattern", "none") \
                    not in GOBO_PATTERNS:
                return True
            if getattr(light, "link", "both") not in LIGHT_LINKS:
                return True
            try:
                hex_to_rgb(light.color)
            except (TypeError, ValueError):
                return True
            for k, (lo, hi) in _LIGHT_RANGES.items():
                v = _finite_float(getattr(light, k, None), None)
                if v is None or not lo <= v <= hi:
                    return True
        return len(names) != len(set(names))
    if _needs_clean():
        cleaned = RelightSettings.from_dict(settings.to_dict())
        if isinstance(settings.lights, (list, tuple)) \
                and not settings.lights:
            cleaned.lights = []  # ambient-only is a real choice
        cleaned.adjustments = (list(settings.adjustments)
                               + cleaned.adjustments)
        settings = cleaned
    if passes is not None and not isinstance(passes, dict):
        raise ValueError(
            f"passes must be a dict of pass arrays, "
            f"got {type(passes).__name__}")
    passes = dict(passes or {})
    src = _as_rgb(source, None)
    h, w = src.shape[:2]
    used, derived = ["source"], []
    for name in passes:
        if name not in PASS_NAMES:
            # A typo'd pass ("depht") used to vanish and the
            # derived list blamed a missing depth pass instead.
            derived.append(f"unknown pass {name!r} ignored")

    depth = _as_gray(passes["depth"], (h, w), "depth") if "depth" in passes else None
    if depth is not None:
        used.append("depth")
    else:
        depth = np.full((h, w), 0.5, np.float32)
        derived.append("depth=flat (no depth pass)")

    # depth cleanup: Levels black/white point + gamma, like the
    # Curves/Levels pass editors put on a raw depth map before relight
    span = max(float(settings.depth_white) - float(settings.depth_black),
               1e-4)
    depth = np.clip((depth - float(settings.depth_black)) / span, 0, 1)
    gamma = _clamped(_finite_float(settings.depth_gamma, 1.0),
                     _SETTING_RANGES, "depth_gamma", "depth_gamma",
                     None)
    if gamma != 1.0:
        depth = depth ** gamma

    if "normal" in passes:
        n = _as_rgb(passes["normal"], (h, w), "normal") * 2.0 - 1.0
        used.append("normal")
    else:
        n = geometry.depth_to_normal(depth, strength=8.0) * 2.0 - 1.0
        derived.append("normal=from depth gradient")
    # normal strength: blend toward flat (0,0,1), then renormalise
    flat = np.zeros_like(n); flat[..., 2] = 1.0
    n = flat + (n - flat) * float(settings.normal_strength)
    n = n / (np.sqrt((n * n).sum(axis=2, keepdims=True)) + 1e-8)

    basecolor_raw = None
    if "basecolor" in passes:
        basecolor_raw = _as_rgb(passes["basecolor"], (h, w),
                                "basecolor")
        used.append("basecolor")
        mix = float(np.clip(settings.diffuse_mix, 0, 1))
        albedo_srgb = basecolor_raw * mix + src * (1.0 - mix)
    else:
        albedo_srgb = src
        derived.append("basecolor=source plate (baked light remains)")
    albedo = _srgb_to_linear(albedo_srgb)

    if "roughness" in passes:
        roughness = _as_gray(passes["roughness"], (h, w), "roughness"); used.append("roughness")
    else:
        roughness = np.full((h, w), 0.55, np.float32)
        derived.append("roughness=0.55 constant")
    roughness = np.clip(roughness * settings.roughness_scale, 0.03, 1.0)

    if "metallic" in passes:
        metallic = _as_gray(passes["metallic"], (h, w), "metallic"); used.append("metallic")
    else:
        metallic = np.zeros((h, w), np.float32)
        derived.append("metallic=0")
    metallic = np.clip(metallic * settings.metallic_scale, 0.0, 1.0)

    if "specular" in passes:
        # Stored sRGB-encoded (pipeline encodes linear F0); read
        # back to linear. Derived below must land in the same
        # linear space or the same job renders differently with
        # vs without a specular pass (metal tint was raw sRGB
        # albedo used as linear: ~2.3x too strong at mid-grey).
        f0 = _srgb_to_linear(_as_rgb(passes["specular"], (h, w), "specular"))
        used.append("specular")
    else:
        f0 = geometry.specular_f0(albedo, metallic)
        derived.append(
            "specular F0=mix(0.04, linear basecolor, metallic)")

    if "ao" in passes:
        ao = _as_gray(passes["ao"], (h, w), "ao"); used.append("ao")
    else:
        ao = geometry.ao_from_depth(depth)
        derived.append("ao=from depth")
    ao_term = 1.0 - (1.0 - ao) * float(np.clip(settings.ao_strength, 0, 1))

    alpha = None
    if "alpha" in passes:
        alpha = _as_gray(passes["alpha"], (h, w), "alpha"); used.append("alpha")

    # 2.5D positions from depth: plate spans x in [-aspect, aspect]
    aspect = w / max(h, 1)
    xs = np.linspace(-aspect, aspect, w, dtype=np.float32)[None, :]
    ys = np.linspace(1.0, -1.0, h, dtype=np.float32)[:, None]
    pos = np.stack([np.repeat(xs, h, axis=0), np.repeat(ys, w, axis=1),
                    (depth - 0.5) * float(settings.depth_strength)],
                   axis=2).astype(np.float32)
    cam = np.array([0.0, 0.0, 3.0], np.float32)
    view = cam - pos
    view /= (np.sqrt((view * view).sum(axis=2, keepdims=True)) + 1e-8)
    ndv = np.clip(np.sum(n * view, axis=2), 0.0, 1.0)

    ambient = (_srgb_to_linear(np.array(hex_to_rgb(settings.ambient_color),
                                         np.float32))
               * float(settings.ambient_intensity))
    diffuse_light = np.broadcast_to(ambient, (h, w, 3)).copy()
    specular_light = np.zeros((h, w, 3), np.float32)
    # Bundle 18 accumulators: background-linked light wash
    # (applied over the plate after the alpha composite, since
    # the composite would otherwise discard it) and the
    # volumetric cone volume (linear RGB, split subject/
    # background around the composite like god rays).
    bg_link_wash = np.zeros((h, w, 3), np.float32)
    cone_rgb = np.zeros((h, w, 3), np.float32)
    cone_map = None
    link_notes = []
    shadow_maps = {}
    gobo_map = None
    shadow_amount = np.zeros((h, w), np.float32)
    key_light = key_light_of(settings)
    if key_light is not None:
        gobo_map = gobo_pattern_map(settings, key_light, (h, w),
                                    derived, depth=depth)

    for light in settings.lights:
        if not light.enabled or light.intensity <= 0:
            continue
        lpos = light.position()
        to_light = lpos - pos
        dist = np.sqrt((to_light * to_light).sum(axis=2))
        ldir = to_light / (dist[..., None] + 1e-8)
        atten = 1.0 / (1.0 + (dist / max(float(light.radius), 0.05)) ** 2)
        wrap_boost = 0.0
        if light.kind == "sun":
            # Directional: parallel rays from azimuth/elevation,
            # no distance falloff (Blender sun). Angular size
            # softens the terminator like a bigger sun disc.
            az_r = math.radians(light.azimuth)
            el_r = math.radians(light.elevation)
            direction = np.array(
                [math.sin(az_r) * math.cos(el_r),
                 math.sin(el_r),
                 math.cos(az_r) * math.cos(el_r)], np.float32)
            ldir = np.broadcast_to(direction, (h, w, 3)).copy()
            atten = np.ones((h, w), np.float32)
            wrap_boost = min(0.5, float(light.sun_angle) / 90.0)
        elif light.kind == "area":
            # Softbox: extent widens falloff + terminator.
            reach = max(float(light.radius)
                        + float(light.area_size), 0.05)
            atten = 1.0 / (1.0 + (dist / reach) ** 2)
            wrap_boost = min(0.45, float(light.area_size) * 0.09)
        elif light.kind == "spot":
            # cone aimed at plate centre: fade outside cone_angle
            axis = -lpos / (np.linalg.norm(lpos) + 1e-8)
            cosang = np.sum(-ldir * axis, axis=2)
            cos_inner = math.cos(math.radians(
                max(light.cone_angle * (1 - light.cone_softness), 1)))
            cos_outer = math.cos(math.radians(light.cone_angle))
            atten = atten * _smoothstep(cos_outer, cos_inner, cosang)
        elif light.kind == "rim":
            # rim lights bite mainly at grazing view angles (edges)
            atten = atten * (1.0 - ndv) ** 1.5
        shadow = _cast_shadow(depth, light, settings.shadow_strength)
        light_gobo = None
        light_gobo_strength = 0.0
        if getattr(light, "gobo_pattern", "none") not in (None, "none"):
            light_gobo = gobo_pattern_map(
                settings, light, (h, w), derived, depth=depth)
            light_gobo_strength = float(np.clip(
                light.gobo_strength, 0, 1))
        elif light is key_light and gobo_map is not None:
            light_gobo = gobo_map
            light_gobo_strength = float(np.clip(
                settings.gobo_strength, 0, 1))
        if light_gobo is not None and light_gobo_strength > 0:
            gobo_block = light_gobo_strength * (1.0 - light_gobo)
            shadow = shadow * (1.0 - gobo_block)
            shadow_maps[f"gobo:{light.name}"] = \
                (1.0 - gobo_block).astype(np.float32)
            if light is key_light:
                shadow_maps["gobo"] = \
                    (1.0 - gobo_block).astype(np.float32)
        shadow_maps[light.name] = shadow
        shadow_amount = np.maximum(shadow_amount, 1.0 - shadow)
        ndl_raw = np.sum(n * ldir, axis=2)
        wrap = float(np.clip(light.wrap + wrap_boost, 0.0, 1.0))
        wrapped = np.clip((ndl_raw + wrap) / (1.0 + wrap), 0.0, 1.0)
        cel_steps = int(settings.cel_steps)
        if settings.style == "realistic":
            cel_steps = 0
        elif settings.style == "anime" and cel_steps == 0:
            cel_steps = 3
        cel = _cel(wrapped, cel_steps, settings.cel_softness)
        colour = _srgb_to_linear(np.array(hex_to_rgb(light.color),
                                           np.float32))
        energy = (colour * float(light.intensity)
                  * (atten * shadow)[..., None])
        # Light linking: gate this light's diffuse+specular to
        # its linked region. A background-linked light also
        # accumulates a wash for after the alpha composite --
        # pre-composite shading on the background region is
        # replaced by the plate, so without the wash a
        # background link would be invisible in the default
        # composite mode. "both" keeps the legacy render.
        link_mask, link_note = light_link_mask(light, alpha)
        if link_note and link_note not in link_notes:
            link_notes.append(link_note)
        if link_mask is not None:
            if light.link == "background" \
                    and settings.composite_alpha:
                bg_link_wash += energy * cel[..., None] \
                    * link_mask[..., None]
            energy = energy * link_mask[..., None]
        diffuse_light += energy * cel[..., None]
        cone = volumetric_cone_map(settings, light, depth,
                                   alpha=alpha)
        if cone is not None:
            cone_rgb += colour * cone[..., None] \
                * float(light.intensity) * 0.35
            cone_map = cone if cone_map is None else np.maximum(
                cone_map, cone)

        # GGX specular: D * F * G / (4 NdotV NdotL), anime-boosted
        half = ldir + view
        half /= (np.sqrt((half * half).sum(axis=2, keepdims=True)) + 1e-8)
        ndh = np.clip(np.sum(n * half, axis=2), 0.0, 1.0)
        vdh = np.clip(np.sum(view * half, axis=2), 0.0, 1.0)
        alpha_r = roughness ** 2
        denom = ndh ** 2 * (alpha_r ** 2 - 1.0) + 1.0
        d_term = alpha_r ** 2 / (math.pi * denom ** 2 + 1e-8)
        fresnel = f0 + (1.0 - f0) * (1.0 - vdh)[..., None] ** 5
        k = (roughness + 1.0) ** 2 / 8.0
        g_term = (ndv / (ndv * (1 - k) + k + 1e-8)
                  * np.clip(ndl_raw, 0, 1)
                  / (np.clip(ndl_raw, 0, 1) * (1 - k) + k + 1e-8))
        spec = (d_term * g_term / (4.0 * ndv
                                   * np.clip(ndl_raw, 0.001, 1) + 1e-8))
        specular_light += (energy * fresnel
                           * np.clip(spec, 0.0, 4.0)[..., None]
                           * float(settings.specular_strength))

    # fresnel rim, tinted by the rim light (or white), gated by alpha
    rim_light = next(
        (l for l in settings.lights
         if light_role(l) == "rim" and l.enabled), None) or next(
        (l for l in settings.lights if l.name == "rim"), None)
    rim_colour = _srgb_to_linear(np.array(
        hex_to_rgb(rim_light.color if rim_light else "#ffffff"), np.float32))
    rim = ((1.0 - ndv) ** float(settings.rim_power)
           * float(settings.rim_strength))
    if alpha is not None:
        rim = rim * alpha
    if rim_light is not None \
            and getattr(rim_light, "link", "both") == "background":
        # The fresnel rim is a subject-edge term; a rim light
        # linked to the background must not paint it.
        rim = np.zeros_like(rim)
    rim_term = rim_colour * rim[..., None]
    derived.extend(link_notes)

    diffuse = albedo * (1.0 - metallic[..., None]) * diffuse_light
    out_linear = (diffuse + specular_light + rim_term) * ao_term[..., None]
    tint_strength = float(np.clip(settings.shadow_tint_strength, 0, 1))
    # Shadow tint covers cast/gobo shadow AND AO occlusion: cool
    # shade belongs in creases too, not only where a cast shadow
    # happened to land (v0.251.0 pass-aware audit).
    tint_occlusion = 1.0 - (1.0 - shadow_amount) \
        * (1.0 - (1.0 - ao) * 0.75)
    if tint_strength > 0 and tint_occlusion.max() > 0:
        tint = _srgb_to_linear(np.array(
            hex_to_rgb(settings.shadow_tint), np.float32))
        lum = out_linear.mean(axis=2, keepdims=True)
        tinted = tint * (0.25 + lum)
        mix = (tint_occlusion * tint_strength)[..., None]
        out_linear = out_linear * (1.0 - mix) + tinted * mix
    rays_map = None
    ray_colour = None
    if key_light is not None:
        rays_map = god_rays_map(settings, key_light, depth, gobo_map,
                                alpha=alpha)
    if rays_map is not None:
        ray_colour = _srgb_to_linear(np.array(
            hex_to_rgb(key_light.color), np.float32))
        # Subject share in linear, pre-composite; the background
        # share is added after the alpha composite below so the
        # shaft over the plate is not discarded with the relit
        # background (the old order threw it away).
        if alpha is not None and settings.composite_alpha:
            out_linear = out_linear + ray_colour \
                * rays_map[..., None] * 0.35 * alpha[..., None]
        else:
            out_linear = out_linear + ray_colour \
                * rays_map[..., None] * 0.35
    if cone_map is not None:
        # Volumetric cones, same split as god rays: subject
        # share in linear now, background share screen-blended
        # over the plate after the composite.
        if alpha is not None and settings.composite_alpha:
            out_linear = out_linear + cone_rgb * alpha[..., None]
        else:
            out_linear = out_linear + cone_rgb
    out_linear *= float(settings.exposure)

    if settings.fog_strength > 0:
        fog = _srgb_to_linear(np.array(hex_to_rgb(settings.fog_color),
                                        np.float32))
        # Exponential depth fog (Beer-Lambert), normalised so the
        # endpoints match the old linear ramp: depth 1 -> no fog,
        # depth 0 -> fog_strength; mid distances fog faster.
        density = 3.0
        fog_f = float(np.clip(settings.fog_strength, 0, 1)) \
            * (1.0 - np.exp(-density * (1.0 - depth))) \
            / (1.0 - math.exp(-density))
        out_linear = out_linear * (1 - fog_f[..., None]) + fog * fog_f[..., None]

    out = _linear_to_srgb(out_linear)

    if settings.contrast != 1.0:
        out = np.clip((out - 0.5) * float(settings.contrast) + 0.5, 0, 1)

    # Pass-aware post chain, split around lineart + composite
    # (v0.251.0): subject grade -> lineart -> alpha composite ->
    # boundary (wrap/edge glow) -> lens (depth blur, blur,
    # diffusion, halation, glow, CA, vignette, grain). The old
    # single pre-composite chain discarded every background/lens
    # effect when composite_alpha replaced the plate. Glow moved
    # from here into the lens stage (specular-sourced, roughness
    # radius). Every shading term is handed over in the bundle;
    # ``used`` provenance lets the chain note derived fallbacks.
    post_components = {
        "depth": depth, "alpha": alpha, "normal": n, "ndv": ndv,
        "albedo": albedo_srgb, "roughness": roughness,
        "metallic": metallic, "f0": f0, "ao": ao,
        "specular": specular_light, "diffuse": diffuse,
        "rim": rim_term, "shadow_amount": shadow_amount,
        "background": src, "used": list(used),
        "key_colour": hex_to_rgb(key_light.color)
        if key_light is not None else None,
        "rim_colour": hex_to_rgb(rim_light.color)
        if rim_light is not None else None,
    }
    post_notes = []
    out = apply_post_chain(out, settings, components=post_components,
                           stage="subject",
                           frame_index=frame_index,
                           notes=post_notes)

    if settings.lineart_preserve > 0:
        # Line mask from basecolor when supplied: dark albedo is
        # ink, while merely-dark source pixels may be baked
        # shading the relight is supposed to replace. Near-black
        # plate ink still counts (basecolor passes often clean
        # line art out of the albedo), but baked shadow above
        # the ink threshold no longer masquerades as line.
        # Source-only fallback is exactly the old behaviour.
        if basecolor_raw is not None:
            line = np.maximum(
                _smoothstep(0.38, 0.06,
                            basecolor_raw.mean(axis=2)),
                _smoothstep(0.14, 0.03, src.mean(axis=2)))
            line_colour = np.minimum(basecolor_raw, src)
        else:
            line = _smoothstep(0.38, 0.06, src.mean(axis=2))
            line_colour = src
        line = line * float(np.clip(settings.lineart_preserve, 0, 1))
        out = out * (1.0 - 0.88 * line[..., None]) \
            + line_colour * (0.35 * line[..., None])

    if alpha is not None and settings.composite_alpha:
        out = out * alpha[..., None] + src * (1.0 - alpha[..., None])
        if rays_map is not None:
            # Background share of the god rays, screen-blended
            # over the plate (subject share went in linear above).
            bg_rays = _linear_to_srgb(
                ray_colour[None, None, :] * rays_map[..., None]
                * 0.35 * float(settings.exposure)) \
                * (1.0 - alpha)[..., None]
            out = 1.0 - (1.0 - np.clip(out, 0, 1)) \
                * (1.0 - np.clip(bg_rays, 0, 1))
        if cone_map is not None:
            bg_cone = _linear_to_srgb(
                cone_rgb * float(settings.exposure)) \
                * (1.0 - alpha)[..., None]
            out = 1.0 - (1.0 - np.clip(out, 0, 1)) \
                * (1.0 - np.clip(bg_cone, 0, 1))
        if bg_link_wash.any():
            # Background-linked lights wash the plate in their
            # colour (screen blend, so the plate's detail
            # survives); the subject is untouched by them.
            wash = _linear_to_srgb(
                bg_link_wash * float(settings.exposure) * 0.6) \
                * (1.0 - alpha)[..., None]
            out = 1.0 - (1.0 - np.clip(out, 0, 1)) \
                * (1.0 - np.clip(wash, 0, 1))

    out = apply_post_chain(out, settings, components=post_components,
                           stage="boundary",
                           frame_index=frame_index,
                           notes=post_notes)
    out = apply_post_chain(out, settings, components=post_components,
                           stage="lens",
                           frame_index=frame_index,
                           notes=post_notes)
    # Overlays composite AFTER the whole post chain (v0.252.0):
    # a watermark/gradient wash is a finishing layer, not graded
    # by the look below it. Unreadable overlay images are named
    # in derived, never silently dropped or black.
    if settings.overlays:
        out = apply_overlays(out, settings.overlays,
                             notes=post_notes)
    derived.extend(post_notes)

    # Last line of defence: np.clip passes NaN through, and a NaN
    # pixel saved to PNG/video is silent corruption. Settings from
    # from_dict are range-clamped already; directly-constructed
    # settings (sliders, overrides) get the same guarantee here.
    out = np.nan_to_num(out, nan=0.0, posinf=1.0, neginf=0.0)
    out = np.clip(out, 0.0, 1.0).astype(np.float32)
    if return_components:
        return out, {
            "used_passes": used, "derived": derived,
            "diffuse_light": np.clip(diffuse_light, 0, 1),
            "specular": np.clip(_linear_to_srgb(specular_light), 0, 1),
            "rim": np.clip(rim_term, 0, 1), "ao_term": ao_term,
            "shadows": shadow_maps, "depth": depth,
            "gobo": gobo_map, "god_rays": rays_map,
            "volumetric_cone": cone_map,
            "shadow_amount": shadow_amount,
        }
    return out


# ------------------------------------------------------------------ jobs

_SEQ_EXTS = (".png", ".jpg", ".jpeg", ".tif", ".tiff")
_VIDEO_EXTS = (".mp4", ".mov", ".mkv", ".webm")


def natural_key(name):
    """Sort key ordering embedded numbers numerically: frame_9999
    before frame_10000. Plain lexical sort put frame_10000 first, so
    any job past 9999 frames relit/played out of order."""
    return [int(t) if t.isdigit() else t.lower()
            for t in re.split(r"(\d+)", str(name))]


def _seq_files(job_dir, name):
    folder = os.path.join(job_dir, name)
    if not os.path.isdir(folder):
        return []
    return [os.path.join(folder, f)
            for f in sorted(os.listdir(folder), key=natural_key)
            if f.lower().endswith(_SEQ_EXTS)]


def _video_path(job_dir, name):
    for ext in _VIDEO_EXTS:
        path = os.path.join(job_dir, name + ext)
        if os.path.isfile(path):
            return path
    return None


# Multi-layer EXR jobs (Generate output_mode="exr", or the EXR
# companion beside a sequence/video job) keep every pass as a layer
# in exr/frame_####.exr. Relight used to ignore that folder entirely,
# so an EXR-primary job — a first-class output mode — could not be
# previewed or relit at all ("EXR-only jobs cannot be relit yet").
_EXR_LAYERS = {"source": "Source", "alpha": "Alpha", "depth": "Depth",
               "normal": "Normal", "basecolor": "Basecolor",
               "roughness": "Roughness", "metallic": "Metallic",
               "specular": "Specular", "ao": "AO"}
_EXR_SUFFIXES = (("red", "r"), ("green", "g"), ("blue", "b"))


def _exr_files(job_dir):
    folder = os.path.join(job_dir, "exr")
    if not os.path.isdir(folder):
        return []
    return [os.path.join(folder, f)
            for f in sorted(os.listdir(folder), key=natural_key)
            if f.lower().endswith(".exr")]


def _exr_layer_channels(channel_names, name):
    """Channel names carrying pass `name`, in R,G,B order (1-3 of
    them), or [] when the layer is absent. Accepts AMVFX/Beeble
    "<Layer>.red" and the common "<Layer>.R" spelling."""
    layer = _EXR_LAYERS.get(name, name.capitalize()).lower()
    by_suffix = {}
    for chan in channel_names:
        head, dot, suffix = chan.rpartition(".")
        if dot and head.lower() == layer:
            by_suffix[suffix.lower()] = chan
        elif not dot and chan.lower() == layer:
            by_suffix["red"] = chan
    out = []
    for spellings in _EXR_SUFFIXES:
        for spelling in spellings:
            if spelling in by_suffix:
                out.append(by_suffix[spelling])
                break
    return out


# One decoded EXR frame, shared by every pass read of that frame:
# preview reads 9 passes of one index and the render holders advance
# in lockstep, so without this each frame's EXR was decoded 9 times.
_exr_cache = {}


def _read_exr_pass(path, name):
    """Pass `name` from one multi-layer EXR as float32 (H,W,3) in
    [0,1] (single-channel layers broadcast), or None when the layer
    is absent / the file is unreadable (corrupt-slot semantics)."""
    from . import io_utils
    if not io_utils.has_exr():
        return None
    try:
        stat = os.stat(path)
        key = (path, stat.st_mtime_ns, stat.st_size)
    except OSError:
        return None
    layers = _exr_cache.get(key)
    if layers is None:
        try:
            _names, layers = io_utils.read_exr_layers(path)
        except Exception:
            return None
        _exr_cache.clear()
        _exr_cache[key] = layers
    chans = _exr_layer_channels(list(layers), name)
    if not chans:
        return None
    arr = np.stack([layers[c] for c in chans], axis=2)
    if arr.shape[2] == 1:
        arr = np.repeat(arr, 3, axis=2)
    elif arr.shape[2] == 2:
        arr = np.concatenate([arr, arr[:, :, 1:2]], axis=2)
    arr = np.nan_to_num(arr.astype(np.float32),
                        nan=0.0, posinf=1.0, neginf=0.0)
    return np.clip(arr, 0.0, 1.0)


def _exr_pass_count(job_dir, name):
    """EXR frame count when the first EXR carries pass `name`'s
    layer (header check only), else 0."""
    from . import io_utils
    files = _exr_files(job_dir)
    if not files or not io_utils.has_exr():
        return 0
    try:
        channels = io_utils.exr_channel_names(files[0])
    except Exception:
        return 0
    return len(files) if _exr_layer_channels(channels, name) else 0


def job_input_format(job_dir):
    """How the source pass is stored: "sequence" | "video" | "exr"
    | None. Sequence/video win over an EXR companion, matching the
    per-pass read order."""
    if _seq_files(job_dir, "source"):
        return "sequence"
    if _video_path(job_dir, "source"):
        return "video"
    if _exr_pass_count(job_dir, "source"):
        return "exr"
    return None


def _manifest(job_dir):
    try:
        with open(os.path.join(job_dir, "manifest.json")) as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def job_depth_polarity(job_dir):
    """Exported-depth polarity of a job (manifest, else request).

    Pre-v0.221.0 jobs have neither field and are near-white by
    construction. Unknown values read as near-white, never a
    guessed flip."""
    manifest = _manifest(job_dir)
    value = manifest.get("depth_polarity")
    if not value and isinstance(manifest.get("request"), dict):
        value = manifest["request"].get("depth_polarity")
    return value if value in ("near-white", "near-black") \
        else "near-white"


def internal_depth_frame(job_dir, frame):
    """Exported depth frame -> internal 1=near for relight/stage.

    A near-black export flips back here so relighting that job is
    identical to relighting the near-white one; the file on disk
    (and host imports/previews of it) keeps the chosen polarity."""
    if frame is None or job_depth_polarity(job_dir) != "near-black":
        return frame
    from .pipeline import internal_depth
    return internal_depth(frame, "near-black")


def job_fps(job_dir, default=24.0):
    """Effective job fps, sanitised (NaN/inf/<=0/absurd -> default).

    The relit movie must run at the rate the pass movies/sequence
    play at -- the Export FPS when one was set. Pre-v0.185.0
    manifests recorded the source rate in ``fps``, so the rate is
    recovered via pipeline.manifest_fps (exports.fps, else the
    request fingerprint's export_fps, else fps).
    """
    from .pipeline import manifest_fps
    return manifest_fps(_manifest(job_dir), default)


def pass_frame_count(job_dir, name):
    """Frame count WITHOUT decoding frames: sequence file count, else
    the movie header, else the manifest. 0 = pass absent/unknown."""
    files = _seq_files(job_dir, name)
    if files:
        return len(files)
    path = _video_path(job_dir, name)
    if not path:
        return _exr_pass_count(job_dir, name)
    import cv2
    cap = cv2.VideoCapture(path)
    try:
        count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    except Exception:
        count = 0
    finally:
        cap.release()
    if count > 0:
        return count
    try:
        return max(0, int(_manifest(job_dir).get("frames") or 0))
    except (TypeError, ValueError):
        return 0


def _decode(img):
    # Shared depth truth with Generate/Stage (io_utils): float TIFF
    # passes used to load near-black here (scaled by 255), and an
    # unsupported pixel type crashed the preview/render instead of
    # holding its slot as a corrupt frame (None) like other bad files.
    if img is None:
        return None
    from . import io_utils
    try:
        rgb, _alpha, _depth = io_utils.normalise_decoded(img)
    except RuntimeError:
        return None
    return rgb


def read_pass_frame(job_dir, name, index=0):
    """ONE frame of a pass (clamped), decoding only that frame.

    Before v0.119.0 the live preview / preset previews decoded EVERY
    frame of EVERY pass to show frame i -- scrubbing a long job
    re-read the whole job from disk on each slider move."""
    import cv2
    files = _seq_files(job_dir, name)
    if files:
        index = max(0, min(int(index), len(files) - 1))
        return _decode(cv2.imread(files[index], cv2.IMREAD_UNCHANGED))
    path = _video_path(job_dir, name)
    if not path:
        exr = _exr_files(job_dir)
        if not exr:
            return None
        index = max(0, min(int(index), len(exr) - 1))
        return _read_exr_pass(exr[index], name)
    cap = cv2.VideoCapture(path)
    try:
        index = max(0, int(index))
        cap.set(cv2.CAP_PROP_POS_FRAMES, index)
        ok, img = cap.read()
        if not ok or img is None:
            # Seek unsupported/overshot: walk from the start, keeping
            # the last good frame (clamp semantics like sequences).
            cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
            last = None
            for _ in range(index + 1):
                ok, img = cap.read()
                if not ok or img is None:
                    break
                last = img
            img = last
        return _decode(img)
    finally:
        cap.release()


def iter_pass_frames_indexed(job_dir, name):
    """Yield (index, frame_or_None, path_or_None) per frame slot.

    A corrupt/unreadable sequence file yields frame=None AT ITS OWN
    INDEX instead of being silently skipped: skipping shifted every
    later frame one slot earlier, so source and passes fell out of
    alignment and the render renumbered without any warning."""
    import cv2
    files = _seq_files(job_dir, name)
    if files:
        for i, fn in enumerate(files):
            yield i, _decode(cv2.imread(fn, cv2.IMREAD_UNCHANGED)), fn
        return
    path = _video_path(job_dir, name)
    if not path:
        for i, fn in enumerate(_exr_files(job_dir)):
            yield i, _read_exr_pass(fn, name), fn
        return
    cap = cv2.VideoCapture(path)
    try:
        i = 0
        while True:
            ok, img = cap.read()
            if not ok or img is None:
                break
            yield i, _decode(img), path
            i += 1
    finally:
        cap.release()


def iter_pass_frames(job_dir, name):
    """Yield readable pass frames one at a time (bounded memory).
    Corrupt sequence slots are skipped here; alignment-sensitive
    callers must use iter_pass_frames_indexed."""
    for _i, frame, _path in iter_pass_frames_indexed(job_dir, name):
        if frame is not None:
            yield frame


def _read_pass_frames(job_dir, name):
    frames = list(iter_pass_frames(job_dir, name))
    return frames or None


class _HoldLast:
    """Iterator wrapper: a shorter pass holds its last frame (the old
    min(i, len-1) semantics) without holding every frame in memory."""

    def __init__(self, job_dir, name):
        self.name = name
        self._it = iter_pass_frames_indexed(job_dir, name)
        self.last = None
        self.exhausted = False
        self.corrupt = []  # [(index, path)] unreadable slots held over

    def frame(self):
        if not self.exhausted:
            try:
                index, frame, path = next(self._it)
            except StopIteration:
                self.exhausted = True
            else:
                if frame is None:
                    self.corrupt.append((index, path, self.last is not None))
                else:
                    self.last = frame
        return self.last


_RELIT_VIDEO_EXTS = (".mp4", ".mov", ".mkv", ".webm")

# --- relight revert snapshots (research #11) -----------------------
# Re-rendering a relight used to destroy the previous look: publish
# replaced relit/ (or relit.<container>) and relight_settings.json
# with no way back. Before a publish overwrites anything, the
# previous output + its relight_settings.json are copied into
# <out>/relight_snapshots/v<N>/ (relit/ frames and/or relit.<ext>
# inside, plus snapshot.json describing them). revert_relight()
# restores a snapshot (latest by default); it snapshots the current
# output first, so reverting again redoes -- nothing is ever lost
# by reverting. Only the newest _SNAPSHOT_KEEP versions are kept
# (frames are big); older ones are pruned after a new snapshot.
SNAPSHOT_DIRNAME = "relight_snapshots"
_SNAPSHOT_KEEP = 10
_SNAPSHOT_RE = re.compile(r"^v(\d+)$")


def _relit_output_files(out_dir):
    """(sequence frame basenames, video basenames) of the current
    relit output in out_dir. Frame files only -- notes the user
    keeps in relit/ are not output and are never snapshotted,
    moved or deleted. Symlinked files/folders are not followed."""
    frames, videos, exr_frames = [], [], []
    relit_dir = os.path.join(out_dir, "relit")
    if os.path.isdir(relit_dir) and not os.path.islink(relit_dir):
        for fn in sorted(os.listdir(relit_dir), key=natural_key):
            path = os.path.join(relit_dir, fn)
            if fn.startswith("frame_") and \
                    fn.lower().endswith(_SEQ_EXTS) and \
                    os.path.isfile(path) and not os.path.islink(path):
                frames.append(fn)
    for ext in _RELIT_VIDEO_EXTS:
        path = os.path.join(out_dir, "relit" + ext)
        if os.path.isfile(path) and not os.path.islink(path):
            videos.append("relit" + ext)
    # The also-EXR companion lives in relit_exr/, NOT Generate's
    # exr/: sharing that folder overwrote the Generate companion
    # frame-for-frame and left stale frames outside a work area
    # mixed into one sequence (v0.290.0).
    exr_dir = os.path.join(out_dir, "relit_exr")
    if os.path.isdir(exr_dir) and not os.path.islink(exr_dir):
        for fn in sorted(os.listdir(exr_dir), key=natural_key):
            path = os.path.join(exr_dir, fn)
            if fn.startswith("frame_") and \
                    fn.lower().endswith(".exr") and \
                    os.path.isfile(path) and not os.path.islink(path):
                exr_frames.append(fn)
    return frames, videos, exr_frames


def _snapshot_root(out_dir, create=False):
    root = os.path.join(out_dir, SNAPSHOT_DIRNAME)
    if os.path.islink(root):
        raise RuntimeError(
            f"{root} is a symlink - refusing to snapshot/revert "
            "through it; replace it with a real folder")
    if create:
        os.makedirs(root, exist_ok=True)
    return root


def list_relight_snapshots(out_dir):
    """Snapshot versions available in out_dir, oldest first:
    [{"version": N, "dir": path, "output_mode": ..., "frames": n,
      "videos": [...], "has_settings": bool}, ...]. Folders that
    are not v<N> or are symlinks are ignored, never followed."""
    root = os.path.join(out_dir, SNAPSHOT_DIRNAME)
    if os.path.islink(root) or not os.path.isdir(root):
        return []
    out = []
    for name in os.listdir(root):
        m = _SNAPSHOT_RE.match(name)
        path = os.path.join(root, name)
        if not m or os.path.islink(path) or not os.path.isdir(path):
            continue
        meta = {}
        try:
            with open(os.path.join(path, "snapshot.json")) as f:
                meta = json.load(f)
            if not isinstance(meta, dict):
                meta = {}
        except (OSError, ValueError):
            meta = {}
        frames, videos, exr_frames = _relit_output_files(path)
        out.append({
            "version": int(m.group(1)), "dir": path,
            "output_mode": meta.get("output_mode") or (
                "video" if videos and not frames else "sequence"),
            "frames": len(frames), "videos": videos,
            "exr_frames": len(exr_frames),
            "has_settings": os.path.isfile(
                os.path.join(path, "relight_settings.json")),
        })
    return sorted(out, key=lambda s: s["version"])


def snapshot_previous_relight(out_dir, keep=_SNAPSHOT_KEEP):
    """Copy the current relit output + relight_settings.json in
    out_dir into relight_snapshots/v<N+1>/. Returns the snapshot
    dict (see list_relight_snapshots), or None when there is no
    previous output and no settings record to preserve (first
    render). Built in a temp folder and renamed into place, so a
    failed copy never leaves a half snapshot that revert would
    restore. Raises on copy failure -- callers about to overwrite
    must abort rather than destroy the only copy of the old look.
    """
    import shutil
    import tempfile
    frames, videos, exr_frames = _relit_output_files(out_dir)
    settings_path = os.path.join(out_dir, "relight_settings.json")
    has_settings = os.path.isfile(settings_path) and \
        not os.path.islink(settings_path)
    if not frames and not videos and not exr_frames \
            and not has_settings:
        return None
    root = _snapshot_root(out_dir, create=True)
    existing = list_relight_snapshots(out_dir)
    version = (existing[-1]["version"] + 1) if existing else 1
    tmp = tempfile.mkdtemp(prefix=".snapshot_tmp_", dir=root)
    try:
        if frames:
            os.makedirs(os.path.join(tmp, "relit"))
            for fn in frames:
                shutil.copy2(os.path.join(out_dir, "relit", fn),
                             os.path.join(tmp, "relit", fn))
        for fn in videos:
            shutil.copy2(os.path.join(out_dir, fn),
                         os.path.join(tmp, fn))
        if exr_frames:
            os.makedirs(os.path.join(tmp, "relit_exr"))
            for fn in exr_frames:
                shutil.copy2(os.path.join(out_dir, "relit_exr", fn),
                             os.path.join(tmp, "relit_exr", fn))
        if has_settings:
            shutil.copy2(settings_path,
                         os.path.join(tmp, "relight_settings.json"))
        meta = {"version": version,
                "output_mode": "video" if videos and not frames
                               else "sequence",
                "frames": len(frames), "videos": videos,
                "exr_frames": len(exr_frames),
                "has_settings": has_settings}
        with open(os.path.join(tmp, "snapshot.json"), "w") as f:
            json.dump(meta, f, indent=2)
        dest = os.path.join(root, f"v{version}")
        if os.path.lexists(dest):  # raced another snapshot
            raise RuntimeError(
                f"snapshot {dest} already exists - retry the render")
        os.replace(tmp, dest)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    # Prune oldest beyond keep (never the one just written).
    if keep and keep > 0:
        snaps = list_relight_snapshots(out_dir)
        for old in snaps[:-keep]:
            if old["version"] != version:
                shutil.rmtree(old["dir"], ignore_errors=True)
    return {"version": version,
            "dir": os.path.join(root, f"v{version}"),
            "output_mode": meta["output_mode"],
            "frames": len(frames), "videos": videos,
            "exr_frames": len(exr_frames),
            "has_settings": has_settings}


def revert_relight(out_dir, version=None):
    """Restore a relight snapshot (latest, or `version`) as the
    current relit output + relight_settings.json in out_dir.

    The current output is snapshotted first (returned as
    "replaced_snapshot"), so reverting again redoes the look just
    replaced. The snapshot is validated (files present, no
    symlinks) and staged before anything current is touched; a
    snapshot with no settings record restores that too (the
    current relight_settings.json is removed, matching the legacy
    state it came from). Non-frame files in relit/ are untouched.
    Returns a record dict; raises RuntimeError when there is no
    snapshot to restore."""
    import shutil
    import tempfile
    snaps = list_relight_snapshots(out_dir)
    if version is not None:
        if isinstance(version, bool) or not isinstance(version, int) \
                or version < 1:
            raise ValueError(
                f"snapshot version must be a positive integer, "
                f"got {version!r}")
        snaps = [s for s in snaps if s["version"] == version]
    if not snaps:
        raise RuntimeError(
            f"no relight snapshot to revert to in {out_dir}"
            + (f" (version {version})" if version else "")
            + " - snapshots are taken automatically before a "
              "re-render overwrites the previous relit output")
    target = snaps[-1]
    frames, videos, exr_frames = _relit_output_files(target["dir"])
    settings_src = os.path.join(target["dir"],
                                "relight_settings.json")
    has_settings = os.path.isfile(settings_src) and \
        not os.path.islink(settings_src)
    if not frames and not videos and not exr_frames \
            and not has_settings:
        raise RuntimeError(
            f"relight snapshot v{target['version']} in "
            f"{target['dir']} is empty - nothing to restore")
    # Stage the restore FIRST, then snapshot the look being
    # replaced: snapshotting prunes to the newest _SNAPSHOT_KEEP,
    # so with a full snapshot shelf reverting to the oldest
    # snapshot created a new one, pruned the target, and then
    # failed staging from a folder it had just deleted -- the
    # revert destroyed the very look it was asked to restore.
    # Staging first makes the target's bytes safe before any
    # prune can run; revert must never destroy a render.
    stage = tempfile.mkdtemp(prefix=".relit_revert_", dir=out_dir)
    try:
        if frames:
            os.makedirs(os.path.join(stage, "relit"))
            for fn in frames:
                shutil.copy2(os.path.join(target["dir"], "relit", fn),
                             os.path.join(stage, "relit", fn))
        for fn in videos:
            shutil.copy2(os.path.join(target["dir"], fn),
                         os.path.join(stage, fn))
        if exr_frames:
            os.makedirs(os.path.join(stage, "relit_exr"))
            for fn in exr_frames:
                shutil.copy2(
                    os.path.join(target["dir"], "relit_exr", fn),
                    os.path.join(stage, "relit_exr", fn))
        if has_settings:
            shutil.copy2(settings_src,
                         os.path.join(stage, "relight_settings.json"))
        replaced = snapshot_previous_relight(out_dir)
        # Publish exclusive, like a render: drop current frames /
        # movies the snapshot does not contain.
        cur_frames, cur_videos, cur_exr = \
            _relit_output_files(out_dir)
        relit_dir = os.path.join(out_dir, "relit")
        if frames:
            os.makedirs(relit_dir, exist_ok=True)
            for fn in frames:
                os.replace(os.path.join(stage, "relit", fn),
                           os.path.join(relit_dir, fn))
        for fn in cur_frames:
            if fn not in frames:
                os.remove(os.path.join(relit_dir, fn))
        for fn in videos:
            os.replace(os.path.join(stage, fn),
                       os.path.join(out_dir, fn))
        for fn in cur_videos:
            if fn not in videos:
                os.remove(os.path.join(out_dir, fn))
        exr_dir = os.path.join(out_dir, "relit_exr")
        if exr_frames:
            os.makedirs(exr_dir, exist_ok=True)
            for fn in exr_frames:
                os.replace(os.path.join(stage, "relit_exr", fn),
                           os.path.join(exr_dir, fn))
        for fn in cur_exr:
            if fn not in exr_frames:
                os.remove(os.path.join(exr_dir, fn))
        settings_dst = os.path.join(out_dir, "relight_settings.json")
        if has_settings:
            os.replace(os.path.join(stage, "relight_settings.json"),
                       settings_dst)
        elif os.path.isfile(settings_dst) and \
                not os.path.islink(settings_dst):
            os.remove(settings_dst)
    finally:
        shutil.rmtree(stage, ignore_errors=True)
    return {"reverted_to_version": target["version"],
            "snapshot_dir": target["dir"],
            "output_mode": "video" if videos and not frames
                           else "sequence",
            "frames": len(frames), "videos": videos,
            "exr_frames": len(exr_frames),
            "has_settings": has_settings,
            "replaced_snapshot": replaced,
            "snapshots": [s["version"] for s in
                          list_relight_snapshots(out_dir)]}


def clean_frame_range(frame_range, count=None):
    """Validate a render work area: (start, end) inclusive.

    ``None`` = whole job. Accepts a [start, end] pair or a
    {"start":…, "end":…} dict (API/UI shape); end may be None
    for "to the last frame". Returns (start, end_or_None,
    warnings). An end past the job clamps to the last frame
    with a warning when ``count`` is known; a start past the
    end of the job, a reversed range, or non-integer frames
    raise ValueError naming the fix -- a work area must never
    silently render the whole clip (or nothing).
    """
    if frame_range is None:
        return 0, None, []
    if isinstance(frame_range, dict):
        start = frame_range.get("start", 0)
        end = frame_range.get("end")
    elif isinstance(frame_range, (list, tuple)) and \
            len(frame_range) == 2:
        start, end = frame_range
    else:
        raise ValueError(
            "frame_range must be [start, end] or "
            f"{{'start':…, 'end':…}}, got {frame_range!r}")
    def _whole(value, name):
        if isinstance(value, bool) or \
                not isinstance(value, (int, float)) or \
                value != value or value in (float("inf"),
                                            float("-inf")) or \
                int(value) != value:
            raise ValueError(
                f"work area {name} must be a whole frame "
                f"number, got {value!r}")
        return int(value)
    start = _whole(start if start is not None else 0, "start")
    if start < 0:
        raise ValueError(
            f"work area start {start} is before frame 0")
    warnings = []
    if end is not None:
        end = _whole(end, "end")
        if end < start:
            raise ValueError(
                f"work area end (frame {end + 1}) is before "
                f"its start (frame {start + 1}) -- set the "
                "out point at or after the in point")
    if count:
        if start >= count:
            raise ValueError(
                f"work area starts at frame {start + 1} but "
                f"the job has only {count} frame(s) -- move "
                "the in point inside the clip")
        if end is not None and end >= count:
            warnings.append(
                f"work area end frame {end + 1} is past the "
                f"job's {count} frame(s); clamped to frame "
                f"{count}")
            end = count - 1
    return start, end, warnings


def relight_job(job_dir, out_dir=None, settings=None, preset=None,
                progress=None, output_mode="sequence",
                cancel_event=None, image_format="png",
                video_container="mp4", video_codec="h264",
                video_crf=18, output_options=None, also_exr=False,
                export_fps=0, encode_preset="medium",
                frame_range=None):
    """Relight every frame of an AMVFX job folder, streaming.

    Exclusive primary output (same rule as Generate): output_mode
    "sequence" writes <out>/relit/frame_%04d.<ext> only (PNG/JPEG/
    16-bit TIFF via image_format); "video" writes
    <out>/relit.<container> only (temp frames are removed, never
    left as a second export), encoded with the same container/codec
    matrix + CRF rules as Generate's Output Module -- ProRes MOV for
    an editing intermediate, VP9 WebM, H.264/H.265 MP4/MOV/MKV.
    Invalid combinations are refused before any frame renders or
    the previous render is touched. A single-frame job forces
    sequence. Before
    v0.119.0 both were written, at a hardcoded 24 fps regardless of
    the job's real fps, with every pass frame held in memory.
    Writes relight_settings.json so the look is reproducible.

    The render is published atomically: frames (and the encoded
    video) are built in a temp folder inside out_dir and only moved
    over the previous render once every frame succeeded. Before
    this, a cancelled/failed sequence render overwrote the first
    frames of the previous good render in place, leaving a mixed
    old/new sequence that relight_settings.json still described as
    the old look, and a failed video encode truncated relit.mp4.
    """
    import shutil
    import tempfile

    from . import io_utils, output_module
    # Output Module validation first: an impossible container/codec
    # pair (or a bool/huge CRF from an API body) must fail before
    # rendering, not inside ffmpeg after every frame is relit.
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
    out_opts = output_module.validate_options(output_options)
    if not isinstance(also_exr, bool):
        raise ValueError("also_exr must be true or false")
    seq_ext = output_module.IMAGE_SPECS[image_format]["ext"]
    mode = str(output_mode or "sequence").lower()
    if mode not in ("sequence", "video"):
        raise ValueError(
            f"relight output_mode must be 'sequence' or 'video', "
            f"got {output_mode!r}")
    if preset and settings is None:
        settings = preset_settings(preset)
    settings = settings or RelightSettings()
    out_dir = out_dir or job_dir
    count = pass_frame_count(job_dir, "source")
    if not count and read_pass_frame(job_dir, "source", 0) is None:
        if _exr_files(job_dir) and not io_utils.has_exr():
            raise RuntimeError(
                f"{job_dir} is a multi-layer EXR job but the OpenEXR "
                "package is not available - install OpenEXR (Models "
                "tab / pip install OpenEXR), then relight again")
        raise RuntimeError(
            f"no source sequence, source video or multi-layer EXR "
            f"in {job_dir} - generate passes first")
    # Work area (bundle 24): render only frames start..end
    # (inclusive, original indices kept in sequence names so
    # the partial render still aligns with the job). Light
    # animation still interpolates over the WHOLE job, so a
    # work-area render matches the same frames of a full one.
    range_start, range_end, range_warnings = \
        clean_frame_range(frame_range, count or None)
    range_total = (min(range_end, count - 1) - range_start + 1
                   if count and range_end is not None else
                   count - range_start if count else None)
    warnings = list(range_warnings)
    if frame_range is not None:
        warnings.append(
            f"work area: rendering frames {range_start + 1}"
            + (f"-{range_end + 1}" if range_end is not None
               else "-end")
            + (f" of {count}" if count else "")
            + " (sequence names keep original frame numbers)")
    # Settings the caller had to clamp/fall back (imported preset,
    # API body, --set overrides) belong in the render record and
    # its warnings: the settings file used to describe the cleaned
    # values as if they were the ones asked for.
    adjustments = list(getattr(settings, "adjustments", []) or [])
    warnings += [f"settings adjusted: {note}" for note in adjustments]
    if mode == "sequence" and image_format == "jpeg":
        warnings.append(
            "JPEG sequence is lossy 8-bit with no alpha: fine for "
            "previews, use PNG or 16-bit TIFF for compositing")
    if mode == "video" and video_codec == "prores":
        warnings.append(
            "ProRes quality is fixed by profile; the CRF setting "
            "does not apply")
    if mode == "video" and (count == 1 or range_total == 1):
        mode = "sequence"
        warnings.append("single-frame " +
                        ("work area" if range_total == 1
                         and count != 1 else "job") +
                        ": video output forced to "
                        "image sequence")
    # Context validation with the FINAL mode (a single-frame job
    # forced to sequence is judged as a sequence) and the passes
    # the job actually has: JPEG+16-bit, channels without an alpha
    # pass, hardware+VP9/ProRes and mode-irrelevant options fail
    # before any frame renders, not at export.
    available_passes = [name for name in PASS_NAMES
                        if pass_frame_count(job_dir, name)]
    out_opts = output_module.validate_options(
        output_options, mode=mode,
        image_format=image_format if mode == "sequence" else None,
        codec=video_codec if mode == "video" else None,
        passes=available_passes, exr_companion=also_exr)
    fps = float(export_fps) if export_fps else job_fps(job_dir)
    if not 0 < fps <= 240:
        raise ValueError("export_fps must be in (0, 240]")
    os.makedirs(out_dir, exist_ok=True)
    relit_dir = os.path.join(out_dir, "relit")
    video_path = os.path.join(out_dir, f"relit.{video_container}")
    previous_output = (
        any(os.path.isfile(os.path.join(out_dir, "relit" + ext))
            for ext in _RELIT_VIDEO_EXTS)
        or (os.path.isdir(relit_dir) and any(
            fn.startswith("frame_") and fn.lower().endswith(_SEQ_EXTS)
            for fn in os.listdir(relit_dir))))
    # Revert snapshot (research #11): taken at publish time, after
    # the new render has fully succeeded and immediately before it
    # overwrites the previous output/settings -- a cancelled or
    # failed render snapshots nothing (nothing was replaced), and
    # a snapshot failure aborts the publish with the previous
    # render still intact. First render: no snapshot.
    previous_snapshot = [None]

    def ensure_snapshot():
        if previous_snapshot[0] is None:
            previous_snapshot[0] = snapshot_previous_relight(out_dir)
        return previous_snapshot[0]

    # Always render into a temp folder; publish on success only, so
    # cancel/failure leaves the previous render byte-identical.
    tmp_dir = tempfile.mkdtemp(prefix=".relit_tmp_", dir=out_dir)
    work_dir = tmp_dir
    pass_counts = {name: pass_frame_count(job_dir, name)
                   for name in PASS_NAMES if name != "source"}
    passes = {name: _HoldLast(job_dir, name)
              for name, n in pass_counts.items() if n}
    if count:
        for name, n in pass_counts.items():
            if n and n < count:
                warnings.append(
                    f"{name} pass has {n} frame(s) vs {count} source "
                    f"frame(s): its last frame is held for the rest")
            elif n > count:
                warnings.append(
                    f"{name} pass has {n} frame(s) vs {count} source "
                    f"frame(s): extra frames are ignored")
    corrupt = []
    used = derived = None
    done = 0
    last_index = None
    published_names = []
    exr_written = False
    skipped_frames = 0
    skipped_rejected = 0
    try:
        last_src = None
        for i, src, src_path in iter_pass_frames_indexed(
                job_dir, "source"):
            if range_end is not None and i > range_end:
                break
            if i < range_start:
                # Advance every pass holder so held-last
                # semantics land on the right frame, and keep
                # last_src for a corrupt first work-area frame.
                if src is not None:
                    last_src = src
                for holder in passes.values():
                    holder.frame()
                continue
            if src is None:
                corrupt.append({"pass": "source", "index": i,
                                "file": src_path})
                if last_src is None:
                    raise RuntimeError(
                        f"source frame {i} is unreadable/corrupt "
                        f"({src_path}) and no earlier frame can be "
                        "held - re-generate or remove that file, "
                        "then relight again")
                warnings.append(
                    f"source frame {i} unreadable "
                    f"({os.path.basename(src_path or '')}): previous "
                    "frame held so passes stay aligned")
                src = last_src
            else:
                last_src = src
            if cancel_event is not None and cancel_event.is_set():
                from .pipeline import CancelledError
                raise CancelledError(
                    f"relight cancelled at frame {i + 1}")
            frame_passes = {}
            for name, holder in passes.items():
                arr = holder.frame()
                if arr is None:
                    continue
                if arr.shape[:2] != src.shape[:2]:
                    import cv2
                    arr = cv2.resize(arr, (src.shape[1], src.shape[0]))
                if name == "depth":
                    arr = internal_depth_frame(job_dir, arr)
                frame_passes[name] = arr
            total = count or (i + 1)
            frame_settings = interpolated_settings(
                settings, i / (total - 1) if total > 1 else 0.0)
            img, comp = relight_frame(src, frame_passes, frame_settings,
                                      return_components=True,
                                      frame_index=i)
            used, derived = comp["used_passes"], comp["derived"]
            frame_no = i + out_opts["starting_frame"]
            alpha_arr = frame_passes.get("alpha")
            if also_exr and io_utils.has_exr():
                exr_passes = {"relit": img, "source": src}
                for _n in PASS_NAMES:
                    if _n in frame_passes:
                        exr_passes[_n] = frame_passes[_n]
                # Crop/resize apply to the EXR companion too;
                # channels do not (every pass is its own layer).
                if any(out_opts[k] for k in (
                        "crop_top", "crop_bottom", "crop_left",
                        "crop_right", "resize_width",
                        "resize_height", "resize_percent")):
                    exr_passes = {
                        k: output_module.transform_frame(
                            v, alpha_arr,
                            {**out_opts, "channels": "rgb"})
                        for k, v in exr_passes.items()}
                io_utils.write_multilayer_exr(
                    os.path.join(work_dir, "exr",
                                 f"frame_{frame_no:04d}.exr"),
                    exr_passes, depth=out_opts["exr_depth"],
                    compression=out_opts["exr_compression"])
            if mode == "video":
                io_utils.save_image(
                    os.path.join(work_dir, f"frame_{frame_no:04d}.png"),
                    output_module.transform_frame(
                        img, alpha_arr,
                        {**out_opts, "channels": "rgb"}), "png")
            else:
                dest = os.path.join(
                    work_dir, f"frame_{frame_no:04d}{seq_ext}")
                existing = os.path.join(
                    relit_dir, f"frame_{frame_no:04d}{seq_ext}")
                copied = False
                if out_opts["skip_existing"] and \
                        os.path.isfile(existing) and \
                        os.path.getsize(existing) > 0:
                    # Reuse only a frame whose dimensions match
                    # the current transform; corrupt/wrong-size
                    # frames regenerate instead of being copied
                    # into the new render.
                    import cv2
                    prev = cv2.imread(existing,
                                      cv2.IMREAD_UNCHANGED)
                    want = output_module.output_dimensions(
                        img.shape[1], img.shape[0], out_opts)
                    if prev is not None and \
                            (prev.shape[1], prev.shape[0]) == want:
                        shutil.copy2(existing, dest)
                        copied = True
                        skipped_frames += 1
                    else:
                        skipped_rejected += 1
                if not copied:
                    io_utils.save_image(
                        dest,
                        output_module.transform_frame(
                            img, alpha_arr, out_opts),
                        fmt=image_format,
                        quality=out_opts["jpeg_quality"],
                        depth=out_opts["depth"],
                        png_compression=out_opts["png_compression"])
            done += 1
            last_index = i
            if mode == "sequence":
                published_names.append(
                    f"frame_{frame_no:04d}{seq_ext}")
            if progress:
                total_frames = range_total or done
                progress(
                    f"Relighting frame {done}/{total_frames}"
                    + (f" (job frame {i + 1})"
                       if frame_range is not None else ""),
                    done / total_frames if total_frames
                    else None)
        for name, holder in passes.items():
            for index, path, held in holder.corrupt:
                if index < range_start or (
                        range_end is not None
                        and index > range_end):
                    continue  # outside the work area
                corrupt.append({"pass": name, "index": index,
                                "file": path})
                warnings.append(
                    f"{name} frame {index} unreadable "
                    f"({os.path.basename(path or '')}): "
                    + ("previous frame held" if held else
                       "no earlier frame to hold, pass derived "
                       "for that frame"))
        if not done:
            raise RuntimeError(
                f"no readable source frames in {job_dir}")
        if count and frame_range is None and done != count:
            # The header/manifest count disagreed with the frames
            # actually decoded (truncated movie, stale manifest):
            # the record must say so instead of implying the
            # header count was rendered.
            warnings.append(
                f"source frame count mismatch: header/manifest "
                f"said {count} frame(s) but {done} were decoded "
                f"and rendered")
        if mode == "video":
            tmp_video = os.path.join(
                work_dir, f"relit.{video_container}")
            encode_opts = dict(out_opts)
            if range_start:
                # Temp frames keep original numbers; tell
                # ffmpeg where the sequence starts.
                encode_opts["starting_frame"] = (
                    out_opts["starting_frame"] + range_start)
            if not io_utils.encode_video(
                    work_dir, tmp_video, fps,
                    container=video_container, codec=video_codec,
                    crf=video_crf, preset=encode_preset or "medium",
                    options=encode_opts):
                raise RuntimeError(
                    "relight video encode failed: "
                    f"{io_utils.last_encode_error()} - the previous "
                    "render was left untouched; retry as sequence")
            # Publish, then exclusive: drop a previous sequence
            # render's frames and any previous relit movie in a
            # different container. Snapshot the previous look
            # first (revert); failure aborts before any overwrite.
            ensure_snapshot()
            os.replace(tmp_video, video_path)
            for ext in _RELIT_VIDEO_EXTS:
                other = os.path.join(out_dir, "relit" + ext)
                if other != video_path and os.path.isfile(other):
                    os.remove(other)
            if os.path.isdir(relit_dir):
                for fn in os.listdir(relit_dir):
                    if fn.startswith("frame_") and \
                            fn.lower().endswith(_SEQ_EXTS):
                        os.remove(os.path.join(relit_dir, fn))
        else:
            # Publish the finished sequence over the previous one,
            # then exclusive + no stale tail: remove frame files
            # this render did not produce (any sequence extension)
            # and a previous video render. Non-frame files the user
            # keeps in relit/ are untouched. Snapshot the previous
            # look first (revert); failure aborts before overwrite.
            ensure_snapshot()
            os.makedirs(relit_dir, exist_ok=True)
            published = set()
            for fn in published_names:
                os.replace(os.path.join(work_dir, fn),
                           os.path.join(relit_dir, fn))
                published.add(fn)
            for fn in os.listdir(relit_dir):
                if fn.startswith("frame_") and \
                        fn.lower().endswith(_SEQ_EXTS) and \
                        fn not in published:
                    os.remove(os.path.join(relit_dir, fn))
            for ext in _RELIT_VIDEO_EXTS:
                stale = os.path.join(out_dir, "relit" + ext)
                if os.path.isfile(stale):
                    os.remove(stale)
        # Also-EXR companion: its OWN relit_exr/ folder, published
        # exclusively. It used to merge into Generate's exr/,
        # overwriting that companion and leaving stale frames
        # outside a work area in the same sequence. A render
        # without the companion removes the previous one (it
        # described the previous look; the snapshot above keeps
        # it recoverable), like the sequence/video exclusivity.
        exr_dest = os.path.join(out_dir, "relit_exr")
        exr_written = False
        if also_exr and io_utils.has_exr():
            exr_src = os.path.join(work_dir, "exr")
            if os.path.isdir(exr_src):
                os.makedirs(exr_dest, exist_ok=True)
                published_exr = set()
                for fn in os.listdir(exr_src):
                    os.replace(os.path.join(exr_src, fn),
                               os.path.join(exr_dest, fn))
                    published_exr.add(fn)
                for fn in os.listdir(exr_dest):
                    if fn.startswith("frame_") and \
                            fn.lower().endswith(".exr") and \
                            fn not in published_exr:
                        os.remove(os.path.join(exr_dest, fn))
                exr_written = bool(published_exr)
        else:
            if also_exr:
                warnings.append("OpenEXR not available; also-EXR "
                                "companion was not written")
            stale_exr = 0
            if os.path.isdir(exr_dest) and \
                    not os.path.islink(exr_dest):
                for fn in os.listdir(exr_dest):
                    if fn.startswith("frame_") and \
                            fn.lower().endswith(".exr"):
                        os.remove(os.path.join(exr_dest, fn))
                        stale_exr += 1
            if stale_exr:
                warnings.append(
                    f"removed {stale_exr} previous also-EXR "
                    "frame(s) from relit_exr/ (this render wrote "
                    "no EXR companion; the previous look's "
                    "companion is in its revert snapshot)")
        if mode == "video":
            note = io_utils.last_encode_note()
            if note and note not in warnings:
                warnings.append(note)
        if skipped_frames:
            warnings.append(
                f"skip_existing reused {skipped_frames} existing "
                "relit frame(s); they may predate the current "
                "settings (only dimensions were verified)")
        if skipped_rejected:
            warnings.append(
                f"skip_existing found {skipped_rejected} existing "
                "relit frame(s) with wrong dimensions or corrupt "
                "data; those frames were re-rendered")
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
    # Audio passthrough (bundle 18): a video render carries the
    # job source movie's audio; a sequence is silent by design.
    # Either way the record names it.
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
    if mode == "video" and \
            audio_record["note"] not in warnings:
        warnings.append("audio: " + audio_record["note"])
    record = {"preset": preset, "settings": settings.to_dict(),
              "audio": audio_record,
              "adjustments": adjustments,
              "animated": bool(clean_animation(settings.animation)),
              "used_passes": used, "derived": derived,
              "frames": done, "fps": fps, "output_mode": mode,
              "frame_range": (
                  {"start": range_start,
                   "end": last_index} if frame_range
                  is not None else None),
              "image_format": image_format,
              "video_container": video_container,
              "video_codec": video_codec, "video_crf": video_crf,
              "output_options": out_opts, "also_exr": also_exr,
              "also_exr_written": exr_written,
              "relit_exr_dir": (os.path.join(out_dir, "relit_exr")
                                if exr_written else None),
              "skipped_frames": skipped_frames,
              "skipped_rejected": skipped_rejected,
              "output_published": True,
              "previous_output_replaced": previous_output,
              "previous_snapshot": previous_snapshot[0],
              "warnings": warnings,
              "integrity": {
                  "input_format": job_input_format(job_dir),
                  "source_frames": count,
                  "pass_frame_counts": pass_counts,
                  "corrupt_frames": corrupt},
              "relit_dir": relit_dir if mode == "sequence" else None,
              "first_frame": (os.path.join(
                                  relit_dir, published_names[0])
                              if mode == "sequence"
                              and published_names else None),
              "relit_video": video_path if mode == "video" else None,
              "relit_mp4": (video_path if mode == "video"
                            and video_container == "mp4" else None)}
    # Atomic settings write too: a crash mid-dump must not leave a
    # truncated relight_settings.json describing neither render.
    fd, tmp_settings = tempfile.mkstemp(
        prefix=".relight_settings_", suffix=".tmp", dir=out_dir)
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(record, f, indent=2)
        os.replace(tmp_settings,
                   os.path.join(out_dir, "relight_settings.json"))
    except BaseException:
        if os.path.exists(tmp_settings):
            os.remove(tmp_settings)
        raise
    return record

def apply_overrides(settings, overrides):
    """Apply 'key.intensity=2' / 'cel_steps=3' style overrides in place.

    Values go through the same cleaning/range-clamping as imported
    settings JSON (a raw setattr let --set depth_gamma=-1 crash the
    render and --set key.intensity=1e308 write NaN pixels); every
    clamp is recorded in settings.adjustments.
    """
    if isinstance(overrides, (str, bytes)) or (
            overrides is not None
            and not isinstance(overrides, (list, tuple))):
        # A bare string iterated character by character and failed
        # with a confusing per-character error.
        raise ValueError(
            f"overrides must be a list of name=value strings, "
            f"got {overrides!r:.60}")
    # alpha_bypass is an alias for composite_alpha=False (same as
    # from_dict); an explicit composite_alpha override anywhere in
    # the list wins over it, with the adjustment noted.
    explicit_composite = any(
        isinstance(item, str)
        and item.split("=", 1)[0].strip() == "composite_alpha"
        for item in overrides or [])
    for item in overrides or []:
        if not isinstance(item, str) or "=" not in item:
            raise ValueError(f"override needs name=value, got {item!r}")
        path, raw = item.split("=", 1)
        parts = path.strip().split(".")
        try:
            value = json.loads(raw)
        except Exception:
            value = raw
        if parts == ["alpha_bypass"]:
            if not isinstance(value, bool):
                settings.adjustments.append(
                    f"alpha_bypass {value!r:.60} is not true/false; "
                    "ignored")
            elif explicit_composite:
                settings.adjustments.append(
                    "alpha_bypass ignored; explicit "
                    "composite_alpha wins")
            else:
                settings.composite_alpha = not value
            continue
        if len(parts) == 2:
            light = settings.light(parts[0])
            if parts[1] not in Light.__dataclass_fields__ \
                    or parts[1] == "name":
                raise ValueError(f"unknown light setting {path!r}")
            setattr(light, parts[1], _clean_light_field(
                parts[1], value, getattr(light, parts[1]),
                settings.adjustments, label=path.strip()))
        elif len(parts) == 1 and parts[0] == "animation":
            settings.animation = clean_animation(
                value, settings.adjustments)
        elif len(parts) == 1 and parts[0] == "overlays":
            settings.overlays = clean_overlays(
                value, settings.adjustments)
        elif len(parts) == 1 and parts[0] in \
                RelightSettings.__dataclass_fields__ \
                and parts[0] not in ("lights", "adjustments"):
            setattr(settings, parts[0], _clean_setting(
                parts[0], value, getattr(settings, parts[0]),
                settings.adjustments))
        else:
            raise ValueError(f"unknown relight setting {path!r}")
    return settings


def preset_previews(job_dir, out_dir=None, max_width=384,
                    progress=None, cancel_event=None):
    """Render EVERY preset on frame 1 of the user's own clip/job.

    This is what the preset picker shows: not stock example images,
    but exactly how THIS clip will look if that preset is pressed.
    Writes <out>/preset_previews/<preset>.png and returns a list of
    {"preset", "label", "path", "used_passes", "derived",
    "warnings"} in preset_names() order. A pass that exists but is
    unreadable on frame 1, or had to be resized to the source, is
    named in warnings instead of silently degrading every preview.
    One preset failing to render/save does not kill the rest: the
    successes are written (and indexed) and the failure is raised
    naming the preset(s) that failed.
    """
    from . import io_utils
    if max_width is not None:
        if isinstance(max_width, bool) or not isinstance(
                max_width, (int, float, np.integer)) \
                or not math.isfinite(max_width) \
                or int(max_width) != max_width or max_width < 0:
            raise ValueError(
                f"max_width must be a non-negative integer or "
                f"None, got {max_width!r}")
        max_width = int(max_width) or None
    out_dir = out_dir or job_dir
    source = read_pass_frame(job_dir, "source", 0)
    if source is None:
        raise RuntimeError(
            f"no readable source pass in {job_dir} - generate "
            "passes first (sequence, video or multi-layer EXR "
            "output mode), or repair the job's source frames")
    passes = {}
    warnings = []
    for name in PASS_NAMES:
        if name == "source":
            continue
        frame = read_pass_frame(job_dir, name, 0)
        if frame is not None:
            passes[name] = (internal_depth_frame(job_dir, frame)
                            if name == "depth" else frame)
        elif pass_frame_count(job_dir, name):
            warnings.append(
                f"{name} pass frame 1 is unreadable/corrupt; "
                "previews derive it instead")
    src = source
    for name, arr in list(passes.items()):
        if arr.shape[:2] != src.shape[:2]:
            import cv2
            warnings.append(
                f"{name} pass is {arr.shape[1]}x{arr.shape[0]} "
                f"vs source {src.shape[1]}x{src.shape[0]}; "
                "resized for previews")
            passes[name] = cv2.resize(arr, (src.shape[1], src.shape[0]))
    preview_dir = os.path.join(out_dir, "preset_previews")
    os.makedirs(preview_dir, exist_ok=True)
    results = []
    failures = []
    names = preset_names()
    for i, name in enumerate(names):
        if cancel_event is not None and cancel_event.is_set():
            from .pipeline import CancelledError
            raise CancelledError(
                f"preset previews cancelled before preview "
                f"{i + 1}/{len(names)}")
        if progress:
            progress(f"Preset preview {i + 1}/{len(names)}: "
                     f"{preset_label(name)}", (i) / len(names))
        try:
            img, comp = relight_frame(
                src, passes, preset_settings(name),
                return_components=True)
            if max_width and img.shape[1] > max_width:
                import cv2
                img = cv2.resize(img, io_utils.scaled_dimensions(
                    img.shape[1], img.shape[0], max_width))
            path = os.path.join(preview_dir, f"{name}.png")
            io_utils.save_png(path, img)
        except Exception as exc:  # isolate: keep rendering the rest
            failures.append(f"{name}: {exc}")
            continue
        results.append({"preset": name, "label": preset_label(name),
                        "path": path,
                        "used_passes": comp["used_passes"],
                        "derived": comp["derived"],
                        "warnings": list(warnings)})
    # Atomic index write: a crash mid-dump must not leave a
    # truncated preset_previews.json describing neither run.
    import tempfile
    fd, tmp_index = tempfile.mkstemp(
        prefix=".preset_previews_", suffix=".tmp", dir=preview_dir)
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(results, f, indent=2)
        os.replace(tmp_index,
                   os.path.join(preview_dir, "preset_previews.json"))
    except BaseException:
        if os.path.exists(tmp_index):
            os.remove(tmp_index)
        raise
    if failures:
        raise RuntimeError(
            f"{len(failures)} of {len(names)} preset previews "
            f"failed ({'; '.join(failures)}); the other "
            f"{len(results)} were written to {preview_dir}")
    if progress:
        progress("Preset previews done", 1.0)
    return results
