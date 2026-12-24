"""Poisson clean plate + background depth (Phase 5, John
2026-12-24 reel direction): remove the character from a job
frame and fill where it stood by solving the Poisson equation
over the alpha hole (gradient-domain / harmonic inpainting,
textbook formulation implemented clean-room in NumPy — no
copied code, no bundled inpainting model weights).

The fill matches the surrounding background's boundary values
and continues its gradients smoothly; it is *inpainting*, not
recovery of hidden detail, and the export says so.  Background
depth is the job depth pass with the same hole inpainted, so
wide shots can relight/stage the room behind the character
instead of a flat card.  Hero-frame mode solves one frame and
applies that plate across the range (static / slow-pan anime
backgrounds); per-frame mode solves every frame at named cost.
"""
import json
import math
import os

import numpy as np

from . import io_utils, relight
from .pass_tools import _inside, _prune_stale_frames

LIMITATION_HERO = (
    "hero-frame plate applied across the range: correct for "
    "static or slow-pan backgrounds; a moving camera or animated "
    "background needs per-frame mode (flicker possible) or a "
    "tracked offset (not built yet)")
LIMITATION_FILL = (
    "filled background (Poisson inpainting), not recovered "
    "detail — check edges on wide moves; large holes fill "
    "smoothly and will not invent windows/furniture lines")


def dilate_mask(mask, px):
    """Binary dilation by ``px`` 3x3 steps (mask growth so the
    alpha fringe / spill ring is inside the hole, not kept)."""
    px = int(px)
    if px < 0 or px > 64:
        raise ValueError(f"dilate_px {px} must be within 0..64")
    out = np.asarray(mask, dtype=bool).copy()
    for _ in range(px):
        p = np.pad(out, 1, mode="edge")
        out = (p[1:-1, 1:-1] | p[:-2, 1:-1] | p[2:, 1:-1]
               | p[1:-1, :-2] | p[1:-1, 2:]
               | p[:-2, :-2] | p[:-2, 2:] | p[2:, :-2] | p[2:, 2:])
    return out


def _neighbours(u):
    """Sum of 4-neighbours with Neumann (edge-replicate) border."""
    p = np.pad(u, ((1, 1), (1, 1)) + ((0, 0),) * (u.ndim - 2),
               mode="edge")
    return (p[:-2, 1:-1] + p[2:, 1:-1]
            + p[1:-1, :-2] + p[1:-1, 2:])


def _pyramid_init(image, hole):
    """Coarse-to-fine initial guess: known-weighted averages at
    half resolution repeatedly, prolongated back up.  Purely a
    solver accelerator — the CG solve below decides the result."""
    levels = [(image, hole)]
    img, m = image, hole
    while min(img.shape[:2]) > 24 and m.any() and (~m).any():
        h, w = img.shape[:2]
        h2, w2 = h // 2, w // 2
        if h2 < 4 or w2 < 4:
            break
        crop = img[:h2 * 2, :w2 * 2]
        cm = m[:h2 * 2, :w2 * 2]
        known = (~cm).astype(np.float64)
        blocks = crop.reshape(h2, 2, w2, 2, -1)
        kblocks = known.reshape(h2, 2, w2, 2)
        wsum = kblocks.sum(axis=(1, 3))
        vsum = (blocks * kblocks[:, :, :, :, None]).sum(axis=(1, 3))
        img = np.where(wsum[..., None] > 0,
                       vsum / np.maximum(wsum[..., None], 1e-9), 0.0)
        m = wsum == 0
        levels.append((img, m))
    # Coarsest: hole = mean of known.
    img, m = levels[-1]
    if m.any() and (~m).any():
        mean = img[~m].mean(axis=0)
        img = np.where(m[..., None], mean, img)
    # Prolongate back up, keeping known pixels exact.
    for fine_img, fine_mask in reversed(levels[:-1]):
        up = np.repeat(np.repeat(img, 2, axis=0), 2, axis=1)
        up = up[:fine_img.shape[0], :fine_img.shape[1]]
        if up.shape[:2] != fine_img.shape[:2]:
            up = np.pad(up, ((0, fine_img.shape[0] - up.shape[0]),
                             (0, fine_img.shape[1] - up.shape[1]),
                             (0, 0)), mode="edge")
        img = np.where(fine_mask[..., None], up, fine_img)
    return img


