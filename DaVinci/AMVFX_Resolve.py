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
its own video track, all aligned at the timeline start (a
work-area relit render starts at its frame_range.start offset
instead, v0.284.0), source on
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

Timeline parity (v0.255.0, WIP): ``--timeline-json PATH`` (or
``--library ID`` for a saved timeline in ~/.amvfx/timelines)
builds the amvfx-timeline as a new Resolve timeline -- one track
per layer, recordFrame + start/end source frames preserving
splits/trims/duplicates, CompositeMode + Opacity via
SetProperty, guides/disabled on disabled tracks, scene-cut
markers. ``--fusion`` also builds a Fusion comp (Loaders per
pass, Merge chain with ApplyMode/Blend, one undo group under
Lock) on the topmost enabled item; ``--fusion`` with just a job
folder synthesises the timeline from the job's passes. Honesty:
Workspace > Scripts works in free Resolve, but driving Resolve
from an external Python process needs Resolve Studio with
external scripting set to Local. Not yet run in a real Resolve.

Resolve scripting API: uses the standard `DaVinciResolveScript`
module when run inside Resolve; outside Resolve it prints the plan
(dry-run) so the import list can be checked anywhere.
"""
# WORK order parity (Phase 5): Generate (bin import) -> Relight -> Stage -> Color Correction -> Timeline (passes/timeline stacks) -> Export (--export-pieces); names stay AMVFX_<job>_passes / AMVFX <layer>.

import hashlib
import json
import os
import re
import sys

# Version stamp: this file is copied into Resolve's Scripts folder,
# so a stale copy must be identifiable from its own output. Kept in
# lockstep with the repo VERSION by tests.
__version__ = "0.317.2"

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


def _relit_start_frame(relight, problems=None):
    """Work-area start frame from relight_settings.json (v0.284.0).

    A work-area relight render keeps original frame numbers
    (sequence) or is trimmed (video), so it must land at
    frame_range.start on the timeline, not at 0. Returns that
    start when frame_range is a dict whose start is a real int
    >= 0 (bool rejected) and whose end, when present, is an int
    >= start. Absent frame_range = whole-job render = 0.
    Present-but-invalid = 0 plus a named problem, never a crash
    and never a guessed offset."""
    if not isinstance(relight, dict) or "frame_range" not in relight:
        return 0
    fr = relight.get("frame_range")
    if fr is None:
        # Whole-job records always carry "frame_range": null
        # (relight.py); that is the normal case, not invalid.
        return 0
    start = fr.get("start") if isinstance(fr, dict) else None
    end = fr.get("end") if isinstance(fr, dict) else None
    valid = (isinstance(start, int) and not isinstance(start, bool)
             and start >= 0
             and (end is None or (isinstance(end, int)
                                  and not isinstance(end, bool)
                                  and end >= start)))
    if valid:
        return start
    if problems is not None:
        problems.append(
            f"relit: relight_settings.json frame_range {fr!r} is "
            "invalid -- work-area offset ignored, relit aligned "
            "at the timeline start")
    return 0


def job_import_plan(job_dir):
    """{'items': [(name, path, kind, frames)], 'problems': [str],
    'fps', 'relit_start_frame'}.

    kind is 'sequence', 'video' or 'exr'; frames is the sequence
    length (None for a movie). Manifest-declared passes that are
    missing/empty on disk land in problems by name instead of being
    silently dropped or replaced by stale files of another format.
    relit_start_frame is the validated work-area offset for the
    relit track (frame_range.start, 0 for a whole-job render or
    when no relit was imported); item tuples keep their shape.
    """
    job_dir = os.path.normpath(str(job_dir))
    manifest = _read_json(os.path.join(job_dir, "manifest.json")) or {}
    if manifest.get("kind") == "amvfx-export-pieces":
        # An export folder is not a job: legacy pass-folder
        # detection would spuriously import a piece folder
        # named like a pass and ignore the rest.
        return {"items": [], "fps": None,
                "relit_start_frame": 0,
                "problems": [
                    f"{job_dir} is an export-pieces folder, "
                    "not a job; run with --export-pieces "
                    f"{job_dir} instead"]}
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
    relit_start = _relit_start_frame(relight, problems) \
        if any(name == "relit" for name, _p, _k, _f in items) else 0
    return {"items": items, "problems": problems,
            "fps": _manifest_fps(manifest, relight),
            "relit_start_frame": relit_start}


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
    'record_frame'}] — every clip aligned at the timeline
    start (record_frame is an offset; the builder adds the new
    timeline's start frame), except a work-area relit render,
    whose record_frame is the import plan's validated
    relit_start_frame (frame_range.start; a plan without that
    key, or an invalid value, means 0). Canonical pass order
    with the source on the TOP track and guides below it,
    exactly as the AE pass comp stacks. frames is the sequence
    length (None for a movie, whose whole clip is appended);
    duration_frames is the longest record_frame + frames, or
    None when only movies are stacked. Problems are the import
    plan's, carried through unchanged.
    """
    plan = import_plan if import_plan is not None \
        else job_import_plan(job_dir)
    base = os.path.basename(
        os.path.abspath(os.path.normpath(str(job_dir)))) or "job"
    relit_start = plan.get("relit_start_frame")
    if not (isinstance(relit_start, int)
            and not isinstance(relit_start, bool)
            and relit_start >= 0):
        relit_start = 0
    tracks = []
    for index, (name, path, kind, frames) in enumerate(
            reversed(plan["items"])):
        tracks.append({"track": index + 1, "name": name,
                       "path": path, "kind": kind,
                       "frames": frames,
                       "record_frame": relit_start
                       if name == "relit" else 0})
    known = [t["record_frame"] + t["frames"]
             for t in tracks if t["frames"]]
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



# ------------------------------------------------------------------
# Timeline parity (v0.255.0, WIP): amvfx-timeline -> Resolve
# timeline + Fusion comp. Plan functions are pure (dry-run
# anywhere); execution runs only inside Resolve. Honesty notes:
# running this from Workspace > Scripts works in free Resolve;
# driving Resolve from an EXTERNAL Python process requires
# DaVinci Resolve Studio with Preferences > System > General >
# "External scripting using" set to Local -- the free version
# refuses external scriptapp connections, so a dry-run plan
# outside Resolve never proves the build. Not yet run inside a
# real Resolve (WIP).
TIMELINE_BLEND_MODES = ("normal", "multiply", "screen", "overlay",
                        "add", "subtract", "divide", "soft_light",
                        "hard_light", "color_dodge", "color_burn",
                        "linear_dodge", "darken", "lighten",
                        "difference")
