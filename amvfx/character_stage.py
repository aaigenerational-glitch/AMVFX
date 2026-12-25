"""Character Stage (WIP, started 2026-12-10): place an alpha-isolated
character onto a user background plate with an auto-generated shadow
behind/under them and rim/back light auto-matched to the plate.

Core engine only in this bundle — desktop/AE/CLI surfaces follow.
Pure numpy. Conventions match amvfx.relight: depth 1 = near, 0 = far;
light azimuth 0 = front/camera side, 90 = camera-right, 180 = behind
(backlight), 270 = camera-left. Images are float RGB in [0, 1]
(uint8 is accepted and converted); alpha/depth are float in [0, 1].
"""
import math

import numpy as np


def _as_float_pixels(img, name):
    """Pixels as float32 in [0, 1] with dtype truth: uint8/uint16
    scale by their range (a uint16 plate used to clip to white);
    bool/complex/string/other-int arrays are refused plainly
    instead of silently coercing (complex discarded its imaginary
    part with only a warning, a bool mask became a white plate)."""
    a = np.asarray(img)
    if np.iscomplexobj(a):
        raise ValueError(f"{name} must be real-valued, not complex")
    if a.dtype.kind not in "fiu":
        raise ValueError(
            f"{name} must be numeric pixels, got dtype {a.dtype}")
    if a.dtype == np.uint8:
        a = a.astype(np.float32) / 255.0
    elif a.dtype == np.uint16:
        a = a.astype(np.float32) / 65535.0
    elif a.dtype.kind in "iu":
        raise ValueError(
            f"{name} integer dtype {a.dtype} has no known range; "
            "use uint8, uint16 or float pixels in [0, 1]")
    a = np.asarray(a, dtype=np.float32)
    if a.size and not np.all(np.isfinite(a)):
        raise ValueError(f"{name} contains non-finite pixels")
    return a


def _as_rgb(img, name):
    a = _as_float_pixels(img, name)
    if a.ndim != 3 or a.shape[2] != 3 or 0 in a.shape:
        raise ValueError(f"{name} must be an HxWx3 image, got {a.shape}")
    return np.clip(a, 0.0, 1.0)


def _as_gray(a, shape, name):
    a = _as_float_pixels(a, name)
    if a.ndim == 3 and a.shape[2] == 1:
        a = a[:, :, 0]
    if a.shape != shape:
        raise ValueError(f"{name} shape {a.shape} does not match {shape}")
    return np.clip(a, 0.0, 1.0)


def _gradient(a):
    """np.gradient that survives 1-row/1-column frames (a 1xN
    preview strip crashed rim_light/composite outright): the
    gradient along a length-1 axis is zero by definition."""
    gy = np.zeros_like(a)
    gx = np.zeros_like(a)
    if a.shape[0] > 1:
        gy = np.gradient(a, axis=0)
    if a.shape[1] > 1:
        gx = np.gradient(a, axis=1)
    return gy, gx


def _finite(value, name, lo, hi, adjustments=None):
    # Same traps looks.Look.validated refuses: a bool/np.bool_ flag,
    # a quoted "0.5" from an API/form body, bytes, or a 1-element
    # array all float() silently into a real setting. Refuse them
    # plainly instead of staging with a value nobody asked for.
    if isinstance(value, (bool, np.bool_, str, bytes, bytearray,
                          memoryview)) or (
            isinstance(value, np.ndarray) and value.ndim > 0):
        raise ValueError(f"{name} must be a number")
    try:
        v = float(value)
    except OverflowError:
        # A huge int (10**400 in a JSON API body) overflows float()
        # and escaped as a raw OverflowError past the desktop
        # handler's clean-400 catch. It is finite and far outside
        # the range, so clamp by sign like any out-of-range value.
        out = hi if value > 0 else lo
        if adjustments is not None:
            adjustments.append(
                f"{name} is far outside the allowed range "
                f"{lo:g}..{hi:g}; using {out:g}")
        return out
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be a number") from None
    if not math.isfinite(v):
        raise ValueError(f"{name} must be a finite number")
    out = max(lo, min(hi, v))
    if out != v and adjustments is not None:
        adjustments.append(
            f"{name} {v:g} is outside the allowed range "
            f"{lo:g}..{hi:g}; using {out:g}")
    return out


def sample_plate(plate):
    """Sample a background plate: mean colour, bright (light-source)
    colour, and the dominant light azimuth from the luminance centroid
    (a bright region at frame-right reads as light from the right)."""
    rgb = _as_rgb(plate, "plate")
    lum = rgb @ np.array([0.2126, 0.7152, 0.0722], np.float32)
    mean = rgb.reshape(-1, 3).mean(axis=0)
    thresh = np.percentile(lum, 90)
    # Strict >: when >=90% of the plate shares one luminance (flat
    # anime background, night plate) >= would select the whole frame
    # and bright_color would collapse to the plate mean instead of
    # the light-source colour. Fall back to >= only when nothing is
    # strictly above (flat plate / >10% flat-white region).
    bright_mask = lum > thresh
    if not bright_mask.any():
        bright_mask = lum >= thresh
    bright = rgb[bright_mask].reshape(-1, 3).mean(axis=0)
    # Weight by luminance above the mean so a flat plate has no strong
    # direction instead of a noise-driven one.
    w = np.clip(lum - lum.mean(), 0.0, None)
    total = float(w.sum())
    h, wd = lum.shape
    if total <= 1e-9:
        azimuth, confidence = 0.0, 0.0
    else:
        ys, xs = np.mgrid[0:h, 0:wd]
        cx = float((w * xs).sum() / total) / max(wd - 1, 1) * 2 - 1
        cy = float((w * ys).sum() / total) / max(h - 1, 1) * 2 - 1
        azimuth = math.degrees(math.atan2(cx, cy)) % 360.0
        confidence = min(1.0, math.hypot(cx, cy) * 2.0)
    return {"mean_color": [float(c) for c in mean],
            "bright_color": [float(c) for c in bright],
            "azimuth_deg": float(azimuth),
            "direction_confidence": float(confidence),
            "mean_luminance": float(lum.mean())}


def _box_blur(a, radius):
    if radius < 1:
        return a
    out = a
    for axis in (0, 1):
        pad = [(0, 0), (0, 0)]
        pad[axis] = (radius, radius)
        p = np.pad(out, pad, mode="edge")
        c = np.cumsum(p, axis=axis, dtype=np.float64)
        c = np.pad(c, [(1, 0) if i == axis else (0, 0) for i in range(2)])
        hi = [slice(None)] * 2
        lo = [slice(None)] * 2
        hi[axis] = slice(2 * radius + 1, None)
        lo[axis] = slice(None, -(2 * radius + 1))
        out = ((c[tuple(hi)] - c[tuple(lo)]) / (2 * radius + 1)
               ).astype(np.float32)
    return out


def _shift(a, dy, dx):
    out = np.zeros_like(a)
    h, w = a.shape
    ys = slice(max(dy, 0), h + min(dy, 0))
    xs = slice(max(dx, 0), w + min(dx, 0))
    yt = slice(max(-dy, 0), h + min(-dy, 0))
    xt = slice(max(-dx, 0), w + min(-dx, 0))
    if ys.stop > ys.start and xs.stop > xs.start:
        out[ys, xs] = a[yt, xt]
    return out


