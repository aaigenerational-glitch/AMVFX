"""Generate preflight: fail in seconds, not after minutes of model work.

Before v0.116.0 a desktop generate installed/downloaded profile models
first and only then discovered a missing input, an undecodable clip, an
unwritable output folder, a trim range past the end of the video, or a
missing ffmpeg. ``check_generate`` probes everything checkable up front
and returns a JSON-safe report: ``errors`` block the job (each naming
the fix), ``warnings`` ride along into progress + the manifest, and
``info`` records what was actually probed (kind, resolution, fps,
frame count, device providers, ffmpeg/EXR availability, disk space).

It never downloads models; beyond the one probe frame it decodes
only the Suggest Settings sample (a few short consecutive windows,
downscaled to small signatures before storage).
Missing models are a warning, not an error: the desktop flow installs
them automatically and the CLI downloads on first use — but a missing
*dependency* (onnxruntime / huggingface_hub / torch for gpu passes)
blocks, because no amount of waiting fixes it mid-job.
"""
import importlib.util
import os
import shutil

from . import devices, naming

VIDEO_EXTS = (".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v")


def _dep_missing(name):
    try:
        return importlib.util.find_spec(name) is None
    except Exception:
        return True


def input_inside_output(input_path, out_dir):
    """True when the resolved input sits inside the resolved output
    folder (or is the folder path itself). Overwrite cleaning /
    publishing could then delete or replace the very file being
    generated from, so generate refuses it outright. A sibling whose
    name merely shares a prefix (job2 next to job) is not inside."""
    if not input_path or not out_dir:
        return False
    resolved_in = os.path.normcase(os.path.realpath(str(input_path)))
    resolved_out = os.path.normcase(os.path.realpath(str(out_dir)))
    try:
        return os.path.commonpath([resolved_in, resolved_out]) \
            == resolved_out
    except ValueError:
        return False  # different drives: cannot be inside


# Channels per pass (source/basecolor/normal/specular are RGB,
# the rest single-channel) -- drives disk + RAM estimates.
_PASS_CHANNELS = {"source": 3, "basecolor": 3, "normal": 3,
                  "specular": 3, "alpha": 1, "depth": 1,
                  "roughness": 1, "metallic": 1, "ao": 1}
# Rough bytes/pixel/channel by container. Estimates, deliberately
# mid-range: PNG of a noisy pass compresses poorly, JPEG well,
# 16-bit TIFF is stored near-raw, EXR half-float ZIP ~1.4 B/chan,
# CRF-18 video a fraction of a byte, ProRes HQ much more.
_SEQ_BYTES = {"png": 0.9, "jpeg": 0.35, "tiff": 2.0}
_VIDEO_BYTES = {"h264": 0.30, "h265": 0.20, "vp9": 0.22,
                "prores": 1.60}


def estimate_output_bytes(frames, width, height, passes, output=None,
                          export_video=False, export_exr=False,
                          previous_job=False, alpha_size=512,
                          depth_size=384, profile="lite"):
    """Disk + RAM estimate for a job, from what will actually be
    written: OUTPUT resolution (after max_width), mode, image
    format / video codec, EXR companion, and staging.

    Peak disk is more than the final job: exports build in a
    staging folder while the previous job is still in place
    (overwrite), and video mode first writes a full temp PNG
    sequence per pass. RAM: every decoded frame plus every pass
    of every frame is held in memory as float32 at once, plus
    model-stage intermediates -- long/high-res jobs OOM there,
    not on disk. Returns a dict of byte counts (ints)."""
    frames = max(0, int(frames or 0))
    px = max(0, int(width or 0)) * max(0, int(height or 0))
    channels = sum(_PASS_CHANNELS.get(p, 1) for p in passes)
    output = output or {}
    mode = output.get("mode") or ("video" if export_video
                                  else "sequence")
    exr = mode == "exr" or bool(output.get("exr_companion")) \
        or (bool(export_exr) and not output)
    final = 0.0
    staging = 0.0
    if mode == "sequence":
        per = _SEQ_BYTES.get(str(output.get("image_format")
                                 or "png").lower(), 0.9)
        final += frames * px * channels * per
    elif mode == "video":
        per = _VIDEO_BYTES.get(str(output.get("video_codec")
                                   or "h264").lower(), 0.30)
        # Video bytes scale with passes, not channels (each pass
        # movie is an RGB encode even for grayscale passes).
        final += frames * px * max(1, len(passes)) * per
        # Temp PNG sequence for every pass, held until all encodes
        # finish (system temp, may be another volume).
        staging += frames * px * channels * _SEQ_BYTES["png"]
    if exr:
        final += frames * px * channels * 1.4
    # Publish staging: the new job exists in full beside the old
    # one until the swap, so peak ~= final + previous job (~final
    # again when overwriting a similar job).
    peak = final + staging + (final if previous_job else 0)
    # RAM (v0.314.0 storage): source frames float32 RGB are the
    # floor until decode streams; stage outputs are held float16
    # and freed as assembly consumes them, results float32.
    # Plus a model-activation allowance: alpha 1024 activations
    # are ~4x alpha 512, Marigold adds its 768px pipeline.
    ram = frames * px * (12 + channels * 2 + 4) * 1.25
    ram += (int(alpha_size or 512) ** 2) * 48
    ram += (int(depth_size or 384) ** 2) * 32
    if profile == "gpu":
        ram += 768 * 768 * 64
    return {"final_bytes": int(final), "staging_bytes": int(staging),
            "peak_bytes": int(peak), "ram_bytes": int(ram),
            "mode": mode, "exr": bool(exr)}