# TimelineItem SetProperty("CompositeMode", value): the resolve.*
# COMPOSITE_* constants in documented order (COMPOSITE_NORMAL=0,
# ADD, SUBTRACT, DIFF, MULTIPLY, SCREEN, OVERLAY, HARDLIGHT,
# SOFTLIGHT, DARKEN, LIGHTEN, COLOR_DODGE, COLOR_BURN, EXCLUSION,
# HUE, SATURATE, COLORIZE, LUMA_MASK, DIVIDE, LINEAR_DODGE, ...).
# All 15 AMVFX modes exist natively -- no fallback needed.
COMPOSITE_MODE_MAP = {
    "normal": 0, "add": 1, "subtract": 2, "difference": 3,
    "multiply": 4, "screen": 5, "overlay": 6, "hard_light": 7,
    "soft_light": 8, "darken": 9, "lighten": 10,
    "color_dodge": 11, "color_burn": 12, "divide": 18,
    "linear_dodge": 19,
}
COMPOSITE_MODE_NAMES = {
    "normal": "COMPOSITE_NORMAL", "add": "COMPOSITE_ADD",
    "subtract": "COMPOSITE_SUBTRACT",
    "difference": "COMPOSITE_DIFF",
    "multiply": "COMPOSITE_MULTIPLY",
    "screen": "COMPOSITE_SCREEN",
    "overlay": "COMPOSITE_OVERLAY",
    "hard_light": "COMPOSITE_HARDLIGHT",
    "soft_light": "COMPOSITE_SOFTLIGHT",
    "darken": "COMPOSITE_DARKEN",
    "lighten": "COMPOSITE_LIGHTEN",
    "color_dodge": "COMPOSITE_COLOR_DODGE",
    "color_burn": "COMPOSITE_COLOR_BURN",
    "divide": "COMPOSITE_DIVIDE",
    "linear_dodge": "COMPOSITE_LINEAR_DODGE",
}
# Fusion Merge ApplyMode tokens. Add/Linear Dodge have no Apply
# Mode; Fusion's documented route is Normal with Alpha Gain 0
# (pure addition) -- named approximation. Subtract/Divide tokens
# exist in current Fusion; older versions may fall back to
# Normal, which the WIP note covers.
FUSION_APPLY_MODE_MAP = {
    "normal": "Normal", "multiply": "Multiply",
    "screen": "Screen", "overlay": "Overlay", "add": "Normal",
    "subtract": "Subtract", "divide": "Divide",
    "soft_light": "SoftLight", "hard_light": "HardLight",
    "color_dodge": "ColorDodge", "color_burn": "ColorBurn",
    "linear_dodge": "Normal", "darken": "Darken",
    "lighten": "Lighten", "difference": "Difference",
}
FUSION_BLEND_FALLBACKS = {
    "add": "no Add Apply Mode in Fusion; Normal with Alpha "
           "Gain 0 (pure addition) used",
    "linear_dodge": "no Linear Dodge Apply Mode in Fusion; "
                    "Normal with Alpha Gain 0 (pure addition) "
                    "used",
}
_MOVIE_EXTS = (".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v")
_IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".exr",
               ".bmp", ".webp")


def timeline_library_dir(env=None):
    """~/.amvfx/timelines (AMVFX_USER_DIR respected)."""
    env = os.environ if env is None else env
    base = env.get("AMVFX_USER_DIR") or os.path.join(
        os.path.expanduser("~"), ".amvfx")
    return os.path.join(base, "timelines")


def library_entry_path(entry_id, env=None):
    """Path for a library id, or raise ValueError (no traversal)."""
    if not _safe_name(entry_id) or ".." in str(entry_id):
        raise ValueError(f"bad timeline library id {entry_id!r}")
    name = entry_id if entry_id.lower().endswith(".json") \
        else entry_id + ".json"
    return os.path.join(timeline_library_dir(env), name)


def load_timeline_document(path):
    """amvfx-timeline dict from a file (library entries unwrapped)."""
    data = _read_json(path)
    if data is None:
        raise ValueError(f"{path} is unreadable/corrupt or not "
                         "a JSON object")
    if isinstance(data.get("timeline"), dict) and \
            data.get("kind") != "amvfx-timeline":
        data = data["timeline"]
    if data.get("kind") != "amvfx-timeline":
        raise ValueError(
            f"{path} is not an amvfx-timeline document "
            f"(kind={data.get('kind')!r})")
    return data


def _tl_int(value, default=0):
    if isinstance(value, bool):
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _tl_media(job_dir, layer):
    """Resolve layer media in the job folder (pure).

    {media, path, media_kind, exists, color, notes}; media_kind
    movie|sequence|image|color|none|missing. Sequences resolve
    to their first frame file (Resolve imports the sequence
    from it). Media escaping the job folder is refused."""
    notes = []
    kind = str(layer.get("kind") or "")
    overlay = layer.get("overlay") \
        if isinstance(layer.get("overlay"), dict) else {}
    media = layer.get("media")
    if kind == "overlay":
        source = str(overlay.get("source") or "solid")
        if source in ("solid", "gradient"):
            if source == "gradient":
                notes.append("gradient overlay approximated as "
                             "a solid colour")
            return {"media": media, "path": None,
                    "media_kind": "color", "exists": True,
                    "color": overlay.get("color"), "notes": notes}
        media = media or overlay.get("path")
    if not media:
        if kind == "relight":
            notes.append("relight layer has no rendered media; "
                         "track left empty as a record (render "
                         "the timeline in AMVFX for relit "
                         "frames)")
        elif kind == "light":
            notes.append("light layer: track left empty "
                         "(rig lights are not translated)")
        elif kind in ("effect", "adjustment"):
            notes.append(f"{kind} layer: track left empty "
                         "(effects are not translated; add an "
                         "Adjustment Clip in Resolve)")
        else:
            notes.append(f"{kind or 'layer'} layer has no "
                         "media; track left empty")
        return {"media": None, "path": None,
                "media_kind": "none", "exists": True,
                "color": None, "notes": notes}
    media = str(media)
    root = os.path.realpath(str(job_dir)) if job_dir else ""
    path = media if os.path.isabs(media) else os.path.join(
        str(job_dir or ""), media)
    if root:
        real = os.path.realpath(path)
        if real != root and not real.startswith(root + os.sep):
            notes.append(f"media {media!r} escapes the job "
                         "folder; skipped")
            return {"media": media, "path": path,
                    "media_kind": "missing", "exists": False,
                    "color": None, "notes": notes}
    if os.path.isdir(path):
        try:
            files = sorted(
                (f for f in os.listdir(path)
                 if f.lower().endswith(_IMAGE_EXTS)),
                key=lambda f: [int(t) if t.isdigit() else t
                               for t in re.split(r"(\d+)", f)])
        except OSError:
            files = []
        if not files:
            notes.append(f"media folder {media!r} holds no "
                         "image frames; skipped")
            return {"media": media, "path": path,
                    "media_kind": "missing", "exists": False,
                    "color": None, "notes": notes}
        return {"media": media,
                "path": os.path.join(path, files[0]),
                "media_kind": "sequence", "exists": True,
                "color": None, "notes": notes}
    if os.path.isfile(path):
        ext = os.path.splitext(path)[1].lower()
        return {"media": media, "path": path,
                "media_kind": "movie" if ext in _MOVIE_EXTS
                else "image",
                "exists": True, "color": None, "notes": notes}
    notes.append(f"media {media!r} not found in the job "
                 "folder; skipped")
    return {"media": media, "path": path,
            "media_kind": "missing", "exists": False,
            "color": None, "notes": notes}


