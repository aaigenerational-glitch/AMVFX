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


def _atomic_write_image(path: str, img, suffix: str,
                        params=None) -> None:
    """Encode via a unique temp file beside the target, then
    os.replace it over: a failed/interrupted write never truncates
    the previous good image. The temp carries the format's suffix
    (cv2 picks its encoder from the extension). A symlinked target
    is written through, so the link itself survives; an existing
    file's permission bits are carried over."""
    import stat
    import tempfile
    _ensure_parent(path)
    target = os.path.realpath(path) if os.path.islink(path) else path
    parent = os.path.dirname(os.path.abspath(target))
    fd, tmp = tempfile.mkstemp(prefix=".amvfx-", suffix=suffix,
                               dir=parent)
    os.close(fd)
    try:
        _write_image(tmp, img, params)
        try:
            os.chmod(tmp, stat.S_IMODE(os.stat(target).st_mode))
        except OSError:
            pass  # new file (or unstatable): default mode is fine
        os.replace(tmp, target)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def save_png(path: str, arr: np.ndarray) -> None:
    """Save float [0,1] array (H,W) or (H,W,3) as 8-bit PNG (RGB order).

    Atomic (see _atomic_write_image): stage/look exports, previews
    and pass frames all share this.
    """
    import cv2
    u8 = to_uint8(arr)
    if u8.ndim == 3:
        u8 = cv2.cvtColor(u8, cv2.COLOR_RGB2BGR)
    _atomic_write_image(path, u8, ".png")


def save_png_rgba(path: str, arr: np.ndarray) -> None:
    """Save float [0,1] (H,W,4) RGBA as 8-bit PNG with alpha.

    save_png converts RGB->BGR and would mangle/drop the alpha
    channel Z-Stack layers live by; this converts RGBA->BGRA."""
    import cv2
    u8 = to_uint8(arr)
    if u8.ndim != 3 or u8.shape[2] != 4:
        raise ValueError(f"save_png_rgba needs (H,W,4), got {u8.shape}")
    _atomic_write_image(path, cv2.cvtColor(u8, cv2.COLOR_RGBA2BGRA),
                        ".png")


def write_multilayer_exr(path: str, passes: dict,
                         depth: str = "half",
                         compression: str = "zip") -> None:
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
    seen_layers = {}
    for key, arr in passes.items():
        layer = layer_names.get(key, key.capitalize())
        if layer in seen_layers:
            # {"alpha": ..., "Alpha": ...} both map to the Alpha
            # layer: the second silently overwrote the first in
            # the channel dict, so one pass vanished from the EXR.
            raise ValueError(
                f"passes {seen_layers[layer]!r} and {key!r} both "
                f"map to EXR layer {layer!r} -- refusing to drop "
                "one of them; rename or remove a pass")
        seen_layers[layer] = key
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
            ptype = (Imath.PixelType.FLOAT if depth == "float"
                     else Imath.PixelType.HALF)
            channels[name] = Imath.Channel(Imath.PixelType(ptype))
            data[name] = a[:, :, i].astype(
                np.float32 if depth == "float" else np.float16).tobytes()
    header = OpenEXR.Header(width, height)
    header["channels"] = channels
    _comp = {"zip": Imath.Compression.ZIP_COMPRESSION,
             "none": Imath.Compression.NO_COMPRESSION,
             "rle": Imath.Compression.RLE_COMPRESSION,
             "piz": Imath.Compression.PIZ_COMPRESSION}
    if compression not in _comp:
        raise ValueError(f"exr compression must be one of {sorted(_comp)}")
    header["compression"] = Imath.Compression(_comp[compression])
    _ensure_parent(path)
    out = OpenEXR.OutputFile(path, header)
    try:
        out.writePixels(data)
    finally:
        # A failed writePixels used to leak the open file handle
        # (and on Windows keep the partial EXR locked).
        out.close()


def exr_channel_names(path: str):
    """Channel names from the EXR header only (no pixel decode), so
    callers can check which pass layers a file carries cheaply.
    Raises RuntimeError without OpenEXR, OSError on a bad file."""
    if not _HAS_EXR:
        raise RuntimeError("OpenEXR python package not available")
    f = OpenEXR.InputFile(path)
    try:
        return sorted(f.header()["channels"].keys())
    finally:
        f.close()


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


def scaled_dimensions(width, height, max_width=0):
    """Output (w, h) for a max_width downscale, aspect-true.

    Height rounds to nearest instead of truncating: int() turned a
    1000x15 strip at max_width=100 into 100x1 (ideal 1.5px, a 33%
    squash) and systematically shaved up to a row off every scaled
    job. Shared by decode and preflight so the previewed output
    resolution is the one actually generated.
    """
    width, height = int(width), int(height)
    if not max_width or width <= max_width:
        return width, height
    return int(max_width), max(1, int(height * max_width / width + 0.5))


# Containers sometimes report a timescale as fps (90000, 1000, ...).
# Trusting it put an absurd fps in the manifest and asked ffmpeg to
# encode at that rate. Real camera/screen rates live well under 240.
MAX_PLAUSIBLE_FPS = 240.0
FALLBACK_FPS = 24.0


def sane_fps(reported):
    """(fps_to_use, fell_back) for a container-reported frame rate."""
    try:
        fps = float(reported)
    except (TypeError, ValueError):
        return FALLBACK_FPS, True
    if not np.isfinite(fps) or fps <= 0 or fps > MAX_PLAUSIBLE_FPS:
        return FALLBACK_FPS, True
    return fps, False


class DecodeCancelled(RuntimeError):
    """extract_frames was cancelled via its cancel_event.

    pipeline.run translates this to pipeline.CancelledError (the
    type hosts check); io_utils cannot import pipeline (circular).
    """


def _cancel_requested(cancel_event) -> bool:
    if cancel_event is None:
        return False
    return bool(cancel_event() if callable(cancel_event)
                else cancel_event.is_set())