def poisson_inpaint(image, hole, iterations=2000, tolerance=1e-5):
    """Harmonic (zero-guidance Poisson) inpainting: solve
    Laplace(u)=0 inside ``hole`` with u fixed to the image on
    the hole boundary, by matrix-free preconditioned conjugate
    gradient over hole pixels (all channels at once).

    Returns (filled, info).  Raises ValueError with a named
    fallback when there is no known background to continue."""
    img = np.asarray(image, dtype=np.float64)
    squeeze = img.ndim == 2
    if squeeze:
        img = img[..., None]
    if img.ndim != 3:
        raise ValueError(f"image shape {img.shape}; need HxW or "
                         "HxWxC")
    hole = np.asarray(hole, dtype=bool)
    if hole.shape != img.shape[:2]:
        raise ValueError(f"hole shape {hole.shape} does not match "
                         f"image {img.shape[:2]}")
    if not np.isfinite(img).all():
        raise ValueError("image contains non-finite values")
    iterations = int(iterations)
    if iterations < 1 or iterations > 100000:
        raise ValueError("iterations must be within 1..100000")
    tolerance = float(tolerance)
    if not math.isfinite(tolerance) or not 0 < tolerance < 1:
        raise ValueError("tolerance must be within (0, 1)")
    info = {"hole_fraction": float(hole.mean()) if hole.size else 0.0,
            "iterations_run": 0, "residual": 0.0, "converged": True,
            "fallback": None}
    if not hole.any():
        out = img.copy()
        return (out[..., 0] if squeeze else out), info
    if hole.all():
        raise ValueError(
            "alpha covers the whole frame — no known background "
            "pixels to continue; fallback: use a wider shot, a "
            "lower alpha threshold, or a plate from another frame")
    u = _pyramid_init(img, hole)
    m = hole[..., None]
    # b: boundary contribution (known neighbours); A: 4u - sum of
    # hole neighbours (Neumann border via edge replicate in
    # _neighbours on the masked field handles image edges).
    known = np.where(m, 0.0, img)
    b = np.where(m, _neighbours(known), 0.0)
    # Diagonal: 4 minus Neumann self-terms at image borders.
    diag = np.full(hole.shape, 4.0)
    diag[0, :] -= 1; diag[-1, :] -= 1
    diag[:, 0] -= 1; diag[:, -1] -= 1
    diag = np.maximum(diag, 1.0)[..., None]

    def apply_a(x):
        return np.where(m, diag * x - _neighbours(np.where(m, x, 0.0)),
                        0.0)

    x = np.where(m, u, 0.0)
    r = b - apply_a(x)
    z = r / diag
    p = z.copy()
    rz = float((r * z).sum())
    bnorm = math.sqrt(float((b * b).sum())) or 1.0
    residual = math.sqrt(float((r * r).sum())) / bnorm
    run = 0
    for run in range(1, iterations + 1):
        if residual <= tolerance:
            break
        ap = apply_a(p)
        pap = float((p * ap).sum())
        if pap <= 0:
            break
        alpha_cg = rz / pap
        x = x + alpha_cg * p
        r = r - alpha_cg * ap
        residual = math.sqrt(float((r * r).sum())) / bnorm
        z = r / diag
        rz_new = float((r * z).sum())
        p = z + (rz_new / rz if rz else 0.0) * p
        rz = rz_new
    info.update(iterations_run=run, residual=float(residual),
                converged=bool(residual <= tolerance))
    if not info["converged"]:
        info["fallback"] = (
            f"iteration cap reached (residual {residual:.2g} > "
            f"tolerance {tolerance:g}) — fill is approximate; "
            "raise iterations for a tighter solve")
    out = np.where(m, x, img)
    return (out[..., 0] if squeeze else out), info