def _tl_rows(tl):
    if not isinstance(tl, dict) or \
            tl.get("kind") != "amvfx-timeline":
        raise ValueError("not an amvfx-timeline document")
    job_dir = str(tl.get("job_dir") or "")
    rows, warnings = [], []
    for index, layer in enumerate(tl.get("layers") or []):
        if not isinstance(layer, dict):
            warnings.append(f"layer {index + 1} is not an "
                            "object; skipped")
            continue
        name = str(layer.get("name") or layer.get("id")
                   or f"layer-{index + 1}")
        blend = str(layer.get("blend") or "normal")
        notes = []
        if blend not in COMPOSITE_MODE_MAP:
            notes.append(f"unknown blend mode {blend!r}; "
                         "normal used")
            blend = "normal"
        try:
            opacity = float(layer.get("opacity", 100))
        except (TypeError, ValueError):
            opacity = 100.0
        opacity = max(0.0, min(100.0, opacity))
        if layer.get("keyframes"):
            notes.append("opacity keyframes not translated "
                         "(WIP); static opacity used")
        if layer.get("effects"):
            notes.append("layer effects not translated (WIP): "
                         + ", ".join(
                             str(e.get("type"))
                             for e in layer["effects"]
                             if isinstance(e, dict)))
        start = max(0, _tl_int(layer.get("start_frame"), 0))
        duration = max(1, _tl_int(layer.get("duration_frames"),
                                  1))
        in_frame = max(0, _tl_int(layer.get("in_frame"), 0))
        guide = bool(layer.get("guide"))
        enabled = bool(layer.get("enabled", True))
        media = _tl_media(job_dir, layer)
        notes.extend(media["notes"])
        rows.append({
            "index": index,
            "id": str(layer.get("id") or f"layer-{index + 1}"),
            "name": name, "kind": str(layer.get("kind") or ""),
            "track": index + 1,  # bottom layer = V1
            "track_name": ("AMVFX guide: " if guide
                           else "AMVFX ") + name,
            "record_frame": start,  # offset; + timeline start
            "start_frame": in_frame,
            # AppendToTimeline endFrame is the inclusive last
            # source frame (WIP: verify in real Resolve).
            "end_frame": in_frame + duration - 1,
            "duration_frames": duration,
            "blend": blend,
            "composite_mode": COMPOSITE_MODE_MAP[blend],
            "composite_mode_name": COMPOSITE_MODE_NAMES[blend],
            "opacity": opacity,
            "guide": guide, "enabled": enabled,
            "track_enabled": enabled and not guide,
            "media": media["media"], "path": media["path"],
            "media_kind": media["media_kind"],
            "exists": media["exists"], "color": media["color"],
            "notes": notes,
        })
        warnings.extend(f"{name}: {n}" for n in notes)
    return rows, warnings


def timeline_to_resolve_plan(tl):
    """Pure plan: amvfx-timeline -> Resolve timeline (WIP).

    One video track per layer (V1 = bottom), clips appended
    with recordFrame offset + start/end source frames (splits,
    trims and duplicates survive), CompositeMode + Opacity via
    SetProperty, guide/disabled layers on disabled tracks."""
    rows, warnings = _tl_rows(tl)
    frames = max(1, _tl_int(tl.get("frames"), 1))
    try:
        fps = float(tl.get("fps") or 0) or None
    except (TypeError, ValueError):
        fps = None
    name = str(tl.get("name") or "timeline")
    return {
        "timeline_name": f"AMVFX_{name}",
        "name": name,
        "job_dir": str(tl.get("job_dir") or ""),
        "fps": fps, "frames": frames,
        "width": _tl_int(tl.get("width"), 0),
        "height": _tl_int(tl.get("height"), 0),
        "tracks": rows,
        "scene_cuts": [c for c in (tl.get("scene_cuts") or [])
                       if isinstance(c, int)],
        "warnings": warnings,
        "problems": [f"{r['name']}: media missing"
                     for r in rows if not r["exists"]],
    }


