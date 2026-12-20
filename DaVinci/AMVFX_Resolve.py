"""AMVFX for DaVinci Resolve.

Copy this file into Resolve's Scripts/Utility folder
(Workspace > Scripts > Utility), then run it from Workspace > Scripts.
It asks for an AMVFX job folder and imports every pass (source, relit,
alpha, depth, normal, basecolor, roughness, specular, metallic, ao)
into a media-pool bin named AMVFX_<job folder>_<path hash> (the hash
keeps same-named jobs from different parents in separate bins), ready
for Fusion node work or timeline stacking. By default that is all
it does — bin import only, so running it never rearranges a
project. Opt in to the timeline stack (research #20) with
``--timeline`` (or AMVFX_RESOLVE_TIMELINE=1, or
main(job, build_timeline=True)) and it also creates a new timeline
AMVFX_<job folder>_passes with every imported pass clip stacked on
its own video track, all aligned at the timeline start, source on
the top track (guides below, canonical pass order). The stack is
always a NEW timeline — an existing timeline is never edited, and
a name clash gets a _2/_3 suffix. Declared passes that are
missing/broken are named and make the run exit nonzero (dry-run
included), even when the remaining passes import fine.

Generate's Output Module writes ONE exclusive primary output — a
PNG/JPEG/TIFF image sequence per pass, a per-pass movie
(MP4/MOV/MKV/WebM), or multi-layer EXR (plus an optional EXR
companion) — and Anime Relight writes relit the same way. This script
is manifest-driven like the AE panels and the Blender add-on: it reads
manifest.json / relight_settings.json for the declared format and
exact movie files, and falls back to filesystem detection for legacy
or corrupt-manifest jobs. Stale frames of another format left in a
pass folder never split or substitute for the declared sequence.

Resolve scripting API: uses the standard `DaVinciResolveScript`
module when run inside Resolve; outside Resolve it prints the plan
(dry-run) so the import list can be checked anywhere.
"""
import hashlib
import json
import os
import re
import sys

# Version stamp: this file is copied into Resolve's Scripts folder,
# so a stale copy must be identifiable from its own output. Kept in
# lockstep with the repo VERSION by tests.
__version__ = "0.240.1"

PASSES = ["source", "relit", "alpha", "depth", "normal", "basecolor",
          "roughness", "specular", "metallic", "ao"]

# Duplicated from the engine (this script ships standalone, no amvfx
# import inside Resolve); tests pin these tables to amvfx.io_utils.
IMAGE_FORMATS = {"png": ".png", "jpeg": ".jpg", "tiff": ".tif"}
_FORMAT_ALIASES = {"jpg": "jpeg", "tif": "tiff"}
VIDEO_CONTAINERS = ("mp4", "mov", "mkv", "webm")

_FRAME_RE = re.compile(r"^frame_(\d+)(\.[^.]+)$", re.IGNORECASE)


def _read_json(path):
    try:
        with open(path) as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _safe_name(name):
    return (isinstance(name, str) and name not in ("", ".", "..")
            and "/" not in name and "\\" not in name
            and "\x00" not in name)