def extract_frames(video_path: str, max_frames: int = 0, max_width: int = 0,
                   start_frame: int = 0, end_frame: int = 0, info=None,
                   progress=None, cancel_event=None):
    """Decode a video to a list of RGB float frames [0,1] + fps.

    Uses OpenCV (already a hard dependency). Image inputs should be
    handled by load_image instead.

    start_frame / end_frame trim the clip by frame index (end exclusive,
    0 = to the end) - this is how the After Effects panel honours a
    timeline layer's in/out points instead of generating the whole file.
    Frames before start_frame are skipped by sequential decode, which
    stays exact on codecs where seeking lands on keyframes.

    Some recordings change resolution mid-stream (adaptive capture,
    window resizes). Passes must share one size, so later frames are
    resized to the first kept frame's output size instead of failing
    the whole job in generate() after a full decode. Pass a dict as
    ``info`` to receive the decode report (reported vs used fps,
    source resolutions seen, frames resized) for the manifest.

    ``progress(msg, fraction)`` reports decode progress (a long
    clip used to decode in silence) and ``cancel_event`` (callable
    or threading.Event) aborts with DecodeCancelled between
    frames. When the container's frame count promises more kept
    frames than actually decode, info records the shortfall and a
    warning -- a truncated/corrupt tail must not silently shrink
    the job.
    """
    import cv2
    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        raise RuntimeError(f"Could not open video: {video_path}")
    reported_fps = cap.get(cv2.CAP_PROP_FPS)
    fps, fps_fallback = sane_fps(reported_fps)
    try:
        container_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    except Exception:
        container_frames = 0
    expected = None
    if container_frames > 0:
        expected = max(0, container_frames - start_frame)
        if end_frame:
            expected = min(expected, max(0, end_frame - start_frame))
        if max_frames:
            expected = min(expected, max_frames)
    frames = []
    idx = 0
    target = None          # (w, h) every kept frame is normalised to
    source_sizes = []      # distinct [w, h] in decode order
    resized = 0
    hit_eof = False

    def _report():
        if progress is None:
            return
        frac = (len(frames) / expected) if expected else None
        msg = (f"Decoding input — frame {len(frames)}"
               + (f"/{expected}" if expected else ""))
        try:
            progress(msg, frac)
        except TypeError:
            progress(msg)

    try:
        while True:
            if _cancel_requested(cancel_event):
                raise DecodeCancelled(
                    f"decode cancelled after {len(frames)} frame(s) "
                    f"of {video_path}")
            ok, bgr = cap.read()
            if not ok or bgr is None:
                hit_eof = True
                break
            if idx < start_frame:
                idx += 1
                continue
            if end_frame and idx >= end_frame:
                break
            size = [int(bgr.shape[1]), int(bgr.shape[0])]
            if size not in source_sizes and len(source_sizes) < 16:
                source_sizes.append(size)
            if target is None:
                target = scaled_dimensions(size[0], size[1], max_width)
            if (size[0], size[1]) != target:
                shrinking = target[0] * target[1] < size[0] * size[1]
                bgr = cv2.resize(
                    bgr, target,
                    interpolation=(cv2.INTER_AREA if shrinking
                                   else cv2.INTER_LINEAR))
                if len(source_sizes) > 1 or max_width:
                    resized += 1
            frames.append(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0)
            idx += 1
            if len(frames) % 10 == 0:
                _report()
            if max_frames and len(frames) >= max_frames:
                break
    finally:
        cap.release()
    _report()
    # Shortfall: the container promised `expected` kept frames but
    # EOF arrived first. (Stopping at max_frames/end_frame is the
    # request being honoured, not a shortfall.)
    shortfall = 0
    warnings = []
    if hit_eof and expected is not None and len(frames) < expected:
        shortfall = expected - len(frames)
        warnings.append(
            f"container reports {container_frames} frames but only "
            f"{len(frames)} decoded in the requested range "
            f"({shortfall} short — truncated or corrupt tail?); "
            "the job uses the decoded frames")
    if info is not None:
        info.update({
            "reported_fps": (float(reported_fps)
                             if reported_fps is not None
                             and np.isfinite(reported_fps) else None),
            "fps": fps,
            "fps_fallback": fps_fallback,
            "source_resolutions": source_sizes,
            "output_resolution": list(target) if target else None,
            "frames_resized": resized,
            "variable_resolution": len(source_sizes) > 1,
            "container_frames": container_frames or None,
            "frames_expected": expected,
            "frames_decoded": len(frames),
            "frame_shortfall": shortfall,
            "warnings": warnings,
        })
    return frames, float(fps)


def normalise_decoded(raw, path="image"):
    """(rgb, alpha, depth_label) float32 in [0, 1] from a cv2 decode.

    One shared truth for every still-image entry point (Generate,
    Stage character, Looks, relight pass frames, preflight). Before
    this, each caller scaled by 255 unless uint16: a 32-bit float
    TIFF -- a routine AE/Resolve export -- loaded near-black in
    Stage/Relight (0.5 became 0.002), was refused outright by
    Generate/preflight (IMREAD_COLOR cannot decode it), and a
    32-bit integer TIFF crashed Stage with a raw cv2.error. 16-bit
    sources were also silently quantised to 8-bit by IMREAD_COLOR.

    Float values are display-referred [0, 1] here: NaN -> 0,
    +inf/over-range -> 1, under-range -> 0 (HDR headroom is clipped,
    and probe_image reports when that clipping will happen).
    Unsupported pixel types raise a plain RuntimeError naming the
    type and the fix instead of a cv2 assertion.
    """
    if raw is None:
        raise RuntimeError(f"Could not read image: {path}")
    a = np.asarray(raw)
    if a.dtype == np.uint8:
        f, depth = a.astype(np.float32) / 255.0, "8-bit"
    elif a.dtype == np.uint16:
        f, depth = a.astype(np.float32) / 65535.0, "16-bit"
    elif a.dtype in (np.float32, np.float64):
        f = np.clip(np.nan_to_num(a.astype(np.float64), nan=0.0,
                                  posinf=1.0, neginf=0.0),
                    0.0, 1.0).astype(np.float32)
        depth = "32-bit float"
    else:
        raise RuntimeError(
            f"unsupported pixel type {a.dtype} in {path} — re-export "
            "as 8-bit, 16-bit or 32-bit float PNG/TIFF")
    if f.ndim == 2:  # grayscale
        return (np.repeat(f[:, :, None], 3, axis=2),
                np.ones(f.shape, np.float32), depth)
    if f.ndim != 3 or f.shape[2] not in (1, 2, 3, 4):
        raise RuntimeError(
            f"unsupported channel layout {a.shape} in {path} — "
            "re-export as grayscale, RGB or RGBA")
    if f.shape[2] == 1:
        g = f[:, :, 0]
        return (np.repeat(g[:, :, None], 3, axis=2),
                np.ones(g.shape, np.float32), depth)
    if f.shape[2] == 2:  # gray + alpha
        g = f[:, :, 0]
        return (np.repeat(g[:, :, None], 3, axis=2),
                f[:, :, 1].copy(), depth)
    rgb = np.ascontiguousarray(f[:, :, [2, 1, 0]])  # BGR(A) -> RGB
    alpha = (f[:, :, 3].copy() if f.shape[2] == 4
             else np.ones(f.shape[:2], np.float32))
    return rgb, alpha, depth