def contact_shadow(alpha, depth=None, opacity=0.55, softness=6,
                   light_azimuth_deg=0.0, adjustments=None):
    """Shadow alpha (0..1, multiply plate by 1-this) cast behind and
    under the character: the silhouette blurred, pushed away from the
    light and downward, weighted toward the feet (bottom of the alpha
    bbox) so it grounds instead of floating. Depth-aware: a nearer
    subject (higher mean depth over the alpha) casts a darker,
    sharper shadow; a far subject a lighter, softer one."""
    a = _as_float_pixels(alpha, "alpha")
    if a.ndim == 3 and a.shape[2] == 1:
        a = a[:, :, 0]  # same HxWx1 matte _as_gray accepts elsewhere
    if a.ndim != 2 or 0 in a.shape:
        raise ValueError("alpha must be a finite 2-D map")
    a = np.clip(a, 0.0, 1.0)
    opacity = _finite(opacity, "shadow_opacity", 0.0, 1.0, adjustments)
    softness_f = _finite(softness, "shadow_softness", 0, 64,
                         adjustments)
    softness = int(round(softness_f))
    if softness != softness_f and adjustments is not None:
        adjustments.append(
            f"shadow_softness {softness_f:g} is not a whole "
            f"pixel count; using {softness}")
    azimuth = _finite(light_azimuth_deg, "light_azimuth_deg", -1e6, 1e6,
                      adjustments)
    # Validate depth BEFORE the empty/zero early return: a corrupt
    # or mismatched depth pass used to be silently ignored whenever
    # the matte was empty or the shadow was switched off, so the
    # same job failed or passed depending on unrelated settings.
    d = _as_gray(depth, a.shape, "depth") if depth is not None else None
    if not a.any() or opacity == 0.0:
        return np.zeros_like(a)
    near = 0.5
    if d is not None:
        near = float((d * a).sum() / max(a.sum(), 1e-9))
    radius = max(0, int(round(softness * (1.4 - 0.8 * near))))
    shadow = a
    for _ in range(2):  # two box passes ≈ gaussian falloff
        shadow = _box_blur(shadow, radius)
    rad = math.radians(azimuth)
    dx = int(round(-math.sin(rad) * softness * 1.5))
    dy = int(round(softness * (0.8 + 0.7 * abs(math.cos(rad)))))
    shadow = _shift(shadow, dy, dx)
    strength = opacity * (0.55 + 0.65 * near)
    rows = np.where(a.max(axis=1) > 0.05)[0]
    if rows.size == 0:
        # A faint-but-nonzero matte (max alpha <= 0.05) has no feet
        # row; it still casts its (very light) shadow unweighted
        # instead of crashing on the empty row list.
        return np.clip(shadow * strength, 0.0, 1.0)
    top, bottom = rows[0], rows[-1]
    span = max(bottom - top, 1)
    yy = np.arange(a.shape[0], dtype=np.float32)[:, None]
    feet = np.clip((yy - top) / span, 0.0, 1.0) ** 1.5
    silhouette = shadow * (0.35 + 0.65 * feet) * strength
    # John 2026-12-20: "I don't see any shadow." The shifted
    # silhouette alone is almost entirely covered by the character
    # (and pushed off-frame when the feet sit at the frame bottom),
    # leaving only a faint fringe. A floor contact ellipse wider
    # than the feet, centred just above the feet line, is always
    # visible around the base and grounds the character.
    ellipse = _contact_ellipse(
        a, opacity=opacity * (0.65 + 0.55 * near),
        softness=softness)
    return np.clip(np.maximum(silhouette, ellipse), 0.0, 1.0)


def _alpha_bbox(a, thresh=0.05):
    rows = np.where(a.max(axis=1) > thresh)[0]
    cols = np.where(a.max(axis=0) > thresh)[0]
    if rows.size == 0 or cols.size == 0:
        return None
    return int(rows[0]), int(rows[-1]), int(cols[0]), int(cols[-1])


def _contact_ellipse(a, opacity=0.55, softness=6, center_dx=0.0,
                     center_dy=0.0, width_mult=2.0):
    """Soft elliptical contact shadow on the floor at the feet."""
    box = _alpha_bbox(a)
    if box is None or opacity <= 0:
        return np.zeros_like(a)
    top, bottom, left, right = box
    char_h = max(bottom - top + 1, 1)
    char_w = max(right - left + 1, 1)
    cx = (left + right) / 2.0 + center_dx
    rx = max(char_w * width_mult / 2.0, 4.0)
    ry = max(char_h * 0.045, 3.0)
    # Centre above the feet line so the ellipse is not clipped
    # away when the character stands at the frame bottom.
    cy = bottom - ry * 0.35 + center_dy
    h, w = a.shape
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    d = ((xx - cx) / rx) ** 2 + ((yy - cy) / ry) ** 2
    ellipse = np.clip(1.0 - d, 0.0, 1.0) ** 1.5
    radius = max(1, int(round(softness * 0.6)))
    ellipse = _box_blur(ellipse, radius)
    peak = float(ellipse.max()) or 1.0
    return np.clip(ellipse / peak * opacity, 0.0, 1.0)


# Light position convention (John 2026-12-20): x -1..1 left..right
# of the character, y 0..2 height above the floor in character
# heights (1 = head height), z -1..1 depth: +1 in front (camera
# side), -1 behind the character.
LIGHT_POSITION_DEFAULT = (0.55, 1.35, 0.65)
LIGHT_ALIGN_PRESETS = {
    "front": (0.0, 1.3, 1.0), "behind": (0.0, 1.3, -1.0),
    "left": (-1.0, 1.2, 0.15), "right": (1.0, 1.2, 0.15),
    "top": (0.0, 2.0, 0.25), "low_front": (0.35, 0.35, 1.0),
    "low_behind": (-0.35, 0.35, -1.0),
    "three_quarter": LIGHT_POSITION_DEFAULT,
}


def validate_light_position(light_position, adjustments=None):
    if isinstance(light_position, str):
        key = light_position.strip().lower().replace(" ", "_")
        if key not in LIGHT_ALIGN_PRESETS:
            raise ValueError(
                f"unknown light align preset {light_position!r}; "
                f"choose from {sorted(LIGHT_ALIGN_PRESETS)}")
        return LIGHT_ALIGN_PRESETS[key]
    try:
        x, y, z = light_position
    except (TypeError, ValueError):
        raise ValueError(
            "light_position must be (x, y, z) or an align preset "
            f"name, got {light_position!r}") from None
    return (_finite(x, "light_x", -2.0, 2.0, adjustments),
            _finite(y, "light_y", 0.05, 3.0, adjustments),
            _finite(z, "light_z", -2.0, 2.0, adjustments))


def rig_key_light_position(azimuth_deg, elevation_deg,
                           distance=1.6):
    """Stage XYZ light position from the Relight rig key light.

    One light drives both (John 2026-12-24 unified workspace):
    azimuth convention matches amvfx.relight (0 front, 90 right,
    180 back, 270 left), elevation -90..90. The stage XYZ pad is
    an override view of this same light. Shadow geometry then
    follows via light_shadow_geometry: right key -> shadow falls
    left, back key -> shadow toward camera, front key -> shadow
    away behind, higher key -> shorter shadow.
    """
    az = math.radians(float(azimuth_deg) % 360.0)
    el = math.radians(max(-80.0, min(85.0, float(elevation_deg))))
    horiz = float(distance) * math.cos(el)
    x = horiz * math.sin(az)
    z = horiz * math.cos(az)
    # Height: elevation -80..85 maps into the pad's 0.1..2.5 range
    # so a low key throws a long shadow and a high key a short one.
    y = 0.35 + (math.sin(el) + 0.5) * 1.1
    return validate_light_position((x, y, z))


