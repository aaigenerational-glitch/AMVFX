"""Character plate export (John, 2026-12-20): turn a generated
passes job into a staging-ready character plate — alpha-isolated
RGBA sequence (straight alpha, decontaminated edge option) plus
the passes Character Stage needs, with plate.json provenance.
The plate folder is itself a valid AMVFX job folder shape
(source/alpha/depth/...), so Stage/Relight/AE import read it
without special cases."""
import json
import math
import os
import shutil

import numpy as np

from . import io_utils, relight
from .character_stage import _as_float_pixels
from .pass_tools import _inside, _prune_stale_frames

PLATE_PASSES = ("alpha", "depth", "normal", "basecolor",
                "roughness", "metallic", "specular", "ao")


def _validate_strength(strength):
    if isinstance(strength, (bool, np.bool_, str, bytes, bytearray,
                             memoryview)) or (
            isinstance(strength, np.ndarray) and strength.ndim > 0):
        raise ValueError("decontaminate strength must be a number")
    try:
        v = float(strength)
    except (TypeError, ValueError, OverflowError):
        raise ValueError(
            "decontaminate strength must be a finite number") from None
    if not math.isfinite(v) or not 0.0 <= v <= 1.0:
        raise ValueError(
            f"decontaminate strength {v:g} must be finite and "
            "within 0..1")
    return v


def decontaminate(rgb, alpha, strength=1.0):
    """Remove background colour spill from semi-transparent edge
    pixels: un-premultiply toward the solid interior colour
    estimate (rgb/alpha clamped), blended by strength."""
    strength = _validate_strength(strength)
    rgb = _as_float_pixels(rgb, "source")
    alpha = _as_float_pixels(alpha, "alpha")
    if alpha.ndim == 3 and alpha.shape[2] == 1:
        alpha = alpha[:, :, 0]
    if rgb.ndim != 3 or rgb.shape[2] != 3 or alpha.ndim != 2 \
            or rgb.shape[:2] != alpha.shape:
        raise ValueError(
            f"source shape {rgb.shape} and alpha shape "
            f"{alpha.shape} do not match; need HxWx3 source and "
            "HxW alpha of the same frame size")
    rgb = np.clip(rgb, 0.0, 1.0)
    a = np.clip(alpha, 0.0, 1.0)[..., None]
    safe = np.maximum(a, 0.05)
    straight = np.clip(rgb / safe, 0.0, 1.0)
    edge = (a > 0.02) & (a < 0.98)
    out = np.where(edge, rgb * (1 - strength) + straight * strength,
                   rgb)
    return np.clip(out, 0.0, 1.0).astype(np.float32)


