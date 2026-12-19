"""AMVFX pipeline: image/video -> Beeble-style VFX passes.

Pass set (mirrors Beeble's VFX Pass Generator):
  source, alpha, depth, normal, basecolor, roughness, metallic, specular
  (+ ao as a bonus derived pass)

Provenance is tracked per pass in manifest.json: which open model produced
it, or that it was deterministically derived from other passes.
"""
import json
import math
import re
import time
import os
import shutil
import tempfile
import threading

import numpy as np

from . import (__version__ as APP_VERSION, devices, geometry,
               io_utils, naming, output_module, speed as speed_mod)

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
                        export_fps, device, speed_settings=None):
    """Everything that decides a job's output, for resume matching.

    The manifest used to record only the input's basename, so two
    different clips sharing a name were indistinguishable and an
    identical re-run could not be recognised — it re-burned the full
    model generate (and desktop re-checked model installs) even when
    a complete job already sat in the folder. Size + mtime identify
    the input file without hashing a multi-GB clip.

    Only settings that can affect the chosen mode/passes/profile
    are recorded (the rest canonicalise to None): video_crf in
    sequence mode, key_* without a chroma alpha, marigold_steps on
    lite, alpha_quality/alpha_size without a BiRefNet alpha,
    depth_size for a gpu normal-only job (Marigold normals, no
    Depth Anything stage), trim on a still, the speed-profile name
    when the effective sizes are the same, and so on used to bust
    the resume cache and re-burn an identical job. Passes are
    sorted: pass order is presentation, not output.
    """
    try:
        st = os.stat(input_path)
        identity = {"name": os.path.basename(str(input_path)),
                    "size": st.st_size, "mtime_ns": st.st_mtime_ns}
    except OSError:
        identity = {"name": os.path.basename(str(input_path)),
                    "size": None, "mtime_ns": None}
    chosen = sorted(set(passes or []))
    chosen_set = set(chosen)
    mode = str(output_mode).lower() if output_mode else None
    codec = str(video_codec).lower() if video_codec else None
    is_video = output_module.is_video_input(input_path)
    has_alpha = "alpha" in chosen_set
    chroma = has_alpha and alpha_backend == "chroma"
    birefnet = has_alpha and alpha_backend != "chroma"
    has_normal = "normal" in chosen_set
    # Marigold runs only on gpu, for intrinsics or normals. A
    # NormalCrafter job still generates Marigold/lite normals first
    # (they are the fallback for frames it does not replace), so
    # those settings stay relevant there.
    marigold = profile == "gpu" and bool(
        chosen_set & {"basecolor", "roughness", "metallic",
                      "specular", "normal"})
    # Depth Anything runs for depth/ao, and for lite normals
    # (derived from depth) -- never for a gpu normal-only job.
    depth_stage = bool(chosen_set & {"depth", "ao"}) or (
        has_normal and profile != "gpu")
    model_stage = depth_stage or birefnet or marigold
    video = mode == "video"
    # CRF/preset decide nothing for ProRes (fixed profile) and
    # nothing at all outside video mode.
    crf_matters = video and codec != "prores"
    speed_in = speed_settings or {}
    speed = {
        "alpha_size": speed_in.get("alpha_size") if birefnet else None,
        "depth_size": speed_in.get("depth_size") if depth_stage else None,
        "marigold_steps": (speed_in.get("marigold_steps")
                           if marigold else None),
        "encode_preset": (speed_in.get("encode_preset")
                          if crf_matters else None),
        # The profile name itself decides nothing once the
        # effective per-pass sizes above are recorded.
        "speed_profile": None,
        "alpha_quality": (bool(speed_in.get("alpha_quality"))
                          if birefnet and "alpha_quality" in speed_in
                          else None),
    }
    return {"input": identity,
            # Profile only changes output via Marigold passes; a
            # lite/gpu source/depth/alpha job is the same job.
            "profile": "gpu" if marigold else "lite",
            "passes": chosen,
            "alpha_quality": (bool(alpha_quality)
                              if birefnet else None),
            "marigold_steps": marigold_steps if marigold else None,
            "normal_format": normal_format if has_normal else None,
            "normal_backend": normal_backend if has_normal else None,
            "alpha_backend": alpha_backend if has_alpha else None,
            "key_color": key_color if chroma else None,
            "key_similarity": key_similarity if chroma else None,
            "key_smoothness": key_smoothness if chroma else None,
            "max_frames": max_frames if is_video else None,
            "max_width": max_width,
            "start_frame": start_frame if is_video else None,
            "end_frame": end_frame if is_video else None,
            "output_mode": mode,
            "exr_companion": (bool(exr_companion)
                              if mode != "exr" else False),
            "image_format": image_format if mode == "sequence" else None,
            "video_container": video_container if video else None,
            "video_codec": codec if video else None,
            "video_crf": video_crf if crf_matters else None,
            "export_fps": export_fps,
            "device": device if model_stage else None,
            "speed": speed}


