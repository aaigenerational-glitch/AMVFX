"""Job history: remember recent generation jobs and list them under the
generator, so a user can see what they ran, with which profile and
passes, and where the output went.

Stored as JSON at ~/.amvfx/history.json (user home, so app updates never
wipe it). Pure stdlib, no model dependency. History must never break a
generation job: every write is best-effort and swallows OSError.
"""
import json
import os
import threading
import uuid
from datetime import datetime

# Desktop generate runs on worker threads and Gradio may record in the
# same process; without a lock two records read the same file, write
# the same "<path>.tmp" and one job (or the whole file) is lost.
_LOCK = threading.Lock()

MAX_ENTRIES = 20
HISTORY_DIRNAME = ".amvfx"
HISTORY_FILENAME = "history.json"


def default_history_path():
    return os.path.join(os.path.expanduser("~"),
                        HISTORY_DIRNAME, HISTORY_FILENAME)


def load_history(path=None):
    """Return the recorded jobs, newest first; [] when none or unreadable."""
    path = path or default_history_path()
    try:
        with open(path, "r") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return []
    if not isinstance(data, list):
        return []
    entries = [e for e in data if isinstance(e, dict)]
    entries.reverse()
    # Bound the reply even for a hand-edited/legacy file with far
    # more than MAX_ENTRIES rows: newest first, capped.
    return entries[:MAX_ENTRIES]


_SEQ_EXTS = (".png", ".jpg", ".jpeg", ".tif", ".tiff")
_VIDEO_EXTS = (".mp4", ".mov", ".mkv", ".webm")


def _nonempty_file(path):
    try:
        return os.path.isfile(path) and os.path.getsize(path) > 0
    except OSError:
        return False


def _pass_present(folder, name, exr_present):
    """Is pass `name`'s data on disk in any output mode? Sequence
    folder with a non-empty frame, per-pass movie, or the multi-layer
    EXR set (layers cannot be verified with stdlib alone, so an EXR
    set counts as carrying the pass -- Relight names a missing layer
    on load). A crafted manifest pass name must never stat outside
    the job folder, and zero-byte frames/movies are corrupt slots,
    not data."""
    if not name or name != os.path.basename(name) or name in (".", ".."):
        return False
    seq = os.path.join(folder, name)
    try:
        if os.path.isdir(seq) and any(
                f.lower().endswith(_SEQ_EXTS)
                and _nonempty_file(os.path.join(seq, f))
                for f in os.listdir(seq)):
            return True
    except OSError:
        pass
    if any(_nonempty_file(os.path.join(folder, name + ext))
           for ext in _VIDEO_EXTS):
        return True
    return exr_present


def _clean_scene_cuts(value):
    """[int frame indices] from a manifest/history value, else []."""
    if not isinstance(value, (list, tuple)):
        return []
    return [int(c) for c in value
            if isinstance(c, int) and not isinstance(c, bool)
            and c >= 0]


