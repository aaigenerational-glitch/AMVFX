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

Trim truth (v0.238.0, audit #5 remainder): sampling stays inside
the job's trim range (start_frame/end_frame/max_frames) -- a hold
ratio measured on frames the job will never process describes a
different job. Every seek is checked (the set() result AND the
reported position); a window whose seek did not land exactly is
skipped, never read from wherever the backend ended up. Windows
never overlap, so a short clip cannot double-count the same
consecutive pair through two windows (the old near-end window
clamped back over the previous one).
"""
import math

from . import speed as _speed

# Balanced profile's hold threshold: the suggestion estimates the
# reuse the default profile would actually get.
_HOLD_THRESHOLD = _speed.PROFILES["balanced"]["hold_threshold"]
_SIGNATURE_WIDTH = 160


def _stats_from_pairs(pairs, sampled, keep_blinks=True):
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
        if _speed.is_held(a, b, _HOLD_THRESHOLD,
                          keep_blinks=keep_blinks):
            holds += 1
    if not counted:
        return {"sampled": sampled, "hold_ratio": 0.0,
                "mean_motion": 0.0}
    return {"sampled": sampled,
            "hold_ratio": round(holds / counted, 3),
            "mean_motion": round(motion / counted, 4)}


def analyse_frames(frames, keep_blinks=True):
    """Hold ratio + mean motion from sampled float frames (0-1).

    ``frames`` must be consecutive neighbours for the ratio to mean
    anything; suggest_for_clip guarantees that per window."""
    frames = list(frames or [])
    return _stats_from_pairs(list(zip(frames, frames[1:])),
                             len(frames),
                             keep_blinks=keep_blinks)


def suggest(frames_estimate=1, width=0, height=0, hold_ratio=0.0,
            gpu=False, keep_blinks=True):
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
    # The recommendation always carries keep_blinks explicitly:
    # measured holds already honour it, and Apply must not leave
    # a previously-unticked guard off while claiming the
    # suggested profile's reuse. Only a real False opts out;
    # anything else sanitises to the safe default.
    vram_mode = ("light (~2-4 GB VRAM class, est.)"
                 if profile in ("ultra", "speed")
                 else "full (~6-8 GB VRAM class, est.)")
    return {"speed_profile": profile, "vram_mode": vram_mode,
            "reason": reason + f" [{vram_mode}]",
            "keep_blinks": keep_blinks is not False,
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


def _trim_value(name, value):
    if isinstance(value, bool) or not isinstance(value, int) \
            or value < 0:
        raise ValueError(
            f"{name} must be a non-negative integer frame index "
            f"(0 = unset), got {value!r}")
    return value


def sample_windows(range_start, range_end, sample=32):
    """Non-overlapping consecutive windows inside [start, end).

    Pure and testable. Returns [(start, length), ...] with total
    length <= sample, every window inside the range, windows in
    order and disjoint -- so no consecutive pair is ever counted
    twice. A range no longer than the sample is one window (the
    whole trimmed clip); longer ranges get up to four windows
    spread start/thirds/near-end, starts pushed forward rather
    than clamped back over the previous window."""
    range_start = _trim_value("range_start", range_start)
    range_end = _trim_value("range_end", range_end)
    try:
        sample = max(2, int(sample or 32))
    except (TypeError, ValueError, OverflowError):
        sample = 32
    length = range_end - range_start
    if length <= 0:
        return []
    if length <= sample:
        return [(range_start, length)]
    windows = 4
    per_window = max(2, sample // windows)
    # Ideal starts spread across the range; the last window ends
    # at range_end. Enforce disjointness by pushing a start to the
    # previous window's end, and drop/shrink a window that no
    # longer fits instead of overlapping.
    last_start = range_end - per_window
    out = []
    prev_end = range_start
    for i in range(windows):
        ideal = range_start + round(
            (last_start - range_start) * i / (windows - 1))
        start = max(ideal, prev_end)
        if start >= range_end:
            break
        take = min(per_window, range_end - start,
                   sample - sum(n for _s, n in out))
        if take < 2:
            break
        out.append((start, take))
        prev_end = start + take
    return out


def suggest_for_clip(path, frames_estimate=1, width=0, height=0,
                     gpu=False, sample=32, keep_blinks=True,
                     start_frame=0, end_frame=0, max_frames=0):
    """Sample consecutive windows inside the trim range and suggest.

    Reads up to ``sample`` frames total as a few short consecutive
    windows spread across [start_frame, end_frame) (end 0 = clip
    end; max_frames caps the range length, exactly as Generate
    trims). Seeking is backend-dependent, so each seek is checked:
    cap.set() must succeed and the reported position must be the
    window start, otherwise that window is skipped (counted in
    ``seek_failures``) rather than sampled from the wrong frames.
    Windows never overlap, so no pair is double-counted on short
    clips. The result names the sampled range and windows."""
    import cv2
    start_frame = _trim_value("start_frame", start_frame)
    end_frame = _trim_value("end_frame", end_frame)
    max_frames = _trim_value("max_frames", max_frames)
    if end_frame and end_frame <= start_frame:
        raise ValueError(
            f"end_frame ({end_frame}) must be greater than "
            f"start_frame ({start_frame}), or 0 for the clip end")
    try:
        sample = max(2, int(sample or 32))
    except (TypeError, ValueError, OverflowError):
        sample = 32
    cap = cv2.VideoCapture(str(path))
    pairs = []
    sampled = 0
    windows_read = []
    seek_failures = 0
    range_start = start_frame
    range_end = None
    try:
        if not cap.isOpened():
            return None
        total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        if total > 0:
            if start_frame >= total:
                return None
            range_end = total
            if end_frame:
                range_end = min(range_end, end_frame)
            if max_frames:
                range_end = min(range_end, start_frame + max_frames)
            if range_end - range_start < 2:
                return None
            windows = sample_windows(range_start, range_end, sample)
        else:
            # Container reports no frame count: the trim end cannot
            # be spread over, so read one consecutive window at the
            # trim start (seek checked below) and stop at the
            # trim/max cap while reading.
            cap_len = sample
            if end_frame:
                cap_len = min(cap_len, end_frame - start_frame)
            if max_frames:
                cap_len = min(cap_len, max_frames)
            if cap_len < 2:
                return None
            windows = [(range_start, cap_len)]
            range_end = range_start + cap_len
        for start, take in windows:
            if sampled >= sample:
                break
            take = min(take, sample - sampled)
            if take < 2:
                break
            # Seek success checked, position verified: reading
            # from wherever a failed seek landed would sample
            # outside the trim (or re-read a previous window).
            try:
                pos = int(cap.get(cv2.CAP_PROP_POS_FRAMES))
            except Exception:
                pos = None
            if pos != start:
                ok_seek = cap.set(cv2.CAP_PROP_POS_FRAMES, start)
                try:
                    landed = int(cap.get(cv2.CAP_PROP_POS_FRAMES))
                except Exception:
                    landed = None
                if not ok_seek or landed != start:
                    seek_failures += 1
                    continue
            prev = None
            read = 0
            for _ in range(take):
                ok, frame = cap.read()
                if not ok or frame is None:
                    break
                sig = _signature(frame)
                sampled += 1
                read += 1
                if prev is not None:
                    pairs.append((prev, sig))
                prev = sig
            if read:
                windows_read.append([start, read])
    finally:
        cap.release()
    if sampled < 2 or not pairs:
        return None
    stats = _stats_from_pairs(pairs, sampled,
                              keep_blinks=keep_blinks)
    out = suggest(frames_estimate, width, height,
                  stats["hold_ratio"], gpu,
                  keep_blinks=keep_blinks)
    out.update(stats)
    out.update({
        "sample_range": [range_start, range_end],
        "sample_windows": windows_read,
        "seek_failures": seek_failures,
        "pairs": len(pairs),
    })
    return out
