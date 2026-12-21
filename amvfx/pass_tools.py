"""Pass tools (John 2026-12-20, 150-features): 45 small,
real operations on generated pass frames — clean up a matte,
invert a depth pass, check edges — applied to a whole pass
sequence into a new folder (originals never overwritten)."""
import json
import math
import os

import numpy as np

from . import io_utils, relight
from .character_stage import _as_float_pixels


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
    return cv2.medianBlur(
        u8, int(p.get("kernel", 5)) | 1).astype(np.float32) / 255
@op("edge_detect", "Edge detect")
def _edge(a, p):
    g = _gray(a)
    gy, gx = np.gradient(g)
    return np.clip(np.sqrt(gx * gx + gy * gy)
                   * p.get("gain", 4.0), 0, 1)
@op("emboss", "Emboss")
def _emboss(a, p):
    g = _gray(a)
    return np.clip(0.5 + (g - np.roll(g, 1, axis=1))
                   * p.get("gain", 2.0), 0, 1)
@op("threshold", "Threshold")
def _threshold(a, p): return (a > p.get("level", 0.5)).astype(np.float32)
@op("posterize", "Posterize")
def _posterize(a, p):
    steps = int(p.get("steps", 5))
    return np.round(np.clip(a, 0, 1) * steps) / steps
@op("dilate", "Dilate (grow matte)")
def _dilate(a, p):
    import cv2
    k = int(p.get("kernel", 3)) | 1
    return cv2.dilate(a, np.ones((k, k), np.uint8),
                      iterations=int(p.get("iterations", 1)))
@op("erode", "Erode (shrink matte)")
def _erode(a, p):
    import cv2
    k = int(p.get("kernel", 3)) | 1
    return cv2.erode(a, np.ones((k, k), np.uint8),
                     iterations=int(p.get("iterations", 1)))
@op("open", "Morph open (despeckle)")
def _open(a, p):
    import cv2
    k = int(p.get("kernel", 3)) | 1
    return cv2.morphologyEx(a, cv2.MORPH_OPEN,
                            np.ones((k, k), np.uint8),
                            iterations=int(p.get("iterations", 1)))
@op("close", "Morph close (fill holes)")
def _close(a, p):
    import cv2
    k = int(p.get("kernel", 3)) | 1
    return cv2.morphologyEx(a, cv2.MORPH_CLOSE,
                            np.ones((k, k), np.uint8),
                            iterations=int(p.get("iterations", 1)))
@op("median", "Median filter")
def _median(a, p):
    import cv2
    u8 = (np.clip(a, 0, 1) * 255).astype(np.uint8)
    return cv2.medianBlur(
        u8, int(p.get("kernel", 3)) | 1).astype(np.float32) / 255
@op("bilateral", "Bilateral smooth (edge-keep)")
def _bilateral(a, p):
    import cv2
    return cv2.bilateralFilter(
        a, int(p.get("kernel", 5)) | 1,
        float(p.get("sigma_color", 0.15)),
        float(p.get("sigma_space", 5.0)))
@op("clahe", "CLAHE local contrast")
def _clahe(a, p):
    import cv2
    u8 = (np.clip(_gray(a), 0, 1) * 255).astype(np.uint8)
    return cv2.createCLAHE(
        clipLimit=float(p.get("clip_limit", 2.0)),
        tileGridSize=(int(p.get("tiles_x", 8)),
                      int(p.get("tiles_y", 8)))).apply(
                          u8).astype(np.float32) / 255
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
    amount = float(p.get("amount", 1.0))
    return _rgb(a) * np.array(
        [1 + 0.15 * amount, 1.0, 1 - 0.15 * amount], np.float32)
@op("vignette", "Vignette")
def _vig(a, p):
    h, w = a.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    d = np.sqrt(((xx / max(w - 1, 1) - 0.5) * 2) ** 2
                + ((yy / max(h - 1, 1) - 0.5) * 2) ** 2)
    size = float(p.get("size", 0.7))
    strength = float(p.get("strength", 0.7))
    mask = np.clip(1 - np.clip(d - size, 0, 1) * strength, 0, 1)
    return a * (mask[..., None] if a.ndim == 3 else mask)