def fusion_comp_plan(tl):
    """Pure plan: amvfx-timeline -> Fusion comp (WIP).

    Loader per media layer, Background per solid/gradient
    overlay, Merge chain in track order (bottom = base,
    ApplyMode + Blend=opacity per layer). Guides/disabled/
    missing/adjustment layers pass through (Loader still
    planned, labelled, unwired). MediaOut at the chain end."""
    rows, warnings = _tl_rows(tl)
    loaders, merges = [], []
    for row in rows:
        notes = list(row["notes"])
        if row["blend"] in FUSION_BLEND_FALLBACKS:
            notes.append(f"{row['blend']}: "
                         f"{FUSION_BLEND_FALLBACKS[row['blend']]}")
        passthrough = row["guide"] or not row["enabled"] \
            or not row["exists"] \
            or row["media_kind"] in ("none", "missing")
        tool = ("Background" if row["media_kind"] == "color"
                else "Loader")
        loaders.append({
            "layer": row["id"], "name": row["name"],
            "tool": tool, "path": row["path"],
            "media_kind": row["media_kind"],
            "color": row["color"],
            "global_in": row["record_frame"],
            "global_out": row["record_frame"]
            + row["duration_frames"] - 1,
            "trim_in": row["start_frame"],
            "trim_out": row["end_frame"],
            "guide": row["guide"], "passthrough": passthrough,
            "label": ("GUIDE: " if row["guide"] else "")
            + row["name"],
            "notes": notes,
        })
        warnings.extend(f"{row['name']}: {n}" for n in notes
                        if n not in row["notes"])
    chain = [r for r in rows
             if not (r["guide"] or not r["enabled"]
                     or not r["exists"]
                     or r["media_kind"] in ("none", "missing"))]
    for pos, row in enumerate(chain):
        merges.append({
            "layer": row["id"], "name": row["name"],
            "merge": "base" if pos == 0 else "merge",
            "apply_mode": FUSION_APPLY_MODE_MAP[row["blend"]],
            "blend_mode": row["blend"],
            "alpha_gain": 0.0 if row["blend"] in
            FUSION_BLEND_FALLBACKS else None,
            "blend": row["opacity"] / 100.0,
        })
    return {
        "name": str(tl.get("name") or "timeline"),
        "job_dir": str(tl.get("job_dir") or ""),
        "loaders": loaders, "merges": merges,
        "chain": [r["id"] for r in chain],
        "output": "MediaOut",
        "warnings": warnings,
    }


def _hex_rgb(value):
    s = str(value or "").strip().lstrip("#")
    if len(s) == 3:
        s = "".join(c * 2 for c in s)
    if len(s) != 6:
        return (1.0, 1.0, 1.0)
    try:
        return tuple(int(s[i:i + 2], 16) / 255.0
                     for i in (0, 2, 4))
    except ValueError:
        return (1.0, 1.0, 1.0)


def build_fusion_comp(comp, plan):
    """Execute a fusion_comp_plan inside Resolve (WIP).

    Loaders/Backgrounds per layer, Merge chain with ApplyMode/
    Blend, MediaOut; the whole build is one undo group under
    comp Lock. Returns {built, merges, problems, notes}."""
    result = {"built": 0, "merges": 0, "problems": [],
              "notes": []}
    tools = {}
    try:
        comp.Lock()
    except Exception:
        pass
    try:
        try:
            comp.StartUndo("AMVFX timeline to Fusion (WIP)")
        except Exception:
            pass
        for loader in plan["loaders"]:
            if loader["media_kind"] in ("none", "missing"):
                # Record/placeholder layer: planned + named,
                # but no empty Loader is created for it.
                result["notes"].append(
                    f"{loader['name']}: no Fusion tool created "
                    f"({loader['media_kind']} layer)")
                continue
            try:
                tool = comp.AddTool(loader["tool"])
            except Exception as exc:
                result["problems"].append(
                    f"{loader['name']}: AddTool"
                    f"({loader['tool']}) raised {exc}")
                continue
            if tool is None:
                result["problems"].append(
                    f"{loader['name']}: Fusion would not add "
                    f"a {loader['tool']}")
                continue
            tools[loader["layer"]] = tool
            result["built"] += 1
            if loader["tool"] == "Loader" and loader["path"]:
                for attr, value in (
                        ("Clip", loader["path"]),
                        ("GlobalIn", loader["global_in"]),
                        ("GlobalOut", loader["global_out"]),
                        ("TrimIn", loader["trim_in"]),
                        ("TrimOut", loader["trim_out"])):
                    try:
                        setattr(tool, attr, value)
                    except Exception:
                        result["notes"].append(
                            f"{loader['name']}: could not set "
                            f"Loader {attr}")
            if loader["tool"] == "Background":
                r, g, b = _hex_rgb(loader["color"])
                for attr, value in (("TopLeftRed", r),
                                    ("TopLeftGreen", g),
                                    ("TopLeftBlue", b),
                                    ("TopLeftAlpha", 1.0)):
                    try:
                        setattr(tool, attr, value)
                    except Exception:
                        pass
        current = None
        for merge in plan["merges"]:
            source = tools.get(merge["layer"])
            if source is None:
                continue
            if current is None:
                if merge.get("merge") == "base" and (
                        merge["blend"] < 0.999
                        or merge["blend_mode"] != "normal"):
                    # Base opacity/blend recorded then
                    # dropped; composite over transparent.
                    try:
                        bg = comp.AddTool("Background")
                    except Exception:
                        bg = None
                    if bg is not None:
                        for attr in ("TopLeftAlpha",):
                            try:
                                setattr(bg, attr, 0.0)
                            except Exception:
                                pass
                        current = bg
                    else:
                        result["notes"].append(
                            f"{merge['name']}: base "
                            "opacity/blend could not be "
                            "applied (no Background tool) -- "
                            "bottom layer is opaque normal")
                        current = source
                        continue
                else:
                    current = source
                    continue
            try:
                node = comp.AddTool("Merge")
            except Exception as exc:
                result["problems"].append(
                    f"{merge['name']}: AddTool(Merge) raised "
                    f"{exc}")
                continue
            if node is None:
                result["problems"].append(
                    f"{merge['name']}: Fusion would not add "
                    "a Merge")
                continue
            try:
                node.Background = current
                node.Foreground = source
            except Exception as exc:
                result["problems"].append(
                    f"{merge['name']}: could not connect Merge "
                    f"({exc})")
                continue
            for attr, value in (
                    ("ApplyMode", merge["apply_mode"]),
                    ("Blend", merge["blend"]),
                    ("AlphaGain", merge["alpha_gain"])):
                if value is None:
                    continue
                try:
                    setattr(node, attr, value)
                except Exception:
                    result["notes"].append(
                        f"{merge['name']}: could not set Merge "
                        f"{attr}={value!r} -- set it by hand")
            result["merges"] += 1
            current = node
        if current is not None:
            try:
                out = comp.AddTool("MediaOut")
                if out is not None:
                    out.Input = current
            except Exception:
                result["notes"].append(
                    "could not add/connect MediaOut -- wire "
                    "the Merge chain end to MediaOut by hand")
    finally:
        try:
            comp.EndUndo(True)
        except Exception:
            pass
        try:
            comp.Unlock()
        except Exception:
            pass
    return result