def clean_plate_frame(source, alpha, alpha_threshold=0.05,
                      dilate_px=2, feather=True, iterations=2000,
                      tolerance=1e-5):
    """One frame: hole = alpha above threshold, dilated; Poisson
    fill; optional feather blend across the semi-transparent
    fringe so no character-coloured halo ring survives."""
    src = np.asarray(source, dtype=np.float64)
    a = np.asarray(alpha, dtype=np.float64)
    if a.ndim == 3:
        a = a[..., 0]
    if src.ndim != 3 or src.shape[2] != 3 or a.shape != src.shape[:2]:
        raise ValueError(
            f"source shape {src.shape} and alpha shape {a.shape} "
            "do not match; need HxWx3 source and HxW alpha")
    thr = float(alpha_threshold)
    if not math.isfinite(thr) or not 0.0 < thr < 1.0:
        raise ValueError("alpha_threshold must be within (0, 1)")
    hole = dilate_mask(np.clip(a, 0, 1) > thr, dilate_px)
    # Feather: solve over a slightly larger hole so the fill is
    # defined under the semi-transparent fringe too; fringe
    # pixels then blend toward it in proportion to alpha instead
    # of keeping character-coloured spill (halo ring).
    solve_hole = dilate_mask(hole, 3) if feather else hole
    filled, info = poisson_inpaint(
        np.clip(src, 0, 1), solve_hole, iterations=iterations,
        tolerance=tolerance)
    out = filled
    if feather:
        w = np.clip(np.clip(a, 0, 1) / thr, 0.0, 1.0)[..., None]
        w = np.where(hole[..., None], 1.0, w)
        out = filled * w + np.clip(src, 0, 1) * (1.0 - w)
        out = np.where(hole[..., None], filled, out)
    return np.clip(out, 0, 1).astype(np.float32), hole, info


def background_depth(depth, alpha, alpha_threshold=0.05,
                     dilate_px=2, iterations=2000, tolerance=1e-5):
    """Job depth with the character hole inpainted — the room
    behind the character, in the job's own depth convention."""
    d = np.asarray(depth, dtype=np.float64)
    if d.ndim == 3:
        d = d[..., 0]
    a = np.asarray(alpha, dtype=np.float64)
    if a.ndim == 3:
        a = a[..., 0]
    if d.shape != a.shape:
        raise ValueError(f"depth shape {d.shape} and alpha shape "
                         f"{a.shape} do not match")
    hole = dilate_mask(np.clip(a, 0, 1) > float(alpha_threshold),
                       dilate_px)
    filled, info = poisson_inpaint(np.clip(d, 0, 1), hole,
                                   iterations=iterations,
                                   tolerance=tolerance)
    return np.clip(filled, 0, 1).astype(np.float32), info


def _hex_rgb(value):
    text = str(value or "#ffffff").lstrip("#")
    if len(text) != 6:
        raise ValueError(f"colour {value!r} must be #rrggbb")
    return np.array([int(text[i:i + 2], 16) / 255.0
                     for i in (0, 2, 4)], dtype=np.float64)