def annotate_history(entries):
    """Copy entries with on-disk truth: does the output folder still
    hold a usable job? Existence of manifest.json alone used to read
    "available", so a corrupt/truncated manifest or a job whose pass
    files were deleted offered Open in Relight / Stage & Looks and
    then failed confusingly, and a job missing some passes opened
    with no warning. Now: manifest must parse and list passes, the
    source pass must be on disk for the job to open at all, and
    missing listed passes are named (status "partial" still opens --
    Relight degrades gracefully, Stage warns alpha is opaque)."""
    out = []
    for e in entries or []:
        if not isinstance(e, dict):
            continue
        row = dict(e)
        folder = row.get("output")
        folder = folder if isinstance(folder, str) else ""
        row["output_exists"] = bool(folder) and os.path.isdir(folder)
        row["manifest_exists"] = bool(folder) and os.path.isfile(
            os.path.join(folder, "manifest.json"))
        row["manifest_valid"] = False
        row["source_present"] = False
        row["missing_passes"] = []
        row["scene_cuts"] = _clean_scene_cuts(row.get("scene_cuts"))
        # Contact-sheet path is only trusted once verified on
        # disk below; a recorded path to a deleted sheet must not
        # render a broken monitor image in Recent jobs.
        row["contact_sheet"] = ""
        if not row["output_exists"]:
            row["status"] = "folder_missing"
        elif not row["manifest_exists"]:
            row["status"] = "manifest_missing"
        else:
            try:
                with open(os.path.join(folder, "manifest.json")) as f:
                    manifest = json.load(f)
            except (OSError, ValueError):
                manifest = None
            passes = (manifest.get("passes")
                      if isinstance(manifest, dict) else None)
            if (not isinstance(passes, list) or not passes
                    or not all(isinstance(p, str) and p for p in passes)):
                row["status"] = "manifest_corrupt"
            else:
                row["manifest_valid"] = True
                exr_dir = os.path.join(folder, "exr")
                try:
                    exr_present = os.path.isdir(exr_dir) and any(
                        f.lower().endswith(".exr")
                        and _nonempty_file(os.path.join(exr_dir, f))
                        for f in os.listdir(exr_dir))
                except OSError:
                    exr_present = False
                if not isinstance(row.get("hold_report"), dict):
                    hr = manifest.get("hold_report")
                    row["hold_report"] = hr if isinstance(
                        hr, dict) else None
                if not row.get("depth_convention"):
                    row["depth_convention"] = str(
                        manifest.get("depth_convention") or "")
                if not row["scene_cuts"]:
                    row["scene_cuts"] = _clean_scene_cuts(
                        manifest.get("scene_cuts"))
                sheet = manifest.get("contact_sheet")
                sheet_name = (sheet.get("file")
                              if isinstance(sheet, dict) else None)
                # Basename only, inside the job folder: a crafted
                # manifest must not point Recent jobs elsewhere.
                if (isinstance(sheet_name, str)
                        and sheet_name
                        and sheet_name == os.path.basename(sheet_name)
                        and _nonempty_file(
                            os.path.join(folder, sheet_name))):
                    row["contact_sheet"] = os.path.join(
                        folder, sheet_name)
                elif _nonempty_file(os.path.join(
                        folder, "contact_sheet.png")):
                    row["contact_sheet"] = os.path.join(
                        folder, "contact_sheet.png")
                row["missing_passes"] = [
                    p for p in passes
                    if not _pass_present(folder, p, exr_present)]
                row["source_present"] = _pass_present(
                    folder, "source", exr_present)
                if not row["source_present"]:
                    row["status"] = "passes_missing"
                elif row["missing_passes"]:
                    row["status"] = "partial"
                else:
                    row["status"] = "available"
        row["available"] = row["status"] in ("available", "partial")
        out.append(row)
    return out


