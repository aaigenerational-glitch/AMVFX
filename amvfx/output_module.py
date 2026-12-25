"""AE-style Output Module: one primary output, valid combinations only.

John's rule (2026-12-11): the primary pass output is mutually
exclusive -- an Image Sequence OR a Video (multi-layer EXR is either
its own primary mode or an explicitly chosen companion, never a
silent extra). Before this module a job exported PNG sequences AND
per-pass videos AND EXR by default, a JPEG/TIFF sequence also left a
duplicate PNG mirror sequence, and impossible container/codec pairs
(ProRes in MP4, H.264 in WebM, VP9 in MOV) were accepted, burned the
whole generate, then failed inside ffmpeg as a mere warning.

Format facts cross-checked against Adobe's official After Effects
supported-file-formats / rendering docs (helpx.adobe.com, accessed
2026-12-11: TIFF import/export 8- and 16-bpc, Apple ProRes import/
export in QuickTime, H.265 in a QuickTime .mov container, output
module settings determine format + compression) and ffmpeg's muxer
rules as this app encodes them. AMVFX encodes passes as pictures, so
no video codec here carries a real alpha channel: the alpha pass is
a grayscale movie/sequence, not transparency -- say so, don't imply.
"""
import math
import numbers
import os

from . import naming

OUTPUT_MODES = ("sequence", "video", "exr")

# container -> codecs this app will actually encode into it.
CONTAINER_CODECS = {
    "mp4": ("h264", "h265"),
    "mov": ("h264", "h265", "prores"),
    "mkv": ("h264", "h265", "vp9"),
    "webm": ("vp9",),
}
# Sensible codec when migrating a stored invalid pair.
CONTAINER_DEFAULT_CODEC = {"mp4": "h264", "mov": "prores",
                           "mkv": "h264", "webm": "vp9"}

CODEC_SPECS = {
    "h264": {"label": "H.264", "ffmpeg": "libx264", "pix_fmt": "yuv420p",
             "bit_depth": 8, "chroma": "4:2:0", "alpha": False,
             "quality": "crf", "lossless": False},
    "h265": {"label": "H.265/HEVC", "ffmpeg": "libx265",
             "pix_fmt": "yuv420p", "bit_depth": 8, "chroma": "4:2:0",
             "alpha": False, "quality": "crf", "lossless": False},
    "prores": {"label": "Apple ProRes 422 HQ", "ffmpeg": "prores_ks",
               "pix_fmt": "yuv422p10le", "bit_depth": 10,
               "chroma": "4:2:2", "alpha": False,
               "quality": "profile", "lossless": False},
    "vp9": {"label": "VP9", "ffmpeg": "libvpx-vp9", "pix_fmt": "yuv420p",
            "bit_depth": 8, "chroma": "4:2:0", "alpha": False,
            "quality": "crf", "lossless": False},
}

IMAGE_SPECS = {
    "png": {"label": "PNG", "ext": ".png", "bit_depth": 8,
            "lossless": True, "alpha": True, "quality": "compression"},
    "jpeg": {"label": "JPEG", "ext": ".jpg", "bit_depth": 8,
             "lossless": False, "alpha": False, "quality": "quality"},
    "tiff": {"label": "TIFF", "ext": ".tif", "bit_depth": 16,
             "lossless": True, "alpha": True, "quality": "none"},
}

VIDEO_EXTS = (".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v")


def is_video_input(path):
    return os.path.splitext(str(path))[1].lower() in VIDEO_EXTS


def validate_video_combo(container, codec):
    """(container, codec) lowercased, or ValueError naming the fix."""
    container = str(container).lower()
    codec = str(codec).lower()
    if container not in CONTAINER_CODECS:
        raise ValueError("video_container must be one of "
                         f"{tuple(CONTAINER_CODECS)}, got {container!r}")
    if codec not in CODEC_SPECS:
        raise ValueError("video_codec must be one of "
                         f"{tuple(CODEC_SPECS)}, got {codec!r}")
    if codec not in CONTAINER_CODECS[container]:
        valid = ", ".join(CONTAINER_CODECS[container])
        homes = ", ".join(c.upper() for c, cs in CONTAINER_CODECS.items()
                          if codec in cs)
        raise ValueError(
            f"{CODEC_SPECS[codec]['label']} cannot go in a "
            f"{container.upper()} container (valid here: {valid}); "
            f"use {homes} for {codec}, or pick a valid codec")
    return container, codec


def migrate_video_combo(container, codec):
    """Stored settings: keep a valid pair, repair an invalid one to the
    container's default codec instead of feeding ffmpeg nonsense."""
    container = str(container).lower()
    codec = str(codec).lower()
    if container not in CONTAINER_CODECS:
        container = "mp4"
    if codec not in CONTAINER_CODECS[container]:
        codec = CONTAINER_DEFAULT_CODEC[container]
    return container, codec


