"""AMVFX for DaVinci Resolve.

Copy this file into Resolve's Scripts/Utility folder
(Workspace > Scripts > Utility), then run it from Workspace > Scripts.
It asks for an AMVFX job folder and imports every pass (source, relit,
alpha, depth, normal, basecolor, roughness, specular, metallic, ao)
into a media-pool bin named after the job, ready for Fusion node work
or timeline stacking.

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
import json
import os
import re
import sys

# Version stamp: this file is copied into Resolve's Scripts folder,
# so a stale copy must be identifiable from its own output. Kept in
# lockstep with the repo VERSION by tests.
__version__ = "0.208.0"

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
    numbers = [n for n, _ in frames]
    missing = [n for n in range(numbers[0], numbers[-1] + 1)
               if n not in set(numbers)]
    if missing:
        shown = ", ".join(str(n) for n in missing[:6])
        problems.append(
            f"{folder}: {len(missing)} frame(s) missing from the "
            f"sequence ({shown}{'...' if len(missing) > 6 else ''}) "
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

    if not relight:
        # No relight record: a relit left by an older version.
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


def main(job_dir=None):
    if not job_dir:
        job_dir = os.environ.get("AMVFX_JOB_DIR", "")
    if not job_dir and len(sys.argv) > 1:
        job_dir = sys.argv[1]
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
    bin_name = "AMVFX_" + os.path.basename(job_dir)
    try:
        import DaVinciResolveScript as dvr
        resolve = dvr.scriptapp("Resolve")
    except Exception:
        resolve = None
    if resolve is None:
        print(f"AMVFX Resolve v{__version__} (dry-run, Resolve API "
              f"not available) would import into bin '{bin_name}':")
        for name, path, kind, frames in items:
            detail = f"{kind}, {frames} frames" if frames else kind
            print(f"  {name} ({detail}): {path}")
        if plan.get("fps"):
            print(f"  sequence/EXR clips would be set to "
                  f"{plan['fps']:g} fps (manifest rate)")
        return 0
    project = resolve.GetProjectManager().GetCurrentProject()
    if project is None:
        print("AMVFX Resolve: no project is open in Resolve — "
              "open/create one, then run again.")
        return 1
    pool = project.GetMediaPool()
    root = pool.GetRootFolder()
    folder = None
    for existing in pool.GetSubFolderList(root) or []:
        if existing.GetName() == bin_name:
            folder = existing
            break
    if folder is None:
        folder = pool.AddSubFolder(root, bin_name)
    if folder is None:
        print(f"AMVFX Resolve: could not create/find bin {bin_name}")
        return 1
    pool.SetCurrentFolder(folder)
    # Re-running (e.g. after relighting) must not duplicate every
    # pass already in the reused bin: skip items whose file is
    # already there. Sequence clips report their first frame (or a
    # pattern path) as File Path, so compare normalised full paths
    # and directory+stem.
    def _clip_keys(path):
        norm = os.path.normpath(str(path)).lower()
        stem, _ext = os.path.splitext(norm)
        return {norm, stem}
    existing_keys = set()
    try:
        for clip in folder.GetClipList() or []:
            try:
                fp = clip.GetClipProperty("File Path")
            except Exception:
                fp = None
            if fp:
                existing_keys |= _clip_keys(fp)
    except Exception:
        existing_keys = set()
    todo = [it for it in items
            if not (_clip_keys(it[1]) & existing_keys)]
    skipped = [it for it in items if it not in todo]
    clips = pool.ImportMedia([path for _n, path, _k, _f in todo]) \
        if todo else []
    imported = len(clips or [])
    # Image sequences/EXR carry no fps metadata: set the job's
    # effective rate (manifest/export fps) so passes do not land at
    # Resolve's default and drift against the relit movie/timeline.
    # Movies carry their own rate and are left alone. A refused set
    # is named, never silently assumed.
    fps = plan.get("fps")
    if fps and clips:
        for (name, _p, kind, _f), clip in zip(todo, clips):
            if kind in ("sequence", "exr"):
                try:
                    ok = clip.SetClipProperty("FPS", f"{fps:g}")
                except Exception:
                    ok = False
                if not ok:
                    print(f"AMVFX Resolve: WARNING: could not set "
                          f"{name} to {fps:g} fps — set it in Clip "
                          "Attributes > Video Frame Rate.")
    done = imported + len(skipped)
    print(f"AMVFX Resolve v{__version__}: imported "
          f"{done}/{len(items)} passes "
          f"into bin {bin_name}: "
          + ", ".join(name for name, _p, _k, _f in items)
          + (f" ({len(skipped)} already in bin, skipped: "
             + ", ".join(n for n, _p, _k, _f in skipped) + ")"
             if skipped else ""))
    if imported != len(todo):
        print("AMVFX Resolve: WARNING: Resolve accepted fewer clips "
              "than planned — check the Media Pool for which passes "
              "are missing (unsupported codec/container?).")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
