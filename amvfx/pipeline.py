"""AMVFX pipeline: image/video -> Beeble-style VFX passes.

Pass set (mirrors Beeble's VFX Pass Generator):
  source, alpha, depth, normal, basecolor, roughness, metallic, specular
  (+ ao as a bonus derived pass)

Provenance is tracked per pass in manifest.json: which open model produced
it, or that it was deterministically derived from other passes.
"""
import json
import math
import os
import tempfile

import numpy as np

from . import geometry, io_utils

ALL_PASSES = ["source", "alpha", "depth", "normal", "basecolor",
              "roughness", "metallic", "specular", "ao"]

# Which profile can produce which pass (before derivation rules apply)
LITE_PASSES = ["source", "alpha", "depth", "normal", "ao"]
GPU_PASSES = ALL_PASSES
PROFILES = ("lite", "gpu")
GPU_ONLY_PASSES = [p for p in ALL_PASSES if p not in LITE_PASSES]


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def validate_request(profile="lite", passes=None, marigold_steps=4,
                     normal_format="opengl", alpha_backend="birefnet",
                     key_color="green", key_similarity=0.25,
                     key_smoothness=0.15):
    """Validate a generate/run request before any model or file work.

    Returns the normalised pass list. Historically an empty list meant
    "all profile passes", an unknown pass/profile was silently dropped,
    and GPU-only passes requested on lite simply never appeared in the
    output — all three now fail loudly with the fix named, before the
    expensive model passes run.
    """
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
    if not _is_int(marigold_steps) or marigold_steps < 1:
        raise ValueError("marigold_steps must be a positive integer, "
                         f"got {marigold_steps!r}")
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
        if (isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value) or not 0.0 <= value <= 1.0):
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
            key_similarity: float = 0.25, key_smoothness: float = 0.15):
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
                              key_similarity, key_smoothness)
    normal_format = str(normal_format).lower()
    if not frames:
        raise ValueError("no frames to generate passes from")
    shape = np.asarray(frames[0]).shape
    if len(shape) != 3 or shape[2] != 3 or 0 in shape:
        raise ValueError("frames must be HxWx3 RGB arrays, "
                         f"got shape {shape}")
    for i, frame in enumerate(frames[1:], 1):
        if np.asarray(frame).shape != shape:
            raise ValueError(
                f"frame {i} shape {np.asarray(frame).shape} does not "
                f"match frame 0 shape {shape} — passes would not line up")
    provenance = {}
    n = len(frames)

    def say(msg):
        if progress:
            progress(msg)

    # ---- AI passes, frame by frame -------------------------------------
    from .backends import DepthAnythingOnnx, BiRefNetOnnx
    raw_depths = None
    if "depth" in passes or "normal" in passes or "ao" in passes:
        say("Depth: Depth Anything V2 Small (ONNX)")
        depth_model = DepthAnythingOnnx()
        raw_depths = [depth_model.raw_depth(f) for f in frames]
        provenance["depth"] = "model: depth-anything/Depth-Anything-V2-Small (Apache-2.0), normalized clip-wide"
        del depth_model

    alphas = None
    despilled = None
    if "alpha" in passes:
        if alpha_backend == "chroma":
            from . import keying
            say(f"Alpha: chroma key ({key_color} screen, classic "
                "RGB-distance key — no model)")
            keyed = [keying.chroma_key(f, key=key_color,
                                       similarity=key_similarity,
                                       smoothness=key_smoothness)
                     for f in frames]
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
            say("Alpha: BiRefNet (ONNX)")
            alpha_model = BiRefNetOnnx(quality=alpha_quality)
            alphas = [alpha_model.alpha(f) for f in frames]
            if n > 1:
                alphas = _smooth_alpha(alphas)
            provenance["alpha"] = ("model: ZhengPeng7/BiRefNet (MIT)"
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
            marigold = MarigoldBackend()
        if need_iid:
            say("Intrinsics: Marigold IID Appearance (albedo/roughness/metallic)")
            intrinsics = [marigold.intrinsics(f, steps=marigold_steps) for f in frames]
            marigold.free_iid()
            provenance["basecolor"] = "model: prs-eth/marigold-iid-appearance-v1-1 (RAIL++-M)"
            provenance["roughness"] = "model: prs-eth/marigold-iid-appearance-v1-1 (RAIL++-M)"
            provenance["metallic"] = "model: prs-eth/marigold-iid-appearance-v1-1 (RAIL++-M)"
        if need_normals:
            say("Normals: Marigold Normals")
            normals_model = [marigold.normals(f, steps=marigold_steps) for f in frames]
            marigold.free_normals()
            provenance["normal"] = "model: prs-eth/marigold-normals-v1-1 (RAIL++-M)"

    # ---- Assemble per-frame pass dicts ---------------------------------
    lo = hi = None
    if raw_depths is not None:
        lo, hi = geometry.percentile_range(raw_depths)
    results = []
    for i, frame in enumerate(frames):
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
    return results, provenance


def run(input_path: str, out_dir: str, profile: str = "lite", passes=None,
        alpha_quality: bool = False, marigold_steps: int = 4,
        normal_format: str = "opengl", normal_backend: str = "auto",
        alpha_backend: str = "birefnet", key_color: str = "green",
        key_similarity: float = 0.25, key_smoothness: float = 0.15,
        max_frames: int = 0, max_width: int = 0,
        start_frame: int = 0, end_frame: int = 0,
        export_png: bool = True, export_mp4: bool = True,
        export_exr: bool = True, progress=None,
        image_format: str = "png", video_container: str = "mp4",
        video_codec: str = "h264", video_crf: int = 18,
        export_fps: float = 0):
    """Full job: load input, generate passes, export Beeble-style outputs.

    start_frame / end_frame trim a video by frame index (end exclusive);
    the manifest records the range so a trimmed job is reproducible.
    """
    # Fail fast: validate everything checkable before decoding frames or
    # running models (a bad NormalCrafter request used to surface only
    # after the full generate had already burned minutes).
    chosen = validate_request(profile, passes, marigold_steps,
                              normal_format, alpha_backend, key_color,
                              key_similarity, key_smoothness)
    normal_format = str(normal_format).lower()
    image_format = str(image_format).lower()
    video_container = str(video_container).lower()
    video_codec = str(video_codec).lower()
    if image_format not in io_utils.IMAGE_FORMATS:
        raise ValueError("image_format must be one of "
                         f"{list(io_utils.IMAGE_FORMATS)}, "
                         f"got {image_format!r}")
    if video_container not in io_utils.VIDEO_CONTAINERS:
        raise ValueError("video_container must be one of "
                         f"{io_utils.VIDEO_CONTAINERS}, "
                         f"got {video_container!r}")
    if video_codec not in io_utils.VIDEO_CODECS:
        raise ValueError("video_codec must be one of "
                         f"{list(io_utils.VIDEO_CODECS)}, "
                         f"got {video_codec!r}")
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
    if (isinstance(export_fps, bool)
            or not isinstance(export_fps, (int, float))
            or not math.isfinite(export_fps) or export_fps < 0):
        raise ValueError("export_fps must be a non-negative number "
                         f"(0 = source fps), got {export_fps!r}")
    if normal_backend not in ("auto", "normalcrafter"):
        raise ValueError("normal_backend must be 'auto' or "
                         f"'normalcrafter', got {normal_backend!r}")
    ext = os.path.splitext(str(input_path))[1].lower()
    is_video = ext in (".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v")
    if normal_backend == "normalcrafter":
        if not is_video:
            raise ValueError("NormalCrafter backend works on video "
                             "input only")
        if "normal" not in chosen:
            raise ValueError("NormalCrafter replaces the normal pass — "
                             "include 'normal' in passes or use "
                             "normal_backend='auto'")
    if is_video:
        frames, fps = io_utils.extract_frames(input_path, max_frames,
                                              max_width, start_frame,
                                              end_frame)
    else:
        frames, fps = [io_utils.load_image(input_path, max_width)], 24.0
    if not frames:
        raise RuntimeError("No frames decoded from input")
    per_frame, provenance = generate(frames, profile=profile, passes=chosen,
                                     alpha_quality=alpha_quality,
                                     marigold_steps=marigold_steps,
                                     normal_format=normal_format,
                                     alpha_backend=alpha_backend,
                                     key_color=key_color,
                                     key_similarity=key_similarity,
                                     key_smoothness=key_smoothness,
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
    produced = [p for p in per_frame[0].keys()]
    seq_ext = io_utils.IMAGE_FORMATS.get(str(image_format).lower(), ".png")
    if export_png:
        for pname in produced:
            pdir = os.path.join(out_dir, pname)
            for i, d in enumerate(per_frame):
                io_utils.save_image(
                    os.path.join(pdir, f"frame_{i:04d}{seq_ext}"),
                    d[pname], image_format)
                # PNG mirror keeps preset previews / AE / player working
                # whatever sequence format was chosen.
                if seq_ext != ".png":
                    io_utils.save_png(
                        os.path.join(pdir, f"frame_{i:04d}.png"), d[pname])
    # Per-pass video: encode from the exported PNG sequence when there
    # is one, otherwise from a throwaway sequence — asking for video
    # without PNG sequences used to silently produce no video at all
    # while the manifest claimed otherwise. Only encodes that actually
    # succeed are recorded.
    video_files = []
    if export_mp4 and is_video:
        with tempfile.TemporaryDirectory(prefix="amvfx_seq_") as tmp:
            for pname in produced:
                pdir = os.path.join(out_dir, pname)
                if not (export_png and os.path.isdir(pdir)):
                    pdir = os.path.join(tmp, pname)
                    for i, d in enumerate(per_frame):
                        io_utils.save_png(
                            os.path.join(pdir, f"frame_{i:04d}.png"),
                            d[pname])
                out_name = f"{pname}.{video_container}"
                ok = io_utils.encode_video(
                    pdir, os.path.join(out_dir, out_name),
                    export_fps or fps, video_container, video_codec,
                    video_crf)
                if ok:
                    video_files.append(out_name)
                elif progress:
                    progress(f"Warning: could not encode {out_name} "
                             "(is ffmpeg installed?)")
    exr_written = False
    if export_exr and io_utils.has_exr():
        exr_dir = os.path.join(out_dir, "exr")
        for i, d in enumerate(per_frame):
            io_utils.write_multilayer_exr(
                os.path.join(exr_dir, f"frame_{i:04d}.exr"), d)
        exr_written = True
    manifest = {
        "app": "AMVFX",
        "input": os.path.basename(input_path),
        "kind": "video" if is_video else "image",
        "frames": len(frames),
        "fps": fps,
        "resolution": [int(frames[0].shape[1]), int(frames[0].shape[0])],
        "profile": profile,
        "alpha_backend": alpha_backend,
        "normal_format": normal_format,
        "normal_space": "object (plate frame; see amvfx/geometry.py note)",
        "passes": produced,
        "provenance": {k: provenance.get(k, "") for k in produced},
        "exports": {"png_sequences": bool(export_png),
                    "image_format": image_format,
                    "video_per_pass": bool(video_files),
                    # Legacy alias: the Gradio app and older manifests
                    # read mp4_per_pass; keep both keys truthful.
                    "mp4_per_pass": bool(video_files),
                    "video_files": video_files,
                    "video_container": video_container,
                    "video_codec": video_codec, "video_crf": video_crf,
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