def _sequence_frame_dims(path):
    """(width, height) of a sequence frame, or None if corrupt.

    EXR dimensions come from the header dataWindow; raster frames
    are actually decoded (a truncated PNG with a valid header is
    still corrupt). Without OpenEXR an EXR frame can only be
    magic-number checked: (-1, -1) means "looks like EXR,
    dimensions unverifiable" and the caller skips the dimension
    comparison for it."""
    if str(path).lower().endswith(".exr"):
        try:
            import OpenEXR
            f = OpenEXR.InputFile(path)
            try:
                dw = f.header()["dataWindow"]
                return (dw.max.x - dw.min.x + 1,
                        dw.max.y - dw.min.y + 1)
            finally:
                f.close()
        except ImportError:
            # No OpenEXR: verify the EXR magic number at least.
            try:
                with open(path, "rb") as fh:
                    magic = fh.read(4)
            except OSError:
                return None
            return (-1, -1) if magic == b"\x76\x2f\x31\x01" else None
        except Exception:
            return None
    try:
        import cv2
        img = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
    except Exception:
        return None
    if img is None or img.size == 0:
        return None
    return int(img.shape[1]), int(img.shape[0])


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
    # Extra stale managed frames: a previous longer/different job's
    # frames beyond this manifest's count (or in a dropped pass
    # folder / wrong format) sitting beside the claimed outputs
    # make hosts read a chimera sequence. Their presence is a
    # resume miss (regeneration cleans them at publish), never a
    # silent "already complete". relit/ is excluded: relight
    # output legitimately coexists with the generate job.
    expected_set = set(expected)
    stale = []
    frame_re = re.compile(r"^frame_(\d+)\.(png|jpg|jpeg|tif|tiff|exr)$",
                          re.IGNORECASE)
    for sub in list(ALL_PASSES) + ["exr"]:
        folder = os.path.join(out_dir, sub)
        if not os.path.isdir(folder):
            continue
        for fn in sorted(os.listdir(folder)):
            m = frame_re.match(fn)
            if not m:
                continue
            rel = os.path.join(sub, fn)
            if rel not in expected_set:
                stale.append((rel, int(m.group(1))))
    if stale:
        beyond = [rel for rel, idx in stale if idx >= frames]
        shown = ", ".join(rel for rel, _ in stale[:4])
        detail = (f" beyond the manifest's {frames}-frame count"
                  if beyond else " not claimed by the manifest")
        return None, (f"previous job folder holds {len(stale)} "
                      f"stale managed frame(s){detail} (e.g. "
                      f"{shown}) — regenerating so hosts never read "
                      "a mixed sequence")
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
    # Decode-check the first/last sequence frame of each pass
    # against the manifest resolution: existence + non-zero size
    # (the old check) resumed jobs whose frames were corrupt
    # (truncated encode, disk damage) or the wrong dimensions
    # (a different job's frames under this manifest). Only when
    # the manifest declares a resolution -- every real job does;
    # pre-resolution manifests have nothing to verify against.
    resolution = manifest.get("resolution")
    if resolution is not None:
        if (not isinstance(resolution, (list, tuple))
                or len(resolution) != 2
                or not all(_is_int(v) and v > 0
                           for v in resolution)):
            return None, ("previous manifest's resolution record "
                          f"is corrupt ({resolution!r})")
        want_w, want_h = int(resolution[0]), int(resolution[1])
        seq_rels = [rel for rel in expected
                    if os.path.dirname(rel)]
        check_rels = []
        by_dir = {}
        for rel in seq_rels:
            by_dir.setdefault(os.path.dirname(rel), []).append(rel)
        for rels in by_dir.values():
            check_rels.append(rels[0])
            if len(rels) > 1:
                check_rels.append(rels[-1])
        for rel in check_rels:
            path = os.path.join(out_dir, rel)
            dims = _sequence_frame_dims(path)
            if dims is None:
                return None, (f"previous job frame {rel} is "
                              "corrupt/undecodable — regenerating "
                              "instead of resuming a broken "
                              "sequence")
            if dims != (-1, -1) and dims != (want_w, want_h):
                return None, (f"previous job frame {rel} is "
                              f"{dims[0]}x{dims[1]}, not the "
                              f"manifest's {want_w}x{want_h} — "
                              "regenerating")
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
                f"{LITE_PASSES} -- re-run with --profile gpu, or "
                f"drop {blocked} from --passes")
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


