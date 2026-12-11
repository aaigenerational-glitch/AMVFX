"""AMVFX command line: python -m amvfx INPUT -o OUT [--profile lite|gpu]"""
import argparse
import json

from .pipeline import ALL_PASSES, run


def relight_main(argv):
    """python -m amvfx relight JOB_DIR [--preset sunset]
    [--settings relight_settings.json] [--set key.intensity=2.2 ...]
    [--out DIR] — anime relight from ALL generated passes."""
    import os

    from . import relight
    ap = argparse.ArgumentParser(
        prog="amvfx relight",
        description="Relight an AMVFX job folder using every generated "
                    "pass (alpha/depth/normal/basecolor/roughness/"
                    "metallic/specular/ao), not depth alone.")
    ap.add_argument("job_dir", help="AMVFX output folder with pass sequences")
    ap.add_argument("-o", "--out", default="",
                    help="output folder (default: the job folder)")
    ap.add_argument("--preset", default="",
                    choices=[""] + relight.preset_names())
    ap.add_argument("--settings", default="",
                    help="relight_settings.json (or bare settings dict) "
                         "exported by the app / AE panel")
    ap.add_argument("--preset-previews", action="store_true",
                    help="render every preset on frame 1 of this clip "
                         "(preset picker thumbnails) and exit")
    ap.add_argument("--end-set", action="append", default=[],
                    dest="end_overrides", metavar="NAME=VALUE",
                    help="keyframe END value the light animates to by "
                         "the last frame, e.g. --end-set key.azimuth=90 "
                         "--end-set key.color=#ff8800 (repeatable)")
    ap.add_argument("--mid-set", action="append", default=[],
                    dest="mid_overrides", metavar="NAME=VALUE",
                    help="keyframe MID value reached part-way through "
                         "the clip (see --mid-at), e.g. "
                         "--mid-set key.azimuth=180 (repeatable); "
                         "with no --end-set the mid values hold to "
                         "the last frame")
    ap.add_argument("--mid-at", type=float, default=0.5,
                    help="where the mid keyframe lands, as a fraction "
                         "of the clip (0-1, default 0.5)")
    ap.add_argument("--easing", default="linear",
                    choices=["linear", "smooth"],
                    help="keyframe animation easing")
    ap.add_argument("--loop", default="once",
                    choices=["once", "pingpong"],
                    help="pingpong plays the keyframe move out to the "
                         "end values by the clip midpoint and back, "
                         "so the clip loops seamlessly")
    ap.add_argument("--set", action="append", default=[], dest="overrides",
                    metavar="NAME=VALUE",
                    help="override, e.g. --set key.azimuth=290 "
                         "--set cel_steps=3 (repeatable)")
    args = ap.parse_args(argv)
    if args.preset_previews:
        previews = relight.preset_previews(
            args.job_dir, out_dir=args.out or None)
        print(json.dumps(previews, indent=2))
        return 0
    settings = (relight.preset_settings(args.preset) if args.preset
                else relight.RelightSettings())
    if args.settings:
        try:
            with open(args.settings) as f:
                data = json.load(f)
        except (OSError, ValueError) as exc:
            ap.error(f"cannot read --settings {args.settings}: {exc}")
        if not isinstance(data, dict):
            ap.error(f"--settings {args.settings} must contain a JSON "
                     "object of relight settings")
        settings = relight.RelightSettings.from_dict(
            data.get("settings", data))
    relight.apply_overrides(settings, args.overrides)
    def parse_keyframe(items, flag):
        frame = {}
        for item in items:
            if "=" not in item:
                ap.error(f"{flag} needs light.field=value (or a "
                         f"global like exposure=value), got {item!r}")
            path, raw = item.split("=", 1)
            path = path.strip()
            try:
                value = json.loads(raw)
            except Exception:
                value = raw
            if "." in path:
                lname, field_name = path.split(".", 1)
                frame.setdefault(lname, {})[field_name] = value
            else:  # global field, e.g. exposure / ambient_intensity
                frame[path] = value
        return frame

    if args.end_overrides or args.mid_overrides:
        if args.mid_overrides and not 0.0 < args.mid_at < 1.0:
            ap.error("--mid-at must be between 0 and 1 (exclusive)")
        anim = {"easing": args.easing, "loop": args.loop,
                "end": parse_keyframe(args.end_overrides, "--end-set")}
        if args.mid_overrides:
            anim["mid"] = parse_keyframe(args.mid_overrides, "--mid-set")
            anim["mid_at"] = args.mid_at
        settings.animation = relight.clean_animation(anim)
        if not settings.animation:
            ap.error("--end-set/--mid-set values were not valid "
                     "light fields")
    elif args.loop == "pingpong":
        ap.error("--loop pingpong needs --end-set or --mid-set "
                 "keyframes to play")
    record = relight.relight_job(
        args.job_dir, out_dir=args.out or None, settings=settings,
        preset=args.preset or None,
        progress=lambda m, *_: print(f"[amvfx] {m}", flush=True))
    print(json.dumps(record, indent=2))
    return 0


