"""AMVFX pipeline: image/video -> Beeble-style VFX passes.

Pass set (mirrors Beeble's VFX Pass Generator):
  source, alpha, depth, normal, basecolor, roughness, metallic, specular
  (+ ao as a bonus derived pass)

Provenance is tracked per pass in manifest.json: which open model produced
it, or that it was deterministically derived from other passes.
"""
import json
import math
import time
import os
import shutil
import tempfile

import numpy as np

from . import devices, geometry, io_utils, naming, output_module

class CancelledError(RuntimeError):
    """A generate/run was cancelled cooperatively (per-frame check).

    Raised instead of returning partial results, so callers never
    mistake a cancelled job for a finished one; no manifest is written
    for a cancelled run.
    """


def _check_cancel(cancel_event, where=""):
    if cancel_event is None:
        return
    cancelled = (cancel_event() if callable(cancel_event)
                 else cancel_event.is_set())
    if cancelled:
        raise CancelledError(
            "generate cancelled" + (f" during {where}" if where else "")
            + " — no manifest written; partial files, if any, are "
              "incomplete")


def request_fingerprint(input_path, *, profile, passes, alpha_quality,
                        marigold_steps, normal_format, normal_backend,
                        alpha_backend, key_color, key_similarity,
                        key_smoothness, max_frames, max_width, start_frame,
                        end_frame, output_mode, exr_companion, image_format,
                        video_container, video_codec, video_crf,
                        export_fps, device):
    """Everything that decides a job's output, for resume matching.

    The manifest used to record only the input's basename, so two
    different clips sharing a name were indistinguishable and an
    identical re-run could not be recognised — it re-burned the full
    model generate (and desktop re-checked model installs) even when
    a complete job already sat in the folder. Size + mtime identify
    the input file without hashing a multi-GB clip.
    """
    try:
        st = os.stat(input_path)
        identity = {"name": os.path.basename(str(input_path)),
                    "size": st.st_size, "mtime_ns": st.st_mtime_ns}
    except OSError:
        identity = {"name": os.path.basename(str(input_path)),
                    "size": None, "mtime_ns": None}
    return {"input": identity, "profile": profile,
            "passes": list(passes), "alpha_quality": bool(alpha_quality),
            "marigold_steps": marigold_steps,
            "normal_format": normal_format,
            "normal_backend": normal_backend,
            "alpha_backend": alpha_backend, "key_color": key_color,
            "key_similarity": key_similarity,
            "key_smoothness": key_smoothness,
            "max_frames": max_frames, "max_width": max_width,
            "start_frame": start_frame, "end_frame": end_frame,
            "output_mode": output_mode,
            "exr_companion": bool(exr_companion),
            "image_format": image_format,
            "video_container": video_container,
            "video_codec": video_codec, "video_crf": video_crf,
            "export_fps": export_fps, "device": device}