def exif_orientation(path: str):
    """EXIF orientation tag (1-8) or None. Guarded: no PIL, no
    EXIF, or an unreadable file all mean None, never an error."""
    try:
        from PIL import Image
        with Image.open(str(path)) as img:
            value = img.getexif().get(274)
        value = int(value)
        return value if 1 <= value <= 8 else None
    except Exception:
        return None


# Stored -> displayed transforms per EXIF orientation, matching
# PIL.ImageOps.exif_transpose (verified against it). cv2.imread
# does NOT apply EXIF orientation, so a phone photo used to
# generate sideways with swapped dimensions everywhere.
_EXIF_OPS = {
    2: np.fliplr,
    3: lambda a: np.rot90(a, 2),
    4: np.flipud,
    5: lambda a: np.swapaxes(a, 0, 1),
    6: lambda a: np.rot90(a, -1),
    7: lambda a: np.flip(np.swapaxes(a, 0, 1)),
    8: lambda a: np.rot90(a, 1),
}


def _read_image_raw(path: str):
    """cv2 decode with EXIF orientation applied. Returns
    (raw_array_or_None, orientation_or_None)."""
    import cv2
    raw = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
    if raw is None:
        return None, None
    orientation = exif_orientation(path)
    op = _EXIF_OPS.get(orientation)
    if op is not None:
        raw = np.ascontiguousarray(op(raw))
    return raw, orientation


def probe_image(path: str) -> dict:
    """Decode-check a still for preflight: size, depth, float range.

    Raises the same plain RuntimeError load_image would, so preflight
    and Generate can never disagree about whether an image works.
    Width/height are the DISPLAYED size (EXIF orientation applied,
    as load_image returns). Also reports embedded alpha (present /
    actually non-opaque -- Generate's source pass is opaque, so a
    real matte in the file would otherwise vanish silently).
    """
    raw, orientation = _read_image_raw(path)
    if raw is None:
        raise RuntimeError(f"Could not read image: {path}")
    _rgb, alpha, depth = normalise_decoded(raw, path)
    has_alpha = raw.ndim == 3 and raw.shape[2] in (2, 4)
    info = {"width": int(raw.shape[1]), "height": int(raw.shape[0]),
            "depth": depth, "float_out_of_range": False,
            "has_alpha": bool(has_alpha),
            "alpha_nonopaque": bool(has_alpha
                                    and float(alpha.min()) < 0.999),
            "exif_orientation": orientation}
    if raw.dtype in (np.float32, np.float64):
        finite = raw[np.isfinite(raw)]
        info["float_out_of_range"] = bool(
            finite.size != raw.size
            or (finite.size and (finite.min() < 0.0
                                 or finite.max() > 1.0)))
    return info


def load_image(path: str, max_width: int = 0) -> np.ndarray:
    import cv2
    raw, _orientation = _read_image_raw(path)
    rgb, _alpha, _depth = normalise_decoded(raw, path)
    target = scaled_dimensions(rgb.shape[1], rgb.shape[0], max_width)
    if target != (rgb.shape[1], rgb.shape[0]):
        rgb = cv2.resize(rgb, target, interpolation=cv2.INTER_AREA)
    return np.ascontiguousarray(rgb, dtype=np.float32)


def load_image_rgba(path: str, max_width: int = 0):
    """Load an image keeping its alpha channel: returns (rgb, alpha)
    float32 in [0, 1]. An image with no alpha channel (JPEG, plain
    RGB PNG) gets a fully opaque alpha instead of an error, so
    Character Stage can accept either an RGBA cut-out or a plain
    character image plus a separate alpha pass. ``max_width``
    downscales rgb AND alpha together (same rounding as
    load_image), so an alpha-passthrough still lines up with the
    capped source/depth passes."""
    import cv2
    raw, _orientation = _read_image_raw(path)
    rgb, alpha, _depth = normalise_decoded(raw, path)
    target = scaled_dimensions(rgb.shape[1], rgb.shape[0], max_width)
    if target != (rgb.shape[1], rgb.shape[0]):
        rgb = cv2.resize(rgb, target, interpolation=cv2.INTER_AREA)
        alpha = cv2.resize(alpha, target,
                           interpolation=cv2.INTER_AREA)
    return (np.ascontiguousarray(rgb, dtype=np.float32),
            np.ascontiguousarray(alpha, dtype=np.float32))