def light_shadow_geometry(light_position):
    """Floor-shadow geometry from an XYZ light position.

    Shadow falls opposite the light's horizontal offset: side
    light -> opposite-side shadow; light behind (z<0) -> shadow
    toward camera (down-screen, blending into the character base
    and floor in front); light in front (z>0) -> shadow away
    behind the character (up-screen). Lower light = longer,
    softer shadow; high light = short, tighter shadow."""
    x, y, z = validate_light_position(light_position)
    horiz = math.hypot(x, z)
    # Length in character heights: cot(elevation)-like, clamped.
    length = max(0.12, min(1.6, horiz / max(y, 0.08) * 0.55))
    if horiz < 1e-6:
        dir_x, dir_z = 0.0, 0.0
    else:
        dir_x, dir_z = -x / horiz, -z / horiz
    # Screen: +x right; shadow toward camera (+dir_z when light is
    # behind) moves DOWN-screen and widens (perspective), shadow
    # away moves up-screen and narrows behind the character.
    return {
        "light_x": x, "light_y": y, "light_z": z,
        "azimuth_deg": math.degrees(math.atan2(x, z)) % 360.0,
        "length": length,
        "dir_x": dir_x, "dir_screen_y": dir_z,
        "softness_mult": 0.7 + length * 0.9,
        "opacity_mult": max(0.68, 1.05 - length * 0.25),
        "toward_camera": dir_z > 0.15,
        "behind_character": dir_z < -0.15,
    }


def cast_shadow(alpha, light_position=LIGHT_POSITION_DEFAULT,
                opacity=0.55, softness=6, depth=None,
                adjustments=None, length_mult=1.0,
                direction_deg=0.0, contact_strength=1.0,
                floor_offset=0.0):
    """Floor-projected cast shadow from an XYZ light position.

    The silhouette is squashed onto the floor plane (vertical
    scale = shadow length), sheared along the shadow direction
    from the feet anchor, faded with distance from the feet, and
    combined with the contact ellipse. Behind-light shadows fall
    toward camera in front of the feet and blend into the base;
    front-light shadows fall away behind the character."""
    a = _as_float_pixels(alpha, "alpha")
    if a.ndim == 3 and a.shape[2] == 1:
        a = a[:, :, 0]
    if a.ndim != 2 or 0 in a.shape:
        raise ValueError("alpha must be a finite 2-D map")
    a = np.clip(a, 0.0, 1.0)
    opacity = _finite(opacity, "shadow_opacity", 0.0, 1.0,
                      adjustments)
    softness = _finite(softness, "shadow_softness", 0, 64,
                       adjustments)
    d = _as_gray(depth, a.shape, "depth") if depth is not None else None
    geo = light_shadow_geometry(
        validate_light_position(light_position, adjustments))
    box = _alpha_bbox(a)
    if box is None or opacity == 0.0:
        return np.zeros_like(a)
    top, bottom, left, right = box
    char_h = max(bottom - top + 1, 1)
    char_w = max(right - left + 1, 1)
    near = 0.5
    if d is not None:
        near = float((d * a).sum() / max(a.sum(), 1e-9))
    # Project: sample the silhouette squashed to the floor. For
    # each output row offset t (0 at feet, 1 at shadow tip), the
    # source row is bottom - t*char_h and the x shear grows with t.
    length_mult = _finite(length_mult, "shadow_length", 0.05, 4.0,
                          adjustments)
    direction_deg = _finite(direction_deg, "shadow_direction",
                            -360.0, 360.0, adjustments)
    contact_strength = _finite(contact_strength, "shadow_contact",
                               0.0, 2.0, adjustments)
    floor_offset = _finite(floor_offset, "shadow_floor", -0.5, 1.0,
                           adjustments)
    length_px = geo["length"] * char_h * length_mult
    # Screen-space tip offset: x full, z foreshortened by floor
    # perspective (0.42) — toward camera reads longer/wider.
    dir_x, dir_y = geo["dir_x"], geo["dir_screen_y"]
    if direction_deg:
        # Artist direction offset rotates the rig-driven shadow
        # in screen space (0 = exactly opposite the key light).
        rad = math.radians(direction_deg)
        dir_x, dir_y = (dir_x * math.cos(rad)
                        - dir_y * math.sin(rad),
                        dir_x * math.sin(rad)
                        + dir_y * math.cos(rad))
    tip_dx = dir_x * length_px
    tip_dy = dir_y * length_px * 0.42 + floor_offset * char_h
    h, w = a.shape
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    # Parameterise by projection onto the shadow axis from feet.
    feet_cx = (left + right) / 2.0
    axis_len = max(math.hypot(tip_dx, tip_dy), 1.0)
    ux, uy = tip_dx / axis_len, tip_dy / axis_len
    along = ((xx - feet_cx) * ux + (yy - bottom) * uy) / axis_len
    # Source silhouette coordinates: height fraction = along
    # (tip samples the head), x un-sheared by along*tip_dx.
    src_y = bottom - np.clip(along, 0.0, 1.0) * char_h
    src_x = xx - np.clip(along, 0.0, 1.0) * tip_dx
    # Bilinear sample of alpha at (src_y, src_x), only where the
    # floor point is between feet and tip (along in [0,1]) or
    # slightly behind the feet for the base blend.
    y0 = np.clip(np.floor(src_y).astype(int), 0, h - 1)
    x0 = np.clip(np.floor(src_x).astype(int), 0, w - 1)
    y1 = np.minimum(y0 + 1, h - 1)
    x1 = np.minimum(x0 + 1, w - 1)
    fy = np.clip(src_y - y0, 0, 1)
    fx = np.clip(src_x - x0, 0, 1)
    sampled = (a[y0, x0] * (1 - fx) * (1 - fy)
               + a[y0, x1] * fx * (1 - fy)
               + a[y1, x0] * (1 - fx) * fy
               + a[y1, x1] * fx * fy)
    in_range = (along >= -0.04) & (along <= 1.0)
    fade = np.clip(1.0 - np.clip(along, 0.0, 1.0) * 0.75, 0.2, 1.0)
    # Floor band: the shadow lives on the floor plane around the
    # feet line (between feet and tip vertically), never as a
    # vertical wall beside the character for side lights.
    band_cy = bottom + tip_dy / 2.0
    band_half = abs(tip_dy) / 2.0 + max(char_h * 0.055, 6.0)
    band = np.clip(1.0 - np.abs(yy - band_cy) / band_half, 0.0, 1.0)
    band = band ** 0.7
    fade = fade * band
    # Width taper: toward-camera shadows widen, away shadows
    # narrow — approximated by fading the lateral edges via the
    # sampled silhouette itself; keep a floor-plane base blend so
    # the shadow merges into the character base and floor.
    base_blend = np.clip(1.0 - np.abs(along) * 6.0, 0.0, 1.0)
    shadow = sampled * fade * in_range
    shadow = np.maximum(shadow, base_blend * a * 0.0)  # base via ellipse
    radius = max(1, int(round(
        softness * geo["softness_mult"] * (1.3 - 0.6 * near))))
    for _ in range(2):
        shadow = _box_blur(shadow.astype(np.float32), radius)
    strength = opacity * geo["opacity_mult"] * (0.7 + 0.5 * near)
    shadow = shadow * strength
    ellipse = _contact_ellipse(
        a, opacity=min(1.0, opacity * (0.65 + 0.55 * near)
                       * contact_strength),
        softness=softness,
        center_dx=tip_dx * 0.08,
        center_dy=tip_dy * 0.08 + floor_offset * char_h)
    return np.clip(np.maximum(shadow, ellipse), 0.0, 1.0)


