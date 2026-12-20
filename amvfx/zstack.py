"""Z-Stack: depth-sliced layered export (clean-room, 2026-12-20).

Slices a job's source plate into N depth bands using its depth
(+ alpha) pass and writes one RGBA PNG sequence per band plus a
zstack.json manifest (band depth ranges, suggested Z positions,
fps). AE/Blender then stack the bands as 3D layers/planes so a
camera move parallaxes and lights can sit between layers -- the
"Z-Stack layered depth" workflow from the Volumetric Relight
reference, built from AMVFX's own passes. Blender's existing
depth-layer stage is the in-Blender equivalent; this export is
the portable/AE route and the two share band semantics
(band 0 = nearest, soft edges, alpha multiplies the mask).

Bands use soft (feathered) depth edges so layers composite back
to the plate without hard seams; overlapping feathers sum to ~1.
"""
import json
import os

import numpy as np

from . import io_utils, relight


def band_masks(depth, layers, feather=0.08):
    """Soft depth-band masks, band 0 nearest. Returns list of
    float32 (H,W) in [0,1]; masks sum to ~1 per pixel."""
    layers = int(layers)
    if not 2 <= layers <= 24:
        raise ValueError(f"zstack layers must be 2..24, got {layers}")
    depth = np.clip(np.asarray(depth, np.float32), 0.0, 1.0)
    feather = float(np.clip(feather, 0.0, 0.5))
    masks = []
    for i in range(layers):
        # Band i covers depth [1-(i+1)/N, 1-i/N] (1 = near).
        hi = 1.0 - i / layers
        lo = 1.0 - (i + 1) / layers
        if feather <= 0:
            mask = ((depth >= lo) & (depth <= hi if i == 0
                                     else depth < hi)).astype(np.float32)
        else:
            f = feather / layers
            rise = relight._smoothstep(lo - f, lo + f, depth) \
                if i < layers - 1 else np.ones_like(depth)
            fall = relight._smoothstep(hi + f, hi - f, depth) \
                if i > 0 else np.ones_like(depth)
            mask = np.clip(rise * fall, 0, 1)
        masks.append(mask.astype(np.float32))
    total = np.sum(masks, axis=0)
    total[total <= 0] = 1.0
    return [m / total for m in masks]


def zstack_job(job_dir, out_dir=None, layers=6, feather=0.08,
               z_spacing=120.0, progress=None):
    """Export depth-sliced RGBA sequences + zstack.json.

    Writes <out>/zstack/layer_00/frame_0000.png ... (00 nearest)
    and <out>/zstack/zstack.json. Returns the manifest dict."""
    layers = int(layers)
    if not 2 <= layers <= 24:
        raise ValueError(f"zstack layers must be 2..24, got {layers}")
    count = relight.pass_frame_count(job_dir, "source")
    if not count:
        raise RuntimeError(
            f"no readable source pass in {job_dir} - generate "
            "passes first")
    if not relight.pass_frame_count(job_dir, "depth"):
        raise RuntimeError(
            f"no depth pass in {job_dir} - Z-Stack slices by "
            "depth; generate passes with depth enabled first")
    out_root = os.path.join(out_dir or job_dir, "zstack")
    fps = relight.job_fps(job_dir)
    bands = []
    for i in range(layers):
        os.makedirs(os.path.join(out_root, f"layer_{i:02d}"),
                    exist_ok=True)
        bands.append({
            "index": i, "folder": f"layer_{i:02d}",
            "depth_hi": round(1.0 - i / layers, 4),
            "depth_lo": round(1.0 - (i + 1) / layers, 4),
            # AE z: into the screen positive, nearest at 0.
            "ae_z": round(i * float(z_spacing), 1),
            "blender_z": round(-i * float(z_spacing) / 100.0, 3),
        })
    written = 0
    for frame in range(count):
        source = relight.read_pass_frame(job_dir, "source", frame)
        depth = relight.read_pass_frame(job_dir, "depth", frame)
        if source is None or depth is None:
            raise RuntimeError(
                f"frame {frame} source/depth unreadable in "
                f"{job_dir}; repair the job first")
        depth = relight.internal_depth_frame(job_dir, depth)
        src = relight._as_rgb(source, None)
        dep = relight._as_gray(depth, src.shape[:2], "depth")
        alpha = relight.read_pass_frame(job_dir, "alpha", frame)
        alpha = (relight._as_gray(alpha, src.shape[:2], "alpha")
                 if alpha is not None else None)
        for i, mask in enumerate(band_masks(dep, layers, feather)):
            a = mask if alpha is None else mask * alpha
            rgba = np.dstack([src, a]).astype(np.float32)
            io_utils.save_png_rgba(os.path.join(
                out_root, f"layer_{i:02d}", f"frame_{frame:04d}.png"),
                rgba)
        written += 1
        if progress:
            progress(written, count)
    manifest = {
        "kind": "amvfx-zstack", "layers": layers,
        "feather": float(feather), "frames": written, "fps": fps,
        "z_spacing": float(z_spacing), "bands": bands,
        "note": "layer_00 nearest; stack as 3D layers at ae_z "
                "(AE) / blender_z (Blender), camera moves "
                "parallax; soft band edges recomposite to plate",
    }
    with open(os.path.join(out_root, "zstack.json"), "w",
              encoding="utf-8") as f:
        json.dump(manifest, f, indent=1)
    return manifest
