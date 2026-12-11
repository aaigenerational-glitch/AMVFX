"""I/O for AMVFX: frames, PNG sequences, per-pass MP4s and multi-layer EXR.

EXR layout follows Beeble Studio's published spec: 16-bit float, one file
per frame, layers named ``<Layer>.red/.green/.blue`` with layers
Source, Alpha, Normal, Basecolor, Depth, Roughness, Metallic, Specular.
"""
import os
import subprocess

import numpy as np

try:
    import OpenEXR
    import Imath
    _HAS_EXR = True
except Exception:  # pragma: no cover
    _HAS_EXR = False


def has_exr() -> bool:
    return _HAS_EXR


def to_uint8(arr: np.ndarray) -> np.ndarray:
    # NaN/inf from a model must not become undefined pixel values:
    # NaN -> 0, +inf -> 1, -inf -> 0 before clipping.
    a = np.nan_to_num(np.asarray(arr, dtype=np.float64),
                      nan=0.0, posinf=1.0, neginf=0.0)
    a = np.clip(a, 0.0, 1.0)
    return (a * 255.0 + 0.5).astype(np.uint8)


def _ensure_parent(path: str) -> None:
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)


def _write_image(path: str, img, params=None) -> None:
    """cv2.imwrite that fails loudly instead of silently writing nothing
    (bad extension / unwritable folder used to look like success)."""
    import cv2
    _ensure_parent(path)
    try:
        ok = (cv2.imwrite(path, img, params) if params
              else cv2.imwrite(path, img))
    except cv2.error:
        ok = False
    if not ok:
        raise OSError(f"Could not write image: {path}")


def save_png(path: str, arr: np.ndarray) -> None:
    """Save float [0,1] array (H,W) or (H,W,3) as 8-bit PNG (RGB order)."""
    import cv2
    u8 = to_uint8(arr)
    if u8.ndim == 3:
        u8 = cv2.cvtColor(u8, cv2.COLOR_RGB2BGR)
    _write_image(path, u8)


def write_multilayer_exr(path: str, passes: dict) -> None:
    """Write one multi-layer half-float EXR.

    passes: name -> float array (H,W) or (H,W,3), values in [0,1]
            (depth may exceed if raw metric; stored as-is).
    Layer names mirror Beeble: Source, Alpha, Normal, Basecolor, Depth,
    Roughness, Metallic, Specular, AO.
    """
    if not _HAS_EXR:
        raise RuntimeError("OpenEXR python package not available")
    layer_names = {
        "source": "Source", "alpha": "Alpha", "normal": "Normal",
        "basecolor": "Basecolor", "depth": "Depth", "roughness": "Roughness",
        "metallic": "Metallic", "specular": "Specular", "ao": "AO",
    }
    if not passes:
        raise ValueError("write_multilayer_exr needs at least one pass")
    channels = {}
    data = {}
    height = width = None
    for key, arr in passes.items():
        layer = layer_names.get(key, key.capitalize())
        a = np.asarray(arr, dtype=np.float32)
        if a.ndim == 2:
            a = a[..., None]
        if a.ndim != 3 or a.shape[2] not in (1, 3):
            raise ValueError(
                f"pass {key!r} must be (H,W) or (H,W,3), got {a.shape}")
        if height is None:
            height, width = a.shape[0], a.shape[1]
        elif (a.shape[0], a.shape[1]) != (height, width):
            raise ValueError(
                f"pass {key!r} is {a.shape[1]}x{a.shape[0]}, "
                f"expected {width}x{height} like the other passes")
        chan_names = ["red", "green", "blue"][: a.shape[2]]
        for i, cn in enumerate(chan_names):
            name = f"{layer}.{cn}"
            channels[name] = Imath.Channel(Imath.PixelType(Imath.PixelType.HALF))
            data[name] = a[:, :, i].astype(np.float16).tobytes()
    header = OpenEXR.Header(width, height)
    header["channels"] = channels
    header["compression"] = Imath.Compression(Imath.Compression.ZIP_COMPRESSION)
    _ensure_parent(path)
    out = OpenEXR.OutputFile(path, header)
    out.writePixels(data)
    out.close()