def _sequence(job_dir, folder, ext):
    """(first_path, count, problems) for frame_*<ext> in a folder.

    Natural frame order (frame_10000 after frame_9999). A zero-byte
    first frame or gaps in the numbering are reported, because
    Resolve imports a sequence from its first frame and assumes the
    rest are contiguous — silently importing from frame_0001 would
    shift the pass against every other pass.
    """
    path = os.path.join(job_dir, folder)
    try:
        names = os.listdir(path)
    except OSError:
        return None, 0, []
    frames = []
    for name in names:
        m = _FRAME_RE.match(name)
        if m and m.group(2).lower() == ext:
            frames.append((int(m.group(1)), name))
    if not frames:
        return None, 0, []
    frames.sort()
    problems = []
    first = os.path.join(path, frames[0][1])
    try:
        if os.path.getsize(first) == 0:
            problems.append(
                f"{folder}: first frame {frames[0][1]} is empty "
                "(corrupt/truncated) — sequence not imported")
            return None, len(frames), problems
    except OSError:
        return None, 0, problems
    empty = []
    for _n, name in frames[1:]:
        try:
            if os.path.getsize(os.path.join(path, name)) == 0:
                empty.append(name)
        except OSError:
            empty.append(name)
    if empty:
        problems.append(
            f"{folder}: {len(empty)} frame(s) empty/unreadable "
            f"({', '.join(empty[:6])}"
            f"{'...' if len(empty) > 6 else ''}) "
            "— Resolve will show them blank/offline")
    # Bounded gap math: a sparse sequence (frame_0000 next to
    # frame_100000000) must not materialise range(first, last).
    # Count arithmetically; name at most 6 missing numbers, walked
    # from the gaps between successive present frames only.
    numbers = sorted({n for n, _ in frames})
    missing_count = (numbers[-1] - numbers[0] + 1) - len(numbers)
    if missing_count > 0:
        shown = []
        for prev, cur in zip(numbers, numbers[1:]):
            for n in range(prev + 1,
                           min(cur, prev + 1 + (6 - len(shown)))):
                shown.append(n)
            if len(shown) >= 6:
                break
        problems.append(
            f"{folder}: {missing_count} frame(s) missing from the "
            f"sequence ({', '.join(str(n) for n in shown)}"
            f"{'...' if missing_count > len(shown) else ''}) "
            "— Resolve will stop/shift at the gap")
    return first, len(frames), problems


def _any_sequence(job_dir, folder):
    """Filesystem fallback: the format with the most frames wins."""
    best = (None, 0, [])
    for ext in IMAGE_FORMATS.values():
        got = _sequence(job_dir, folder, ext)
        # A usable sequence always beats a broken one; among broken
        # ones keep the longest so its problem is the one reported.
        if (bool(got[0]), got[1]) > (bool(best[0]), best[1]):
            best = got
    return best


def _movie(job_dir, name, containers=VIDEO_CONTAINERS):
    for container in containers:
        path = os.path.join(job_dir, f"{name}.{container}")
        try:
            if os.path.isfile(path) and os.path.getsize(path) > 0:
                return path
        except OSError:
            continue
    return None


def _manifest_fps(manifest, relight=None):
    """Effective playback fps, mirroring amvfx.pipeline.manifest_fps
    (exports.fps -> request.export_fps -> fps; finite, >0, capped
    240), with the relight record's fps as a last resort. None when
    nothing usable is recorded — never invent a rate."""
    exports = manifest.get("exports")
    exports = exports if isinstance(exports, dict) else {}
    request = manifest.get("request")
    request = request if isinstance(request, dict) else {}
    candidates = [exports.get("fps"), request.get("export_fps"),
                  manifest.get("fps")]
    if isinstance(relight, dict):
        candidates.append(relight.get("fps"))
    for cand in candidates:
        if isinstance(cand, bool):
            continue
        if isinstance(cand, int):
            if cand > 0:
                return float(min(cand, 240))
        elif isinstance(cand, float) and cand == cand \
                and cand not in (float("inf"), float("-inf")) \
                and cand > 0:
            return min(cand, 240.0)
    return None