def build_resolve_timeline(project, pool, plan, clips_by_path):
    """Execute a timeline_to_resolve_plan inside Resolve (WIP).

    NEW timeline only (unique name, never edits existing), one
    track per layer, clips appended with recordFrame/start/end,
    CompositeMode/Opacity SetProperty, guide/disabled tracks
    disabled, scene-cut markers. clips_by_path maps media path
    -> media-pool clip. Returns {timeline, name, appended,
    items, missing, problems, notes}."""
    result = {"timeline": None, "name": plan["timeline_name"],
              "appended": 0, "items": {}, "missing": [],
              "problems": [], "notes": []}
    existing = []
    try:
        for index in range(1, int(project.GetTimelineCount()) + 1):
            timeline = project.GetTimelineByIndex(index)
            if timeline is not None:
                existing.append(timeline.GetName())
    except Exception:
        existing = []
    name = _unique_timeline_name(existing, plan["timeline_name"])
    result["name"] = name
    try:
        timeline = pool.CreateEmptyTimeline(name)
    except Exception as exc:
        timeline = None
        result["problems"].append(
            f"CreateEmptyTimeline({name!r}) raised "
            f"{type(exc).__name__}: {exc}")
    if timeline is None:
        if not result["problems"]:
            result["problems"].append(
                f"Resolve would not create timeline {name!r}")
        return result
    result["timeline"] = timeline
    try:
        project.SetCurrentTimeline(timeline)
    except Exception:
        result["notes"].append("could not make the new "
                               "timeline current")
    # Resolution: parsed into the plan but never applied, so
    # a vertical job landed in the project-default timeline
    # with fit-scaling/bars (Blender already sets it).
    if plan.get("width") and plan.get("height"):
        for key, value in (
                ("timelineResolutionWidth", plan["width"]),
                ("timelineResolutionHeight", plan["height"])):
            try:
                ok = timeline.SetSetting(key, str(int(value)))
            except Exception:
                ok = False
            if not ok:
                result["notes"].append(
                    f"could not set {key} to {value} -- set "
                    f"the timeline resolution to "
                    f"{plan['width']}x{plan['height']} in "
                    "Timeline Settings")
    if plan.get("fps"):
        try:
            ok = timeline.SetSetting(
                "timelineFrameRate", f"{plan['fps']:g}")
        except Exception:
            ok = False
        if not ok:
            result["notes"].append(
                f"could not set timeline frame rate to "
                f"{plan['fps']:g} fps -- check Timeline "
                "Settings")
    needed = max([r["track"] for r in plan["tracks"]] or [1])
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
                f"could not add video tracks ({count} of "
                f"{needed} needed)")
            break
        count += 1
    for row in plan["tracks"]:
        try:
            timeline.SetTrackName("video", row["track"],
                                  row["track_name"])
        except Exception:
            pass
        if not row["track_enabled"]:
            try:
                timeline.SetTrackEnable("video", row["track"],
                                        False)
            except Exception:
                result["notes"].append(
                    f"{row['name']}: could not disable its "
                    "track -- disable it by hand (guide/"
                    "disabled layer)")
    try:
        start_frame = int(timeline.GetStartFrame())
    except Exception:
        start_frame = 0
    clip_infos, info_rows = [], []
    for row in plan["tracks"]:
        clip = clips_by_path.get(row["path"]) if row["path"] \
            else None
        if clip is None:
            if row["media_kind"] == "color":
                # Solid/gradient overlays have no timeline
                # clip; they used to vanish silently. Name
                # them: Fusion (--fusion) builds a
                # Background, the timeline cannot.
                result["notes"].append(
                    f"{row['name']}: solid/gradient overlay "
                    "not placed on the timeline (Resolve "
                    "timeline import has no solid clip) -- "
                    "use --fusion for the Background node, "
                    "or add a Solid Color generator on "
                    f"track {row['track']} by hand")
                result["missing"].append(row["name"])
            elif row["media_kind"] != "none":
                result["missing"].append(row["name"])
            continue
        clip_infos.append({
            "mediaPoolItem": clip,
            "startFrame": row["start_frame"],
            "endFrame": row["end_frame"],
            "recordFrame": start_frame + row["record_frame"],
            "trackIndex": row["track"],
            "mediaType": 1,
        })
        info_rows.append(row)
    appended = []
    if clip_infos:
        try:
            appended = pool.AppendToTimeline(clip_infos) or []
        except Exception as exc:
            result["problems"].append(
                f"AppendToTimeline raised "
                f"{type(exc).__name__}: {exc}")
    result["appended"] = len(appended)
    if len(appended) != len(clip_infos):
        result["problems"].append(
            f"Resolve appended {len(appended)} of "
            f"{len(clip_infos)} layer clips -- check the new "
            "timeline for which are missing")
    for row, item in zip(info_rows, appended):
        result["items"][row["id"]] = item
        for prop, value in (
                ("CompositeMode", row["composite_mode"]),
                ("Opacity", row["opacity"])):
            try:
                ok = item.SetProperty(prop, value)
            except Exception:
                ok = False
            if not ok:
                result["notes"].append(
                    f"{row['name']}: could not set {prop}="
                    f"{value} -- set it in the Inspector")
        if row["guide"] or not row["enabled"]:
            try:
                item.SetClipEnabled(False)
            except Exception:
                pass
    for cut in plan["scene_cuts"]:
        try:
            timeline.AddMarker(cut, "Blue", "AMVFX scene cut",
                               "", 1)
        except Exception:
            result["notes"].append(
                f"could not add scene-cut marker at frame "
                f"{cut}")
            break
    return result