def probe_video_fidelity(path: str) -> dict:
    """What decode will lose from a video: audio, alpha, HDR/10-bit.

    cv2 decodes 8-bit BGR frames only: an embedded alpha channel,
    10-bit/HDR (PQ/HLG) range, and the audio track all vanish
    without a word unless probed. Uses ffprobe when available
    (header only, no decode); never raises -- an unprobeable file
    returns {"probed": False, "warnings": []} and generation
    proceeds exactly as before.
    """
    import json
    import shutil
    info = {"probed": False, "has_audio": False, "audio_codecs": [],
            "has_alpha": False, "pix_fmt": None, "bit_depth": None,
            "hdr_transfer": None, "color_primaries": None,
            "color_space": None, "wide_gamut": False,
            "warnings": []}
    exe = shutil.which("ffprobe")
    if not exe:
        try:
            from . import ffmpeg_tools
            ffmpeg = ffmpeg_tools.find_ffmpeg()
            if ffmpeg:
                cand = os.path.join(os.path.dirname(ffmpeg),
                                    "ffprobe")
                exe = cand if os.path.isfile(cand) \
                    and os.access(cand, os.X_OK) else None
        except Exception:
            exe = None
    if not exe or not os.path.isfile(str(path)):
        return info
    try:
        r = subprocess.run(
            [exe, "-v", "error", "-show_streams", "-of", "json",
             str(path)], capture_output=True, text=True, timeout=15)
        streams = json.loads(r.stdout or "{}").get("streams") or []
    except Exception:
        return info
    info["probed"] = True
    for stream in streams:
        if stream.get("codec_type") == "audio":
            info["has_audio"] = True
            if stream.get("codec_name"):
                info["audio_codecs"].append(stream["codec_name"])
        elif stream.get("codec_type") == "video" \
                and info["pix_fmt"] is None:
            pix = str(stream.get("pix_fmt") or "")
            info["pix_fmt"] = pix or None
            info["has_alpha"] = pix.startswith("yuva") \
                or pix.startswith("rgba") or pix.startswith("bgra") \
                or pix.startswith("argb") or pix.startswith("abgr") \
                or pix.startswith("gbrap")
            bits = stream.get("bits_per_raw_sample")
            try:
                info["bit_depth"] = int(bits) if bits else None
            except (TypeError, ValueError):
                info["bit_depth"] = None
            if info["bit_depth"] is None:
                for depth in (16, 14, 12, 10):
                    if str(depth) in pix:
                        info["bit_depth"] = depth
                        break
            transfer = str(stream.get("color_transfer") or "")
            if transfer in ("smpte2084", "arib-std-b67"):
                info["hdr_transfer"] = transfer
            # Wide gamut (bundle 18): Rec.2020 / Display P3
            # primaries decode into the 8-bit sRGB/BT.709
            # pipeline, so saturated colours outside sRGB clip
            # to the gamut edge -- named, with the CC gamut
            # warning scope + soft clip as the tools for it.
            primaries = str(stream.get("color_primaries") or "")
            info["color_primaries"] = primaries or None
            info["color_space"] = str(
                stream.get("color_space") or "") or None
            info["wide_gamut"] = primaries in (
                "bt2020", "smpte432", "smpte431")
    warnings = info["warnings"]
    if info["has_audio"]:
        warnings.append(
            "input has an audio track"
            + (f" ({', '.join(info['audio_codecs'])})"
               if info["audio_codecs"] else "")
            + " — the source movie and video renders carry it "
              "(stream copy when the container allows, else "
              "re-encoded, named in the render record); pass "
              "movies and image sequences are silent by design")
    if info["has_alpha"]:
        warnings.append(
            f"input video carries an embedded alpha channel "
            f"({info['pix_fmt']}) — decode drops it; the alpha pass "
            "comes from the model/chroma alpha source, not the "
            "file (alpha_source=input is stills-only: export an "
            "RGBA still or image sequence to pass alpha through)")
    if info["hdr_transfer"] or (info["bit_depth"] or 8) > 8:
        detail = info["hdr_transfer"] or f"{info['bit_depth']}-bit"
        warnings.append(
            f"input is {detail} ({info['pix_fmt']}) — decode "
            "converts to 8-bit SDR, so HDR range/precision is "
            "clipped in every pass; exports are tagged BT.709 "
            "SDR with no HDR metadata (see Color Correction → "
            "HDR / wide gamut notes; Soft clip rolls highlights "
            "off instead of hard-clipping them)")
    if info["wide_gamut"]:
        warnings.append(
            f"input is wide-gamut ({info['color_primaries']} "
            "primaries) — decode converts to sRGB/BT.709, so "
            "colours outside sRGB clip to the gamut edge; the "
            "Color Correction gamut warning scope shows where")
    return info


# Last ffmpeg encode failure, for honest caller messages. The old
# bool-only contract made every failure read "(is ffmpeg installed?)"
# even when ffmpeg ran and rejected the job (e.g. odd dimensions).
_last_encode_error = ""
_last_encode_note = ""


def last_encode_error() -> str:
    """Why the most recent encode_video/encode_mp4 returned False."""
    return _last_encode_error


def last_encode_note() -> str:
    """Non-fatal truth about the most recent encode_video: hardware
    fallback, an option the codec cannot honour (ProRes keyframe
    distance), a preset the hardware encoder does not take. Callers
    surface this in job warnings -- it used to be computed and
    dropped, so a silent software fallback looked like hardware."""
    return _last_encode_note


def _run_ffmpeg(cmd, out_path) -> bool:
    global _last_encode_error
    # Resolve (and if necessary auto-install) ffmpeg here, at the
    # only place it is truly needed: encoding video. Sequence/EXR
    # generation never reaches this and never blocks on ffmpeg.
    from . import ffmpeg_tools
    try:
        exe = ffmpeg_tools.ensure_ffmpeg()
    except RuntimeError as exc:
        _last_encode_error = str(exc)
        return False
    cmd = [exe] + list(cmd[1:])
    try:
        r = subprocess.run(cmd, capture_output=True, text=True)
    except OSError as exc:
        # FileNotFoundError, PermissionError (exec bit lost
        # unzipping), OSError exec-format: all are "ffmpeg could
        # not be launched", never a raw crash out of encode.
        _last_encode_error = (
            f"ffmpeg could not be launched ({exc.strerror or exc})"
            " — choose Image sequence output (no ffmpeg needed) "
            "or repair the install")
        return False
    if r.returncode == 0 and os.path.exists(out_path) \
            and os.path.getsize(out_path) > 0:
        _last_encode_error = ""
        return True
    tail = [ln.strip() for ln in (r.stderr or "").splitlines()
            if ln.strip()]
    _last_encode_error = tail[-1] if tail else \
        f"ffmpeg exited {r.returncode} without writing {out_path}"
    return False


