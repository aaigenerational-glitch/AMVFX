"""Speed vs quality: one profile, per-pass overrides.

John, 2026-12-13: alpha 1024 quality takes a long time on GPU and
progress sits at 28%. The fix is choice, honestly labelled:
Speed / Balanced / Quality sets per-pass defaults (alpha model+size,
depth inference size, Marigold steps, encode preset); any per-pass
control overrides the profile. Balanced is the default and does NOT
force the slowest alpha path. Effective settings land in the
manifest and the resume fingerprint.
"""

PROFILES = {
    "ultra": {"alpha_size": 512, "depth_size": 196,
              "marigold_steps": 1, "encode_preset": "ultrafast",
              "skip_duplicates": True, "max_width_cap": 1280,
              "hold_threshold": 0.002},
    "speed": {"alpha_size": 512, "depth_size": 256,
              "marigold_steps": 2, "encode_preset": "veryfast",
              "hold_threshold": 0.001},
    "balanced": {"alpha_size": 512, "depth_size": 384,
                 "marigold_steps": 4, "encode_preset": "medium",
                 "hold_threshold": 0.0005},
    "quality": {"alpha_size": 1024, "depth_size": 518,
                "marigold_steps": 8, "encode_preset": "slow",
                "hold_threshold": 0.0},
}
ENCODE_PRESETS = ("ultrafast", "superfast", "veryfast", "faster",
                  "fast", "medium", "slow", "slower", "veryslow")
ALPHA_SIZES = (512, 1024)
DEPTH_SIZES = (196, 256, 384, 518)


def resolve(speed_profile="balanced", alpha_quality=None,
            alpha_size=0, depth_size=0, marigold_steps=0,
            encode_preset="", keep_blinks=True):
    """Effective per-pass settings. 0/''/None override = profile
    default. Legacy alpha_quality=True still forces 1024 unless an
    explicit alpha_size is given."""
    profile = str(speed_profile or "balanced").lower()
    if profile not in PROFILES:
        raise ValueError(
            f"speed_profile must be one of {list(PROFILES)}, "
            f"got {speed_profile!r}")
    eff = dict(PROFILES[profile])
    eff.setdefault("skip_duplicates", False)
    eff.setdefault("max_width_cap", 0)
    eff.setdefault("hold_threshold", 0.0)
    # Keep-blinks (research #5/#6): default ON, the safe side --
    # a blink/mouth move concentrated in one character region
    # breaks a hold even when the full-frame diff dilutes it
    # under the profile threshold. Only an explicit False (the
    # user unticked it / --no-keep-blinks) restores the legacy
    # full-frame-only guard; a stringly "false" must never
    # silently switch the protection off (or on).
    if keep_blinks is None:
        keep_blinks = True
    if not isinstance(keep_blinks, bool):
        raise ValueError(
            f"keep_blinks must be true or false, "
            f"got {keep_blinks!r}")
    eff["keep_blinks"] = keep_blinks
    # An explicit fast profile beats a stale legacy alpha_quality
    # checkbox (John: fastest chosen, progress still said alpha
    # 1024 -- the persisted checkbox silently overrode Speed).
    # Only an explicit alpha_size override may force 1024 then.
    # Every override that does NOT take effect is named in
    # ignored_overrides so preflight/UI can say so instead of
    # letting a checked box imply 1024 that never runs.
    ignored = []
    if alpha_quality is True and not alpha_size and \
            profile in ("speed", "ultra"):
        eff["alpha_quality_ignored"] = True
        ignored.append("alpha_quality")
    elif alpha_quality is True and not alpha_size:
        eff["alpha_size"] = 1024
    elif alpha_quality is False and not alpha_size and \
            profile == "quality":
        # Explicit legacy off beats the quality profile default.
        eff["alpha_size"] = 512
    elif alpha_quality is not None and alpha_size in ALPHA_SIZES and \
            bool(alpha_quality) != (alpha_size >= 1024):
        # Explicit size wins; the disagreeing legacy checkbox is
        # the ignored override (agreeing checkbox is redundant,
        # not ignored).
        eff["alpha_quality_ignored"] = True
        ignored.append("alpha_quality")
    eff["ignored_overrides"] = ignored
    if alpha_size:
        if int(alpha_size) not in ALPHA_SIZES:
            raise ValueError(f"alpha_size must be one of "
                             f"{ALPHA_SIZES} (or 0 for profile), "
                             f"got {alpha_size!r}")
        eff["alpha_size"] = int(alpha_size)
    if depth_size:
        if int(depth_size) not in DEPTH_SIZES:
            raise ValueError(f"depth_size must be one of "
                             f"{DEPTH_SIZES} (or 0 for profile), "
                             f"got {depth_size!r}")
        eff["depth_size"] = int(depth_size)
    if marigold_steps:
        if isinstance(marigold_steps, bool) or \
                not isinstance(marigold_steps, int) or \
                not 1 <= marigold_steps <= 100:
            raise ValueError("marigold_steps must be in [1, 100] "
                             "(or 0 for profile)")
        eff["marigold_steps"] = marigold_steps
    if encode_preset:
        preset = str(encode_preset).lower()
        if preset not in ENCODE_PRESETS:
            raise ValueError(f"encode_preset must be one of "
                             f"{ENCODE_PRESETS}, got {encode_preset!r}")
        eff["encode_preset"] = preset
    eff["speed_profile"] = profile
    eff["alpha_quality"] = eff["alpha_size"] >= 1024
    return eff