def resolve(input_path, output_mode=None, exr_companion=None,
            export_png=None, export_mp4=None, export_exr=None,
            image_format="png", video_container="mp4",
            video_codec="h264"):
    """Resolve primary mode + EXR companion, validating everything.

    Legacy flags (export_png/export_mp4/export_exr, None = unspecified)
    still map: png-only -> sequence, mp4-only -> video, exr -> the
    companion. Asking for both a sequence and a video is now an error
    with the migration named, not a silent triple export. A still
    image forces sequence (or EXR) -- there is no movie to encode.
    """
    image_format = str(image_format).lower()
    if image_format not in IMAGE_SPECS:
        raise ValueError("image_format must be one of "
                         f"{tuple(IMAGE_SPECS)}, got {image_format!r}")
    is_video = is_video_input(input_path)
    warnings = []

    # Strict bools: bool("false") is True, so a JSON/hand-edited
    # string used to silently enable the EXR companion (and its
    # extra export) when the user had said the opposite.
    for _name, _value in (("exr_companion", exr_companion),
                          ("export_exr", export_exr),
                          ("export_png", export_png),
                          ("export_mp4", export_mp4)):
        if _value is not None and not isinstance(_value, bool):
            raise ValueError(
                f"{_name} must be true or false, got {_value!r} "
                "(a string like 'false' used to count as true and "
                "silently enable the opposite output)")
    if exr_companion is None:
        exr_companion = bool(export_exr)
    elif export_exr is not None and export_exr != exr_companion:
        raise ValueError("export_exr and exr_companion disagree; "
                         "pass only exr_companion")

    if output_mode is not None:
        mode = str(output_mode).lower()
        if mode not in OUTPUT_MODES:
            raise ValueError(f"output_mode must be one of {OUTPUT_MODES}, "
                             f"got {output_mode!r}")
        if export_png and mode != "sequence":
            raise ValueError(f"output_mode={mode!r} conflicts with "
                             "export_png=True; the primary output is "
                             "exclusive (sequence OR video OR exr)")
        if export_mp4 and mode != "video":
            raise ValueError(f"output_mode={mode!r} conflicts with "
                             "export_mp4=True; the primary output is "
                             "exclusive (sequence OR video OR exr)")
    elif export_png and export_mp4:
        raise ValueError(
            "export_png and export_mp4 together are no longer a thing: "
            "the primary output is exclusive -- pass "
            "output_mode='sequence' or output_mode='video' "
            "(multi-layer EXR can ride along via exr_companion=True)")
    elif export_mp4:
        mode = "video"
    elif export_png:
        mode = "sequence"
    elif export_png is False and export_mp4 is False:
        if exr_companion:
            mode = "exr"
            exr_companion = False  # it IS the primary output now
        else:
            raise ValueError("no output selected: enable a sequence, "
                             "video, or EXR output")
    elif export_png is False:
        mode = "video"
    elif export_mp4 is False:
        mode = "sequence"
    else:
        # Default: image-model workflows are frame-by-frame; the
        # sequence is the clear default for stills and video alike.
        mode = "sequence"

    # The container/codec pair only decides anything in video mode.
    # A stored invalid pair (e.g. ProRes-in-MP4 left in settings)
    # used to block a sequence/EXR job that would never encode a
    # movie; now it warns, is repaired to a valid pair for whenever
    # video IS chosen, and the chosen output proceeds. Video mode
    # still validates strictly -- there the pair is the job.
    if mode == "video":
        video_container, video_codec = validate_video_combo(
            video_container, video_codec)
    else:
        try:
            video_container, video_codec = validate_video_combo(
                video_container, video_codec)
        except ValueError:
            repaired = migrate_video_combo(video_container, video_codec)
            warnings.append(
                f"stored video settings {str(video_container).lower()}/"
                f"{str(video_codec).lower()} are not a valid "
                f"container/codec pair; ignored for {mode} output "
                f"and repaired to {repaired[0]}/{repaired[1]} for "
                "when video output is chosen")
            video_container, video_codec = repaired

    if mode == "video" and not is_video:
        raise ValueError(
            "output_mode='video' needs a video input; a still image "
            "forces an image sequence (output_mode='sequence') or "
            "multi-layer EXR (output_mode='exr')")
    if mode == "exr":
        exr_companion = False

    if mode == "sequence" and image_format == "jpeg":
        warnings.append(
            "JPEG is lossy 8-bit with no alpha: fine for previews, "
            "unsuitable for data passes (depth/normal/alpha/AO) -- "
            "use PNG or 16-bit TIFF for compositing data")
    if mode == "video":
        spec = CODEC_SPECS[video_codec]
        if spec["quality"] == "profile":
            warnings.append(
                f"{spec['label']} quality is fixed by profile; the "
                "CRF setting does not apply")
        warnings.append(
            f"{spec['label']} carries no alpha channel: the alpha "
            "pass exports as a grayscale movie, not transparency")
    return {"mode": mode, "exr_companion": bool(exr_companion),
            "image_format": image_format,
            "video_container": video_container,
            "video_codec": video_codec, "is_video_input": is_video,
            "warnings": warnings}


def describe(resolved, passes, starting_frame=None,
             exr_written=None):
    """Exact files a job will produce, for UI/manifest honesty.

    ``starting_frame`` (or resolved["starting_frame"]) is reflected
    in the frame pattern: a job numbered from frame 100 used to
    describe itself as frame_%04d, implying a frame_0000 that will
    never exist. ``exr_written=False`` (companion requested but
    OpenEXR unavailable) drops the EXR entry: the manifest used to
    list exr/frame_%04d.exr for a folder that was never written,
    so hosts chased a missing sequence. None = planned (preflight)."""
    mode = resolved["mode"]
    if starting_frame is None:
        starting_frame = resolved.get("starting_frame", 0)
    try:
        starting_frame = int(starting_frame or 0)
    except (TypeError, ValueError):
        starting_frame = 0
    suffix = (f" (from frame_{starting_frame:04d})"
              if starting_frame else "")
    files = []
    if mode == "sequence":
        ext = IMAGE_SPECS[resolved["image_format"]]["ext"]
        files += [f"{p}/frame_%04d{ext}{suffix}" for p in passes]
    elif mode == "video":
        files += [f"{p}.{resolved['video_container']}" for p in passes]
    if mode == "exr" or (resolved["exr_companion"]
                          and exr_written is not False):
        files.append(
            f"exr/frame_%04d.exr{suffix} (multi-layer, all passes)")
    files.append("manifest.json")
    return files