def check_resume(out_dir, fingerprint):
    """(manifest, reason) if out_dir already holds this exact job.

    A hit requires the stored request fingerprint to match exactly
    AND every file the manifest claims to exist and be non-empty —
    a partial/interrupted job (missing frame, truncated movie) is a
    miss with the first gap named, never silently resumed.
    """
    path = os.path.join(out_dir, "manifest.json")
    if not os.path.isfile(path):
        return None, "no previous job in the output folder"
    try:
        with open(path) as f:
            manifest = json.load(f)
    except (OSError, ValueError):
        return None, "previous manifest.json is unreadable/corrupt"
    if not isinstance(manifest, dict):
        return None, "previous manifest.json is not a job manifest"
    stored = manifest.get("request")
    if not stored:
        return None, ("previous job predates resume fingerprints — "
                      "its settings cannot be verified")
    if stored != fingerprint:
        changed = sorted(k for k in fingerprint
                         if stored.get(k) != fingerprint[k])
        return None, ("settings/input changed since the previous job "
                      f"({', '.join(changed)})")
    # The fingerprint matching is not enough: the manifest's own
    # claims must agree with the request it was stored under. A
    # manifest listing only a subset of the requested passes, a
    # different output mode, or video files outside the job folder
    # used to resume as "already complete" with requested outputs
    # absent; a requested EXR companion that was never written
    # (OpenEXR missing at generate time) resumed forever, so
    # installing OpenEXR and re-running never produced it. Corrupt
    # shapes (passes/exports as strings) crashed instead of
    # regenerating.
    frames = manifest.get("frames")
    passes = manifest.get("passes")
    exports = manifest.get("exports")
    if not _is_int(frames) or frames < 1:
        return None, "previous manifest claims no frames"
    if (not isinstance(passes, list) or not passes
            or any(not isinstance(p, str) for p in passes)
            or len(set(passes)) != len(passes)
            or any(p not in ALL_PASSES for p in passes)):
        return None, ("previous manifest's pass list is corrupt "
                      f"({passes!r})")
    requested = fingerprint.get("passes")
    if isinstance(requested, list) and set(passes) != set(requested):
        missing = [p for p in requested if p not in passes]
        extra = [p for p in passes if p not in requested]
        detail = []
        if missing:
            detail.append("missing pass(es) " + ", ".join(missing))
        if extra:
            detail.append("unexpected pass(es) " + ", ".join(extra))
        return None, ("previous job does not match the requested "
                      "passes (" + "; ".join(detail) + ")")
    caps = [fingerprint[k] for k in ("max_frames",)
            if _is_int(fingerprint.get(k)) and fingerprint[k] > 0]
    if (_is_int(fingerprint.get("end_frame"))
            and fingerprint["end_frame"] > 0
            and _is_int(fingerprint.get("start_frame"))):
        caps.append(fingerprint["end_frame"]
                    - fingerprint["start_frame"])
    if caps and frames > min(caps):
        return None, (f"previous manifest claims {frames} frames, "
                      f"past this request's {min(caps)}-frame cap")
    if not isinstance(exports, dict):
        return None, "previous manifest's exports record is corrupt"
    mode = exports.get("output_mode")
    wanted_mode = fingerprint.get("output_mode")
    if mode not in ("sequence", "video", "exr"):
        return None, (f"previous manifest claims unknown output "
                      f"mode {mode!r}")
    if wanted_mode and mode != wanted_mode:
        return None, (f"previous job's output mode is {mode!r}, "
                      f"not the requested {wanted_mode!r}")
    expected = []
    if mode == "sequence":
        image_format = exports.get("image_format", "png")
        if (fingerprint.get("image_format")
                and image_format != fingerprint["image_format"]):
            return None, (f"previous job's image format is "
                          f"{image_format!r}, not the requested "
                          f"{fingerprint['image_format']!r}")
        ext = io_utils.IMAGE_FORMATS.get(image_format)
        if ext is None:
            return None, (f"previous manifest claims unknown image "
                          f"format {image_format!r}")
        expected += [os.path.join(p, f"frame_{i:04d}{ext}")
                     for p in passes for i in range(frames)]
    elif mode == "video":
        container = (fingerprint.get("video_container")
                     or exports.get("video_container") or "mp4")
        wanted = [f"{p}.{container}" for p in passes]
        video_files = exports.get("video_files")
        if (not isinstance(video_files, list)
                or set(video_files) != set(wanted)
                or len(video_files) != len(wanted)):
            got = (len(video_files)
                   if isinstance(video_files, list) else 0)
            absent = [w for w in wanted
                      if not isinstance(video_files, list)
                      or w not in video_files]
            return None, ("previous video job is incomplete "
                          f"({got}/{len(passes)} pass movies; "
                          f"missing {', '.join(absent) or 'none'} "
                          "in the job folder)")
        expected += wanted
    exr_wanted = mode == "exr" or bool(fingerprint.get("exr_companion"))
    if exr_wanted and not exports.get("multilayer_exr"):
        return None, ("previous job never wrote the requested "
                      "multi-layer EXR companion (OpenEXR may have "
                      "been unavailable then)")
    if mode == "exr" or exports.get("multilayer_exr"):
        expected += [os.path.join("exr", f"frame_{i:04d}.exr")
                     for i in range(frames)]
    if not expected:
        return None, "previous manifest lists no output files"
    missing_files = [rel for rel in expected
                     if not os.path.isfile(os.path.join(out_dir, rel))
                     or os.path.getsize(os.path.join(out_dir, rel)) == 0]
    if missing_files:
        if len(missing_files) == 1:
            return None, ("previous job is incomplete (missing "
                          f"{missing_files[0]})")
        shown = ", ".join(missing_files[:4])
        more = (f" and {len(missing_files) - 4} more"
                if len(missing_files) > 4 else "")
        return None, (f"previous job is incomplete (missing {shown}"
                      f"{more}; {len(missing_files)} missing of "
                      f"{len(expected)} files)")
    return manifest, (f"identical job already complete "
                      f"({frames} frame{'s' if frames != 1 else ''}, "
                      f"{len(passes)} passes, "
                      f"{len(expected)} files verified)")


ALL_PASSES = ["source", "alpha", "depth", "normal", "basecolor",
              "roughness", "metallic", "specular", "ao"]

# Which profile can produce which pass (before derivation rules apply)
LITE_PASSES = ["source", "alpha", "depth", "normal", "ao"]
GPU_PASSES = ALL_PASSES
PROFILES = ("lite", "gpu")
GPU_ONLY_PASSES = [p for p in ALL_PASSES if p not in LITE_PASSES]


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _is_finite_number(value):
    """True for a real, finite number -- huge-int safe.

    ``math.isfinite(10**400)`` raises OverflowError (an int that big
    cannot convert to float), which escaped the desktop handler's
    clean-400 catch as a raw crash. An int is always finite; the
    caller's range check (which compares ints exactly) rejects the
    absurd ones.
    """
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        return True
    return isinstance(value, float) and math.isfinite(value)


def manifest_fps(manifest, default=24.0):
    """Effective playback fps of a job manifest, sanitised.

    The manifest ``fps`` is the rate the job's frames play at --
    the Export FPS when one was set, else the source rate -- and
    every consumer (AE comp/conform, relight encode, desktop
    player) must use that rate, not the source's. Jobs written
    before v0.185.0 recorded the SOURCE rate in ``fps`` while
    encoding pass movies at the export rate, so for those the
    effective rate is recovered from ``exports.fps`` (new) or the
    request fingerprint's ``export_fps`` (pre-fix jobs; 0 meant
    source, so it falls through to ``fps``). NaN/inf/bool/absurd
    values are skipped, never trusted.
    """
    if not isinstance(manifest, dict):
        return default
    exports = manifest.get("exports")
    exports = exports if isinstance(exports, dict) else {}
    request = manifest.get("request")
    request = request if isinstance(request, dict) else {}
    for candidate in (exports.get("fps"), request.get("export_fps"),
                      manifest.get("fps")):
        if _is_finite_number(candidate) and candidate > 0:
            return min(float(candidate), 240.0)
    return default


