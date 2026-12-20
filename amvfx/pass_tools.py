"""Pass tools (John 2026-12-20, 150-features): 45 small,
real operations on generated pass frames — clean up a matte,
invert a depth pass, check edges — applied to a whole pass
sequence into a new folder (originals never overwritten)."""
import json
import os

import numpy as np

from . import io_utils, relight


def _gray(a):
    return a if a.ndim == 2 else a.mean(axis=2)


def _rgb(a):
    return a if a.ndim == 3 else np.repeat(a[..., None], 3, axis=2)


def _blur(a, k=5):
    import cv2
    return cv2.GaussianBlur(a, (k, k), 0)


OPS = {}


def op(name, label):
    def deco(fn):
        OPS[name] = (label, fn)
        return fn
    return deco


@op("invert", "Invert")
def _invert(a, p): return 1 - a
@op("levels", "Levels (black/white point)")
def _levels(a, p):
    lo, hi = p.get("black", 0.1), p.get("white", 0.9)
    return np.clip((a - lo) / max(hi - lo, 1e-6), 0, 1)
@op("gamma", "Gamma")
def _gamma(a, p): return np.clip(a, 0, 1) ** (1 / p.get("gamma", 1.6))
@op("blur", "Blur")
def _blur_op(a, p): return _blur(a, int(p.get("kernel", 5)) | 1)
@op("sharpen", "Sharpen")
def _sharpen(a, p): return a + (a - _blur(a, 3)) * p.get("amount", 1.0)
@op("denoise", "Denoise (median)")
def _denoise(a, p):
    import cv2
    u8 = (np.clip(a, 0, 1) * 255).astype(np.uint8)
    return cv2.medianBlur(u8, 5).astype(np.float32) / 255
@op("edge_detect", "Edge detect")
def _edge(a, p):
    g = _gray(a)
    gy, gx = np.gradient(g)
    return np.clip(np.sqrt(gx * gx + gy * gy) * 4, 0, 1)
@op("emboss", "Emboss")
def _emboss(a, p):
    g = _gray(a)
    return np.clip(0.5 + (g - np.roll(g, 1, axis=1)) * 2, 0, 1)
@op("threshold", "Threshold")
def _threshold(a, p): return (a > p.get("level", 0.5)).astype(np.float32)
@op("posterize", "Posterize")
def _posterize(a, p):
    steps = int(p.get("steps", 5))
    return np.round(np.clip(a, 0, 1) * steps) / steps
@op("dilate", "Dilate (grow matte)")
def _dilate(a, p):
    import cv2
    return cv2.dilate(a, np.ones((3, 3), np.uint8),
                      iterations=int(p.get("iterations", 1)))
@op("erode", "Erode (shrink matte)")
def _erode(a, p):
    import cv2
    return cv2.erode(a, np.ones((3, 3), np.uint8),
                     iterations=int(p.get("iterations", 1)))