def summary(resolved, passes):
    return ("Output module: " + resolved["mode"]
            + (" + EXR companion" if resolved["exr_companion"] else "")
            + " -> " + ", ".join(describe(resolved, passes)))


# --- Output-folder collision policy -------------------------------------
# Desktop re-runs default to the same "<clip>_amvfx" folder. Before
# this, a shorter/fewer-pass/video-mode re-run left the previous job's
# extra frames, dropped pass folders and old per-pass movies sitting
# next to the new manifest -- relight/player/AE then read a chimera of
# two jobs, and a video-mode job silently kept its old sequence (the
# exact second export the Output Module forbids). Policies:
#   overwrite (default): remove only AMVFX-managed outputs of the old
#     job (pass frame_* files, exr frames, per-pass movies, relit/
#     preset previews, manifest) just before exporting the new one --
#     unrelated user files in the folder are never touched, and a
#     cancelled/failed generate leaves the old job intact because
#     cleaning happens after generation, at export time.
#   fail: refuse before any decode/model work if managed outputs exist.
#   version: write to "<out>_2", "<out>_3", ... first unused folder.
COLLISION_POLICIES = ("overwrite", "fail", "version")
_SEQ_EXTS = (".png", ".jpg", ".jpeg", ".tif", ".tiff")
_VIDEO_FILE_EXTS = (".mp4", ".mov", ".mkv", ".webm")
_MANAGED_FILES = ("manifest.json", "contact_sheet.png",
                  "relight_settings.json", "relit.mp4",
                  "relit.mov", "relit.mkv", "relit.webm",
                  "relit_preview.png",
                  # Fusion/Nuke layouts (host_layout.write_layouts)
                  # describe the previous job's passes; leaving
                  # them after an overwrite points hosts at stale
                  # or missing sequences.
                  "AMVFX_Fusion.setting", "AMVFX_Nuke.nk")


def validate_collision_policy(policy):
    policy = str(policy or "overwrite").lower()
    if policy not in COLLISION_POLICIES:
        raise ValueError(f"collision_policy must be one of "
                         f"{COLLISION_POLICIES}, got {policy!r}")
    return policy


def _managed_frame_files(out_dir, passes):
    """Relative paths of frame files AMVFX itself writes."""
    found = []
    # relit_exr: the relight also-EXR companion's own folder
    # (v0.290.0) -- omitted here, a Generate overwrite left the
    # previous clip's relit EXR beside the new manifest and
    # collision_policy='fail' never saw it.
    for sub in list(passes) + ["exr", "relit", "relit_exr"]:
        folder = os.path.join(out_dir, sub)
        if not os.path.isdir(folder):
            continue
        for fn in sorted(os.listdir(folder)):
            low = fn.lower()
            if low.startswith("frame_") and low.endswith(
                    _SEQ_EXTS + (".exr",)):
                found.append(os.path.join(sub, fn))
    return found


def existing_managed_outputs(out_dir, passes):
    """Managed outputs of a previous job in out_dir (relative paths)."""
    if not os.path.isdir(out_dir):
        return []
    found = _managed_frame_files(out_dir, passes)
    for name in _MANAGED_FILES:
        if os.path.isfile(os.path.join(out_dir, name)):
            found.append(name)
    for p in passes:
        for ext in _VIDEO_FILE_EXTS:
            if os.path.isfile(os.path.join(out_dir, p + ext)):
                found.append(p + ext)
    nc_dir = os.path.join(out_dir, "normalcrafter_out")
    if os.path.isdir(nc_dir):
        for root, _dirs, files in os.walk(nc_dir):
            for fn in sorted(files):
                if fn.lower().endswith(".png"):
                    found.append(os.path.relpath(
                        os.path.join(root, fn), out_dir))
    preview_dir = os.path.join(out_dir, "preset_previews")
    if os.path.isdir(preview_dir):
        for fn in sorted(os.listdir(preview_dir)):
            if fn.lower().endswith((".png", ".json")):
                found.append(os.path.join("preset_previews", fn))
    return sorted(found)


def resolve_output_dir(out_dir, policy, passes):
    """Actual folder to write, per policy. 'fail' raises naming the
    existing job; 'version' picks the first unused sibling; both run
    before generation so no model work is wasted. 'overwrite' returns
    out_dir unchanged (cleaning is deferred to export time)."""
    policy = validate_collision_policy(policy)
    if policy == "overwrite":
        return out_dir
    existing = existing_managed_outputs(out_dir, passes)
    if policy == "fail":
        if existing:
            raise ValueError(
                f"output folder {out_dir} already holds an AMVFX job "
                f"({len(existing)} managed file(s), e.g. "
                f"{existing[0]}); collision_policy='fail' refuses to "
                "touch it -- pick another folder, or use 'overwrite' "
                "(replaces only AMVFX outputs) or 'version' "
                "(writes to a _2/_3 sibling)")
        return out_dir
    # version: any non-empty folder counts as taken, so a new job
    # never mixes into a folder holding unrelated user files either.
    if not os.path.isdir(out_dir) or not os.listdir(out_dir):
        return out_dir
    for n in range(2, 1000):
        # Length-fitted: "_2" must not push a near-limit folder
        # component past 255 (it did: 254 -> 256, uncreatable).
        candidate = naming.versioned_sibling(out_dir, n)
        if not os.path.isdir(candidate) or not os.listdir(candidate):
            return candidate
    raise ValueError(f"no free versioned output folder near {out_dir}")