def normalise_frames(frames):
    """Validate/normalise generate() input to float32 RGB in [0, 1].

    The pipeline contract is float frames in [0, 1] (what io_utils
    decodes), but nothing enforced it: a uint8 frame at 255 passed
    through as a 255.0 "source" pass, NaN frames produced NaN passes
    that were saved without a word, and bool/string frames either
    crashed deep inside a model or were exported verbatim. Now:
    unsigned-integer frames (uint8/uint16, the usual image dtypes)
    are scaled by their dtype max, finite floats are clipped to
    [0, 1], and everything else -- NaN/inf, bool, signed int (scale
    ambiguous), complex, text -- is refused naming the frame. A
    single HxWx3 array is accepted as a one-frame job.
    """
    if isinstance(frames, np.ndarray):
        frames = [frames] if frames.ndim == 3 else list(frames)
    if isinstance(frames, (str, bytes)) or frames is None:
        raise ValueError("frames must be a list of HxWx3 RGB arrays, "
                         f"got {frames!r}")
    try:
        frames = list(frames)
    except TypeError:
        raise ValueError("frames must be a list of HxWx3 RGB arrays, "
                         f"got {frames!r}") from None
    if not frames:
        raise ValueError("no frames to generate passes from")
    out = []
    shape = None
    for i, frame in enumerate(frames):
        arr = np.asarray(frame)
        if len(arr.shape) != 3 or arr.shape[2] != 3 or 0 in arr.shape:
            raise ValueError(
                f"frame {i} must be an HxWx3 RGB array, "
                f"got shape {arr.shape}")
        if shape is None:
            shape = arr.shape
        elif arr.shape != shape:
            raise ValueError(
                f"frame {i} shape {arr.shape} does not match frame 0 "
                f"shape {shape} — passes would not line up")
        kind = arr.dtype.kind
        if kind == "u":
            out.append((arr.astype(np.float32)
                        / float(np.iinfo(arr.dtype).max)))
        elif kind == "f":
            if not np.isfinite(arr).all():
                raise ValueError(
                    f"frame {i} contains NaN/inf pixels — fix or "
                    "drop that frame before generating; NaN passes "
                    "would otherwise be saved silently")
            out.append(np.clip(arr, 0.0, 1.0).astype(np.float32))
        else:
            raise ValueError(
                f"frame {i} has dtype {arr.dtype} — frames must be "
                "float in [0, 1] or uint8/uint16 (scaled for you); "
                "bool/signed-int/text frames have no unambiguous "
                "brightness scale")
    return out


def validate_request(profile="lite", passes=None, marigold_steps=4,
                     normal_format="opengl", alpha_backend="birefnet",
                     key_color="green", key_similarity=0.25,
                     key_smoothness=0.15, device="auto",
                     alpha_quality=False):
    """Validate a generate/run request before any model or file work.

    Returns the normalised pass list. Historically an empty list meant
    "all profile passes", an unknown pass/profile was silently dropped,
    and GPU-only passes requested on lite simply never appeared in the
    output — all three now fail loudly with the fix named, before the
    expensive model passes run.
    """
    devices.validate_device(device)
    if profile not in PROFILES:
        raise ValueError(f"profile must be one of {PROFILES}, "
                         f"got {profile!r}")
    if passes is None:
        chosen = list(LITE_PASSES if profile == "lite" else GPU_PASSES)
    else:
        if isinstance(passes, str) or not isinstance(passes, (list, tuple)):
            raise ValueError("passes must be a list of pass names, "
                             f"got {passes!r}")
        if not passes:
            raise ValueError("passes is empty — name at least one pass "
                             f"from {ALL_PASSES}, or omit it for the "
                             "profile defaults")
        unknown = [p for p in passes if p not in ALL_PASSES]
        if unknown:
            raise ValueError(f"unknown pass(es) {unknown!r} — choose "
                             f"from {ALL_PASSES}")
        chosen = list(dict.fromkeys(passes))  # dedupe, keep order
    if profile == "lite":
        blocked = [p for p in chosen if p in GPU_ONLY_PASSES]
        if blocked:
            raise ValueError(
                f"pass(es) {blocked} need the gpu profile (Marigold "
                "intrinsics); the lite profile produces "
                f"{LITE_PASSES}")
    if not isinstance(alpha_quality, bool):
        raise ValueError("alpha_quality must be true or false, "
                         f"got {alpha_quality!r} (a string like "
                         "'false' used to count as true and silently "
                         "switch to the 1024 alpha model)")
    if not _is_int(marigold_steps) or not 1 <= marigold_steps <= 100:
        raise ValueError("marigold_steps must be an integer in "
                         f"[1, 100] (default 4), got {marigold_steps!r}")
    if str(normal_format).lower() not in ("opengl", "directx"):
        raise ValueError("normal_format must be 'opengl' or 'directx', "
                         f"got {normal_format!r}")
    if alpha_backend not in ("birefnet", "chroma"):
        raise ValueError("alpha_backend must be 'birefnet' or 'chroma', "
                         f"got {alpha_backend!r}")
    if key_color not in ("green", "blue"):
        raise ValueError(f"key_color must be 'green' or 'blue', "
                         f"got {key_color!r}")
    for name, value in (("key_similarity", key_similarity),
                        ("key_smoothness", key_smoothness)):
        if not _is_finite_number(value) or not 0.0 <= value <= 1.0:
            raise ValueError(f"{name} must be a number in [0, 1], "
                             f"got {value!r}")
    return chosen


def _smooth_alpha(alphas, weight_prev: float = 0.35):
    """Light exponential temporal smoothing for video mattes."""
    out = []
    prev = None
    for a in alphas:
        if prev is not None and prev.shape == a.shape:
            a = (1 - weight_prev) * a + weight_prev * prev
        out.append(a)
        prev = a
    return out


