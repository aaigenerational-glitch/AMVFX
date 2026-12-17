"""Suggest Settings: read the clip, recommend a speed profile.

Benchmarked against EZFrames' panel UX (2026-12-15): one click
analyses the clip and fills settings in. Ours samples frames,
measures the held-frame ratio (anime holds), motion and size, and
recommends ultra/speed/balanced/quality with the reason named --
held frames are reused, so a hold-heavy clip can afford a better
profile for the same wall-clock time.

Holds are CONSECUTIVE duplicates (a drawing held on twos/threes),
so sampling must compare neighbouring frames. The first version
sampled frames spaced across the whole clip and diffed those --
on a clip animated on twos it measured a 0% hold ratio, because
frames seconds apart are never holds of each other. Sampling now
reads short consecutive windows spread across the clip and only
ever diffs neighbours inside a window. Signatures are downscaled
before storage: 32 full-res float frames of a 4K clip would pin
gigabytes in a preflight that promises to be light.
"""
import math

from . import speed as _speed

# Balanced profile's hold threshold: the suggestion estimates the
# reuse the default profile would actually get.
_HOLD_THRESHOLD = _speed.PROFILES["balanced"]["hold_threshold"]
_SIGNATURE_WIDTH = 160


def _stats_from_pairs(pairs, sampled):
    """Hold ratio + mean motion from consecutive (a, b) pairs."""
    if not pairs:
        return {"sampled": sampled, "hold_ratio": 0.0,
                "mean_motion": 0.0}
    holds = 0
    motion = 0.0
    counted = 0
    for a, b in pairs:
        stats = _speed.frame_diff_stats(a, b)
        if stats is None:
            continue
        counted += 1
        motion += stats[0]
        if _speed.is_held(a, b, _HOLD_THRESHOLD):
            holds += 1
    if not counted:
        return {"sampled": sampled, "hold_ratio": 0.0,
                "mean_motion": 0.0}
    return {"sampled": sampled,
            "hold_ratio": round(holds / counted, 3),
            "mean_motion": round(motion / counted, 4)}


def analyse_frames(frames):
    """Hold ratio + mean motion from sampled float frames (0-1).

    ``frames`` must be consecutive neighbours for the ratio to mean
    anything; suggest_for_clip guarantees that per window."""
    frames = list(frames or [])
    return _stats_from_pairs(list(zip(frames, frames[1:])),
                             len(frames))


def suggest(frames_estimate=1, width=0, height=0, hold_ratio=0.0,
            gpu=False):
    """Recommended speed profile + reason, from clip facts."""
    try:
        frames = max(1, int(frames_estimate or 1))
    except (TypeError, ValueError, OverflowError):
        frames = 1
    try:
        hold = float(hold_ratio or 0.0)
    except (TypeError, ValueError):
        hold = 0.0
    if not math.isfinite(hold):
        hold = 0.0
    hold = min(1.0, max(0.0, hold))
    try:
        mp = max(0, int(width or 0)) * max(0, int(height or 0)) / 1e6
    except (TypeError, ValueError, OverflowError):
        mp = 0.0
    effective = frames * (1.0 - min(0.9, hold))
    work = effective * max(mp, 0.25)
    if not gpu and work > 400:
        profile = "ultra"
        reason = ("no GPU detected and a long/large clip -- Ultra "
                  "Fast keeps it moving; held frames are reused")
    elif work > 2500:
        profile = "speed"
        reason = "long/large clip -- Speed keeps the wait sane"
    elif work > 700:
        profile = "balanced"
        reason = "mid-size job -- Balanced is the honest default"
    elif hold >= 0.4:
        profile = "quality"
        reason = (f"{hold:.0%} held frames are reused, so "
                  "Quality costs little extra wall-clock time")
    else:
        profile = "balanced"
        reason = "short clip -- Balanced, or Quality if you want " \
                 "alpha 1024"
    return {"speed_profile": profile, "reason": reason,
            "hold_ratio": hold,
            "effective_frames": round(effective)}


def _signature(frame):
    """Small RGB float signature of a BGR uint8 frame.

    Downscale BEFORE the float conversion so a 4K frame never
    becomes a 100 MB float array in preflight."""
    import cv2
    import numpy as np
    h, w = frame.shape[:2]
    if w > _SIGNATURE_WIDTH:
        frame = cv2.resize(
            frame, (_SIGNATURE_WIDTH,
                    max(1, round(h * _SIGNATURE_WIDTH / w))),
            interpolation=cv2.INTER_AREA)
    return frame[:, :, ::-1].astype(np.float32) / 255.0


def suggest_for_clip(path, frames_estimate=1, width=0, height=0,
                     gpu=False, sample=32):
    """Sample consecutive windows across the clip and suggest.

    Reads up to ``sample`` frames total as a few short consecutive
    windows (start / thirds / near the end). Seeking is
    backend-dependent (OpenCV docs: behaviour varies by backend),
    but a window's internal neighbours are consecutive wherever the
    seek actually landed, so the hold ratio stays honest."""
    import cv2
    try:
        sample = max(2, int(sample or 32))
    except (TypeError, ValueError, OverflowError):
        sample = 32
    cap = cv2.VideoCapture(str(path))
    pairs = []
    sampled = 0
    try:
        if not cap.isOpened():
            return None
        total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        if total > sample:
            windows = 4
            per_window = max(2, sample // windows)
            starts = [int(total * frac)
                      for frac in (0.0, 0.33, 0.66, 0.9)]
            starts = [min(s, max(0, total - per_window))
                      for s in starts]
        else:
            per_window = sample
            starts = [0]
        for start in starts:
            if sampled >= sample:
                break
            if start:
                cap.set(cv2.CAP_PROP_POS_FRAMES, start)
            prev = None
            for _ in range(per_window):
                if sampled >= sample:
                    break
                ok, frame = cap.read()
                if not ok or frame is None:
                    break
                sig = _signature(frame)
                sampled += 1
                if prev is not None:
                    pairs.append((prev, sig))
                prev = sig
    finally:
        cap.release()
    if sampled < 2 or not pairs:
        return None
    stats = _stats_from_pairs(pairs, sampled)
    out = suggest(frames_estimate, width, height,
                  stats["hold_ratio"], gpu)
    out.update(stats)
    return out
