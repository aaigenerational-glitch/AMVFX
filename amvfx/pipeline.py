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

from . import (__version__ as APP_VERSION, contact_sheet, devices,
               geometry, io_utils, naming, output_module,
               speed as speed_mod)

class CancelledError(RuntimeError):
    """A generate/run was cancelled cooperatively (per-frame check).

    Raised instead of returning partial results, so callers never
    mistake a cancelled job for a finished one; no manifest is written
    for a cancelled run.
    """


# Depth polarity: internal depth is ALWAYS disparity-style
# 1 = near (normal/AO/relight derive from it). The exported depth
# pass may flip to near-black for hosts that expect 0 = near;
# that flip touches the exported pass only, never internal depth.
DEPTH_POLARITIES = ("near-white", "near-black")
DEPTH_CONVENTIONS = {
    "near-white": "white-near (1=near)",
    "near-black": "black-near (0=near, 1=far)",
}


def validate_depth_polarity(value):
    """Normalised depth polarity; None/absent = near-white default."""
    if value is None:
        return "near-white"
    if isinstance(value, str) and value.strip().lower() in DEPTH_POLARITIES:
        return value.strip().lower()
    raise ValueError(
        f"depth_polarity must be one of {DEPTH_POLARITIES}, "
        f"got {value!r}")


def depth_convention(polarity):
    return DEPTH_CONVENTIONS[validate_depth_polarity(polarity)]


def apply_depth_polarity(depth, polarity):
    """Exported depth pass for ``polarity`` from internal 1=near depth.

    near-white returns the internal array unchanged; near-black
    returns 1-depth (a new array -- internal depth is never
    mutated, so normal/AO derived from it cannot flip)."""
    if validate_depth_polarity(polarity) == "near-white":
        return depth
    return (1.0 - np.clip(np.asarray(depth, dtype=np.float32),
                          0.0, 1.0)).astype(np.float32)


def internal_depth(depth, polarity):
    """Internal 1=near depth from an exported pass of ``polarity``.

    The inverse of apply_depth_polarity (the flip is its own
    inverse): relight/stage read a near-black job's depth back to
    1=near instead of silently relighting inside-out."""
    return apply_depth_polarity(depth, polarity)


# Alpha source: where the alpha pass comes from.
#   auto   -- input when a still carries a non-opaque embedded
#             alpha (a real matte; a fully opaque RGBA channel is
#             not a matte, so auto falls through), else the legacy
#             alpha_backend (chroma stays chroma, else model)
#   input  -- passthrough of the still's embedded alpha, no model
#   model  -- BiRefNet matte (alpha_backend="birefnet")
#   chroma -- classic green/blue key (alpha_backend="chroma")
# A non-auto alpha_source wins over alpha_backend (the CLI refuses
# an explicitly conflicting pair instead of picking silently).
ALPHA_SOURCES = ("auto", "input", "model", "chroma")
ALPHA_SOURCE_EFFECTIVE = ("input", "model", "chroma")
_ALPHA_BACKEND_FOR = {"input": "input", "model": "birefnet",
                      "chroma": "chroma"}


def validate_alpha_source(value):
    """Normalised alpha source; None/absent = auto default."""
    if value is None:
        return "auto"
    if isinstance(value, str) \
            and value.strip().lower() in ALPHA_SOURCES:
        return value.strip().lower()
    raise ValueError(
        f"alpha_source must be one of {ALPHA_SOURCES}, "
        f"got {value!r}")


def resolve_alpha_source(alpha_source="auto",
                         alpha_backend="birefnet",
                         has_alpha_channel=None,
                         alpha_nonopaque=None, is_video=False):
    """Effective alpha source: "input" | "model" | "chroma".

    ``has_alpha_channel``/``alpha_nonopaque`` describe the input
    still (None = unknown, e.g. a fingerprint computed before the
    file is probed: auto then resolves to the backend, and the
    caller that knows the file passes the effective value in).
    Explicit input on video, or on a still with no alpha channel,
    is refused with the fix named -- silently substituting a model
    matte for the passthrough the user asked for would be a lie,
    and video decode drops embedded alpha entirely."""
    requested = validate_alpha_source(alpha_source)
    if requested == "input":
        if is_video:
            raise ValueError(
                "alpha_source=input passes a still's embedded "
                "alpha through, but video decode drops embedded "
                "alpha -- choose alpha_source=auto/model/chroma "
                "for video, or export an RGBA still / image "
                "sequence and generate from that")
        if has_alpha_channel is False:
            raise ValueError(
                "alpha_source=input needs a still with an "
                "embedded alpha channel, but this input has "
                "none -- choose alpha_source=auto/model/chroma, "
                "or supply an RGBA still (PNG/TIFF/WebP with "
                "alpha)")
        return "input"
    if requested in ("model", "chroma"):
        return requested
    # auto: a chroma backend was an explicit legacy choice; it
    # wins over an embedded matte the user never asked to use.
    if alpha_backend == "chroma":
        return "chroma"
    if not is_video and has_alpha_channel and alpha_nonopaque:
        return "input"
    return "model"


def resolve_alpha_source_for_input(input_path, alpha_source="auto",
                                   alpha_backend="birefnet"):
    """(effective, info) for a file input, probing a still's alpha.

    Raises the resolve_alpha_source refusals for input+video and
    input+alpha-less still. A missing/undecodable input does NOT
    raise here: preflight owns that error (with its fix), so the
    effective value is the tentative backend resolution and info
    carries probe_error."""
    requested = validate_alpha_source(alpha_source)
    is_video = output_module.is_video_input(input_path)
    info = {"requested": requested, "is_video": bool(is_video),
            "has_alpha_channel": None, "alpha_nonopaque": None}
    if is_video or not os.path.isfile(str(input_path)):
        info["effective"] = resolve_alpha_source(
            requested, alpha_backend, is_video=is_video
            and os.path.isfile(str(input_path)))
        return info["effective"], info
    try:
        probe = io_utils.probe_image(str(input_path))
    except Exception as exc:
        info["probe_error"] = str(exc)
        info["effective"] = resolve_alpha_source(
            requested, alpha_backend)
        return info["effective"], info
    info["has_alpha_channel"] = bool(probe.get("has_alpha"))
    info["alpha_nonopaque"] = bool(probe.get("alpha_nonopaque"))
    info["effective"] = resolve_alpha_source(
        requested, alpha_backend,
        has_alpha_channel=info["has_alpha_channel"],
        alpha_nonopaque=info["alpha_nonopaque"])
    return info["effective"], info


def neutral_fill_transparent(frame, alpha):
    """Composite a frame over neutral mid-grey by its alpha.

    Transparent pixels in an RGBA still often carry garbage RGB
    (black, white, leftover paint); feeding that to depth/alpha/
    intrinsics models invents geometry in the see-through area.
    Opaque pixels are untouched; the source pass keeps the
    original RGB -- this fill is for model stages only."""
    a = np.clip(np.asarray(alpha, dtype=np.float32), 0.0, 1.0)
    return (np.asarray(frame, dtype=np.float32) * a[:, :, None]
            + 0.5 * (1.0 - a[:, :, None])).astype(np.float32)


def _normalise_input_alpha(input_alpha, frames):
    """Per-frame embedded alpha list, or None when not supplied.

    Accepts one HxW (or HxWx1) array for a still, or a list with
    one array per frame. Shape/finiteness are validated here so a
    mismatched matte fails before any model stage, not at export."""
    if input_alpha is None:
        return None
    if isinstance(input_alpha, np.ndarray) \
            and input_alpha.ndim in (2, 3):
        alphas = [input_alpha]
    else:
        try:
            alphas = list(input_alpha)
        except TypeError:
            raise ValueError(
                "input_alpha must be an HxW array or a list of "
                f"them, got {input_alpha!r}") from None
    if len(alphas) != len(frames):
        raise ValueError(
            f"input_alpha has {len(alphas)} frame(s) for "
            f"{len(frames)} input frame(s) -- supply one embedded "
            "alpha per frame, or none")
    out = []
    for i, alpha in enumerate(alphas):
        arr = np.asarray(alpha)
        if arr.ndim == 3 and arr.shape[2] == 1:
            arr = arr[:, :, 0]
        if arr.shape != frames[i].shape[:2]:
            raise ValueError(
                f"input_alpha frame {i} shape {arr.shape} does "
                f"not match frame shape {frames[i].shape[:2]}")
        if arr.dtype.kind == "u":
            arr = arr.astype(np.float32) \
                / float(np.iinfo(arr.dtype).max)
        elif arr.dtype.kind == "f":
            if not np.isfinite(arr).all():
                raise ValueError(
                    f"input_alpha frame {i} contains NaN/inf")
            arr = np.clip(arr, 0.0, 1.0).astype(np.float32)
        else:
            raise ValueError(
                f"input_alpha frame {i} has dtype {arr.dtype} -- "
                "alpha must be float in [0, 1] or uint8/uint16")
        out.append(np.ascontiguousarray(arr, dtype=np.float32))
    return out