def rim_light(character_rgb, alpha, bright_color, azimuth_deg=180.0,
              strength=0.8, width=2, adjustments=None):
    """Add plate-matched rim/back light to the character's silhouette
    edge on the side facing the plate's light. Returns new RGB."""
    rgb = _as_rgb(character_rgb, "character")
    a = _as_gray(alpha, rgb.shape[:2], "alpha")
    strength = _finite(strength, "rim_strength", 0.0, 4.0, adjustments)
    width_f = _finite(width, "rim_width", 1, 16, adjustments)
    width = int(round(width_f))
    if width != width_f and adjustments is not None:
        adjustments.append(
            f"rim_width {width_f:g} is not a whole pixel count; "
            f"using {width}")
    # bool/quoted channels float() silently into a colour; refuse
    # them, and report out-of-range clipping (a 0..255 colour
    # passed by mistake used to clip to full saturation silently).
    if isinstance(bright_color, (str, bytes)) or (
            isinstance(bright_color, (list, tuple)) and any(
                isinstance(c, (bool, np.bool_, str, bytes))
                for c in bright_color)):
        raise ValueError("bright_color must be three finite numbers")
    color = np.asarray(bright_color, dtype=np.float32)
    if color.shape != (3,) or not np.all(np.isfinite(color)):
        raise ValueError("bright_color must be three finite numbers")
    if np.any((color < 0.0) | (color > 1.0)) \
            and adjustments is not None:
        adjustments.append(
            f"bright_color {[float(c) for c in color]} is outside "
            "0..1; clipped (colours are float 0..1, not 0..255)")
    color = np.clip(color, 0.0, 1.0)
    eroded = a
    for _ in range(width):
        eroded = np.minimum(np.minimum(_shift(eroded, 1, 0),
                                       _shift(eroded, -1, 0)),
                            np.minimum(_shift(eroded, 0, 1),
                                       _shift(eroded, 0, -1)))
        eroded = np.minimum(eroded, a)
    edge = np.clip(a - eroded, 0.0, 1.0)
    gy, gx = _gradient(a)
    rad = math.radians(_finite(azimuth_deg, "azimuth_deg", -1e6,
                               1e6, adjustments))
    # Edge normal points outward (down alpha gradient); rim shows where
    # the outward normal faces the light direction.
    lx, ly = math.sin(rad), math.cos(rad)
    facing = np.clip(-(gx * lx + gy * ly) * 4.0, 0.0, 1.0)
    rim = edge * (0.25 + 0.75 * facing) * strength
    return np.clip(rgb + rim[:, :, None] * color[None, None, :], 0.0, 1.0)


def placement_for_depth(depth_value, adjustments=None):
    """Depth-aware placement hint: nearer characters sit larger and
    lower in frame. depth 1 = near, 0 = far."""
    d = _finite(depth_value, "depth_value", 0.0, 1.0, adjustments)
    return {"scale": 0.55 + 0.65 * d, "y_offset_frac": 0.18 * d - 0.06}


def _resize_bilinear(a, out_h, out_w):
    """Bilinear resize of an HxW or HxWx3 float array (pure numpy, so
    placement needs no OpenCV)."""
    h, w = a.shape[:2]
    if (h, w) == (out_h, out_w):
        return a
    ys = np.clip((np.arange(out_h) + 0.5) * h / out_h - 0.5, 0, h - 1)
    xs = np.clip((np.arange(out_w) + 0.5) * w / out_w - 0.5, 0, w - 1)
    y0, x0 = ys.astype(int), xs.astype(int)
    y1, x1 = np.minimum(y0 + 1, h - 1), np.minimum(x0 + 1, w - 1)
    fy = (ys - y0).reshape(-1, 1).astype(np.float32)
    fx = (xs - x0).reshape(1, -1).astype(np.float32)
    if a.ndim == 3:
        fy, fx = fy[:, :, None], fx[:, :, None]
    top = a[y0][:, x0] * (1 - fx) + a[y0][:, x1] * fx
    bot = a[y1][:, x0] * (1 - fx) + a[y1][:, x1] * fx
    return (top * (1 - fy) + bot * fy).astype(np.float32)


def _resize_visible(a, full_h, full_w, dest_y, dest_x, out_h, out_w):
    """Bilinear-resize only the visible window of a placed character.

    ``a`` would be resized to (full_h, full_w) and pasted at
    (dest_y, dest_x) on the plate; only the (out_h, out_w) window
    starting at the plate origin intersection is ever seen. Sampling
    uses the same global coordinates as resizing the whole character,
    so pixels are identical — but a panoramic/tall character (or one
    placed mostly off-plate) no longer allocates the full placed size
    first: a 2x200000 character on a 100px plate tried to allocate
    9 GiB and crashed Stage with MemoryError before clipping."""
    h, w = a.shape[:2]
    ys = np.clip((np.arange(dest_y, dest_y + out_h) + 0.5) * h / full_h
                 - 0.5, 0, h - 1)
    xs = np.clip((np.arange(dest_x, dest_x + out_w) + 0.5) * w / full_w
                 - 0.5, 0, w - 1)
    y0, x0 = ys.astype(int), xs.astype(int)
    y1, x1 = np.minimum(y0 + 1, h - 1), np.minimum(x0 + 1, w - 1)
    fy = (ys - y0).reshape(-1, 1).astype(np.float32)
    fx = (xs - x0).reshape(1, -1).astype(np.float32)
    if a.ndim == 3:
        fy, fx = fy[:, :, None], fx[:, :, None]
    top = a[y0][:, x0] * (1 - fx) + a[y0][:, x1] * fx
    bot = a[y1][:, x0] * (1 - fx) + a[y1][:, x1] * fx
    return (top * (1 - fy) + bot * fy).astype(np.float32)