def _resize_to(img, shape):
    """Resize an RGB/gray float image to (h, w) for stage compositing."""
    import cv2
    import numpy as np
    if img.shape[:2] == shape:
        return img
    return cv2.resize(np.asarray(img, np.float32),
                      (shape[1], shape[0]),
                      interpolation=cv2.INTER_AREA)


def stage_main(argv):
    """python -m amvfx stage CHARACTER PLATE -o OUT.png — Character
    Stage (WIP): alpha-isolated character on a background plate with
    auto shadow + plate-matched rim light."""
    import argparse

    from . import character_stage, io_utils, looks
    ap = argparse.ArgumentParser(
        prog="amvfx stage",
        description="Character Stage (WIP): composite an "
                    "alpha-isolated character onto a background plate "
                    "— auto contact/cast shadow behind and under them, "
                    "rim/back light auto-matched to the plate.")
    ap.add_argument("character",
                    help="character image (RGBA cut-out, or RGB with "
                         "--alpha); a folder of frames stages a "
                         "sequence")
    ap.add_argument("plate",
                    help="background plate image (or folder of plate "
                         "frames, matched frame-for-frame)")
    ap.add_argument("-o", "--out", required=True,
                    help="output PNG (output folder for a sequence)")
    ap.add_argument("--alpha", default="",
                    help="separate alpha pass image (overrides the "
                         "character's own alpha channel)")
    ap.add_argument("--depth", default="",
                    help="depth pass image (near = bright) for a "
                         "depth-aware shadow")
    ap.add_argument("--shadow-opacity", type=float, default=0.55)
    ap.add_argument("--shadow-softness", type=float, default=6)
    ap.add_argument("--rim-strength", type=float, default=0.8)
    ap.add_argument("--look", default="",
                    help="finish with a built-in/custom look name "
                         "or a .cube LUT file")
    ap.add_argument("--scale", type=float, default=0,
                    help="character height as a fraction of plate "
                         "height (0 = depth-aware/auto)")
    ap.add_argument("--center-x", type=float, default=0.5)
    ap.add_argument("--bottom-y", type=float, default=1.0,
                    help="feet position as a fraction of plate height")
    ap.add_argument("--stretch", action="store_true",
                    help="legacy: stretch character to the plate shape "
                         "instead of aspect-preserving placement")
    ap.add_argument("--shadow-out", default="",
                    help="also write the generated shadow as a PNG")
    args = ap.parse_args(argv)
    import os
    try:
        if os.path.isdir(args.character) or os.path.isdir(args.plate):
            report = _stage_sequence(args)
        else:
            result, image, resized, placement = _stage_one(
                args, args.character, args.plate, args.alpha,
                args.depth)
            io_utils.save_png(args.out, image)
            if args.shadow_out:
                io_utils.save_png(args.shadow_out, result["shadow"])
            report = {"out": args.out,
                      "plate_sample": result["plate_sample"],
                      "character_resized_to_plate": resized,
                      "placement": placement,
                      "look": args.look or None}
    except (ValueError, RuntimeError, OSError) as exc:
        ap.error(str(exc))
    print(json.dumps(report, indent=2))
    return 0