def clean_managed_outputs(out_dir, passes, warnings=None):
    """Remove a previous job's managed outputs; return removed paths.

    Only files AMVFX writes are removed (frame_* in pass/exr/relit
    folders, per-pass movies, manifest, relight/preset-preview
    artefacts, Fusion/Nuke layouts). Anything else in the folder
    -- including non-frame files inside a pass folder -- is left
    exactly as found. Empty managed folders are removed so a
    dropped pass leaves no husk.

    A stale file that cannot be deleted (locked by a host app,
    read-only) is NOT swallowed: pass a list as ``warnings`` to
    receive one message per undeletable file naming it, so the
    caller can surface that the folder still holds a previous
    job's artefact next to the new manifest.
    """
    removed = []
    for rel in existing_managed_outputs(out_dir, passes):
        path = os.path.join(out_dir, rel)
        try:
            os.unlink(path)
            removed.append(rel)
        except OSError as exc:
            if warnings is not None:
                warnings.append(
                    f"could not remove stale file {rel} from the "
                    f"previous job ({exc}) — it may describe the "
                    "old job; close any app holding it and delete "
                    "it manually")
    for sub in list(passes) + ["exr", "relit", "relit_exr",
                               "preset_previews"]:
        try:
            os.rmdir(os.path.join(out_dir, sub))  # only if now empty
        except OSError:
            pass
    return removed


# --- AE Output Module / Format Options (John, 2026-12-20) ----------
# One options dict honoured by Generate + Relight export. Every
# control the UI shows must change the bytes written; validation
# refuses values ffmpeg/the writers cannot honour instead of
# silently ignoring them.
OPTION_DEFAULTS = {
    "channels": "rgb",            # rgb | alpha | rgb_alpha
    "depth": 8,                   # 8 | 16 (sequence formats)
    "premultiplied": True,        # AE Color: Premultiplied/Straight
    "resize_width": 0, "resize_height": 0, "resize_percent": 0,
    "lock_aspect": True,
    # Fit inside resize_width x resize_height, never upscale
    # (export presets: a 720p clip must not become a fake 4K
    # YouTube upload or a padded 1080x1920 TikTok file).
    "resize_fit_only": False,
    "crop_top": 0, "crop_bottom": 0, "crop_left": 0, "crop_right": 0,
    "jpeg_quality": 95, "png_compression": 3,
    "rate_control": "crf",        # crf | cbr | vbr
    "bitrate_mbps": 15.0, "max_bitrate_mbps": 0.0,
    "keyframe_distance": 0,       # 0 = encoder default
    "codec_profile": "", "codec_level": "",
    "hardware_encoding": "software",  # software|auto|nvenc|qsv|videotoolbox|vaapi|amf
    "prores_profile": 3,          # 0 proxy .. 5 4444 XQ
    "skip_existing": False,
    "starting_frame": 0,
    "exr_depth": "half",          # half | float
    "exr_compression": "zip",     # zip | none | rle | piz
}
_HARDWARE = ("software", "auto", "nvenc", "qsv", "videotoolbox",
             "vaapi", "amf")
# Codec profile/level allowlists: a free-form token used to reach
# ffmpeg verbatim and fail (or worse, be ignored) after generation.
_CODEC_PROFILES = {
    "h264": ("baseline", "main", "high", "high10", "high422",
             "high444"),
    "h265": ("main", "main10", "main12"),
    "vp9": (),
    "prores": (),
}
# Profiles that are NOT 8-bit 4:2:0: the pixel format that makes
# the stream actually that profile. -profile:v alone does not
# change the pixel format (x264/x265 profile restricts tools;
# pix_fmt carries bit depth/chroma), so high10/main10/main12/
# high422/high444 used to encode plain 8-bit yuv420p while the
# manifest claimed the requested profile. Software encoders only:
# the hardware paths here feed 8-bit nv12/yuv420p surfaces.
CODEC_PROFILE_PIX_FMT = {
    "high10": "yuv420p10le",
    "high422": "yuv422p10le",
    "high444": "yuv444p10le",
    "main10": "yuv420p10le",
    "main12": "yuv420p12le",
}
_CODEC_LEVELS = {
    "h264": ("1", "1b", "1.1", "1.2", "1.3", "2", "2.1", "2.2",
             "3", "3.1", "3.2", "4", "4.1", "4.2", "5", "5.1",
             "5.2", "6", "6.1", "6.2"),
    "h265": ("1", "2", "2.1", "3", "3.1", "4", "4.1", "5", "5.1",
             "5.2", "6", "6.1", "6.2"),
    "vp9": (),
    "prores": (),
}


def _finite_number(key, value):
    if isinstance(value, bool) or not isinstance(value, numbers.Real):
        raise ValueError(f"{key} must be a number, got {value!r}")
    # Finite-check BEFORE int(): int(inf)/int(nan) raise
    # OverflowError/ValueError with messages that name neither the
    # option nor the fix, and huge ints must not reach float().
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError(f"{key} must be finite, got {value!r}")
    return value


