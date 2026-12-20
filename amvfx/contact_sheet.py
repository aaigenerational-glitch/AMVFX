"""Pass-monitor contact sheet: every pass x up to 3 keyframes.

Written at publish time from the ACTUAL per-frame pass arrays the
job produced (never re-rendered or synthetic stand-ins), so a
black/empty/missing pass is visible at a glance in the desktop
result, Recent jobs, and the CEP Import/Library tabs instead of
only after importing into a host. Building the sheet is
best-effort: any failure comes back in the report's ``error``
field for the caller to surface as a non-fatal warning -- the
passes themselves are already complete and verified by then.
"""
import os

import numpy as np

from . import io_utils

CONTACT_SHEET_FILENAME = "contact_sheet.png"
MAX_KEYFRAMES = 3
# Tile geometry: fixed cells, each pass frame letterboxed inside
# at its own aspect ratio so portrait/odd sizes are not stretched.
_TILE_W = 256
_TILE_H = 192
_LABEL_W = 168
_HEADER_H = 34
_GAP = 8
_BG = (18, 18, 24)
_LABEL_BG = (32, 32, 42)
_TEXT = (235, 235, 240)
_MUTED = (160, 160, 175)
_MISSING_BG = (90, 28, 34)
_INVALID_BG = (96, 62, 18)