def relight_background(plate, bg_depth, azimuth=315.0,
                       elevation=45.0, color="#ffd9a8", amount=0.6,
                       depth_strength=2.0):
    """Shade a clean plate by its background depth so the rig
    light sits in the scene: normals from the depth gradient,
    diffuse from the same azimuth/elevation convention as the
    relight rig (0 front, 90 right, 270 left; depth 1 = near).
    ``amount`` 0 returns the plate unchanged."""
    img = np.asarray(plate, dtype=np.float64)
    d = np.asarray(bg_depth, dtype=np.float64)
    if d.ndim == 3:
        d = d[..., 0]
    if img.ndim != 3 or img.shape[2] != 3 or d.shape != img.shape[:2]:
        raise ValueError("plate must be HxWx3 and bg_depth HxW "
                         "of the same frame size")
    amount = float(amount)
    if not math.isfinite(amount) or not 0.0 <= amount <= 2.0:
        raise ValueError("bg light amount must be within 0..2")
    if amount == 0.0:
        return np.clip(img, 0, 1).astype(np.float32)
    gy, gx = np.gradient(np.clip(d, 0, 1))
    # Per-pixel depth gradients are tiny; scale by resolution so
    # depth_strength means the same at 720p and 4K.
    s = float(depth_strength) * max(d.shape) / 10.0
    # Height = depth (near is high); image y grows downward,
    # world y up, hence +gy in the normal's y component.
    n = np.dstack([-gx * s, gy * s, np.ones_like(d)])
    n /= np.maximum(np.linalg.norm(n, axis=2, keepdims=True), 1e-9)
    az, el = math.radians(float(azimuth)), math.radians(float(elevation))
    light = np.array([math.sin(az) * math.cos(el), math.sin(el),
                      math.cos(az) * math.cos(el)])
    diffuse = np.clip((n * light).sum(axis=2), 0.0, 1.0)
    # Neutral on a flat wall facing camera (diffuse == light z):
    # the plate keeps its exposure, only depth modelling changes.
    tint = _hex_rgb(color)
    tint = tint / max(tint.mean(), 1e-9)
    # Colour cast rides the modelling deviation only, so a flat
    # wall stays exactly the plate (exposure and colour).
    shade = 1.0 + amount * (diffuse - max(light[2], 0.0))[..., None] \
        * tint
    out = img * shade
    return np.clip(out, 0, 1).astype(np.float32)