def _int_option(opts, key, lo, hi, truncate=False):
    v = _finite_number(key, opts[key])
    if not lo <= v <= hi or (int(v) != v and not truncate):
        raise ValueError(
            f"{key} must be an integer in [{lo}, {hi}], got {v!r}")
    # truncate=True (jpeg_quality/png_compression): the writers
    # int() these, so 95.1 and 95.9 write identical bytes and must
    # validate/fingerprint identically instead of one being refused
    # and the other a different job.
    opts[key] = int(v)


def _float_option(opts, key, lo, hi):
    v = _finite_number(key, opts[key])
    if not lo <= v <= hi:
        raise ValueError(f"{key} must be in [{lo}, {hi}], got {v!r}")
    opts[key] = float(v)


def validate_options(options, mode=None, image_format=None,
                     codec=None, passes=None, exr_companion=None):
    """Validated options dict, or ValueError naming the fix.

    Optional context (mode/image_format/codec/passes) enables the
    cross-checks that need it -- JPEG+16-bit, channels without an
    alpha pass, hardware encoding for VP9/ProRes, options that
    cannot change the bytes in the chosen mode -- so callers that
    know the job fail BEFORE generation instead of inside ffmpeg
    or the image writer after it. Without context only the
    context-free rules apply (back-compat for stored settings)."""
    opts = dict(OPTION_DEFAULTS)
    if options is not None:
        if not isinstance(options, dict):
            raise ValueError("output_options must be an object")
        unknown = set(options) - set(OPTION_DEFAULTS)
        if unknown:
            raise ValueError(
                f"unknown output option(s) {sorted(unknown)}; valid: "
                f"{sorted(OPTION_DEFAULTS)}")
        opts.update(options)
    if mode is not None:
        mode = str(mode).lower()
        if mode not in OUTPUT_MODES:
            raise ValueError(f"output mode must be one of "
                             f"{OUTPUT_MODES}, got {mode!r}")
    if image_format is not None:
        image_format = str(image_format).lower()
        if image_format not in IMAGE_SPECS:
            raise ValueError(f"image_format must be one of "
                             f"{tuple(IMAGE_SPECS)}, "
                             f"got {image_format!r}")
    if codec is not None:
        codec = str(codec).lower()
        if codec not in CODEC_SPECS:
            raise ValueError(f"video codec must be one of "
                             f"{tuple(CODEC_SPECS)}, got {codec!r}")
    if opts["channels"] not in ("rgb", "alpha", "rgb_alpha"):
        raise ValueError("channels must be rgb, alpha or rgb_alpha")
    _int_option(opts, "depth", 8, 16)
    if opts["depth"] not in (8, 16):
        raise ValueError("depth must be 8 or 16")
    if opts["rate_control"] not in ("crf", "cbr", "vbr"):
        raise ValueError("rate_control must be crf, cbr or vbr")
    if opts["hardware_encoding"] not in _HARDWARE:
        raise ValueError(f"hardware_encoding must be one of {_HARDWARE}")
    if opts["exr_depth"] not in ("half", "float"):
        raise ValueError("exr_depth must be half or float")
    if opts["exr_compression"] not in ("zip", "none", "rle", "piz"):
        raise ValueError("exr_compression must be zip/none/rle/piz")
    _int_option(opts, "resize_width", 0, 16384)
    _int_option(opts, "resize_height", 0, 16384)
    for k in ("crop_top", "crop_bottom", "crop_left", "crop_right"):
        _int_option(opts, k, 0, 10 ** 9)
    _int_option(opts, "keyframe_distance", 0, 10000)
    _int_option(opts, "starting_frame", 0, 999999)
    _int_option(opts, "jpeg_quality", 1, 100, truncate=True)
    _int_option(opts, "png_compression", 0, 9, truncate=True)
    _int_option(opts, "prores_profile", 0, 5)
    _float_option(opts, "resize_percent", 0, 400)
    _float_option(opts, "bitrate_mbps", 0.1, 1000)
    _float_option(opts, "max_bitrate_mbps", 0, 1000)
    for k in ("premultiplied", "lock_aspect", "skip_existing",
              "resize_fit_only"):
        if not isinstance(opts[k], bool):
            raise ValueError(f"{k} must be true or false")
    if opts["resize_percent"] and (opts["resize_width"]
                                   or opts["resize_height"]):
        raise ValueError(
            "resize_percent and resize_width/resize_height are "
            "mutually exclusive -- set a percent OR explicit "
            "dimensions, not both (one used to silently win)")
    if opts["resize_fit_only"] and not (
            opts["resize_width"] and opts["resize_height"]):
        raise ValueError(
            "resize_fit_only needs both resize_width and "
            "resize_height (the box to fit inside without "
            "upscaling) -- set both, or turn resize_fit_only off")
    if opts["max_bitrate_mbps"] and opts["rate_control"] != "vbr":
        raise ValueError(
            "max_bitrate_mbps only applies with rate_control='vbr' "
            f"(got rate_control={opts['rate_control']!r}); in crf/cbr "
            "mode it changed nothing -- set rate_control='vbr' or "
            "clear max_bitrate_mbps")
    for k in ("codec_profile", "codec_level"):
        if not isinstance(opts[k], str) or \
                any(c in opts[k] for c in " \t;|&$`"):
            raise ValueError(f"{k} must be a simple token")
        opts[k] = opts[k].strip().lower()
    if codec is not None:
        profiles = _CODEC_PROFILES[codec]
        levels = _CODEC_LEVELS[codec]
        if opts["codec_profile"] and \
                opts["codec_profile"] not in profiles:
            raise ValueError(
                f"codec_profile {opts['codec_profile']!r} is not "
                f"valid for {codec}"
                + (f" (valid: {', '.join(profiles)})" if profiles
                   else " -- this codec takes no profile; clear "
                        "codec_profile (ProRes quality is "
                        "prores_profile)"))
        if opts["codec_level"] and opts["codec_level"] not in levels:
            raise ValueError(
                f"codec_level {opts['codec_level']!r} is not valid "
                f"for {codec}"
                + (f" (valid: {', '.join(levels)})" if levels
                   else " -- this codec takes no level; clear "
                        "codec_level"))
    else:
        all_profiles = sorted({p for ps in _CODEC_PROFILES.values()
                               for p in ps})
        all_levels = sorted({lv for ls in _CODEC_LEVELS.values()
                             for lv in ls})
        if opts["codec_profile"] and \
                opts["codec_profile"] not in all_profiles:
            raise ValueError(
                f"codec_profile must be one of {all_profiles}, "
                f"got {opts['codec_profile']!r}")
        if opts["codec_level"] and \
                opts["codec_level"] not in all_levels:
            raise ValueError(
                f"codec_level must be one of {all_levels}, "
                f"got {opts['codec_level']!r}")
    # --- context cross-checks (only when the caller knows) ---
    if passes is not None and opts["channels"] in ("alpha",
                                                   "rgb_alpha") \
            and "alpha" not in passes:
        raise ValueError(
            f"channels={opts['channels']} needs an alpha pass in "
            f"the job, but passes are {sorted(passes)} -- add the "
            "alpha pass or set channels='rgb'")
    if codec in ("vp9", "prores") and \
            opts["hardware_encoding"] not in ("software", "auto"):
        raise ValueError(
            f"hardware_encoding={opts['hardware_encoding']!r} has "
            f"no {codec} encoder here -- {codec} encodes in "
            "software; set hardware_encoding='software' (or 'auto' "
            "to fall back with a note)")
    if opts["codec_profile"] in CODEC_PROFILE_PIX_FMT and \
            opts["hardware_encoding"] not in ("software", "auto"):
        raise ValueError(
            f"codec_profile={opts['codec_profile']!r} needs the "
            f"{CODEC_PROFILE_PIX_FMT[opts['codec_profile']]} pixel "
            "format, which the hardware encoders here cannot feed "
            "(they take 8-bit surfaces, so the movie would silently "
            "be 8-bit 4:2:0) -- set hardware_encoding='software' "
            "(or 'auto', which falls back to software with a note) "
            "or clear codec_profile")
    if codec == "prores" and opts["rate_control"] != "crf":
        raise ValueError(
            "ProRes quality is fixed by prores_profile; "
            f"rate_control={opts['rate_control']!r} cannot apply -- "
            "set rate_control='crf' (the default) and choose a "
            "prores_profile")
    if mode == "sequence" and image_format == "jpeg":
        if opts["depth"] == 16:
            raise ValueError(
                "JPEG is 8-bit only: depth=16 cannot apply -- set "
                "depth=8, or choose PNG/TIFF for 16-bit")
        if opts["channels"] == "rgb_alpha":
            raise ValueError(
                "JPEG cannot carry an alpha channel: "
                "channels='rgb_alpha' needs PNG or TIFF")
    if mode == "video":
        if opts["channels"] != "rgb":
            raise ValueError(
                f"channels={opts['channels']!r} cannot apply to "
                "video output: pass movies carry no alpha channel "
                "(the alpha pass exports as a grayscale movie) -- "
                "set channels='rgb', or use an image sequence / "
                "EXR for alpha channels")
        if opts["depth"] != 8:
            raise ValueError(
                "depth=16 cannot apply to video output (codec bit "
                "depth is fixed by the codec/profile) -- set "
                "depth=8, or use a 16-bit image sequence / EXR")
        if opts["skip_existing"]:
            raise ValueError(
                "skip_existing applies to image-sequence/EXR "
                "frames; video output always re-encodes -- turn "
                "skip_existing off for video")
    if mode == "exr":
        if opts["channels"] != "rgb":
            raise ValueError(
                f"channels={opts['channels']!r} cannot apply to "
                "multi-layer EXR (every pass is its own layer, "
                "alpha included) -- set channels='rgb'")
        if opts["depth"] != 8:
            raise ValueError(
                "depth cannot apply to multi-layer EXR -- EXR "
                "precision is exr_depth ('half'/'float'); set "
                "depth=8")
    return opts