def _synth_timeline_from_job(job_dir):
    """amvfx-timeline dict from a job's passes (for --fusion
    without a timeline JSON): guides below, source on top."""
    plan = job_import_plan(job_dir)
    relit_start = plan.get("relit_start_frame") or 0
    known = [(relit_start if n == "relit" else 0) + f
             for n, _p, _k, f in plan["items"] if f]
    frames = max(known) if known else 1
    layers = []
    for name, path, kind, count in reversed(plan["items"]):
        rel = os.path.relpath(path, job_dir)
        media = os.path.dirname(rel) if kind in ("sequence",
                                                 "exr") else rel
        layers.append({
            "id": f"pass-{name}", "name": name, "kind": "pass",
            "media": media, "pass": name,
            # Work-area relit starts at frame_range.start; its
            # source in-point stays 0 (clip frames, not the
            # original file numbers).
            "start_frame": relit_start if name == "relit" else 0,
            "in_frame": 0,
            "duration_frames": count or max(
                1, frames - (relit_start if name == "relit"
                             else 0)),
            "enabled": True, "guide": name != "source",
            "blend": "normal", "opacity": 100,
            "effects": [], "keyframes": []})
    return {"kind": "amvfx-timeline", "schema": 1,
            "name": os.path.basename(
                os.path.abspath(job_dir)) or "job",
            "job_dir": os.path.abspath(job_dir),
            "fps": plan.get("fps") or 24.0, "frames": frames,
            "width": 0, "height": 0, "scene_cuts": [],
            "layers": layers, "warnings": [],
            "missing": []}, plan["problems"]


def _print_timeline_plan(plan, fusion_plan=None):
    print(f"  timeline (WIP): would create timeline "
          f"'{plan['timeline_name']}'"
          + (f" at {plan['fps']:g} fps" if plan["fps"] else "")
          + f", {plan['frames']} frames, one track per layer "
            "(guides/disabled on disabled tracks):")
    for row in reversed(plan["tracks"]):
        print(f"    V{row['track']}: {row['name']} "
              f"({row['media_kind']}, record "
              f"{row['record_frame']}, source "
              f"{row['start_frame']}-{row['end_frame']}, "
              f"{row['blend']}/{row['composite_mode_name']}, "
              f"opacity {row['opacity']:g}"
              + (", guide" if row["guide"] else "")
              + (", disabled" if not row["enabled"] else "")
              + ")")
    for warning in plan["warnings"]:
        print(f"AMVFX Resolve: WARNING: {warning}")
    if fusion_plan is not None:
        print("  Fusion comp (WIP): Loaders per pass + Merge "
              "chain in track order:")
        for loader in fusion_plan["loaders"]:
            print(f"    {loader['tool']}: {loader['label']} "
                  f"({loader['media_kind']}"
                  + (", passthrough" if loader["passthrough"]
                     else "") + ")")
        for merge in fusion_plan["merges"]:
            print(f"    Merge: {merge['name']} "
                  f"ApplyMode={merge['apply_mode']} "
                  f"Blend={merge['blend']:g}"
                  + (f" AlphaGain={merge['alpha_gain']:g}"
                     if merge["alpha_gain"] is not None
                     else ""))
        for warning in fusion_plan["warnings"]:
            if warning not in plan["warnings"]:
                print(f"AMVFX Resolve: WARNING: {warning}")


_EXPORT_CHAIN_KINDS = ("source", "pass", "relight", "overlay",
                       "light", "stage")
_EXPORT_CHAIN_GROUPS = ("layers", "overlays", "relit", "stage")


def pieces_to_timeline(export_dir):
    """amvfx-timeline document from an export-pieces folder.

    Standalone copy of amvfx.host_layout.pieces_to_timeline
    (this script ships without the engine; tests pin parity):
    chain pieces enabled bottom->top with blend/opacity,
    composite/graded/pass/clean-plate guides below, timing =
    layer window intersected with the export range with
    in_frame offset into the piece media (piece frame 1 =
    frame_range.start). Raises ValueError for a non-pieces
    folder."""
    export_dir = str(export_dir)
    manifest = _read_json(os.path.join(export_dir,
                                       "manifest.json"))
    if not isinstance(manifest, dict) or \
            manifest.get("kind") != "amvfx-export-pieces":
        raise ValueError(
            f"{export_dir} is not an AMVFX export-pieces "
            "folder; run Export layers from the desktop "
            "Workspace first")
    pieces = [pc for pc in manifest.get("pieces") or []
              if isinstance(pc, dict) and pc.get("path")]
    if not pieces:
        raise ValueError(
            f"{export_dir}/manifest.json lists no pieces")
    chain = [pc for pc in pieces
             if pc.get("kind") in _EXPORT_CHAIN_KINDS
             and pc.get("group") in _EXPORT_CHAIN_GROUPS]
    if not chain:
        chain = [next((pc for pc in pieces
                       if pc.get("kind") == "composite"),
                      pieces[0])]
    chain_ids = set(id(pc) for pc in chain)
    rng = manifest.get("frame_range") or {}
    frame_start = _tl_int(rng.get("start"), 0)
    frame_end = rng.get("end")
    if not isinstance(frame_end, int):
        count = max([_tl_int(pc.get("frames"), 0)
                     for pc in pieces] or [1])
        frame_end = frame_start + max(count, 1) - 1
    frame_end = max(frame_end, frame_start)
    warnings = list(manifest.get("warnings") or [])
    for skipped in manifest.get("skipped") or []:
        if isinstance(skipped, dict):
            warnings.append(
                f"skipped {skipped.get('piece')}: "
                f"{skipped.get('reason')}")
    audio = manifest.get("audio") or {}
    if audio.get("note"):
        warnings.append(str(audio["note"]))
    root = os.path.realpath(export_dir)
    layers, used = [], set()
    ordered = [pc for pc in pieces
               if id(pc) not in chain_ids] + chain
    for pc in ordered:
        pid = str(pc.get("id") or "piece")
        lid, n = pid, 2
        while lid in used:
            lid = f"{pid}-{n}"
            n += 1
        used.add(lid)
        cand = os.path.realpath(os.path.join(
            root, str(pc["path"])))
        if cand != root and not cand.startswith(root + os.sep):
            warnings.append(
                f"{pid}: piece path {pc['path']!r} escapes "
                "the export folder; skipped")
            continue
        media = str(pc["path"]).replace("\\", "/")
        if media.endswith("/frame_%04d.png"):
            media = media[: -len("/frame_%04d.png")]
        in_chain = id(pc) in chain_ids
        win_start, win_end = frame_start, frame_end + 1
        duration = _tl_int(pc.get("duration_frames"), 0)
        if pc.get("group") in ("layers", "overlays", "relit") \
                and duration > 0:
            start = _tl_int(pc.get("start_frame"), 0)
            win_start = max(frame_start, start)
            win_end = min(frame_end + 1, start + duration)
        if win_end <= win_start:
            win_start, win_end = frame_start, frame_end + 1
            in_chain = False
            warnings.append(
                f"{pid}: layer window lies outside the "
                "export range; guide layer")
        blend = str(pc.get("blend") or "normal")
        if blend not in COMPOSITE_MODE_MAP:
            warnings.append(
                f"{pid}: unknown blend {blend!r}; normal")
            blend = "normal"
        try:
            opacity = max(0.0, min(
                100.0, float(pc.get("opacity", 100))))
        except (TypeError, ValueError):
            opacity = 100.0
        for note in pc.get("notes") or []:
            warnings.append(f"{pid}: {note}")
        layers.append({
            "id": lid, "name": str(pc.get("name") or pid),
            "kind": "source" if in_chain else "pass",
            "media": media, "pass": None,
            "start_frame": win_start,
            "in_frame": win_start - frame_start,
            "duration_frames": win_end - win_start,
            "enabled": in_chain, "guide": not in_chain,
            "blend": blend, "opacity": opacity,
            "effects": [], "relight_settings": None,
            "keyframes": [], "transition_in": None})
    if not layers:
        raise ValueError(
            f"no usable pieces in {export_dir} (every piece "
            "path escaped the export folder)")
    first = pieces[0]
    return {
        "kind": "amvfx-timeline", "schema": 1,
        "name": str(manifest.get("timeline")
                    or os.path.basename(
                        os.path.abspath(export_dir))
                    or "export pieces"),
        "job_dir": os.path.abspath(export_dir),
        "fps": float(manifest.get("fps") or 24.0),
        "frames": frame_end + 1,
        "width": _tl_int(manifest.get("width")
                         or first.get("width"), 0),
        "height": _tl_int(manifest.get("height")
                          or first.get("height"), 0),
        "scene_cuts": [], "markers": [], "layers": layers,
        "lights": [],
        "ambient": {"color": "#8899bb", "intensity": 0.0},
        "relight_settings": None,
        "warnings": warnings, "missing": []}