def place_character(character_rgb, alpha, plate_shape, scale=None,
                    center_x=0.5, bottom_y=1.0, depth_value=None,
                    premultiply=True):
    """Place a character onto a plate-sized canvas WITHOUT stretching:
    aspect is preserved, the character's height is ``scale`` × plate
    height (default: depth-aware via placement_for_depth when a depth
    value is given, else 0.9), centred at ``center_x`` and standing
    with its feet at ``bottom_y`` (fractions of the plate). Overflow
    is clipped. Returns {rgb, alpha, placement} canvases ready for
    composite(). Previously the CLI stretched the character to the
    plate's exact shape, distorting any mismatched aspect."""
    char = _as_rgb(character_rgb, "character")
    a = _as_gray(alpha, char.shape[:2], "alpha")
    try:
        ph_raw, pw_raw = plate_shape
    except (TypeError, ValueError):
        raise ValueError(
            f"plate_shape must be (h, w), got {plate_shape!r}") from None
    dims = []
    for v in (ph_raw, pw_raw):
        if isinstance(v, (bool, np.bool_, str, bytes)):
            raise ValueError(
                f"plate_shape must be (h, w) of positive integers, "
                f"got {plate_shape!r}")
        try:
            iv = int(v)
        except (TypeError, ValueError, OverflowError):
            raise ValueError(
                f"plate_shape must be (h, w) of positive integers, "
                f"got {plate_shape!r}") from None
        if iv != v or iv < 1:
            raise ValueError(
                f"plate_shape must be (h, w) of positive integers, "
                f"got {plate_shape!r}")
        dims.append(iv)
    ph, pw = dims
    if ph * pw > 64_000_000:
        # The canvases are allocated at plate size; an absurd
        # plate_shape (a swapped width/height from a form, say)
        # died with a raw MemoryError instead of a plain refusal.
        raise ValueError(
            f"plate_shape {plate_shape!r} is over 64 megapixels; "
            "refusing to allocate the stage canvas")
    adjustments = []
    y_offset = 0.0
    depth_used = None
    if scale is None:
        if depth_value is not None:
            hint = placement_for_depth(depth_value, adjustments)
            scale, y_offset = hint["scale"], hint["y_offset_frac"]
            depth_used = _finite(depth_value, "depth_value",
                                 0.0, 1.0)
        else:
            scale = 0.9
    elif depth_value is not None:
        # Both given: the explicit scale wins and the depth hint
        # (scale AND y offset) is dropped — say so, and still
        # validate the depth value instead of ignoring junk.
        _finite(depth_value, "depth_value", 0.0, 1.0, adjustments)
        adjustments.append(
            "depth_value ignored for placement because an "
            "explicit scale was given")
    scale = _finite(scale, "scale", 0.05, 4.0, adjustments)
    cx = _finite(center_x, "center_x", -1.0, 2.0, adjustments)
    by = _finite(bottom_y, "bottom_y", -1.0, 2.0, adjustments) + y_offset
    out_h = max(1, int(round(ph * scale)))
    out_w = max(1, int(round(out_h * char.shape[1] / char.shape[0])))
    x0 = int(round(cx * pw - out_w / 2))
    y0 = int(round(by * ph - out_h))
    canvas_rgb = np.zeros((ph, pw, 3), np.float32)
    canvas_a = np.zeros((ph, pw), np.float32)
    sx0, sy0 = max(0, -x0), max(0, -y0)
    dx0, dy0 = max(0, x0), max(0, y0)
    w = min(out_w - sx0, pw - dx0)
    h = min(out_h - sy0, ph - dy0)
    if w > 0 and h > 0:
        # Resize only what lands on the plate (see _resize_visible):
        # the full placed size can be gigapixels for extreme-aspect
        # characters even though the plate is small.
        placed_a = _resize_visible(a, out_h, out_w, sy0, sx0, h, w)
        if premultiply:
            # Resize premultiplied, then un-premultiply: resizing
            # straight RGB and alpha separately lets the RGB stored
            # under transparent pixels (usually black in a cutout
            # PNG) bleed into semi-transparent edge pixels -- a
            # dark fringe around the placed character. Callers
            # re-placing a DEPTH map through here pass
            # premultiply=False: depth is data, and premultiplying
            # would darken its edges toward the background value.
            placed_rgb = _resize_visible(
                char * a[..., None], out_h, out_w, sy0, sx0, h, w)
            safe_a = np.where(placed_a > 1e-6, placed_a, 1.0)
            placed_rgb = np.where(
                placed_a[..., None] > 1e-6,
                placed_rgb / safe_a[..., None], 0.0)
            canvas_rgb[dy0:dy0 + h, dx0:dx0 + w] = np.clip(
                placed_rgb, 0.0, 1.0)
        else:
            canvas_rgb[dy0:dy0 + h, dx0:dx0 + w] = _resize_visible(
                char, out_h, out_w, sy0, sx0, h, w)
        canvas_a[dy0:dy0 + h, dx0:dx0 + w] = placed_a
        visible_box = [dx0, dy0, w, h]
        visible_fraction = (w * h) / float(out_w * out_h)
    else:
        visible_box, visible_fraction = None, 0.0
    return {"rgb": canvas_rgb, "alpha": canvas_a,
            "placement": {"scale": scale, "center_x": cx,
                          "bottom_y": by, "depth_value": depth_used,
                          "box": [x0, y0, out_w, out_h],
                          "visible_box": visible_box,
                          "visible_fraction": visible_fraction,
                          "clipped": visible_fraction < 1.0,
                          "adjustments": adjustments}}



def _shadow_tint_rgb(shadow_color, rig_light, sample):
    """Shadow colour: explicit hex/tuple wins; else derived
    from the Relight rig key (its colour darkened toward the
    plate mean -- warm key, cool-ish shade); else None
    (neutral darkening, legacy)."""
    if shadow_color:
        if isinstance(shadow_color, str):
            text = shadow_color.strip().lstrip("#")
            if len(text) == 6:
                try:
                    return np.array(
                        [int(text[i:i + 2], 16) / 255.0
                         for i in (0, 2, 4)], np.float32) * 0.55
                except ValueError:
                    pass
            raise ValueError(
                f"shadow_color {shadow_color!r} is not a hex "
                "colour")
        rgb = np.asarray(shadow_color, np.float32)
        if rgb.shape != (3,) or not np.all(np.isfinite(rgb)):
            raise ValueError(
                "shadow_color must be a hex colour or (r, g, b)")
        return np.clip(rgb, 0, 1) * 0.55
    if rig_light and rig_light.get("color"):
        tint = _shadow_tint_rgb(rig_light["color"], None, sample)
        plate_mean = np.asarray(
            sample.get("mean_color", (0.3, 0.3, 0.3)), np.float32)
        return np.clip(tint * 0.7 + plate_mean * 0.25, 0, 1)
    return None


def match_character_to_plate(character_rgb, alpha, plate,
                             strength=0.6):
    """Colour-match helper: per-channel gain + luminance shift
    from masked character stats toward plate stats, mixed by
    strength 0..1. Returns (rgb, report) -- the report names
    the measured means so the match is inspectable, not magic."""
    char = _as_rgb(character_rgb, "character")
    plate_rgb = _as_rgb(plate, "plate")
    a = _as_gray(alpha, char.shape[:2], "alpha")
    strength = _finite(strength, "color_match", 0.0, 1.0)
    mask = a > 0.5
    char_mean = (char[mask].mean(axis=0) if mask.any()
                 else char.reshape(-1, 3).mean(axis=0))
    plate_mean = plate_rgb.reshape(-1, 3).mean(axis=0)
    gain = np.clip(plate_mean / np.maximum(char_mean, 1e-4),
                   0.5, 2.0)
    matched = char * (1.0 + (gain - 1.0) * strength)
    lum_shift = (float(plate_mean.mean())
                 - float(char_mean.mean())) * 0.5 * strength
    matched = np.clip(matched + lum_shift, 0, 1)
    return matched.astype(np.float32), {
        "character_mean": [float(c) for c in char_mean],
        "plate_mean": [float(c) for c in plate_mean],
        "gain": [float(g) for g in gain],
        "strength": strength}


