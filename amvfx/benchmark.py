"""Benchmark harness: a fixed synthetic clip through the lite stages.

Research queue #2 (docs/RESEARCH_2026-12-19.md): competitor speed
claims are marketing until measured on a known clip with the
settings that actually ran. This harness generates one deterministic
clip (a subject moving on a green screen, anime-style held frames
mixed with moving frames) in a temp folder, runs the lite pipeline
stages that are available WITHOUT downloading anything, and reports
per-stage seconds/fps, the effective settings, the ONNX provider and
precision (requested and per-stage actual) and the held-frame count
as markdown + JSON. FP16 is recorded, never claimed as a speedup:
run the benchmark with and without it on the same machine to see
whether it helps that card/graph.

Honesty rules, enforced here rather than in the label copy:

- A model stage runs for real only when its weights are already in
  the local cache (models_library.model_state says installed) AND
  the backend loads them with local_files_only=True. The benchmark
  never downloads: a missing model can never turn a benchmark run
  into a multi-hundred-MB fetch.
- When a model is absent (or fails to load from cache), the stage
  falls back to a derived/no-model stand-in (chroma key for alpha,
  luminance-derived depth) and the whole report is labelled
  "uncalibrated/no model" -- those fps numbers describe the derived
  math, not BiRefNet / Depth Anything, and must not be quoted as
  model speed.
- Held frames reuse the previous frame's pass exactly as the
  pipeline does (speed.is_held at the profile's hold threshold), and
  every stage names how many frames it skipped, so a hold-heavy
  clip cannot silently inflate fps.
"""
import os
import platform
import tempfile
import time

# Pose durations for the synthetic clip: each pose is held this many
# frames before the subject moves, repeating. 12 frames therefore
# hold 7 (poses at frames 0,3,5,8,10) -- anime on 2s/3s.
_POSE_DURATIONS = (3, 2, 3, 2, 2)

DEPTH_REPO = "onnx-community/depth-anything-v2-small"
ALPHA_REPO_512 = "onnx-community/BiRefNet_512x512-ONNX"
ALPHA_REPO_1024 = "onnx-community/BiRefNet-ONNX"


def pose_index(frame_index):
    """Which distinct pose frame ``frame_index`` shows (holds share)."""
    pose = 0
    remaining = int(frame_index)
    while remaining >= _POSE_DURATIONS[pose % len(_POSE_DURATIONS)]:
        remaining -= _POSE_DURATIONS[pose % len(_POSE_DURATIONS)]
        pose += 1
    return pose


def synthetic_frame(pose, width=320, height=180):
    """One deterministic frame: a subject on a green screen.

    The background is a static green gradient (so the chroma-key
    stand-in has a real screen to key, and held frames are pixel
    exact); the subject (body + head + arm) steps right and bobs
    with each new pose, far enough that speed.is_held never calls a
    moving frame held at any profile threshold.
    """
    import numpy as np
    w, h = int(width), int(height)
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    frame = np.empty((h, w, 3), np.float32)
    frame[..., 0] = 0.05 + 0.05 * (xx / max(1, w - 1))
    frame[..., 1] = 0.72 - 0.18 * (yy / max(1, h - 1))
    frame[..., 2] = 0.08
    # Floor stripe (static, darker green) for a depth cue.
    frame[int(h * 0.82):, :, 1] *= 0.55
    cx = w * (0.22 + 0.09 * (pose % 7))
    bob = (pose % 3) * max(2.0, h * 0.02)
    body_w, body_h = w * 0.16, h * 0.52
    x0, x1 = cx - body_w / 2, cx + body_w / 2
    y1 = h * 0.88 - bob
    y0 = y1 - body_h
    body = (xx >= x0) & (xx < x1) & (yy >= y0) & (yy < y1)
    frame[body] = (0.78, 0.22, 0.30)          # red jacket
    head_r = h * 0.11
    head = ((xx - cx) ** 2 + (yy - (y0 - head_r * 0.8)) ** 2
            <= head_r ** 2)
    frame[head] = (0.96, 0.80, 0.62)          # skin
    hair = head & (yy < y0 - head_r * 0.9)
    frame[hair] = (0.16, 0.10, 0.28)          # hair
    arm = ((xx >= x1) & (xx < x1 + w * 0.10)
           & (yy >= y0 + body_h * (0.15 + 0.12 * (pose % 4)))
           & (yy < y0 + body_h * (0.28 + 0.12 * (pose % 4))))
    frame[arm] = (0.20, 0.35, 0.85)           # blue arm, swings
    return np.clip(frame, 0.0, 1.0).astype(np.float32)