def scoped_options(opts, mode=None, image_format=None, codec=None,
                   exr_companion=False):
    """Only the options that can change this job's bytes.

    Fingerprints used to record every non-default option, so a
    JPEG-quality tweak busted resume for a PNG job (and a ProRes
    profile for an H.264 job) while int-valued floats (95.1 vs
    95.9, both written as 95) read as different jobs. validate_
    options already normalises int fields to int; this drops the
    mode/codec/format-irrelevant rest."""
    keep = {"resize_width", "resize_height", "resize_percent",
            "crop_top", "crop_bottom", "crop_left", "crop_right",
            "starting_frame", "skip_existing"}
    if opts.get("resize_width") or opts.get("resize_height") \
            or opts.get("resize_percent"):
        keep.add("lock_aspect")
    if opts.get("resize_width") and opts.get("resize_height"):
        keep.add("resize_fit_only")
    if mode == "sequence":
        keep.add("channels")
        if opts.get("channels") == "rgb_alpha":
            keep.add("premultiplied")
        if image_format == "jpeg":
            keep.add("jpeg_quality")
        elif image_format == "png":
            keep.add("png_compression")
            keep.add("depth")
        elif image_format == "tiff":
            keep.add("depth")
        else:
            keep.update(("depth", "jpeg_quality", "png_compression"))
    elif mode == "video":
        keep.update(("hardware_encoding", "keyframe_distance"))
        if codec == "prores":
            keep.add("prores_profile")
        else:
            keep.update(("rate_control", "codec_profile",
                         "codec_level"))
            if opts.get("rate_control") in ("cbr", "vbr"):
                keep.add("bitrate_mbps")
            if opts.get("rate_control") == "vbr":
                keep.add("max_bitrate_mbps")
    elif mode is None:
        keep = set(OPTION_DEFAULTS)
    if mode == "exr" or exr_companion:
        keep.update(("exr_depth", "exr_compression"))
    return {k: opts[k] for k in sorted(keep) if k in opts}