def _composite_one(character_rgb, alpha, base, sample, depth=None,
                   shadow_opacity=0.55, shadow_softness=6,
                   rim_strength=0.8, options=None,
                   light_position=None, adjustments=None,
                   shadow_length=1.0, shadow_direction=0.0,
                   shadow_contact=1.0, shadow_floor=0.0,
                   shadow_color=None, rig_light=None):
    """One placed character over ``base`` (plate or the running
    multi-character composite). ``sample`` is the PLATE's light
    sample, so every character in a multi staging is rim-lit
    from the plate, not from whoever was drawn before them.
    The shadow darkens ``base`` -- including characters behind
    this one, which is what a nearer character's shadow does."""
    adjustments = adjustments if adjustments is not None else []
    opts = validate_stage_options(options)
    # Shadow shaping: explicit args win, stage_options fill in.
    if options:
        if shadow_length == 1.0:
            shadow_length = opts["shadow_length"]
        if shadow_direction == 0.0:
            shadow_direction = opts["shadow_direction"]
        if shadow_contact == 1.0:
            shadow_contact = opts["shadow_contact"]
        if shadow_floor == 0.0:
            shadow_floor = opts["shadow_floor"]
    char = _as_rgb(character_rgb, "character")
    if char.shape != base.shape:
        raise ValueError(f"character shape {char.shape} does not match "
                         f"plate shape {base.shape} — resize/place "
                         "the character on the plate first")
    a = _as_gray(alpha, char.shape[:2], "alpha")
    # Relight rig drives Stage (v0.316.2): key direction ->
    # shadow geometry, key colour -> rim + shadow tint, key
    # intensity -> shadow opacity scale.
    rig_info = None
    if rig_light:
        light_position = rig_key_light_position(
            rig_light.get("azimuth", 315),
            rig_light.get("elevation", 45))
        intensity = _finite(rig_light.get("intensity", 1.6),
                            "rig intensity", 0.0, 10.0,
                            adjustments)
        shadow_opacity = min(
            1.0, shadow_opacity
            * max(0.25, min(1.5, intensity / 1.6)))
        rig_info = {"azimuth": rig_light.get("azimuth"),
                    "elevation": rig_light.get("elevation"),
                    "color": rig_light.get("color"),
                    "intensity": intensity,
                    "role": rig_light.get("role", "key")}
    if light_position is None:
        rad = math.radians(sample["azimuth_deg"])
        light_position = (math.sin(rad) * 0.8, 1.35,
                          math.cos(rad) * 0.8)
    light_position = validate_light_position(light_position,
                                             adjustments)
    geo = light_shadow_geometry(light_position)
    if rig_info:
        geo = {**geo, "rig": rig_info}
    shadow = cast_shadow(
        a, light_position=light_position,
        opacity=shadow_opacity, softness=shadow_softness,
        depth=depth, adjustments=adjustments,
        length_mult=shadow_length,
        direction_deg=shadow_direction,
        contact_strength=shadow_contact,
        floor_offset=shadow_floor)
    rim_color = sample["bright_color"]
    if rig_light and rig_light.get("color"):
        tint = _shadow_tint_rgb(rig_light["color"], None, sample)
        rim_color = [float(c) for c in np.clip(tint / 0.55, 0, 1)]
    lit = rim_light(char, a, rim_color,
                    azimuth_deg=geo["azimuth_deg"],
                    strength=rim_strength, adjustments=adjustments)
    shadow_tint = _shadow_tint_rgb(shadow_color, rig_light,
                                   sample)
    if options:
        image, shadow = _apply_stage_options(
            lit, a, base, shadow, sample, opts,
            shadow_tint=shadow_tint)
    else:
        grounded = base * (1.0 - shadow[:, :, None])
        if shadow_tint is not None:
            grounded = grounded + shadow_tint \
                * shadow[:, :, None] * 0.85
        image = lit * a[:, :, None] + grounded * (1.0 - a[:, :, None])
    return np.clip(image, 0.0, 1.0), shadow, geo


def composite(character_rgb, alpha, plate, depth=None,
              shadow_opacity=0.55, shadow_softness=6, rim_strength=0.8,
              options=None, light_position=None, **shadow_kw):
    """Full Character Stage composite preview on the plate. Returns
    {image, shadow, plate_sample, light}; an explicit XYZ
    ``light_position`` (or align preset name) drives the cast
    shadow + rim direction, otherwise the plate's sampled light
    azimuth is converted to a light position so the shadow is
    always floor-projected and visible."""
    plate_rgb = _as_rgb(plate, "plate")
    sample = sample_plate(plate_rgb)
    adjustments = []
    image, shadow, geo = _composite_one(
        character_rgb, alpha, plate_rgb, sample, depth=depth,
        shadow_opacity=shadow_opacity,
        shadow_softness=shadow_softness,
        rim_strength=rim_strength, options=options,
        light_position=light_position, adjustments=adjustments,
        **shadow_kw)
    return {"image": image, "shadow": shadow,
            "plate_sample": sample, "adjustments": adjustments,
            "light": geo}


def composite_multi(characters, plate, shadow_opacity=0.55,
                    shadow_softness=6, rim_strength=0.8,
                    options=None, light_position=None,
                    **shadow_kw):
    """Multi-character staging (bundle 17): 2+ placed characters
    on one plate, drawn back-to-front by ``depth_order``
    (smaller = farther, drawn first; larger = nearer, drawn
    over -- and its shadow falls on -- the characters behind).
    Ties keep input order. Each entry: {name, rgb, alpha,
    depth?, depth_order?, shadow_opacity?, shadow_softness?,
    rim_strength?} with rgb/alpha already placed at plate size
    (place_character). One plate sample + one light drive every
    character's rim/shadow so the group shares the plate's
    light. Returns {image, shadow (combined), plate_sample,
    light, adjustments, draw_order: [names back-to-front]}."""
    plate_rgb = _as_rgb(plate, "plate")
    if not isinstance(characters, (list, tuple)) or \
            not characters:
        raise ValueError(
            "multi-character staging needs at least one "
            "character")
    if len(characters) > 12:
        raise ValueError(
            f"{len(characters)} characters is over the "
            "12-character stage limit")
    entries = []
    for i, entry in enumerate(characters):
        if not isinstance(entry, dict):
            raise ValueError(
                f"character {i + 1} must be an object")
        if "rgb" not in entry or "alpha" not in entry:
            raise ValueError(
                f"character {i + 1} needs placed rgb + alpha")
        order = entry.get("depth_order", i)
        if isinstance(order, bool) or not isinstance(
                order, (int, float)) or not math.isfinite(order):
            raise ValueError(
                f"character {i + 1} depth_order {order!r} "
                "must be a number (smaller = farther back)")
        entries.append((float(order), i, entry))
    entries.sort(key=lambda item: (item[0], item[1]))
    sample = sample_plate(plate_rgb)
    adjustments = []
    image = plate_rgb
    combined_shadow = np.zeros(plate_rgb.shape[:2], np.float32)
    geo = None
    draw_order = []
    for order, i, entry in entries:
        name = str(entry.get("name") or f"Character {i + 1}")
        image, shadow, geo = _composite_one(
            entry["rgb"], entry["alpha"], image, sample,
            depth=entry.get("depth"),
            shadow_opacity=entry.get("shadow_opacity",
                                     shadow_opacity),
            shadow_softness=entry.get("shadow_softness",
                                      shadow_softness),
            rim_strength=entry.get("rim_strength", rim_strength),
            options=options, light_position=light_position,
            adjustments=adjustments, **shadow_kw)
        combined_shadow = np.maximum(combined_shadow, shadow)
        draw_order.append({"name": name, "depth_order": order,
                           "index": i})
    return {"image": np.clip(image, 0.0, 1.0),
            "shadow": combined_shadow, "plate_sample": sample,
            "adjustments": adjustments, "light": geo,
            "draw_order": draw_order}


# --- Stage options (John 2026-12-20, 150-features bundle 3/3) -----
STAGE_OPTION_DEFAULTS = {
    "opacity": 1.0, "scale_x": 1.0, "scale_y": 1.0,
    "rotation_deg": 0.0, "flip_horizontal": 0.0, "feather": 0.0,
    "erode_alpha": 0.0, "dilate_alpha": 0.0, "outline_width": 0.0,
    "outline_strength": 0.0, "glow_strength": 0.0,
    "shadow_offset_x": 0.0, "shadow_offset_y": 0.0,
    "shadow_length": 1.0, "shadow_direction": 0.0,
    "shadow_contact": 1.0, "shadow_floor": 0.0,
    "shadow_blur_extra": 0.0, "shadow_color_mix": 0.0,
    "contact_radius": 0.0, "reflection_opacity": 0.0,
    "reflection_blur": 0.0, "reflection_offset": 0.0,
    "color_match": 0.0, "temperature_match": 0.0,
    "brightness_match": 0.0, "contrast_match": 0.0,
    "saturation_match": 0.0, "fog_strength": 0.0,
    "depth_blur": 0.0, "rim_width": 0.0, "rim_color_mix": 0.0,
    "light_wrap": 0.0, "ambient_occlusion": 0.0,
    "ground_darkening": 0.0, "backdrop_blur": 0.0,
    "backdrop_dim": 0.0, "backdrop_saturation": 1.0,
    "character_saturation": 1.0, "character_brightness": 0.0,
    "character_contrast": 1.0, "character_temperature": 0.0,
    "character_sharpen": 0.0, "character_blur": 0.0,
    "grain_match": 0.0, "vignette": 0.0, "blend_screen": 0.0,
    "blend_multiply": 0.0, "blend_overlay": 0.0,
}