# libx264/libx265 in yuv420p reject odd width OR height outright
# ("width not divisible by 2"), so an 853x479 clip — or any max_width
# scale landing on an odd height — generated every pass and then
# produced no movie at all. Pad one black row/column (pixels stay
# top-left aligned for compositing) instead of cropping picture.
# ProRes/VP9 accept odd dimensions and keep the exact size.
_EVEN_PAD = "pad=ceil(iw/2)*2:ceil(ih/2)*2"
# libx265 additionally refuses frames under 16px on either side
# ("Image size is too small"), so tiny inputs pad up to 16.
_X265_PAD = "pad=max(ceil(iw/2)*2\\,16):max(ceil(ih/2)*2\\,16)"
# libx265 10/12-bit (main10/main12) aborts outright below 64px
# width in current ffmpeg builds (verified 2026-12-24: 48x32
# crashes, 64x32 encodes) -- pad width up instead of failing.
_X265_DEEP_PAD = "pad=max(ceil(iw/2)*2\\,64):max(ceil(ih/2)*2\\,16)"


def video_resolution(width, height, codec, profile=""):
    """Actual movie dimensions for a codec: h264 pads odd sides up
    by one, h265 also pads sides under 16px up to 16 (width to 64
    for main10/main12, whose encoder aborts below that); prores/
    vp9 keep the exact frame size."""
    codec = str(codec).lower()
    w, h = int(width), int(height)
    if codec == "h264":
        return [w + w % 2, h + h % 2]
    if codec == "h265":
        min_w = 64 if str(profile).lower() in (
            "main10", "main12") else 16
        return [max(w + w % 2, min_w), max(h + h % 2, 16)]
    return [w, h]


# Colour tagging: the output options (-color_primaries/-color_trc)
# alone do NOT reach the file -- ffprobe showed primaries/transfer
# "unknown" on every codec while matrix+range landed (verified
# 2026-12-17), so AE/Resolve colour management had to guess. The
# encoder takes colour properties from the frames, so the filter
# chain must stamp them: scale converts RGB->YUV with the BT.709
# matrix/limited range we claim, setparams writes primaries/
# transfer/matrix/range onto the frames. Output options stay as
# belt-and-braces for containers that read them. Pixels are the
# same BT.709 limited-range values as before; only the tags land.
_COLOUR_FILTER = (
    "scale=out_color_matrix=bt709:out_range=tv,"
    "setparams=color_primaries=bt709:color_trc=bt709:"
    "colorspace=bt709:range=tv")
_COLOUR_TAGS = ["-color_primaries", "bt709", "-color_trc", "bt709",
                "-colorspace", "bt709", "-color_range", "tv"]


def encode_mp4(png_dir: str, out_path: str, fps: float) -> bool:
    """Encode a frame_%04d.png sequence to an H.264 MP4 via ffmpeg."""
    if not np.isfinite(fps) or fps <= 0:
        raise ValueError(f"fps must be positive, got {fps!r}")
    _ensure_parent(out_path)
    cmd = ["ffmpeg", "-y", "-framerate", str(fps), "-i",
           os.path.join(png_dir, "frame_%04d.png"),
           "-vf", _EVEN_PAD + "," + _COLOUR_FILTER,
           "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18"]
    cmd += _COLOUR_TAGS + [out_path]
    return _run_ffmpeg(cmd, out_path)


# ---------------------------------------------------------- export formats
# Host-readable everywhere: AE / Blender / DaVinci Resolve / Fusion /
# Nuke all read PNG/JPEG/TIFF sequences and MP4/MOV/MKV video.
VIDEO_CONTAINERS = ("mp4", "mov", "mkv", "webm")
VIDEO_CODECS = {"h264": "libx264", "h265": "libx265",
                "prores": "prores_ks", "vp9": "libvpx-vp9"}
IMAGE_FORMATS = {"png": ".png", "jpeg": ".jpg", "tiff": ".tif"}


_IMAGE_EXTENSIONS = {"png": (".png",), "jpeg": (".jpg", ".jpeg"),
                     "tiff": (".tif", ".tiff")}


def save_image(path: str, arr, fmt: str = "png", quality: int = 95,
               depth: int = 8, png_compression: int = 3) -> str:
    """Save float [0,1] frame as PNG/JPEG/TIFF (16-bit TIFF).

    Atomic like save_png (temp file + os.replace): pass frames are
    written through here, and a failed/interrupted encode used to
    truncate the previous good frame in place. Only (H,W),
    (H,W,1) and (H,W,3) are supported -- anything else (RGBA,
    2-channel, 1-D...) is a clear ValueError naming the shape
    instead of a raw cv2 assertion or a silently dropped alpha.
    """
    import cv2
    fmt = str(fmt).lower()
    if fmt not in IMAGE_FORMATS:
        raise ValueError(f"image format must be one of {list(IMAGE_FORMATS)}")
    ext = os.path.splitext(str(path))[1].lower()
    if ext not in _IMAGE_EXTENSIONS[fmt]:
        # The atomic temp file carries the format's own suffix, so
        # without this check a PNG would happily land in "x.nope"
        # and hosts would refuse/misread it by name.
        raise OSError(
            f"Could not write image: {path} "
            f"({fmt} output needs a "
            f"{'/'.join(_IMAGE_EXTENSIONS[fmt])} extension)")
    a = np.asarray(arr)
    if a.ndim == 3 and a.shape[2] == 1:
        a = a[:, :, 0]
    if a.ndim not in (2, 3) or (a.ndim == 3 and a.shape[2] not in (3, 4)) \
            or 0 in a.shape:
        raise ValueError(
            f"save_image needs a (H, W), (H, W, 1), (H, W, 3) or "
            f"(H, W, 4) array, got shape {a.shape}")
    if a.ndim == 3 and a.shape[2] == 4 and fmt == "jpeg":
        raise ValueError("JPEG cannot carry alpha; use PNG/TIFF "
                         "for RGB+Alpha channels")
    if fmt == "tiff" or depth == 16:
        if fmt == "jpeg":
            raise ValueError("JPEG is 8-bit only; depth=16 needs "
                             "PNG or TIFF")
        f = np.nan_to_num(np.asarray(a, dtype=np.float64),
                          nan=0.0, posinf=1.0, neginf=0.0)
        u16 = (np.clip(f, 0, 1) * 65535.0 + 0.5).astype(np.uint16)
        if u16.ndim == 3:
            u16 = cv2.cvtColor(
                u16, cv2.COLOR_RGBA2BGRA if u16.shape[2] == 4
                else cv2.COLOR_RGB2BGR)
        params = ([cv2.IMWRITE_PNG_COMPRESSION,
                   max(0, min(9, int(png_compression)))]
                  if fmt == "png" else None)
        _atomic_write_image(path, u16, IMAGE_FORMATS[fmt], params)
        return path
    u8 = to_uint8(a)
    if u8.ndim == 3:
        u8 = cv2.cvtColor(
            u8, cv2.COLOR_RGBA2BGRA if u8.shape[2] == 4
            else cv2.COLOR_RGB2BGR)
    params = ([cv2.IMWRITE_JPEG_QUALITY,
               max(1, min(100, int(quality)))]
              if fmt == "jpeg" else
              [cv2.IMWRITE_PNG_COMPRESSION,
               max(0, min(9, int(png_compression)))])
    _atomic_write_image(path, u8, IMAGE_FORMATS[fmt], params)
    return path