def job_import_plan(job_dir):
    """{'items': [(name, path, kind, frames)], 'problems': [str]}.

    kind is 'sequence', 'video' or 'exr'; frames is the sequence
    length (None for a movie). Manifest-declared passes that are
    missing/empty on disk land in problems by name instead of being
    silently dropped or replaced by stale files of another format.
    """
    job_dir = os.path.normpath(str(job_dir))
    manifest = _read_json(os.path.join(job_dir, "manifest.json")) or {}
    exports = manifest.get("exports")
    exports = exports if isinstance(exports, dict) else {}
    mode = exports.get("output_mode")
    declared = [p for p in (manifest.get("passes") or [])
                if _safe_name(p)]
    relight = _read_json(os.path.join(job_dir,
                                      "relight_settings.json")) or {}

    items, problems = [], []

    def add(name, path, kind, frames=None):
        if path and all(path != p for _n, p, _k, _f in items):
            items.append((name, path, kind, frames))

    def add_sequence(name, folder, ext):
        first, count, probs = _sequence(job_dir, folder, ext)
        problems.extend(probs)
        if first:
            add(name, first, "sequence", count)
        return bool(first)

    # --- relit: its own record declares the format; a stale relit
    # of another format/container must not be imported instead.
    relit_mode = relight.get("output_mode")
    if isinstance(relit_mode, str):
        relit_mode = relit_mode.lower()
    if relit_mode == "sequence":
        fmt = _FORMAT_ALIASES.get(relight.get("image_format"),
                                  relight.get("image_format"))
        ext = IMAGE_FORMATS.get(fmt, ".png")
        if not add_sequence("relit", "relit", ext):
            problems.append(
                f"relit: relight_settings.json declares a {fmt or 'png'}"
                " sequence but no usable frames are on disk")
    elif relit_mode == "video":
        container = relight.get("video_container")
        path = _movie(job_dir, "relit",
                      (container,) if container in VIDEO_CONTAINERS
                      else VIDEO_CONTAINERS)
        if path:
            add("relit", path, "video")
        else:
            problems.append(
                "relit: relight_settings.json declares a "
                f"{container or 'video'} movie but relit."
                f"{container or '*'} is missing/empty")

    # --- generated passes, in canonical order (+ any extra declared).
    order = [p for p in PASSES if p != "relit"]
    order += [p for p in declared if p not in order and p != "relit"]
    if mode == "sequence":
        fmt = _FORMAT_ALIASES.get(exports.get("image_format"),
                                  exports.get("image_format"))
        ext = IMAGE_FORMATS.get(fmt, ".png")
        for name in order:
            if declared and name not in declared:
                continue
            if not add_sequence(name, name, ext) and name in declared:
                problems.append(
                    f"{name}: manifest declares a {fmt or 'png'} "
                    "sequence but no usable frames are on disk")
    elif mode == "video":
        listed = {}
        for entry in exports.get("video_files") or []:
            # Exact files only, basename inside the job folder —
            # a manifest must never point the import outside it.
            if not _safe_name(entry):
                if entry:
                    problems.append(
                        f"manifest video_files entry {entry!r} is not "
                        "a plain file name — skipped")
                continue
            stem, dot, container = entry.rpartition(".")
            if dot and container.lower() in VIDEO_CONTAINERS and stem:
                listed[stem] = entry
        container = exports.get("video_container")
        for name in order:
            if declared and name not in declared:
                continue
            path = None
            if name in listed:
                cand = os.path.join(job_dir, listed[name])
                try:
                    if os.path.isfile(cand) and os.path.getsize(cand) > 0:
                        path = cand
                except OSError:
                    path = None
            elif not listed:
                path = _movie(
                    job_dir, name,
                    (container,) if container in VIDEO_CONTAINERS
                    else VIDEO_CONTAINERS)
            if path:
                add(name, path, "video")
            elif name in declared:
                problems.append(
                    f"{name}: manifest declares a per-pass movie but "
                    f"{listed.get(name, name + '.' + str(container or '*'))}"
                    " is missing/empty")
    elif mode != "exr":
        # Legacy / corrupt-manifest job: detect what is really there.
        for name in order:
            first, count, probs = _any_sequence(job_dir, name)
            if first:
                problems.extend(probs)
                add(name, first, "sequence", count)
            else:
                path = _movie(job_dir, name)
                if path:
                    add(name, path, "video")
                elif probs:
                    problems.extend(probs)

    # --- multi-layer EXR: primary output or declared companion; for
    # legacy jobs, an exr/ folder that is really there.
    if mode == "exr" or exports.get("multilayer_exr") or mode is None:
        first, count, probs = _sequence(job_dir, "exr", ".exr")
        if first:
            problems.extend(probs)
            add("exr", first, "exr", count)
        elif mode == "exr":
            problems.extend(probs)
            problems.append(
                "exr: manifest declares multi-layer EXR as the "
                "primary output but exr/frame_*.exr is missing/empty")

    if relit_mode not in ("sequence", "video"):
        # No relight record, or a partial/invalid one ({"fps":24},
        # a bogus mode from another engine version): a non-empty
        # record without a valid output_mode used to suppress
        # this fallback and the relit vanished silently. Treat
        # it as legacy and scan what is really on disk.
        first, count, probs = _any_sequence(job_dir, "relit")
        if first:
            problems.extend(probs)
            items.insert(1 if items and items[0][0] == "source" else 0,
                         ("relit", first, "sequence", count))
        else:
            path = _movie(job_dir, "relit")
            if path:
                items.insert(
                    1 if items and items[0][0] == "source" else 0,
                    ("relit", path, "video", None))
            elif probs:
                problems.extend(probs)

    # Canonical pass order regardless of discovery order.
    rank = {name: i for i, name in enumerate(PASSES)}
    items.sort(key=lambda it: rank.get(it[0], len(PASSES)))
    return {"items": items, "problems": problems,
            "fps": _manifest_fps(manifest, relight)}