def _stage_one(args, character, plate_path, alpha_path, depth_path):
    """One Character Stage frame; returns (result, image, resized,
    placement). Shared by single-image and sequence staging."""
    from . import character_stage, io_utils, looks
    char, alpha = io_utils.load_image_rgba(character)
    plate = io_utils.load_image(plate_path)
    if alpha_path:
        alpha = io_utils.load_image(alpha_path)[:, :, 0]
        if alpha.shape != char.shape[:2]:
            alpha = _resize_to(alpha, char.shape[:2])
    depth = (io_utils.load_image(depth_path)[:, :, 0]
             if depth_path else None)
    shape = plate.shape[:2]
    resized = char.shape[:2] != shape
    placement = None
    if args.stretch:
        char = _resize_to(char, shape)
        alpha = _resize_to(alpha, shape)
        if depth is not None:
            depth = _resize_to(depth, shape)
    else:
        depth_value = None
        if depth is not None:
            if depth.shape != char.shape[:2]:
                depth = _resize_to(depth, char.shape[:2])
            if alpha.sum() > 0:
                depth_value = float((depth * alpha).sum() / alpha.sum())
        src_alpha = alpha
        placed = character_stage.place_character(
            char, alpha, shape,
            scale=args.scale or None, center_x=args.center_x,
            bottom_y=args.bottom_y, depth_value=depth_value)
        char, alpha = placed["rgb"], placed["alpha"]
        placement = placed["placement"]
        if depth is not None:
            depth = character_stage.place_character(
                depth[:, :, None].repeat(3, axis=2), src_alpha,
                shape, scale=placement["scale"],
                center_x=placement["center_x"],
                bottom_y=placement["bottom_y"])["rgb"][:, :, 0]
    result = character_stage.composite(
        char, alpha, plate, depth=depth,
        shadow_opacity=args.shadow_opacity,
        shadow_softness=args.shadow_softness,
        rim_strength=args.rim_strength)
    image = result["image"]
    if args.look:
        if args.look.lower().endswith(".cube"):
            image = looks.apply_lut(image, looks.read_cube(args.look))
        else:
            from . import settings as user_settings
            image = looks.apply_look(
                image, user_settings.find_look(args.look))
    return result, image, resized, placement


_IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff")


def _sequence_frames(path, label):
    """Sorted image files in a directory (natural frame order)."""
    import os
    import re
    if not os.path.isdir(path):
        return None
    names = [n for n in os.listdir(path)
             if n.lower().endswith(_IMAGE_EXTS)]
    def key(name):
        return [int(t) if t.isdigit() else t.lower()
                for t in re.split(r"(\d+)", name)]
    names.sort(key=key)
    if not names:
        raise ValueError(f"{label} folder {path!r} has no image frames")
    return [os.path.join(path, n) for n in names]


def _stage_sequence(args):
    """Video-sequence staging (WIP): CHARACTER and/or PLATE as folders
    of frames; a still plate/alpha/depth is reused every frame, a
    folder is matched frame-for-frame. -o is the output folder."""
    import os

    from . import io_utils
    char_frames = _sequence_frames(args.character, "character")
    plate_frames = _sequence_frames(args.plate, "plate")
    alpha_frames = (_sequence_frames(args.alpha, "alpha")
                    if args.alpha else None)
    depth_frames = (_sequence_frames(args.depth, "depth")
                    if args.depth else None)
    count = len(char_frames or plate_frames)
    for label, frames in (("character", char_frames),
                          ("plate", plate_frames),
                          ("alpha", alpha_frames),
                          ("depth", depth_frames)):
        if frames is not None and len(frames) < count:
            raise ValueError(
                f"{label} sequence has {len(frames)} frames but the "
                f"shot needs {count} — refusing to freeze/repeat the "
                "last frame silently")
    if os.path.splitext(args.out)[1].lower() in _IMAGE_EXTS:
        raise ValueError("sequence staging: -o must be an output "
                         "folder, not an image file")
    os.makedirs(args.out, exist_ok=True)
    if args.shadow_out:
        os.makedirs(args.shadow_out, exist_ok=True)
    def pick(frames, still, i):
        return frames[i] if frames is not None else still
    last_sample = None
    for i in range(count):
        result, image, _resized, _placement = _stage_one(
            args, pick(char_frames, args.character, i),
            pick(plate_frames, args.plate, i),
            pick(alpha_frames, args.alpha, i),
            pick(depth_frames, args.depth, i))
        io_utils.save_png(
            os.path.join(args.out, f"frame_{i + 1:04d}.png"), image)
        if args.shadow_out:
            io_utils.save_png(
                os.path.join(args.shadow_out, f"frame_{i + 1:04d}.png"),
                result["shadow"])
        last_sample = result["plate_sample"]
    return {"out": args.out, "frames": count,
            "plate_sample_last_frame": last_sample,
            "look": args.look or None}