_HW_ENCODERS = {
    "nvenc": {"h264": "h264_nvenc", "h265": "hevc_nvenc"},
    "qsv": {"h264": "h264_qsv", "h265": "hevc_qsv"},
    "videotoolbox": {"h264": "h264_videotoolbox",
                     "h265": "hevc_videotoolbox"},
    "vaapi": {"h264": "h264_vaapi", "h265": "hevc_vaapi"},
    "amf": {"h264": "h264_amf", "h265": "hevc_amf"},
}
_encoder_cache = None
_probe_cache = {}


def _ffmpeg_exe():
    try:
        from . import ffmpeg_tools
        return ffmpeg_tools.find_ffmpeg() or "ffmpeg"
    except Exception:
        return "ffmpeg"


def ffmpeg_encoders():
    global _encoder_cache
    exe = _ffmpeg_exe()
    if _encoder_cache is None or _encoder_cache[0] != exe:
        try:
            out = subprocess.run(
                [exe, "-hide_banner", "-encoders"],
                capture_output=True, text=True, timeout=20).stdout
        except Exception:
            out = ""
        _encoder_cache = (exe, out)
    return _encoder_cache[1]


def _vaapi_device():
    override = os.environ.get("AMVFX_VAAPI_DEVICE")
    if override:
        return override
    try:
        renders = sorted(f for f in os.listdir("/dev/dri")
                         if f.startswith("renderD"))
    except OSError:
        renders = []
    return "/dev/dri/" + renders[0] if renders \
        else "/dev/dri/renderD128"


def _hw_input_args(hw):
    """Global ffmpeg args a hardware encoder needs before -i."""
    if hw == "vaapi":
        return ["-vaapi_device", _vaapi_device()]
    if hw == "qsv":
        return ["-init_hw_device", "qsv=hw", "-filter_hw_device", "hw"]
    return []


def _hw_filter_suffix(hw):
    """Filter tail uploading frames to the hardware surface."""
    if hw == "vaapi":
        return ",format=nv12,hwupload"
    if hw == "qsv":
        return ",format=nv12,hwupload=extra_hw_frames=64"
    return ""


def _hw_pix_fmt(hw):
    # vaapi/qsv take hardware surfaces (no -pix_fmt); amf wants
    # nv12; nvenc/videotoolbox accept yuv420p system memory.
    return {"nvenc": "yuv420p", "videotoolbox": "yuv420p",
            "amf": "nv12"}.get(hw)


def _hw_quality_args(hw, crf):
    """Constant-quality args per hardware encoder. -crf is a
    libx264/libx265/libvpx option: passing it to a hardware
    encoder is at best ignored, at worst a hard ffmpeg error, so
    quality is mapped to each encoder's own control."""
    crf = int(crf)
    if hw == "nvenc":
        return ["-rc", "vbr", "-cq", str(crf), "-b:v", "0"]
    if hw == "qsv":
        return ["-global_quality", str(crf)]
    if hw == "vaapi":
        return ["-rc_mode", "CQP", "-qp", str(crf)]
    if hw == "amf":
        return ["-rc", "cqp", "-qp_i", str(crf), "-qp_p", str(crf),
                "-qp_b", str(crf)]
    if hw == "videotoolbox":
        # VideoToolbox -q:v is 0..100, higher is better; map the
        # CRF scale onto it (crf 18 -> q 64).
        return ["-q:v", str(max(1, min(100, 100 - 2 * crf)))]
    raise ValueError(f"no quality mapping for hardware encoder "
                     f"{hw!r}; refusing to guess ffmpeg flags")


def _hw_preset_args(hw, preset):
    """(args, note): x264 preset names mapped where the hardware
    encoder has an equivalent; named in the note where it has not,
    instead of passing an invalid -preset to ffmpeg."""
    if hw == "nvenc":
        mapped = {"ultrafast": "p1", "superfast": "p2",
                  "veryfast": "p3", "faster": "p4", "fast": "p4",
                  "medium": "p5", "slow": "p6", "slower": "p7",
                  "veryslow": "p7"}.get(preset, "p5")
        return ["-preset", mapped], ""
    if hw == "qsv":
        mapped = preset if preset in ("veryfast", "faster", "fast",
                                      "medium", "slow", "slower",
                                      "veryslow") else "veryfast"
        return ["-preset", mapped], ""
    if hw == "amf":
        mapped = {"ultrafast": "speed", "superfast": "speed",
                  "veryfast": "speed", "faster": "balanced",
                  "fast": "balanced", "medium": "balanced",
                  "slow": "quality", "slower": "quality",
                  "veryslow": "quality"}.get(preset, "balanced")
        return ["-quality", mapped], ""
    return [], (f"encode preset {preset!r} does not apply to the "
                f"{hw} hardware encoder; its default speed was used")