def job_sequences(job_dir):
    """Return [(pass_name, first_frame_or_movie_path)] for passes present."""
    return [(name, path)
            for name, path, _kind, _frames
            in job_import_plan(job_dir)["items"]]


_SEQ_TOKEN_RE = re.compile(r"^(.*?)(\d+|\[[^\]]*\]|%\d*d|#+)$")


def _clip_keys(path):
    """Case-sensitive identity keys for a clip/item path.

    The full normalised path, plus — for image sequences — a
    pattern-stem key so frame_0000.png, frame_[0000-0099].png,
    frame_%04d.png and frame_####.png (the forms Resolve reports
    as a sequence clip's File Path) all identify the same clip.
    The extension stays in the key, so a stale .jpg sequence never
    dedupes the declared .png one, and nothing is lowercased:
    /Jobs/Alpha and /jobs/alpha are different paths and must not
    merge. Plain movies key on their exact path only (source.mov
    never dedupes source.mp4)."""
    norm = os.path.normpath(str(path))
    keys = {norm}
    folder, base = os.path.split(norm)
    stem, ext = os.path.splitext(base)
    m = _SEQ_TOKEN_RE.match(stem)
    if m and (not m.group(2).isdigit() or _FRAME_RE.match(base)):
        keys.add(os.path.join(folder, m.group(1) + ext))
    return keys


def bin_name(job_dir):
    """Media-pool bin for a job: AMVFX_<folder>_<path hash>.

    The bare basename merged same-named jobs from different
    parents (~/a/job and ~/b/job landed in one bin, and dedupe
    then skipped the second job's passes as 'already there').
    The 8-hex-digit hash of the absolute job path keeps re-runs
    of the same job in the same bin and different jobs apart."""
    full = os.path.abspath(os.path.normpath(str(job_dir)))
    base = os.path.basename(full) or "job"
    digest = hashlib.sha1(
        full.encode("utf-8", "surrogateescape")).hexdigest()[:8]
    return f"AMVFX_{base}_{digest}"


def timeline_stack_plan(job_dir, import_plan=None):
    """Dry-run plan for the opt-in timeline stack (pure).

    {'timeline_name', 'fps', 'duration_frames', 'tracks',
    'problems'} where tracks are bottom-to-top:
    [{'track': 1-based index, 'name', 'path', 'kind', 'frames',
    'record_frame': 0}] — every clip aligned at the timeline
    start (record_frame is an offset; the builder adds the new
    timeline's start frame), canonical pass order with the source
    on the TOP track and guides below it, exactly as the AE pass
    comp stacks. frames is the sequence length (None for a movie,
    whose whole clip is appended); duration_frames is the longest
    known sequence, or None when only movies are stacked.
    Problems are the import plan's, carried through unchanged.
    """
    plan = import_plan if import_plan is not None \
        else job_import_plan(job_dir)
    base = os.path.basename(
        os.path.abspath(os.path.normpath(str(job_dir)))) or "job"
    tracks = []
    for index, (name, path, kind, frames) in enumerate(
            reversed(plan["items"])):
        tracks.append({"track": index + 1, "name": name,
                       "path": path, "kind": kind,
                       "frames": frames, "record_frame": 0})
    known = [t["frames"] for t in tracks if t["frames"]]
    return {"timeline_name": f"AMVFX_{base}_passes",
            "fps": plan.get("fps"),
            "duration_frames": max(known) if known else None,
            "tracks": tracks,
            "problems": list(plan.get("problems") or [])}