# Per-option allowed ranges; validate_stage_options clamps into
# them. One shared -10..10 range used to let opacity=5, scale=-1
# (mirrored/garbage warp) and grain_match<0 (crash in rng.normal)
# through as if they were real settings.
STAGE_OPTION_RANGES = {
    "opacity": (0.0, 1.0),
    "scale_x": (0.1, 4.0), "scale_y": (0.1, 4.0),
    "rotation_deg": (-180.0, 180.0),
    "flip_horizontal": (0.0, 1.0),
    "feather": (0.0, 64.0), "erode_alpha": (0.0, 64.0),
    "dilate_alpha": (0.0, 64.0), "outline_width": (0.0, 64.0),
    "outline_strength": (0.0, 1.0), "glow_strength": (0.0, 1.0),
    "shadow_offset_x": (-128.0, 128.0),
    "shadow_offset_y": (-128.0, 128.0),
    "shadow_length": (0.05, 4.0),
    "shadow_direction": (-360.0, 360.0),
    "shadow_contact": (0.0, 2.0),
    "shadow_floor": (-0.5, 1.0),
    "shadow_blur_extra": (0.0, 64.0), "shadow_color_mix": (0.0, 1.0),
    "contact_radius": (0.0, 64.0),
    "reflection_opacity": (0.0, 1.0), "reflection_blur": (0.0, 64.0),
    "reflection_offset": (0.0, 64.0),
    "color_match": (0.0, 1.0),
    "temperature_match": (-1.0, 1.0),
    "brightness_match": (-1.0, 1.0),
    "contrast_match": (-1.0, 1.0),
    "saturation_match": (-1.0, 1.0),
    "fog_strength": (0.0, 1.0), "depth_blur": (0.0, 64.0),
    "rim_width": (0.0, 64.0), "rim_color_mix": (0.0, 1.0),
    "light_wrap": (0.0, 1.0), "ambient_occlusion": (0.0, 1.0),
    "ground_darkening": (0.0, 1.0),
    "backdrop_blur": (0.0, 64.0), "backdrop_dim": (0.0, 1.0),
    "backdrop_saturation": (0.0, 2.0),
    "character_saturation": (0.0, 2.0),
    "character_brightness": (-1.0, 1.0),
    "character_contrast": (0.0, 2.0),
    "character_temperature": (-1.0, 1.0),
    "character_sharpen": (0.0, 2.0), "character_blur": (0.0, 1.0),
    "grain_match": (0.0, 1.0), "vignette": (0.0, 1.0),
    "blend_screen": (0.0, 1.0), "blend_multiply": (0.0, 1.0),
    "blend_overlay": (0.0, 1.0),
}


def validate_stage_options(options):
    opts = dict(STAGE_OPTION_DEFAULTS)
    if options is None:
        return opts
    if not isinstance(options, dict):
        raise ValueError("stage options must be an object")
    unknown = set(options) - set(STAGE_OPTION_DEFAULTS)
    if unknown:
        raise ValueError(f"unknown stage option(s) {sorted(unknown)}")
    for k, v in options.items():
        if isinstance(v, bool):
            v = 1.0 if v else 0.0
        lo, hi = STAGE_OPTION_RANGES[k]
        opts[k] = float(_finite(v, k, lo, hi))
    return opts


