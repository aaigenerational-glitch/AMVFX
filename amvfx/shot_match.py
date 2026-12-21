"""Shot matching estimate (bundle 16).

Estimate the white-balance / exposure / saturation correction
that moves one frame toward a gallery still, from robust frame
statistics (trimmed means over unclipped pixels). This is an
*estimate* -- it matches overall colour statistics, not objects
or local lighting -- and every surface that shows it says so.
The result is expressed as ordinary Color Correction layer
params (colour.exposure + colour.balance), so the match stays
editable in the chain like any other grade instead of being a
hidden transform.

Temperature/tint invert the exact post-chain gains in
relight._post_subject: temperature scales R by (1+0.25t) and B
by (1-0.25t); tint scales G by (1+0.15t). Saturation inverts
lum + (img-lum)*s, measured as mean chroma distance from the
per-pixel mean (the same lum the post chain uses).
"""
import math

import numpy as np

# Params are clamped inside the colour.exposure / colour.balance
# ranges, well short of the extremes a near-black or single-colour
# frame would otherwise demand.
_EXPOSURE_RANGE = (0.25, 3.0)
_SATURATION_RANGE = (0.0, 2.5)
_MAX_SAMPLE = 256  # downsample stride target (per axis)


def _rgb(img, label):
    arr = np.asarray(img, dtype=np.float64)
    if arr.ndim == 3 and arr.shape[2] >= 3:
        arr = arr[..., :3]
    elif arr.ndim == 2:
        arr = np.repeat(arr[..., None], 3, axis=2)
    else:
        raise ValueError(
            f"shot match {label} must be an image, got shape "
            f"{arr.shape}")
    if arr.size == 0 or not np.isfinite(arr).all():
        raise ValueError(f"shot match {label} is empty or "
                         "contains non-finite pixels")
    if arr.max() > 1.5:  # 0..255 input
        arr = arr / 255.0
    return np.clip(arr, 0.0, 1.0)


