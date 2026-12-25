"""AMVFX command line: python -m amvfx INPUT -o OUT [--profile lite|gpu]"""
import argparse
import json
import math
import sys

from .pipeline import ALL_PASSES, run


def zstack_main(argv):
    """python -m amvfx zstack JOB_DIR [--layers 6] [--out DIR]
    — depth-sliced RGBA layer sequences + zstack.json for AE/
    Blender 3D stacking (Z-Stack)."""
    import argparse as _ap
    import json as _json
    from . import zstack
    ap = _ap.ArgumentParser(
        prog="amvfx zstack",
        description="Slice a job's plate into depth bands "
                    "(layer_00 nearest) as RGBA PNG sequences "
                    "for 3D stacking/parallax in AE or Blender.")
    ap.add_argument("job_dir")
    ap.add_argument("-o", "--out", default="")
    ap.add_argument("--layers", type=int, default=6)
    ap.add_argument("--feather", type=float, default=0.08)
    ap.add_argument("--z-spacing", type=float, default=120.0,
                    help="AE z units between bands")
    args = ap.parse_args(argv)
    try:
        manifest = zstack.zstack_job(
            args.job_dir, out_dir=args.out or None,
            layers=args.layers, feather=args.feather,
            z_spacing=args.z_spacing)
    except (ValueError, RuntimeError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    print(_json.dumps(manifest))
    return 0


def depth_mesh_main(argv):
    """python -m amvfx depth-mesh JOB_DIR [--step 4] [--fov 50]
    [--character-mode extrude|plane] [-o DIR] — WIP background
    depth mesh + character extrude + Blender Cycles build script
    + AE Z-Stack v2 plan."""
    import argparse as _ap
    import json as _json
    from . import depth_mesh
    ap = _ap.ArgumentParser(
        prog="amvfx depth-mesh",
        description="WIP - experimental, may not work yet: "
                    "clean-plate background depth -> OBJ/PLY grid "
                    "mesh with UVs, character silhouette extrude, "
                    "generated Blender Cycles build script, AE "
                    "Z-Stack v2 layered plan (AE has no true mesh).")
    ap.add_argument("job_dir")
    ap.add_argument("-o", "--out", default="")
    ap.add_argument("--hero-frame", type=int, default=0)
    ap.add_argument("--step", type=int, default=4,
                    help="grid decimation step in pixels (1..64)")
    ap.add_argument("--near", type=float, default=2.0)
    ap.add_argument("--far", type=float, default=12.0)
    ap.add_argument("--fov", type=float, default=50.0)
    ap.add_argument("--character-mode",
                    choices=["extrude", "plane"], default="extrude")
    ap.add_argument("--thickness", type=float, default=0.35)
    ap.add_argument("--bulge", type=float, default=0.25)
    ap.add_argument("--samples", type=int, default=128)
    args = ap.parse_args(argv)
    try:
        manifest = depth_mesh.export_depth_mesh(
            args.job_dir, out_dir=args.out or None,
            hero_frame=args.hero_frame, step=args.step,
            near=args.near, far=args.far, fov_deg=args.fov,
            character_mode=args.character_mode,
            thickness=args.thickness, bulge=args.bulge,
            samples=args.samples)
    except (ValueError, RuntimeError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    print(_json.dumps(manifest))
    return 0


def plate_main(argv):
    """python -m amvfx plate JOB_DIR [-o DIR] [--premultiplied]
    [--no-decontaminate] — staging-ready character plate."""
    import argparse as _ap
    import json as _json
    from . import character_plate
    ap = _ap.ArgumentParser(
        prog="amvfx plate",
        description="Export an alpha-isolated RGBA character "
                    "plate + passes bundle for Character Stage.")
    ap.add_argument("job_dir")
    ap.add_argument("-o", "--out", default="")
    ap.add_argument("--premultiplied", action="store_true")
    ap.add_argument("--no-decontaminate", action="store_true")
    args = ap.parse_args(argv)
    try:
        manifest = character_plate.export_character_plate(
            args.job_dir, out_dir=args.out or None,
            decontaminate_edges=not args.no_decontaminate,
            premultiplied=args.premultiplied)
    except (ValueError, RuntimeError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    print(_json.dumps(manifest))
    return 0


def clean_plate_main(argv):
    """python -m amvfx clean-plate JOB_DIR [--mode hero|per-frame]
    [--hero-frame N] [--dilate PX] [--bg-light AMOUNT] [-o DIR]
    — Poisson clean plate + background depth for wide shots."""
    import argparse as _ap
    import json as _json
    from . import clean_plate
    ap = _ap.ArgumentParser(
        prog="amvfx clean-plate",
        description="Remove the character (alpha hole) and fill "
                    "the background by Poisson inpainting; also "
                    "exports background depth for wide-shot "
                    "relight/staging. Filled background, not "
                    "recovered detail.")
    ap.add_argument("job_dir")
    ap.add_argument("-o", "--out", default="")
    ap.add_argument("--mode", choices=["hero", "per-frame"],
                    default="hero")
    ap.add_argument("--hero-frame", type=int, default=0)
    ap.add_argument("--alpha-threshold", type=float, default=0.05)
    ap.add_argument("--dilate", type=int, default=2)
    ap.add_argument("--no-feather", action="store_true")
    ap.add_argument("--iterations", type=int, default=2000)
    ap.add_argument("--bg-light", type=float, default=0.0,
                    help="also export background-lit plate, "
                         "amount 0..2 (needs depth pass)")
    ap.add_argument("--bg-azimuth", type=float, default=315.0)
    ap.add_argument("--bg-elevation", type=float, default=45.0)
    ap.add_argument("--bg-color", default="#ffd9a8")
    args = ap.parse_args(argv)
    try:
        manifest = clean_plate.export_clean_plate(
            args.job_dir, out_dir=args.out or None, mode=args.mode,
            hero_frame=args.hero_frame,
            alpha_threshold=args.alpha_threshold,
            dilate_px=args.dilate, feather=not args.no_feather,
            iterations=args.iterations,
            bg_light_amount=args.bg_light,
            bg_azimuth=args.bg_azimuth,
            bg_elevation=args.bg_elevation, bg_color=args.bg_color)
    except (ValueError, RuntimeError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    print(_json.dumps(manifest))
    return 0


def pass_tool_main(argv):
    """python -m amvfx pass-tool JOB PASS OP [-o DIR]"""
    import argparse as _ap
    import json as _json
    from . import pass_tools
    ap = _ap.ArgumentParser(prog="amvfx pass-tool",
        description="Apply one of 45 pass tools to a pass sequence.")
    ap.add_argument("job_dir", nargs="?", default=None)
    ap.add_argument("pass_name", nargs="?", default=None)
    ap.add_argument("op", nargs="?", default="")
    ap.add_argument("-o", "--out", default="")
    ap.add_argument("--list", action="store_true")
    args = ap.parse_args(argv)
    if args.list:
        print(_json.dumps(pass_tools.list_ops(), indent=1))
        return 0
    if not args.job_dir or not args.pass_name:
        print("error: pass-tool needs JOB PASS OP "
              "(or --list to show the tools)", file=sys.stderr)
        return 1
    if not args.op:
        print(_json.dumps(pass_tools.list_ops(), indent=1))
        return 0
    try:
        print(_json.dumps(pass_tools.apply_to_job(
            args.job_dir, args.pass_name, args.op,
            out_dir=args.out or None)))
    except (ValueError, RuntimeError, OSError) as e:
        print(f"error: {e}", file=sys.stderr); return 1
    return 0


def timeline_main(argv):
    """python -m amvfx timeline build JOB [-o timeline.json]
    [--settings relight_settings.json] [--preset sunset]
       python -m amvfx timeline render TIMELINE.json -o OUT_DIR
       [--start N] [--end N]
       python -m amvfx timeline validate TIMELINE.json
    — timeline model over a generated job: manifest passes as
    guide layers, source hero, relight layer (split at scene
    cuts for per-segment looks), overlays/effects composited in
    stack order. Render writes a PNG sequence outside the job
    folder; layer segment settings change exactly at split/cut
    boundaries."""
    import os

    from . import timeline as timeline_mod
    ap = argparse.ArgumentParser(
        prog="amvfx timeline",
        description="Build, validate and render an AMVFX "
                    "timeline (layers/blends/overlays/effects "
                    "over a generated job).")
    sub = ap.add_subparsers(dest="action", required=True)
    build = sub.add_parser(
        "build", help="timeline JSON from a job's manifest")
    build.add_argument("job_dir")
    build.add_argument("-o", "--out", default="",
                       help="write timeline JSON here (default: "
                            "print it)")
    build.add_argument("--settings", default="",
                       help="relight_settings.json for the "
                            "relight layer")
    build.add_argument("--preset", default="",
                       help="relight preset for the relight layer")
    build.add_argument("--name", default="")
    render = sub.add_parser(
        "render", help="render a timeline JSON to a PNG sequence")
    render.add_argument("timeline_json")
    render.add_argument("-o", "--out", required=True,
                        help="output folder (outside the job "
                             "folder)")
    render.add_argument("--start", type=int, default=0,
                        help="first timeline frame (0-based)")
    render.add_argument("--end", type=int, default=None,
                        help="end frame (exclusive; default: "
                             "timeline end)")
    validate = sub.add_parser(
        "validate", help="validate a timeline JSON")
    validate.add_argument("timeline_json")
    pieces = sub.add_parser(
        "export-pieces",
        help="export composite + every layer/overlay/pass piece "
             "+ manifest.json for host sends")
    pieces.add_argument("timeline_json")
    pieces.add_argument("-o", "--out", required=True,
                        help="output folder (outside the job)")
    pieces.add_argument("--groups", default="",
                        help="comma list: composite,layers,"
                             "overlays,passes,clean_plate,relit,"
                             "graded,stage (default: all)")
    pieces.add_argument("--output-mode", default="sequence",
                        choices=("sequence", "video"),
                        help="exclusive per piece group")
    pieces.add_argument("--video-container", default="mp4")
    pieces.add_argument("--video-codec", default="h264")
    pieces.add_argument("--start", type=int, default=0)
    pieces.add_argument("--end", type=int, default=None)
    imp = sub.add_parser(
        "import-pieces",
        help="export-pieces folder -> amvfx-timeline JSON "
             "(the document AE/Blender/Resolve builders read)")
    imp.add_argument("export_dir")
    imp.add_argument("-o", "--out", default="",
                     help="write timeline JSON here (default: "
                          "print it)")
    args = ap.parse_args(argv)
    try:
        if args.action == "build":
            settings = None
            if args.settings:
                with open(args.settings, "rb") as f:
                    settings = json.loads(f.read())
                if isinstance(settings, dict) and isinstance(
                        settings.get("settings"), dict):
                    settings = settings["settings"]
            elif args.preset:
                from . import relight
                settings = relight.preset_settings(args.preset)
            tl = timeline_mod.build_timeline(
                args.job_dir, relight_settings=settings,
                name=args.name or None)
            if args.out:
                timeline_mod.save_timeline(tl, args.out)
                print(json.dumps({
                    "timeline": os.path.abspath(args.out),
                    "name": tl["name"], "frames": tl["frames"],
                    "fps": tl["fps"],
                    "layers": [layer["id"]
                               for layer in tl["layers"]],
                    "scene_cuts": tl["scene_cuts"],
                    "missing": tl["missing"],
                    "warnings": tl["warnings"]}))
            else:
                print(json.dumps(tl, indent=2))
            return 0
        if args.action == "validate":
            with open(args.timeline_json, "rb") as f:
                data = json.loads(f.read())
            if isinstance(data, dict) and isinstance(
                    data.get("timeline"), dict) and \
                    data.get("kind") != timeline_mod.TIMELINE_KIND:
                data = data["timeline"]
            report = timeline_mod.validate_timeline(data)
            print(json.dumps(report, indent=2))
            return 0 if report["ok"] else 1
        if args.action == "import-pieces":
            from . import host_layout
            tl = host_layout.pieces_to_timeline(args.export_dir)
            report = timeline_mod.validate_timeline(tl)
            if not report["ok"]:
                raise ValueError(
                    "converted timeline is invalid: "
                    + "; ".join(report["errors"]))
            if args.out:
                timeline_mod.save_timeline(tl, args.out)
                print(json.dumps({
                    "timeline": os.path.abspath(args.out),
                    "name": tl["name"], "frames": tl["frames"],
                    "fps": tl["fps"],
                    "layers": [layer["id"]
                               for layer in tl["layers"]],
                    "warnings": tl["warnings"]}))
            else:
                print(json.dumps(tl, indent=2))
            return 0
        tl = timeline_mod.load_timeline(args.timeline_json)
        if args.action == "export-pieces":
            from . import export_pieces as pieces_mod
            groups = [g.strip() for g in args.groups.split(",")
                      if g.strip()] or None
            report = pieces_mod.export_pieces(
                tl, args.out, groups=groups,
                output_mode=args.output_mode,
                video_container=args.video_container,
                video_codec=args.video_codec,
                start_frame=args.start, end_frame=args.end)
            print(json.dumps(report))
            return 0
        report = timeline_mod.render_timeline(
            tl, args.out, start_frame=args.start,
            end_frame=args.end)
        print(json.dumps(report))
        return 0
    except (ValueError, RuntimeError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1



def layouts_main(argv):
    """python -m amvfx layouts JOB [-o OUT_DIR]
    — Fusion .setting + Nuke .nk merge-chain layouts for a job
    (v0.255.0, WIP): Loaders/Reads per pass or amvfx_timeline.json
    layer, Merge chain in track order, guides passthrough,
    viewer/output. Prints a JSON report."""
    import argparse as _ap
    import json as _json

    from . import host_layout
    ap = _ap.ArgumentParser(
        prog="amvfx layouts",
        description="Write Fusion/Nuke merge-chain layouts "
                    "(AMVFX_Fusion.setting + AMVFX_Nuke.nk) for "
                    "an AMVFX job folder (WIP).")
    ap.add_argument("job_dir")
    ap.add_argument("-o", "--out", default="",
                    help="output folder (default: the job folder)")
    args = ap.parse_args(argv)
    try:
        report = host_layout.layouts_report(
            args.job_dir, out_dir=args.out or None)
    except (ValueError, RuntimeError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    print(_json.dumps(report))
    return 0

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
    ap.add_argument("--output-mode", default=None,
                    choices=["sequence", "video"],
                    help="exclusive primary output: image sequence "
                         "(default) OR relit.<container>, never "
                         "both; a single-frame job forces sequence")
    ap.add_argument("--image-format", choices=["png", "jpeg", "tiff"],
                    default=None,
                    help="sequence format (tiff = 16-bit; jpeg is "
                         "lossy, preview-grade)")
    ap.add_argument("--video-container",
                    choices=["mp4", "mov", "mkv", "webm"],
                    default=None)
    ap.add_argument("--video-codec",
                    choices=["h264", "h265", "prores", "vp9"],
                    default=None,
                    help="must fit the container (prores=mov, "
                         "vp9=webm/mkv, h264/h265=mp4/mov/mkv)")
    ap.add_argument("--video-crf", type=int, default=None,
                    help="quality for crf codecs (0-51, lower = "
                         "better; ignored by ProRes profile)")
    ap.add_argument("--also-exr", action="store_true",
                    default=None,
                    help="also write the relit EXR companion "
                         "(relit_exr/); default: the value "
                         "recorded in --settings, else off")
    ap.add_argument("--frame-range", default="", metavar="START-END",
                    help="render work area, 1-based inclusive "
                         "frame numbers as shown in the app "
                         "(e.g. --frame-range 49-60 renders job "
                         "frames 49 to 60, keeping their original "
                         "numbers); default: the frame_range "
                         "recorded in --settings when it carries "
                         "one, else the whole job; "
                         "--frame-range whole forces the whole "
                         "job")
    ap.add_argument("--preset-previews", action="store_true",
                    help="render every preset on frame 1 of this clip "
                         "(preset picker thumbnails) and exit")
    ap.add_argument("--revert", action="store_true",
                    help="restore the previous relight snapshot "
                         "(taken automatically before a re-render "
                         "overwrites relit output/settings) and "
                         "exit; the current look is snapshotted "
                         "first, so reverting again redoes it")
    ap.add_argument("--snapshot-version", type=int, default=None,
                    metavar="N",
                    help="with --revert, restore snapshot vN "
                         "instead of the latest")
    ap.add_argument("--list-snapshots", action="store_true",
                    help="list relight revert snapshots for this "
                         "job folder as JSON and exit")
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
    if args.list_snapshots:
        print(json.dumps(relight.list_relight_snapshots(
            args.out or args.job_dir), indent=2))
        return 0
    if args.revert:
        try:
            record = relight.revert_relight(
                args.out or args.job_dir,
                version=args.snapshot_version)
        except ValueError as exc:
            ap.error(str(exc))
        except (RuntimeError, OSError) as exc:
            print(f"error: {' '.join(str(exc).split())}",
                  file=sys.stderr)
            return 1
        print(json.dumps(record, indent=2))
        return 0
    if args.snapshot_version is not None:
        ap.error("--snapshot-version needs --revert")
    if args.preset_previews:
        previews = relight.preset_previews(
            args.job_dir, out_dir=args.out or None)
        print(json.dumps(previews, indent=2))
        return 0
    settings = (relight.preset_settings(args.preset) if args.preset
                else relight.RelightSettings())
    recorded_range = None
    recorded_output = {}
    if args.settings:
        try:
            with open(args.settings) as f:
                data = json.load(f)
        except (OSError, ValueError) as exc:
            ap.error(f"cannot read --settings {args.settings}: {exc}")
        if not isinstance(data, dict):
            ap.error(f"--settings {args.settings} must contain a JSON "
                     "object of relight settings")
        settings = relight.merged_settings(args.preset, data)
        # A full relight_settings.json record carries the work
        # area it was rendered with; merged_settings reads only
        # the settings subdict, so the range used to be silently
        # discarded and re-running an exported work-area render
        # re-rendered (and overwrote) the whole job.
        if isinstance(data.get("frame_range"), dict):
            recorded_range = data["frame_range"]
        # Same silent-drop class for output settings: the
        # record carries output_mode/formats/codec/crf/
        # also_exr/output_options, and re-running an exported
        # video render used to produce a PNG sequence.
        # Explicit flags win; record fills the rest.
        for key in ("output_mode", "image_format",
                    "video_container", "video_codec",
                    "video_crf", "also_exr", "output_options",
                    "export_fps", "encode_preset"):
            if key in data:
                recorded_output[key] = data[key]
    try:
        relight.apply_overrides(settings, args.overrides)
    except ValueError as exc:
        ap.error(str(exc))
    for note in settings.adjustments:
        print(f"warning: settings adjusted: {note}",
              file=sys.stderr)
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
    # Work area: explicit flag wins, then the recorded range,
    # else whole job. Flag numbers are 1-based inclusive (app
    # display); the engine range is 0-based inclusive.
    frame_range = recorded_range
    if args.frame_range:
        text = args.frame_range.strip().lower()
        if text in ("whole", "all", "none"):
            frame_range = None
        else:
            parts = text.replace("..", "-").split("-")
            try:
                if len(parts) != 2:
                    raise ValueError
                lo, hi = int(parts[0]), int(parts[1])
            except ValueError:
                ap.error("--frame-range needs START-END in "
                         "1-based frame numbers (e.g. 49-60) or "
                         f"'whole', got {args.frame_range!r}")
            if lo < 1 or hi < lo:
                ap.error("--frame-range needs 1 <= START <= END, "
                         f"got {args.frame_range!r}")
            frame_range = {"start": lo - 1, "end": hi - 1}
    if frame_range is not None:
        print(f"[amvfx] work area: frames "
              f"{frame_range.get('start', 0) + 1}-"
              f"{(frame_range.get('end') or 0) + 1} "
              f"({'--frame-range' if args.frame_range else 'recorded in --settings'})",
              file=sys.stderr, flush=True)
    try:
        def _out(flag, key, default):
            return flag if flag is not None else \
                recorded_output.get(key, default)
        record = relight.relight_job(
            args.job_dir, out_dir=args.out or None, settings=settings,
            preset=args.preset or None,
            output_mode=_out(args.output_mode, "output_mode",
                             "sequence"),
            frame_range=frame_range,
            image_format=_out(args.image_format, "image_format",
                              "png"),
            video_container=_out(args.video_container,
                                 "video_container", "mp4"),
            video_codec=_out(args.video_codec, "video_codec",
                             "h264"),
            video_crf=_out(args.video_crf, "video_crf", 18),
            also_exr=bool(_out(args.also_exr, "also_exr", False)),
            output_options=recorded_output.get("output_options"),
            export_fps=recorded_output.get("export_fps", 0) or 0,
            encode_preset=recorded_output.get(
                "encode_preset") or "medium",
            # Progress to stderr: stdout is the JSON record alone,
            # so `amvfx relight JOB | jq` parses (generate parity).
            progress=lambda m, *_: print(
                f"[amvfx] {m}", file=sys.stderr, flush=True))
    except ValueError as exc:
        ap.error(str(exc))
    except (RuntimeError, OSError) as exc:
        print(f"error: {' '.join(str(exc).split())}",
              file=sys.stderr)
        return 1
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
    import sys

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
                         "sequence; a generated AMVFX job folder "
                         "(sequence/video/EXR output) stages its "
                         "source pass with alpha/depth picked up "
                         "automatically")
    ap.add_argument("plate",
                    help="background plate image (or folder of plate "
                         "frames / a generated job folder, matched "
                         "frame-for-frame)")
    ap.add_argument("-o", "--out", required=True,
                    help="output PNG (output folder for a sequence)")
    ap.add_argument("--alpha", default="",
                    help="separate alpha pass image (overrides the "
                         "character's own alpha channel)")
    ap.add_argument("--depth", default="",
                    help="depth pass image (near = bright) for a "
                         "depth-aware shadow")
    ap.add_argument("--shadow-opacity", type=float, default=0.55)
    ap.add_argument("--stage-options", default="",
                    help="JSON object of stage tool options")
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
    ap.add_argument("--light-x", type=float, default=None,
                    help="stage light X -1..1 (left..right)")
    ap.add_argument("--light-y", type=float, default=None,
                    help="stage light height in character heights")
    ap.add_argument("--light-z", type=float, default=None,
                    help="stage light Z: +1 front/camera, -1 behind")
    ap.add_argument("--light-align", default="",
                    help="light align preset: front/behind/left/"
                         "right/top/low_front/low_behind/"
                         "three_quarter")
    ap.add_argument("--alpha-quality", type=int, default=0,
                    choices=(0, 512, 1024),
                    help="1024 regenerates the character alpha with "
                         "BiRefNet quality for staging")
    ap.add_argument("--shadow-out", default="",
                    help="also write the generated shadow as a PNG")
    args = ap.parse_args(argv)
    import os
    try:
        if any(os.path.isdir(p) for p in
               (args.character, args.plate, args.alpha, args.depth)
               if p):
            report = _stage_sequence(args)
        else:
            inputs = [("character", args.character),
                      ("plate", args.plate), ("alpha", args.alpha),
                      ("depth", args.depth),
                      ("look LUT", args.look
                       if args.look.lower().endswith(".cube") else "")]
            _refuse_same_file(args.out, inputs, "stage")
            if args.shadow_out:
                _refuse_same_file(args.shadow_out, inputs, "stage shadow")
                _refuse_same_file(args.shadow_out,
                                  [("output", args.out)], "stage shadow")
            result, image, resized, placement = _stage_one(
                args, args.character, args.plate, args.alpha,
                args.depth)
            io_utils.save_png(args.out, image)
            if args.shadow_out:
                io_utils.save_png(args.shadow_out, result["shadow"])
            report = {"out": args.out, "output_published": True,
                      "plate_sample": result["plate_sample"],
                      "character_resized_to_plate": resized,
                      "placement": placement,
                      "adjustments": _stage_adjustments(
                          result, placement),
                      "look": args.look or None}
    except (ValueError, RuntimeError, OSError) as exc:
        ap.error(str(exc))
    for note in report.get("adjustments") or []:
        print(f"warning: settings adjusted: {note}", file=sys.stderr)
    for note in report.get("warnings") or []:
        print(f"warning: {note}", file=sys.stderr)
    print(json.dumps(report, indent=2))
    return 0


def _stage_adjustments(result, placement):
    notes = list((placement or {}).get("adjustments") or [])
    notes += list(result.get("adjustments") or [])
    notes += list(result.get("look_adjustments") or [])
    return notes


def _stage_one(args, character, plate_path, alpha_path, depth_path):
    """One Character Stage frame from files; returns (result, image,
    resized, placement)."""
    from . import io_utils
    char, alpha = io_utils.load_image_rgba(character)
    plate = io_utils.load_image(plate_path)
    if alpha_path:
        alpha = io_utils.load_image(alpha_path)[:, :, 0]
    depth = (io_utils.load_image(depth_path)[:, :, 0]
             if depth_path else None)
    return _stage_one_arrays(args, char, alpha, plate, depth)


def _stage_one_arrays(args, char, alpha, plate, depth):
    """One Character Stage frame from arrays (files or job passes)."""
    from . import character_stage, looks
    if getattr(args, "alpha_quality", 0) == 1024:
        from . import backends
        alpha = backends.BiRefNetOnnx(quality=True).alpha(char)
    if alpha.shape != char.shape[:2]:
        alpha = _resize_to(alpha, char.shape[:2])
    shape = plate.shape[:2]
    resized = char.shape[:2] != shape
    placement = None
    if args.stretch:
        # Premultiplied resize (see place_character): straight
        # RGB+alpha resize bleeds the RGB under transparent
        # pixels into the edge -- a dark fringe.
        import numpy as np
        placed_a = _resize_to(alpha, shape)
        placed_rgb = _resize_to(char * alpha[..., None], shape)
        safe_a = np.where(placed_a > 1e-6, placed_a, 1.0)
        char = np.clip(np.where(
            placed_a[..., None] > 1e-6,
            placed_rgb / safe_a[..., None], 0.0), 0.0, 1.0)
        alpha = placed_a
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
                bottom_y=placement["bottom_y"],
                premultiply=False)["rgb"][:, :, 0]
    light_position = getattr(args, "light_align", "") or None
    if light_position is None and any(
            getattr(args, k, None) is not None
            for k in ("light_x", "light_y", "light_z")):
        light_position = [args.light_x if args.light_x is not None
                          else 0.55,
                          args.light_y if args.light_y is not None
                          else 1.35,
                          args.light_z if args.light_z is not None
                          else 0.65]
    result = character_stage.composite(
        char, alpha, plate, depth=depth,
        light_position=light_position,
        shadow_opacity=args.shadow_opacity,
        options=(json.loads(args.stage_options)
                 if getattr(args, "stage_options", "") else None),
        shadow_softness=args.shadow_softness,
        rim_strength=args.rim_strength)
    image = result["image"]
    if args.look:
        if args.look.lower().endswith(".cube"):
            image = looks.apply_lut(image, looks.read_cube(args.look))
        else:
            from . import settings as user_settings
            look = user_settings.find_look(args.look)
            result["look_adjustments"] = list(look.adjustments)
            image = looks.apply_look(image, look)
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


def _job_format(path):
    """\"sequence\" | \"video\" | \"exr\" when path is a generated AMVFX
    job folder, else None. The desktop Stage tab already accepts a
    job folder; the CLI scanned only the top level for frames, so a
    job (passes in subfolders / movies / EXR layers) failed with
    \"has no image frames\"."""
    import os
    if not path or not os.path.isdir(path):
        return None
    from . import relight
    return relight.job_input_format(path)


def _job_pass(job_dir, name, index, label):
    """One pass frame of a job, or a named error: a corrupt frame
    must fail the export (previous sequence untouched) instead of
    being skipped and shifting every later frame."""
    from . import relight
    frame = relight.read_pass_frame(job_dir, name, index)
    if frame is not None and name == "depth":
        # A near-black job's exported depth flips back to the
        # internal 1=near stage/relight convention (manifest
        # depth_polarity); previews/hosts still see the file.
        frame = relight.internal_depth_frame(job_dir, frame)
    if frame is None:
        raise ValueError(
            f"{label} job frame {index + 1}: the {name} pass is "
            f"missing or corrupt in {job_dir!r} — refusing to skip "
            "it and shift the sequence; regenerate or repair the job")
    return frame


def _real(path):
    import os
    return os.path.normcase(os.path.realpath(path))


def _is_within(path, folder):
    import os
    p, f = _real(path), _real(folder)
    return p == f or p.startswith(f + os.sep)


def _refuse_same_file(out, inputs, what):
    """An export must never overwrite one of its own inputs (the
    source character/plate/LUT would be destroyed by its own job)."""
    for label, path in inputs:
        if path and _real(out) == _real(path):
            raise ValueError(
                f"{what} output {out!r} is the {label} input itself "
                "— refusing to overwrite the source; choose a "
                "different output path")


def _refuse_sequence_overlap(out, inputs, what):
    """Sequence output folder must not overlap an input folder:
    writing frame_####.png into (or around) the source folder
    overwrites frames not yet read and pollutes the input so the
    next run grades its own output."""
    import os
    import re
    for label, path in inputs:
        if not path:
            continue
        if os.path.isdir(path):
            if _is_within(out, path) or _is_within(path, out):
                raise ValueError(
                    f"{what} output folder {out!r} overlaps the "
                    f"{label} folder {path!r} — refusing to write "
                    "frames over the source; choose a separate "
                    "output folder")
        elif (_real(os.path.dirname(os.path.abspath(path)))
              == _real(out)
              and re.fullmatch(r"frame_\d+\.png",
                               os.path.basename(path), re.I)):
            raise ValueError(
                f"{what} output folder {out!r} contains the "
                f"{label} input {path!r}, which a frame_####.png "
                "export would overwrite — choose a separate "
                "output folder")


def _refuse_folder_overlap(a, b, what):
    if a and b and (_is_within(a, b) or _is_within(b, a)):
        raise ValueError(
            f"{what} folders {a!r} and {b!r} overlap — they would "
            "overwrite each other's frames; choose separate folders")


def _begin_sequence(out_dir):
    """Start a staged sequence export inside the output folder.
    Returns (staging_dir, output_existed)."""
    import os
    import tempfile
    existed = os.path.isdir(out_dir)
    os.makedirs(out_dir, exist_ok=True)
    return (tempfile.mkdtemp(prefix=".amvfx-seq-", dir=out_dir),
            existed)


def _verify_staged(staging, count):
    import os
    for i in range(count):
        path = os.path.join(staging, f"frame_{i + 1:04d}.png")
        if not os.path.isfile(path) or os.path.getsize(path) == 0:
            raise RuntimeError(
                f"staged frame {i + 1} of {count} is missing/empty "
                "— previous sequence left untouched")


def _publish_sequence(out_dir, staging, count):
    """Replace the managed frame_####.png sequence in out_dir with
    the staged one: stale frames from a longer previous sequence are
    removed, unrelated user files are kept."""
    import os
    import re
    import shutil
    _verify_staged(staging, count)
    new = {f"frame_{i + 1:04d}.png" for i in range(count)}
    previous = [n for n in os.listdir(out_dir)
                if re.fullmatch(r"frame_\d+\.png", n, re.I)]
    for name in previous:
        if not os.path.isfile(os.path.join(out_dir, name)):
            raise RuntimeError(
                f"{os.path.join(out_dir, name)!r} is not a file — "
                "refusing to publish over it; previous sequence "
                "left untouched")
    stale = [n for n in previous if n not in new]
    for name in sorted(new):
        os.replace(os.path.join(staging, name),
                   os.path.join(out_dir, name))
    for name in stale:
        os.unlink(os.path.join(out_dir, name))
    shutil.rmtree(staging, ignore_errors=True)
    return {"output_published": True,
            "previous_sequence_replaced": bool(previous),
            "stale_frames_removed": len(stale)}


def _discard_sequence(out_dir, staging, existed):
    import os
    import shutil
    if staging:
        shutil.rmtree(staging, ignore_errors=True)
    if not existed:
        try:
            os.rmdir(out_dir)  # only succeeds if still empty
        except OSError:
            pass


def _stage_sequence(args):
    """Sequence staging (WIP): CHARACTER and/or PLATE as folders of
    frames or generated AMVFX job folders (sequence/video/EXR — a
    character job's alpha/depth passes are picked up automatically,
    explicit --alpha/--depth still win and may themselves be stills,
    frame folders or job folders); a still plate/alpha/depth is
    reused every frame, a folder/job is matched frame-for-frame.
    -o is the output folder (a single-frame shot may write one PNG
    file instead)."""
    import os

    import numpy as np

    from . import io_utils, relight
    char_job = _job_format(args.character)
    plate_job = _job_format(args.plate)
    alpha_job = _job_format(args.alpha) if args.alpha else None
    depth_job = _job_format(args.depth) if args.depth else None
    char_frames = (None if char_job else
                   _sequence_frames(args.character, "character"))
    plate_frames = (None if plate_job else
                    _sequence_frames(args.plate, "plate"))
    alpha_frames = (None if alpha_job or not args.alpha else
                    _sequence_frames(args.alpha, "alpha"))
    depth_frames = (None if depth_job or not args.depth else
                    _sequence_frames(args.depth, "depth"))

    def count_of(job, frames, pass_name="source"):
        if job:
            return relight.pass_frame_count(
                {"character": args.character, "plate": args.plate,
                 "alpha": args.alpha, "depth": args.depth}[job[0]],
                pass_name)
        return len(frames) if frames is not None else None

    counts = {
        "character": count_of(("character", char_job) if char_job
                              else None, char_frames),
        "plate": count_of(("plate", plate_job) if plate_job else None,
                          plate_frames),
        "alpha": count_of(("alpha", alpha_job) if alpha_job else None,
                          alpha_frames, "alpha"),
        "depth": count_of(("depth", depth_job) if depth_job else None,
                          depth_frames, "depth"),
    }
    count = next((counts[k] for k in
                  ("character", "plate", "alpha", "depth")
                  if counts[k] is not None), None)
    if not count:
        raise ValueError("no frames to stage — the character/plate "
                         "folders or jobs contain no source frames")
    for label, n in counts.items():
        if n is not None and n != count:
            raise ValueError(
                f"{label} sequence has {n} frames but the "
                f"shot needs {count} — folders are matched "
                "frame-for-frame, so refusing to freeze/repeat the "
                "last frame or silently drop the extra frames")
    warnings = []
    character_job = plate_job_info = None
    auto_alpha = auto_depth = False
    if char_job:
        character_job = {"job_dir": args.character,
                         "input_format": char_job,
                         "alpha_from": None, "depth_from": None}
        if not args.alpha:
            n = relight.pass_frame_count(args.character, "alpha")
            if n == count:
                auto_alpha = True
                character_job["alpha_from"] = "alpha pass"
            elif n:
                raise ValueError(
                    f"character job alpha pass has {n} frames but "
                    f"the source pass has {count} — refusing to "
                    "stage misaligned passes; regenerate the job")
            else:
                warnings.append(
                    "character job has no alpha pass - character "
                    "treated as fully opaque; generate the alpha "
                    "pass for a cut-out")
        if not args.depth:
            n = relight.pass_frame_count(args.character, "depth")
            if n == count:
                auto_depth = True
                character_job["depth_from"] = "depth pass"
            elif n:
                raise ValueError(
                    f"character job depth pass has {n} frames but "
                    f"the source pass has {count} — refusing to "
                    "stage misaligned passes; regenerate the job")
    if plate_job:
        plate_job_info = {"job_dir": args.plate,
                          "input_format": plate_job}
    inputs = [("character", args.character), ("plate", args.plate),
              ("alpha", args.alpha), ("depth", args.depth),
              ("look LUT", args.look
               if args.look.lower().endswith(".cube") else "")]
    # A single-frame JOB may write one PNG; a plain frame folder
    # keeps the sequence contract (folder out) even at one frame.
    single = (count == 1 and (char_job or plate_job)
              and os.path.splitext(args.out)[1].lower() in _IMAGE_EXTS)
    if os.path.splitext(args.out)[1].lower() in _IMAGE_EXTS \
            and not single:
        raise ValueError("sequence staging: -o must be an output "
                         "folder, not an image file")
    if args.shadow_out and not single and os.path.splitext(
            args.shadow_out)[1].lower() in _IMAGE_EXTS:
        raise ValueError("sequence staging: --shadow-out must be an "
                         "output folder, not an image file")

    def pick(frames, still, i):
        return frames[i] if frames is not None else still

    def frame_arrays(i):
        if char_job:
            char = _job_pass(args.character, "source", i, "character")
            alpha = (_job_pass(args.character, "alpha", i,
                               "character")[:, :, 0]
                     if auto_alpha
                     else np.ones(char.shape[:2], np.float32))
            depth = (_job_pass(args.character, "depth", i,
                               "character")[:, :, 0]
                     if auto_depth else None)
        else:
            char, alpha = io_utils.load_image_rgba(
                pick(char_frames, args.character, i))
            depth = None
        plate = (_job_pass(args.plate, "source", i, "plate")
                 if plate_job else
                 io_utils.load_image(pick(plate_frames, args.plate, i)))
        if args.alpha:
            alpha = (_job_pass(args.alpha, "alpha", i, "alpha")
                     [:, :, 0] if alpha_job else
                     io_utils.load_image(
                         pick(alpha_frames, args.alpha, i))[:, :, 0])
        if args.depth:
            depth = (_job_pass(args.depth, "depth", i, "depth")
                     [:, :, 0] if depth_job else
                     io_utils.load_image(
                         pick(depth_frames, args.depth, i))[:, :, 0])
        return char, alpha, plate, depth

    if single:
        _refuse_same_file(args.out, inputs, "stage")
        for label, path in inputs:
            if path and os.path.isdir(path) \
                    and _is_within(args.out, path):
                raise ValueError(
                    f"stage output {args.out!r} is inside the "
                    f"{label} folder {path!r} — refusing to write "
                    "into the source; choose a path outside it")
        if args.shadow_out:
            _refuse_same_file(args.shadow_out, inputs, "stage shadow")
            _refuse_same_file(args.shadow_out,
                              [("output", args.out)], "stage shadow")
        result, image, _resized, placement = _stage_one_arrays(
            args, *frame_arrays(0))
        io_utils.save_png(args.out, image)
        if args.shadow_out:
            io_utils.save_png(args.shadow_out, result["shadow"])
        return {"out": args.out, "frames": 1,
                "output_published": True,
                "plate_sample": result["plate_sample"],
                "placement": placement,
                "adjustments": _stage_adjustments(result, placement),
                "warnings": warnings,
                "character_job": character_job,
                "plate_job": plate_job_info,
                "look": args.look or None}
    _refuse_sequence_overlap(args.out, inputs, "stage")
    if args.shadow_out:
        _refuse_sequence_overlap(args.shadow_out, inputs,
                                 "stage shadow")
        _refuse_folder_overlap(args.out, args.shadow_out,
                               "stage output/shadow")
    last_sample = None
    adjustments = []
    staging, existed = _begin_sequence(args.out)
    shadow_staging = shadow_existed = None
    try:
        if args.shadow_out:
            shadow_staging, shadow_existed = _begin_sequence(
                args.shadow_out)
        for i in range(count):
            result, image, _resized, _placement = _stage_one_arrays(
                args, *frame_arrays(i))
            io_utils.save_png(
                os.path.join(staging, f"frame_{i + 1:04d}.png"), image)
            if shadow_staging:
                io_utils.save_png(
                    os.path.join(shadow_staging,
                                 f"frame_{i + 1:04d}.png"),
                    result["shadow"])
            last_sample = result["plate_sample"]
            for note in _stage_adjustments(result, _placement):
                if note not in adjustments:
                    adjustments.append(note)
        # Verify both sequences before publishing either, so a
        # failure cannot leave new frames beside an old shadow set.
        _verify_staged(staging, count)
        if shadow_staging:
            _verify_staged(shadow_staging, count)
        publish = _publish_sequence(args.out, staging, count)
        staging = None
        if shadow_staging:
            publish["shadow_publish"] = _publish_sequence(
                args.shadow_out, shadow_staging, count)
            shadow_staging = None
    except BaseException:
        _discard_sequence(args.out, staging, existed)
        if shadow_staging:
            _discard_sequence(args.shadow_out, shadow_staging,
                              shadow_existed)
        raise
    return {"out": args.out, "frames": count, **publish,
            "plate_sample_last_frame": last_sample,
            "adjustments": adjustments,
            "warnings": warnings,
            "character_job": character_job,
            "plate_job": plate_job_info,
            "look": args.look or None}

def look_main(argv):
    """python -m amvfx look INPUT -o OUT [--look NAME | --cube FILE]
    [--export-cube FILE] / --list — AMV Looks Pack (WIP)."""
    import argparse
    import sys

    from . import io_utils, looks
    ap = argparse.ArgumentParser(
        prog="amvfx look",
        description="AMV Looks Pack (WIP): apply a built-in colour "
                    "look or a .cube LUT to an image or a folder of "
                    "frames, and/or export a "
                    "look as a shareable .cube file.")
    ap.add_argument("input", nargs="?", default="",
                    help="image, folder of frames, or generated "
                         "AMVFX job folder (its source pass is "
                         "graded) to grade (omit with --list or a "
                         "bare --export-cube)")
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
    publish = {}
    input_job = None
    try:
        # Custom looks work by name here too (they always did in
        # `stage`); builtin_look alone rejected them.
        from . import settings as user_settings
        look = user_settings.find_look(args.look) if args.look else None
        if args.export_cube and look is None:
            ap.error("--export-cube needs --look (a .cube input "
                     "is already a LUT file)")
        # Validate every output against every input before writing
        # anything: an export over its own source destroys it, and a
        # .cube written before a failed grade looked like success.
        if args.export_cube:
            _refuse_same_file(
                args.export_cube,
                [("input", args.input), ("cube", args.cube),
                 ("output", args.out)], "look .cube export")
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
                # A generated job folder grades its source pass
                # (sequence/video/EXR) instead of failing the
                # top-level frame scan.
                from . import relight
                job = _job_format(args.input)
                if job:
                    input_job = {"job_dir": args.input,
                                 "input_format": job}
                    total = relight.pass_frame_count(args.input,
                                                     "source")
                    if not total:
                        raise ValueError(
                            f"job {args.input!r} has no source "
                            "frames to grade")
                    source_frames = (
                        lambda i: _job_pass(args.input, "source", i,
                                            "input"))
                else:
                    paths = _sequence_frames(args.input, "input")
                    total = len(paths)
                    source_frames = (
                        lambda i: io_utils.load_image(paths[i]))
                single = (total == 1 and job and os.path.splitext(
                    args.out)[1].lower() in _IMAGE_EXTS)
                if os.path.splitext(args.out)[1].lower() in _IMAGE_EXTS \
                        and not single:
                    raise ValueError(
                        "sequence grading: -o must be an output "
                        "folder, not an image file")
                if single:
                    _refuse_same_file(
                        args.out, [("input", args.input),
                                   ("cube", args.cube)], "look")
                    if _is_within(args.out, args.input):
                        raise ValueError(
                            f"look output {args.out!r} is inside "
                            f"the input folder {args.input!r} — "
                            "refusing to write into the source; "
                            "choose a path outside it")
                    io_utils.save_png(args.out,
                                      grade(source_frames(0)))
                    publish = {"output_published": True}
                    frames = 1
                else:
                    _refuse_sequence_overlap(
                        args.out, [("input", args.input),
                                   ("cube", args.cube)], "look")
                    staging, existed = _begin_sequence(args.out)
                    try:
                        for i in range(total):
                            io_utils.save_png(
                                os.path.join(staging,
                                             f"frame_{i + 1:04d}.png"),
                                grade(source_frames(i), seed=i))
                        publish = _publish_sequence(
                            args.out, staging, total)
                        staging = None
                    except BaseException:
                        _discard_sequence(args.out, staging, existed)
                        raise
                    frames = total
            else:
                _refuse_same_file(
                    args.out, [("input", args.input),
                               ("cube", args.cube)], "look")
                io_utils.save_png(
                    args.out, grade(io_utils.load_image(args.input)))
                publish = {"output_published": True}
        if args.export_cube:
            looks.write_cube(args.export_cube,
                             looks.make_lut(look, args.lut_size),
                             title=f"AMVFX {look.name}")
    except (ValueError, RuntimeError, OSError) as exc:
        ap.error(str(exc))
    adjustments = list(look.adjustments) if look is not None else []
    for note in adjustments:
        print(f"warning: settings adjusted: {note}", file=sys.stderr)
    report = {"look": args.look or None, "cube": args.cube or None,
              "out": args.out or None, "frames": frames,
              "input_job": input_job, **publish,
              "adjustments": adjustments,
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


def benchmark_main(argv):
    """python -m amvfx benchmark [--speed-profile balanced]
    [--json] [--out-md FILE] [--out-json FILE] -- fixed synthetic
    clip through the lite stages, cached models only (never
    downloads); uncalibrated/no-model labelling when weights are
    absent."""
    import os

    from . import benchmark
    ap = argparse.ArgumentParser(
        prog="amvfx benchmark",
        description="Benchmark the lite pipeline stages on a fixed "
                    "synthetic clip (held + moving frames) in a "
                    "temp folder. Real model stages run only from "
                    "already-cached weights -- this never downloads; "
                    "absent models fall back to derived stand-ins "
                    "and the report is labelled uncalibrated/no "
                    "model.")
    ap.add_argument("--speed-profile",
                    choices=["ultra", "speed", "balanced", "quality"],
                    default="balanced")
    ap.add_argument("--device", choices=["auto", "cpu", "gpu"],
                    default="auto")
    ap.add_argument("--onnx-provider",
                    choices=["auto", "cuda", "directml", "coreml",
                             "cpu"], default="auto",
                    help="ONNX provider preference for alpha/depth; "
                         "unavailable preference falls back with "
                         "the reason in the report")
    ap.add_argument("--onnx-fp16", action="store_true",
                    help="request FP16 where the provider supports "
                         "it (report records provider + precision; "
                         "no speedup is claimed -- measure it)")
    ap.add_argument("--frames", type=int, default=12)
    ap.add_argument("--width", type=int, default=320)
    ap.add_argument("--height", type=int, default=180)
    ap.add_argument("--alpha-size", type=int, default=0,
                    choices=[0, 512, 1024])
    ap.add_argument("--depth-size", type=int, default=0,
                    choices=[0, 196, 256, 384, 518])
    ap.add_argument("--no-keep-blinks", dest="keep_blinks",
                    action="store_false", default=True,
                    help="legacy full-frame-only hold detection")
    ap.add_argument("--json", action="store_true",
                    help="print the JSON report instead of markdown")
    ap.add_argument("--out-md", default="",
                    help="also write the markdown report here")
    ap.add_argument("--out-json", default="",
                    help="also write the JSON report here")
    args = ap.parse_args(argv)
    if args.out_md and args.out_json and \
            os.path.realpath(args.out_md) == \
            os.path.realpath(args.out_json):
        ap.error("--out-md and --out-json must be different files")
    try:
        report = benchmark.run_benchmark(
            frames=args.frames, width=args.width, height=args.height,
            speed_profile=args.speed_profile, device=args.device,
            alpha_size=args.alpha_size, depth_size=args.depth_size,
            keep_blinks=args.keep_blinks,
            onnx_provider=args.onnx_provider,
            onnx_fp16=args.onnx_fp16)
    except ValueError as exc:
        ap.error(str(exc))
    markdown = benchmark.format_markdown(report)
    text_json = json.dumps(report, indent=2)
    for path, text in ((args.out_md, markdown),
                       (args.out_json, text_json + "\n")):
        if not path:
            continue
        try:
            parent = os.path.dirname(os.path.abspath(path))
            os.makedirs(parent, exist_ok=True)
            with open(path, "w") as f:
                f.write(text)
        except OSError as exc:
            ap.error(f"cannot write {path}: {exc}")
    if args.json:
        print(text_json)
    else:
        print(markdown, end="")
    return 0


def workspace_report_main(argv):
    """python -m amvfx workspace-report [--json] [--dir DIR ...] --
    read-only model-cache / incomplete-download / staging-orphan /
    missing-history-job report. Deletes nothing."""
    from . import workspace_report
    ap = argparse.ArgumentParser(
        prog="amvfx workspace-report",
        description="Report what AMVFX holds on disk: model cache "
                    "total and by model, stale/active incomplete "
                    "downloads, orphaned .amvfx_export_* staging "
                    "folders in known job/output folders, and "
                    "history jobs missing on disk. Read-only: "
                    "nothing is deleted (deletion is the separate "
                    "confirmed workspace-cleanup command).")
    ap.add_argument("--json", action="store_true",
                    help="machine-readable report")
    ap.add_argument("--dir", action="append", default=[],
                    dest="dirs", metavar="DIR",
                    help="extra folder to check for staging orphans "
                         "(it and its immediate subfolders; "
                         "repeatable)")
    ap.add_argument("--cache-dir", default="",
                    help="model cache folder (default: the HF cache)")
    args = ap.parse_args(argv)
    report = workspace_report.workspace_report(
        cache_dir=args.cache_dir or None, extra_dirs=args.dirs)
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(workspace_report.format_markdown(report), end="")
    return 0


def workspace_cleanup_main(argv):
    """python -m amvfx workspace-cleanup [--confirm]
    [--older-than-days N] [--dir DIR ...] [--json] -- delete ONLY
    stale incomplete downloads + .amvfx_export_* staging orphans
    older than N days (default 7). Dry-run by default: lists
    candidates + bytes and deletes nothing until --confirm.
    Active partial downloads, finished models and job folders
    are always kept."""
    from . import workspace_report
    ap = argparse.ArgumentParser(
        prog="amvfx workspace-cleanup",
        description="Delete only stale incomplete downloads "
                    "(finished blob already present) and orphaned "
                    ".amvfx_export_* staging folders older than "
                    "--older-than-days. Dry-run by default: "
                    "nothing is deleted without --confirm. "
                    "Active partial downloads, finished models "
                    "and job folders are always kept.")
    ap.add_argument("--confirm", action="store_true",
                    help="actually delete the listed candidates "
                         "(default: dry run, delete nothing)")
    ap.add_argument("--older-than-days", type=float, default=7,
                    metavar="N",
                    help="only items older than N days are "
                         "eligible (default 7)")
    ap.add_argument("--json", action="store_true",
                    help="machine-readable result")
    ap.add_argument("--dir", action="append", default=[],
                    dest="dirs", metavar="DIR",
                    help="extra folder to check for staging "
                         "orphans (repeatable)")
    ap.add_argument("--cache-dir", default="",
                    help="model cache folder (default: HF cache)")
    args = ap.parse_args(argv)
    if not math.isfinite(args.older_than_days) or \
            not 0 <= args.older_than_days <= 3650:
        ap.error("--older-than-days must be a number in "
                 f"[0, 3650], got {args.older_than_days!r}")
    result = workspace_report.cleanup_workspace(
        cache_dir=args.cache_dir or None, extra_dirs=args.dirs,
        older_than_seconds=args.older_than_days * 86400,
        confirm=args.confirm)
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print(workspace_report.format_cleanup_markdown(result),
              end="")
    return 1 if result["errors"] else 0


def diagnostics_main(argv):
    """python -m amvfx diagnostics [--out FILE] [--app-dir DIR] --
    opt-in diagnostics bundle JSON: version, system check,
    sanitized settings (basenames only, no secrets), recent job
    manifest summaries and the read-only host sync report.
    Explicitly NO footage/frames. Prints JSON, or writes --out
    and says so on stderr (stdout stays machine-readable)."""
    import os

    from . import diagnostics
    ap = argparse.ArgumentParser(
        prog="amvfx diagnostics",
        description="Opt-in diagnostics bundle (JSON): version, "
                    "system check, sanitized settings, recent "
                    "job manifest summaries, host sync report. "
                    "No footage or frames, paths as basenames "
                    "only, secrets redacted. Nothing is sent "
                    "anywhere -- review the file before sharing.")
    ap.add_argument("--out", default="",
                    help="write the bundle to this file instead "
                         "of printing it")
    ap.add_argument("--app-dir", default=None,
                    help="AMVFX install folder (system-check disk "
                         "drive + host payload; default: the "
                         "folder this package is installed in)")
    args = ap.parse_args(argv)
    bundle = diagnostics.diagnostics_bundle(app_dir=args.app_dir)
    text = json.dumps(bundle, indent=2) + "\n"
    if args.out:
        try:
            parent = os.path.dirname(os.path.abspath(args.out))
            os.makedirs(parent, exist_ok=True)
            with open(args.out, "w", encoding="utf-8") as f:
                f.write(text)
        except OSError as exc:
            ap.error(f"cannot write {args.out}: {exc}")
        print(f"diagnostics bundle written to {args.out} "
              f"(no footage/frames; review before sharing)",
              file=sys.stderr)
    else:
        print(text, end="")
    return 0


def model_licences_main(argv):
    """python -m amvfx model-licences [--json] [--check] [--write]
    -- the shipped licence manifest generated from the catalog.
    --check exits 1 when the shipped files are stale or the
    wired gate is violated; --write regenerates them."""
    from . import model_licences
    ap = argparse.ArgumentParser(
        prog="amvfx model-licences",
        description="Model licence manifest generated from the "
                    "catalog: every model's weights licence, "
                    "commercial class and wired state. A wired "
                    "model must be permissive, or restricted "
                    "with an explicit acknowledgement; wired "
                    "non-commercial/unknown always fails.")
    ap.add_argument("--json", action="store_true",
                    help="print the JSON manifest instead of "
                         "markdown")
    ap.add_argument("--check", action="store_true",
                    help="exit 1 if docs/MODEL_LICENCES.md or "
                         "docs/models_licences.json is stale "
                         "against the catalog, or the wired "
                         "gate is violated")
    ap.add_argument("--write", action="store_true",
                    help="regenerate the shipped manifest files")
    args = ap.parse_args(argv)
    if args.write:
        for path in model_licences.write_manifest():
            print(f"wrote {path}", file=sys.stderr)
        if not args.check and not args.json:
            manifest = model_licences.licence_manifest()
            return 1 if manifest["wired_gate"]["violations"] else 0
    manifest = model_licences.licence_manifest()
    violations = manifest["wired_gate"]["violations"]
    stale = model_licences.stale_files()
    if args.check:
        for rel in stale:
            print(f"stale: {rel} (regenerate with "
                  f"python -m amvfx model-licences --write)",
                  file=sys.stderr)
        for violation in violations:
            print(f"wired gate: {violation}", file=sys.stderr)
        if stale or violations:
            return 1
        print("model licence manifest up to date; wired gate OK",
              file=sys.stderr)
        return 0
    print(model_licences.render_json(manifest) if args.json
          else model_licences.render_markdown(manifest), end="")
    return 1 if violations else 0


def main(argv=None):
    # Resolve argv BEFORE the --version check: python -m amvfx
    # calls main() with argv=None, so checking the parameter first
    # let --version fall through to argparse, which demanded the
    # required input/-o and exited 2.
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] in ("--version", "-V"):
        from . import __version__
        print(f"amvfx {__version__}")
        return 0
    if argv and argv[0] == "timeline":
        return timeline_main(argv[1:])
    if argv and argv[0] == "layouts":
        return layouts_main(argv[1:])
    if argv and argv[0] == "relight":
        return relight_main(argv[1:])
    if argv and argv[0] == "pass-tool":
        return pass_tool_main(argv[1:])
    if argv and argv[0] == "plate":
        return plate_main(argv[1:])
    if argv and argv[0] == "clean-plate":
        return clean_plate_main(argv[1:])
    if argv and argv[0] == "depth-mesh":
        return depth_mesh_main(argv[1:])
    if argv and argv[0] == "zstack":
        return zstack_main(argv[1:])
    if argv and argv[0] == "stage":
        return stage_main(argv[1:])
    if argv and argv[0] == "look":
        return look_main(argv[1:])
    if argv and argv[0] == "plugins":
        return plugins_main(argv[1:])
    if argv and argv[0] == "benchmark":
        return benchmark_main(argv[1:])
    if argv and argv[0] in ("workspace-report", "workspace"):
        return workspace_report_main(argv[1:])
    if argv and argv[0] == "workspace-cleanup":
        return workspace_cleanup_main(argv[1:])
    if argv and argv[0] == "diagnostics":
        return diagnostics_main(argv[1:])
    if argv and argv[0] in ("model-licences", "model-licenses"):
        return model_licences_main(argv[1:])
    if argv and argv[0] == "system-check":
        import argparse as _ap
        import json as _json
        from . import system_check
        _p = _ap.ArgumentParser(
            prog="amvfx system-check",
            description="Check GPU/VRAM/RAM/disk/FFmpeg/models "
                        "readiness, with lite/gpu x speed-profile "
                        "verdicts")
        _p.add_argument("--json", action="store_true",
                        help="machine-readable report")
        _p.add_argument("--device", choices=["auto", "cpu", "gpu"],
                        default="auto")
        _p.add_argument("--onnx-provider",
                        choices=["auto", "cuda", "directml",
                                 "coreml", "cpu"], default="auto",
                        help="ONNX provider preference to check "
                             "(fallback named in the ONNX row)")
        _p.add_argument("--onnx-fp16", action="store_true",
                        help="check FP16 precision for the chosen "
                             "provider")
        _p.add_argument("--app-dir", default=None,
                        help="AMVFX install folder whose drive is "
                             "checked for free disk (default: the "
                             "folder this package is installed in, "
                             "never the current directory)")
        _a = _p.parse_args(argv[1:])
        report = system_check.system_check(
            app_dir=_a.app_dir, device=_a.device,
            provider_preference=_a.onnx_provider,
            fp16=_a.onnx_fp16)
        if _a.json:
            print(_json.dumps(report, indent=2))
        else:
            for r in report["rows"]:
                line = f"[{r['status']:5}] {r['name']}: {r['detail']}"
                if r["fix"]:
                    line += f"  -> {r['fix']}"
                print(line)
            # ok is True only with no warn/error rows; say the
            # overall status out loud so a wall of warnings can
            # never read as a pass.
            print(f"Overall: {report['status']}"
                  + ("" if report["ok"] else
                     " -- see the warn/error rows above"))
        return 0 if report["ok"] else 1
    ap = argparse.ArgumentParser(
        prog="amvfx",
        description="Open-source VFX passes generator (Beeble-style): "
                    "turn an image or video into alpha, depth, normal, "
                    "base color, roughness, metallic and specular passes.")
    from . import __version__ as _version
    ap.add_argument("--version", "-V", action="version",
                    version=f"amvfx {_version}")
    ap.add_argument("input", help="image or video file")
    ap.add_argument("-o", "--out", required=True, help="output directory")
    ap.add_argument("--profile", choices=["lite", "gpu"], default="lite",
                    help="lite = ONNX/CPU models; gpu = adds Marigold "
                         "intrinsics + normals (torch, GPU recommended)")
    ap.add_argument("--passes", default="",
                    help="comma list from: " + ",".join(ALL_PASSES))
    ap.add_argument("--device", choices=["auto", "cpu", "gpu"],
                    default="auto",
                    help="auto = GPU provider when onnxruntime/torch "
                         "report one (CUDA/DirectML/CoreML/MPS), else "
                         "CPU with the reason printed; gpu = ask for "
                         "GPU, fall back to CPU loudly; cpu = force CPU")
    ap.add_argument("--onnx-provider",
                    choices=["auto", "cuda", "directml", "coreml",
                             "cpu"], default="auto",
                    help="ONNX provider preference for alpha/depth "
                         "(auto = CUDA > DirectML > CoreML > CPU; "
                         "a specific preference is tried first and "
                         "any fallback is named in progress + "
                         "manifest; cpu pins ONNX to CPU, "
                         "--device cpu overrides a GPU preference)")
    ap.add_argument("--onnx-fp16", action="store_true",
                    help="opt-in FP16 where the provider supports "
                         "it (CoreML low-precision option; "
                         "CUDA/DirectML in-memory FP16 graph, IO "
                         "kept FP32; CPU stays FP32) -- failures "
                         "retry FP32 with the reason named; no "
                         "speedup is claimed")
    ap.add_argument("--alpha-quality", action="store_true",
                    help="use full BiRefNet instead of BiRefNet-lite for alpha")
    ap.add_argument("--alpha-source",
                    choices=["auto", "input", "model", "chroma"],
                    default=None,
                    help="where the alpha pass comes from: auto "
                         "(default) = a still's non-opaque embedded "
                         "alpha passes through, else the AI matte; "
                         "input = embedded-alpha passthrough, no "
                         "model (stills only -- video is refused); "
                         "model = BiRefNet matte; chroma = classic "
                         "green/blue-screen key, no model")
    ap.add_argument("--alpha-backend", choices=["birefnet", "chroma"],
                    default=None,
                    help="legacy alias: birefnet = --alpha-source "
                         "model; chroma = --alpha-source chroma")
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
    ap.add_argument("--speed-profile",
                    choices=["ultra", "speed", "balanced", "quality"],
                    default="balanced",
                    help="ultra/speed/balanced/quality per-pass defaults "
                         "(alpha/depth size, Marigold steps, encode "
                         "preset); per-pass flags override")
    ap.add_argument("--alpha-size", type=int, default=0,
                    choices=[0, 512, 1024])
    ap.add_argument("--depth-size", type=int, default=0,
                    choices=[0, 196, 256, 384, 518])
    ap.add_argument("--depth-polarity",
                    choices=["near-white", "near-black"],
                    default="near-white",
                    help="exported depth pass convention: near-white "
                         "= 1 is near (default); near-black flips "
                         "the exported depth pass only (0 is near) "
                         "for hosts expecting that -- normal/AO/"
                         "relight keep internal 1=near depth")
    ap.add_argument("--encode-preset", default="",
                    help="x264 preset (ultrafast..veryslow); "
                         "empty = speed profile")
    ap.add_argument("--marigold-steps", type=int, default=0,
                    help="0 = speed profile default")
    ap.add_argument("--max-frames", type=int, default=0)
    ap.add_argument("--max-width", type=int, default=0)
    ap.add_argument("--start-frame", type=int, default=0,
                    help="trim a video: first frame to process (0 = start)")
    ap.add_argument("--end-frame", type=int, default=0,
                    help="trim a video: frame to stop before (0 = to the end)")
    ap.add_argument("--output-mode", choices=["sequence", "video", "exr"],
                    default=None,
                    help="primary output, exclusive: image sequence "
                         "(default; forced for stills), per-pass video "
                         "(video input only), or multi-layer EXR")
    ap.add_argument("--exr", action="store_true",
                    help="also write multi-layer EXR as a companion "
                         "to the primary output")
    ap.add_argument("--image-format", choices=["png", "jpeg", "tiff"],
                    default="png")
    ap.add_argument("--video-container",
                    choices=["mp4", "mov", "mkv", "webm"], default="mp4")
    ap.add_argument("--video-codec",
                    choices=["h264", "h265", "prores", "vp9"],
                    default="h264",
                    help="must fit the container (prores=mov, "
                         "vp9=webm/mkv, h264/h265=mp4/mov/mkv)")
    ap.add_argument("--video-crf", type=int, default=18)
    ap.add_argument("--export-fps", type=float, default=0,
                    help="video export frame rate (e.g. 23.976); "
                         "0 = source fps (default)")
    ap.add_argument("--collision", choices=["overwrite", "fail",
                                             "version"],
                    default="overwrite",
                    help="output folder already holds a job: overwrite "
                         "replaces only AMVFX-managed outputs (default; "
                         "unrelated files untouched), fail refuses, "
                         "version writes to a _2/_3 sibling")
    ap.add_argument("--keep-blinks", dest="keep_blinks",
                    action="store_true", default=True,
                    help="character-region hold guard (default): "
                         "blink-sized motion concentrated in one "
                         "region breaks a held frame even when the "
                         "full-frame diff is under the profile "
                         "threshold")
    ap.add_argument("--no-keep-blinks", dest="keep_blinks",
                    action="store_false",
                    help="legacy full-frame-only hold detection "
                         "(faster reuse, but a small blink in a "
                         "wide shot can be frozen)")
    ap.add_argument("--settings-in-output-name",
                    action="store_true",
                    help="opt-in: job folder carries the effective "
                         "settings, e.g. "
                         "clip_amvfx_balanced_a512_d384 (speed "
                         "profile + alpha/depth sizes) instead of "
                         "clip_amvfx; default off")
    ap.add_argument("--temporal-deflicker", type=float,
                    default=0.0, metavar="STRENGTH",
                    help="opt-in temporal deflicker for depth/"
                         "normal: EMA strength 0-0.9 (0 = off, "
                         "the default; e.g. 0.5 halves each "
                         "frame's jump toward the new estimate). "
                         "Resets at scene cuts; held frames stay "
                         "exact")
    ap.add_argument("--no-resume", action="store_true",
                    help="regenerate even if the output folder already "
                         "holds this exact completed job (default: "
                         "reuse it, verified file by file)")
    ap.add_argument("--no-mp4", action="store_true",
                    help="legacy: sequence output (the default)")
    ap.add_argument("--no-exr", action="store_true",
                    help="legacy: no EXR companion (the default)")
    args = ap.parse_args(argv)
    if args.end_frame and args.end_frame <= args.start_frame:
        ap.error("--end-frame must be greater than --start-frame")
    if args.no_mp4 and args.output_mode not in (None, "sequence"):
        # --no-mp4 means sequence output; combined with an explicit
        # video/exr mode the explicit mode used to win silently and
        # the user got movies they explicitly asked not to make.
        ap.error(f"--no-mp4 conflicts with --output-mode "
                 f"{args.output_mode}: --no-mp4 is sequence output; "
                 "drop one of the two flags")
    if not math.isfinite(args.export_fps) \
            or not 0 <= args.export_fps <= 240:
        ap.error("--export-fps must be a number in [0, 240] "
                 f"(0 = source fps), got {args.export_fps!r}")
    if not math.isfinite(args.temporal_deflicker) \
            or not 0 <= args.temporal_deflicker <= 0.9:
        ap.error("--temporal-deflicker must be a number in "
                 "[0, 0.9] (0 = off), got "
                 f"{args.temporal_deflicker!r}")
    # --alpha-source wins; an explicitly conflicting legacy
    # --alpha-backend is refused instead of silently ignored.
    if args.alpha_source and args.alpha_backend and (
            (args.alpha_source == "model"
             and args.alpha_backend == "chroma")
            or (args.alpha_source == "chroma"
                and args.alpha_backend == "birefnet")):
        ap.error(f"--alpha-source {args.alpha_source} conflicts "
                 f"with --alpha-backend {args.alpha_backend} -- "
                 "drop one of the two flags")
    passes = [p.strip() for p in args.passes.split(",") if p.strip()] or None
    profile = args.profile
    if profile == "lite" and passes:
        gpu_only = [p for p in passes if p in (
            "basecolor", "roughness", "metallic", "specular")]
        if gpu_only:
            # Desktop/AE parity: auto-switch with a note
            # instead of a hard pipeline error.
            print(f"[amvfx] profile switched lite -> gpu: "
                  f"{', '.join(gpu_only)} need the gpu "
                  "profile", file=sys.stderr, flush=True)
            profile = "gpu"
    try:
        manifest = run(args.input, args.out, profile=profile, passes=passes,
                       alpha_quality=args.alpha_quality or None,
                       device=args.device,
                       speed_profile=args.speed_profile,
                       alpha_size=args.alpha_size,
                       depth_size=args.depth_size,
                       depth_polarity=args.depth_polarity,
                       encode_preset=args.encode_preset,
                       marigold_steps=args.marigold_steps,
                       normal_format=args.normal_format,
                       normal_backend=args.normal_backend,
                       alpha_backend=args.alpha_backend or "birefnet",
                       alpha_source=args.alpha_source or "auto",
                       key_color=args.key_color,
                       key_similarity=args.key_similarity,
                       key_smoothness=args.key_smoothness,
                       max_frames=args.max_frames, max_width=args.max_width,
                       start_frame=args.start_frame, end_frame=args.end_frame,
                       output_mode=args.output_mode or (
                           "sequence" if args.no_mp4 else None),
                       exr_companion=args.exr and not args.no_exr,
                       image_format=args.image_format,
                       video_container=args.video_container,
                       video_codec=args.video_codec,
                       video_crf=args.video_crf,
                       export_fps=args.export_fps,
                       keep_blinks=args.keep_blinks,
                       settings_in_output_name=
                       args.settings_in_output_name,
                       temporal_deflicker=args.temporal_deflicker,
                       onnx_provider=args.onnx_provider,
                       onnx_fp16=args.onnx_fp16,
                       collision_policy=args.collision,
                       resume=not args.no_resume,
                       # Progress goes to stderr: stdout carries the
                       # manifest JSON alone, so `amvfx ... | jq`
                       # parses instead of choking on [amvfx] lines.
                       progress=lambda m, *_: print(
                           f"[amvfx] {m}", file=sys.stderr,
                           flush=True))
    except ValueError as exc:
        ap.error(str(exc))
    except Exception as exc:
        # MemoryError/ImportError used to dump a raw traceback
        # into the AE panel (John, Quality generate: "unable to
        # allocate 1.000 MB" + traceback popups). Plain cause +
        # fix + log path is the contract; full traceback goes
        # to the log file, never the panel as primary UX.
        from .errors import report_error
        info = report_error(exc, "generate")
        print(f"error: {info['message']}", file=sys.stderr)
        return 1
    print(json.dumps(manifest, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