def generate(frames, profile: str = "lite", passes=None,
            alpha_quality: bool = False, marigold_steps: int = 4,
            normal_format: str = "opengl", progress=None,
            alpha_backend: str = "birefnet", key_color: str = "green",
            key_similarity: float = 0.25, key_smoothness: float = 0.15,
            device: str = "auto", cancel_event=None):
    """Generate passes for a list of RGB float frames.

    alpha_backend: "birefnet" (AI matte, default) or "chroma" (classic
        green/blue-screen key from amvfx.keying — no model; the source
        pass of a chroma job is the despilled frame, noted in provenance).
    key_color / key_similarity / key_smoothness only apply to "chroma".

    Returns (per_frame_passes, provenance) where per_frame_passes is a list
    of dicts pass_name -> float array.
    """
    passes = validate_request(profile, passes, marigold_steps,
                              normal_format, alpha_backend, key_color,
                              key_similarity, key_smoothness, device,
                              alpha_quality=alpha_quality)
    device = devices.validate_device(device)
    normal_format = str(normal_format).lower()
    frames = normalise_frames(frames)
    _check_cancel(cancel_event, "start")
    provenance = {}
    n = len(frames)

    def say(msg, fraction=None):
        if not progress:
            return
        if fraction is not None:
            fraction = max(0.0, min(0.95, fraction))
        try:
            progress(msg, fraction)
        except TypeError:
            progress(msg)

    # Per-frame heartbeat: a long alpha/depth stage used to emit one
    # stage message then silence for minutes, which reads as a hang.
    # Each model stage now reports frame i/N with elapsed + ETA and a
    # real fraction of the whole generate.
    _stages = []
    if "depth" in passes or "normal" in passes or "ao" in passes:
        _stages.append("depth")
    if "alpha" in passes:
        _stages.append("alpha")
    if profile == "gpu" and any(p in passes for p in
                                 ("basecolor", "roughness", "metallic",
                                  "specular")):
        _stages.append("intrinsics")
    if profile == "gpu" and "normal" in passes:
        _stages.append("normals")
    _stage_idx = {name: i for i, name in enumerate(_stages)}

    def run_stage(name, label, fn):
        idx = _stage_idx.get(name, 0)
        total_stages = max(1, len(_stages))
        start = time.monotonic()
        out = []
        for i, frame in enumerate(frames):
            _check_cancel(cancel_event, f"{label} frame {i + 1}/{n}")
            done_frac = (idx + i / max(1, n)) / total_stages
            elapsed = time.monotonic() - start
            eta = (elapsed / i * (n - i)) if i else None
            eta_txt = f" · ~{eta:.0f}s left in stage" if eta else ""
            say(f"{label} — frame {i + 1}/{n} · {elapsed:.0f}s elapsed"
                f"{eta_txt}", 0.05 + 0.9 * done_frac)
            out.append(fn(frame))
        say(f"{label} — done ({n} frame{'s' if n != 1 else ''}, "
            f"{time.monotonic() - start:.0f}s)",
            0.05 + 0.9 * (idx + 1) / total_stages)
        return out

    device_info = {"requested": device}

    # ---- AI passes, frame by frame -------------------------------------
    from .backends import DepthAnythingOnnx, BiRefNetOnnx
    raw_depths = None
    if "depth" in passes or "normal" in passes or "ao" in passes:
        depth_model = DepthAnythingOnnx(device=device)
        device_info["onnx_depth"] = depth_model.device_info
        raw_depths = run_stage(
            "depth",
            f"Depth: Depth Anything V2 Small (ONNX "
            f"{depth_model.device_info['provider']})",
            depth_model.raw_depth)
        provenance["depth"] = ("model: depth-anything/Depth-Anything-V2-Small (Apache-2.0), normalized clip-wide, "
                               f"ONNX {depth_model.device_info['provider']}")
        del depth_model

    alphas = None
    despilled = None
    if "alpha" in passes:
        if alpha_backend == "chroma":
            from . import keying
            keyed = run_stage(
                "alpha",
                f"Alpha: chroma key ({key_color} screen, classic "
                "RGB-distance key — no model)",
                lambda f: keying.chroma_key(
                    f, key=key_color, similarity=key_similarity,
                    smoothness=key_smoothness))
            alphas = [a for a, _ in keyed]
            despilled = [d for _, d in keyed]
            if n > 1:
                alphas = _smooth_alpha(alphas)
            provenance["alpha"] = (
                f"chroma key (classic RGB-distance key, no model): "
                f"key={key_color}, similarity={key_similarity}, "
                f"smoothness={key_smoothness}"
                + (", light temporal smoothing" if n > 1 else ""))
            provenance["source"] = ("input frame, despilled "
                                    "(chroma key spill removal)")
        elif alpha_backend == "birefnet":
            alpha_model = BiRefNetOnnx(quality=alpha_quality,
                                       device=device)
            device_info["onnx_alpha"] = alpha_model.device_info
            alphas = run_stage(
                "alpha",
                f"Alpha: BiRefNet {'1024 quality' if alpha_quality else '512'} "
                f"(ONNX {alpha_model.device_info['provider']})",
                alpha_model.alpha)
            if n > 1:
                alphas = _smooth_alpha(alphas)
            provenance["alpha"] = (
                "model: ZhengPeng7/BiRefNet (MIT), "
                + ("1024 quality" if alpha_quality else "512")
                + f", ONNX {alpha_model.device_info['provider']}"
                + (", light temporal smoothing" if n > 1 else ""))
            del alpha_model
        else:
            raise ValueError(f"unknown alpha backend: {alpha_backend!r} "
                             "(use 'birefnet' or 'chroma')")

    marigold = None
    intrinsics = normals_model = None
    if profile == "gpu":
        need_iid = any(p in passes for p in ("basecolor", "roughness", "metallic", "specular"))
        need_normals = "normal" in passes
        if need_iid or need_normals:
            from .backends import MarigoldBackend
            marigold = MarigoldBackend(device=device)
            device_info["torch"] = marigold.device_info
        if need_iid:
            intrinsics = run_stage(
                "intrinsics",
                f"Intrinsics: Marigold IID Appearance "
                f"(albedo/roughness/metallic, torch {marigold.device})",
                lambda f: marigold.intrinsics(f, steps=marigold_steps))
            marigold.free_iid()
            provenance["basecolor"] = "model: prs-eth/marigold-iid-appearance-v1-1 (RAIL++-M)"
            provenance["roughness"] = "model: prs-eth/marigold-iid-appearance-v1-1 (RAIL++-M)"
            provenance["metallic"] = "model: prs-eth/marigold-iid-appearance-v1-1 (RAIL++-M)"
        if need_normals:
            normals_model = run_stage(
                "normals",
                f"Normals: Marigold Normals (torch {marigold.device})",
                lambda f: marigold.normals(f, steps=marigold_steps))
            marigold.free_normals()
            provenance["normal"] = "model: prs-eth/marigold-normals-v1-1 (RAIL++-M)"

    # ---- Assemble per-frame pass dicts ---------------------------------
    lo = hi = None
    if raw_depths is not None:
        lo, hi = geometry.percentile_range(raw_depths)
    results = []
    for i, frame in enumerate(frames):
        _check_cancel(cancel_event, "pass assembly")
        d = {}
        if "source" in passes:
            # A chroma job's source is the despilled frame (spill removed
            # from the edges); otherwise it is the input frame untouched.
            d["source"] = despilled[i] if despilled is not None else frame
        if alphas is not None:
            d["alpha"] = alphas[i]
        depth_n = None
        if raw_depths is not None:
            depth_n = geometry.normalize_depth(raw_depths[i], lo, hi)
            if "depth" in passes:
                d["depth"] = depth_n
        if intrinsics is not None:
            if "basecolor" in passes:
                d["basecolor"] = intrinsics[i]["albedo"]
            if "roughness" in passes:
                d["roughness"] = intrinsics[i]["roughness"]
            if "metallic" in passes:
                d["metallic"] = intrinsics[i]["metallic"]
            if "specular" in passes:
                d["specular"] = geometry.specular_f0(intrinsics[i]["albedo"],
                                                      intrinsics[i]["metallic"])
                provenance["specular"] = "derived: PBR F0 = mix(0.04, basecolor, metallic)"
        if "normal" in passes:
            if normals_model is not None:
                d["normal"] = normals_model[i]
            elif depth_n is not None:
                d["normal"] = geometry.depth_to_normal(depth_n)
                provenance["normal"] = "derived: screen-space gradient of the depth pass"
            if "normal" in d and normal_format != "opengl":
                d["normal"] = geometry.convert_normal_format(d["normal"], normal_format)
                provenance["normal"] += f"; converted to {normal_format} convention"
        if "ao" in passes and depth_n is not None:
            d["ao"] = geometry.ao_from_depth(depth_n)
            provenance["ao"] = "derived: local depth-occlusion approximation"
        results.append(d)
    provenance.setdefault("source", "input frame")
    provenance["devices"] = device_info
    return results, provenance