def synthetic_clip(frames=12, width=320, height=180):
    """The fixed clip as a list of float RGB frames (held + moving)."""
    return [synthetic_frame(pose_index(i), width, height)
            for i in range(int(frames))]


def _validate(frames, width, height):
    for name, value, lo, hi in (("frames", frames, 2, 120),
                                ("width", width, 64, 1920),
                                ("height", height, 64, 1080)):
        if isinstance(value, bool) or not isinstance(value, int) \
                or not lo <= value <= hi:
            raise ValueError(
                f"benchmark {name} must be an integer in "
                f"[{lo}, {hi}], got {value!r}")


def _stage_row(name, label, mode, seconds, frames, computed,
               provider="", model=None, note="", precision=""):
    seconds = float(seconds)
    return {
        "name": name, "label": label, "mode": mode,
        "model": model, "provider": provider,
        "precision": precision,
        "frames": int(frames), "computed_frames": int(computed),
        "skipped_held": int(frames) - int(computed),
        "seconds": round(seconds, 6),
        "sec_per_frame": round(seconds / frames, 6) if frames else None,
        "fps": round(frames / seconds, 3) if frames and seconds > 0
               else None,
        "note": note,
    }


def _derived_depth(frame):
    """No-model depth stand-in: luminance + vertical position.

    Deterministic and labelled fake wherever it is used; it exists
    so normal/AO derivation and export can still be timed on a
    machine with no cached weights.
    """
    import numpy as np
    luma = frame @ np.array([0.299, 0.587, 0.114], np.float32)
    vertical = np.linspace(0.0, 1.0, frame.shape[0],
                           dtype=np.float32)[:, None]
    return np.clip(0.25 + 0.55 * luma + 0.20 * vertical,
                   0.0, 1.0).astype(np.float32)