def read_exr_layers(path: str):
    """Return (layer_names, {channel: (H,W) float32}) for verification."""
    if not _HAS_EXR:
        raise RuntimeError("OpenEXR python package not available")
    f = OpenEXR.InputFile(path)
    hdr = f.header()
    dw = hdr["dataWindow"]
    w = dw.max.x - dw.min.x + 1
    h = dw.max.y - dw.min.y + 1
    out = {}
    for name in hdr["channels"]:
        raw = f.channel(name, Imath.PixelType(Imath.PixelType.FLOAT))
        out[name] = np.frombuffer(raw, dtype=np.float32).reshape(h, w)
    f.close()
    return sorted(out.keys()), out


def extract_frames(video_path: str, max_frames: int = 0, max_width: int = 0,
                   start_frame: int = 0, end_frame: int = 0):
    """Decode a video to a list of RGB float frames [0,1] + fps.

    Uses OpenCV (already a hard dependency). Image inputs should be
    handled by load_image instead.

    start_frame / end_frame trim the clip by frame index (end exclusive,
    0 = to the end) - this is how the After Effects panel honours a
    timeline layer's in/out points instead of generating the whole file.
    Frames before start_frame are skipped by sequential decode, which
    stays exact on codecs where seeking lands on keyframes.
    """
    import cv2
    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        raise RuntimeError(f"Could not open video: {video_path}")
    fps = cap.get(cv2.CAP_PROP_FPS) or 24.0
    if not np.isfinite(fps) or fps <= 0:
        fps = 24.0
    frames = []
    idx = 0
    try:
        while True:
            ok, bgr = cap.read()
            if not ok:
                break
            if idx < start_frame:
                idx += 1
                continue
            if end_frame and idx >= end_frame:
                break
            if max_width and bgr.shape[1] > max_width:
                scale = max_width / bgr.shape[1]
                bgr = cv2.resize(
                    bgr, (max_width, max(1, int(bgr.shape[0] * scale))),
                    interpolation=cv2.INTER_AREA)
            frames.append(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0)
            idx += 1
            if max_frames and len(frames) >= max_frames:
                break
    finally:
        cap.release()
    return frames, float(fps)


def load_image(path: str, max_width: int = 0) -> np.ndarray:
    import cv2
    bgr = cv2.imread(path, cv2.IMREAD_COLOR)
    if bgr is None:
        raise RuntimeError(f"Could not read image: {path}")
    if max_width and bgr.shape[1] > max_width:
        scale = max_width / bgr.shape[1]
        bgr = cv2.resize(
            bgr, (max_width, max(1, int(bgr.shape[0] * scale))),
            interpolation=cv2.INTER_AREA)
    return cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0


def load_image_rgba(path: str):
    """Load an image keeping its alpha channel: returns (rgb, alpha)
    float32 in [0, 1]. An image with no alpha channel (JPEG, plain
    RGB PNG) gets a fully opaque alpha instead of an error, so
    Character Stage can accept either an RGBA cut-out or a plain
    character image plus a separate alpha pass."""
    import cv2
    bgra = cv2.imread(path, cv2.IMREAD_UNCHANGED)
    if bgra is None:
        raise RuntimeError(f"Could not read image: {path}")
    scale = 65535.0 if bgra.dtype == np.uint16 else 255.0
    if bgra.ndim == 2:  # grayscale
        gray = bgra.astype(np.float32) / scale
        return np.repeat(gray[:, :, None], 3, axis=2), np.ones_like(gray)
    if bgra.shape[2] == 4:
        rgb = cv2.cvtColor(bgra, cv2.COLOR_BGRA2RGB)
        alpha = bgra[:, :, 3].astype(np.float32) / scale
    else:
        rgb = cv2.cvtColor(bgra[:, :, :3], cv2.COLOR_BGR2RGB)
        alpha = np.ones(bgra.shape[:2], np.float32)
    return rgb.astype(np.float32) / scale, alpha