# Mean absolute source-frame difference above which a frame is a
# scene cut for alpha smoothing. A hard cut changes most pixels
# strongly; ordinary motion/camera moves stay well under this.
ALPHA_SCENE_CUT_THRESHOLD = 0.30


def _smooth_alpha(alphas, weight_prev: float = 0.35, frames=None,
                  info=None):
    """Light exponential temporal smoothing for video mattes.

    Resets at scene cuts: blending the previous shot's matte into
    the first frame of a new shot ghosts the old subject into it.
    A cut is a large mean absolute difference between consecutive
    source ``frames`` (when given; otherwise between the alphas
    themselves at a stricter threshold, since a subject entering
    frame also moves the matte). Cut frame indices are recorded
    in ``info["scene_cuts"]`` for provenance."""
    out = []
    prev = None
    prev_frame = None
    cuts = []
    for i, a in enumerate(alphas):
        frame = frames[i] if frames is not None and i < len(frames) \
            else None
        is_cut = False
        if prev is not None and prev.shape == a.shape:
            if frame is not None and prev_frame is not None \
                    and frame.shape == prev_frame.shape:
                diff = float(np.mean(np.abs(
                    np.asarray(frame, dtype=np.float32)
                    - np.asarray(prev_frame, dtype=np.float32))))
                is_cut = diff > ALPHA_SCENE_CUT_THRESHOLD
            else:
                diff = float(np.mean(np.abs(
                    np.asarray(a, dtype=np.float32)
                    - np.asarray(prev, dtype=np.float32))))
                is_cut = diff > 0.60
            if is_cut:
                cuts.append(i)
            else:
                a = (1 - weight_prev) * a + weight_prev * prev
        out.append(a)
        prev = a
        prev_frame = frame
    if info is not None:
        info["scene_cuts"] = cuts
        info["weight_prev"] = weight_prev
        info["scene_cut_threshold"] = ALPHA_SCENE_CUT_THRESHOLD
    return out


def _temporal_note(n, smooth_info):
    """Provenance suffix for alpha temporal smoothing + cuts."""
    if n <= 1:
        return ""
    cuts = (smooth_info or {}).get("scene_cuts") or []
    note = ", light temporal smoothing (resets at scene cuts"
    if cuts:
        shown = ", ".join(str(c) for c in cuts[:12])
        note += f": frame{'s' if len(cuts) != 1 else ''} {shown}"
        if len(cuts) > 12:
            note += f" and {len(cuts) - 12} more"
    return note + ")"