def _sample(img):
    step = max(1, max(img.shape[:2]) // _MAX_SAMPLE)
    return img[::step, ::step].reshape(-1, 3)


def _stats(pixels):
    """Robust colour statistics over unclipped pixels.

    Near-black/near-white pixels carry no white-balance signal
    (they are clipped, not coloured), so gains are measured on
    the mid-range; exposure uses a trimmed luminance mean so a
    few blown highlights cannot drag it.
    """
    lum = pixels.mean(axis=1)
    mid = pixels[(lum > 0.02) & (lum < 0.98)]
    usable = mid if len(mid) >= max(16, len(pixels) // 20) \
        else pixels
    # Trimmed channel means (5..95th percentile band per channel).
    means = []
    for ch in range(3):
        col = usable[:, ch]
        lo, hi = np.percentile(col, [5, 95])
        band = col[(col >= lo) & (col <= hi)]
        means.append(float(band.mean()) if len(band)
                     else float(col.mean()))
    lum_all = np.sort(lum)
    cut = max(1, len(lum_all) // 20)
    trimmed_lum = float(lum_all[cut:-cut].mean()) \
        if len(lum_all) > 2 * cut else float(lum_all.mean())
    chroma = float(np.abs(usable - usable.mean(
        axis=1, keepdims=True)).mean())
    return {
        "mean_rgb": means,
        "luminance": trimmed_lum,
        "chroma": chroma,
        "usable_pct": round(100.0 * len(usable)
                            / max(1, len(pixels)), 1),
        "sampled_pixels": int(len(pixels)),
    }


def estimate_match(source, reference, strength=1.0):
    """Estimate params moving ``source`` toward ``reference``.

    ``strength`` 0..1 scales the correction toward neutral
    (0 = no change, 1 = full estimate); values outside are
    clamped and named in ``warnings``. Returns a dict with the
    layer params, the measured statistics for both frames, and
    honest warnings (clipped frames, near-grey saturation, ...).
    """
    warnings = []
    try:
        s = float(strength)
    except (TypeError, ValueError):
        raise ValueError(f"shot match strength {strength!r} is "
                         "not a number")
    if isinstance(strength, bool) or not math.isfinite(s):
        raise ValueError(f"shot match strength {strength!r} is "
                         "not a number")
    if not 0.0 <= s <= 1.0:
        warnings.append(
            f"strength {s:g} is outside 0..1; using "
            f"{min(1.0, max(0.0, s)):g}")
        s = min(1.0, max(0.0, s))
    src = _stats(_sample(_rgb(source, "source frame")))
    ref = _stats(_sample(_rgb(reference, "gallery still")))
    for label, st in (("source frame", src),
                      ("gallery still", ref)):
        if st["usable_pct"] < 50:
            warnings.append(
                f"{label} is mostly clipped black/white "
                f"({st['usable_pct']:.0f}% usable pixels) -- "
                "the estimate is rough")
        if st["luminance"] < 0.01:
            warnings.append(
                f"{label} is near black -- exposure/WB "
                "estimate is unreliable")

    # Exposure: trimmed-luminance ratio, strength in log space
    # so 50% is halfway in stops, not halfway in gain.
    raw_exposure = ref["luminance"] / max(src["luminance"], 1e-4)
    clamped = min(_EXPOSURE_RANGE[1],
                  max(_EXPOSURE_RANGE[0], raw_exposure))
    if clamped != raw_exposure:
        warnings.append(
            f"exposure estimate x{raw_exposure:.2f} clamped "
            f"to x{clamped:.2f}")
    exposure = math.exp(s * math.log(clamped))

    # White balance: per-channel gains to the still's mean
    # colour, normalised so they carry no exposure change,
    # then inverted into temperature/tint.
    gains = [ref["mean_rgb"][ch] / max(src["mean_rgb"][ch], 1e-4)
             for ch in range(3)]
    geo = math.exp(sum(math.log(max(g, 1e-6)) for g in gains) / 3)
    gains = [g / geo for g in gains]
    rb = gains[0] / max(gains[2], 1e-6)
    # (1+0.25t)/(1-0.25t) = rb  ->  t = 4(rb-1)/(rb+1)
    temperature = 4.0 * (rb - 1.0) / (rb + 1.0)
    green = gains[1] / math.sqrt(max(gains[0] * gains[2], 1e-12))
    tint = (green - 1.0) / 0.15
    for label, value in (("temperature", temperature),
                         ("tint", tint)):
        if not -1.0 <= value <= 1.0:
            warnings.append(
                f"{label} estimate {value:.2f} is beyond the "
                "slider range; clamped (the still's cast is "
                "stronger than one balance layer can reach)")
    temperature = min(1.0, max(-1.0, temperature)) * s
    tint = min(1.0, max(-1.0, tint)) * s

    # Saturation: mean chroma ratio. A near-grey source has no
    # chroma to scale, so say so instead of dividing by ~0.
    if src["chroma"] < 0.005:
        raw_sat = 1.0
        warnings.append(
            "source frame is near grey -- saturation left "
            "unchanged (nothing to scale)")
    else:
        raw_sat = ref["chroma"] / src["chroma"]
        clamped_sat = min(_SATURATION_RANGE[1],
                          max(_SATURATION_RANGE[0], raw_sat))
        if clamped_sat != raw_sat:
            warnings.append(
                f"saturation estimate x{raw_sat:.2f} clamped "
                f"to x{clamped_sat:.2f}")
        raw_sat = clamped_sat
    saturation = 1.0 + (raw_sat - 1.0) * s

    return {
        "estimate": True,
        "strength": s,
        "params": {
            "exposure": round(exposure, 4),
            "temperature": round(temperature, 4),
            "tint": round(tint, 4),
            "saturation": round(saturation, 4),
        },
        "layers": [
            {"effect_id": "colour.exposure",
             "name": "Shot match (estimate) · exposure",
             "params": {"exposure": round(exposure, 4),
                        "contrast": 1.0, "offset": 0.0,
                        "pivot": 0.5}},
            {"effect_id": "colour.balance",
             "name": "Shot match (estimate) · balance",
             "params": {"temperature": round(temperature, 4),
                        "tint": round(tint, 4),
                        "saturation": round(saturation, 4),
                        "vibrance": 0.0, "hue_shift": 0.0}},
        ],
        "source_stats": src,
        "reference_stats": ref,
        "warnings": warnings,
        "note": ("Estimate from overall colour statistics "
                 "(white balance / exposure / saturation) -- "
                 "not a local or object match. The layers "
                 "are ordinary editable grade layers."),
    }