def _unique_timeline_name(existing, base):
    """base, or base_2/base_3... — never an existing timeline."""
    taken = set(existing or ())
    if base not in taken:
        return base
    suffix = 2
    while f"{base}_{suffix}" in taken:
        suffix += 1
    return f"{base}_{suffix}"


def build_timeline_stack(project, pool, clips_by_name, stack):
    """Create the planned timeline and stack the imported clips.

    clips_by_name maps pass name -> media-pool clip. A planned
    pass with no clip is named in 'missing' and its track is left
    empty (the source stays on top; nothing shifts down to fill
    the gap). Whole clips are appended (no start/end frame, so no
    off-by-one truncation) at recordFrame = timeline start +
    planned offset, mediaType 1 (video only — a source movie's
    audio never lands on an audio track). Returns
    {'timeline', 'name', 'appended', 'missing', 'problems',
    'notes'}; timeline is None when nothing could be created.
    """
    tracks = [t for t in stack["tracks"]
              if t["name"] in clips_by_name]
    missing = [t["name"] for t in stack["tracks"]
               if t["name"] not in clips_by_name]
    result = {"timeline": None, "name": stack["timeline_name"],
              "appended": 0, "missing": missing,
              "problems": [], "notes": []}
    if not tracks:
        result["problems"].append(
            "timeline stack: no imported clips to stack")
        return result
    existing = []
    try:
        for index in range(1, int(project.GetTimelineCount()) + 1):
            timeline = project.GetTimelineByIndex(index)
            if timeline is not None:
                existing.append(timeline.GetName())
    except Exception:
        existing = []
    name = _unique_timeline_name(existing, stack["timeline_name"])
    result["name"] = name
    try:
        timeline = pool.CreateEmptyTimeline(name)
    except Exception as exc:
        timeline = None
        result["problems"].append(
            f"timeline stack: CreateEmptyTimeline({name!r}) "
            f"raised {type(exc).__name__}: {exc}")
    if timeline is None:
        if not result["problems"]:
            result["problems"].append(
                f"timeline stack: Resolve would not create "
                f"timeline {name!r}")
        return result
    result["timeline"] = timeline
    try:
        project.SetCurrentTimeline(timeline)
    except Exception:
        result["notes"].append(
            "could not make the new timeline current")
    fps = stack.get("fps")
    if fps:
        # Best-effort on the NEW timeline only (project settings
        # are never touched); a refusal is named, not hidden.
        try:
            ok = timeline.SetSetting("timelineFrameRate",
                                     f"{fps:g}")
        except Exception:
            ok = False
        if not ok:
            result["notes"].append(
                f"could not set the timeline frame rate to "
                f"{fps:g} fps — check Timeline Settings")
    needed = max(t["track"] for t in tracks)
    try:
        count = int(timeline.GetTrackCount("video"))
    except Exception:
        count = 1
    while count < needed:
        try:
            added = timeline.AddTrack("video")
        except Exception:
            added = False
        if not added:
            result["problems"].append(
                f"timeline stack: could not add video tracks "
                f"({count} of {needed} needed)")
            break
        count += 1
    for track in tracks:
        try:
            timeline.SetTrackName("video", track["track"],
                                  f"AMVFX {track['name']}")
        except Exception:
            pass  # track names are labels, not load-bearing
    try:
        start_frame = int(timeline.GetStartFrame())
    except Exception:
        start_frame = 0
    clip_infos = [{
        "mediaPoolItem": clips_by_name[track["name"]],
        "recordFrame": start_frame + track["record_frame"],
        "trackIndex": track["track"],
        "mediaType": 1,
    } for track in tracks]
    try:
        appended = pool.AppendToTimeline(clip_infos)
    except Exception as exc:
        appended = None
        result["problems"].append(
            f"timeline stack: AppendToTimeline raised "
            f"{type(exc).__name__}: {exc}")
    result["appended"] = len(appended or [])
    if result["appended"] != len(clip_infos):
        result["problems"].append(
            f"timeline stack: Resolve appended "
            f"{result['appended']} of {len(clip_infos)} pass "
            "clips — check the new timeline for which are missing")
    return result