def generate(frames, profile: str = "lite", passes=None,
            alpha_quality=None, marigold_steps: int = 0,
            speed_profile: str = "balanced", alpha_size: int = 0,
            depth_size: int = 0,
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
    eff = speed_mod.resolve(speed_profile,
                            alpha_quality=alpha_quality,
                            alpha_size=alpha_size,
                            depth_size=depth_size,
                            marigold_steps=marigold_steps)
    alpha_quality = eff["alpha_quality"]
    marigold_steps = eff["marigold_steps"]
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
    # Depth Anything only when something consumes its depth: the
    # depth/ao passes, or a lite normal (derived from depth). A gpu
    # normal comes from Marigold, so a gpu normal-only job must not
    # run (or download, or wait on) the Depth Anything stage at all.
    needs_depth = (any(p in passes for p in ("depth", "ao"))
                   or ("normal" in passes and profile != "gpu"))
    _stages = []
    if needs_depth:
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

    # Held-frame reuse (anime holds one drawing 2-3 frames; the
    # EZFrames benchmark's core speed trick): compute the hold mask
    # ONCE per job, every stage reuses it. Quality reuses only
    # pixel-exact holds (zero quality loss); faster profiles allow
    # a tiny grain/compression tolerance. A held frame's pass is
    # identical by construction, so re-running the model on it is
    # pure waste -- on held anime this is the largest honest win.
    _hold_threshold = float(eff.get("hold_threshold") or 0.0)
    hold_mask = [False] * n
    # Compare against the last NON-held frame (the anchor whose pass
    # is reused), so slow drift cannot chain holds indefinitely.
    # Full-frame per-channel metric (speed.is_held): the old sparse
    # channel-averaged signature froze small unsampled motion (a
    # mouth between grid points) and equal-mean colour swaps.
    _anchor = None
    for _i, _frame in enumerate(frames):
        if _anchor is not None and speed_mod.is_held(
                _anchor, _frame, _hold_threshold):
            hold_mask[_i] = True
        else:
            _anchor = _frame
    hold_count = sum(hold_mask)
    if hold_count:
        provenance["hold_frames"] = (
            f"{hold_count}/{n} held frames reuse the previous "
            f"frame's pass (threshold {_hold_threshold:g}"
            + (", exact only" if _hold_threshold == 0 else "")
            + ")")

    def run_stage(name, label, fn):
        idx = _stage_idx.get(name, 0)
        total_stages = max(1, len(_stages))
        start = time.monotonic()
        out = []
        prev_out = None
        skipped = 0
        for i, frame in enumerate(frames):
            # Held frame: reuse the previous frame's pass instead
            # of re-running the model (mask computed once above).
            if hold_mask[i] and prev_out is not None:
                _check_cancel(cancel_event,
                              f"{label} frame {i + 1}/{n}")
                out.append(prev_out.copy() if hasattr(
                    prev_out, "copy") else prev_out)
                skipped += 1
                continue
            _check_cancel(cancel_event, f"{label} frame {i + 1}/{n}")
            done_frac = (idx + i / max(1, n)) / total_stages
            elapsed = time.monotonic() - start
            eta = (elapsed / i * (n - i)) if i else None
            eta_txt = f" · ~{eta:.0f}s left in stage" if eta else ""
            say(f"{label} — frame {i + 1}/{n} · {elapsed:.0f}s elapsed"
                f"{eta_txt}", 0.05 + 0.9 * done_frac)
            # Heartbeat: one long frame (alpha 1024) used to freeze
            # the bar for its whole inference. Emit elapsed/ETA
            # every 2s inside the frame; fraction creeps within
            # this frame's slice, never past it.
            stop_hb = threading.Event()
            frame_start = time.monotonic()
            def _heartbeat():
                while not stop_hb.wait(2.0):
                    el = time.monotonic() - start
                    in_frame = time.monotonic() - frame_start
                    creep = min(0.9, in_frame / 30.0)
                    frac = (idx + (i + creep) / max(1, n)) / total_stages
                    say(f"{label} — frame {i + 1}/{n} · "
                        f"{el:.0f}s elapsed · still working on "
                        f"this frame ({in_frame:.0f}s)",
                        0.05 + 0.9 * frac)
            hb = threading.Thread(target=_heartbeat, daemon=True)
            hb.start()
            try:
                result = fn(frame)
                out.append(result)
                prev_out = result
            finally:
                stop_hb.set()
        if skipped:
            provenance.setdefault("hold_frame_reuse", {})[name] = \
                f"{skipped}/{n} held frames reused the previous " \
                "frame's pass"
            if eff.get("skip_duplicates"):
                provenance.setdefault(
                    "ultra_duplicate_skip", {})[name] = \
                    f"{skipped}/{n} near-duplicate frames reused " \
                    "the previous frame's pass (ultra profile)"
        say(f"{label} — done ({n} frame{'s' if n != 1 else ''}, "
            f"{time.monotonic() - start:.0f}s"
            + (f", {skipped} duplicates reused" if skipped else "")
            + ")",
            0.05 + 0.9 * (idx + 1) / total_stages)
        return out

    device_info = {"requested": device}

    # ---- AI passes, frame by frame -------------------------------------
    from .backends import DepthAnythingOnnx, BiRefNetOnnx
    raw_depths = None
    if needs_depth:
        depth_model = DepthAnythingOnnx(device=device,
                                       size=eff["depth_size"])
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
            # A held frame reuses the anchor's alpha, but its source
            # pass must be THIS frame despilled, not the anchor's --
            # the keying math is cheap, so recompute it per held
            # frame instead of freezing the source pass too.
            for _i in range(n):
                if hold_mask[_i]:
                    despilled[_i] = keying.chroma_key(
                        frames[_i], key=key_color,
                        similarity=key_similarity,
                        smoothness=key_smoothness)[1]
            smooth_info = {}
            if n > 1:
                alphas = _smooth_alpha(alphas, frames=frames,
                                       info=smooth_info)
                provenance["alpha_temporal"] = smooth_info
            provenance["alpha"] = (
                f"chroma key (classic RGB-distance key, no model): "
                f"key={key_color}, similarity={key_similarity}, "
                f"smoothness={key_smoothness}"
                + _temporal_note(n, smooth_info))
            provenance["source"] = ("input frame, despilled "
                                    "(chroma key spill removal)")
        elif alpha_backend == "birefnet":
            alpha_model = BiRefNetOnnx(quality=alpha_quality,
                                       device=device,
                                       size=eff["alpha_size"])
            device_info["onnx_alpha"] = alpha_model.device_info
            alphas = run_stage(
                "alpha",
                f"Alpha: BiRefNet {'1024 quality' if alpha_quality else '512'} "
                f"(ONNX {alpha_model.device_info['provider']})",
                alpha_model.alpha)
            smooth_info = {}
            if n > 1:
                alphas = _smooth_alpha(alphas, frames=frames,
                                       info=smooth_info)
                provenance["alpha_temporal"] = smooth_info
            provenance["alpha"] = (
                "model: ZhengPeng7/BiRefNet (MIT), "
                + ("1024 quality" if alpha_quality else "512")
                + f", ONNX {alpha_model.device_info['provider']}"
                + _temporal_note(n, smooth_info))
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
            seed = getattr(marigold, "seed", None)
            provenance["marigold_seed"] = seed
            _seed_note = f", seed {seed}" if seed is not None else ""
            provenance["basecolor"] = "model: prs-eth/marigold-iid-appearance-v1-1 (RAIL++-M)" + _seed_note
            provenance["roughness"] = "model: prs-eth/marigold-iid-appearance-v1-1 (RAIL++-M)" + _seed_note
            provenance["metallic"] = "model: prs-eth/marigold-iid-appearance-v1-1 (RAIL++-M)" + _seed_note
        if need_normals:
            normals_model = run_stage(
                "normals",
                f"Normals: Marigold Normals (torch {marigold.device})",
                lambda f: marigold.normals(f, steps=marigold_steps))
            marigold.free_normals()
            seed = getattr(marigold, "seed", None)
            provenance["marigold_seed"] = seed
            provenance["normal"] = (
                "model: prs-eth/marigold-normals-v1-1 (RAIL++-M)"
                + (f", seed {seed}" if seed is not None else ""))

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
                # F0 is linear; the pass file stores it sRGB-encoded
                # (like basecolor) and relight linearizes on read.
                # Mixing in sRGB space stored dielectric 0.04 raw,
                # which linearized to 0.003 -- a job WITH this pass
                # rendered ~13x weaker specular than the same job
                # deriving F0 in relight.
                d["specular"] = geometry.linear_to_srgb(
                    geometry.specular_f0(
                        geometry.srgb_to_linear(intrinsics[i]["albedo"]),
                        intrinsics[i]["metallic"]))
                provenance["specular"] = (
                    "derived: PBR F0 = mix(0.04, linear basecolor, "
                    "metallic), stored sRGB-encoded")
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
    provenance["app_version"] = APP_VERSION
    provenance["devices"] = device_info
    provenance["speed"] = eff
    return results, provenance


def _apply_normalcrafter(per_frame, frames, input_path, fps,
                         trimmed, backend, normal_format="opengl",
                         progress=None, fallback_provenance=""):
    """Replace normals with NormalCrafter's; return provenance text.

    Truth rules: output is staged in a temp folder, never written
    into the live job folder (a failed/cancelled NC run used to
    leave normalcrafter_out/ inside the previous job); a trimmed
    job feeds NC a staged clip of exactly the decoded (trimmed /
    downscaled) frames instead of the whole source file, so its
    frames align with the job; and the full-replacement claim
    requires an EXACT frame-count match -- extra or missing
    frames are named in provenance and warned, never rounded up
    to "temporally consistent video normals" for the sequence.
    """
    import cv2
    if progress:
        progress("Normals: NormalCrafter (video diffusion, GPU)")
    with tempfile.TemporaryDirectory(
            prefix="amvfx_normalcrafter_") as staging:
        video_for_nc = input_path
        if trimmed:
            # Honour the trim/max_frames/max_width exactly: stage
            # the decoded frames as the clip NC sees.
            video_for_nc = os.path.join(staging, "trimmed_input.mp4")
            h, w = frames[0].shape[:2]
            writer = cv2.VideoWriter(
                video_for_nc,
                cv2.VideoWriter_fourcc(*"mp4v"),
                float(fps) if fps and fps > 0 else 24.0, (w, h))
            if not writer.isOpened():
                raise RuntimeError(
                    "could not stage the trimmed clip for "
                    "NormalCrafter (mp4v VideoWriter unavailable) "
                    "— run without trim/max_frames/max_width, or "
                    "use normal_backend='auto'")
            try:
                for frame in frames:
                    bgr = cv2.cvtColor(
                        io_utils.to_uint8(frame), cv2.COLOR_RGB2BGR)
                    writer.write(bgr)
            finally:
                writer.release()
        pngs = backend.normals_for_video(video_for_nc, staging)
        replaced = 0
        for i, d in enumerate(per_frame):
            if i < len(pngs):
                img = cv2.imread(pngs[i], cv2.IMREAD_COLOR)
                if img is not None:
                    img = cv2.cvtColor(
                        img, cv2.COLOR_BGR2RGB).astype(np.float32) \
                        / 255.0
                    if img.shape[:2] != frames[i].shape[:2]:
                        img = cv2.resize(
                            img, (frames[i].shape[1],
                                  frames[i].shape[0]))
                    if normal_format != "opengl":
                        img = geometry.convert_normal_format(
                            img, normal_format)
                    d["normal"] = img
                    replaced += 1
    total = len(per_frame)
    if len(pngs) == total and replaced == total:
        return ("model: NormalCrafter (ICCV 2025, MIT code / "
                "Apache-2.0-tagged weights), temporally consistent "
                "video normals")
    if progress:
        if replaced:
            progress(
                f"Warning: NormalCrafter produced {len(pngs)} "
                f"normal frame(s) for a {total}-frame job "
                f"({replaced} readable/replaced) — frame-count "
                "mismatch, provenance records the partial "
                "replacement")
        else:
            progress("Warning: NormalCrafter produced no readable "
                     "normals; keeping the generated normal pass")
    if replaced:
        return (f"model: NormalCrafter on {replaced}/{total} "
                f"frames (produced {len(pngs)}), remaining "
                "frames: " + (fallback_provenance
                               or "depth-derived"))
    return fallback_provenance or "derived: screen-space gradient of the depth pass"


def run(input_path: str, out_dir: str, profile: str = "lite", passes=None,
        alpha_quality=None, marigold_steps: int = 0,
        speed_profile: str = "balanced", alpha_size: int = 0,
        depth_size: int = 0, encode_preset: str = "",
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
    eff = speed_mod.resolve(speed_profile,
                            alpha_quality=alpha_quality,
                            alpha_size=alpha_size,
                            depth_size=depth_size,
                            marigold_steps=marigold_steps,
                            encode_preset=encode_preset)
    alpha_quality = eff["alpha_quality"]
    marigold_steps = eff["marigold_steps"]
    if eff.get("max_width_cap") and not max_width:
        # Ultra caps processing width (labelled in progress +
        # manifest via speed_settings); explicit max_width wins.
        max_width = eff["max_width_cap"]
        if progress:
            progress(f"Ultra Fast: processing width capped at "
                     f"{max_width}px (set max width to override)")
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
    # Input inside the (resolved) output folder: overwrite cleaning
    # / publishing could delete or replace the input itself (an
    # input named like a managed output, or nested in a pass
    # folder). Refuse before resume, decode, or any model work --
    # checked against the actual folder that will be written, so a
    # 'version' sibling that does not contain the input is fine.
    from . import preflight as _preflight_in
    if _preflight_in.input_inside_output(input_path, out_dir):
        raise ValueError(
            f"input {input_path!r} is inside the output folder "
            f"{out_dir!r} — generating there could overwrite/delete "
            "the input itself; move the input out of the output "
            "folder, or choose an output folder that does not "
            "contain the input")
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
        export_fps=export_fps, device=device, speed_settings=eff)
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
    # NormalCrafter availability BEFORE decode/generate: it used
    # to surface only after the full generate burned minutes, when
    # normals_for_video finally raised. (After the resume check: a
    # verified-complete job needs no GPU to reuse.)
    if normal_backend == "normalcrafter":
        from .backends import NormalCrafterBackend
        reason = NormalCrafterBackend().availability_reason()
        if reason:
            raise RuntimeError(reason)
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
            output=om, normal_backend=normal_backend)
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

    def _decode_progress(msg, fraction=None):
        if not progress:
            return
        # Decode owns 0.04-0.05; generate stages start at 0.05.
        mapped = 0.04 + 0.01 * fraction if fraction is not None \
            else 0.04
        try:
            progress(msg, mapped)
        except TypeError:
            progress(msg)

    if is_video:
        try:
            frames, fps = io_utils.extract_frames(
                input_path, max_frames, max_width, start_frame,
                end_frame, info=decode_info,
                progress=_decode_progress,
                cancel_event=cancel_event)
        except io_utils.DecodeCancelled as exc:
            raise CancelledError(str(exc)) from exc
    else:
        frames, fps = [io_utils.load_image(input_path, max_width)], 24.0
        try:
            decode_info["image_probe"] = io_utils.probe_image(
                input_path)
        except RuntimeError:
            pass  # load_image already succeeded; probe is advisory
    if not frames:
        raise RuntimeError("No frames decoded from input")
    decode_warnings = []
    # Decoded-count shortfall vs the container/trim expectation.
    decode_warnings.extend(decode_info.get("warnings") or [])
    # Input fidelity (audio/alpha/HDR/EXIF): preflight already
    # warned when it probed; only add what it did not say, so the
    # manifest/progress never double-warn the same loss.
    _preflight_warnings = set(preflight_report.get("warnings") or [])
    if is_video:
        fidelity = ((preflight_report.get("info") or {})
                    .get("input_fidelity"))
        if not fidelity:
            fidelity = io_utils.probe_video_fidelity(input_path)
        decode_info["fidelity"] = fidelity
        for warning in fidelity.get("warnings") or []:
            if warning not in _preflight_warnings:
                decode_warnings.append(warning)
    else:
        probe = decode_info.get("image_probe") or {}
        if probe.get("alpha_nonopaque"):
            warning = ("input image has a non-opaque embedded "
                       "alpha channel — decode drops it; the "
                       "source pass is opaque and the alpha pass "
                       "comes from the selected alpha backend, "
                       "not the file")
            if warning not in _preflight_warnings:
                decode_warnings.append(warning)
        if probe.get("exif_orientation") not in (None, 1):
            warning = (f"EXIF orientation "
                       f"{probe['exif_orientation']} applied — "
                       f"the job generates at the displayed "
                       f"{frames[0].shape[1]}x{frames[0].shape[0]}"
                       ", not the stored pixel order")
            if not any(w.startswith("EXIF orientation")
                       for w in _preflight_warnings):
                decode_warnings.append(warning)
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
                                     speed_profile=speed_profile,
                                     alpha_size=alpha_size,
                                     depth_size=depth_size,
                                     normal_format=normal_format,
                                     alpha_backend=alpha_backend,
                                     key_color=key_color,
                                     key_similarity=key_similarity,
                                     key_smoothness=key_smoothness,
                                     device=device,
                                     cancel_event=cancel_event,
                                     progress=progress)
    # Optional: replace normals with NormalCrafter's temporally
    # consistent video normals (GPU machines only; upstream repo
    # clone required). Availability was checked before generate;
    # output stages in temp, never the live job folder.
    if normal_backend == "normalcrafter":
        from .backends import NormalCrafterBackend
        provenance["normal"] = _apply_normalcrafter(
            per_frame, frames, input_path, fps,
            trimmed=bool(start_frame or end_frame or max_frames
                         or max_width),
            backend=NormalCrafterBackend(),
            normal_format=normal_format, progress=progress,
            fallback_provenance=provenance.get("normal", ""))
    os.makedirs(out_dir, exist_ok=True)
    # Atomic publish (v0.139.0): exports build in a staging folder
    # inside the job folder and replace the previous job only after
    # every primary file is verified on disk. Before this, the old
    # job was cleaned at export start, so a cancel/failure mid-export
    # destroyed the previous complete job and left partial files.
    staging = tempfile.mkdtemp(dir=out_dir, prefix=".amvfx_export_")
    previous_job = os.path.isfile(os.path.join(out_dir, "manifest.json"))
    removed_stale = []
    stale_warnings = []
    try:
        produced = [p for p in per_frame[0].keys()]
        for warning in om["warnings"]:
            if progress:
                progress(f"Warning: {warning}")
        seq_ext = io_utils.IMAGE_FORMATS[image_format]
        # Export progress + cancel, per frame: generate reports up
        # to 0.95, export owns 0.95-0.97 (preset previews follow at
        # 0.97 on desktop), fractions only ever move forward, and
        # cancel is checked before every frame write -- a long
        # sequence/video-temp/EXR export used to emit nothing and
        # ignore cancel until the next pass (or publish).
        exr_wanted = om["mode"] == "exr" or om["exr_companion"]
        exr_available = io_utils.has_exr() if exr_wanted else False
        export_total = 0
        if om["mode"] in ("sequence", "video"):
            export_total += len(produced) * len(per_frame)
        if exr_wanted and exr_available:
            export_total += len(per_frame)
        export_done = [0]

        def export_progress(msg):
            if not progress:
                return
            fraction = 0.95 + 0.02 * (
                export_done[0] / export_total if export_total else 1.0)
            try:
                progress(msg, fraction)
            except TypeError:
                progress(msg)

        def export_frame_done(msg):
            export_done[0] += 1
            export_progress(msg)

        export_progress(
            f"Exporting {om['mode']} output — "
            f"{len(per_frame)} frame"
            f"{'s' if len(per_frame) != 1 else ''}, "
            f"{len(produced)} pass"
            f"{'es' if len(produced) != 1 else ''}")
        if om["mode"] == "sequence":
            for pname in produced:
                pdir = os.path.join(staging, pname)
                for i, d in enumerate(per_frame):
                    _check_cancel(
                        cancel_event,
                        f"exporting {pname} sequence frame "
                        f"{i + 1}/{len(per_frame)}")
                    # Exactly one sequence in the chosen format. The old
                    # PNG mirror next to JPEG/TIFF was a second exported
                    # sequence; relight now reads jpg/tif directly.
                    io_utils.save_image(
                        os.path.join(pdir, f"frame_{i:04d}{seq_ext}"),
                        d[pname], image_format)
                    export_frame_done(
                        f"Exporting {pname} sequence — frame "
                        f"{i + 1}/{len(per_frame)}")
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
                        _check_cancel(
                            cancel_event,
                            f"exporting {pname} video frames "
                            f"{i + 1}/{len(per_frame)}")
                        io_utils.save_png(
                            os.path.join(pdir, f"frame_{i:04d}.png"),
                            d[pname])
                        export_frame_done(
                            f"Exporting {pname} video frames — "
                            f"frame {i + 1}/{len(per_frame)}")
                    _check_cancel(cancel_event,
                                  f"encoding {pname} video")
                    out_name = f"{pname}.{video_container}"
                    export_progress(f"Encoding {out_name}…")
                    ok = io_utils.encode_video(
                        pdir, os.path.join(staging, out_name),
                        effective_fps, video_container, video_codec,
                        video_crf, preset=eff["encode_preset"])
                    _check_cancel(cancel_event,
                                  f"encoding {pname} video")
                    if ok:
                        video_files.append(out_name)
                        export_progress(f"Encoded {out_name}")
                    elif progress:
                        progress(f"Warning: could not encode {out_name}: "
                                 f"{io_utils.last_encode_error()}")
        exr_written = False
        if exr_wanted and exr_available:
            exr_dir = os.path.join(staging, "exr")
            for i, d in enumerate(per_frame):
                _check_cancel(cancel_event,
                              f"exporting EXR frame "
                              f"{i + 1}/{len(per_frame)}")
                io_utils.write_multilayer_exr(
                    os.path.join(exr_dir, f"frame_{i:04d}.exr"), d)
                export_frame_done(
                    f"Exporting EXR — frame {i + 1}/{len(per_frame)}")
            exr_written = True
        elif exr_wanted and progress:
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
                out_dir, ALL_PASSES, warnings=stale_warnings)
            if removed_stale and progress:
                progress(f"Replaced previous job in {out_dir}: removed "
                         f"{len(removed_stale)} stale managed file(s)")
            for warning in stale_warnings:
                if progress:
                    progress(f"Warning: {warning}")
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
        "app_version": APP_VERSION,
        "marigold_seed": provenance.get("marigold_seed"),
        "input": os.path.basename(input_path),
        "kind": "video" if is_video else "image",
        "frames": len(frames),
        # fps = effective playback rate (export rate when set);
        # source_fps keeps provenance. Consumers time by fps.
        "fps": effective_fps,
        "source_fps": float(fps),
        "input_decode": decode_info,
        "warnings": decode_warnings + stale_warnings,
        "resolution": [int(frames[0].shape[1]), int(frames[0].shape[0])],
        "profile": profile,
        "device": device,
        "devices": provenance.get("devices", {"requested": device}),
        "alpha_quality": bool(alpha_quality),
        "speed": eff,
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
        "provenance": {**{k: provenance.get(k, "")
                           for k in produced},
                       **({"alpha_temporal":
                           provenance["alpha_temporal"]}
                          if "alpha_temporal" in provenance
                          else {})},
        "output_dir": out_dir,
        "exports": {"output_mode": om["mode"],
                    "collision_policy": collision_policy,
                    "requested_output_dir": requested_out_dir,
                    "job_folder": naming.folder_name(out_dir),
                    "stale_files_removed": len(removed_stale),
                    "stale_file_warnings": stale_warnings,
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