def look_main(argv):
    """python -m amvfx look INPUT -o OUT [--look NAME | --cube FILE]
    [--export-cube FILE] / --list — AMV Looks Pack (WIP)."""
    import argparse

    from . import io_utils, looks
    ap = argparse.ArgumentParser(
        prog="amvfx look",
        description="AMV Looks Pack (WIP): apply a built-in colour "
                    "look or a .cube LUT to an image or a folder of "
                    "frames, and/or export a "
                    "look as a shareable .cube file.")
    ap.add_argument("input", nargs="?", default="",
                    help="image to grade (omit with --list or a bare "
                         "--export-cube)")
    ap.add_argument("-o", "--out", default="", help="output image")
    ap.add_argument("--look", default="",
                    help="built-in look name (see --list)")
    ap.add_argument("--cube", default="",
                    help=".cube LUT file to apply instead of --look")
    ap.add_argument("--export-cube", default="",
                    help="write the chosen look as a .cube LUT here")
    ap.add_argument("--lut-size", type=int, default=33,
                    help="exported LUT size (2-128, default 33)")
    ap.add_argument("--list", action="store_true",
                    help="list built-in looks and exit")
    args = ap.parse_args(argv)
    if args.list:
        from . import settings as user_settings
        entries = [look.to_dict() for look in looks.BUILTIN_LOOKS]
        entries += [{**value, "custom": True} for _name, value in
                    sorted(user_settings.load_custom_looks().items())]
        print(json.dumps(entries, indent=2))
        return 0
    if args.look and args.cube:
        ap.error("use either --look or --cube, not both")
    if not args.look and not args.cube:
        ap.error("choose --look NAME or --cube FILE (see --list)")
    frames = None
    try:
        # Custom looks work by name here too (they always did in
        # `stage`); builtin_look alone rejected them.
        from . import settings as user_settings
        look = user_settings.find_look(args.look) if args.look else None
        if args.export_cube:
            if look is None:
                ap.error("--export-cube needs --look (a .cube input "
                         "is already a LUT file)")
            looks.write_cube(args.export_cube,
                             looks.make_lut(look, args.lut_size),
                             title=f"AMVFX {look.name}")
        if args.input:
            if not args.out:
                ap.error("-o/--out is required when grading an image")
            import os
            lut = (looks.read_cube(args.cube)
                   if look is None else None)
            def grade(image, seed=0):
                return (looks.apply_look(image, look, seed=seed)
                        if look is not None
                        else looks.apply_lut(image, lut))
            if os.path.isdir(args.input):
                # Video-clip grading: a folder of frames in, a folder
                # of graded frame_####.png out (same shape as stage).
                if os.path.splitext(args.out)[1].lower() in _IMAGE_EXTS:
                    raise ValueError(
                        "sequence grading: -o must be an output "
                        "folder, not an image file")
                paths = _sequence_frames(args.input, "input")
                os.makedirs(args.out, exist_ok=True)
                for i, path in enumerate(paths):
                    io_utils.save_png(
                        os.path.join(args.out,
                                     f"frame_{i + 1:04d}.png"),
                        grade(io_utils.load_image(path), seed=i))
                frames = len(paths)
            else:
                io_utils.save_png(
                    args.out, grade(io_utils.load_image(args.input)))
    except (ValueError, RuntimeError, OSError) as exc:
        ap.error(str(exc))
    report = {"look": args.look or None, "cube": args.cube or None,
              "out": args.out or None, "frames": frames,
              "exported_cube": args.export_cube or None}
    if args.export_cube and look is not None and looks.has_spatial(look):
        report["cube_note"] = ("glow/vignette/rays/grain/halation/aberration/sharpen/diffusion/tiltshift/streak/halftone/outline/mosaic/scanlines/fisheye/speedlines/glitch/ripple/swirl/kaleidoscope/zoomblur/spinblur/motionblur/echo/lightleak/letterbox/reflect/sparkle/petals/snow/rain/leaves/fireflies/bubbles/confetti/hearts/stars/butterflies/feathers/embers/dust/pollen/mist/aurora/lanterns/comets/fireworks/balloons/kites/pinwheels/paperplanes/dragonflies/bees/ladybugs/acorns/mushrooms/pinecones/seashells/snowflakes/icicles/frost/dew/cobwebs/moths are spatial and cannot "
                               "live in a .cube LUT — the exported "
                               "LUT carries the colour grade only")
    print(json.dumps(report, indent=2))
    return 0


def plugins_main(argv):
    """python -m amvfx plugins EFFECTS.json — which third-party AE
    plugins a probe found, and which extra presets they unlock.
    EFFECTS.json is the JSON list the AE panel's app.effects probe
    returns."""
    import argparse

    from . import ae_plugins
    ap = argparse.ArgumentParser(
        prog="amvfx plugins",
        description="Report detected third-party After Effects "
                    "plugins (from an app.effects probe JSON) and "
                    "the AMVFX presets they unlock (WIP).")
    ap.add_argument("effects_json",
                    help="JSON file: list of {displayName, matchName, "
                         "category, version} from app.effects")
    ap.add_argument("--out", default="",
                    help="also write the JSON report to this file "
                         "(the CEP panel reads it back; stdout alone "
                         "is capped by its log tail)")
    ap.add_argument("--stack", default="",
                    help="print the apply plan for one unlocked "
                         "preset (e.g. light-flare) instead of the "
                         "full report; locked presets error naming "
                         "the plugin needed")
    args = ap.parse_args(argv)
    try:
        with open(args.effects_json) as f:
            effects = json.load(f)
        detection = ae_plugins.detect(effects)
        if args.stack:
            report = ae_plugins.effect_stack(args.stack, detection)
        else:
            report = {"plugins": detection,
                      "presets": ae_plugins.preset_availability(detection),
                      "summary": ae_plugins.summary(detection)}
    except (OSError, ValueError) as exc:
        ap.error(f"cannot read {args.effects_json}: {exc}")
    text = json.dumps(report, indent=2)
    if args.out:
        try:
            with open(args.out, "w") as f:
                f.write(text + "\n")
        except OSError as exc:
            ap.error(f"cannot write {args.out}: {exc}")
    print(text)
    return 0