def _apply_stage_options(char, a, plate_rgb, shadow, sample, o,
                         shadow_tint=None):
    import cv2
    h, w = a.shape
    if o["flip_horizontal"] >= 0.5:
        char, a = char[:, ::-1].copy(), a[:, ::-1].copy()
        shadow = shadow[:, ::-1].copy()
    if o["rotation_deg"] or o["scale_x"] != 1 or o["scale_y"] != 1:
        # Forward src->dst matrix T(centre) * R * S * T(-centre):
        # scale about the frame centre, then rotate about it
        # (cv2 convention: positive angle = counter-clockwise).
        # Scaling the rows of a rotation matrix instead scaled
        # about the origin, dragging the centre off-frame and
        # shearing the result. The shadow silhouette follows the
        # same transform so it stays under the character.
        cx, cy = (w - 1) / 2.0, (h - 1) / 2.0
        rad = math.radians(o["rotation_deg"])
        cos_r, sin_r = math.cos(rad), math.sin(rad)
        rot = np.array([[cos_r, sin_r, 0.0],
                        [-sin_r, cos_r, 0.0],
                        [0.0, 0.0, 1.0]])
        scale = np.diag([o["scale_x"], o["scale_y"], 1.0])
        to_centre = np.array([[1.0, 0.0, cx], [0.0, 1.0, cy],
                              [0.0, 0.0, 1.0]])
        from_centre = np.array([[1.0, 0.0, -cx], [0.0, 1.0, -cy],
                                [0.0, 0.0, 1.0]])
        m = (to_centre @ rot @ scale @ from_centre)[:2]
        char = cv2.warpAffine(char, m, (w, h))
        a = cv2.warpAffine(a, m, (w, h))
        shadow = cv2.warpAffine(shadow, m, (w, h))
    if o["erode_alpha"] > 0:
        a = cv2.erode(a, np.ones((3, 3), np.uint8),
                      iterations=max(1, int(o["erode_alpha"])))
    if o["dilate_alpha"] > 0:
        a = cv2.dilate(a, np.ones((3, 3), np.uint8),
                       iterations=max(1, int(o["dilate_alpha"])))
    if o["feather"] > 0:
        k = max(1, int(o["feather"])) * 2 + 1
        a = cv2.GaussianBlur(a, (k, k), 0)
    # character colour
    lum = char.mean(axis=2, keepdims=True)
    char = lum + (char - lum) * o["character_saturation"]
    char = (char - 0.5) * o["character_contrast"] + 0.5 \
        + o["character_brightness"]
    if o["character_temperature"]:
        char = char * np.array(
            [1 + 0.2 * o["character_temperature"], 1.0,
             1 - 0.2 * o["character_temperature"]], np.float32)
    if o["character_sharpen"]:
        char = char + (char - cv2.GaussianBlur(char, (3, 3), 0)) \
            * o["character_sharpen"]
    if o["character_blur"]:
        char = char * (1 - o["character_blur"]) + \
            cv2.GaussianBlur(char, (7, 7), 0) * o["character_blur"]
    # plate matching
    plate_mean = plate_rgb.reshape(-1, 3).mean(axis=0)
    # Masked character mean: transparent pixels are not the
    # character -- including them skewed every match helper
    # toward the (usually black) matte surround.
    mask = a > 0.5
    char_mean = (char[mask].mean(axis=0) if mask.any()
                 else char.reshape(-1, 3).mean(axis=0))
    if o["color_match"]:
        char = char + (plate_mean - char_mean) * o["color_match"] * 0.5
    if o["temperature_match"]:
        char = char * (1 + (plate_mean - char_mean)
                       * o["temperature_match"] * 0.5)
    if o["brightness_match"]:
        char = char + (plate_mean.mean() - char_mean.mean()) \
            * o["brightness_match"]
    if o["contrast_match"]:
        char = (char - 0.5) * (1 + o["contrast_match"] * 0.5) + 0.5
    if o["saturation_match"]:
        lum = char.mean(axis=2, keepdims=True)
        char = lum + (char - lum) * (1 + o["saturation_match"] * 0.5)
    char = np.clip(char, 0, 1)
    # backdrop
    plate = plate_rgb
    if o["backdrop_blur"]:
        # <=1 is the original mix amount; >1 is a blur radius in
        # pixels (full mix). Using a radius as a mix weight
        # extrapolated the plate far outside [0, 1].
        if o["backdrop_blur"] <= 1:
            plate = plate * (1 - o["backdrop_blur"]) + \
                cv2.GaussianBlur(plate, (15, 15), 0) \
                * o["backdrop_blur"]
        else:
            k = int(round(o["backdrop_blur"])) * 2 + 1
            plate = cv2.GaussianBlur(plate, (k, k), 0)
    if o["backdrop_dim"]:
        plate = plate * (1 - 0.6 * o["backdrop_dim"])
    if o["backdrop_saturation"] != 1:
        lum = plate.mean(axis=2, keepdims=True)
        plate = lum + (plate - lum) * o["backdrop_saturation"]
    if o["fog_strength"]:
        fog = np.array(sample.get("bright_color", (0.7, 0.75, 0.85)),
                       np.float32)
        plate = plate * (1 - o["fog_strength"] * 0.5) \
            + fog * o["fog_strength"] * 0.5
    if o["ground_darkening"]:
        grad = np.linspace(0, 1, h, dtype=np.float32)[:, None, None]
        plate = plate * (1 - grad * o["ground_darkening"] * 0.6)
    # shadow shaping
    if o["shadow_offset_x"] or o["shadow_offset_y"]:
        shadow = _shift(shadow, int(round(o["shadow_offset_y"])),
                        int(round(o["shadow_offset_x"])))
    if o["shadow_blur_extra"] > 0:
        k = max(1, int(o["shadow_blur_extra"])) * 2 + 1
        shadow = cv2.GaussianBlur(shadow, (k, k), 0)
    if o["contact_radius"] > 0:
        contact = cv2.GaussianBlur(
            a, (max(1, int(o["contact_radius"])) * 2 + 1,) * 2, 0)
        shadow = np.clip(shadow + contact * 0.3, 0, 1)
    if o["ambient_occlusion"]:
        ao = cv2.GaussianBlur(a, (21, 21), 0)
        shadow = np.clip(shadow + ao * o["ambient_occlusion"] * 0.4,
                         0, 1)
    grounded = plate * (1.0 - shadow[:, :, None])
    if shadow_tint is not None:
        tint = np.asarray(shadow_tint, np.float32)
        grounded = grounded + tint * shadow[:, :, None] * 0.85
    if o["shadow_color_mix"]:
        tint = np.array(sample.get("bright_color", (0.3, 0.35, 0.6)),
                        np.float32)
        grounded = grounded * (1 - shadow[:, :, None]
                               * o["shadow_color_mix"] * 0.5) \
            + tint * shadow[:, :, None] * o["shadow_color_mix"] * 0.2
    # reflection under the character
    if o["reflection_opacity"]:
        # Anchor the reflection at the character's feet (alpha
        # bbox bottom), not the frame bottom.
        rows = np.where(a.max(axis=1) > 0.5)[0]
        bottom = int(rows.max()) if len(rows) else h - 1
        anchor = 2 * bottom - h + 1
        refl = np.stack([_shift(char[::-1][..., c], anchor, 0)
                         for c in range(3)], axis=2)
        refl_a = _shift(a[::-1].copy(), anchor, 0)
        off = int(round(o["reflection_offset"]))
        if off:
            refl = np.stack([_shift(refl[..., c], off, 0)
                             for c in range(3)], axis=2)
            refl_a = _shift(refl_a, off, 0)
        if o["reflection_blur"]:
            k = max(1, int(round(o["reflection_blur"]))) * 2 + 1
            refl = cv2.GaussianBlur(refl, (k, k), 0)
        mix = refl_a * o["reflection_opacity"] * (1 - a)
        grounded = grounded * (1 - mix[..., None]) \
            + refl * mix[..., None]
    # rim width / colour, light wrap, outline, glow
    if o["rim_width"] or o["rim_color_mix"] or o["light_wrap"]:
        edge = np.clip(a - cv2.GaussianBlur(
            a, (max(1, int(o["rim_width"]) + 1) * 2 + 1,) * 2, 0),
            0, 1) * 2
        tint = np.array(sample.get("bright_color", (1, 1, 1)),
                        np.float32)
        strength = max(o["rim_color_mix"], o["light_wrap"], 0.3)
        char = np.clip(char + edge[..., None] * tint * strength, 0, 1)
    alpha_eff = np.clip(a * o["opacity"], 0, 1)
    image = char * alpha_eff[:, :, None] \
        + grounded * (1.0 - alpha_eff[:, :, None])
    if o["outline_strength"]:
        edge = np.clip(cv2.dilate(
            a, np.ones((3, 3), np.uint8),
            iterations=max(1, int(o["outline_width"]) or 1)) - a, 0, 1)
        image = image * (1 - edge[..., None] * o["outline_strength"])
    if o["glow_strength"]:
        glow = cv2.GaussianBlur(alpha_eff, (15, 15), 0)
        image = np.clip(image + glow[..., None]
                        * o["glow_strength"] * 0.4, 0, 1)
    if o["depth_blur"]:
        # Same convention as backdrop_blur: <=1 mix, >1 radius.
        if o["depth_blur"] <= 1:
            image = image * (1 - o["depth_blur"] * 0.5) + \
                cv2.GaussianBlur(image, (9, 9), 0) \
                * o["depth_blur"] * 0.5
        else:
            k = int(round(o["depth_blur"])) * 2 + 1
            image = cv2.GaussianBlur(image, (k, k), 0)
    # blend modes (mix amounts)
    if o["blend_screen"]:
        screen = 1 - (1 - image) * (1 - char)
        image = image * (1 - o["blend_screen"] * alpha_eff[..., None]) \
            + screen * o["blend_screen"] * alpha_eff[..., None]
    if o["blend_multiply"]:
        mult = image * char
        image = image * (1 - o["blend_multiply"] * alpha_eff[..., None]) \
            + mult * o["blend_multiply"] * alpha_eff[..., None]
    if o["blend_overlay"]:
        overlay = np.where(image < 0.5, 2 * image * char,
                           1 - 2 * (1 - image) * (1 - char))
        image = image * (1 - o["blend_overlay"] * alpha_eff[..., None]) \
            + overlay * o["blend_overlay"] * alpha_eff[..., None]
    if o["grain_match"]:
        rng = np.random.default_rng(11)
        image = image + rng.normal(
            0, 0.04 * o["grain_match"], (h, w)).astype(np.float32)[
                ..., None]
    if o["vignette"]:
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        d = np.sqrt(((xx / max(w - 1, 1) - 0.5) * 2) ** 2
                    + ((yy / max(h - 1, 1) - 0.5) * 2) ** 2)
        image = image * (1 - np.clip(d - 0.7, 0, 1)[..., None]
                         * o["vignette"] * 0.7)
    return np.clip(image, 0, 1), shadow