def effective_settings(speed_profile="balanced", alpha_quality=None,
                       alpha_size=0, depth_size=0, marigold_steps=0,
                       encode_preset="", keep_blinks=True):
    """The settings that will actually run, JSON-safe and complete:
    profile + every per-pass value after overrides, plus the
    overrides that were ignored. Preflight/desktop return this so
    the UI's 'Will run' line is the engine's truth, not a label."""
    eff = resolve(speed_profile, alpha_quality=alpha_quality,
                  alpha_size=alpha_size, depth_size=depth_size,
                  marigold_steps=marigold_steps,
                  encode_preset=encode_preset,
                  keep_blinks=keep_blinks)
    return {"speed_profile": eff["speed_profile"],
            "alpha_size": eff["alpha_size"],
            "alpha_quality": eff["alpha_quality"],
            "depth_size": eff["depth_size"],
            "marigold_steps": eff["marigold_steps"],
            "encode_preset": eff["encode_preset"],
            "hold_threshold": eff["hold_threshold"],
            "keep_blinks": eff["keep_blinks"],
            "max_width_cap": eff["max_width_cap"],
            "skip_duplicates": eff["skip_duplicates"],
            "ignored_overrides": list(eff["ignored_overrides"])}


# A pixel counts as changed when any channel moves by more than
# ~5/255: above re-encode ringing on a held drawing, below any real
# redraw. The changed-fraction guard is what stops a small moving
# region (a mouth, an eye blink) hiding inside a low frame-mean.
CHANGED_PIXEL_DELTA = 0.02

# Character-region guard (keep_blinks, research #5/#6): the global
# changed-fraction budget still dilutes a blink on a large frame --
# Ultra allows ~83 strongly-changed pixels at 1080p, so a 4x4 eye
# closing in a wide shot reused the previous pass and froze the
# blink. With keep_blinks on, the frame is also cut into 32px grid
# cells (plus a half-cell-offset grid, so a blink straddling a cell
# boundary cannot split itself under the guard) and the WORST cell
# must stay quiet: at most ~2 strongly-changed pixels in any cell
# (0.2% of a full cell) and a cell mean diff within 2x the profile
# threshold. Diffuse grain/compression noise spreads over every
# cell and stays under both, so each profile keeps its grain
# tolerance; concentrated character motion does not.
HOLD_CELL_SIZE = 32
HOLD_CELL_CHANGED_FRACTION = 0.002
HOLD_CELL_MEAN_FACTOR = 2.0