def _main_timeline(tl, fusion=False):
    """Build (or dry-run) a timeline document in Resolve."""
    plan = timeline_to_resolve_plan(tl)
    fplan = fusion_comp_plan(tl) if fusion else None
    job_dir = plan["job_dir"]
    try:
        import DaVinciResolveScript as dvr
        resolve = dvr.scriptapp("Resolve")
    except Exception:
        resolve = None
    if resolve is None:
        print(f"AMVFX Resolve v{__version__} (dry-run, Resolve "
              "API not available) -- timeline plan only; "
              "nothing was built. External scripting needs "
              "Resolve Studio with external scripting set to "
              "Local; inside Resolve use Workspace > Scripts.")
        _print_timeline_plan(plan, fplan)
        if plan["problems"]:
            print(f"AMVFX Resolve: dry-run found "
                  f"{len(plan['problems'])} problem(s) -- "
                  "layer media missing; exiting nonzero.")
            return 1
        return 0
    project = resolve.GetProjectManager().GetCurrentProject()
    if project is None:
        print("AMVFX Resolve: no project is open in Resolve -- "
              "open/create one, then run again.")
        return 1
    pool = project.GetMediaPool()
    root = pool.GetRootFolder()
    bin_label = bin_name(job_dir) if job_dir else \
        f"AMVFX_{plan['name']}"
    folder = None
    for existing in root.GetSubFolderList() or []:
        if existing.GetName() == bin_label:
            folder = existing
            break
    if folder is None:
        folder = pool.AddSubFolder(root, bin_label)
    if folder is None:
        print(f"AMVFX Resolve: could not create/find bin "
              f"{bin_label}")
        return 1
    pool.SetCurrentFolder(folder)
    # Import each distinct media path once (duplicates/splits of
    # one layer share the pool clip).
    paths = []
    for row in plan["tracks"]:
        if row["path"] and row["exists"] \
                and row["path"] not in paths:
            paths.append(row["path"])
    existing_clips, existing_keys = [], set()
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
    todo = [p for p in paths
            if not (_clip_keys(p) & existing_keys)]
    imported = pool.ImportMedia(todo) if todo else []
    clips_by_path = {}
    for clip in list(imported or []) + existing_clips:
        try:
            fp = clip.GetClipProperty("File Path")
        except Exception:
            fp = None
        if not fp:
            continue
        keys = _clip_keys(fp)
        for path in paths:
            if path not in clips_by_path \
                    and _clip_keys(path) & keys:
                clips_by_path[path] = clip
    if plan.get("fps"):
        for row in plan["tracks"]:
            if row["media_kind"] == "sequence" \
                    and row["path"] in clips_by_path:
                try:
                    clips_by_path[row["path"]].SetClipProperty(
                        "FPS", f"{plan['fps']:g}")
                except Exception:
                    pass
    built = build_resolve_timeline(project, pool, plan,
                                   clips_by_path)
    for note in built["notes"]:
        print(f"AMVFX Resolve: WARNING: {note}")
    for problem in built["problems"]:
        print(f"AMVFX Resolve: WARNING: {problem}")
    if built["missing"]:
        print(f"AMVFX Resolve: WARNING: no imported clip for "
              f"{', '.join(built['missing'])} -- those tracks "
              "were left empty")
    if built["timeline"] is not None:
        print(f"AMVFX Resolve: timeline '{built['name']}' "
              f"(WIP) built with {built['appended']} layer "
              "clip(s), guides on disabled tracks.")
    problems = list(plan["problems"]) + built["problems"] \
        + built["missing"]
    if fusion and built["timeline"] is not None:
        # Attach the Fusion comp to the topmost appended item;
        # its MediaOut replaces that clip's image with the
        # Merge chain (the standard Resolve compositing route).
        top = None
        for row in reversed(plan["tracks"]):
            if row["id"] in built["items"] \
                    and row["track_enabled"]:
                top = (row, built["items"][row["id"]])
                break
        if top is None:
            print("AMVFX Resolve: WARNING: no enabled timeline "
                  "item to attach the Fusion comp to")
            problems.append("fusion comp not attached")
        else:
            row, item = top
            comp = None
            try:
                comp = item.AddFusionComp()
            except Exception:
                comp = None
            if comp is None:
                try:
                    comp = item.GetFusionCompByIndex(1)
                except Exception:
                    comp = None
            if comp is None:
                print("AMVFX Resolve: WARNING: could not add a "
                      f"Fusion comp to {row['name']!r}")
                problems.append("fusion comp not created")
            else:
                fused = build_fusion_comp(comp, fplan)
                for note in fused["notes"]:
                    print(f"AMVFX Resolve: WARNING: {note}")
                for problem in fused["problems"]:
                    print(f"AMVFX Resolve: WARNING: {problem}")
                problems += fused["problems"]
                print(f"AMVFX Resolve: Fusion comp (WIP) on "
                      f"{row['name']!r}: {fused['built']} "
                      f"Loader(s), {fused['merges']} Merge(s).")
    return 1 if problems else 0