def _parse_args(argv, env=None):
    """(job_dir, build_timeline, unknown_flags) from CLI + env.

    --timeline/--stack-timeline/--timeline-stack opt in to the
    timeline stack, --no-timeline opts back out (flags apply in
    order); AMVFX_RESOLVE_TIMELINE=1/true/yes/on is the env
    default. The first non-flag argument is the job folder.
    """
    env = os.environ if env is None else env
    build_timeline = str(
        env.get("AMVFX_RESOLVE_TIMELINE", "")).strip().lower() \
        in ("1", "true", "yes", "on")
    job_dir, unknown = "", []
    for arg in argv:
        if arg in ("--timeline", "--stack-timeline",
                   "--timeline-stack"):
            build_timeline = True
        elif arg == "--no-timeline":
            build_timeline = False
        elif arg.startswith("--"):
            unknown.append(arg)
        elif not job_dir:
            job_dir = arg
    return job_dir, build_timeline, unknown


def _pick_job_dir():
    """Folder dialog for Workspace > Scripts launches, where neither
    AMVFX_JOB_DIR nor argv is set. '' on cancel/unavailable."""
    try:
        import tkinter
        from tkinter import filedialog
        root = tkinter.Tk()
        root.withdraw()
        try:
            root.attributes("-topmost", True)
        except Exception:
            pass
        try:
            return filedialog.askdirectory(
                title="Pick an AMVFX job folder") or ""
        finally:
            root.destroy()
    except Exception:
        return ""