def encode_mp4(png_dir: str, out_path: str, fps: float) -> bool:
    """Encode a frame_%04d.png sequence to an H.264 MP4 via ffmpeg."""
    if not np.isfinite(fps) or fps <= 0:
        raise ValueError(f"fps must be positive, got {fps!r}")
    _ensure_parent(out_path)
    cmd = ["ffmpeg", "-y", "-framerate", str(fps), "-i",
           os.path.join(png_dir, "frame_%04d.png"),
           "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18", out_path]
    r = subprocess.run(cmd, capture_output=True, text=True)
    return r.returncode == 0 and os.path.exists(out_path)


# ---------------------------------------------------------- export formats
# Host-readable everywhere: AE / Blender / DaVinci Resolve / Fusion /
# Nuke all read PNG/JPEG/TIFF sequences and MP4/MOV/MKV video.
VIDEO_CONTAINERS = ("mp4", "mov", "mkv", "webm")
VIDEO_CODECS = {"h264": "libx264", "h265": "libx265",
                "prores": "prores_ks", "vp9": "libvpx-vp9"}
IMAGE_FORMATS = {"png": ".png", "jpeg": ".jpg", "tiff": ".tif"}


def save_image(path: str, arr, fmt: str = "png", quality: int = 95) -> str:
    """Save float [0,1] frame as PNG/JPEG/TIFF (16-bit TIFF)."""
    import cv2
    fmt = str(fmt).lower()
    if fmt not in IMAGE_FORMATS:
        raise ValueError(f"image format must be one of {list(IMAGE_FORMATS)}")
    if fmt == "tiff":
        a = np.nan_to_num(np.asarray(arr, dtype=np.float64),
                          nan=0.0, posinf=1.0, neginf=0.0)
        u16 = (np.clip(a, 0, 1) * 65535).astype(np.uint16)
        if u16.ndim == 3:
            u16 = cv2.cvtColor(u16, cv2.COLOR_RGB2BGR)
        _write_image(path, u16)
        return path
    u8 = to_uint8(arr)
    if u8.ndim == 3:
        u8 = cv2.cvtColor(u8, cv2.COLOR_RGB2BGR)
    params = ([cv2.IMWRITE_JPEG_QUALITY,
               max(1, min(100, int(quality)))]
              if fmt == "jpeg" else
              [cv2.IMWRITE_PNG_COMPRESSION, 3])
    _write_image(path, u8, params)
    return path


def encode_video(seq_dir: str, out_path: str, fps: float,
                 container: str = "mp4", codec: str = "h264",
                 crf: int = 18, seq_ext: str = ".png") -> bool:
    """Encode a frame_%04d sequence to MP4/MOV/MKV/WebM via ffmpeg.

    ProRes (MOV) is the editing-friendly intermediate AE/Resolve love;
    H.264/H.265 CRF controls quality/size; VP9 for WebM.
    """
    container = str(container).lower()
    codec = str(codec).lower()
    if container not in VIDEO_CONTAINERS:
        raise ValueError(f"container must be one of {VIDEO_CONTAINERS}")
    if codec not in VIDEO_CODECS:
        raise ValueError(f"codec must be one of {list(VIDEO_CODECS)}")
    if not np.isfinite(fps) or fps <= 0:
        raise ValueError(f"fps must be positive, got {fps!r}")
    _ensure_parent(out_path)
    cmd = ["ffmpeg", "-y", "-framerate", str(fps), "-i",
           os.path.join(seq_dir, f"frame_%04d{seq_ext}"),
           "-c:v", VIDEO_CODECS[codec]]
    if codec == "prores":
        cmd += ["-profile:v", "3", "-pix_fmt", "yuv422p10le"]
    elif codec == "vp9":
        cmd += ["-pix_fmt", "yuv420p", "-crf", str(crf), "-b:v", "0"]
    else:
        cmd += ["-pix_fmt", "yuv420p", "-crf", str(crf),
                "-preset", "medium"]
        if container in ("mp4", "mov"):
            cmd += ["-movflags", "+faststart"]
    cmd.append(out_path)
    r = subprocess.run(cmd, capture_output=True, text=True)
    return r.returncode == 0 and os.path.exists(out_path)