def record_job(input_name, profile, passes, output_dir, frames,
               resolution, zip_path=None, path=None, when=None,
               output_mode="", resumed=False, hold_report=None,
               depth_convention="", scene_cuts=None,
               contact_sheet=""):
    """Append one job to the history file (newest kept, capped at
    MAX_ENTRIES). Returns the entry dict, or None if it could not be
    written. Never raises: history is best-effort and must not break
    a finished generation -- malformed manifest fields (a string
    passes value used to explode into single letters, a missing
    resolution raised IndexError outside the old try) degrade to
    sane blanks instead."""
    try:
        if isinstance(passes, str):
            pass_list = [passes] if passes else []
        elif isinstance(passes, (list, tuple)):
            pass_list = [str(x) for x in passes]
        else:
            pass_list = []
        try:
            frame_count = int(frames)
            if isinstance(frames, bool) or frame_count < 0:
                frame_count = 0
        except (TypeError, ValueError, OverflowError):
            frame_count = 0
        res = ""
        if isinstance(resolution, (list, tuple)) and len(resolution) >= 2:
            try:
                res = f"{int(resolution[0])}x{int(resolution[1])}"
            except (TypeError, ValueError, OverflowError):
                res = ""
        entry = {
            "time": (when or datetime.now().astimezone()).isoformat(
                timespec="seconds"),
            "input": os.path.basename(str(input_name)) if input_name else "",
            "profile": str(profile or ""),
            "passes": pass_list,
            "frames": frame_count,
            "resolution": res,
            "output": str(output_dir or ""),
            "zip": str(zip_path or ""),
            "output_mode": str(output_mode or ""),
            "resumed": bool(resumed),
            # Held-frame/depth truth rides into Recent jobs; older
            # entries get it backfilled from the manifest in
            # annotate_history.
            "hold_report": (dict(hold_report)
                            if isinstance(hold_report, dict)
                            else None),
            "depth_convention": str(depth_convention or ""),
            "scene_cuts": _clean_scene_cuts(scene_cuts),
            "contact_sheet": str(contact_sheet or ""),
        }
    except Exception:
        return None
    path = path or default_history_path()
    with _LOCK:
        tmp = None
        try:
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
            entries = []
            try:
                with open(path, "r") as f:
                    data = json.load(f)
                if isinstance(data, list):
                    entries = [e for e in data if isinstance(e, dict)]
            except (OSError, ValueError):
                entries = []
            entries.append(entry)
            entries = entries[-MAX_ENTRIES:]
            # Unique tmp per writer: a shared "<path>.tmp" let two
            # concurrent records (desktop worker threads, or desktop
            # + Gradio processes) clobber each other's half-written
            # file before os.replace.
            tmp = f"{path}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp"
            with open(tmp, "w") as f:
                json.dump(entries, f, indent=2)
            os.replace(tmp, path)
            tmp = None
        except OSError:
            return None
        finally:
            if tmp:
                try:
                    os.remove(tmp)
                except OSError:
                    pass
    return entry


def clear_history_status(path=None):
    """Delete the history file, reporting what actually happened.

    Returns (status, count): status is "cleared" (file removed,
    count = entries it held), "already_empty" (no file / no
    entries), or "failed" (file exists but could not be removed,
    count = entries still on disk). The old boolean conflated
    already-empty with failed, so the API returned an empty list
    and the desktop claimed "History cleared" even when a locked
    or read-only history.json survived and every row came back
    on the next reload."""
    path = path or default_history_path()
    with _LOCK:
        try:
            with open(path, "r") as f:
                data = json.load(f)
            count = (len([e for e in data if isinstance(e, dict)])
                     if isinstance(data, list) else 0)
        except (OSError, ValueError):
            count = 0
        if not os.path.exists(path):
            return "already_empty", 0
        try:
            os.remove(path)
        except OSError:
            return "failed", count
    return ("cleared", count) if count else ("already_empty", 0)


def clear_history(path=None):
    """Delete the history file. Returns True if a file was removed."""
    status, _count = clear_history_status(path)
    return status == "cleared"


def format_history(entries):
    """Render recorded jobs as Markdown for the app UI."""
    if not entries:
        return ("No jobs yet. Generate some passes and they will be "
                "listed here with their profile, passes and output folder.")
    def cell(value):
        # A filename/folder with |, a newline or a backtick must not
        # break the Markdown table (or inject rows); corrupt entries
        # with non-string fields render blank instead of crashing.
        text = value if isinstance(value, str) else (
            "" if value is None else str(value))
        return (text.replace("\\", "\\\\").replace("|", "\\|")
                .replace("`", "'").replace("\r", " ").replace("\n", " "))

    lines = ["| When | Input | Profile | Output | Passes | Frames | Output folder |",
             "|---|---|---|---|---|---|---|"]
    for e in entries:
        if not isinstance(e, dict):
            continue
        when = cell(e.get("time", ""))[:16].replace("T", " ")
        passes = e.get("passes", [])
        if not isinstance(passes, (list, tuple)):
            passes = [passes]
        mode = cell(e.get("output_mode", ""))
        if e.get("resumed"):
            mode = (mode + " (reused)").strip()
        lines.append("| {when} | {inp} | {prof} | {mode} | {passes} | {frames} | `{out}` |".format(
            when=when,
            inp=cell(e.get("input", "")),
            prof=cell(e.get("profile", "")),
            mode=mode,
            passes=cell(", ".join(str(x) for x in passes)),
            frames=cell(e.get("frames", "")),
            out=cell(e.get("output", ""))))
    return "\n".join(lines)