def run_benchmark(frames=12, width=320, height=180,
                  speed_profile="balanced", device="auto",
                  alpha_size=0, depth_size=0, alpha_quality=None,
                  keep_blinks=True, onnx_provider="auto",
                  onnx_fp16=False,
                  cache_dir=None, _model_factories=None):
    """Run the benchmark; returns the JSON-safe report dict.

    Never downloads: real model stages require the weights to
    already be installed in the cache (``cache_dir`` overrides the
    HF cache location, for tests/support) and load them with
    local_files_only=True. ``_model_factories`` is a test seam:
    {"depth": fn() -> backend with raw_depth/device_info, "alpha":
    fn() -> backend with alpha/device_info}; a factory returning
    None forces the derived stand-in.
    """
    from . import __version__, devices, geometry, io_utils, keying
    from . import models_library, speed as speed_mod
    _validate(frames, width, height)
    device = devices.validate_device(device)
    onnx_provider = devices.validate_provider_preference(
        onnx_provider)
    onnx_fp16 = devices.validate_fp16(onnx_fp16)
    eff = speed_mod.effective_settings(
        speed_profile, alpha_quality=alpha_quality,
        alpha_size=alpha_size, depth_size=depth_size,
        keep_blinks=keep_blinks)
    alpha_repo = (ALPHA_REPO_1024 if eff["alpha_size"] >= 1024
                  else ALPHA_REPO_512)
    model_info = {}
    for key, repo in (("depth", DEPTH_REPO), ("alpha", alpha_repo)):
        state = models_library.model_state(repo, cache_dir=cache_dir)
        model_info[key] = {
            "repo": repo, "state": state["state"],
            "installed": bool(state["installed"]),
            "size_bytes": state["size_bytes"],
            "detail": state["detail"],
        }
    _providers, provider_info = devices.select_onnx_providers(
        device, provider_preference=onnx_provider, fp16=onnx_fp16)
    stages = []
    warnings = []
    wall_start = time.perf_counter()

    with tempfile.TemporaryDirectory(prefix="amvfx-benchmark-") as tmp:
        # Fixed clip, written to temp and read back: the stages time
        # decoded frames from disk, like a real job, not arrays that
        # only ever existed in RAM.
        t0 = time.perf_counter()
        clip_dir = os.path.join(tmp, "clip")
        os.makedirs(clip_dir)
        for i, frame in enumerate(synthetic_clip(frames, width,
                                                 height)):
            io_utils.save_png(
                os.path.join(clip_dir, f"frame_{i + 1:04d}.png"),
                frame)
        clip = [io_utils.load_image(
            os.path.join(clip_dir, f"frame_{i + 1:04d}.png"))
            for i in range(frames)]
        stages.append(_stage_row(
            "synthetic_clip", "Synthetic clip generate + decode",
            "derived", time.perf_counter() - t0, frames, frames,
            note="fixed clip in temp; not part of the pipeline total"))

        # Held-frame detection, exactly the pipeline's mask: compare
        # against the last non-held anchor at the profile threshold.
        t0 = time.perf_counter()
        threshold = float(eff["hold_threshold"])
        hold_mask = [False] * frames
        anchor = None
        for i, frame in enumerate(clip):
            if anchor is not None and speed_mod.is_held(
                    anchor, frame, threshold,
                    keep_blinks=eff["keep_blinks"]):
                hold_mask[i] = True
            else:
                anchor = frame
        hold_count = sum(hold_mask)
        computed_idx = [i for i in range(frames) if not hold_mask[i]]
        stages.append(_stage_row(
            "hold_detection", "Held-frame detection", "derived",
            time.perf_counter() - t0, frames, frames,
            note=f"threshold {threshold:g}, keep-blinks "
                 f"{'on' if eff['keep_blinks'] else 'off'}; "
                 f"{hold_count} held"))

        def run_per_computed(fn):
            """fn(frame, index) for non-held frames; held reuse anchor."""
            out = [None] * frames
            prev = None
            for i, frame in enumerate(clip):
                if hold_mask[i] and prev is not None:
                    out[i] = prev
                else:
                    out[i] = fn(frame, i)
                    prev = out[i]
            return out

        factories = _model_factories or {}

        def load_model(key):
            """(backend, load_seconds, error) -- cache only, no fetch."""
            if key in factories:
                t_load = time.perf_counter()
                try:
                    backend = factories[key]()
                except Exception as exc:  # test seam / load failure
                    return None, time.perf_counter() - t_load, str(exc)
                return backend, time.perf_counter() - t_load, ""
            if not model_info[key]["installed"]:
                return None, 0.0, "not installed in the model cache"
            if cache_dir and os.path.abspath(cache_dir) != \
                    os.path.abspath(models_library.hf_cache_dir()):
                # The backend resolves weights from the default HF
                # cache; loading from a different folder than the
                # one just inspected would mislabel the result.
                return None, 0.0, (
                    "installed in the inspected cache_dir, but real "
                    "model loads use the default HF cache")
            from . import backends
            t_load = time.perf_counter()
            try:
                if key == "depth":
                    backend = backends.DepthAnythingOnnx(
                        device=device, size=eff["depth_size"],
                        local_files_only=True,
                        provider_preference=onnx_provider,
                        fp16=onnx_fp16)
                else:
                    backend = backends.BiRefNetOnnx(
                        quality=eff["alpha_size"] >= 1024,
                        device=device, size=eff["alpha_size"],
                        local_files_only=True,
                        provider_preference=onnx_provider,
                        fp16=onnx_fp16)
            except Exception as exc:
                return None, time.perf_counter() - t_load, (
                    f"cached weights failed to load ({exc}); "
                    "derived stand-in used, nothing downloaded")
            return backend, time.perf_counter() - t_load, ""

        real = {}
        # ---- depth -------------------------------------------------
        backend, load_s, load_err = load_model("depth")
        if backend is not None:
            real["depth"] = True
            stages.append(_stage_row(
                "depth_model_load", "Depth model load (cached)",
                "model", load_s, 0, 0,
                provider=(getattr(backend, "device_info", {})
                          or {}).get("provider", ""),
                precision=(getattr(backend, "device_info", {})
                           or {}).get("precision", ""),
                model=DEPTH_REPO,
                note="session creation only; excluded from stage fps"))
            t0 = time.perf_counter()
            raw = run_per_computed(lambda f, _i: backend.raw_depth(f))
            lo, hi = geometry.percentile_range(
                [raw[i] for i in computed_idx])
            depths = [geometry.normalize_depth(d, lo, hi)
                      for d in raw]
            stages.append(_stage_row(
                "depth",
                f"Depth Anything V2 Small {eff['depth_size']}",
                "model", time.perf_counter() - t0, frames,
                len(computed_idx),
                provider=(getattr(backend, "device_info", {})
                          or {}).get("provider", ""),
                precision=(getattr(backend, "device_info", {})
                           or {}).get("precision", ""),
                model=DEPTH_REPO))
            del backend
        else:
            real["depth"] = False
            warnings.append(
                f"depth model {DEPTH_REPO}: {load_err} -- "
                "luminance-derived stand-in timed instead")
            t0 = time.perf_counter()
            depths = run_per_computed(lambda f, _i: _derived_depth(f))
            stages.append(_stage_row(
                "depth", "Depth (derived stand-in, no model)",
                "fake-derived", time.perf_counter() - t0, frames,
                len(computed_idx), provider="none (no model)", precision="none",
                model=None,
                note="uncalibrated/no model: not Depth Anything speed"))

        # ---- alpha -------------------------------------------------
        backend, load_s, load_err = load_model("alpha")
        if backend is not None:
            real["alpha"] = True
            stages.append(_stage_row(
                "alpha_model_load", "Alpha model load (cached)",
                "model", load_s, 0, 0,
                provider=(getattr(backend, "device_info", {})
                          or {}).get("provider", ""),
                precision=(getattr(backend, "device_info", {})
                           or {}).get("precision", ""),
                model=alpha_repo,
                note="session creation only; excluded from stage fps"))
            t0 = time.perf_counter()
            alphas = run_per_computed(lambda f, _i: backend.alpha(f))
            from .pipeline import _smooth_alpha
            if frames > 1:
                alphas = _smooth_alpha(alphas, frames=clip)
            stages.append(_stage_row(
                "alpha", f"BiRefNet {eff['alpha_size']}", "model",
                time.perf_counter() - t0, frames, len(computed_idx),
                provider=(getattr(backend, "device_info", {})
                          or {}).get("provider", ""),
                precision=(getattr(backend, "device_info", {})
                           or {}).get("precision", ""),
                model=alpha_repo,
                note="includes temporal alpha smoothing, as Generate"))
            del backend
        else:
            real["alpha"] = False
            warnings.append(
                f"alpha model {alpha_repo}: {load_err} -- "
                "chroma-key stand-in timed instead")
            t0 = time.perf_counter()
            alphas = run_per_computed(
                lambda f, _i: keying.chroma_key(f, key="green")[0])
            from .pipeline import _smooth_alpha
            if frames > 1:
                alphas = _smooth_alpha(alphas, frames=clip)
            stages.append(_stage_row(
                "alpha", "Alpha (chroma key, no model)",
                "derived-no-model", time.perf_counter() - t0,
                frames, len(computed_idx),
                provider="none (no model)", precision="none",
                model=None,
                note="uncalibrated/no model: not BiRefNet speed"))

        # ---- derived normal / AO -----------------------------------
        t0 = time.perf_counter()
        normals = run_per_computed(
            lambda _f, i: geometry.depth_to_normal(depths[i]))
        stages.append(_stage_row(
            "normal", "Normal (derived from depth)", "derived",
            time.perf_counter() - t0, frames, len(computed_idx)))
        t0 = time.perf_counter()
        aos = run_per_computed(
            lambda _f, i: geometry.ao_from_depth(depths[i]))
        stages.append(_stage_row(
            "ao", "AO (derived from depth)", "derived",
            time.perf_counter() - t0, frames, len(computed_idx)))

        # ---- PNG export of the lite pass set -----------------------
        t0 = time.perf_counter()
        out_dir = os.path.join(tmp, "out")
        passes = {"source": clip, "alpha": alphas, "depth": depths,
                  "normal": normals, "ao": aos}
        for name, seq in passes.items():
            for i, arr in enumerate(seq):
                io_utils.save_png(
                    os.path.join(out_dir, name,
                                 f"frame_{i + 1:04d}.png"), arr)
        stages.append(_stage_row(
            "export_png", "Export PNG sequences (5 passes)",
            "derived", time.perf_counter() - t0, frames, frames,
            note="every frame written, held frames included"))

    pipeline_seconds = sum(
        s["seconds"] for s in stages
        if s["name"] not in ("synthetic_clip",)
        and not s["name"].endswith("_model_load"))
    calibrated = bool(real.get("depth") and real.get("alpha"))
    if calibrated:
        label = ("calibrated: real lite models from the local cache "
                 "(nothing downloaded)")
    elif real.get("depth") or real.get("alpha"):
        missing = "alpha" if real.get("depth") else "depth"
        label = (f"uncalibrated/no model for {missing}: that stage "
                 "is a derived stand-in -- do not quote its fps as "
                 "model speed")
    else:
        label = ("uncalibrated/no model: alpha and depth are derived "
                 "stand-ins -- do not quote these fps numbers as "
                 "model speed; install the lite models and re-run")
    if provider_info.get("fallback_reason") and \
            onnx_provider != "auto":
        warnings.append(provider_info["fallback_reason"])
    if provider_info.get("precision_fallback_reason"):
        warnings.append(
            provider_info["precision_fallback_reason"])
    try:
        from .system_check import _ram_gb
        ram_gb = _ram_gb()
    except Exception:
        ram_gb = None
    return {
        "kind": "amvfx-benchmark",
        "app_version": __version__,
        "calibrated": calibrated,
        "calibration_label": label,
        "downloaded_anything": False,
        "clip": {"frames": frames, "width": width, "height": height,
                 "held_frames": hold_count,
                 "held_frame_indices": [i for i, h in
                                        enumerate(hold_mask) if h],
                 "computed_frames": len(computed_idx),
                 "hold_threshold": threshold,
                 "keep_blinks": eff["keep_blinks"],
                 "hold_ratio": round(hold_count / frames, 6)},
        "effective_settings": eff,
        "profile": "lite",
        "device": device,
        "onnx_provider": onnx_provider,
        "onnx_fp16": onnx_fp16,
        "provider": provider_info.get("provider", ""),
        "precision": provider_info.get("precision", "fp32"),
        "precision_requested":
            provider_info.get("precision_requested", "fp32"),
        "provider_info": provider_info,
        "models": model_info,
        "real_model_stages": real,
        "stages": stages,
        "pipeline_seconds": round(pipeline_seconds, 6),
        "pipeline_fps": round(frames / pipeline_seconds, 3)
                        if pipeline_seconds > 0 else None,
        "wall_seconds": round(time.perf_counter() - wall_start, 6),
        "hardware": {"platform": platform.platform(),
                     "python": platform.python_version(),
                     "cpu_count": os.cpu_count(),
                     "ram_gb": ram_gb,
                     "onnx_providers": devices.onnx_available_providers()},
        "warnings": warnings,
    }


