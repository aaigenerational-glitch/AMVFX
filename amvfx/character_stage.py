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
    return np.clip(shadow * (0.35 + 0.65 * feet) * strength, 0.0, 1.0)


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


def composite(character_rgb, alpha, plate, depth=None,
              shadow_opacity=0.55, shadow_softness=6, rim_strength=0.8,
              options=None):
    """Full Character Stage composite preview on the plate. Returns
    {image, shadow, plate_sample}; the plate's sampled light drives
    both the shadow direction and the rim colour/direction."""
    plate_rgb = _as_rgb(plate, "plate")
    char = _as_rgb(character_rgb, "character")
    if char.shape != plate_rgb.shape:
        raise ValueError(f"character shape {char.shape} does not match "
                         f"plate shape {plate_rgb.shape} — resize/place "
                         "the character on the plate first")
    a = _as_gray(alpha, char.shape[:2], "alpha")
    sample = sample_plate(plate_rgb)
    adjustments = []
    shadow = contact_shadow(a, depth=depth, opacity=shadow_opacity,
                            softness=shadow_softness,
                            light_azimuth_deg=sample["azimuth_deg"],
                            adjustments=adjustments)
    lit = rim_light(char, a, sample["bright_color"],
                    azimuth_deg=sample["azimuth_deg"],
                    strength=rim_strength, adjustments=adjustments)
    opts = validate_stage_options(options)
    if options:
        image, shadow = _apply_stage_options(
            lit, a, plate_rgb, shadow, sample, opts)
    else:
        grounded = plate_rgb * (1.0 - shadow[:, :, None])
        image = lit * a[:, :, None] + grounded * (1.0 - a[:, :, None])
    return {"image": np.clip(image, 0.0, 1.0), "shadow": shadow,
            "plate_sample": sample, "adjustments": adjustments}


# --- Stage options (John 2026-12-20, 150-features bundle 3/3) -----
STAGE_OPTION_DEFAULTS = {
    "opacity": 1.0, "scale_x": 1.0, "scale_y": 1.0,
    "rotation_deg": 0.0, "flip_horizontal": 0.0, "feather": 0.0,
    "erode_alpha": 0.0, "dilate_alpha": 0.0, "outline_width": 0.0,
    "outline_strength": 0.0, "glow_strength": 0.0,
    "shadow_offset_x": 0.0, "shadow_offset_y": 0.0,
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
        opts[k] = float(_finite(v, k, -10, 10))
    return opts


def _apply_stage_options(char, a, plate_rgb, shadow, sample, o):
    import cv2
    h, w = a.shape
    if o["flip_horizontal"] >= 0.5:
        char, a = char[:, ::-1].copy(), a[:, ::-1].copy()
    if o["rotation_deg"] or o["scale_x"] != 1 or o["scale_y"] != 1:
        m = cv2.getRotationMatrix2D((w / 2, h / 2),
                                    o["rotation_deg"], 1.0)
        m[0, 0] *= o["scale_x"]; m[0, 1] *= o["scale_x"]
        m[1, 0] *= o["scale_y"]; m[1, 1] *= o["scale_y"]
        char = cv2.warpAffine(char, m, (w, h))
        a = cv2.warpAffine(a, m, (w, h))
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
    char_mean = char.reshape(-1, 3).mean(axis=0)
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
        plate = plate * (1 - o["backdrop_blur"]) + \
            cv2.GaussianBlur(plate, (15, 15), 0) * o["backdrop_blur"]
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
            refl = cv2.GaussianBlur(refl, (9, 9), 0)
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
        image = image * (1 - o["depth_blur"] * 0.5) + \
            cv2.GaussianBlur(image, (9, 9), 0) * o["depth_blur"] * 0.5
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