def keyframe_indices(frame_count, max_keyframes=MAX_KEYFRAMES):
    """Up to ``max_keyframes`` spread keyframes: first/middle/last.

    Deterministic and de-duplicated: 1 frame -> [0], 2 -> [0, 1],
    3+ -> [0, middle, last]."""
    n = int(frame_count or 0)
    if n <= 0:
        return []
    if n <= max_keyframes:
        return list(range(n))
    return sorted({0, (n - 1) // 2, n - 1})


def _tile_status(arr):
    """ok | empty | invalid for one actual pass frame.

    ``empty`` means literally all-zero at this keyframe (a black
    alpha/depth tile is exactly what the monitor exists to catch;
    the report says "all-zero" so a legitimately black metallic
    frame is not dressed up as a failure). Non-finite or
    wrong-shaped data is ``invalid``, never silently rendered."""
    if arr is None:
        return "missing"
    a = np.asarray(arr)
    if a.size == 0 or a.ndim not in (2, 3):
        return "invalid"
    if a.ndim == 3 and a.shape[2] not in (1, 3, 4):
        return "invalid"
    if a.dtype.kind not in "fiu":
        return "invalid"
    af = a.astype(np.float64, copy=False)
    if not np.isfinite(af).all():
        return "invalid"
    if float(np.max(np.abs(af))) <= 1e-6:
        return "empty"
    return "ok"


def analyse(per_frame, passes, keyframes=None):
    """Missing/empty/invalid truth for the sampled keyframes.

    A pass absent from any sampled frame is named in
    ``missing_passes``; a pass present everywhere but all-zero at
    every sampled keyframe is named in ``empty_passes`` (a pass
    black at one keyframe only is per-tile ``empty``, not a
    whole-pass verdict)."""
    frames = list(per_frame or [])
    chosen = list(passes or [])
    keys = (list(keyframes) if keyframes is not None
            else keyframe_indices(len(frames)))
    tiles = []
    missing, empty, invalid = [], [], []
    for name in chosen:
        statuses = []
        for idx in keys:
            frame = frames[idx] if 0 <= idx < len(frames) else {}
            arr = frame.get(name) if isinstance(frame, dict) else None
            status = _tile_status(arr)
            statuses.append(status)
            tiles.append({"pass": name, "frame": int(idx),
                          "status": status})
        if "missing" in statuses:
            missing.append(name)
        if "invalid" in statuses:
            invalid.append(name)
        if statuses and all(s == "empty" for s in statuses):
            empty.append(name)
    return {"keyframes": [int(k) for k in keys],
            "passes": chosen,
            "missing_passes": missing,
            "empty_passes": empty,
            "invalid_passes": invalid,
            "tiles": tiles}


def _to_rgb(arr):
    """Float pass frame -> uint8 RGB tile source (grey replicated)."""
    a = np.asarray(arr)
    if a.ndim == 2:
        a = a[:, :, None]
    if a.shape[2] == 1:
        a = np.repeat(a, 3, axis=2)
    elif a.shape[2] == 4:
        a = a[:, :, :3]
    if a.dtype.kind in "iu":
        a = a.astype(np.float32) / float(np.iinfo(a.dtype).max)
    return io_utils.to_uint8(a)


def _draw_text(canvas, text, x, y, colour=_TEXT, scale=0.55,
               thickness=1):
    import cv2
    cv2.putText(canvas, str(text), (int(x), int(y)),
                cv2.FONT_HERSHEY_SIMPLEX, scale, colour, thickness,
                cv2.LINE_AA)


def build_contact_sheet(per_frame, passes, out_path,
                        scene_cuts=None):
    """Write contact_sheet.png; return the manifest report dict.

    Never raises for a sheet problem: on failure the report has
    ``file``/``path`` None and ``error`` naming what happened, and
    the missing/empty analysis is still included. ``path`` is the
    path written (the caller rewrites it to the published folder
    when the sheet is built in a staging directory)."""
    frames = list(per_frame or [])
    chosen = list(passes or [])
    cuts = [int(c) for c in (scene_cuts or [])
            if isinstance(c, int) and not isinstance(c, bool)]
    report = analyse(frames, chosen)
    report.update({"file": None, "path": None, "width": None,
                   "height": None, "scene_cuts": cuts,
                   "error": None})
    try:
        if not frames:
            raise ValueError("no pass frames to monitor")
        if not chosen:
            raise ValueError("no passes to monitor")
        import cv2
        keys = report["keyframes"]
        cols = max(1, len(keys))
        width = (_LABEL_W + cols * _TILE_W
                 + (cols + 1) * _GAP)
        height = (_HEADER_H + len(chosen) * (_TILE_H + _GAP)
                  + _GAP)
        canvas = np.zeros((height, width, 3), np.uint8)
        canvas[:, :] = _BG
        _draw_text(canvas, "AMVFX pass monitor", _GAP, 22,
                   scale=0.6, thickness=2)
        tile_status = {(t["pass"], t["frame"]): t["status"]
                       for t in report["tiles"]}
        for col, idx in enumerate(keys):
            x = _LABEL_W + _GAP + col * (_TILE_W + _GAP)
            label = f"frame {idx}"
            if idx in cuts:
                label += " (scene cut)"
            _draw_text(canvas, label, x + 4, 22, colour=_MUTED)
        for row, name in enumerate(chosen):
            y = _HEADER_H + _GAP + row * (_TILE_H + _GAP)
            canvas[y:y + _TILE_H, _GAP:_GAP + _LABEL_W - _GAP] = \
                _LABEL_BG
            _draw_text(canvas, name, _GAP + 8, y + 28,
                        scale=0.65, thickness=2)
            row_statuses = [tile_status.get((name, k))
                            for k in keys]
            if "missing" in row_statuses:
                note = "MISSING"
            elif "invalid" in row_statuses:
                note = "INVALID"
            elif row_statuses and all(
                    s == "empty" for s in row_statuses):
                note = "EMPTY (all-zero)"
            elif "empty" in row_statuses:
                note = "empty at a keyframe"
            else:
                note = "ok"
            _draw_text(canvas, note, _GAP + 8, y + 52,
                       colour=_MUTED, scale=0.5)
            for col, idx in enumerate(keys):
                x = _LABEL_W + _GAP + col * (_TILE_W + _GAP)
                status = tile_status.get((name, idx), "missing")
                if status in ("missing", "invalid"):
                    canvas[y:y + _TILE_H, x:x + _TILE_W] = (
                        _MISSING_BG if status == "missing"
                        else _INVALID_BG)
                    _draw_text(canvas, status.upper(),
                               x + 12, y + _TILE_H // 2,
                               scale=0.7, thickness=2)
                    continue
                # The actual pass frame, letterboxed un-stretched.
                rgb = _to_rgb(frames[idx][name])
                src_h, src_w = rgb.shape[:2]
                scale = min(_TILE_W / src_w, _TILE_H / src_h)
                new_w = max(1, int(round(src_w * scale)))
                new_h = max(1, int(round(src_h * scale)))
                interp = (cv2.INTER_AREA if scale < 1.0
                          else cv2.INTER_LINEAR)
                tile = cv2.resize(rgb, (new_w, new_h),
                                  interpolation=interp)
                ox = x + (_TILE_W - new_w) // 2
                oy = y + (_TILE_H - new_h) // 2
                canvas[oy:oy + new_h, ox:ox + new_w] = tile
                if status == "empty":
                    _draw_text(canvas, "EMPTY (all-zero)",
                               x + 12, y + _TILE_H - 12,
                               colour=(255, 190, 90), scale=0.5)
        io_utils.save_png(out_path, canvas.astype(np.float32)
                          / 255.0)
        if not os.path.isfile(out_path) \
                or os.path.getsize(out_path) == 0:
            raise OSError(f"contact sheet was not written: "
                          f"{out_path}")
        report.update({
            "file": os.path.basename(str(out_path)),
            "path": str(out_path),
            "width": int(width), "height": int(height)})
    except Exception as exc:  # non-fatal by design (see docstring)
        report["error"] = f"{type(exc).__name__}: {exc}"
    return report
