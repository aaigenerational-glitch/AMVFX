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
            encode_preset=""):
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
    # An explicit fast profile beats a stale legacy alpha_quality
    # checkbox (John: fastest chosen, progress still said alpha
    # 1024 -- the persisted checkbox silently overrode Speed).
    # Only an explicit alpha_size override may force 1024 then.
    if alpha_quality is True and not alpha_size and \
            profile in ("speed", "ultra"):
        eff["alpha_quality_ignored"] = True
    elif alpha_quality is True and not alpha_size:
        eff["alpha_size"] = 1024
    elif alpha_quality is False and not alpha_size and \
            profile == "quality":
        # Explicit legacy off beats the quality profile default.
        eff["alpha_size"] = 512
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


def estimate_seconds(frames, width, height, passes, profile="lite",
                     speed_profile="balanced", alpha_size=0,
                     depth_size=0, marigold_steps=0, gpu=False):
    """Rough preflight time estimate (seconds) so the profile choice
    is informed. Heuristic coefficients per megapixel-frame, scaled
    by inference size; labelled an estimate wherever shown."""
    eff = resolve(speed_profile, alpha_size=alpha_size,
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
    return round(per_frame * max(1, int(frames or 1)), 1)