def main(job_dir=None, build_timeline=False):
    """Import a job's passes into its bin; optionally stack them.

    build_timeline (default False — bin import only, unchanged)
    also creates the timeline stack. From the command line:
    AMVFX_Resolve.py [--timeline] <job folder>, or
    AMVFX_RESOLVE_TIMELINE=1 in the environment.
    """
    if not job_dir:
        cli_job, cli_timeline, unknown = _parse_args(sys.argv[1:])
        if unknown:
            print(f"AMVFX Resolve: unknown option(s): "
                  f"{', '.join(unknown)} — usage: "
                  "AMVFX_Resolve.py [--timeline] <job folder>")
            return 1
        build_timeline = build_timeline or cli_timeline
        job_dir = os.environ.get("AMVFX_JOB_DIR", "") or cli_job
    if not job_dir:
        job_dir = _pick_job_dir()
    if not job_dir:
        print("AMVFX Resolve: no job folder picked — run again and "
              "choose one, set AMVFX_JOB_DIR, or pass a job folder.")
        return 1
    job_dir = os.path.normpath(str(job_dir))
    if not os.path.isdir(job_dir):
        print(f"AMVFX Resolve: job folder not found: {job_dir}")
        return 1
    plan = job_import_plan(job_dir)
    items, problems = plan["items"], plan["problems"]
    for problem in problems:
        print(f"AMVFX Resolve: WARNING: {problem}")
    if not items:
        print(f"AMVFX Resolve: no importable passes in {job_dir} "
              "(looked for PNG/JPEG/TIFF sequences, MP4/MOV/MKV/WebM "
              "per-pass movies and exr/frame_*.exr)")
        return 1
    bin_label = bin_name(job_dir)
    try:
        import DaVinciResolveScript as dvr
        resolve = dvr.scriptapp("Resolve")
    except Exception:
        resolve = None
    if resolve is None:
        print(f"AMVFX Resolve v{__version__} (dry-run, Resolve API "
              f"not available) would import into bin '{bin_label}':")
        for name, path, kind, frames in items:
            detail = f"{kind}, {frames} frames" if frames else kind
            print(f"  {name} ({detail}): {path}")
        if plan.get("fps"):
            print(f"  sequence/EXR clips would be set to "
                  f"{plan['fps']:g} fps (manifest rate)")
        if build_timeline:
            stack = timeline_stack_plan(job_dir, plan)
            print(f"  timeline stack: would create timeline "
                  f"'{stack['timeline_name']}'"
                  + (f" at {stack['fps']:g} fps"
                     if stack["fps"] else "")
                  + " with passes stacked aligned at the start, "
                    "source on top:")
            for track in reversed(stack["tracks"]):
                detail = (f"{track['kind']}, {track['frames']} "
                          "frames" if track["frames"]
                          else track["kind"])
                print(f"    V{track['track']}: {track['name']} "
                      f"({detail})")
        if problems:
            # A dry-run over a job with declared passes missing/
            # broken is not a success a caller may chain on.
            print(f"AMVFX Resolve: dry-run found {len(problems)} "
                  "problem(s) above — declared passes are missing "
                  "or broken; exiting nonzero.")
            return 1
        return 0
    project = resolve.GetProjectManager().GetCurrentProject()
    if project is None:
        print("AMVFX Resolve: no project is open in Resolve — "
              "open/create one, then run again.")
        return 1
    pool = project.GetMediaPool()
    root = pool.GetRootFolder()
    folder = None
    for existing in root.GetSubFolderList() or []:
        if existing.GetName() == bin_label:
            folder = existing
            break
    if folder is None:
        folder = pool.AddSubFolder(root, bin_label)
    if folder is None:
        print(f"AMVFX Resolve: could not create/find bin {bin_label}")
        return 1
    pool.SetCurrentFolder(folder)
    # Re-running (e.g. after relighting) must not duplicate every
    # pass already in the reused bin: skip items whose file is
    # already there. Sequence clips report their first frame (or a
    # pattern path) as File Path, so identity is _clip_keys —
    # case-sensitive, pattern-stem aware, extension kept.
    existing_clips = []
    existing_keys = set()
    try:
        for clip in folder.GetClipList() or []:
            try:
                fp = clip.GetClipProperty("File Path")
            except Exception:
                fp = None
            if fp:
                existing_clips.append(clip)
                existing_keys |= _clip_keys(fp)
    except Exception:
        existing_clips, existing_keys = [], set()
    todo = [it for it in items
            if not (_clip_keys(it[1]) & existing_keys)]
    skipped = [it for it in items if it not in todo]
    clips = pool.ImportMedia([path for _n, path, _k, _f in todo]) \
        if todo else []
    imported = len(clips or [])

    def _match(clip_list, wanted):
        """([(item, clip)], [unmatched file paths]) by clip path.

        ImportMedia does not promise to return clips in request
        order, so pairing by position (zip) set fps on whichever
        clip happened to land in a sequence's slot — a movie could
        get the sequence rate while the sequence kept Resolve's
        default. Pair by the returned clip's own File Path."""
        by_key = {}
        for item in wanted:
            for key in _clip_keys(item[1]):
                by_key.setdefault(key, item)
        pairs, unmatched = [], []
        for clip in clip_list or []:
            try:
                fp = clip.GetClipProperty("File Path")
            except Exception:
                fp = None
            item = None
            if fp:
                for key in _clip_keys(fp):
                    if key in by_key:
                        item = by_key[key]
                        break
            if item is None:
                unmatched.append(fp or "<no file path reported>")
            else:
                pairs.append((item, clip))
        return pairs, unmatched

    # Image sequences/EXR carry no fps metadata: set the job's
    # effective rate (manifest/export fps) so passes do not land at
    # Resolve's default and drift against the relit movie/timeline.
    # Movies carry their own rate and are left alone. Already-in-bin
    # clips are re-set too, so a re-run repairs a rate an earlier
    # run failed to apply instead of deduping past it. A refused
    # set or an unmatchable clip is named and fails the run, never
    # silently assumed or guessed by position.
    pairs, unmatched = _match(clips, todo)
    skipped_pairs, _ignored = _match(existing_clips, skipped)
    clips_by_name = {}
    for (name, _p, _k, _f), clip in pairs + skipped_pairs:
        clips_by_name.setdefault(name, clip)
    fps = plan.get("fps")
    fps_failures = []
    if fps:
        for fp in unmatched:
            fps_failures.append(fp)
            print(f"AMVFX Resolve: WARNING: Resolve returned a clip "
                  f"whose file path ({fp}) matches no planned pass "
                  f"— its fps was not set by guessing.")
        matched = set()
        for (name, _p, kind, _f), clip in pairs + skipped_pairs:
            matched.add(name)
            if kind in ("sequence", "exr"):
                try:
                    ok = clip.SetClipProperty("FPS", f"{fps:g}")
                except Exception:
                    ok = False
                if not ok:
                    fps_failures.append(name)
                    print(f"AMVFX Resolve: WARNING: could not set "
                          f"{name} to {fps:g} fps — set it in Clip "
                          "Attributes > Video Frame Rate.")
        if imported == len(todo):
            for name, _p, kind, _f in todo + skipped:
                if kind in ("sequence", "exr") \
                        and name not in matched:
                    fps_failures.append(name)
                    print(f"AMVFX Resolve: WARNING: no returned "
                          f"clip matched {name}, so its fps was "
                          f"not set to {fps:g} — set it in Clip "
                          "Attributes > Video Frame Rate.")
    done = imported + len(skipped)
    print(f"AMVFX Resolve v{__version__}: imported "
          f"{done}/{len(items)} passes "
          f"into bin {bin_label}: "
          + ", ".join(name for name, _p, _k, _f in items)
          + (f" ({len(skipped)} already in bin, skipped: "
             + ", ".join(n for n, _p, _k, _f in skipped) + ")"
             if skipped else ""))
    timeline_problems = []
    if build_timeline:
        stack = timeline_stack_plan(job_dir, plan)
        built = build_timeline_stack(project, pool, clips_by_name,
                                     stack)
        for note in built["notes"]:
            print(f"AMVFX Resolve: WARNING: {note}")
        for problem in built["problems"]:
            print(f"AMVFX Resolve: WARNING: {problem}")
        timeline_problems = built["problems"]
        if built["missing"]:
            timeline_problems = timeline_problems + [
                f"timeline stack: no imported clip for "
                f"{', '.join(built['missing'])} — those tracks "
                "were left empty"]
            print(f"AMVFX Resolve: WARNING: "
                  f"{timeline_problems[-1]}")
        if built["timeline"] is not None:
            order = ", ".join(
                f"V{t['track']} {t['name']}"
                for t in reversed(stack["tracks"])
                if t["name"] in clips_by_name)
            print(f"AMVFX Resolve: timeline '{built['name']}' "
                  f"stacked {built['appended']} pass clip(s) "
                  f"aligned at the start, source on top: {order}")
    if imported != len(todo):
        print("AMVFX Resolve: WARNING: Resolve accepted fewer clips "
              "than planned — check the Media Pool for which passes "
              "are missing (unsupported codec/container?).")
        return 1
    if problems or fps_failures or timeline_problems:
        # What could be imported was imported, but declared passes
        # are missing/broken or a rate was not applied: that is not
        # a success a caller (or a chained script) may rely on.
        print(f"AMVFX Resolve: WARNING: import incomplete — "
              f"{len(problems)} problem(s), "
              f"{len(fps_failures)} fps failure(s) and "
              f"{len(timeline_problems)} timeline problem(s) "
              "above; exiting nonzero.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