def run(input_path: str, out_dir: str, profile: str = "lite", passes=None,
        alpha_quality: bool = False, marigold_steps: int = 4,
        normal_format: str = "opengl", normal_backend: str = "auto",
        alpha_backend: str = "birefnet", key_color: str = "green",
        key_similarity: float = 0.25, key_smoothness: float = 0.15,
        max_frames: int = 0, max_width: int = 0,
        start_frame: int = 0, end_frame: int = 0,
        export_png=None, export_mp4=None,
        export_exr=None, progress=None,
        output_mode=None, exr_companion=None,
        image_format: str = "png", video_container: str = "mp4",
        video_codec: str = "h264", video_crf: int = 18,
        export_fps: float = 0, device: str = "auto",
        cancel_event=None, preflight_report=None,
        collision_policy="overwrite", resume=True):
    """Full job: load input, generate passes, export Beeble-style outputs.

    start_frame / end_frame trim a video by frame index (end exclusive);
    the manifest records the range so a trimmed job is reproducible.

    Output is exclusive (output_module): output_mode is 'sequence'
    (default; forced for stills), 'video' (video input only, temp
    frames never left as a second sequence), or 'exr'; multi-layer
    EXR rides along only when exr_companion=True. Legacy
    export_png/export_mp4/export_exr flags still map (None =
    unspecified), but asking for sequence AND video now errors.
    """
    # Fail fast: validate everything checkable before decoding frames or
    # running models (a bad NormalCrafter request used to surface only
    # after the full generate had already burned minutes).
    chosen = validate_request(profile, passes, marigold_steps,
                              normal_format, alpha_backend, key_color,
                              key_similarity, key_smoothness, device,
                              alpha_quality=alpha_quality)
    device = devices.validate_device(device)
    normal_format = str(normal_format).lower()
    # Output Module first: exclusive mode + container/codec matrix
    # rejected before any decode/model work (an invalid pair used to
    # burn the whole generate, then fail inside ffmpeg).
    om = output_module.resolve(
        input_path, output_mode=output_mode,
        exr_companion=exr_companion, export_png=export_png,
        export_mp4=export_mp4, export_exr=export_exr,
        image_format=image_format, video_container=video_container,
        video_codec=video_codec)
    # Collision policy resolved before decode/model work: 'fail'
    # refuses an existing job folder in seconds, 'version' picks a
    # free _2/_3 sibling, 'overwrite' (default) defers cleaning the
    # old job's managed outputs to export time (below), so a failed
    # or cancelled generate never destroys the previous job.
    if om["mode"] == "exr" and not io_utils.has_exr():
        raise ValueError(
            "multi-layer EXR is the primary output but the OpenEXR "
            "package is not available — install OpenEXR or choose "
            "Image Sequence / Video output (EXR as a companion stays "
            "optional and only warns)")
    collision_policy = output_module.validate_collision_policy(
        collision_policy)
    # Output naming validated before decode/model work: an explicit
    # folder Windows cannot create (CON, trailing dot/space, illegal
    # chars, >255 component, empty/root) used to pass preflight and
    # fail only at export, after the whole generate. Explicit paths
    # are never rewritten -- they work as typed or fail here.
    name_errors, _name_warnings = naming.validate_output_path(out_dir)
    if name_errors:
        raise ValueError("invalid output folder: "
                         + "; ".join(name_errors))
    requested_out_dir = out_dir
    out_dir = output_module.resolve_output_dir(
        out_dir, collision_policy, ALL_PASSES)
    if not isinstance(resume, bool):
        raise ValueError(f"resume must be true or false, got {resume!r}")
    image_format = om["image_format"]
    video_container = om["video_container"]
    video_codec = om["video_codec"]
    if not _is_int(video_crf) or not 0 <= video_crf <= 51:
        raise ValueError(f"video_crf must be an integer in [0, 51], "
                         f"got {video_crf!r}")
    for name, value in (("max_frames", max_frames),
                        ("max_width", max_width),
                        ("start_frame", start_frame),
                        ("end_frame", end_frame)):
        if not _is_int(value) or value < 0:
            raise ValueError(f"{name} must be a non-negative integer "
                             f"(0 = no limit), got {value!r}")
    if end_frame and end_frame <= start_frame:
        raise ValueError("end_frame must be greater than start_frame")
    if not _is_finite_number(export_fps) or not 0 <= export_fps <= 240:
        raise ValueError("export_fps must be a number in [0, 240] "
                         "(0 = source fps; the desktop/settings cap), "
                         f"got {export_fps!r}")
    if normal_backend not in ("auto", "normalcrafter"):
        raise ValueError("normal_backend must be 'auto' or "
                         f"'normalcrafter', got {normal_backend!r}")
    is_video = om["is_video_input"]
    if normal_backend == "normalcrafter":
        if not is_video:
            raise ValueError("NormalCrafter backend works on video "
                             "input only")
        if "normal" not in chosen:
            raise ValueError("NormalCrafter replaces the normal pass — "
                             "include 'normal' in passes or use "
                             "normal_backend='auto'")
    fingerprint = request_fingerprint(
        input_path, profile=profile, passes=chosen,
        alpha_quality=alpha_quality, marigold_steps=marigold_steps,
        normal_format=normal_format, normal_backend=normal_backend,
        alpha_backend=alpha_backend, key_color=key_color,
        key_similarity=key_similarity, key_smoothness=key_smoothness,
        max_frames=max_frames, max_width=max_width,
        start_frame=start_frame, end_frame=end_frame,
        output_mode=om["mode"], exr_companion=om["exr_companion"],
        image_format=image_format, video_container=video_container,
        video_codec=video_codec, video_crf=video_crf,
        export_fps=export_fps, device=device)
    # Resume/cache: an identical, verified-complete job in the folder
    # is reused instead of re-burning the model generate. Only the
    # overwrite policy can resume (version/fail chose a different
    # folder on purpose). A miss names why, so a partial job reads as
    # recovery, not a mysterious full re-run.
    if resume and collision_policy == "overwrite":
        cached, reason = check_resume(out_dir, fingerprint)
        if cached is not None:
            # Pre-v0.185.0 jobs recorded the source fps in the
            # manifest while encoding at the export rate. The pass
            # files are correct, so repair the manifest in place
            # instead of re-burning the model generate for one
            # metadata number; consumers also fall back via
            # manifest_fps() if this write fails.
            wanted_fps = fingerprint.get("export_fps")
            if (_is_finite_number(wanted_fps) and wanted_fps > 0
                    and cached.get("fps") != wanted_fps):
                repaired = dict(cached)
                repaired.setdefault("source_fps", cached.get("fps"))
                repaired["fps"] = float(wanted_fps)
                exports = dict(repaired.get("exports") or {})
                exports["fps"] = float(wanted_fps)
                exports["export_fps"] = float(wanted_fps)
                repaired["exports"] = exports
                try:
                    fd, tmp_path = tempfile.mkstemp(
                        dir=out_dir, prefix=".manifest_", suffix=".tmp")
                    try:
                        with os.fdopen(fd, "w") as f:
                            json.dump(repaired, f, indent=2)
                        os.replace(tmp_path, os.path.join(
                            out_dir, "manifest.json"))
                    except BaseException:
                        if os.path.exists(tmp_path):
                            os.unlink(tmp_path)
                        raise
                    cached = repaired
                    reason += (f"; manifest fps repaired "
                               f"{cached.get('source_fps')} -> "
                               f"{float(wanted_fps):g} (pre-v0.185.0 "
                               "job recorded the source rate)")
                except OSError:
                    reason += ("; manifest fps could not be repaired "
                               "on disk (readers still use the export "
                               "rate)")
            if progress:
                try:
                    progress(f"Resume: {reason} — skipping generate",
                             0.95)
                except TypeError:
                    progress(f"Resume: {reason} — skipping generate")
            return {**cached, "resumed": True, "resume_reason": reason,
                    "output_dir": out_dir}
        if progress and os.path.isfile(
                os.path.join(out_dir, "manifest.json")):
            try:
                progress(f"Resume: {reason} — regenerating", 0.02)
            except TypeError:
                progress(f"Resume: {reason} — regenerating")
    _check_cancel(cancel_event, "preflight")
    # Preflight before decoding/model work: missing input, undecodable
    # clip, unwritable output, trim past EOF, missing deps all fail in
    # seconds with the fix named. Callers that already ran it (desktop,
    # before model installs) pass their report in to avoid re-probing.
    if preflight_report is None:
        from . import preflight as _preflight
        preflight_report = _preflight.check_generate(
            input_path, out_dir, profile=profile, passes=chosen,
            alpha_backend=alpha_backend, device=device,
            export_video=om["mode"] == "video",
            export_exr=om["mode"] == "exr" or om["exr_companion"],
            start_frame=start_frame, end_frame=end_frame,
            max_frames=max_frames, max_width=max_width,
            output=om)
    if not preflight_report.get("ok", True):
        raise RuntimeError("preflight failed: "
                           + "; ".join(preflight_report.get("errors")
                                       or ["unknown problem"]))
    if progress:
        from . import preflight as _preflight
        try:
            progress(_preflight.summary_line(preflight_report), 0.04)
        except TypeError:
            progress(_preflight.summary_line(preflight_report))
    decode_info = {}
    if is_video:
        frames, fps = io_utils.extract_frames(
            input_path, max_frames, max_width, start_frame, end_frame,
            info=decode_info)
    else:
        frames, fps = [io_utils.load_image(input_path, max_width)], 24.0
    if not frames:
        raise RuntimeError("No frames decoded from input")
    decode_warnings = []
    if decode_info.get("variable_resolution"):
        decode_warnings.append(
            "input changes resolution mid-stream "
            f"({decode_info['source_resolutions']}); frames were "
            f"normalised to {decode_info['output_resolution']} so "
            "passes line up")
    if decode_info.get("fps_fallback"):
        decode_warnings.append(
            f"container fps {decode_info.get('reported_fps')} is "
            f"implausible; job uses {fps:g} fps")
    for warning in decode_warnings:
        if progress:
            try:
                progress(f"Warning: {warning}", 0.05)
            except TypeError:
                progress(f"Warning: {warning}")
    # The job's playback rate: Export FPS when set, else source.
    # Pass movies encode at it, the manifest records it as fps, and
    # AE/relight/player time the job by it -- before v0.185.0 the
    # manifest kept the source rate, so a 24 -> 12 export imported
    # and relit at 24 (half the duration, drifting out of sync).
    effective_fps = float(export_fps) if export_fps else float(fps)
    if progress and effective_fps != float(fps):
        note = (f"Export FPS: passes play at {effective_fps:g} fps "
                f"(source {float(fps):g} fps) — manifest, AE import, "
                "relight and player all use the export rate")
        try:
            progress(note, 0.05)
        except TypeError:
            progress(note)
    per_frame, provenance = generate(frames, profile=profile, passes=chosen,
                                     alpha_quality=alpha_quality,
                                     marigold_steps=marigold_steps,
                                     normal_format=normal_format,
                                     alpha_backend=alpha_backend,
                                     key_color=key_color,
                                     key_similarity=key_similarity,
                                     key_smoothness=key_smoothness,
                                     device=device,
                                     cancel_event=cancel_event,
                                     progress=progress)
    # Optional: replace normals with NormalCrafter's temporally consistent
    # video normals (GPU machines only; upstream repo clone required).
    if normal_backend == "normalcrafter":
        from .backends import NormalCrafterBackend
        backend = NormalCrafterBackend()
        if progress:
            progress("Normals: NormalCrafter (video diffusion, GPU)")
        pngs = backend.normals_for_video(input_path, out_dir)
        import cv2
        replaced = 0
        for i, d in enumerate(per_frame):
            if i < len(pngs):
                img = cv2.imread(pngs[i], cv2.IMREAD_COLOR)
                if img is not None:
                    img = cv2.cvtColor(img, cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
                    if img.shape[:2] != frames[i].shape[:2]:
                        img = cv2.resize(img, (frames[i].shape[1], frames[i].shape[0]))
                    if normal_format != "opengl":
                        img = geometry.convert_normal_format(img, normal_format)
                    d["normal"] = img
                    replaced += 1
        if replaced == len(per_frame):
            provenance["normal"] = ("model: NormalCrafter (ICCV 2025, MIT code / "
                                    "Apache-2.0-tagged weights), temporally consistent "
                                    "video normals")
        elif replaced:
            # Partial replacement must not claim the whole sequence.
            provenance["normal"] = (
                f"model: NormalCrafter on {replaced}/{len(per_frame)} "
                "frames, remaining frames: "
                + provenance.get("normal", "depth-derived"))
            if progress:
                progress(f"Warning: NormalCrafter produced normals for "
                         f"only {replaced}/{len(per_frame)} frames")
        elif progress:
            progress("Warning: NormalCrafter produced no readable "
                     "normals; keeping the generated normal pass")
    os.makedirs(out_dir, exist_ok=True)
    # Atomic publish (v0.139.0): exports build in a staging folder
    # inside the job folder and replace the previous job only after
    # every primary file is verified on disk. Before this, the old
    # job was cleaned at export start, so a cancel/failure mid-export
    # destroyed the previous complete job and left partial files.
    staging = tempfile.mkdtemp(dir=out_dir, prefix=".amvfx_export_")
    previous_job = os.path.isfile(os.path.join(out_dir, "manifest.json"))
    removed_stale = []
    try:
        produced = [p for p in per_frame[0].keys()]
        for warning in om["warnings"]:
            if progress:
                progress(f"Warning: {warning}")
        seq_ext = io_utils.IMAGE_FORMATS[image_format]
        if om["mode"] == "sequence":
            for pname in produced:
                _check_cancel(cancel_event, f"exporting {pname} sequence")
                pdir = os.path.join(staging, pname)
                for i, d in enumerate(per_frame):
                    # Exactly one sequence in the chosen format. The old
                    # PNG mirror next to JPEG/TIFF was a second exported
                    # sequence; relight now reads jpg/tif directly.
                    io_utils.save_image(
                        os.path.join(pdir, f"frame_{i:04d}{seq_ext}"),
                        d[pname], image_format)
        # Per-pass video: encode from the exported PNG sequence when there
        # is one, otherwise from a throwaway sequence — asking for video
        # without PNG sequences used to silently produce no video at all
        # while the manifest claimed otherwise. Only encodes that actually
        # succeed are recorded.
        video_files = []
        if om["mode"] == "video":
            # Internal temp frames only: never left in the job folder as
            # a second exported sequence.
            with tempfile.TemporaryDirectory(prefix="amvfx_seq_") as tmp:
                for pname in produced:
                    _check_cancel(cancel_event, f"encoding {pname} video")
                    pdir = os.path.join(tmp, pname)
                    for i, d in enumerate(per_frame):
                        io_utils.save_png(
                            os.path.join(pdir, f"frame_{i:04d}.png"),
                            d[pname])
                    out_name = f"{pname}.{video_container}"
                    ok = io_utils.encode_video(
                        pdir, os.path.join(staging, out_name),
                        effective_fps, video_container, video_codec,
                        video_crf)
                    if ok:
                        video_files.append(out_name)
                    elif progress:
                        progress(f"Warning: could not encode {out_name}: "
                                 f"{io_utils.last_encode_error()}")
        exr_written = False
        if (om["mode"] == "exr" or om["exr_companion"]) and io_utils.has_exr():
            exr_dir = os.path.join(staging, "exr")
            for i, d in enumerate(per_frame):
                _check_cancel(cancel_event, "exporting EXR")
                io_utils.write_multilayer_exr(
                    os.path.join(exr_dir, f"frame_{i:04d}.exr"), d)
            exr_written = True
        elif (om["mode"] == "exr" or om["exr_companion"]) and progress:
            progress("Warning: OpenEXR package not available — "
                     "multi-layer EXR was not written")
        # Completeness gate: a primary output that is missing/empty
        # is an error, never a manifest claiming a finished job.
        if om["mode"] == "video" and len(video_files) != len(produced):
            missing = [f"{p}.{video_container}" for p in produced
                       if f"{p}.{video_container}" not in video_files]
            raise RuntimeError(
                "video encode failed for " + ", ".join(missing)
                + f" ({io_utils.last_encode_error() or 'see warnings'})"
                " — previous job in the folder was left untouched")
        expected = []
        if om["mode"] == "sequence":
            expected += [os.path.join(p, f"frame_{i:04d}{seq_ext}")
                         for p in produced
                         for i in range(len(per_frame))]
        expected += list(video_files)
        if om["mode"] == "exr" or (om["exr_companion"] and exr_written):
            expected += [os.path.join("exr", f"frame_{i:04d}.exr")
                         for i in range(len(per_frame))]
        incomplete = [rel for rel in expected
                      if not os.path.isfile(os.path.join(staging, rel))
                      or os.path.getsize(os.path.join(staging, rel)) == 0]
        if incomplete:
            raise RuntimeError(
                "export incomplete, missing/empty: "
                + ", ".join(incomplete[:8])
                + " — previous job in the folder was left untouched")
        _check_cancel(cancel_event, "publishing export")
        # Publish: only now does the previous job go (overwrite
        # policy cleans managed outputs; unrelated files stay).
        if collision_policy == "overwrite":
            removed_stale = output_module.clean_managed_outputs(
                out_dir, ALL_PASSES)
            if removed_stale and progress:
                progress(f"Replaced previous job in {out_dir}: removed "
                         f"{len(removed_stale)} stale managed file(s)")
        for entry in sorted(os.listdir(staging)):
            src = os.path.join(staging, entry)
            dst = os.path.join(out_dir, entry)
            if os.path.isdir(src):
                os.makedirs(dst, exist_ok=True)
                for name in sorted(os.listdir(src)):
                    os.replace(os.path.join(src, name),
                               os.path.join(dst, name))
            else:
                os.replace(src, dst)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    shutil.rmtree(staging, ignore_errors=True)
    manifest = {
        "app": "AMVFX",
        "input": os.path.basename(input_path),
        "kind": "video" if is_video else "image",
        "frames": len(frames),
        # fps = effective playback rate (export rate when set);
        # source_fps keeps provenance. Consumers time by fps.
        "fps": effective_fps,
        "source_fps": float(fps),
        "input_decode": decode_info,
        "warnings": decode_warnings,
        "resolution": [int(frames[0].shape[1]), int(frames[0].shape[0])],
        "profile": profile,
        "device": device,
        "devices": provenance.get("devices", {"requested": device}),
        "alpha_quality": bool(alpha_quality),
        "request": fingerprint,
        "resumed": False,
        "preflight": {"warnings": preflight_report.get("warnings", []),
                      "info": {k: v for k, v in
                               (preflight_report.get("info") or {}).items()
                               if k != "devices"}},
        "alpha_backend": alpha_backend,
        "normal_format": normal_format,
        "normal_space": "object (plate frame; see amvfx/geometry.py note)",
        "passes": produced,
        "provenance": {k: provenance.get(k, "") for k in produced},
        "output_dir": out_dir,
        "exports": {"output_mode": om["mode"],
                    "collision_policy": collision_policy,
                    "requested_output_dir": requested_out_dir,
                    "job_folder": naming.folder_name(out_dir),
                    "stale_files_removed": len(removed_stale),
                    "output_published": True,
                    "previous_job_replaced": bool(previous_job and collision_policy == "overwrite"),
                    "exr_companion": om["exr_companion"],
                    "files": output_module.describe(om, produced),
                    "warnings": om["warnings"],
                    "png_sequences": om["mode"] == "sequence",
                    "image_format": image_format,
                    "video_per_pass": bool(video_files),
                    # Legacy alias: the Gradio app and older manifests
                    # read mp4_per_pass; keep both keys truthful.
                    "mp4_per_pass": bool(video_files),
                    "video_files": video_files,
                    "video_container": video_container,
                    "video_codec": video_codec, "video_crf": video_crf,
                    # Effective playback rate + the requested export
                    # rate (0 = source), so importers never have to
                    # guess which rate the frames play at.
                    "fps": effective_fps,
                    "export_fps": float(export_fps or 0),
                    # Actual movie size (h264/h265 pad odd frames).
                    "video_resolution": (
                        io_utils.video_resolution(
                            frames[0].shape[1], frames[0].shape[0],
                            video_codec)
                        if om["mode"] == "video" else None),
                    "multilayer_exr": exr_written},
    }
    if is_video and (start_frame or end_frame):
        manifest["frame_range"] = [start_frame,
                                   end_frame if end_frame
                                   else start_frame + len(frames)]
    # Atomic manifest: readers (AE Library, preset previews) must never
    # see a half-written manifest.json from a crashed/interrupted job.
    fd, tmp_path = tempfile.mkstemp(dir=out_dir, prefix=".manifest_",
                                    suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(manifest, f, indent=2)
        os.replace(tmp_path, os.path.join(out_dir, "manifest.json"))
    except BaseException:
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)
        raise
    return manifest