def _system_ram_bytes():
    """(total, available) RAM bytes, either may be None.

    Windows/macOS included (v0.314.0): this used to read only
    sysconf + /proc, so on John's Windows AE machine the RAM
    warning could never fire and Quality OOM'd mid-generate
    with no warning at all."""
    total = available = None
    try:
        total = os.sysconf("SC_PHYS_PAGES") \
            * os.sysconf("SC_PAGE_SIZE")
    except (ValueError, OSError, AttributeError):
        pass
    try:
        with open("/proc/meminfo") as f:
            for line in f:
                if line.startswith("MemAvailable:"):
                    available = int(line.split()[1]) * 1024
                    break
    except (OSError, ValueError, IndexError):
        pass
    if total is None:
        try:
            import ctypes
            class _MS(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong),
                            ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong),
                            ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong),
                            ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong),
                            ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual",
                             ctypes.c_ulonglong)]
            ms = _MS()
            ms.dwLength = ctypes.sizeof(_MS)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(
                    ctypes.byref(ms)):
                total = int(ms.ullTotalPhys)
                available = int(ms.ullAvailPhys)
        except Exception:
            pass
    if total is None:
        try:
            import subprocess
            out = subprocess.run(["sysctl", "-n", "hw.memsize"],
                                 capture_output=True, text=True,
                                 timeout=5)
            if out.returncode == 0 and out.stdout.strip().isdigit():
                total = int(out.stdout.strip())
        except Exception:
            pass
    return total, available


def _ram_warning(ram_bytes, total=None, available=None):
    """Warning text when the in-memory estimate threatens RAM."""
    limit = available or (int(total * 0.7) if total else None)
    if not limit or ram_bytes <= limit:
        return None
    return (f"memory: holding every frame and pass in RAM needs "
            f"~{ram_bytes / 1e9:.1f} GB but only "
            f"~{limit / 1e9:.1f} GB is available — suggested "
            "downgrade (never applied silently): Balanced "
            "(alpha 512) instead of Quality (alpha 1024), trim frames, "
            "lower max width, or drop passes; "
            "or purge After Effects' RAM cache and retry Quality "
            "(completed stages resume from checkpoint)")


def _nearest_existing(path):
    path = os.path.abspath(path)
    while not os.path.exists(path):
        parent = os.path.dirname(path)
        if parent == path:
            return path
        path = parent
    return path


