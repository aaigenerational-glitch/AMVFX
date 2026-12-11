"""Generate preflight: fail in seconds, not after minutes of model work.

Before v0.116.0 a desktop generate installed/downloaded profile models
first and only then discovered a missing input, an undecodable clip, an
unwritable output folder, a trim range past the end of the video, or a
missing ffmpeg. ``check_generate`` probes everything checkable up front
and returns a JSON-safe report: ``errors`` block the job (each naming
the fix), ``warnings`` ride along into progress + the manifest, and
``info`` records what was actually probed (kind, resolution, fps,
frame count, device providers, ffmpeg/EXR availability, disk space).

It never downloads models and never decodes more than one frame.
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
                   max_width=0, output=None):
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
               "job_folder": naming.folder_name(out_dir)}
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
        if frames_est and width and height:
            # Rough: float passes in RAM + PNG/EXR/video on disk. Warn,
            # never block on an estimate.
            est = frames_est * width * height * max(1, len(passes)) * 4
            info["output_estimate_bytes"] = est
            if free < est:
                warnings.append(
                    f"low disk space: ~{est / 1e9:.1f} GB estimated "
                    f"output but only {free / 1e9:.1f} GB free at "
                    f"{anchor!r} — trim frames or free space")
    except OSError:
        pass

    # ---- dependencies for the passes actually requested ---------------
    needs_onnx = (any(p in passes for p in ("depth", "normal", "ao"))
                  or ("alpha" in passes and alpha_backend == "birefnet"))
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
        report = devices.device_report(device)
        info["devices"] = report
        for leg in ("onnx", "torch"):
            reason = (report.get(leg) or {}).get("fallback_reason")
            if reason and str(device).lower() == "gpu":
                warnings.append(reason)
    except ValueError as exc:
        errors.append(str(exc))

    # ---- export helpers ------------------------------------------------
    info["ffmpeg"] = shutil.which("ffmpeg")
    if export_video and is_video and not info["ffmpeg"]:
        warnings.append("ffmpeg not found on PATH — per-pass videos "
                        "will be skipped (image sequences still "
                        "export); install ffmpeg for video output")
    from . import io_utils
    info["exr_available"] = io_utils.has_exr()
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
    head = "Preflight OK" + (f" ({', '.join(bits)})" if bits else "")
    preview = info.get("output_preview") or {}
    if preview.get("output_dir"):
        head += f" -> {preview['output_dir']}"
        examples = preview.get("example_files") or []
        if examples:
            head += f" (e.g. {examples[0]}, manifest.json)"
    if report.get("warnings"):
        head += " — " + "; ".join(report["warnings"])
    return head