def export_character_plate(job_dir, out_dir=None, decontaminate_edges=True,
                           premultiplied=False, progress=None):
    if not isinstance(job_dir, (str, os.PathLike)):
        raise ValueError(f"job_dir must be a path, got {job_dir!r}")
    if out_dir is not None and not isinstance(
            out_dir, (str, os.PathLike)):
        raise ValueError(f"out_dir must be a path, got {out_dir!r}")
    job_dir = os.path.abspath(os.fspath(job_dir))
    out_dir = os.path.abspath(os.fspath(out_dir)) if out_dir else \
        os.path.join(job_dir, "character_plate")
    # Originals are never overwritten: the plate writes source/,
    # plate/ and pass subfolders, so pointing it at the job folder
    # or inside any pass folder would destroy the job it reads.
    if os.path.realpath(out_dir) == os.path.realpath(job_dir):
        raise ValueError(
            "out_dir must not be the job folder itself; the plate "
            "goes in its own folder so originals are kept")
    for name in relight.PASS_NAMES:
        if _inside(out_dir, os.path.join(job_dir, name)):
            raise ValueError(
                f"out_dir {out_dir} is inside the job's {name} "
                "pass folder; refusing to overwrite original frames")
    count = relight.pass_frame_count(job_dir, "source")
    if not count:
        raise ValueError("no source frames - generate passes first")
    alpha_count = relight.pass_frame_count(job_dir, "alpha")
    if alpha_count == 0:
        raise ValueError(
            "character plate needs an alpha pass; generate with "
            "the alpha pass enabled first")
    if alpha_count < count:
        # read_pass_frame clamps to the last frame, so a short
        # alpha sequence would silently reuse it for the tail.
        raise ValueError(
            f"alpha pass has {alpha_count} frame(s) for {count} "
            f"source frame(s); missing alpha for frame indices "
            f"{list(range(alpha_count, count))}; nothing written")
    # Pre-scan every frame before writing anything: a corrupt/
    # missing frame or a source/alpha shape mismatch fails plainly
    # instead of leaving a partial plate plus manifests claiming
    # success.
    frames = []
    missing = []
    for i in range(count):
        source = relight.read_pass_frame(job_dir, "source", i)
        alpha = relight.read_pass_frame(job_dir, "alpha", i)
        if source is None or alpha is None:
            missing.append(i)
            frames.append(None)
            continue
        alpha2d = alpha[..., 0] if alpha.ndim == 3 else alpha
        if source.ndim != 3 or source.shape[2] != 3 \
                or alpha2d.ndim != 2 \
                or source.shape[:2] != alpha2d.shape:
            raise ValueError(
                f"frame {i}: source shape {source.shape} and "
                f"alpha shape {alpha.shape} do not match; need "
                "HxWx3 source and HxW alpha of the same frame size")
        frames.append((source, alpha2d))
    if missing:
        raise ValueError(
            f"{len(missing)} of {count} frame(s) have corrupt or "
            f"missing source/alpha (frame indices {missing}); "
            "nothing written")
    os.makedirs(os.path.join(out_dir, "plate"), exist_ok=True)
    os.makedirs(os.path.join(out_dir, "source"), exist_ok=True)
    for stale in ("plate.json", "manifest.json"):
        path = os.path.join(out_dir, stale)
        if os.path.isfile(path):
            os.remove(path)  # no stale success claim mid-run
    written_names = set()
    for i, (source, alpha) in enumerate(frames):
        rgb = source
        if decontaminate_edges:
            rgb = decontaminate(rgb, alpha)
        if premultiplied:
            rgb = rgb * np.clip(alpha, 0, 1)[..., None]
        rgba = np.dstack([rgb, np.clip(alpha, 0, 1)]).astype(np.float32)
        name = f"frame_{i:04d}.png"
        io_utils.save_png_rgba(os.path.join(out_dir, "plate", name),
                               rgba)
        io_utils.save_png(os.path.join(out_dir, "source", name), rgb)
        written_names.add(name)
        if progress:
            progress(f"Character plate frame {i + 1}/{count}",
                     (i + 1) / count)
    _prune_stale_frames(os.path.join(out_dir, "plate"), written_names)
    _prune_stale_frames(os.path.join(out_dir, "source"), written_names)
    written = len(frames)
    copied = []
    for name in PLATE_PASSES:
        files = relight._seq_files(job_dir, name)
        dest = os.path.join(out_dir, name)
        if not files:
            # A pass copied by an earlier run but absent now must
            # not linger as stale frames the manifest disowns.
            if os.path.isdir(dest):
                _prune_stale_frames(dest, set())
            continue
        os.makedirs(dest, exist_ok=True)
        copied_names = set()
        for fn in files:
            base = os.path.basename(fn)
            shutil.copy2(fn, os.path.join(dest, base))
            copied_names.add(base)
        _prune_stale_frames(dest, copied_names)
        copied.append(name)
    manifest = {
        "kind": "amvfx-character-plate",
        "source_job": job_dir,
        "frames": written,
        "fps": relight.job_fps(job_dir),
        "plate": "plate/frame_%04d.png (RGBA, "
                 + ("premultiplied" if premultiplied else "straight")
                 + " alpha)",
        "passes": copied,
        "decontaminated_edges": bool(decontaminate_edges),
        "premultiplied": bool(premultiplied),
    }
    with open(os.path.join(out_dir, "plate.json"), "w") as fh:
        json.dump(manifest, fh, indent=1)
    # Job-shaped manifest so Stage/Relight/AE import just work.
    with open(os.path.join(out_dir, "manifest.json"), "w") as fh:
        json.dump({"frames": written, "fps": manifest["fps"],
                   "passes": ["source"] + copied,
                   "character_plate": True}, fh, indent=1)
    return {**manifest, "out_dir": out_dir,
            "first_frame": os.path.join(out_dir, "plate",
                                        "frame_0000.png")}