def make_hold_report(count, frames, threshold, per_stage_skipped=None,
                     keep_blinks=True):
    """Structured held-frame report for provenance + manifest.

    The reuse used to live only in provenance strings the manifest
    dropped, so a finished job could not say how many frames were
    holds, at what threshold, or which stages skipped work."""
    count = int(count or 0)
    frames = int(frames or 0)
    return {
        "count": count,
        "frames": frames,
        "ratio": round(count / frames, 6) if frames else 0.0,
        "threshold": float(threshold or 0.0),
        # Whether the character-region (keep-blinks) guard decided
        # these holds, so a manifest never implies blink-safe
        # reuse for a job that ran the legacy full-frame guard.
        "keep_blinks": keep_blinks is not False,
        "per_stage_skipped": {
            str(k): int(v)
            for k, v in (per_stage_skipped or {}).items()},
    }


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
                        export_fps, device, speed_settings=None,
                        depth_polarity="near-white",
                        alpha_source="auto",
                        alpha_source_effective=None,
                        settings_in_output_name=False,
                        settings_suffix="",
                        temporal_deflicker=0.0,
                        onnx_provider="auto", onnx_fp16=False, torch_device="auto",
                        output_options=None,
                        model_choices=None):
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
    # Effective alpha source decides the alpha bytes: input
    # passthrough vs model vs chroma are different jobs even at
    # identical sizes, so it is fingerprinted (requested auto and
    # explicit input resolving to the same effective source are
    # the same job). Callers that probed the file pass the
    # effective value; without it auto resolves to the backend.
    if alpha_source_effective is not None:
        if alpha_source_effective not in ALPHA_SOURCE_EFFECTIVE:
            raise ValueError(
                "alpha_source_effective must be one of "
                f"{ALPHA_SOURCE_EFFECTIVE}, "
                f"got {alpha_source_effective!r}")
        alpha_effective = alpha_source_effective
    else:
        alpha_effective = resolve_alpha_source(
            alpha_source, alpha_backend, is_video=is_video)
    chroma = has_alpha and alpha_effective == "chroma"
    birefnet = has_alpha and alpha_effective == "model"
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
    # Temporal deflicker smooths the depth stage (depth/ao and
    # lite normals derived from it) and Marigold normals. It
    # decides nothing on a still, without those passes, or when
    # NormalCrafter replaces the normal pass afterwards, so it
    # canonicalises to None there instead of busting resume.
    deflicker_strength = validate_temporal_deflicker(
        temporal_deflicker)
    deflicker_matters = is_video and (
        depth_stage or (has_normal and profile == "gpu"
                        and normal_backend != "normalcrafter"))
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
        # Held-frame reuse tolerance decides output on video
        # (quality 0.0 exact-only vs balanced 0.0005): omitting
        # it let a balanced job resume a quality job (or the
        # reverse) as "identical" when sizes happened to match.
        "hold_threshold": (speed_in.get("hold_threshold")
                           if model_stage and is_video else None),
        # Keep-blinks decides which frames reuse a pass at any
        # nonzero threshold; at Quality's exact-only 0.0 it can
        # change nothing, so it canonicalises away there (and on
        # stills / model-free jobs, like hold_threshold).
        "keep_blinks": (bool(speed_in.get("keep_blinks", True))
                        if model_stage and is_video
                        and speed_in.get("hold_threshold")
                        else None),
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
            "alpha_backend": (_ALPHA_BACKEND_FOR[alpha_effective]
                              if has_alpha else None),
            "alpha_source": alpha_effective if has_alpha else None,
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
            # Scoped to what can change this mode/codec/format's
            # bytes (a JPEG-quality tweak must not bust resume for
            # a PNG job), int fields normalised by validate_options
            # (jpeg_quality 95.1 and 95.9 write identical bytes).
            "output_options": (
                {k: v for k, v in output_module.scoped_options(
                    output_module.validate_options(
                        output_options, mode=mode,
                        image_format=(image_format
                                      if mode == "sequence"
                                      else None),
                        codec=codec if video else None),
                    mode=mode, image_format=image_format,
                    codec=codec,
                    exr_companion=bool(exr_companion)
                    and mode != "exr").items()
                 if v != output_module.OPTION_DEFAULTS[k]}
                or None),
            # Exported-depth flip decides the depth pass bytes;
            # without a depth pass it decides nothing (canonical
            # None, like the other pass-scoped settings).
            "depth_polarity": (validate_depth_polarity(depth_polarity)
                               if "depth" in chosen_set else None),
            "device": device if model_stage else None,
            # ONNX provider preference + FP16 decide the alpha/depth
            # bytes (different provider/precision, different matte);
            # canonical None when no ONNX stage runs.
            "onnx_provider": (
                devices.validate_provider_preference(onnx_provider)
                if depth_stage or birefnet else None),
            "onnx_fp16": (devices.validate_fp16(onnx_fp16)
                          if depth_stage or birefnet else None),
            "torch_device": (devices.validate_torch_preference(torch_device) if profile=="gpu" else None),
            # Opt-in settings-in-output-name: the suffix is part
            # of the job's identity (a suffixed folder must never
            # resume an unsuffixed job or a different variant),
            # recorded even when the alpha/depth stages it names
            # canonicalise away above for pass subsets.
            "settings_in_output_name":
                bool(settings_in_output_name),
            "settings_suffix": (str(settings_suffix)
                                if settings_in_output_name else ""),
            "temporal_deflicker": (deflicker_strength
                                   if deflicker_matters else None),
            # Per-pass model choice decides pass bytes (alpha
            # 512 vs 1024, Marigold vs derived normal): scoped to
            # chosen passes, canonical None when unchosen.
            "model_choices": (
                {k: model_choices[k] for k in sorted(model_choices)
                 if k in chosen_set} or None)
            if isinstance(model_choices, dict) else None,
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


def _movie_probe(path):
    """(width, height, frame_count) of a pass movie, or None.

    Resume used to accept any non-zero movie file: a header-
    corrupted source.mp4 resumed as "verified complete". Opening
    with OpenCV and reading the first frame proves decodability;
    count is the container's claim (0 = unknown, not a failure).
    """
    try:
        import cv2
        cap = cv2.VideoCapture(str(path))
        try:
            if not cap.isOpened():
                return None
            ok, frame = cap.read()
            if not ok or frame is None or frame.size == 0:
                return None
            try:
                count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
            except Exception:
                count = 0
            return (int(frame.shape[1]), int(frame.shape[0]), count)
        finally:
            cap.release()
    except Exception:
        return None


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
    # A job that reused existing frames via skip_existing cannot
    # claim verified-complete: those frames may predate the job's
    # settings, and nothing in the folder proves otherwise. An
    # identical re-run regenerates (and re-warns if it skips
    # again) instead of resuming possibly-stale content as truth.
    _exports = manifest.get("exports")
    _skipped = manifest.get("skipped_frames")
    if not _is_int(_skipped) and isinstance(_exports, dict):
        _skipped = _exports.get("skipped_frames")
    if _is_int(_skipped) and _skipped > 0:
        return None, (f"previous job reused {_skipped} existing "
                      "frame(s) via skip_existing — they may "
                      "predate its settings, so it is not verified "
                      "complete; regenerating")
    _opts = fingerprint.get("output_options")
    _starting = (_opts.get("starting_frame")
                 if isinstance(_opts, dict) else 0)
    starting_frame = (_starting if _is_int(_starting)
                      and _starting > 0 else 0)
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
                     for p in passes
                     for i in range(starting_frame,
                                    starting_frame + frames)]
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
                     for i in range(starting_frame,
                                    starting_frame + frames)]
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
        beyond = [rel for rel, idx in stale
                  if idx >= starting_frame + frames
                  or idx < starting_frame]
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
    if mode == "video":
        want_res = exports.get("video_resolution")
        for rel in expected:
            probe = _movie_probe(os.path.join(out_dir, rel))
            if probe is None:
                return None, (f"previous job movie {rel} is "
                              "corrupt/undecodable — regenerating "
                              "instead of resuming a broken movie")
            pw, ph, pcount = probe
            if (isinstance(want_res, (list, tuple))
                    and len(want_res) == 2
                    and all(_is_int(v) and v > 0 for v in want_res)
                    and (pw, ph) != (int(want_res[0]),
                                     int(want_res[1]))):
                return None, (f"previous job movie {rel} is "
                              f"{pw}x{ph}, not the manifest's "
                              f"{want_res[0]}x{want_res[1]} — "
                              "regenerating")
            if pcount > 0 and pcount != frames:
                return None, (f"previous job movie {rel} holds "
                              f"{pcount} frames, not the "
                              f"manifest's {frames} — regenerating")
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
            if arr.dtype == np.float32:
                # In place: clip-copying every frame doubled source
                # RAM at generate start (v0.314.0).
                out.append(np.clip(arr, 0.0, 1.0, out=arr))
            else:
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
                     alpha_quality=False, depth_polarity="near-white",
                     alpha_source="auto", onnx_provider="auto",
                     onnx_fp16=False, torch_device="auto"):
    """Validate a generate/run request before any model or file work.

    Returns the normalised pass list. Historically an empty list meant
    "all profile passes", an unknown pass/profile was silently dropped,
    and GPU-only passes requested on lite simply never appeared in the
    output — all three now fail loudly with the fix named, before the
    expensive model passes run.
    """
    devices.validate_device(device)
    devices.validate_provider_preference(onnx_provider)
    devices.validate_fp16(onnx_fp16)
    devices.validate_torch_preference(torch_device)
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
    validate_depth_polarity(depth_polarity)
    validate_alpha_source(alpha_source)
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
# scene cut. A hard cut changes most pixels strongly; ordinary
# motion/camera moves stay well under this. It is deliberately
# orders of magnitude above the held-frame thresholds (<= 0.002):
# a hold is "same drawing", a cut is "different shot" -- the two
# detectors must never agree on a frame.
SCENE_CUT_THRESHOLD = 0.30
ALPHA_SCENE_CUT_THRESHOLD = SCENE_CUT_THRESHOLD