def check_generate(input_path, out_dir, profile="lite", passes=None,
                   alpha_backend="birefnet", device="auto",
                   export_video=True, export_exr=True,
                   start_frame=0, end_frame=0, max_frames=0,
                   max_width=0, output=None, speed_profile="balanced",
                   alpha_size=0, depth_size=0, marigold_steps=0,
                   normal_backend="auto", alpha_quality=None,
                   encode_preset="", alpha_source="auto",
                   keep_blinks=True,
                   settings_in_output_name=False,
                   onnx_provider="auto", onnx_fp16=False, torch_device="auto"):
    """Probe a generate request. Returns {ok, errors, warnings, info}.

    ``passes`` is the already-validated pass list (pipeline.validate_request);
    when None, profile defaults are assumed for dependency checks.
    """
    errors, warnings = [], []
    info = {"input": str(input_path), "out_dir": str(out_dir),
            "profile": profile}
    if passes is None:
        from .pipeline import LITE_PASSES, GPU_PASSES
        passes = list(LITE_PASSES if profile == "lite" else GPU_PASSES)
    info["passes"] = list(passes)
    # Alpha source: requested now, effective once the input is
    # probed (auto on a non-opaque RGBA still = input passthrough;
    # explicit input on video / an alpha-less still is an error
    # here, not a silent model substitution at generate time).
    from .pipeline import validate_alpha_source
    try:
        alpha_source = validate_alpha_source(alpha_source)
    except ValueError as exc:
        errors.append(str(exc))
        alpha_source = "auto"
    info["alpha_source"] = {"requested": alpha_source,
                            "effective": None}
    try:
        onnx_provider = devices.validate_provider_preference(
            onnx_provider)
    except ValueError as exc:
        errors.append(str(exc))
        onnx_provider = "auto"
    try:
        onnx_fp16 = devices.validate_fp16(onnx_fp16)
    except ValueError as exc:
        errors.append(str(exc))
        onnx_fp16 = False
    info["onnx_provider"] = onnx_provider
    info["onnx_fp16"] = onnx_fp16
    try: torch_device = devices.validate_torch_preference(torch_device)
    except ValueError as exc: errors.append(str(exc)); torch_device="auto"
    info["torch_device"] = torch_device
    # Effective speed settings: what will actually run after the
    # profile + per-pass overrides + legacy alpha_quality resolve,
    # including overrides that get ignored. Computed up front (not
    # only inside the estimate block) so it is present even when
    # the input probe fails; an invalid speed value is a preflight
    # error here, matching what Generate would reject.
    from . import speed as _speed_early
    try:
        info["effective_settings"] = _speed_early.effective_settings(
            speed_profile, alpha_quality=alpha_quality,
            alpha_size=alpha_size, depth_size=depth_size,
            marigold_steps=marigold_steps,
            encode_preset=encode_preset,
            keep_blinks=keep_blinks)
    except ValueError as exc:
        errors.append(str(exc))
        info["effective_settings"] = None
    if info["effective_settings"] and \
            info["effective_settings"]["ignored_overrides"]:
        warnings.append(
            "ignored override(s): "
            + ", ".join(info["effective_settings"]
                        ["ignored_overrides"])
            + f" — {info['effective_settings']['speed_profile']} "
            f"runs alpha {info['effective_settings']['alpha_size']}; "
            "set Alpha size explicitly to force 1024")

    # Opt-in settings-in-output-name: the preview (and every check
    # below -- naming, writability, disk, previous job) must name
    # the suffixed folder Generate will actually write, e.g.
    # clip_amvfx_balanced_a512_d384, never the unsuffixed folder
    # the caller passed. apply_settings_suffix is idempotent, so
    # a caller that already suffixed (desktop, before its
    # collision-policy resolution) previews the same folder.
    if not isinstance(settings_in_output_name, bool):
        errors.append(
            "settings_in_output_name must be true or false, "
            f"got {settings_in_output_name!r}")
        settings_in_output_name = False
    settings_suffix = ""
    if settings_in_output_name and info["effective_settings"]:
        settings_suffix = naming.settings_suffix(
            info["effective_settings"])
        out_dir = naming.apply_settings_suffix(out_dir,
                                               settings_suffix)
        info["out_dir"] = str(out_dir)
    info["settings_in_output_name"] = settings_in_output_name
    info["settings_suffix"] = settings_suffix

    if input_inside_output(input_path, out_dir):
        errors.append(
            f"input {input_path!r} is inside the output folder "
            f"{out_dir!r} — generating there could overwrite/delete "
            "the input itself; move the input out of the output "
            "folder, or choose an output folder that does not "
            "contain the input")

    # ---- input exists and decodes (one frame) -------------------------
    ext = os.path.splitext(str(input_path))[1].lower()
    is_video = ext in VIDEO_EXTS
    info["kind"] = "video" if is_video else "image"
    frames_est = None
    width = height = None
    if not input_path or not os.path.isfile(str(input_path)):
        errors.append(
            f"input not found: {input_path!r} — pick an existing "
            "image or video file")
    elif os.path.getsize(str(input_path)) == 0:
        errors.append(f"input is empty (0 bytes): {input_path!r}")
    else:
        try:
            import cv2
            if is_video:
                cap = cv2.VideoCapture(str(input_path))
                try:
                    if not cap.isOpened():
                        errors.append(
                            f"could not open video {input_path!r} — "
                            "unsupported codec or corrupt file; try "
                            "re-exporting as MP4 (H.264)")
                    else:
                        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)) or None
                        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)) or None
                        from . import io_utils as _io
                        fps, fps_fallback = _io.sane_fps(
                            cap.get(cv2.CAP_PROP_FPS))
                        info["fps"] = fps
                        info["fps_fallback"] = fps_fallback
                        if fps_fallback:
                            warnings.append(
                                "container reports an implausible "
                                "frame rate; using "
                                f"{fps:g} fps for the job — set an "
                                "export fps if the clip's real rate "
                                "differs")
                        count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
                        info["source_frames"] = count or None
                        ok, frame = cap.read()
                        if not ok or frame is None:
                            errors.append(
                                f"video {input_path!r} opens but its "
                                "first frame does not decode — corrupt "
                                "or unsupported codec")
                        elif width is None:
                            height, width = frame.shape[:2]
                        if count:
                            frames_est = count
                            if start_frame >= count:
                                errors.append(
                                    f"start_frame {start_frame} is past "
                                    f"the end of the video ({count} "
                                    "frames) — lower the trim start")
                            frames_est = max(0, count - start_frame)
                            if end_frame:
                                frames_est = min(
                                    frames_est,
                                    max(0, end_frame - start_frame))
                            if max_frames:
                                frames_est = min(frames_est, max_frames)
                            if frames_est == 0 and not errors:
                                errors.append(
                                    "trim/max_frames selects 0 frames — "
                                    "widen the range")
                        else:
                            warnings.append(
                                "video frame count not reported by the "
                                "container; progress ETA may be rough")
                finally:
                    cap.release()
            else:
                # Same decode Generate will run (io_utils.probe_image):
                # IMREAD_COLOR here used to refuse 32-bit float TIFFs
                # that Stage accepted (near-black) — preflight and
                # generate must never disagree about a still.
                from . import io_utils as _io
                try:
                    probe = _io.probe_image(str(input_path))
                except RuntimeError as exc:
                    errors.append(
                        f"could not decode image {input_path!r} — "
                        f"{exc} (PNG/JPEG/TIFF/WebP work)")
                else:
                    height, width = probe["height"], probe["width"]
                    frames_est = 1
                    info["fps"] = 24.0
                    info["source_frames"] = 1
                    info["input_depth"] = probe["depth"]
                    info["input_fidelity"] = {
                        "has_alpha": probe.get("has_alpha"),
                        "alpha_nonopaque":
                            probe.get("alpha_nonopaque"),
                        "exif_orientation":
                            probe.get("exif_orientation")}
                    from .pipeline import resolve_alpha_source
                    try:
                        info["alpha_source"]["effective"] = \
                            resolve_alpha_source(
                                alpha_source, alpha_backend,
                                has_alpha_channel=bool(
                                    probe.get("has_alpha")),
                                alpha_nonopaque=bool(
                                    probe.get("alpha_nonopaque")))
                    except ValueError as exc:
                        errors.append(str(exc))
                        info["alpha_source"]["effective"] = "model"
                    if probe.get("alpha_nonopaque") and \
                            info["alpha_source"]["effective"] \
                            != "input":
                        warnings.append(
                            "input image has a non-opaque embedded "
                            "alpha channel, but "
                            f"alpha_source={alpha_source} resolves "
                            "to "
                            f"{info['alpha_source']['effective']}, "
                            "so the alpha pass does not come from "
                            "the file (transparent pixels are "
                            "neutral-filled before models) — set "
                            "alpha_source=input (or auto) to pass "
                            "the embedded matte through")
                    if probe.get("exif_orientation") not in (None, 1):
                        warnings.append(
                            f"EXIF orientation "
                            f"{probe['exif_orientation']} applied — "
                            f"the job generates at the displayed "
                            f"{width}x{height}, not the stored "
                            "pixel order")
                    if probe["float_out_of_range"]:
                        warnings.append(
                            "float image values fall outside 0-1 "
                            "(HDR/NaN) and will be clipped to 0-1 "
                            "for generation")
                    if start_frame or end_frame or max_frames:
                        # A still has one frame: trim/max_frames
                        # used to be silently dropped, so the job
                        # looked trimmed but was the full still.
                        # Warn, don't refuse -- AE still layers
                        # legitimately send their in/out range.
                        warnings.append(
                            "trim/max_frames ignored for a still "
                            "image (one frame) — the full still "
                            "will be generated")
        except ImportError:
            errors.append("OpenCV (cv2) is not installed — reinstall "
                          "AMVFX dependencies")
    if width and height:
        # Same rounding decode uses, so the previewed size is exact.
        from . import io_utils as _io
        out_w, out_h = _io.scaled_dimensions(width, height, max_width)
        info["resolution"] = [width, height]
        info["output_resolution"] = [out_w, out_h]
    info["frames_estimate"] = frames_est

    # ---- input fidelity (what decode will lose) ----------------------
    if is_video and input_path and os.path.isfile(str(input_path)):
        from . import io_utils as _io
        fidelity = _io.probe_video_fidelity(str(input_path))
        info["input_fidelity"] = fidelity
        warnings.extend(fidelity.get("warnings") or [])
        from .pipeline import resolve_alpha_source
        try:
            info["alpha_source"]["effective"] = \
                resolve_alpha_source(alpha_source, alpha_backend,
                                     is_video=True)
        except ValueError as exc:
            # alpha_source=input on video: refused, fix named in
            # the error; the fidelity warning above already says
            # embedded video alpha is dropped by decode.
            errors.append(str(exc))
            info["alpha_source"]["effective"] = "model"
    if info["alpha_source"]["effective"] is None:
        # Input missing/undecodable: tentative backend resolution
        # (the missing-input error above is the real blocker).
        from .pipeline import resolve_alpha_source
        info["alpha_source"]["effective"] = resolve_alpha_source(
            alpha_source, alpha_backend)

    # ---- NormalCrafter availability (fail before generate) -----------
    if normal_backend == "normalcrafter":
        if not is_video:
            errors.append("NormalCrafter backend works on video "
                          "input only — use normal_backend='auto' "
                          "for a still image")
        if "normal" not in passes:
            errors.append("NormalCrafter replaces the normal pass "
                          "— include 'normal' in passes or use "
                          "normal_backend='auto'")
        from .backends import NormalCrafterBackend
        reason = NormalCrafterBackend().availability_reason()
        info["normalcrafter_available"] = reason is None
        if reason:
            errors.append(reason)

    # ---- output naming (Windows-safe, length-bounded) -----------------
    # Before v0.124.0 preflight said OK for CON / "job. " / illegal
    # chars / a 260-char component / empty / root, and the failure
    # (or Win32's silent trailing-dot strip) surfaced at export.
    name_errors, name_warnings = naming.validate_output_path(out_dir)
    errors.extend(name_errors)
    warnings.extend(name_warnings)
    # Exact resolved output preview: the folder that will be written
    # and example filenames, before any model install/generate, so a
    # sanitised/truncated/versioned name is never a surprise.
    preview = {"output_dir": str(out_dir),
               "job_folder": naming.folder_name(out_dir),
               "settings_in_output_name":
                   info["settings_in_output_name"],
               "settings_suffix": info["settings_suffix"]}
    if output is not None:
        from . import io_utils, output_module
        # H.264/H.265 movies pad odd dimensions up by one row/column;
        # say so before generate, not as a surprise in AE. Sequence
        # and EXR output always keep the exact frame size.
        if output.get("mode") == "video" and info.get("output_resolution"):
            ow, oh = info["output_resolution"]
            vw, vh = io_utils.video_resolution(
                ow, oh, output.get("video_codec", "h264"))
            info["video_resolution"] = [vw, vh]
            if (vw, vh) != (ow, oh):
                warnings.append(
                    f"{output.get('video_codec', 'h264')} cannot "
                    f"encode {ow}x{oh} exactly (even dimensions"
                    + (", minimum 16px" if output.get(
                        "video_codec") == "h265" else "")
                    + f"): frames will be padded to {vw}x{vh} in the "
                    "movie (black row/column, picture unchanged); "
                    "choose ProRes/VP9 or sequence output for the "
                    "exact size")
        preview["files"] = output_module.describe(output, passes)
        preview["example_files"] = [
            f.replace("frame_%04d", "frame_0000")
            for f in preview["files"]]
    info["output_preview"] = preview

    # ---- output folder writable + disk space --------------------------
    if out_dir and os.path.exists(str(out_dir)) \
            and not os.path.isdir(str(out_dir)):
        errors.append(f"output path exists and is not a folder: "
                      f"{out_dir!r} — choose a different output folder")
    anchor = _nearest_existing(str(out_dir)) if out_dir else "."
    if not os.access(anchor, os.W_OK):
        errors.append(f"output folder is not writable: {out_dir!r} "
                      f"(checked {anchor!r}) — pick a folder you can "
                      "write to")
    try:
        free = shutil.disk_usage(anchor).free
        info["disk_free_bytes"] = free
    except OSError:
        free = None
    if frames_est and width and height:
        # Estimate from the OUTPUT resolution/mode/format/EXR
        # companion/staging (the old estimate used source
        # resolution x passes x 4 regardless of max_width, JPEG
        # vs TIFF, video vs sequence, or the EXR companion).
        # Warn, never block on an estimate.
        out_res = info.get("output_resolution") or [width, height]
        previous = bool(out_dir and os.path.isfile(
            os.path.join(str(out_dir), "manifest.json")))
        from . import speed as _speed
        _eff = _speed.resolve(speed_profile,
                              alpha_quality=alpha_quality,
                              alpha_size=alpha_size,
                              depth_size=depth_size,
                              marigold_steps=marigold_steps)
        est = estimate_output_bytes(
            frames_est, out_res[0], out_res[1], passes,
            output=output, export_video=export_video,
            export_exr=export_exr, previous_job=previous,
            alpha_size=_eff["alpha_size"],
            depth_size=_eff["depth_size"], profile=profile)
        info["output_estimate"] = est
        info["output_estimate_bytes"] = est["peak_bytes"]
        info["ram_estimate_bytes"] = est["ram_bytes"]
        total_ram, avail_ram = _system_ram_bytes()
        info["ram_total_bytes"] = total_ram
        info["ram_available_bytes"] = avail_ram
        ram_warn = _ram_warning(est["ram_bytes"], total_ram,
                                avail_ram)
        if ram_warn:
            warnings.append(ram_warn)
        if free is not None and free < est["peak_bytes"]:
            warnings.append(
                f"low disk space: ~{est['peak_bytes'] / 1e9:.1f} GB "
                f"peak estimated ({est['mode']} output"
                + (" + EXR" if est["exr"] else "")
                + (", incl. staging beside the previous job"
                   if previous else ", incl. staging")
                + f") but only {free / 1e9:.1f} GB free at "
                f"{anchor!r} — trim frames, lower max width, or "
                "free space")

    # ---- dependencies for the passes actually requested ---------------
    # Depth Anything (ONNX) runs for depth/ao, and for lite normals
    # (derived from depth). A gpu normal comes from Marigold
    # (torch/diffusers below) and must not demand ONNX deps -- a
    # gpu normal-only job used to block on a model it never runs.
    needs_onnx = (any(p in passes for p in ("depth", "ao"))
                  or ("normal" in passes and profile != "gpu")
                  or ("alpha" in passes
                      and info["alpha_source"]["effective"]
                      == "model"))
    if needs_onnx:
        for dep, fix in (("onnxruntime", "pip install onnxruntime "
                          "(or onnxruntime-gpu / -directml for GPU)"),
                         ("huggingface_hub", "pip install huggingface_hub")):
            if _dep_missing(dep):
                errors.append(f"{dep} is not installed, so depth/alpha "
                              f"models cannot run — {fix}")
    if profile == "gpu" and any(p in passes for p in
                                 ("basecolor", "roughness", "metallic",
                                  "specular", "normal")):
        for dep in ("torch", "diffusers"):
            if _dep_missing(dep):
                errors.append(
                    f"{dep} is not installed, so Marigold gpu passes "
                    "cannot run — install the GPU profile deps from "
                    "the Models tab, or use the lite profile")

    # ---- device truth (warning, mirrors v0.115.0 fallback reasons) ----
    try:
        report = devices.device_report(
            device, provider_preference=onnx_provider,
            fp16=onnx_fp16, torch_preference=torch_device)
        info["devices"] = report
        for leg in ("onnx", "torch"):
            reason = (report.get(leg) or {}).get("fallback_reason")
            if reason and (str(device).lower() == "gpu"
                           or (leg == "onnx" and onnx_provider != "auto")
                           or (leg == "torch" and torch_device != "auto")):
                warnings.append(reason)
        precision_reason = (report.get("onnx") or {}).get(
            "precision_fallback_reason")
        if precision_reason:
            warnings.append(precision_reason)
    except ValueError as exc:
        errors.append(str(exc))

    # ---- export helpers ------------------------------------------------
    from . import ffmpeg_tools
    info["ffmpeg"] = ffmpeg_tools.find_ffmpeg()
    info["ffmpeg_status"] = ffmpeg_tools.ffmpeg_status()
    # Video mode is authoritative when the resolved output is known;
    # the legacy export_video flag alone implies the default codec.
    _out_mode = output.get("mode") if output else None
    video_mode = (_out_mode == "video" if _out_mode
                  else bool(export_video))
    if video_mode:
        from . import output_module
        codec = str((output or {}).get("video_codec")
                    or "h264").lower()
        spec = output_module.CODEC_SPECS.get(codec) or {}
        encoder = spec.get("ffmpeg")
        info["video_codec"] = codec
        info["ffmpeg_encoder"] = encoder
        if not info["ffmpeg"]:
            # Not a blocker and not a skip: video encode auto-installs
            # the bundled ffmpeg. Sequence/EXR/still never need it.
            warnings.append("ffmpeg not found yet — it will be "
                            "installed automatically before encoding "
                            "(image sequence / EXR output never needs "
                            "ffmpeg)")
        elif encoder:
            available = ffmpeg_tools.encoder_available(encoder)
            info["ffmpeg_encoder_available"] = available
            if available is False:
                # ffmpeg exists but cannot encode the chosen codec:
                # auto-install will not replace a present binary, so
                # this used to burn the whole generate and fail at
                # encode. Block now, naming encoder + fix.
                errors.append(
                    f"ffmpeg at {info['ffmpeg']!r} has no "
                    f"{encoder} encoder, so "
                    f"{spec.get('label', codec)} video cannot be "
                    "encoded — install a full ffmpeg build with "
                    f"{encoder} and put it on PATH (or point "
                    "AMVFX_FFMPEG at one), choose a different video "
                    "codec/container, or use image sequence output "
                    "(no ffmpeg needed)")
            elif available is None:
                warnings.append(
                    f"could not verify that ffmpeg provides the "
                    f"{encoder} encoder for "
                    f"{spec.get('label', codec)} video; encoding may "
                    "fail at export — a full ffmpeg build on PATH "
                    "fixes it")
    from . import io_utils, speed as speed_mod
    info["exr_available"] = io_utils.has_exr()
    # Time estimate per speed profile, so the choice is informed
    # before a long alpha-1024 run starts.
    try:
        out_res = info.get("output_resolution") or [width, height]
        gpu = bool(((info.get("devices") or {}).get("onnx") or {})
                   .get("is_gpu"))
        # Suggest Settings first (video only -- a still has no
        # holds to measure): sample consecutive windows, measure
        # held frames, recommend a profile with the reason named.
        # The measured hold ratio then feeds the time estimates,
        # since held frames skip the model stages.
        info["suggestion"] = None
        if is_video:
            try:
                from . import suggest as suggest_mod
                # Measured with the same keep-blinks guard the
                # job will run, or the hold ratio (and the time
                # estimates fed by it) describe a different job.
                info["suggestion"] = suggest_mod.suggest_for_clip(
                    input_path,
                    info.get("frames_estimate") or 1,
                    out_res[0], out_res[1], gpu=gpu,
                    keep_blinks=keep_blinks,
                    # Sample inside the trim the job will process,
                    # never the whole clip (audit #5 remainder).
                    start_frame=start_frame, end_frame=end_frame,
                    max_frames=max_frames)
            except Exception:
                info["suggestion"] = None
        hold_ratio = (info["suggestion"] or {}).get(
            "hold_ratio") or 0.0
        # The chosen profile is estimated at its EFFECTIVE settings
        # (overrides + legacy alpha_quality, so a forced 1024 alpha
        # costs ~4x the alpha term); the other profiles are pure
        # profile estimates. Applying the user's overrides to every
        # profile flattened the comparison the estimates exist for
        # (explicit alpha 1024 made Ultra look like Quality).
        chosen_profile = (info.get("effective_settings") or {}).get(
            "speed_profile") or str(speed_profile or "balanced").lower()
        info["time_estimates"] = {}
        for name in ("ultra", "speed", "balanced", "quality"):
            overrides = {}
            if name == chosen_profile:
                overrides = {"alpha_size": alpha_size,
                             "depth_size": depth_size,
                             "marigold_steps": marigold_steps,
                             "alpha_quality": alpha_quality}
            info["time_estimates"][name] = \
                speed_mod.estimate_seconds(
                    info.get("frames_estimate") or 1,
                    out_res[0], out_res[1], passes, profile=profile,
                    speed_profile=name, gpu=gpu,
                    hold_ratio=hold_ratio, **overrides)
        info["speed_profile"] = chosen_profile
    except Exception:
        info["time_estimates"] = {}
    if export_exr and not info["exr_available"]:
        warnings.append("OpenEXR package not available — multi-layer "
                        "EXR will be skipped (sequences still export)")

    return {"ok": not errors, "errors": errors, "warnings": warnings,
            "info": info}


