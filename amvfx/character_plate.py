"""Character plate export (John, 2026-12-20): turn a generated
passes job into a staging-ready character plate — alpha-isolated
RGBA sequence (straight alpha, decontaminated edge option) plus
the passes Character Stage needs, with plate.json provenance.
The plate folder is itself a valid AMVFX job folder shape
(source/alpha/depth/...), so Stage/Relight/AE import read it
without special cases."""
import json
import os
import shutil

import numpy as np

from . import io_utils, relight

PLATE_PASSES = ("alpha", "depth", "normal", "basecolor",
                "roughness", "metallic", "specular", "ao")


def decontaminate(rgb, alpha, strength=1.0):
    """Remove background colour spill from semi-transparent edge
    pixels: un-premultiply toward the solid interior colour
    estimate (rgb/alpha clamped), blended by strength."""
    a = np.clip(alpha, 0.0, 1.0)[..., None]
    safe = np.maximum(a, 0.05)
    straight = np.clip(rgb / safe, 0.0, 1.0)
    edge = (a > 0.02) & (a < 0.98)
    out = np.where(edge, rgb * (1 - strength) + straight * strength,
                   rgb)
    return np.clip(out, 0.0, 1.0).astype(np.float32)


def export_character_plate(job_dir, out_dir=None, decontaminate_edges=True,
                           premultiplied=False, progress=None):
    job_dir = os.path.abspath(job_dir)
    out_dir = os.path.abspath(out_dir or os.path.join(
        job_dir, "character_plate"))
    count = relight.pass_frame_count(job_dir, "source")
    if not count:
        raise ValueError("no source frames - generate passes first")
    if relight.pass_frame_count(job_dir, "alpha") == 0:
        raise ValueError(
            "character plate needs an alpha pass; generate with "
            "the alpha pass enabled first")
    os.makedirs(os.path.join(out_dir, "plate"), exist_ok=True)
    os.makedirs(os.path.join(out_dir, "source"), exist_ok=True)
    written = 0
    for i in range(count):
        source = relight.read_pass_frame(job_dir, "source", i)
        alpha = relight.read_pass_frame(job_dir, "alpha", i)
        if source is None or alpha is None:
            continue
        if alpha.ndim == 3:
            alpha = alpha[..., 0]
        rgb = source
        if decontaminate_edges:
            rgb = decontaminate(rgb, alpha)
        if premultiplied:
            rgb = rgb * np.clip(alpha, 0, 1)[..., None]
        rgba = np.dstack([rgb, np.clip(alpha, 0, 1)]).astype(np.float32)
        io_utils.save_png_rgba(
            os.path.join(out_dir, "plate", f"frame_{i:04d}.png"), rgba)
        io_utils.save_png(
            os.path.join(out_dir, "source", f"frame_{i:04d}.png"), rgb)
        written += 1
        if progress:
            progress(f"Character plate frame {i + 1}/{count}",
                     (i + 1) / count)
    copied = []
    for name in PLATE_PASSES:
        files = relight._seq_files(job_dir, name)
        if not files:
            continue
        dest = os.path.join(out_dir, name)
        os.makedirs(dest, exist_ok=True)
        for fn in files:
            shutil.copy2(fn, os.path.join(dest, os.path.basename(fn)))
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