def _probe_hardware_encoder(hw, encoder):
    """(ok, detail): 1-frame test encode, cached per ffmpeg+encoder.

    ffmpeg listing an encoder proves nothing about the machine: a
    build with h264_nvenc compiled in but no NVIDIA GPU (or no
    VAAPI device, no QSV driver) failed only at real encode time,
    after generation, as a missing movie. The probe uses the same
    device/filter/pixel-format/quality shape as the real encode,
    so a pass means the combination we will actually run works."""
    exe = _ffmpeg_exe()
    key = (exe, encoder)
    if key in _probe_cache:
        return _probe_cache[key]
    cmd = [exe, "-hide_banner", "-loglevel", "error", "-y"]
    cmd += _hw_input_args(hw)
    cmd += ["-f", "lavfi", "-i", "color=black:s=64x64:r=1",
            "-frames:v", "1"]
    suffix = _hw_filter_suffix(hw)
    if suffix:
        cmd += ["-vf", suffix.lstrip(",")]
    cmd += ["-c:v", encoder]
    pix = _hw_pix_fmt(hw)
    if pix:
        cmd += ["-pix_fmt", pix]
    cmd += _hw_quality_args(hw, 18)
    cmd += ["-f", "null", "-"]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True,
                           timeout=30)
        ok = r.returncode == 0
        tail = [ln.strip() for ln in (r.stderr or "").splitlines()
                if ln.strip()]
        # The last line is often a generic muxer complaint; the
        # driver/device error earlier in the log is the useful one.
        named = [ln for ln in tail if any(
            w in ln.lower() for w in
            ("cannot", "error", "failed", "no such", "invalid",
             "not supported", "unable"))]
        detail = "" if ok else ((named[0] if named else tail[-1])[:200]
                                if tail else
                                f"ffmpeg exited {r.returncode}")
    except Exception as exc:
        ok, detail = False, str(exc)[:200]
    _probe_cache[key] = (ok, detail)
    return ok, detail


def _resolve_encoder(codec, preference):
    """(encoder_name, hw_kind_or_None, note).

    auto picks the first hardware encoder that passes the probe,
    else software with the fallback (and why) named; an explicit
    choice that is unlisted or fails the probe is a ValueError
    naming the encoder, never a silent swap or a missing movie."""
    if preference in (None, "software"):
        return VIDEO_CODECS[codec], None, ""
    if codec not in ("h264", "h265"):
        if preference == "auto":
            return VIDEO_CODECS[codec], None, (
                f"no hardware encoder for {codec}; used software "
                f"{VIDEO_CODECS[codec]}")
        raise ValueError(
            f"hardware encoding {preference!r} has no {codec} "
            f"encoder here -- {codec} encodes in software; choose "
            "Auto or Software")
    available = ffmpeg_encoders()
    order = list(_HW_ENCODERS) if preference == "auto" \
        else [preference]
    failures = []
    for hw in order:
        name = _HW_ENCODERS.get(hw, {}).get(codec)
        if not name:
            failures.append(f"{hw}: no {codec} encoder")
            continue
        if name not in available:
            failures.append(f"{name} not in this ffmpeg build")
            continue
        ok, detail = _probe_hardware_encoder(hw, name)
        if ok:
            return name, hw, f"hardware encoding via {name}"
        failures.append(f"{name} failed its test encode"
                        + (f" ({detail})" if detail else ""))
    if preference == "auto":
        return VIDEO_CODECS[codec], None, (
            "no usable hardware encoder ("
            + "; ".join(failures)
            + f"); used software {VIDEO_CODECS[codec]}")
    raise ValueError(
        f"hardware encoder for {preference!r}/{codec} is not "
        f"usable: {'; '.join(failures)} -- choose Auto (falls "
        "back to software with a note) or Software")


def hardware_encoder(codec, preference):
    """(encoder_name, note); see _resolve_encoder."""
    name, _hw, note = _resolve_encoder(codec, preference)
    return name, note