# ~100 MP: one float32 RGBA pass frame is ~1.6 GB there, before
# the other passes -- a resize typo used to pass validation,
# burn the whole generate, then OOM/fail at export.
MAX_OUTPUT_PIXELS = 100_000_000


def validate_output_geometry(width, height, opts):
    """(w, h) the export will write, refusing impossible crop /
    absurd resize against the REAL source dimensions. Callers
    with decoded frames run this BEFORE model work: crop_left=
    5000 on a 1920-wide clip used to validate clean, generate
    for minutes, and only fail in transform_frame at export."""
    try:
        w, h = output_dimensions(width, height, opts)
    except ValueError:
        raise ValueError(
            f"crop top={opts.get('crop_top', 0)} "
            f"bottom={opts.get('crop_bottom', 0)} "
            f"left={opts.get('crop_left', 0)} "
            f"right={opts.get('crop_right', 0)} leaves nothing of "
            f"the {width}x{height} source -- reduce the crop so "
            "at least one pixel remains") from None
    if w * h > MAX_OUTPUT_PIXELS:
        raise ValueError(
            f"resize would export {w}x{h} ({w * h / 1e6:.0f} MP, "
            f"over the {MAX_OUTPUT_PIXELS // 1_000_000} MP budget "
            "-- each float pass frame alone would need gigabytes) "
            "-- reduce resize_width/resize_height/resize_percent")
    return w, h


def output_dimensions(width, height, opts):
    """(w, h) transform_frame produces for a width x height frame
    (crop -> resize; channels do not change dimensions)."""
    w, h = int(width), int(height)
    w -= opts.get("crop_left", 0) + opts.get("crop_right", 0)
    h -= opts.get("crop_top", 0) + opts.get("crop_bottom", 0)
    if w < 1 or h < 1:
        raise ValueError(
            f"crop leaves nothing of {width}x{height}")
    tw = opts.get("resize_width", 0)
    th = opts.get("resize_height", 0)
    if opts.get("resize_percent"):
        tw = max(1, round(w * opts["resize_percent"] / 100))
        th = max(1, round(h * opts["resize_percent"] / 100))
    elif tw or th:
        if opts.get("lock_aspect", True):
            if tw and not th:
                th = max(1, round(h * tw / w))
            elif th and not tw:
                tw = max(1, round(w * th / h))
            elif tw and th:
                scale = min(tw / w, th / h)
                if opts.get("resize_fit_only") and scale >= 1:
                    return w, h
                tw = max(1, round(w * scale))
                th = max(1, round(h * scale))
        else:
            tw, th = tw or w, th or h
    return (tw or w), (th or h)