def summary_line(report):
    """One progress-line summary of a preflight report."""
    info = report.get("info") or {}
    bits = []
    if info.get("output_resolution"):
        w, h = info["output_resolution"]
        bits.append(f"{w}x{h}")
    if info.get("frames_estimate"):
        bits.append(f"{info['frames_estimate']} frame"
                    + ("s" if info["frames_estimate"] != 1 else ""))
    if info.get("fps"):
        bits.append(f"{info['fps']:.0f} fps")
    est = (info.get("time_estimates") or {}).get(
        info.get("speed_profile") or "balanced")
    if est:
        bits.append(f"~{est:.0f}s estimated "
                    f"({info.get('speed_profile') or 'balanced'})")
    onnx = ((info.get("devices") or {}).get("onnx") or {})
    if onnx.get("provider"):
        bits.append(
            f"ONNX {onnx['provider']} "
            f"{onnx.get('precision', 'fp32')}"
            + (f" (preference {onnx['provider_preference']})"
               if onnx.get("provider_preference") not in
               (None, "auto") else ""))
    alpha_src = (info.get("alpha_source") or {}).get("effective")
    if alpha_src and alpha_src != "model":
        bits.append(f"alpha {alpha_src}"
                    + (" passthrough" if alpha_src == "input"
                       else " key"))
    eff = info.get("effective_settings") or {}
    if eff:
        bits.append(f"will run alpha {eff['alpha_size']} · depth "
                    f"{eff['depth_size']} · steps "
                    f"{eff['marigold_steps']}"
                    + (" · keep-blinks on"
                       if eff.get("keep_blinks", True)
                       else " · keep-blinks OFF")
                    + (f" · ignored: "
                       f"{', '.join(eff['ignored_overrides'])}"
                       if eff.get("ignored_overrides") else ""))
    head = "Preflight OK" + (f" ({', '.join(bits)})" if bits else "")
    preview = info.get("output_preview") or {}
    if preview.get("settings_suffix"):
        bits.append("settings in folder name "
                    f"({preview['settings_suffix']})")
    if preview.get("output_dir"):
        head += f" -> {preview['output_dir']}"
        examples = preview.get("example_files") or []
        if examples:
            head += f" (e.g. {examples[0]}, manifest.json)"
    if report.get("warnings"):
        head += " — " + "; ".join(report["warnings"])
    return head