@op("grain", "Film grain")
def _grain(a, p):
    rng = np.random.default_rng(int(p.get("seed", 7)))
    sigma = 0.05 * float(p.get("amount", 1.0))
    return a + rng.normal(0, sigma, a.shape[:2]).astype(np.float32)[
        ..., None] if a.ndim == 3 else \
        a + rng.normal(0, sigma, a.shape).astype(np.float32)
@op("pixelate", "Pixelate")
def _pixelate(a, p):
    import cv2
    h, w = a.shape[:2]
    size = max(int(p.get("pixel_size", 12)), 1)
    small = cv2.resize(a, (max(1, w // size), max(1, h // size)),
                       interpolation=cv2.INTER_AREA)
    return cv2.resize(small, (w, h), interpolation=cv2.INTER_NEAREST)
@op("solarize", "Solarize")
def _solarize(a, p):
    return np.where(a > p.get("level", 0.5), 1 - a, a)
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
    amount = float(p.get("amount", 1.0))
    return np.dstack([_rgb(a), lum * amount + (1 - amount)])


# Per-op parameter spec: {op: {param: (min, max, integer)}}.
# Ops not listed take no parameters; unknown keys are refused.
# Values must be real finite numbers (no bool/str/NaN/inf) inside
# the range -- a quoted "1.6" or gamma=0 used to crash deep in
# numpy or silently produce garbage.
PARAM_SPECS = {
    "levels": {"black": (0.0, 1.0, False), "white": (0.0, 1.0, False)},
    "gamma": {"gamma": (0.0, 10.0, False)},
    "blur": {"kernel": (1, 51, True)},
    "sharpen": {"amount": (0.0, 10.0, False)},
    "threshold": {"level": (0.0, 1.0, False)},
    "posterize": {"steps": (2, 256, True)},
    "dilate": {"iterations": (0, 50, True), "kernel": (3, 15, True)},
    "erode": {"iterations": (0, 50, True), "kernel": (3, 15, True)},
    "open": {"iterations": (0, 50, True), "kernel": (3, 15, True)},
    "close": {"iterations": (0, 50, True), "kernel": (3, 15, True)},
    "denoise": {"kernel": (3, 15, True)},
    "median": {"kernel": (3, 15, True)},
    "bilateral": {"kernel": (3, 15, True),
                  "sigma_color": (0.01, 1.0, False),
                  "sigma_space": (0.5, 32.0, False)},
    "clahe": {"clip_limit": (0.5, 8.0, False),
              "tiles_x": (1, 32, True), "tiles_y": (1, 32, True)},
    "edge_detect": {"gain": (0.5, 16.0, False)},
    "emboss": {"gain": (0.5, 16.0, False)},
    "temperature": {"amount": (-2.0, 2.0, False)},
    "vignette": {"strength": (0.0, 1.0, False),
                 "size": (0.1, 1.5, False)},
    "grain": {"amount": (0.0, 4.0, False), "seed": (0, 99999, True)},
    "pixelate": {"pixel_size": (2, 128, True)},
    "solarize": {"level": (0.0, 1.0, False)},
    "alpha_from_luma": {"amount": (0.0, 1.0, False)},
    "pad_border": {"pixels": (0, 512, True)},
    "hue_shift": {"degrees": (-360.0, 360.0, False)},
    "saturation": {"amount": (0.0, 4.0, False)},
    "brightness": {"amount": (-1.0, 1.0, False)},
    "contrast": {"amount": (0.0, 4.0, False)},
}

# Ops that move pixels: on RGBA input the alpha channel must move
# with the colour channels. Every other op runs on RGB only and
# the original alpha is re-attached unchanged.
_GEOMETRIC_OPS = frozenset({
    "flip_horizontal", "flip_vertical", "rotate_90", "rotate_180",
    "rotate_270", "transpose", "crop_center", "pad_border",
    "resize_half", "resize_double"})


def _validate_op(op_id):
    if not isinstance(op_id, str) or op_id not in OPS:
        raise ValueError(f"unknown pass tool {op_id!r}; "
                         f"choose from {sorted(OPS)}")
    return op_id


def validate_params(op_id, params=None):
    """Cleaned params dict for ``op_id`` or ValueError. Runs before
    any folder is created, so a bad op/param leaves no trace."""
    _validate_op(op_id)
    if params is None:
        return {}
    if not isinstance(params, dict):
        raise ValueError(
            f"params for {op_id} must be an object, "
            f"got {type(params).__name__}")
    spec = PARAM_SPECS.get(op_id, {})
    unknown = set(params) - set(spec)
    if unknown:
        raise ValueError(
            f"unknown param(s) {sorted(map(str, unknown))} for "
            f"{op_id}; allowed: {sorted(spec) or 'none'}")
    cleaned = {}
    for key, value in params.items():
        lo, hi, integer = spec[key]
        if isinstance(value, (bool, np.bool_, str, bytes, bytearray,
                              memoryview)) or (
                isinstance(value, np.ndarray) and value.ndim > 0):
            raise ValueError(f"{op_id} param {key} must be a number")
        try:
            v = float(value)
        except (TypeError, ValueError, OverflowError):
            raise ValueError(
                f"{op_id} param {key} must be a finite number"
            ) from None
        if not math.isfinite(v):
            raise ValueError(
                f"{op_id} param {key} must be a finite number")
        if integer:
            if v != int(v):
                raise ValueError(
                    f"{op_id} param {key} must be a whole number, "
                    f"got {v:g}")
            v = int(v)
        # gamma's lower bound is exclusive: gamma=0 divides by zero.
        if v < lo or v > hi or (op_id == "gamma" and v <= 0):
            raise ValueError(
                f"{op_id} param {key}={v:g} is outside the allowed "
                f"range {lo:g}..{hi:g}"
                + (" (must be > 0)" if op_id == "gamma" else ""))
        cleaned[key] = v
    if op_id == "levels":
        black = cleaned.get("black", 0.1)
        white = cleaned.get("white", 0.9)
        if black >= white:
            raise ValueError(
                f"levels black point {black:g} must be below the "
                f"white point {white:g}")
    return cleaned


def list_ops():
    return [{"id": k, "label": v[0]} for k, v in OPS.items()]


def _validate_image(arr):
    """Float32 pixels in [0, 1]: 2-D gray, HxWx1, HxWx3 or HxWx4.
    uint8/uint16 scale by their range (uint8 255 is white, not
    255x overbright); bool/complex/other-int/non-finite refused."""
    a = _as_float_pixels(arr, "pass frame")
    if a.ndim == 3 and a.shape[2] == 1:
        a = a[:, :, 0]
    if a.ndim not in (2, 3) or 0 in a.shape or (
            a.ndim == 3 and a.shape[2] not in (3, 4)):
        raise ValueError(
            f"pass frame must be HxW, HxWx3 or HxWx4, got {a.shape}")
    return np.clip(a, 0.0, 1.0)


def apply_op(arr, op_id, params=None):
    cleaned = validate_params(op_id, params)
    a = _validate_image(arr)
    fn = OPS[op_id][1]
    if a.ndim == 3 and a.shape[2] == 4:
        rgb, alpha = a[..., :3], a[..., 3]
        if op_id == "alpha_from_luma":
            # Replace alpha with luma; never stack a 5th channel.
            out = np.dstack([rgb, _gray(rgb)])
        elif op_id in _GEOMETRIC_OPS:
            out = fn(a, cleaned)
        else:
            result = fn(rgb, cleaned)
            if result.ndim == 2:
                result = np.repeat(result[..., None], 3, axis=2)
            out = np.dstack([result, alpha])
    else:
        out = fn(a, cleaned)
    return np.clip(np.nan_to_num(out), 0, 1).astype(np.float32)


def _inside(path, folder):
    """True when realpath ``path`` equals or sits inside ``folder``."""
    path = os.path.realpath(path)
    folder = os.path.realpath(folder)
    return path == folder or path.startswith(folder + os.sep)


def _prune_stale_frames(out_dir, written_names):
    """Remove frame_*.png left by an earlier, longer run so a
    sequence folder never mixes two runs' frames."""
    for name in os.listdir(out_dir):
        if name.startswith("frame_") and name.endswith(".png") \
                and name not in written_names:
            path = os.path.join(out_dir, name)
            if os.path.isfile(path):
                os.remove(path)


def apply_to_job(job_dir, pass_name, op_id, out_dir=None, params=None,
                 progress=None):
    # Validate EVERYTHING before creating any folder: an unknown
    # op id (e.g. "../../x") used to makedirs outside the job
    # before apply_op ever refused it.
    _validate_op(op_id)
    cleaned = validate_params(op_id, params)
    if pass_name not in relight.PASS_NAMES:
        raise ValueError(f"pass must be one of {relight.PASS_NAMES}")
    if not isinstance(job_dir, (str, os.PathLike)):
        raise ValueError(f"job_dir must be a path, got {job_dir!r}")
    job_dir = os.path.abspath(os.fspath(job_dir))
    if out_dir is not None and not isinstance(
            out_dir, (str, os.PathLike)):
        raise ValueError(f"out_dir must be a path, got {out_dir!r}")
    out_dir = os.path.abspath(os.fspath(out_dir)) if out_dir else \
        os.path.join(job_dir, f"{pass_name}_{op_id}")
    # Originals are never overwritten: refuse the job folder itself
    # and anywhere inside a pass folder (the source pass above all).
    if os.path.realpath(out_dir) == os.path.realpath(job_dir):
        raise ValueError(
            "out_dir must not be the job folder itself; pass-tool "
            "output goes in its own folder so originals are kept")
    for name in relight.PASS_NAMES:
        if _inside(out_dir, os.path.join(job_dir, name)):
            raise ValueError(
                f"out_dir {out_dir} is inside the job's {name} "
                "pass folder; refusing to overwrite original frames")
    count = relight.pass_frame_count(job_dir, pass_name)
    if not count:
        raise ValueError(f"no {pass_name} frames in {job_dir}")
    # Pre-scan: a corrupt/missing frame fails the whole run before
    # anything is written, instead of a partial sequence plus a
    # pass_tool.json claiming success.
    frames = []
    missing = []
    for i in range(count):
        arr = relight.read_pass_frame(job_dir, pass_name, i)
        if arr is None:
            missing.append(i)
        frames.append(arr)
    if missing:
        raise ValueError(
            f"{len(missing)} of {count} {pass_name} frame(s) are "
            f"corrupt or missing (frame indices {missing}); "
            "nothing written")
    os.makedirs(out_dir, exist_ok=True)
    record_path = os.path.join(out_dir, "pass_tool.json")
    if os.path.isfile(record_path):
        os.remove(record_path)  # no stale success claim mid-run
    written_names = set()
    for i, arr in enumerate(frames):
        out = apply_op(arr, op_id, cleaned)
        name = f"frame_{i:04d}.png"
        path = os.path.join(out_dir, name)
        if out.ndim == 3 and out.shape[2] == 4:
            io_utils.save_png_rgba(path, out)
        else:
            io_utils.save_image(path, out, "png")
        written_names.add(name)
        if progress:
            progress(f"{op_id} {pass_name} {i + 1}/{count}",
                     (i + 1) / count)
    _prune_stale_frames(out_dir, written_names)
    record = {"pass": pass_name, "op": op_id, "frames": len(frames),
              "out_dir": out_dir, "params": cleaned}
    with open(record_path, "w") as fh:
        json.dump(record, fh, indent=1)
    return record
