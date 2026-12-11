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
import os
from dataclasses import asdict, dataclass, field, replace

import numpy as np

from . import geometry

PASS_NAMES = ("source", "alpha", "depth", "normal", "basecolor",
              "roughness", "metallic", "specular", "ao")


def hex_to_rgb(value):
    """'#ff8800' / 'ff8800' / (r,g,b) floats -> (r,g,b) floats in [0,1]."""
    if isinstance(value, (list, tuple)):
        if len(value) != 3:
            raise ValueError(f"colour needs 3 channels, got {value!r}")
        out = tuple(float(c) for c in value)
        if not all(math.isfinite(c) for c in out):
            raise ValueError(f"colour channels must be finite, got {value!r}")
        return tuple(float(np.clip(c, 0.0, 1.0)) for c in out)
    s = str(value).strip().lstrip("#")
    if len(s) == 3:
        s = "".join(c * 2 for c in s)
    if len(s) != 6:
        raise ValueError(f"bad hex colour: {value!r}")
    try:
        return tuple(int(s[i:i + 2], 16) / 255.0 for i in (0, 2, 4))
    except ValueError:
        raise ValueError(f"bad hex colour: {value!r}") from None


def rgb_to_hex(rgb):
    vals = tuple(float(c) for c in rgb)
    if len(vals) != 3 or not all(math.isfinite(c) for c in vals):
        raise ValueError(f"colour needs 3 finite channels, got {rgb!r}")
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
    kind: str = "point"         # point | spot | rim (video light types)
    x: float = 0.0              # drag-in-preview offset, plate units
    y: float = 0.0
    cone_angle: float = 45.0    # spot cone half-angle, degrees
    cone_softness: float = 0.4

    def position(self):
        az, el = math.radians(self.azimuth), math.radians(self.elevation)
        d = max(float(self.distance), 0.05)
        return np.array([math.sin(az) * math.cos(el) * d + self.x,
                         math.sin(el) * d + self.y,
                         math.cos(az) * math.cos(el) * d], dtype=np.float32)