def _parse_args(argv, env=None):
    """(job_dir, build_timeline, unknown_flags) from CLI + env.

    Back-compat wrapper over _parse_args_v2 (the v0.255.0
    --timeline-json/--fusion/--library flags live there)."""
    parsed = _parse_args_v2(argv, env)
    return (parsed["job_dir"], parsed["build_timeline"],
            parsed["unknown"])


def _parse_args_v2(argv, env=None):
    """CLI + env -> dict(job_dir, build_timeline, timeline_json,
    fusion, library, unknown).

    --timeline/--stack-timeline/--timeline-stack opt in to the
    pass stack, --no-timeline opts back out (flags apply in
    order); AMVFX_RESOLVE_TIMELINE=1/true/yes/on is the env
    default. --timeline-json PATH and --library ID select an
    amvfx-timeline document to build (v0.255.0, WIP); --fusion
    adds the Fusion comp. The first non-flag argument is the
    job folder."""
    env = os.environ if env is None else env
    build_timeline = str(
        env.get("AMVFX_RESOLVE_TIMELINE", "")).strip().lower() \
        in ("1", "true", "yes", "on")
    job_dir, unknown = "", []
    timeline_json, library, fusion = "", "", False
    export_pieces = ""
    args = list(argv)
    i = 0
    while i < len(args):
        arg = args[i]
        if arg in ("--timeline", "--stack-timeline",
                   "--timeline-stack"):
            build_timeline = True
        elif arg == "--no-timeline":
            build_timeline = False
        elif arg == "--fusion":
            fusion = True
        elif arg in ("--timeline-json", "--library",
                     "--export-pieces"):
            if i + 1 >= len(args):
                unknown.append(arg + " (missing value)")
            elif arg == "--timeline-json":
                timeline_json = args[i + 1]
                i += 1
            elif arg == "--export-pieces":
                export_pieces = args[i + 1]
                i += 1
            else:
                library = args[i + 1]
                i += 1
        elif arg.startswith("--timeline-json="):
            timeline_json = arg.split("=", 1)[1]
        elif arg.startswith("--library="):
            library = arg.split("=", 1)[1]
        elif arg.startswith("--export-pieces="):
            export_pieces = arg.split("=", 1)[1]
        elif arg.startswith("--"):
            unknown.append(arg)
        elif not job_dir:
            job_dir = arg
        i += 1
    return {"job_dir": job_dir, "build_timeline": build_timeline,
            "timeline_json": timeline_json, "fusion": fusion,
            "library": library, "export_pieces": export_pieces,
            "unknown": unknown}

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


def main(job_dir=None, build_timeline=False, timeline_json="",
         fusion=False, library="", export_pieces=""):
    """Import a job's passes into its bin; optionally stack them.

    build_timeline (default False — bin import only, unchanged)
    also creates the timeline stack. From the command line:
    AMVFX_Resolve.py [--timeline] <job folder>, or
    AMVFX_RESOLVE_TIMELINE=1 in the environment.

    Timeline parity (v0.255.0, WIP): timeline_json=PATH or
    library=ID builds that amvfx-timeline document as a new
    Resolve timeline (fusion=True adds the Fusion comp);
    fusion=True with only a job folder synthesises the
    timeline from the job's passes. CLI: --timeline-json PATH
    [--fusion], --library ID [--fusion], --fusion <job folder>.
    """
    if not job_dir and not timeline_json and not library \
            and not fusion and not export_pieces:
        parsed = _parse_args_v2(sys.argv[1:])
        if parsed["unknown"]:
            print(f"AMVFX Resolve: unknown option(s): "
                  f"{', '.join(parsed['unknown'])} — usage: "
                  "AMVFX_Resolve.py [--timeline] <job folder> | "
                  "--timeline-json PATH [--fusion] | "
                  "--library ID [--fusion] | "
                  "--export-pieces DIR [--fusion] | "
                  "--fusion <job folder>")
            return 1
        build_timeline = build_timeline \
            or parsed["build_timeline"]
        timeline_json = parsed["timeline_json"]
        library = parsed["library"]
        export_pieces = parsed["export_pieces"]
        fusion = parsed["fusion"]
        job_dir = os.environ.get("AMVFX_JOB_DIR", "") \
            or parsed["job_dir"]
    if export_pieces:
        try:
            tl = pieces_to_timeline(export_pieces)
        except ValueError as exc:
            print(f"AMVFX Resolve: {exc}")
            return 1
        return _main_timeline(tl, fusion=fusion)
    if timeline_json or library:
        try:
            path = timeline_json or library_entry_path(library)
            tl = load_timeline_document(path)
        except ValueError as exc:
            print(f"AMVFX Resolve: {exc}")
            return 1
        if job_dir:
            tl = dict(tl, job_dir=os.path.abspath(
                os.path.normpath(str(job_dir))))
        return _main_timeline(tl, fusion=fusion)
    if fusion and job_dir:
        job_dir = os.path.normpath(str(job_dir))
        if not os.path.isdir(job_dir):
            print(f"AMVFX Resolve: job folder not found: "
                  f"{job_dir}")
            return 1
        tl, problems = _synth_timeline_from_job(job_dir)
        for problem in problems:
            print(f"AMVFX Resolve: WARNING: {problem}")
        if not tl["layers"]:
            print(f"AMVFX Resolve: no importable passes in "
                  f"{job_dir} for a Fusion comp")
            return 1
        code = _main_timeline(tl, fusion=True)
        return 1 if problems else code
    if fusion and not job_dir:
        picked = os.environ.get("AMVFX_JOB_DIR", "") \
            or _pick_job_dir()
        if not picked:
            print("AMVFX Resolve: no job folder picked for "
                  "--fusion.")
            return 1
        return main(picked, fusion=True)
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