def detect_scene_cuts(frames, threshold=SCENE_CUT_THRESHOLD):
    """Frame indices where a hard cut lands (first frame of the
    new shot), by mean absolute difference from the previous
    frame. Holds (near-identical frames) and ordinary motion stay
    far below ``threshold``; only a shot change crosses it."""
    cuts = []
    prev = None
    for i, frame in enumerate(frames or []):
        arr = np.asarray(frame, dtype=np.float32)
        if prev is not None and arr.shape == prev.shape:
            diff = float(np.mean(np.abs(arr - prev)))
            if diff > float(threshold):
                cuts.append(i)
        prev = arr
    return cuts


def make_scene_cut_report(cuts, frames,
                          threshold=SCENE_CUT_THRESHOLD,
                          hold_threshold=0.0):
    """Structured scene-cut report for provenance + manifest.

    ``alpha_temporal_applied`` / ``alpha_temporal_reset_frames``
    start false/empty and are filled in by generate() only when
    alpha temporal smoothing actually ran -- a source-only or
    passthrough-alpha job records its cuts without claiming a
    smoothing reset that never happened."""
    cuts = [int(c) for c in (cuts or [])]
    return {
        "cuts": cuts,
        "count": len(cuts),
        "frames": int(frames or 0),
        "threshold": float(threshold),
        "hold_threshold": float(hold_threshold or 0.0),
        "alpha_temporal_applied": False,
        "alpha_temporal_reset_frames": [],
    }


def _smooth_alpha(alphas, weight_prev: float = 0.35, frames=None,
                  info=None, scene_cuts=None):
    """Light exponential temporal smoothing for video mattes.

    Resets at scene cuts: blending the previous shot's matte into
    the first frame of a new shot ghosts the old subject into it.
    A cut is a large mean absolute difference between consecutive
    source ``frames`` (when given; otherwise between the alphas
    themselves at a stricter threshold, since a subject entering
    frame also moves the matte). Cut frame indices are recorded
    in ``info["scene_cuts"]`` for provenance. ``scene_cuts`` (the
    job-level detect_scene_cuts list) wins when given, so the
    reset frames are exactly the cuts the manifest records --
    smoothing never resets at an unrecorded frame, or blends
    across a recorded one."""
    out = []
    prev = None
    prev_frame = None
    cuts = []
    known_cuts = (set(int(c) for c in scene_cuts)
                  if scene_cuts is not None else None)
    for i, a in enumerate(alphas):
        frame = frames[i] if frames is not None and i < len(frames) \
            else None
        is_cut = False
        if prev is not None and prev.shape == a.shape:
            if known_cuts is not None:
                is_cut = i in known_cuts
            elif frame is not None and prev_frame is not None \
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


# Temporal deflicker (opt-in): depth/normal models re-estimate
# every frame independently, so a static shot's depth/normal can
# pulse frame to frame even when the drawing does not move.
# Strength is the EMA weight on the previous OUTPUT frame;
# 0 = off (the default -- output is byte-identical to before),
# capped at 0.9 so a frame can never freeze the shot at frame 0.
TEMPORAL_DEFLICKER_MAX = 0.9


def validate_temporal_deflicker(value):
    """Normalised deflicker strength; None/absent = 0 (off).

    Strict like the other numeric settings: a bool or a string
    ("0.5", "false") must never silently switch smoothing on,
    and NaN/inf would poison every blended frame."""
    if value is None:
        return 0.0
    if isinstance(value, bool) or not _is_finite_number(value) \
            or not 0.0 <= float(value) <= TEMPORAL_DEFLICKER_MAX:
        raise ValueError(
            "temporal_deflicker must be a number in "
            f"[0, {TEMPORAL_DEFLICKER_MAX}] (0 = off, the "
            f"default), got {value!r}")
    return float(value)


def _renormalise_normal(normal):
    """Unit-length normals from an EMA-blended encoded normal.

    Blending two unit vectors shrinks the result; without
    renormalising, a deflickered normal pass would shade weaker
    than the model produced. Zero vectors (opposing normals
    cancelling) keep the blended value -- there is no honest
    direction to restore."""
    vec = np.asarray(normal, dtype=np.float32) * 2.0 - 1.0
    length = np.sqrt(np.sum(vec * vec, axis=2, keepdims=True))
    safe = np.where(length > 1e-6, length, 1.0)
    unit = np.where(length > 1e-6, vec / safe, vec)
    return np.clip(unit * 0.5 + 0.5, 0.0, 1.0).astype(np.float32)


def _temporal_deflicker(arrays, strength, scene_cuts=(),
                        hold_mask=(), renormalise_normal=False):
    """EMA temporal smoothing for a depth/normal sequence.

    Resets at scene cuts: the cut frame is its own raw estimate,
    never blended with the previous shot (that would ghost the
    old shot's geometry into the new one). Held frames copy the
    previous OUTPUT exactly and leave the EMA state untouched:
    a hold is the same drawing, so its pass must stay identical
    to the anchor's output instead of drifting toward the raw
    estimate frame by frame. Strength 0 returns copies, so the
    caller can use the result unconditionally."""
    strength = validate_temporal_deflicker(strength)
    cuts = set(int(c) for c in (scene_cuts or []))
    out = []
    prev = None
    for i, arr in enumerate(arrays or []):
        arr = np.asarray(arr, dtype=np.float32)
        if prev is None or strength == 0.0 or i in cuts \
                or arr.shape != prev.shape:
            cur = arr.copy()
        elif i < len(hold_mask or []) and hold_mask[i]:
            cur = prev.copy()
        else:
            cur = ((1.0 - strength) * arr
                   + strength * prev).astype(np.float32)
            if renormalise_normal and cur.ndim == 3 \
                    and cur.shape[2] == 3:
                cur = _renormalise_normal(cur)
        out.append(cur)
        # A held frame must not move the state: prev already
        # equals cur there, so this is a no-op for holds and the
        # reset/blend update everywhere else.
        prev = cur
    return out


def _deflicker_report(strength, smoothed, scene_cuts, hold_mask,
                      frames):
    """Structured deflicker report for provenance + manifest.

    ``applied`` is only true when a pass was actually smoothed
    over more than one frame -- a still, a source-only job, or
    strength 0 records the setting without claiming an effect."""
    strength = validate_temporal_deflicker(strength)
    smoothed = list(smoothed or [])
    return {
        "strength": strength,
        "applied": bool(strength > 0 and smoothed
                        and int(frames or 0) > 1),
        "smoothed": smoothed,
        "reset_frames": [int(c) for c in (scene_cuts or [])],
        "hold_frames": [i for i, held in enumerate(hold_mask or [])
                        if held],
    }


