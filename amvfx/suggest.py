"""Suggest Settings: read the clip, recommend a speed profile.

Benchmarked against EZFrames' panel UX (2026-12-15): one click
analyses the clip and fills settings in. Ours samples frames,
measures the held-frame ratio (anime holds), motion and size, and
recommends ultra/speed/balanced/quality with the reason named --
held frames are reused, so a hold-heavy clip can afford a better
profile for the same wall-clock time.
"""


def analyse_frames(frames):
    """Hold ratio + mean motion from sampled float frames (0-1)."""
    import numpy as np
    sigs = [f[::8, ::8].mean(axis=2) for f in frames]
    if len(sigs) < 2:
        return {"sampled": len(sigs), "hold_ratio": 0.0,
                "mean_motion": 0.0}
    diffs = [float(abs(b - a).max())
             for a, b in zip(sigs, sigs[1:]) if a.shape == b.shape]
    if not diffs:
        return {"sampled": len(sigs), "hold_ratio": 0.0,
                "mean_motion": 0.0}
    holds = sum(1 for d in diffs if d < 0.0005)
    return {"sampled": len(sigs),
            "hold_ratio": round(holds / len(diffs), 3),
            "mean_motion": round(sum(diffs) / len(diffs), 4)}


def suggest(frames_estimate=1, width=0, height=0, hold_ratio=0.0,
            gpu=False):
    """Recommended speed profile + reason, from clip facts."""
    frames = max(1, int(frames_estimate or 1))
    mp = (width or 0) * (height or 0) / 1e6
    effective = frames * (1.0 - min(0.9, hold_ratio or 0.0))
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
    elif hold_ratio and hold_ratio >= 0.4:
        profile = "quality"
        reason = (f"{hold_ratio:.0%} held frames are reused, so "
                  "Quality costs little extra wall-clock time")
    else:
        profile = "balanced"
        reason = "short clip -- Balanced, or Quality if you want " \
                 "alpha 1024"
    return {"speed_profile": profile, "reason": reason,
            "hold_ratio": hold_ratio,
            "effective_frames": round(effective)}


def suggest_for_clip(path, frames_estimate=1, width=0, height=0,
                     gpu=False, sample=32):
    """Sample up to `sample` frames across the clip and suggest."""
    import cv2
    import numpy as np
    cap = cv2.VideoCapture(str(path))
    frames = []
    try:
        total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        if total > sample:
            for idx in np.linspace(0, total - 1, sample).astype(int):
                cap.set(cv2.CAP_PROP_POS_FRAMES, int(idx))
                ok, frame = cap.read()
                if ok:
                    frames.append(frame[:, :, ::-1].astype(
                        np.float32) / 255.0)
        else:
            while len(frames) < sample:
                ok, frame = cap.read()
                if not ok:
                    break
                frames.append(frame[:, :, ::-1].astype(
                    np.float32) / 255.0)
    finally:
        cap.release()
    if not frames:
        return None
    stats = analyse_frames(frames)
    out = suggest(frames_estimate, width, height,
                  stats["hold_ratio"], gpu)
    out.update(stats)
    return out