def export_clean_plate(job_dir, out_dir=None, mode="hero",
                       hero_frame=0, alpha_threshold=0.05,
                       dilate_px=2, feather=True, iterations=2000,
                       tolerance=1e-5, bg_light_amount=0.0,
                       bg_azimuth=315.0, bg_elevation=45.0,
                       bg_color="#ffd9a8", progress=None):
    """Export clean plate (+ background depth, + optionally a
    background-lit plate) sequences from a generated job."""
    if mode not in ("hero", "per-frame"):
        raise ValueError(f"mode {mode!r} must be 'hero' or "
                         "'per-frame'")
    if not isinstance(job_dir, (str, os.PathLike)):
        raise ValueError(f"job_dir must be a path, got {job_dir!r}")
    job_dir = os.path.abspath(os.fspath(job_dir))
    out_dir = os.path.abspath(os.fspath(out_dir)) if out_dir else \
        os.path.join(job_dir, "clean_plate_export")
    if os.path.realpath(out_dir) == os.path.realpath(job_dir):
        raise ValueError("out_dir must not be the job folder itself")
    for name in relight.PASS_NAMES:
        if _inside(out_dir, os.path.join(job_dir, name)):
            raise ValueError(
                f"out_dir {out_dir} is inside the job's {name} "
                "pass folder; refusing to overwrite originals")
    count = relight.pass_frame_count(job_dir, "source")
    if not count:
        raise ValueError("no source frames - generate passes first")
    if relight.pass_frame_count(job_dir, "alpha") < count:
        raise ValueError(
            "clean plate needs an alpha pass for every source "
            "frame; generate with the alpha pass enabled first")
    hero = int(hero_frame)
    if not 0 <= hero < count:
        raise ValueError(f"hero_frame {hero} outside 0..{count - 1}")
    has_depth = relight.pass_frame_count(job_dir, "depth") >= count
    warnings = [LIMITATION_FILL]
    if mode == "hero":
        warnings.append(LIMITATION_HERO)
    else:
        warnings.append(
            "per-frame mode solves every frame: cost scales with "
            "frame count and fills can flicker between frames")
    if not has_depth:
        warnings.append(
            "no depth pass for every frame — background depth "
            "skipped (plate only); generate depth for wide-shot "
            "background relight")
    frames_to_solve = [hero] if mode == "hero" else list(range(count))
    solved = {}
    infos = []
    for i in frames_to_solve:
        source = relight.read_pass_frame(job_dir, "source", i)
        alpha = relight.read_pass_frame(job_dir, "alpha", i)
        if source is None or alpha is None:
            raise ValueError(
                f"frame {i} source/alpha corrupt or missing; "
                "nothing written")
        plate, hole, info = clean_plate_frame(
            source, alpha, alpha_threshold=alpha_threshold,
            dilate_px=dilate_px, feather=feather,
            iterations=iterations, tolerance=tolerance)
        bgd, dinfo = (None, None)
        if has_depth:
            depth = relight.read_pass_frame(job_dir, "depth", i)
            if depth is None:
                raise ValueError(f"frame {i} depth corrupt or "
                                 "missing; nothing written")
            bgd, dinfo = background_depth(
                depth, alpha, alpha_threshold=alpha_threshold,
                dilate_px=dilate_px, iterations=iterations,
                tolerance=tolerance)
        solved[i] = (plate, bgd)
        infos.append({"frame": i, **info,
                      "depth_residual": (dinfo or {}).get("residual")})
        if progress:
            progress(f"Clean plate frame {i + 1}/{count}",
                     (len(infos)) / len(frames_to_solve))
    hole_fraction = max(i["hole_fraction"] for i in infos)
    if hole_fraction > 0.35:
        warnings.append(
            f"character hole covers {hole_fraction:.0%} of the "
            "frame — large-hole fill is smooth and may not match "
            "detailed backgrounds; check the wipe before staging")
    for i in infos:
        if i["fallback"]:
            warnings.append(f"frame {i['frame']}: {i['fallback']}")
    os.makedirs(os.path.join(out_dir, "clean_plate"), exist_ok=True)
    if has_depth:
        os.makedirs(os.path.join(out_dir, "bg_depth"), exist_ok=True)
    lit = bool(bg_light_amount) and has_depth
    if bg_light_amount and not has_depth:
        warnings.append("background light requested but no depth "
                        "pass — lit plate skipped")
    if lit:
        os.makedirs(os.path.join(out_dir, "clean_plate_lit"),
                    exist_ok=True)
    written = {"clean_plate": set(), "bg_depth": set(),
               "clean_plate_lit": set()}
    for i in range(count):
        plate, bgd = solved[hero if mode == "hero" else i]
        name = f"frame_{i:04d}.png"
        io_utils.save_png(os.path.join(out_dir, "clean_plate", name),
                          plate)
        written["clean_plate"].add(name)
        if bgd is not None:
            io_utils.save_png(os.path.join(out_dir, "bg_depth", name),
                              np.dstack([bgd] * 3))
            written["bg_depth"].add(name)
            if lit:
                io_utils.save_png(
                    os.path.join(out_dir, "clean_plate_lit", name),
                    relight_background(
                        plate, bgd, azimuth=bg_azimuth,
                        elevation=bg_elevation, color=bg_color,
                        amount=bg_light_amount))
                written["clean_plate_lit"].add(name)
    for folder, names in written.items():
        path = os.path.join(out_dir, folder)
        if os.path.isdir(path):
            _prune_stale_frames(path, names)
    manifest = {
        "kind": "amvfx-clean-plate",
        "method": "poisson-harmonic-inpaint (gradient-domain, "
                  "clean-room NumPy CG solve; no model weights)",
        "source_job": job_dir,
        "mode": mode,
        "hero_frame": hero if mode == "hero" else None,
        "frames": count,
        "fps": relight.job_fps(job_dir),
        "alpha_threshold": float(alpha_threshold),
        "dilate_px": int(dilate_px),
        "feather": bool(feather),
        "iterations": int(iterations),
        "tolerance": float(tolerance),
        "hole_fraction": hole_fraction,
        "solver": infos,
        "bg_depth": has_depth,
        "bg_light": ({"amount": float(bg_light_amount),
                      "azimuth": float(bg_azimuth),
                      "elevation": float(bg_elevation),
                      "color": bg_color} if lit else None),
        "warnings": warnings,
        "plate": "clean_plate/frame_%04d.png",
        "before_frame": (relight._seq_files(job_dir, "source")[hero]
                         if relight._seq_files(job_dir, "source")
                         else None),
    }
    with open(os.path.join(out_dir, "clean_plate.json"), "w") as fh:
        json.dump(manifest, fh, indent=1)
    return {**manifest, "out_dir": out_dir,
            "first_frame": os.path.join(
                out_dir, "clean_plate", "frame_0000.png")}
