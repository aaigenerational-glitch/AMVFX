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
                          ("export_exr", export_exr)):
        if _value is not None and not isinstance(_value, bool):
            raise ValueError(
                f"{_name} must be true or false, got {_value!r} "
                "(a string like 'false' used to count as true and "
                "silently enable the EXR companion)")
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


def describe(resolved, passes):
    """Exact files a job will produce, for UI/manifest honesty."""
    mode = resolved["mode"]
    files = []
    if mode == "sequence":
        ext = IMAGE_SPECS[resolved["image_format"]]["ext"]
        files += [f"{p}/frame_%04d{ext}" for p in passes]
    elif mode == "video":
        files += [f"{p}.{resolved['video_container']}" for p in passes]
    if mode == "exr" or resolved["exr_companion"]:
        files.append("exr/frame_%04d.exr (multi-layer, all passes)")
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
    for sub in list(passes) + ["exr", "relit"]:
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
    for sub in list(passes) + ["exr", "relit", "preset_previews"]:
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


def validate_options(options):
    opts = dict(OPTION_DEFAULTS)
    if options is None:
        return opts
    if not isinstance(options, dict):
        raise ValueError("output_options must be an object")
    unknown = set(options) - set(OPTION_DEFAULTS)
    if unknown:
        raise ValueError(
            f"unknown output option(s) {sorted(unknown)}; valid: "
            f"{sorted(OPTION_DEFAULTS)}")
    opts.update(options)
    if opts["channels"] not in ("rgb", "alpha", "rgb_alpha"):
        raise ValueError("channels must be rgb, alpha or rgb_alpha")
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
    for k in ("resize_width", "resize_height", "crop_top",
              "crop_bottom", "crop_left", "crop_right",
              "keyframe_distance", "starting_frame"):
        v = opts[k]
        if isinstance(v, bool) or not isinstance(v, (int, float)) \
                or int(v) != v or v < 0:
            raise ValueError(f"{k} must be a non-negative integer")
        opts[k] = int(v)
    for k, lo, hi in (("resize_percent", 0, 400),
                      ("jpeg_quality", 1, 100),
                      ("png_compression", 0, 9),
                      ("bitrate_mbps", 0.1, 1000),
                      ("max_bitrate_mbps", 0, 1000),
                      ("prores_profile", 0, 5)):
        v = opts[k]
        if isinstance(v, bool) or not isinstance(v, (int, float)) \
                or not lo <= v <= hi:
            raise ValueError(f"{k} must be in [{lo}, {hi}]")
    for k in ("premultiplied", "lock_aspect", "skip_existing"):
        if not isinstance(opts[k], bool):
            raise ValueError(f"{k} must be true or false")
    for k in ("codec_profile", "codec_level"):
        if not isinstance(opts[k], str) or \
                any(c in opts[k] for c in " \t;|&$`"):
            raise ValueError(f"{k} must be a simple token")
    return opts


def transform_frame(arr, alpha, opts):
    """Crop -> resize -> channels/premultiply, AE order."""
    import numpy as np
    a = np.asarray(arr, dtype=np.float32)
    h, w = a.shape[:2]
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
                tw, th = max(1, round(w * scale)), max(1, round(h * scale))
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
