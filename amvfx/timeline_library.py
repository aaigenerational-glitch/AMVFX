"""Timeline library (v0.252.0): saved timelines/collections in
``<user_dir>/timelines/`` (AMVFX_USER_DIR respected via
settings.user_dir, so the default is ~/.amvfx/timelines/).

One JSON file per entry:

    {"kind": "amvfx-timeline-library-entry", "schema": 1,
     "metadata": {"id", "name", "saved_at", "job_dir", "frames",
                  "fps", "layer_count"},
     "timeline": {amvfx-timeline document}}

Writes are atomic (temp file + os.replace in the same folder).
A corrupt entry is named in the list report's ``errors`` and
never makes the whole library unreadable; a bare timeline JSON
dropped into the folder is listed with derived metadata.
"""
import copy
import datetime
import json
import os
import re
import tempfile

from . import settings as user_settings
from . import timeline as timeline_mod

ENTRY_KIND = "amvfx-timeline-library-entry"
ENTRY_SCHEMA = 1
_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")


def library_dir():
    return os.path.join(user_settings.user_dir(), "timelines")


def _entry_path(entry_id):
    if not isinstance(entry_id, str) or not _ID_RE.match(entry_id) \
            or ".." in entry_id:
        raise ValueError(f"bad timeline id {entry_id!r}")
    return os.path.join(library_dir(), entry_id + ".json")


def _metadata(entry_id, tl, saved_at=None):
    return {
        "id": entry_id,
        "name": str(tl.get("name") or entry_id),
        "saved_at": saved_at or datetime.datetime.now(
            datetime.timezone.utc).isoformat(timespec="seconds"),
        "job_dir": tl.get("job_dir"),
        "frames": tl.get("frames"),
        "fps": tl.get("fps"),
        "layer_count": len(tl.get("layers") or []),
    }


def _read_entry(path):
    """(metadata, timeline) or raise ValueError naming the file."""
    try:
        with open(path, "rb") as f:
            data = json.loads(f.read())
    except Exception as exc:
        raise ValueError(f"{os.path.basename(path)} is "
                         f"unreadable/corrupt: {exc}") from None
    if not isinstance(data, dict):
        raise ValueError(f"{os.path.basename(path)} is not a "
                         "timeline entry")
    if data.get("kind") == ENTRY_KIND:
        tl = data.get("timeline")
        metadata = data.get("metadata") or {}
        if not isinstance(tl, dict):
            raise ValueError(f"{os.path.basename(path)} has no "
                             "timeline document")
    elif data.get("kind") == timeline_mod.TIMELINE_KIND:
        tl, metadata = data, {}
    else:
        raise ValueError(
            f"{os.path.basename(path)} kind {data.get('kind')!r} "
            "is not a timeline")
    report = timeline_mod.validate_timeline(tl)
    if not report["ok"]:
        raise ValueError(f"{os.path.basename(path)} is an invalid "
                         "timeline: " + "; ".join(report["errors"]))
    entry_id = os.path.splitext(os.path.basename(path))[0]
    derived = _metadata(entry_id, tl,
                        saved_at=metadata.get("saved_at"))
    for key, value in metadata.items():
        if value is not None:
            derived[key] = value
    derived["id"] = entry_id
    derived["layer_count"] = len(tl.get("layers") or [])
    return derived, tl


def list_timelines():
    """{"timelines": [metadata, ...] newest first,
    "errors": [{"file", "error"}]} -- corrupt files are named,
    never fatal."""
    folder = library_dir()
    entries, errors = [], []
    if os.path.isdir(folder):
        for name in sorted(os.listdir(folder)):
            if not name.lower().endswith(".json"):
                continue
            path = os.path.join(folder, name)
            if not os.path.isfile(path):
                continue
            try:
                metadata, _tl = _read_entry(path)
            except ValueError as exc:
                errors.append({"file": name, "error": str(exc)})
                continue
            entries.append(metadata)
    entries.sort(key=lambda m: (m.get("saved_at") or "",
                                m.get("id") or ""), reverse=True)
    return {"timelines": entries, "errors": errors,
            "library_dir": folder}


def save_timeline(tl, name=None):
    """Validate + atomically save; returns the metadata.

    The id is the slugified name. Saving the same name for the
    same job updates that entry; the same name for a DIFFERENT
    job gets a -2/-3 sibling instead of silently overwriting
    another job's edit."""
    tl = copy.deepcopy(tl)
    if name:
        tl["name"] = str(name)
    report = timeline_mod.validate_timeline(tl)
    if not report["ok"]:
        raise ValueError("invalid timeline: " +
                         "; ".join(report["errors"]))
    folder = library_dir()
    os.makedirs(folder, exist_ok=True)
    base = timeline_mod._slug(tl.get("name"), "timeline")
    entry_id, n = base, 2
    while True:
        path = _entry_path(entry_id)
        if not os.path.exists(path):
            break
        try:
            existing, _old = _read_entry(path)
        except ValueError:
            existing = None  # corrupt slot: overwriting heals it
        if existing is None or \
                existing.get("job_dir") == tl.get("job_dir"):
            break
        entry_id = f"{base}-{n}"
        n += 1
    metadata = _metadata(entry_id, tl)
    entry = {"kind": ENTRY_KIND, "schema": ENTRY_SCHEMA,
             "metadata": metadata, "timeline": tl}
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=".amvfx-",
                               suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(entry, f, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, _entry_path(entry_id))
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise
    return metadata


def load_timeline(entry_id):
    """{"metadata", "timeline"} for one entry."""
    path = _entry_path(entry_id)
    if not os.path.isfile(path):
        raise ValueError(f"no saved timeline {entry_id!r} in "
                         f"{library_dir()}")
    metadata, tl = _read_entry(path)
    return {"metadata": metadata, "timeline": tl}


def delete_timeline(entry_id):
    """Delete one entry; returns its metadata. Unknown id is an
    error (a UI delete that matched nothing should say so)."""
    path = _entry_path(entry_id)
    if not os.path.isfile(path):
        raise ValueError(f"no saved timeline {entry_id!r} in "
                         f"{library_dir()}")
    try:
        metadata, _tl = _read_entry(path)
    except ValueError:
        metadata = {"id": entry_id}
    os.remove(path)
    return metadata