def encode_video(seq_dir: str, out_path: str, fps: float,
                 container: str = "mp4", codec: str = "h264",
                 crf: int = 18, seq_ext: str = ".png",
                 preset: str = "medium", options=None) -> bool:
    """Encode a frame_%04d sequence to MP4/MOV/MKV/WebM via ffmpeg.

    ProRes (MOV) is the editing-friendly intermediate AE/Resolve love;
    H.264/H.265 CRF controls quality/size; VP9 for WebM.
    """
    # Reject impossible pairs (ProRes in MP4, H.264 in WebM, VP9 in
    # MOV) here too, not just in the pipeline: direct callers used to
    # get a late ffmpeg failure for a combination that never works.
    from . import output_module
    container, codec = output_module.validate_video_combo(container, codec)
    if not np.isfinite(fps) or fps <= 0:
        raise ValueError(f"fps must be positive, got {fps!r}")
    _ensure_parent(out_path)
    # Context validation: channels/depth/hardware/profile options
    # that cannot apply to this codec fail here, before ffmpeg,
    # with the fix named -- not as a silently different movie.
    opts = output_module.validate_options(
        options, mode="video", codec=codec)
    encoder, hw, hw_note = _resolve_encoder(
        codec, opts["hardware_encoding"])
    notes = [hw_note] if hw_note else []
    if hw and opts["codec_profile"] in \
            output_module.CODEC_PROFILE_PIX_FMT:
        # auto picked hardware, but its 8-bit surface cannot carry
        # a 10/12-bit or 4:2:2/4:4:4 profile: fall back to
        # software (named), never silently encode 8-bit 4:2:0
        # under a high10/main10 label. Explicit hardware choices
        # are refused earlier in validate_options.
        notes.append(
            f"codec_profile={opts['codec_profile']!r} needs "
            f"{output_module.CODEC_PROFILE_PIX_FMT[opts['codec_profile']]}; "
            f"hardware encoder {encoder} takes 8-bit surfaces, so "
            f"software {VIDEO_CODECS[codec]} was used")
        encoder, hw = VIDEO_CODECS[codec], None
    global _last_encode_note, _last_encode_error

    def build(enc, hw_kind):
        """ffmpeg argv for one encoder choice."""
        cmd = ["ffmpeg", "-y"]
        if hw_kind:
            cmd += _hw_input_args(hw_kind)
        cmd += ["-framerate", str(fps)]
        if opts["starting_frame"]:
            cmd += ["-start_number", str(opts["starting_frame"])]
        cmd += ["-i", os.path.join(seq_dir, f"frame_%04d{seq_ext}"),
                "-c:v", enc]
        # Rate control and keyframe distance are independent: -g
        # used to ride in the rate list, so setting a keyframe
        # distance in CRF mode dropped -crf entirely (encoder
        # default quality) and VP9 lost its -b:v 0 constant-
        # quality marker.
        rate = []
        if opts["rate_control"] in ("cbr", "vbr") \
                and codec != "prores":
            target = f"{opts['bitrate_mbps']}M"
            rate = ["-b:v", target]
            if opts["rate_control"] == "cbr":
                rate += ["-minrate", target, "-maxrate", target,
                         "-bufsize", target]
            elif opts["max_bitrate_mbps"]:
                rate += ["-maxrate", f"{opts['max_bitrate_mbps']}M",
                         "-bufsize",
                         f"{opts['max_bitrate_mbps'] * 2}M"]
        gop = (["-g", str(opts["keyframe_distance"])]
               if opts["keyframe_distance"] else [])
        if codec == "prores":
            pix = "yuva444p10le" if opts["prores_profile"] >= 4 \
                else "yuv422p10le"
            cmd += ["-vf", _COLOUR_FILTER,
                    "-profile:v", str(opts["prores_profile"]),
                    "-pix_fmt", pix]
            cmd += gop
        elif codec == "vp9":
            # x264 preset names map to VP9 speed: faster preset =
            # higher cpu-used + realtime deadline.
            cpu_used = {"ultrafast": 8, "superfast": 6,
                        "veryfast": 5, "faster": 4, "fast": 3,
                        "medium": 2, "slow": 1, "slower": 0,
                        "veryslow": 0}.get(preset, 2)
            cmd += ["-vf", _COLOUR_FILTER, "-pix_fmt", "yuv420p"]
            cmd += rate if rate else ["-crf", str(crf), "-b:v", "0"]
            cmd += gop
            cmd += ["-deadline",
                    "realtime" if cpu_used >= 5 else "good",
                    "-cpu-used", str(cpu_used)]
        else:
            # h264/h265 yuv420p needs even dimensions (see
            # _EVEN_PAD); x265 also needs >=16px per side.
            pad = _EVEN_PAD
            if codec == "h265":
                pad = _X265_DEEP_PAD if opts["codec_profile"] in (
                    "main10", "main12") else _X265_PAD
            filt = pad + "," + _COLOUR_FILTER
            if hw_kind:
                filt += _hw_filter_suffix(hw_kind)
            cmd += ["-vf", filt]
            # Profile carries the pixel format with it: high10/
            # main10/main12/high422/high444 must encode the
            # matching depth/chroma, not 8-bit yuv420p under a
            # deep-profile label (see CODEC_PROFILE_PIX_FMT).
            pix = _hw_pix_fmt(hw_kind) if hw_kind else \
                output_module.CODEC_PROFILE_PIX_FMT.get(
                    opts["codec_profile"], "yuv420p")
            if pix:
                cmd += ["-pix_fmt", pix]
            if rate:
                cmd += rate
            elif hw_kind:
                cmd += _hw_quality_args(hw_kind, crf)
            else:
                cmd += ["-crf", str(crf)]
            cmd += gop
            if hw_kind:
                preset_args, preset_note = _hw_preset_args(
                    hw_kind, preset)
                cmd += preset_args
                if preset_note and preset_note not in notes:
                    notes.append(preset_note)
            else:
                cmd += ["-preset", preset]
            if opts["codec_profile"]:
                cmd += ["-profile:v", opts["codec_profile"]]
            if opts["codec_level"]:
                cmd += ["-level", opts["codec_level"]]
            if container in ("mp4", "mov"):
                cmd += ["-movflags", "+faststart"]
            if codec == "h265" and container in ("mp4", "mov"):
                # hvc1 tag: QuickTime/AE refuse untagged HEVC in
                # MP4/MOV.
                cmd += ["-tag:v", "hvc1"]
        # Tag the colour space we actually write (sRGB/BT.709
        # primaries, limited range yuv) instead of leaving hosts
        # to guess. The filter chain stamps the frames (that is
        # what lands in the file); these are the second belt.
        cmd += _COLOUR_TAGS
        cmd.append(out_path)
        return cmd

    if codec == "prores" and opts["keyframe_distance"] > 1:
        notes.append(
            "ProRes is intra-only (every frame is a keyframe); "
            f"keyframe_distance={opts['keyframe_distance']} "
            "cannot apply")
    _last_encode_note = "; ".join(notes)
    if _run_ffmpeg(build(encoder, hw), out_path):
        _last_encode_note = "; ".join(notes)
        return True
    failure = _last_encode_error
    if hw and opts["hardware_encoding"] == "auto":
        # Probe passed but the real encode failed (driver reset,
        # resolution the hardware rejects): auto means fall back,
        # with the fallback and the failure both named.
        notes.append(
            f"hardware encoder {encoder} failed the encode "
            f"({failure}); fell back to software "
            f"{VIDEO_CODECS[codec]}")
        _last_encode_note = "; ".join(notes)
        if _run_ffmpeg(build(VIDEO_CODECS[codec], None), out_path):
            _last_encode_note = "; ".join(notes)
            return True
        _last_encode_error = (
            f"hardware encoder {encoder} failed ({failure}) and "
            f"the software fallback also failed: "
            f"{_last_encode_error}")
        _last_encode_note = "; ".join(notes)
        return False
    if hw:
        _last_encode_error = (
            f"hardware encoder {encoder} "
            f"({opts['hardware_encoding']}) failed the encode: "
            f"{failure} -- choose Auto or Software, or check the "
            "GPU/driver")
    _last_encode_note = "; ".join(notes)
    return False