def transform_frame(arr, alpha, opts):
    """Crop -> resize -> channels/premultiply, AE order."""
    import numpy as np
    a = np.asarray(arr, dtype=np.float32)
    if a.ndim not in (2, 3) or 0 in a.shape:
        raise ValueError(
            f"transform_frame needs a (H, W) or (H, W, C) frame, "
            f"got shape {a.shape}")
    h, w = a.shape[:2]
    if alpha is not None:
        alpha = np.asarray(alpha, dtype=np.float32)
        if alpha.ndim == 3 and alpha.shape[:2] == (h, w) \
                and alpha.shape[2] in (1, 3):
            # Relight reads pass frames as RGB, so its alpha
            # arrives grey-replicated (H, W, 3); accept that (and
            # H, W, 1) by reducing to the single matte channel.
            # Channels that disagree are not a matte at all.
            if alpha.shape[2] == 3 and not (
                    np.allclose(alpha[..., 0], alpha[..., 1])
                    and np.allclose(alpha[..., 0], alpha[..., 2])):
                raise ValueError(
                    f"alpha shape {alpha.shape} has differing "
                    "channels; a matte must be single-channel or "
                    "grey-replicated")
            alpha = alpha[..., 0]
        if alpha.shape != (h, w):
            # A mismatched matte used to broadcast/crop/resize into
            # a silently wrong composite (or crash inside cv2).
            raise ValueError(
                f"alpha shape {alpha.shape} does not match frame "
                f"shape {(h, w)}")
    if opts.get("resize_percent") and (opts.get("resize_width")
                                       or opts.get("resize_height")):
        raise ValueError(
            "resize_percent and resize_width/resize_height are "
            "mutually exclusive -- set a percent OR explicit "
            "dimensions, not both")
    t, b = opts["crop_top"], opts["crop_bottom"]
    l, r = opts["crop_left"], opts["crop_right"]
    if t or b or l or r:
        if t + b >= h or l + r >= w:
            raise ValueError(
                f"crop {t}/{b}/{l}/{r} leaves nothing of {w}x{h}")
        a = a[t:h - b or None, l:w - r or None]
        if alpha is not None:
            alpha = np.asarray(alpha, dtype=np.float32)[
                t:h - b or None, l:w - r or None]
        h, w = a.shape[:2]
    tw, th = opts["resize_width"], opts["resize_height"]
    if opts["resize_percent"]:
        tw = max(1, round(w * opts["resize_percent"] / 100))
        th = max(1, round(h * opts["resize_percent"] / 100))
    elif tw or th:
        if opts["lock_aspect"]:
            if tw and not th:
                th = max(1, round(h * tw / w))
            elif th and not tw:
                tw = max(1, round(w * th / h))
            elif tw and th:
                scale = min(tw / w, th / h)
                if opts.get("resize_fit_only") and scale >= 1:
                    tw, th = w, h
                else:
                    tw, th = (max(1, round(w * scale)),
                              max(1, round(h * scale)))
        else:
            tw, th = tw or w, th or h
    if tw and th and (tw, th) != (w, h):
        import cv2
        interp = cv2.INTER_AREA if tw < w else cv2.INTER_LINEAR
        a = cv2.resize(a, (tw, th), interpolation=interp)
        if a.ndim == 2:
            pass
        if alpha is not None:
            alpha = cv2.resize(np.asarray(alpha, dtype=np.float32),
                               (tw, th), interpolation=interp)
    if opts["channels"] == "alpha":
        if alpha is None:
            raise ValueError(
                "channels=alpha needs an alpha pass in the job")
        return np.clip(alpha, 0, 1).astype(np.float32)
    if opts["channels"] == "rgb_alpha":
        if alpha is None:
            raise ValueError(
                "channels=rgb_alpha needs an alpha pass in the job")
        rgb = a if a.ndim == 3 else np.repeat(a[..., None], 3, axis=2)
        al = np.clip(alpha, 0, 1)
        if opts["premultiplied"]:
            rgb = rgb * al[..., None]
        return np.dstack([rgb, al]).astype(np.float32)
    return a


# ---- Export presets (bundle 22) -------------------------------
# One-click Output Module setups for where AMV work actually
# goes. A preset is a COMPLETE output state (mode + container/
# codec/CRF + every Format Option), so applying one never leaves
# a stale crop/resize/rate-control from the previous job hiding
# in the panel. Resize boxes are fit-inside + resize_fit_only:
# smaller sources keep their size (no fake upscale), larger
# sources shrink to fit, aspect always preserved, never cropped.
EXPORT_PRESETS = {
    "youtube": {
        "label": "YouTube",
        "description": "MP4 H.264 (High profile, CRF 16), fitted "
                       "inside 3840x2160 without upscaling",
        "output_mode": "video", "image_format": "png",
        "video_container": "mp4", "video_codec": "h264",
        "video_crf": 16, "exr_companion": False,
        "options": {"rate_control": "crf",
                    "codec_profile": "high",
                    "resize_width": 3840, "resize_height": 2160,
                    "lock_aspect": True,
                    "resize_fit_only": True},
    },
    "tiktok": {
        "label": "TikTok",
        "description": "MP4 H.264 (High profile, CRF 18), fitted "
                       "inside 1080x1920 without upscaling or "
                       "cropping (landscape stays landscape)",
        "output_mode": "video", "image_format": "png",
        "video_container": "mp4", "video_codec": "h264",
        "video_crf": 18, "exr_companion": False,
        "options": {"rate_control": "crf",
                    "codec_profile": "high",
                    "resize_width": 1080, "resize_height": 1920,
                    "lock_aspect": True,
                    "resize_fit_only": True},
    },
    "archive": {
        "label": "Archive",
        "description": "16-bit TIFF sequence at source size plus "
                       "a multi-layer EXR companion (half float, "
                       "ZIP) with every pass",
        "output_mode": "sequence", "image_format": "tiff",
        "video_container": "mp4", "video_codec": "h264",
        "video_crf": 18, "exr_companion": True,
        "options": {"depth": 16, "channels": "rgb",
                    "exr_depth": "half",
                    "exr_compression": "zip"},
    },
}


def export_preset(name):
    """One validated export preset (deep copy), or ValueError.

    The returned ``options`` are the full validated Format
    Options dict (defaults filled), checked in the preset's own
    mode/format/codec context, so a preset can never describe a
    combination the render would refuse."""
    import copy
    key = str(name).strip().lower()
    if key not in EXPORT_PRESETS:
        raise ValueError(
            f"unknown export preset {name!r}; valid: "
            f"{sorted(EXPORT_PRESETS)}")
    preset = copy.deepcopy(EXPORT_PRESETS[key])
    preset["id"] = key
    # Resolve against a video input: video presets need one, and
    # the archive sequence is equally valid for video.
    resolved = resolve(
        "clip.mp4", output_mode=preset["output_mode"],
        exr_companion=preset["exr_companion"],
        image_format=preset["image_format"],
        video_container=preset["video_container"],
        video_codec=preset["video_codec"])
    preset["options"] = validate_options(
        preset["options"], mode=resolved["mode"],
        image_format=resolved["image_format"],
        codec=resolved["video_codec"],
        exr_companion=resolved["exr_companion"])
    preset["warnings"] = resolved["warnings"]
    return preset


def export_presets():
    """All export presets, in display order, each validated."""
    return [export_preset(name) for name in EXPORT_PRESETS]