@op("open", "Morph open (despeckle)")
def _open(a, p):
    import cv2
    return cv2.morphologyEx(a, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
@op("close", "Morph close (fill holes)")
def _close(a, p):
    import cv2
    return cv2.morphologyEx(a, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
@op("median", "Median filter")
def _median(a, p):
    import cv2
    u8 = (np.clip(a, 0, 1) * 255).astype(np.uint8)
    return cv2.medianBlur(u8, 3).astype(np.float32) / 255
@op("bilateral", "Bilateral smooth (edge-keep)")
def _bilateral(a, p):
    import cv2
    return cv2.bilateralFilter(a, 5, 0.15, 5)
@op("clahe", "CLAHE local contrast")
def _clahe(a, p):
    import cv2
    u8 = (np.clip(_gray(a), 0, 1) * 255).astype(np.uint8)
    return cv2.createCLAHE(clipLimit=2.0).apply(u8).astype(np.float32) / 255
@op("equalize", "Histogram equalize")
def _equalize(a, p):
    import cv2
    u8 = (np.clip(_gray(a), 0, 1) * 255).astype(np.uint8)
    return cv2.equalizeHist(u8).astype(np.float32) / 255
@op("normalize", "Normalize range")
def _normalize(a, p):
    lo, hi = float(a.min()), float(a.max())
    return (a - lo) / max(hi - lo, 1e-6)
@op("flip_horizontal", "Flip horizontal")
def _fh(a, p): return a[:, ::-1].copy()
@op("flip_vertical", "Flip vertical")
def _fv(a, p): return a[::-1].copy()
@op("rotate_90", "Rotate 90°")
def _r90(a, p): return np.rot90(a, 1).copy()
@op("rotate_180", "Rotate 180°")
def _r180(a, p): return np.rot90(a, 2).copy()
@op("rotate_270", "Rotate 270°")
def _r270(a, p): return np.rot90(a, 3).copy()
@op("transpose", "Transpose")
def _transpose(a, p):
    return np.swapaxes(a, 0, 1).copy()
@op("crop_center", "Crop centre 80%")
def _crop(a, p):
    h, w = a.shape[:2]
    return a[h // 10:h - h // 10, w // 10:w - w // 10].copy()
@op("pad_border", "Pad border")
def _pad(a, p):
    n = int(p.get("pixels", 16))
    pad = [(n, n), (n, n)] + ([(0, 0)] if a.ndim == 3 else [])
    return np.pad(a, pad, mode="edge")
@op("resize_half", "Resize 50%")
def _half(a, p):
    import cv2
    return cv2.resize(a, (max(1, a.shape[1] // 2),
                          max(1, a.shape[0] // 2)),
                      interpolation=cv2.INTER_AREA)
@op("resize_double", "Resize 200%")
def _double(a, p):
    import cv2
    return cv2.resize(a, (a.shape[1] * 2, a.shape[0] * 2),
                      interpolation=cv2.INTER_LINEAR)
@op("grayscale", "Grayscale")
def _gray_op(a, p): return _gray(a)
@op("sepia", "Sepia")
def _sepia(a, p):
    m = np.array([[0.393, 0.769, 0.189], [0.349, 0.686, 0.168],
                  [0.272, 0.534, 0.131]], np.float32)
    return _rgb(a) @ m.T
@op("hue_shift", "Hue shift")
def _hue(a, p):
    import cv2
    hsv = cv2.cvtColor((np.clip(_rgb(a), 0, 1) * 255).astype(np.uint8),
                       cv2.COLOR_RGB2HSV).astype(np.float32)
    hsv[..., 0] = (hsv[..., 0] + p.get("degrees", 60) / 2) % 180
    return cv2.cvtColor(hsv.astype(np.uint8),
                        cv2.COLOR_HSV2RGB).astype(np.float32) / 255
@op("saturation", "Saturation")
def _sat(a, p):
    rgb = _rgb(a)
    lum = rgb.mean(axis=2, keepdims=True)
    return lum + (rgb - lum) * p.get("amount", 1.5)
@op("brightness", "Brightness")
def _bright(a, p): return a + p.get("amount", 0.1)
@op("contrast", "Contrast")
def _contrast(a, p):
    return (a - 0.5) * p.get("amount", 1.3) + 0.5
@op("temperature", "Temperature")
def _temp(a, p):
    return _rgb(a) * np.array([1.15, 1.0, 0.85], np.float32)
@op("vignette", "Vignette")
def _vig(a, p):
    h, w = a.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    d = np.sqrt(((xx / max(w - 1, 1) - 0.5) * 2) ** 2
                + ((yy / max(h - 1, 1) - 0.5) * 2) ** 2)
    mask = np.clip(1 - np.clip(d - 0.7, 0, 1) * 0.7, 0, 1)
    return a * (mask[..., None] if a.ndim == 3 else mask)
@op("grain", "Film grain")
def _grain(a, p):
    rng = np.random.default_rng(7)
    return a + rng.normal(0, 0.05, a.shape[:2]).astype(np.float32)[
        ..., None] if a.ndim == 3 else \
        a + rng.normal(0, 0.05, a.shape).astype(np.float32)
@op("pixelate", "Pixelate")
def _pixelate(a, p):
    import cv2
    h, w = a.shape[:2]
    small = cv2.resize(a, (max(1, w // 12), max(1, h // 12)),
                       interpolation=cv2.INTER_AREA)
    return cv2.resize(small, (w, h), interpolation=cv2.INTER_NEAREST)
@op("solarize", "Solarize")
def _solarize(a, p):
    return np.where(a > 0.5, 1 - a, a)
@op("swap_red_blue", "Swap red/blue channels")
def _swap(a, p):
    rgb = _rgb(a).copy()
    rgb[..., [0, 2]] = rgb[..., [2, 0]]
    return rgb
@op("isolate_red", "Isolate red channel")
def _iso_r(a, p): return _rgb(a)[..., 0]
@op("isolate_green", "Isolate green channel")
def _iso_g(a, p): return _rgb(a)[..., 1]
@op("isolate_blue", "Isolate blue channel")
def _iso_b(a, p): return _rgb(a)[..., 2]
@op("alpha_from_luma", "Alpha from luma (preview)")
def _alpha_luma(a, p):
    lum = _gray(a)
    return np.dstack([_rgb(a), lum])


def list_ops():
    return [{"id": k, "label": v[0]} for k, v in OPS.items()]


def apply_op(arr, op_id, params=None):
    if op_id not in OPS:
        raise ValueError(f"unknown pass tool {op_id!r}; "
                         f"choose from {sorted(OPS)}")
    out = OPS[op_id][1](np.asarray(arr, dtype=np.float32),
                        params or {})
    return np.clip(np.nan_to_num(out), 0, 1).astype(np.float32)


def apply_to_job(job_dir, pass_name, op_id, out_dir=None, params=None,
                 progress=None):
    if pass_name not in relight.PASS_NAMES:
        raise ValueError(f"pass must be one of {relight.PASS_NAMES}")
    count = relight.pass_frame_count(job_dir, pass_name)
    if not count:
        raise ValueError(f"no {pass_name} frames in {job_dir}")
    out_dir = out_dir or os.path.join(
        job_dir, f"{pass_name}_{op_id}")
    os.makedirs(out_dir, exist_ok=True)
    written = 0
    for i in range(count):
        arr = relight.read_pass_frame(job_dir, pass_name, i)
        if arr is None:
            continue
        out = apply_op(arr, op_id, params)
        path = os.path.join(out_dir, f"frame_{i:04d}.png")
        if out.ndim == 3 and out.shape[2] == 4:
            io_utils.save_png_rgba(path, out)
        else:
            io_utils.save_image(path, out, "png")
        written += 1
        if progress:
            progress(f"{op_id} {pass_name} {i + 1}/{count}",
                     (i + 1) / count)
    record = {"pass": pass_name, "op": op_id, "frames": written,
              "out_dir": out_dir, "params": params or {}}
    with open(os.path.join(out_dir, "pass_tool.json"), "w") as fh:
        json.dump(record, fh, indent=1)
    return record