def main(argv=None):
    import sys
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "relight":
        return relight_main(argv[1:])
    if argv and argv[0] == "stage":
        return stage_main(argv[1:])
    if argv and argv[0] == "look":
        return look_main(argv[1:])
    if argv and argv[0] == "plugins":
        return plugins_main(argv[1:])
    ap = argparse.ArgumentParser(
        prog="amvfx",
        description="Open-source VFX passes generator (Beeble-style): "
                    "turn an image or video into alpha, depth, normal, "
                    "base color, roughness, metallic and specular passes.")
    ap.add_argument("input", help="image or video file")
    ap.add_argument("-o", "--out", required=True, help="output directory")
    ap.add_argument("--profile", choices=["lite", "gpu"], default="lite",
                    help="lite = ONNX/CPU models; gpu = adds Marigold "
                         "intrinsics + normals (torch, GPU recommended)")
    ap.add_argument("--passes", default="",
                    help="comma list from: " + ",".join(ALL_PASSES))
    ap.add_argument("--alpha-quality", action="store_true",
                    help="use full BiRefNet instead of BiRefNet-lite for alpha")
    ap.add_argument("--alpha-backend", choices=["birefnet", "chroma"],
                    default="birefnet",
                    help="birefnet = AI matte (default); chroma = classic "
                         "green/blue-screen key, no model")
    ap.add_argument("--key-color", choices=["green", "blue"], default="green",
                    help="screen colour for --alpha-backend chroma")
    ap.add_argument("--key-similarity", type=float, default=0.25,
                    help="chroma key: normalised distance below which a "
                         "pixel is fully transparent (0-1)")
    ap.add_argument("--key-smoothness", type=float, default=0.15,
                    help="chroma key: width of the feathered ramp above "
                         "similarity (0-1)")
    ap.add_argument("--normal-format", choices=["opengl", "directx"],
                    default="opengl",
                    help="normal map green-channel convention (Beeble exports OpenGL)")
    ap.add_argument("--normal-backend", choices=["auto", "normalcrafter"],
                    default="auto",
                    help="normalcrafter = temporally consistent video normals "
                         "(needs a NormalCrafter clone + CUDA GPU)")
    ap.add_argument("--marigold-steps", type=int, default=4)
    ap.add_argument("--max-frames", type=int, default=0)
    ap.add_argument("--max-width", type=int, default=0)
    ap.add_argument("--start-frame", type=int, default=0,
                    help="trim a video: first frame to process (0 = start)")
    ap.add_argument("--end-frame", type=int, default=0,
                    help="trim a video: frame to stop before (0 = to the end)")
    ap.add_argument("--no-mp4", action="store_true")
    ap.add_argument("--no-exr", action="store_true")
    args = ap.parse_args(argv)
    if args.end_frame and args.end_frame <= args.start_frame:
        ap.error("--end-frame must be greater than --start-frame")
    passes = [p.strip() for p in args.passes.split(",") if p.strip()] or None
    try:
        manifest = run(args.input, args.out, profile=args.profile, passes=passes,
                       alpha_quality=args.alpha_quality,
                       marigold_steps=args.marigold_steps,
                       normal_format=args.normal_format,
                       normal_backend=args.normal_backend,
                       alpha_backend=args.alpha_backend,
                       key_color=args.key_color,
                       key_similarity=args.key_similarity,
                       key_smoothness=args.key_smoothness,
                       max_frames=args.max_frames, max_width=args.max_width,
                       start_frame=args.start_frame, end_frame=args.end_frame,
                       export_mp4=not args.no_mp4, export_exr=not args.no_exr,
                       progress=lambda m: print(f"[amvfx] {m}", flush=True))
    except ValueError as exc:
        ap.error(str(exc))
    print(json.dumps(manifest, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