@dataclass
class RelightSettings:
    lights: list = field(default_factory=lambda: [
        Light("key", True, 315, 45, 2.2, 2.5, "#ffd9a8", 1.6, 0.35),
        Light("fill", True, 45, 20, 2.4, 3.0, "#a8c8ff", 0.55, 0.6),
        Light("rim", True, 180, 35, 2.0, 2.2, "#ffffff", 1.1, 0.15),
        Light("back", False, 180, 10, 2.6, 3.0, "#ff88cc", 0.8, 0.5),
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
    # Keyframed lights over time (start -> optional mid -> end): {"easing": "linear"|"smooth",
    # "end": {"key": {azimuth/elevation/intensity/color/...},
    #         "exposure": ..}} — start = the settings above, end is
    # reached on the last frame; azimuth takes the shortest arc.
    animation: dict = field(default_factory=dict)

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, data):
        """Build settings from imported JSON, sanitising every field:
        junk/non-finite numbers, bad colours, unknown styles/kinds fall
        back to defaults instead of crashing or poisoning the render,
        and the four canonical lights are always present."""
        data = dict(data or {}) if isinstance(data, dict) else {}
        defaults = cls()
        lights = []
        for item in data.pop("lights", []) or []:
            if isinstance(item, dict):
                lights.append(_clean_light(item))
        named = {}
        for lname in ("key", "fill", "rim", "back"):
            if isinstance(data.get(lname), dict):
                named[lname] = data.pop(lname)
        known = {k: v for k, v in data.items()
                 if k in cls.__dataclass_fields__ and k != "lights"}
        out = cls()
        for k, v in known.items():
            if k == "animation":
                continue
            setattr(out, k, _clean_setting(k, v, getattr(defaults, k)))
        if lights:
            seen = {l.name for l in lights}
            out.lights = lights + [l for l in defaults.lights
                                   if l.name not in seen]
        for lname, fields in named.items():
            light = out.light(lname)
            for k, v in fields.items():
                if k in Light.__dataclass_fields__ and k != "name":
                    setattr(light, k, _clean_light_field(k, v,
                                                        getattr(light, k)))
        out.animation = clean_animation(known.get("animation"))
        return out

    def light(self, name):
        for item in self.lights:
            if item.name == name:
                return item
        raise KeyError(f"no light named {name!r}")


_LIGHT_NUMERIC = ("azimuth", "elevation", "distance", "radius",
                  "intensity", "wrap", "x", "y", "cone_angle",
                  "cone_softness")
_SETTING_NUMERIC = ("ambient_intensity", "exposure", "cel_softness",
                    "normal_strength", "diffuse_mix", "specular_strength",
                    "roughness_scale", "metallic_scale", "ao_strength",
                    "rim_strength", "rim_power", "depth_strength",
                    "shadow_strength", "fog_strength", "lineart_preserve",
                    "contrast", "glow_strength", "glow_threshold",
                    "depth_black", "depth_white", "depth_gamma")


def _finite_float(value, fallback):
    if isinstance(value, bool):
        return fallback
    try:
        out = float(value)
    except (TypeError, ValueError):
        return fallback
    return out if math.isfinite(out) else fallback


def _clean_light_field(key, value, fallback):
    if key in _LIGHT_NUMERIC:
        return _finite_float(value, fallback)
    if key == "enabled":
        return value if isinstance(value, bool) else fallback
    if key == "kind":
        return value if value in ("point", "spot", "rim") else fallback
    if key == "color":
        try:
            return rgb_to_hex(hex_to_rgb(value))
        except (TypeError, ValueError):
            return fallback
    if key == "name":
        return value if isinstance(value, str) and value.strip() else fallback
    return fallback


def _clean_light(item):
    base = Light()
    return Light(**{k: _clean_light_field(k, item.get(k, getattr(base, k)),
                                          getattr(base, k))
                    for k in Light.__dataclass_fields__})


def _clean_setting(key, value, fallback):
    if key in _SETTING_NUMERIC:
        return _finite_float(value, fallback)
    if key == "cel_steps":
        if isinstance(value, bool):
            return fallback
        try:
            return max(0, min(6, int(value)))
        except (TypeError, ValueError):
            return fallback
    if key in ("ambient_color", "fog_color"):
        try:
            return rgb_to_hex(hex_to_rgb(value))
        except (TypeError, ValueError):
            return fallback
    if key == "style":
        return value if value in ("anime", "realistic") else fallback
    if key == "composite_alpha":
        return value if isinstance(value, bool) else fallback
    return fallback


_ANIM_LIGHT_FIELDS = ("azimuth", "elevation", "intensity", "distance",
                      "x", "y")
_ANIM_GLOBALS = ("exposure", "ambient_intensity")


def _clean_keyframe(raw):
    """One keyframe dict ({light: {field: value}, exposure: ..}) cleaned."""
    end = {}
    if not isinstance(raw, dict):
        return end
    for name, fields in raw.items():
        if name in _ANIM_GLOBALS:
            val = _finite_float(fields, None)
            if val is not None:
                end[name] = val
        elif name in ("key", "fill", "rim", "back") \
                and isinstance(fields, dict):
            clean = {}
            for k in _ANIM_LIGHT_FIELDS:
                if k in fields:
                    val = _finite_float(fields[k], None)
                    if val is not None:
                        clean[k] = val
            if "color" in fields:
                try:
                    clean["color"] = rgb_to_hex(hex_to_rgb(fields["color"]))
                except (TypeError, ValueError):
                    pass
            if clean:
                end[name] = clean
    return end


def clean_animation(raw):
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
    Non-finite values are dropped, never animated to."""
    if not isinstance(raw, dict):
        return {}
    end = _clean_keyframe(raw.get("end"))
    mid = _clean_keyframe(raw.get("mid"))
    if not end and not mid:
        return {}
    easing = raw.get("easing")
    out = {"easing": easing if easing in ("linear", "smooth")
           else "linear", "end": end}
    if mid:
        mid_at = _finite_float(raw.get("mid_at", 0.5), 0.5)
        out["mid"] = mid
        out["mid_at"] = min(0.95, max(0.05, mid_at))
    if raw.get("loop") == "pingpong":
        out["loop"] = "pingpong"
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
        light = out.light(name)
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
    "golden_hour": ("Golden Hour", lambda: _preset(
        key=dict(azimuth=260, elevation=22, color="#ffc46b", intensity=1.9),
        fill=dict(color="#ffe8d0", intensity=0.45),
        rim=dict(color="#fff0b0", intensity=1.3),
        ambient_color="#998877", ambient_intensity=0.25, cel_steps=0)),
}


def preset_names():
    return list(PRESETS)


def preset_label(name):
    return PRESETS[name][0]


def preset_settings(name):
    if name not in PRESETS:
        raise KeyError(f"unknown relight preset {name!r}; "
                       f"choose from {sorted(PRESETS)}")
    return PRESETS[name][1]()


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
    # image-space direction toward the light (y down, so elevation flips)
    dx, dy = math.sin(az), -math.sin(el)
    norm = math.hypot(dx, dy)
    if norm < 0.15:  # light almost straight at camera: no cast shadow
        return np.ones_like(depth)
    dx, dy = dx / norm, dy / norm
    h, w = depth.shape
    max_step = max(4, int(0.06 * max(h, w)))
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


def _as_rgb(arr, shape, name="source"):
    a = np.asarray(arr, dtype=np.float32)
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
    a = np.asarray(arr, dtype=np.float32)
    _check_pass_shape(a, shape, name)
    if a.ndim == 3:
        a = a.mean(axis=2)
    return np.clip(a, 0.0, 1.0)


def relight_frame(source, passes=None, settings=None,
                  return_components=False):
    """Relight one frame.

    source: (H,W,3) float [0,1] plate. passes: dict of pass arrays
    (any subset of PASS_NAMES; 'source' inside passes is ignored in
    favour of the explicit plate). Returns (H,W,3) float [0,1], or
    (image, components) with per-term debug maps + used/derived lists.
    """
    settings = settings or RelightSettings()
    passes = dict(passes or {})
    src = _as_rgb(source, None)
    h, w = src.shape[:2]
    used, derived = ["source"], []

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
    if settings.depth_gamma != 1.0:
        depth = depth ** float(settings.depth_gamma)

    if "normal" in passes:
        n = _as_rgb(passes["normal"], (h, w), "normal") * 2.0 - 1.0
        used.append("normal")
    else:
        n = geometry.depth_to_normal(depth, strength=8.0) * 2.0 - 1.0
        derived.append("normal=from depth gradient")
    # normal strength: blend toward flat (0,0,1), then renormalise
    flat = np.zeros_like(n); flat[..., 2] = 1.0
    n = flat + (n - flat) * float(settings.normal_strength)
    n = n / (np.linalg.norm(n, axis=2, keepdims=True) + 1e-8)

    if "basecolor" in passes:
        albedo_srgb = _as_rgb(passes["basecolor"], (h, w), "basecolor")
        used.append("basecolor")
        mix = float(np.clip(settings.diffuse_mix, 0, 1))
        albedo_srgb = albedo_srgb * mix + src * (1.0 - mix)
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
        f0 = _srgb_to_linear(_as_rgb(passes["specular"], (h, w), "specular"))
        used.append("specular")
    else:
        f0 = geometry.specular_f0(albedo_srgb, metallic)
        derived.append("specular F0=mix(0.04, basecolor, metallic)")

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
    view /= (np.linalg.norm(view, axis=2, keepdims=True) + 1e-8)
    ndv = np.clip(np.sum(n * view, axis=2), 0.0, 1.0)

    ambient = (_srgb_to_linear(np.array(hex_to_rgb(settings.ambient_color),
                                         np.float32))
               * float(settings.ambient_intensity))
    diffuse_light = np.broadcast_to(ambient, (h, w, 3)).copy()
    specular_light = np.zeros((h, w, 3), np.float32)
    shadow_maps = {}

    for light in settings.lights:
        if not light.enabled or light.intensity <= 0:
            continue
        lpos = light.position()
        to_light = lpos - pos
        dist = np.linalg.norm(to_light, axis=2)
        ldir = to_light / (dist[..., None] + 1e-8)
        atten = 1.0 / (1.0 + (dist / max(float(light.radius), 0.05)) ** 2)
        if light.kind == "spot":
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
        shadow_maps[light.name] = shadow
        ndl_raw = np.sum(n * ldir, axis=2)
        wrap = float(np.clip(light.wrap, 0.0, 1.0))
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
        diffuse_light += energy * cel[..., None]

        # GGX specular: D * F * G / (4 NdotV NdotL), anime-boosted
        half = ldir + view
        half /= (np.linalg.norm(half, axis=2, keepdims=True) + 1e-8)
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
    rim_light = next((l for l in settings.lights if l.name == "rim"), None)
    rim_colour = _srgb_to_linear(np.array(
        hex_to_rgb(rim_light.color if rim_light else "#ffffff"), np.float32))
    rim = ((1.0 - ndv) ** float(settings.rim_power)
           * float(settings.rim_strength))
    if alpha is not None:
        rim = rim * alpha
    rim_term = rim_colour * rim[..., None]

    diffuse = albedo * (1.0 - metallic[..., None]) * diffuse_light
    out_linear = (diffuse + specular_light + rim_term) * ao_term[..., None]
    out_linear *= float(settings.exposure)

    if settings.fog_strength > 0:
        fog = _srgb_to_linear(np.array(hex_to_rgb(settings.fog_color),
                                        np.float32))
        fog_f = (1.0 - depth) * float(np.clip(settings.fog_strength, 0, 1))
        out_linear = out_linear * (1 - fog_f[..., None]) + fog * fog_f[..., None]

    out = _linear_to_srgb(out_linear)

    if settings.contrast != 1.0:
        out = np.clip((out - 0.5) * float(settings.contrast) + 0.5, 0, 1)
    if settings.glow_strength > 0:
        bright = np.clip(out - float(settings.glow_threshold), 0, None)
        glow = bright
        for _ in range(3):  # cheap bloom: repeated neighbour averaging
            glow = (glow + np.stack(
                [_shift(glow[..., c], 0, 4) + _shift(glow[..., c], 0, -4)
                 + _shift(glow[..., c], 4, 0) + _shift(glow[..., c], -4, 0)
                 for c in range(3)], axis=2)) / 5.0
        out = np.clip(out + glow * float(settings.glow_strength), 0, 1)

    if settings.lineart_preserve > 0:
        lum = src.mean(axis=2)
        line = _smoothstep(0.38, 0.06, lum) * float(
            np.clip(settings.lineart_preserve, 0, 1))
        out = out * (1.0 - 0.88 * line[..., None]) \
            + src * (0.35 * line[..., None])

    if alpha is not None and settings.composite_alpha:
        out = out * alpha[..., None] + src * (1.0 - alpha[..., None])

    out = np.clip(out, 0.0, 1.0).astype(np.float32)
    if return_components:
        return out, {
            "used_passes": used, "derived": derived,
            "diffuse_light": np.clip(diffuse_light, 0, 1),
            "specular": np.clip(_linear_to_srgb(specular_light), 0, 1),
            "rim": np.clip(rim_term, 0, 1), "ao_term": ao_term,
            "shadows": shadow_maps, "depth": depth,
        }
    return out


# ------------------------------------------------------------------ jobs

def _read_pass_frames(job_dir, name):
    import cv2
    folder = os.path.join(job_dir, name)
    if not os.path.isdir(folder):
        return None
    files = sorted(f for f in os.listdir(folder) if f.endswith(".png"))
    if not files:
        return None
    frames = []
    for fn in files:
        img = cv2.imread(os.path.join(folder, fn), cv2.IMREAD_COLOR)
        if img is None:
            continue
        frames.append(cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
                      .astype(np.float32) / 255.0)
    return frames or None


def relight_job(job_dir, out_dir=None, settings=None, preset=None,
                progress=None):
    """Relight every frame of an AMVFX job folder (PNG pass sequences).

    Writes <out>/relit/frame_%04d.png (+ relit.mp4 for sequences) and
    relight_settings.json so the exact look is reproducible / shareable
    between the app and the After Effects panels.
    """
    from . import io_utils
    if preset and settings is None:
        settings = preset_settings(preset)
    settings = settings or RelightSettings()
    out_dir = out_dir or job_dir
    source_frames = _read_pass_frames(job_dir, "source")
    if not source_frames:
        raise RuntimeError(
            f"no source/frame_*.png in {job_dir} - generate passes first")
    pass_frames = {}
    for name in PASS_NAMES:
        if name == "source":
            continue
        frames = _read_pass_frames(job_dir, name)
        if frames:
            pass_frames[name] = frames
    relit_dir = os.path.join(out_dir, "relit")
    os.makedirs(relit_dir, exist_ok=True)
    used = derived = None
    for i, src in enumerate(source_frames):
        frame_passes = {}
        for name, frames in pass_frames.items():
            arr = frames[min(i, len(frames) - 1)]
            if arr.shape[:2] != src.shape[:2]:
                import cv2
                arr = cv2.resize(arr, (src.shape[1], src.shape[0]))
            frame_passes[name] = arr
        frame_settings = interpolated_settings(
            settings, i / (len(source_frames) - 1)
            if len(source_frames) > 1 else 0.0)
        img, comp = relight_frame(src, frame_passes, frame_settings,
                                   return_components=True)
        used, derived = comp["used_passes"], comp["derived"]
        io_utils.save_png(os.path.join(relit_dir, f"frame_{i:04d}.png"), img)
        if progress:
            progress(f"Relighting frame {i + 1}/{len(source_frames)}",
                     (i + 1) / len(source_frames))
    mp4 = None
    if len(source_frames) > 1:
        target = os.path.join(out_dir, "relit.mp4")
        if io_utils.encode_mp4(relit_dir, target, 24.0):
            mp4 = target
    record = {"preset": preset, "settings": settings.to_dict(),
              "animated": bool(clean_animation(settings.animation)),
              "used_passes": used, "derived": derived,
              "frames": len(source_frames), "relit_dir": relit_dir,
              "first_frame": os.path.join(relit_dir, "frame_0000.png"),
              "relit_mp4": mp4}
    with open(os.path.join(out_dir, "relight_settings.json"), "w") as f:
        json.dump(record, f, indent=2)
    return record


def apply_overrides(settings, overrides):
    """Apply 'key.intensity=2' / 'cel_steps=3' style overrides in place."""
    for item in overrides or []:
        if "=" not in item:
            raise ValueError(f"override needs name=value, got {item!r}")
        path, raw = item.split("=", 1)
        parts = path.strip().split(".")
        try:
            value = json.loads(raw)
        except Exception:
            value = raw
        if len(parts) == 2:
            light = settings.light(parts[0])
            if parts[1] not in Light.__dataclass_fields__:
                raise ValueError(f"unknown light setting {path!r}")
            setattr(light, parts[1], value)
        elif len(parts) == 1 and parts[0] in RelightSettings.__dataclass_fields__:
            setattr(settings, parts[0], value)
        else:
            raise ValueError(f"unknown relight setting {path!r}")
    return settings


def preset_previews(job_dir, out_dir=None, max_width=384,
                    progress=None):
    """Render EVERY preset on frame 1 of the user's own clip/job.

    This is what the preset picker shows: not stock example images,
    but exactly how THIS clip will look if that preset is pressed.
    Writes <out>/preset_previews/<preset>.png and returns a list of
    {"preset", "label", "path"} in preset_names() order.
    """
    from . import io_utils
    out_dir = out_dir or job_dir
    source = _read_pass_frames(job_dir, "source")
    if not source:
        raise RuntimeError(
            f"no source/frame_*.png in {job_dir} - generate passes first")
    passes = {}
    for name in PASS_NAMES:
        if name == "source":
            continue
        frames = _read_pass_frames(job_dir, name)
        if frames:
            passes[name] = frames[0]
    src = source[0]
    for name, arr in list(passes.items()):
        if arr.shape[:2] != src.shape[:2]:
            import cv2
            passes[name] = cv2.resize(arr, (src.shape[1], src.shape[0]))
    preview_dir = os.path.join(out_dir, "preset_previews")
    os.makedirs(preview_dir, exist_ok=True)
    results = []
    names = preset_names()
    for i, name in enumerate(names):
        if progress:
            progress(f"Preset preview {i + 1}/{len(names)}: "
                     f"{preset_label(name)}", (i) / len(names))
        img = relight_frame(src, passes, preset_settings(name))
        if max_width and img.shape[1] > max_width:
            import cv2
            scale = max_width / img.shape[1]
            img = cv2.resize(img, (max_width,
                                   max(1, int(img.shape[0] * scale))))
        path = os.path.join(preview_dir, f"{name}.png")
        io_utils.save_png(path, img)
        results.append({"preset": name, "label": preset_label(name),
                        "path": path})
    if progress:
        progress("Preset previews done", 1.0)
    with open(os.path.join(preview_dir, "preset_previews.json"), "w") as f:
        json.dump(results, f, indent=2)
    return results