def generate(frames, profile: str = "lite", passes=None,
            alpha_quality=None, marigold_steps: int = 0,
            speed_profile: str = "balanced", alpha_size: int = 0,
            depth_size: int = 0,
            normal_format: str = "opengl", progress=None,
            alpha_backend: str = "birefnet", key_color: str = "green",
            key_similarity: float = 0.25, key_smoothness: float = 0.15,
            device: str = "auto", cancel_event=None,
            depth_polarity: str = "near-white",
            alpha_source: str = "auto", input_alpha=None,
            keep_blinks: bool = True,
            temporal_deflicker: float = 0.0,
            onnx_provider: str = "auto",
            onnx_fp16: bool = False, torch_device: str = "auto",
            checkpoint_dir: str = None,
            checkpoint_key: str = ""):
    """Generate passes for a list of RGB float frames.

    checkpoint_dir/key (v0.314.0): completed model stages are
    saved (float16) under checkpoint_dir keyed by checkpoint_key;
    a retry with the same key resumes finished stages instead of
    re-burning them after an OOM. Stage outputs are held float16
    and ONNX sessions freed between stages, so Quality
    (alpha 1024) fits beside After Effects.

    alpha_source: "auto" (embedded alpha passthrough when
        ``input_alpha`` is a non-opaque matte, else the backend),
        "input" (passthrough, no alpha model), "model" (BiRefNet)
        or "chroma" (classic key). A non-auto source wins over
        alpha_backend. Transparent pixels are neutral-filled
        before every model stage; the source pass keeps the
        original RGB.
    alpha_backend: "birefnet" (AI matte, default) or "chroma" (classic
        green/blue-screen key from amvfx.keying — no model; the source
        pass of a chroma job is the despilled frame, noted in provenance).
    key_color / key_similarity / key_smoothness only apply to "chroma".
    temporal_deflicker: opt-in EMA strength in [0, 0.9] (0 = off)
        smoothing depth (and the lite normal/AO derived from it)
        and Marigold normals across frames, resetting at scene
        cuts and holding held frames exact.
    onnx_provider / onnx_fp16: ONNX provider preference
        (auto/cuda/directml/coreml/cpu) and opt-in FP16 where the
        provider supports it; progress + provenance name the actual
        provider, precision and any fallback.

    Returns (per_frame_passes, provenance) where per_frame_passes is a list
    of dicts pass_name -> float array.
    """
    eff = speed_mod.resolve(speed_profile,
                            alpha_quality=alpha_quality,
                            alpha_size=alpha_size,
                            depth_size=depth_size,
                            marigold_steps=marigold_steps,
                            keep_blinks=keep_blinks)
    alpha_quality = eff["alpha_quality"]
    marigold_steps = eff["marigold_steps"]
    depth_polarity = validate_depth_polarity(depth_polarity)
    alpha_source = validate_alpha_source(alpha_source)
    temporal_deflicker = validate_temporal_deflicker(
        temporal_deflicker)
    passes = validate_request(profile, passes, marigold_steps,
                              normal_format, alpha_backend, key_color,
                              key_similarity, key_smoothness, device,
                              alpha_quality=alpha_quality,
                              depth_polarity=depth_polarity,
                              alpha_source=alpha_source,
                              onnx_provider=onnx_provider,
                              onnx_fp16=onnx_fp16, torch_device=torch_device)
    device = devices.validate_device(device)
    onnx_provider = devices.validate_provider_preference(
        onnx_provider)
    onnx_fp16 = devices.validate_fp16(onnx_fp16)
    normal_format = str(normal_format).lower()
    frames = normalise_frames(frames)
    input_alphas = _normalise_input_alpha(input_alpha, frames)
    alpha_nonopaque = bool(input_alphas) and any(
        float(a.min()) < 0.999 for a in input_alphas)
    alpha_effective = resolve_alpha_source(
        alpha_source, alpha_backend,
        has_alpha_channel=input_alphas is not None,
        alpha_nonopaque=alpha_nonopaque)
    # Model stages see the neutral-filled frame; the source pass
    # (assembly below) keeps the original RGB.
    model_frames = [
        neutral_fill_transparent(frame, input_alphas[i])
        if input_alphas is not None
        and float(input_alphas[i].min()) < 0.999 else frame
        for i, frame in enumerate(frames)]
    _check_cancel(cancel_event, "start")
    provenance = {}
    n = len(frames)

    # ---- memory-frugal stage storage + checkpoint resume (v0.314.0)
    # Stage outputs held float16 (half RAM; assembly converts per
    # frame), ONNX sessions freed between stages, completed
    # stages checkpointed so an OOM retry resumes instead of
    # restarting from frame zero.
    import hashlib as _hashlib
    _ckpt_id = _hashlib.sha256(
        f"{checkpoint_key}|{n}|{frames[0].shape}".encode()
    ).hexdigest()[:16] if checkpoint_dir else ""
    _resumed_stages = []

    def _f16_list(arrays):
        return [np.asarray(a, dtype=np.float16) for a in arrays]

    def _ckpt_path(name):
        return os.path.join(checkpoint_dir,
                            f"{name}_{_ckpt_id}.npz")

    def _ckpt_save(name, arrays_by_key):
        if not checkpoint_dir:
            return
        try:
            os.makedirs(checkpoint_dir, exist_ok=True)
            np.savez(_ckpt_path(name), **{
                k: np.stack([np.asarray(a, dtype=np.float16)
                             for a in v])
                for k, v in arrays_by_key.items()})
        except Exception:
            pass  # checkpoint is an optimisation, never a failure

    def _ckpt_load(name, keys):
        if not checkpoint_dir:
            return None
        try:
            with np.load(_ckpt_path(name)) as data:
                out = {}
                for k in keys:
                    arr = data[k]
                    if arr.shape[0] != n:
                        return None
                    out[k] = [arr[i] for i in range(n)]
            _resumed_stages.append(name)
            say(f"Resume: {name} stage restored from checkpoint "
                f"({n} frames) — not re-running that model")
            return out
        except Exception:
            return None

    def _free_onnx():
        try:
            from .backends import clear_session_cache
            clear_session_cache()
        except Exception:
            pass
        import gc as _gc
        _gc.collect()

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
    if "alpha" in passes and alpha_effective != "input":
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
    for _i, _frame in enumerate(model_frames):
        if _anchor is not None and speed_mod.is_held(
                _anchor, _frame, _hold_threshold,
                keep_blinks=eff["keep_blinks"]):
            hold_mask[_i] = True
        else:
            _anchor = _frame
    hold_count = sum(hold_mask)
    # Structured report from the start (count 0 included): the
    # manifest carries it verbatim, per_stage_skipped fills in as
    # each stage reuses held frames.
    provenance["hold_report"] = make_hold_report(
        hold_count, n, _hold_threshold,
        keep_blinks=eff["keep_blinks"])
    # Scene cuts, detected once per job whatever passes were
    # chosen (they used to exist only inside alpha temporal
    # smoothing, so a depth/source job recorded none and hosts
    # could not split shots). Same model_frames + threshold the
    # alpha smoothing resets on; the report records whether that
    # reset actually applied.
    scene_cuts = detect_scene_cuts(model_frames)
    provenance["scene_cuts"] = scene_cuts
    provenance["scene_cut_report"] = make_scene_cut_report(
        scene_cuts, n, hold_threshold=_hold_threshold)
    if scene_cuts:
        say(f"Scene cuts: {len(scene_cuts)} hard cut(s) at "
            f"frame(s) {', '.join(str(c) for c in scene_cuts[:12])}"
            + (f" and {len(scene_cuts) - 12} more"
               if len(scene_cuts) > 12 else "")
            + " (alpha smoothing resets there)", 0.05)
    if hold_count:
        provenance["hold_frames"] = (
            f"{hold_count}/{n} held frames reuse the previous "
            f"frame's pass (threshold {_hold_threshold:g}"
            + (", exact only" if _hold_threshold == 0
               else ", keep-blinks region guard"
               if eff["keep_blinks"]
               else ", keep-blinks off (full-frame only)")
            + ")")

    def run_stage(name, label, fn):
        idx = _stage_idx.get(name, 0)
        total_stages = max(1, len(_stages))
        start = time.monotonic()
        out = []
        prev_out = None
        skipped = 0
        for i, frame in enumerate(model_frames):
            # Held frame: reuse the previous frame's pass instead
            # of re-running the model (mask computed once above).
            if hold_mask[i] and prev_out is not None:
                _check_cancel(cancel_event,
                              f"{label} frame {i + 1}/{n}")
                # Share, don't copy: held pass is identical by
                # construction; copies multiplied RAM on held
                # anime (v0.314.0). Assembly never mutates stage
                # arrays in place.
                out.append(prev_out)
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
            provenance["hold_report"]["per_stage_skipped"][name] = \
                skipped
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

    device_info = {"requested": device, "torch_preference": devices.validate_torch_preference(torch_device),
                   "provider_preference": onnx_provider,
                   "precision_requested":
                       "fp16" if onnx_fp16 else "fp32"}
    # Only pass the new backend kwargs when they differ from the
    # defaults, so third-party/stub backends with the pre-v0.238.0
    # constructor shape keep working on the default path.
    _onnx_kwargs = {}
    if onnx_provider != "auto" or onnx_fp16:
        _onnx_kwargs = {"provider_preference": onnx_provider,
                        "fp16": onnx_fp16}

    def _onnx_note(model_info):
        """Progress warning naming provider/precision fallbacks."""
        notes = []
        if model_info.get("fallback_reason"):
            notes.append(model_info["fallback_reason"])
        if model_info.get("precision_fallback_reason"):
            notes.append(model_info["precision_fallback_reason"])
        return "; ".join(notes)

    def _onnx_label(model_info):
        return (f"ONNX {model_info.get('provider', '?')}, "
                f"{model_info.get('precision', 'fp32')}")
    deflicker_smoothed = []

    # ---- AI passes, frame by frame -------------------------------------
    from .backends import DepthAnythingOnnx, BiRefNetOnnx
    raw_depths = None
    if needs_depth:
        _loaded = _ckpt_load("depth", ["depth"])
        depth_model = None if _loaded else DepthAnythingOnnx(
            device=device, size=eff["depth_size"], **_onnx_kwargs)
        if depth_model is not None:
            device_info["onnx_depth"] = depth_model.device_info
            _note = _onnx_note(depth_model.device_info)
            if _note:
                say(f"Warning: depth {_note}")
        else:
            device_info["onnx_depth"] = {"resumed_from_checkpoint": True}
        raw_depths = _loaded["depth"] if _loaded else run_stage(
            "depth",
            f"Depth: Depth Anything V2 Small {eff['depth_size']} "
            f"({_onnx_label(depth_model.device_info)}, "
            f"{depth_convention(depth_polarity)})",
            depth_model.raw_depth)
        if temporal_deflicker > 0 and n > 1 and not _loaded:
            # Smooth the RAW depth before clip-wide normalisation
            # (and before normal/AO derive from it), resetting at
            # the recorded scene cuts and holding held frames
            # exact -- see _temporal_deflicker.
            raw_depths = _temporal_deflicker(
                raw_depths, temporal_deflicker,
                scene_cuts=scene_cuts, hold_mask=hold_mask)
            deflicker_smoothed.append("depth")
        raw_depths = _f16_list(raw_depths)
        _ckpt_save("depth", {"depth": raw_depths})
        provenance["depth"] = ("model: depth-anything/Depth-Anything-V2-Small (Apache-2.0), normalized clip-wide, "
                               f"depth size {eff['depth_size']}, "
                               f"{_onnx_label(depth_model.device_info) if depth_model else 'checkpoint'}, "
                               f"exported {depth_convention(depth_polarity)}"
                               + (" (flipped from internal 1=near; "
                                  "normal/AO/relight unaffected)"
                                  if depth_polarity == "near-black"
                                  else "")
                               + (f"; temporal deflicker "
                                  f"{temporal_deflicker:g} (resets "
                                  "at scene cuts, holds exact)"
                                  if "depth" in deflicker_smoothed
                                  else ""))
        del depth_model
        _free_onnx()

    alphas = None
    despilled = None
    if "alpha" in passes:
        if alpha_effective == "input":
            # Passthrough: exact embedded matte, no model, no
            # temporal smoothing (a still has one frame; a
            # programmatic sequence keeps each frame's own matte).
            alphas = [a.copy() for a in input_alphas]
            provenance["alpha"] = (
                "input: embedded alpha channel passthrough "
                "(no model, no temporal smoothing; transparent "
                "pixels neutral-filled before depth/other model "
                "stages, source pass keeps original RGB)")
        elif alpha_effective == "chroma":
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
                        model_frames[_i], key=key_color,
                        similarity=key_similarity,
                        smoothness=key_smoothness)[1]
            smooth_info = {}
            if n > 1:
                alphas = _smooth_alpha(alphas, frames=model_frames,
                                       info=smooth_info,
                                       scene_cuts=scene_cuts)
                provenance["alpha_temporal"] = smooth_info
                # Verify/record: smoothing reset at exactly the
                # recorded cuts (same list, passed in above).
                provenance["scene_cut_report"][
                    "alpha_temporal_applied"] = True
                provenance["scene_cut_report"][
                    "alpha_temporal_reset_frames"] = list(
                        smooth_info.get("scene_cuts") or [])
            provenance["alpha"] = (
                f"chroma key (classic RGB-distance key, no model): "
                f"key={key_color}, similarity={key_similarity}, "
                f"smoothness={key_smoothness}"
                + _temporal_note(n, smooth_info))
            alphas = _f16_list(alphas)
            despilled = _f16_list(despilled)
            provenance["source"] = ("input frame, despilled "
                                    "(chroma key spill removal)")
        elif alpha_effective == "model":
            _loaded = _ckpt_load("alpha", ["alpha"])
            alpha_model = None if _loaded else BiRefNetOnnx(
                quality=alpha_quality, device=device,
                size=eff["alpha_size"], **_onnx_kwargs)
            if alpha_model is not None:
                device_info["onnx_alpha"] = alpha_model.device_info
                _note = _onnx_note(alpha_model.device_info)
                if _note:
                    say(f"Warning: alpha {_note}")
            else:
                device_info["onnx_alpha"] = {
                    "resumed_from_checkpoint": True}
            alphas = _loaded["alpha"] if _loaded else run_stage(
                "alpha",
                f"Alpha: BiRefNet {'1024 quality' if alpha_quality else '512'} "
                f"({_onnx_label(alpha_model.device_info) if alpha_model else 'checkpoint'})",
                alpha_model.alpha if alpha_model else None)
            smooth_info = {}
            if n > 1 and not _loaded:
                alphas = _smooth_alpha(alphas, frames=model_frames,
                                       info=smooth_info,
                                       scene_cuts=scene_cuts)
                provenance["alpha_temporal"] = smooth_info
                # Verify/record: smoothing reset at exactly the
                # recorded cuts (same list, passed in above).
                provenance["scene_cut_report"][
                    "alpha_temporal_applied"] = True
                provenance["scene_cut_report"][
                    "alpha_temporal_reset_frames"] = list(
                        smooth_info.get("scene_cuts") or [])
            provenance["alpha"] = (
                "model: ZhengPeng7/BiRefNet (MIT), "
                + ("1024 quality" if alpha_quality else "512")
                + f", {_onnx_label(alpha_model.device_info) if alpha_model else 'checkpoint'}"
                + _temporal_note(n, smooth_info))
            alphas = _f16_list(alphas)
            _ckpt_save("alpha", {"alpha": alphas})
            del alpha_model
            _free_onnx()
        else:  # unreachable: resolve_alpha_source bounds the value
            raise ValueError(
                f"unknown alpha source: {alpha_effective!r} "
                f"(use one of {ALPHA_SOURCES})")

    marigold = None
    intrinsics = normals_model = None
    if profile == "gpu":
        need_iid = any(p in passes for p in ("basecolor", "roughness", "metallic", "specular"))
        need_normals = "normal" in passes
        if need_iid or need_normals:
            from .backends import MarigoldBackend
            marigold = MarigoldBackend(device=device, **({"torch_preference": torch_device} if torch_device != "auto" else {}))
            device_info["torch"] = marigold.device_info
        if need_iid:
            _loaded = _ckpt_load(
                "intrinsics", ["albedo", "roughness", "metallic"])
            if _loaded:
                intrinsics = [{"albedo": _loaded["albedo"][i],
                               "roughness": _loaded["roughness"][i],
                               "metallic": _loaded["metallic"][i]}
                              for i in range(n)]
            else:
                intrinsics = run_stage(
                "intrinsics",
                f"Intrinsics: Marigold IID Appearance "
                f"(albedo/roughness/metallic, torch {marigold.device})",
                lambda f: marigold.intrinsics(f, steps=marigold_steps))
            marigold.free_iid()
            intrinsics = [{k: np.asarray(v, dtype=np.float16)
                           for k, v in d.items()}
                          for d in intrinsics]
            _ckpt_save("intrinsics", {
                k: [d[k] for d in intrinsics]
                for k in ("albedo", "roughness", "metallic")})
            seed = getattr(marigold, "seed", None)
            provenance["marigold_seed"] = seed
            _seed_note = f", seed {seed}" if seed is not None else ""
            provenance["basecolor"] = "model: prs-eth/marigold-iid-appearance-v1-1 (RAIL++-M)" + _seed_note
            provenance["roughness"] = "model: prs-eth/marigold-iid-appearance-v1-1 (RAIL++-M)" + _seed_note
            provenance["metallic"] = "model: prs-eth/marigold-iid-appearance-v1-1 (RAIL++-M)" + _seed_note
        if need_normals:
            _loaded = _ckpt_load("normals", ["normal"])
            normals_model = _loaded["normal"] if _loaded else run_stage(
                "normals",
                f"Normals: Marigold Normals (torch {marigold.device})",
                lambda f: marigold.normals(f, steps=marigold_steps))
            marigold.free_normals()
            if temporal_deflicker > 0 and n > 1 and not _loaded:
                normals_model = _temporal_deflicker(
                    normals_model, temporal_deflicker,
                    scene_cuts=scene_cuts, hold_mask=hold_mask,
                    renormalise_normal=True)
                deflicker_smoothed.append("normal")
            seed = getattr(marigold, "seed", None)
            provenance["marigold_seed"] = seed
            provenance["normal"] = (
                "model: prs-eth/marigold-normals-v1-1 (RAIL++-M)"
                + (f", seed {seed}" if seed is not None else "")
                + (f"; temporal deflicker "
                   f"{temporal_deflicker:g} (resets at scene "
                   "cuts, holds exact, renormalised)"
                   if "normal" in deflicker_smoothed else ""))
            normals_model = _f16_list(normals_model)
            _ckpt_save("normals", {"normal": normals_model})

    # ---- Assemble per-frame pass dicts ---------------------------------
    # model_frames may hold neutral-filled copies; models are done.
    del model_frames
    _free_onnx()
    if _resumed_stages:
        provenance["resumed_stages"] = list(_resumed_stages)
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
            d["source"] = (despilled[i].astype(np.float32)
                           if despilled is not None else frame)
        if alphas is not None:
            d["alpha"] = alphas[i].astype(np.float32)
            alphas[i] = None
        depth_n = None
        if raw_depths is not None:
            depth_n = geometry.normalize_depth(
                raw_depths[i].astype(np.float32), lo, hi)
            raw_depths[i] = None
            if "depth" in passes:
                # Polarity flips the EXPORTED pass only; depth_n
                # stays 1=near for the normal/AO derivation below.
                d["depth"] = apply_depth_polarity(
                    depth_n, depth_polarity)
        if intrinsics is not None:
            if "basecolor" in passes:
                d["basecolor"] = intrinsics[i]["albedo"].astype(
                    np.float32)
            if "roughness" in passes:
                d["roughness"] = intrinsics[i]["roughness"].astype(
                    np.float32)
            if "metallic" in passes:
                d["metallic"] = intrinsics[i]["metallic"].astype(
                    np.float32)
            if "specular" in passes:
                # F0 is linear; the pass file stores it sRGB-encoded
                # (like basecolor) and relight linearizes on read.
                # Mixing in sRGB space stored dielectric 0.04 raw,
                # which linearized to 0.003 -- a job WITH this pass
                # rendered ~13x weaker specular than the same job
                # deriving F0 in relight.
                d["specular"] = geometry.linear_to_srgb(
                    geometry.specular_f0(
                        geometry.srgb_to_linear(
                            intrinsics[i]["albedo"].astype(np.float32)),
                        intrinsics[i]["metallic"].astype(np.float32)))
                provenance["specular"] = (
                    "derived: PBR F0 = mix(0.04, linear basecolor, "
                    "metallic), stored sRGB-encoded")
        if intrinsics is not None:
            intrinsics[i] = None
        if despilled is not None:
            despilled[i] = None
        if "normal" in passes:
            if normals_model is not None:
                d["normal"] = normals_model[i].astype(np.float32)
                normals_model[i] = None
            elif depth_n is not None:
                d["normal"] = geometry.depth_to_normal(depth_n)
                provenance["normal"] = (
                    "derived: screen-space gradient of the depth pass"
                    + (" (temporally deflickered depth)"
                       if "depth" in deflicker_smoothed else ""))
            if "normal" in d and normal_format != "opengl":
                d["normal"] = geometry.convert_normal_format(d["normal"], normal_format)
                provenance["normal"] += f"; converted to {normal_format} convention"
        if "ao" in passes and depth_n is not None:
            d["ao"] = geometry.ao_from_depth(depth_n)
            provenance["ao"] = (
                "derived: local depth-occlusion approximation"
                + (" (temporally deflickered depth)"
                   if "depth" in deflicker_smoothed else ""))
        results.append(d)
    provenance.setdefault("source", "input frame")
    provenance["app_version"] = APP_VERSION
    provenance["devices"] = device_info
    provenance["speed"] = eff
    provenance["depth_polarity"] = depth_polarity
    provenance["depth_convention"] = depth_convention(depth_polarity)
    provenance["alpha_source"] = alpha_source
    provenance["alpha_source_effective"] = alpha_effective
    provenance["temporal_deflicker"] = _deflicker_report(
        temporal_deflicker, deflicker_smoothed, scene_cuts,
        hold_mask, n)
    if alpha_nonopaque and alpha_effective != "input":
        provenance["input_alpha"] = (
            "embedded alpha present but not used as the alpha "
            f"pass (alpha_source={alpha_source} resolved to "
            f"{alpha_effective}); transparent pixels were "
            "neutral-filled before model stages")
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
        collision_policy="overwrite", resume=True,
        depth_polarity: str = "near-white",
        alpha_source: str = "auto", keep_blinks: bool = True,
        settings_in_output_name: bool = False,
        temporal_deflicker: float = 0.0,
        onnx_provider: str = "auto",
        onnx_fp16: bool = False, torch_device: str = "auto",
        output_options=None, model_choices=None):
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
    # Per-pass model choice (v0.315.1): resolved first so it
    # governs profile/alpha model/normal backend for the whole
    # job; an unwired or wrong-pass model refuses by name here,
    # before decode or downloads.
    from . import models_library as _models_lib
    _choice = _models_lib.validate_model_choices(
        model_choices, profile=profile, passes=passes)
    model_choices = _choice["choices"] or None
    if _choice["profile"] != profile:
        if progress:
            progress(f"Profile switched {profile} -> "
                     f"{_choice['profile']}: a chosen pass model "
                     "needs the GPU profile")
        profile = _choice["profile"]
    if _choice["alpha_quality"] is not None:
        alpha_quality = _choice["alpha_quality"]
    if _choice["normal_backend"] != "auto":
        normal_backend = _choice["normal_backend"]
    requested_alpha_quality = alpha_quality
    requested_marigold_steps = marigold_steps
    temporal_deflicker = validate_temporal_deflicker(
        temporal_deflicker)
    eff = speed_mod.resolve(speed_profile,
                            alpha_quality=alpha_quality,
                            alpha_size=alpha_size,
                            depth_size=depth_size,
                            marigold_steps=marigold_steps,
                            encode_preset=encode_preset,
                            keep_blinks=keep_blinks)
    alpha_quality = eff["alpha_quality"]
    marigold_steps = eff["marigold_steps"]
    if eff.get("max_width_cap") and not max_width:
        # Ultra caps processing width (labelled in progress +
        # manifest via speed_settings); explicit max_width wins.
        max_width = eff["max_width_cap"]
        if progress:
            progress(f"Ultra Fast: processing width capped at "
                     f"{max_width}px (set max width to override)")
    depth_polarity = validate_depth_polarity(depth_polarity)
    alpha_source = validate_alpha_source(alpha_source)
    chosen = validate_request(profile, passes, marigold_steps,
                              normal_format, alpha_backend, key_color,
                              key_similarity, key_smoothness, device,
                              alpha_quality=alpha_quality,
                              depth_polarity=depth_polarity,
                              alpha_source=alpha_source,
                              onnx_provider=onnx_provider,
                              onnx_fp16=onnx_fp16, torch_device=torch_device)
    onnx_provider = devices.validate_provider_preference(
        onnx_provider)
    onnx_fp16 = devices.validate_fp16(onnx_fp16)
    # Resolve the alpha source against the actual input BEFORE
    # fingerprint/resume/model work: auto on an RGBA still is a
    # passthrough job (different alpha bytes, no alpha model),
    # and explicit input on video / an alpha-less still refuses
    # here in seconds with the fix named.
    alpha_effective, alpha_info = resolve_alpha_source_for_input(
        input_path, alpha_source, alpha_backend)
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
    # Context validation: JPEG+16-bit, channels without an alpha
    # pass, hardware encoding for VP9/ProRes and options that
    # cannot change this mode's bytes fail here, before decode or
    # model work -- they used to burn the whole generate and fail
    # (or silently not apply) at export.
    out_opts = output_module.validate_options(
        output_options, mode=om["mode"],
        image_format=(om["image_format"]
                      if om["mode"] == "sequence" else None),
        codec=om["video_codec"] if om["mode"] == "video" else None,
        passes=chosen, exr_companion=om["exr_companion"])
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
    # Opt-in settings-in-output-name (default off): the job folder
    # carries the effective settings, <stem>_amvfx_balanced_a512_d384,
    # via naming.safe_component (long/illegal stems truncate/hash
    # before the suffix). Applied before naming validation and the
    # collision policy, so fail/version/resume all see the folder
    # that will actually be written; idempotent for callers
    # (desktop) that already suffixed before resolving collisions.
    if not isinstance(settings_in_output_name, bool):
        raise ValueError(
            "settings_in_output_name must be true or false, "
            f"got {settings_in_output_name!r}")
    settings_suffix = (naming.settings_suffix(eff)
                       if settings_in_output_name else "")
    requested_out_dir = out_dir
    if settings_suffix:
        out_dir = naming.apply_settings_suffix(out_dir,
                                               settings_suffix)
    # Output naming validated before decode/model work: an explicit
    # folder Windows cannot create (CON, trailing dot/space, illegal
    # chars, >255 component, empty/root) used to pass preflight and
    # fail only at export, after the whole generate. Explicit paths
    # are never rewritten -- they work as typed or fail here.
    name_errors, _name_warnings = naming.validate_output_path(out_dir)
    if name_errors:
        raise ValueError("invalid output folder: "
                         + "; ".join(name_errors))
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
        export_fps=export_fps, device=device, speed_settings=eff,
        depth_polarity=depth_polarity, alpha_source=alpha_source,
        alpha_source_effective=alpha_effective,
        settings_in_output_name=settings_in_output_name,
        settings_suffix=settings_suffix,
        temporal_deflicker=temporal_deflicker,
        onnx_provider=onnx_provider, onnx_fp16=onnx_fp16,
        output_options=out_opts, model_choices=model_choices)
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
            output=om, normal_backend=normal_backend,
            # Speed fields too: preflight used to default to
            # balanced/512 here, so its effective settings and
            # estimate described a different job than this run.
            speed_profile=speed_profile, alpha_size=alpha_size,
            depth_size=depth_size,
            marigold_steps=requested_marigold_steps,
            alpha_quality=requested_alpha_quality,
            encode_preset=encode_preset,
            alpha_source=alpha_source, keep_blinks=keep_blinks,
            settings_in_output_name=settings_in_output_name,
            onnx_provider=onnx_provider, onnx_fp16=onnx_fp16, torch_device=torch_device)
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
    input_alpha_frame = None  # still matte; never in decode_info
    # (the manifest JSON-dumps decode_info verbatim)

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
        # Stills decode WITH their embedded alpha (load_image_rgba):
        # alpha_source auto/input passes it through as the alpha
        # pass, and transparent pixels are neutral-filled before
        # model stages either way. The matte is only handed to
        # generate when the file actually has an alpha channel --
        # a plain RGB still must not look like an opaque matte.
        try:
            decode_info["image_probe"] = io_utils.probe_image(
                input_path)
        except RuntimeError:
            pass  # load below raises the real decode error
        _rgb, _alpha = io_utils.load_image_rgba(input_path, max_width)
        frames, fps = [_rgb], 24.0
        if (decode_info.get("image_probe") or {}).get("has_alpha"):
            input_alpha_frame = _alpha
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
        if probe.get("alpha_nonopaque") \
                and alpha_effective != "input":
            warning = ("input image has a non-opaque embedded "
                       "alpha channel, but "
                       f"alpha_source={alpha_source} resolves to "
                       f"{alpha_effective}, so the alpha pass "
                       "does not come from the file (transparent "
                       "pixels are neutral-filled before models) "
                       "— set alpha_source=input (or auto) to "
                       "pass the embedded matte through")
            if not any("embedded" in w and "alpha" in w
                       for w in _preflight_warnings):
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
    # Crop/resize against the decoded dimensions BEFORE model
    # work: an impossible crop or absurd resize used to validate
    # clean (no dimension context), burn the whole generate, and
    # fail/OOM only at export.
    output_module.validate_output_geometry(
        frames[0].shape[1], frames[0].shape[0], out_opts)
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
                                     depth_polarity=depth_polarity,
                                     alpha_source=alpha_source,
                                     input_alpha=input_alpha_frame,
                                     keep_blinks=keep_blinks,
                                     temporal_deflicker=
                                     temporal_deflicker,
                                     onnx_provider=onnx_provider,
                                     onnx_fp16=onnx_fp16,
                                     checkpoint_dir=os.path.join(
                                         out_dir,
                                         ".amvfx_checkpoint"),
                                     checkpoint_key=json.dumps(
                                         fingerprint, sort_keys=True,
                                         default=str),
                                     progress=progress)
    if model_choices:
        provenance["model_choices"] = _choice["provenance"]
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
        # NormalCrafter replaced the normals after generate: the
        # deflicker report must not claim it smoothed the final
        # normal pass (depth smoothing, if any, still stands).
        report = provenance.get("temporal_deflicker") or {}
        if "normal" in (report.get("smoothed") or []):
            report["smoothed"] = [
                p for p in report["smoothed"] if p != "normal"]
            report["applied"] = bool(
                report.get("strength") and report["smoothed"]
                and len(frames) > 1)
            report["normal_replaced_by"] = "normalcrafter"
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
    contact_report = None
    contact_warnings = []
    export_warnings = []
    skipped_frames = 0
    skipped_rejected = 0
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
                    frame_no = i + out_opts["starting_frame"]
                    dest = os.path.join(
                        pdir, f"frame_{frame_no:04d}{seq_ext}")
                    existing = os.path.join(
                        out_dir, pname,
                        f"frame_{frame_no:04d}{seq_ext}")
                    copied = False
                    if out_opts["skip_existing"] and \
                            os.path.isfile(existing) and \
                            os.path.getsize(existing) > 0:
                        # Only reuse a frame that plausibly matches
                        # current settings: dimensions must equal
                        # the transformed output size. A corrupt or
                        # wrong-size frame regenerates instead of
                        # being copied into the new job.
                        want = output_module.output_dimensions(
                            d[pname].shape[1], d[pname].shape[0],
                            out_opts)
                        dims = _sequence_frame_dims(existing)
                        if dims == want:
                            os.makedirs(pdir, exist_ok=True)
                            shutil.copy2(existing, dest)
                            copied = True
                            skipped_frames += 1
                        else:
                            skipped_rejected += 1
                    if not copied:
                        io_utils.save_image(
                            dest,
                            output_module.transform_frame(
                                d[pname], d.get("alpha"), out_opts),
                            image_format,
                            quality=out_opts["jpeg_quality"],
                            depth=out_opts["depth"],
                            png_compression=out_opts["png_compression"])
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
                        frame_no = i + out_opts["starting_frame"]
                        io_utils.save_image(
                            os.path.join(pdir,
                                         f"frame_{frame_no:04d}.png"),
                            output_module.transform_frame(
                                d[pname], d.get("alpha"),
                                {**out_opts, "channels": "rgb"}),
                            "png")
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
                        video_crf, preset=eff["encode_preset"],
                        options=out_opts)
                    _check_cancel(cancel_event,
                                  f"encoding {pname} video")
                    if ok:
                        video_files.append(out_name)
                        export_progress(f"Encoded {out_name}")
                        note = io_utils.last_encode_note()
                        if note and note not in export_warnings:
                            export_warnings.append(note)
                            if progress:
                                progress(f"Warning: {note}")
                    elif progress:
                        progress(f"Warning: could not encode {out_name}: "
                                 f"{io_utils.last_encode_error()}")
        exr_written = False
        if exr_wanted and exr_available:
            exr_dir = os.path.join(staging, "exr")
            # Crop/resize apply to EXR too (channels do not: every
            # pass is its own layer). They used to be silently
            # ignored for EXR, so the EXR geometry disagreed with
            # the sequence beside it.
            transform = any(out_opts[k] for k in (
                "crop_top", "crop_bottom", "crop_left", "crop_right",
                "resize_width", "resize_height", "resize_percent"))
            for i, d in enumerate(per_frame):
                _check_cancel(cancel_event,
                              f"exporting EXR frame "
                              f"{i + 1}/{len(per_frame)}")
                frame_no = i + out_opts["starting_frame"]
                dest = os.path.join(exr_dir,
                                    f"frame_{frame_no:04d}.exr")
                existing = os.path.join(
                    out_dir, "exr", f"frame_{frame_no:04d}.exr")
                copied = False
                if out_opts["skip_existing"] and \
                        os.path.isfile(existing) and \
                        os.path.getsize(existing) > 0:
                    first = next(iter(d.values()))
                    want = output_module.output_dimensions(
                        first.shape[1], first.shape[0], out_opts)
                    if _sequence_frame_dims(existing) == want:
                        os.makedirs(exr_dir, exist_ok=True)
                        shutil.copy2(existing, dest)
                        copied = True
                        skipped_frames += 1
                    else:
                        skipped_rejected += 1
                if not copied:
                    passes = d
                    if transform:
                        passes = {
                            k: output_module.transform_frame(
                                v, d.get("alpha"),
                                {**out_opts, "channels": "rgb"})
                            for k, v in d.items()}
                    io_utils.write_multilayer_exr(
                        dest, passes, depth=out_opts["exr_depth"],
                        compression=out_opts["exr_compression"])
                export_frame_done(
                    f"Exporting EXR — frame {i + 1}/{len(per_frame)}")
            exr_written = True
        elif exr_wanted:
            # Recorded, not just a transient progress line: the
            # manifest warnings must say the companion is missing
            # (and describe() below no longer lists its files).
            warning = ("OpenEXR package not available — the "
                       "multi-layer EXR companion was not written; "
                       "install OpenEXR and re-run, or turn the "
                       "EXR companion off")
            if warning not in export_warnings:
                export_warnings.append(warning)
            if progress:
                progress(f"Warning: {warning}")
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
            expected += [os.path.join(
                p, f"frame_{i + out_opts['starting_frame']:04d}{seq_ext}")
                for p in produced for i in range(len(per_frame))]
        expected += list(video_files)
        if om["mode"] == "exr" or (om["exr_companion"] and exr_written):
            expected += [os.path.join(
                "exr",
                f"frame_{i + out_opts['starting_frame']:04d}.exr")
                for i in range(len(per_frame))]
        if skipped_frames:
            warning = (
                f"skip_existing reused {skipped_frames} existing "
                "frame(s) from the output folder; they may predate "
                "the current settings (only dimensions were "
                "verified) -- this job is not verified-complete "
                "for resume")
            export_warnings.append(warning)
            if progress:
                progress(f"Warning: {warning}")
        if skipped_rejected:
            warning = (
                f"skip_existing found {skipped_rejected} existing "
                "frame(s) with wrong dimensions or corrupt data; "
                "those frames were regenerated")
            export_warnings.append(warning)
            if progress:
                progress(f"Warning: {warning}")
        incomplete = [rel for rel in expected
                      if not os.path.isfile(os.path.join(staging, rel))
                      or os.path.getsize(os.path.join(staging, rel)) == 0]
        if incomplete:
            raise RuntimeError(
                "export incomplete, missing/empty: "
                + ", ".join(incomplete[:8])
                + " — previous job in the folder was left untouched")
        # Pass-monitor contact sheet, built at publish from the
        # actual per-frame pass arrays (all requested passes x up
        # to 3 keyframes, labelled; missing/empty passes named in
        # the report) and staged with the job so it publishes
        # atomically with the passes it monitors. Non-fatal: the
        # passes above are complete and verified, so a sheet
        # failure is a warning + report error, never a failed job
        # (and the previous job's stale sheet is cleaned at
        # publish like every other managed file).
        _check_cancel(cancel_event, "building contact sheet")
        contact_report = contact_sheet.build_contact_sheet(
            per_frame, chosen,
            os.path.join(staging,
                         contact_sheet.CONTACT_SHEET_FILENAME),
            scene_cuts=provenance.get("scene_cuts"))
        if contact_report.get("error"):
            warning = ("contact sheet could not be written "
                       f"({contact_report['error']}) — the passes "
                       "are complete; check the job folder is "
                       "writable and regenerate to retry the "
                       "pass monitor")
            contact_warnings.append(warning)
            if progress:
                progress(f"Warning: {warning}")
        elif progress:
            noted = []
            if contact_report.get("missing_passes"):
                noted.append("missing: " + ", ".join(
                    contact_report["missing_passes"]))
            if contact_report.get("empty_passes"):
                noted.append("empty (all-zero): " + ", ".join(
                    contact_report["empty_passes"]))
            export_progress(
                "Contact sheet: contact_sheet.png ("
                + ", ".join(chosen) + " x frame(s) "
                + ", ".join(str(k) for k in
                            contact_report["keyframes"])
                + (("; " + "; ".join(noted)) if noted else "")
                + ")")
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
    # Audio passthrough (bundle 18): the source movie carries
    # the original audio (trimmed to the job's frame range);
    # pass movies stay silent by design. The truth dict lands
    # in the manifest exports + warnings -- copy vs re-encode
    # vs silent-with-reason is never blurred.
    audio_record = {"ok": False, "mode": "none",
                    "note": "no source movie in this export "
                            "(sequence/EXR) — audio is not "
                            "carried in image sequences"}
    if om["mode"] == "video" and is_video:
        source_movie = os.path.join(
            out_dir, f"source.{video_container}")
        if os.path.isfile(source_movie):
            from . import audio as _audio
            fidelity = decode_info.get("fidelity") or {}
            if fidelity.get("probed") and \
                    not fidelity.get("has_audio"):
                audio_record = {
                    "ok": False, "mode": "none",
                    "note": "input has no audio track — "
                            "exports are silent"}
            else:
                audio_record = _audio.mux_audio(
                    source_movie, input_path,
                    start=(start_frame / float(fps)
                           if start_frame and fps else 0.0),
                    duration=len(frames) / effective_fps
                    if effective_fps else None)
                if effective_fps != float(fps):
                    audio_record["note"] += (
                        f"; export plays at {effective_fps:g} "
                        f"fps vs source {float(fps):g} fps, so "
                        "audio is trimmed to the export "
                        "duration and will drift against "
                        "picture over a long clip")
            if progress:
                progress(f"Audio: {audio_record['note']}")
            if not audio_record["ok"] and \
                    (decode_info.get("fidelity") or {}).get(
                        "has_audio"):
                export_warnings.append(
                    "audio not carried: " + audio_record["note"])
    if contact_report is None:  # unreachable: built before publish
        contact_report = contact_sheet.analyse(per_frame, chosen)
        contact_report.update({"file": None, "path": None,
                               "width": None, "height": None,
                               "scene_cuts": list(
                                   provenance.get("scene_cuts")
                                   or []),
                               "error": "contact sheet was not "
                                        "built"})
    if contact_report.get("file"):
        # Built in staging; the manifest/result path is the
        # published location hosts and UIs actually open.
        contact_report["path"] = os.path.join(
            out_dir, contact_sheet.CONTACT_SHEET_FILENAME)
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
        "warnings": decode_warnings + stale_warnings
        + contact_warnings + export_warnings,
        # Output (post crop/resize) resolution: resume verifies
        # sequence frames against this, so it must describe the
        # files written, not the source frames.
        "resolution": list(output_module.output_dimensions(
            frames[0].shape[1], frames[0].shape[0], out_opts)),
        "source_resolution": [int(frames[0].shape[1]),
                              int(frames[0].shape[0])],
        "skipped_frames": skipped_frames,
        "profile": profile,
        "device": device,
        "onnx_provider": onnx_provider,
        "onnx_fp16": onnx_fp16, "torch_device": torch_device,
        "devices": provenance.get("devices", {"requested": device}),
        "alpha_quality": bool(alpha_quality),
        "model_choices": provenance.get("model_choices") or {},
        "speed": eff,
        "request": fingerprint,
        "resumed": False,
        "preflight": {"warnings": preflight_report.get("warnings", []),
                      "info": {k: v for k, v in
                               (preflight_report.get("info") or {}).items()
                               if k != "devices"}},
        "alpha_backend": _ALPHA_BACKEND_FOR[alpha_effective],
        "alpha_source": alpha_source,
        "alpha_source_effective": alpha_effective,
        # Held-frame truth + depth convention, top-level: both used
        # to be dropped (hold reuse lived in provenance strings the
        # manifest filtered out; depth 1=near was stated nowhere,
        # so a host could read the pass inside-out).
        "hold_report": provenance.get("hold_report") or make_hold_report(
            0, len(frames), eff.get("hold_threshold"),
            keep_blinks=eff.get("keep_blinks", True)),
        # Hard scene cuts (first frame of each new shot) +
        # whether alpha temporal smoothing reset there, and the
        # pass-monitor contact sheet report (file/path, sampled
        # keyframes, missing/empty passes named, or the non-fatal
        # error) -- top-level so desktop/CEP/hosts never dig
        # through provenance strings for them.
        "scene_cuts": list(provenance.get("scene_cuts") or []),
        "scene_cut_report": provenance.get(
            "scene_cut_report") or make_scene_cut_report(
                [], len(frames),
                hold_threshold=eff.get("hold_threshold")),
        "contact_sheet": contact_report,
        "temporal_deflicker": provenance.get(
            "temporal_deflicker") or _deflicker_report(
                temporal_deflicker, [], [], [], len(frames)),
        "settings_in_output_name": settings_in_output_name,
        "settings_suffix": settings_suffix,
        "depth_polarity": depth_polarity,
        "depth_convention": depth_convention(depth_polarity),
        "normal_format": normal_format,
        "normal_space": "object (plate frame; see amvfx/geometry.py note)",
        "passes": produced,
        "provenance": {**{k: provenance.get(k, "")
                           for k in produced},
                       **{k: provenance[k] for k in
                          ("alpha_temporal", "alpha_source",
                           "alpha_source_effective", "input_alpha",
                           "temporal_deflicker", "model_choices")
                          if k in provenance}},
        "output_dir": out_dir,
        "exports": {"output_mode": om["mode"],
                    "collision_policy": collision_policy,
                    "requested_output_dir": requested_out_dir,
                    "settings_in_output_name":
                        settings_in_output_name,
                    "settings_suffix": settings_suffix,
                    "job_folder": naming.folder_name(out_dir),
                    "stale_files_removed": len(removed_stale),
                    "stale_file_warnings": stale_warnings,
                    "output_published": True,
                    "previous_job_replaced": bool(previous_job and collision_policy == "overwrite"),
                    "exr_companion": om["exr_companion"],
                    "output_options": out_opts,
                    "skipped_frames": skipped_frames,
                    "skipped_rejected": skipped_rejected,
                    "files": output_module.describe(
                        om, produced,
                        starting_frame=out_opts["starting_frame"],
                        exr_written=exr_written)
                    + ([contact_sheet.CONTACT_SHEET_FILENAME]
                       if contact_report.get("file") else []),
                    "warnings": om["warnings"] + export_warnings,
                    "png_sequences": om["mode"] == "sequence",
                    "image_format": image_format,
                    "video_per_pass": bool(video_files),
                    # Legacy alias: the Gradio app and older manifests
                    # read mp4_per_pass; keep both keys truthful.
                    "mp4_per_pass": bool(video_files),
                    "video_files": video_files,
                    # Audio truth (bundle 18): mode copy /
                    # reencode / none + why. Only the source
                    # movie carries audio; passes are silent.
                    "audio": audio_record,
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
                            *output_module.output_dimensions(
                                frames[0].shape[1],
                                frames[0].shape[0], out_opts),
                            video_codec,
                            out_opts.get("codec_profile", ""))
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
    # Job complete: stage checkpoints have served their purpose.
    shutil.rmtree(os.path.join(out_dir, ".amvfx_checkpoint"),
                  ignore_errors=True)
    return manifest