def _grid_cell_maxima(changed, pixel_mean):
    """(max changed count, max mean sum) over grid + offset grid.

    ``changed`` is a bool (H, W) mask, ``pixel_mean`` the per-pixel
    mean absolute channel diff. Cell sums are taken over a full
    HOLD_CELL_SIZE square denominator even at frame edges (a 1px
    stray in a partial edge cell is still 1px), so the guards are
    really "changed pixels concentrated in one character region"
    and "mean diff concentrated in one character region"."""
    import numpy as np
    cell = HOLD_CELL_SIZE
    best_changed = 0
    best_mean_sum = 0.0
    for offset in (0, cell // 2):
        for arr, is_count in ((changed, True),
                              (pixel_mean, False)):
            padded = np.pad(
                arr.astype(np.float32, copy=False),
                ((offset, 0), (offset, 0)))
            gh = -(-padded.shape[0] // cell)
            gw = -(-padded.shape[1] // cell)
            padded = np.pad(
                padded, ((0, gh * cell - padded.shape[0]),
                         (0, gw * cell - padded.shape[1])))
            sums = padded.reshape(gh, cell, gw, cell).sum(
                axis=(1, 3))
            if is_count:
                best_changed = max(best_changed,
                                   float(sums.max(initial=0.0)))
            else:
                best_mean_sum = max(
                    best_mean_sum, float(sums.max(initial=0.0)))
    return best_changed, best_mean_sum / float(cell * cell)


def frame_diff_stats(a, b, keep_blinks=False):
    """Frame-diff statistics between two frames, or None.

    Returns (mean_abs_diff, changed_pixel_fraction) -- plus, when
    ``keep_blinks`` is set, (max_cell_changed_fraction,
    max_cell_mean_abs_diff) for the character-region guard.
    Full-frame and per-channel, computed in row blocks so a 4K pair
    never allocates a second full float RGB frame. The old signature
    (every 8th pixel, channels averaged) called a frame "held" when
    only an unsampled region moved, or when colours swapped at equal
    channel mean -- the reused pass then froze that motion.
    Returns None when shapes differ (never a hold)."""
    import numpy as np
    a = np.asarray(a)
    b = np.asarray(b)
    if a.shape != b.shape or a.ndim < 2 or a.size == 0:
        return None
    total = 0.0
    changed = 0
    pixels = a.shape[0] * a.shape[1]
    changed_mask = (np.zeros(a.shape[:2], dtype=bool)
                    if keep_blinks else None)
    pixel_mean = (np.zeros(a.shape[:2], dtype=np.float32)
                  if keep_blinks else None)
    for start in range(0, a.shape[0], 256):
        block_a = a[start:start + 256].astype(np.float32, copy=False)
        block_b = b[start:start + 256].astype(np.float32, copy=False)
        diff = np.abs(block_a - block_b)
        total += float(diff.sum(dtype=np.float64))
        if diff.ndim == 3:
            mask = diff.max(axis=2) > CHANGED_PIXEL_DELTA
            if keep_blinks:
                pixel_mean[start:start + 256] = diff.mean(axis=2)
        else:
            mask = diff > CHANGED_PIXEL_DELTA
            if keep_blinks:
                pixel_mean[start:start + 256] = diff
        changed += int(mask.sum())
        if keep_blinks:
            changed_mask[start:start + 256] = mask
    stats = (total / a.size, changed / max(1, pixels))
    if not keep_blinks:
        return stats
    cell_changed, cell_mean = _grid_cell_maxima(
        changed_mask, pixel_mean)
    return stats + (cell_changed / float(HOLD_CELL_SIZE ** 2),
                    cell_mean)


def is_held(a, b, threshold, keep_blinks=True):
    """True when frame ``b`` is a held copy of ``a`` at ``threshold``.

    threshold 0 = pixel-exact only (Quality). Otherwise the mean
    absolute difference must sit under the threshold AND almost no
    pixel may have genuinely changed (guard scales with the
    threshold: balanced allows ~0.001% of pixels, ultra ~0.004% --
    a 20x10 mouth at 1080p is ~0.01% and breaks the hold).

    keep_blinks (default on): additionally the worst 32px grid
    cell (grid + half-offset grid) must stay quiet -- see
    HOLD_CELL_* above -- so blink-sized motion concentrated in one
    character region breaks the hold even when the full-frame
    guards dilute it under the budget. keep_blinks=False is the
    explicit legacy full-frame-only behaviour."""
    if keep_blinks is None:
        keep_blinks = True
    if not isinstance(keep_blinks, bool):
        raise ValueError(
            f"keep_blinks must be true or false, "
            f"got {keep_blinks!r}")
    stats = frame_diff_stats(a, b, keep_blinks=keep_blinks)
    if stats is None:
        return False
    mean_abs, changed_fraction = stats[:2]
    if threshold <= 0:
        return mean_abs == 0.0
    if not (mean_abs < threshold
            and changed_fraction <= threshold * 0.02):
        return False
    if not keep_blinks:
        return True
    cell_changed_fraction, cell_mean = stats[2:]
    return (cell_changed_fraction <= HOLD_CELL_CHANGED_FRACTION
            and cell_mean <= threshold * HOLD_CELL_MEAN_FACTOR)


def estimate_seconds(frames, width, height, passes, profile="lite",
                     speed_profile="balanced", alpha_size=0,
                     depth_size=0, marigold_steps=0, gpu=False,
                     hold_ratio=0.0, alpha_quality=None):
    """Rough preflight time estimate (seconds) so the profile choice
    is informed. Heuristic coefficients per megapixel-frame, scaled
    by inference size; labelled an estimate wherever shown.
    alpha_quality feeds resolve() so a legacy-forced 1024 alpha is
    estimated at 1024 (~4x the alpha term), not at the profile's
    512 -- the old estimate ignored it and under-quoted ~4x."""
    eff = resolve(speed_profile, alpha_quality=alpha_quality,
                  alpha_size=alpha_size,
                  depth_size=depth_size,
                  marigold_steps=marigold_steps)
    mp = max(0.01, (width or 0) * (height or 0) / 1e6)
    per_frame = 0.0
    chosen = set(passes or [])
    if chosen & {"depth", "normal", "ao"}:
        per_frame += 0.35 * (eff["depth_size"] / 518) ** 2
    if "alpha" in chosen:
        per_frame += 0.9 * (eff["alpha_size"] / 512) ** 2
    if profile == "gpu" and chosen & {"basecolor", "roughness",
                                      "metallic", "specular"}:
        per_frame += 1.6 * eff["marigold_steps"] / 4
    if profile == "gpu" and "normal" in chosen:
        per_frame += 1.6 * eff["marigold_steps"] / 4
    per_frame *= 0.6 + 0.4 * min(mp, 4.0)
    if not gpu:
        per_frame *= 6.0
    # Held frames reuse the previous pass instead of re-running the
    # models, so a measured hold ratio shrinks the model work (the
    # encode/export tail still runs per frame; this stays labelled
    # an estimate wherever shown).
    try:
        hold = float(hold_ratio or 0.0)
    except (TypeError, ValueError):
        hold = 0.0
    if hold != hold or hold in (float("inf"), float("-inf")):
        hold = 0.0
    effective = max(1, int(frames or 1)) * (1.0 - min(0.9, max(0.0, hold)))
    return round(per_frame * max(1.0, effective), 1)