def format_markdown(report):
    """The benchmark report as markdown (the shareable artefact)."""
    clip = report["clip"]
    eff = report["effective_settings"]
    lines = [
        f"# AMVFX benchmark (v{report['app_version']})",
        "",
        f"**Calibration: {report['calibration_label']}**",
        "",
        f"- Clip: fixed synthetic {clip['width']}x{clip['height']}, "
        f"{clip['frames']} frames ({clip['held_frames']} held, "
        f"{clip['computed_frames']} computed, hold threshold "
        f"{clip['hold_threshold']:g})",
        f"- Effective settings: profile lite / "
        f"{eff['speed_profile']}, alpha {eff['alpha_size']}, depth "
        f"{eff['depth_size']}, Marigold steps "
        f"{eff['marigold_steps']} (gpu profile only), encode "
        f"{eff['encode_preset']}",
        f"- Device: {report['device']} · ONNX provider: "
        f"{report['provider'] or 'none'} · precision: "
        f"{report.get('precision', 'fp32')}"
        + (f" (requested {report['precision_requested']})"
           if report.get("precision_requested")
           and report["precision_requested"]
           != report.get("precision") else "")
        + (f" · provider preference: {report['onnx_provider']}"
           if report.get("onnx_provider") not in (None, "auto")
           else ""),
        f"- Hardware: {report['hardware']['platform']}, "
        f"Python {report['hardware']['python']}, "
        f"{report['hardware']['cpu_count']} CPUs"
        + (f", {report['hardware']['ram_gb']} GB RAM"
           if report['hardware'].get('ram_gb') else ""),
        "- Downloaded anything: no (cached weights only)",
        "",
        "| Stage | Mode | Provider | Precision | Frames | "
        "Computed | Held skipped | Seconds | Sec/frame | FPS |",
        "|---|---|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    for s in report["stages"]:
        lines.append(
            f"| {s['label']} | {s['mode']} | "
            f"{s['provider'] or '-'} | "
            f"{s.get('precision') or '-'} | {s['frames']} | "
            f"{s['computed_frames']} | {s['skipped_held']} | "
            f"{s['seconds']:.3f} | "
            f"{s['sec_per_frame'] if s['sec_per_frame'] is not None else '-'} | "
            f"{s['fps'] if s['fps'] is not None else '-'} |")
    lines += [
        "",
        f"Pipeline total (excl. clip generation and model load): "
        f"{report['pipeline_seconds']:.3f}s "
        f"({report['pipeline_fps']} fps over {clip['frames']} frames, "
        f"{clip['held_frames']} of them held).",
    ]
    for warning in report.get("warnings") or []:
        lines.append(f"- Warning: {warning}")
    return "\n".join(lines) + "\n"
