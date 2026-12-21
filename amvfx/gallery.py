"""Gallery stills library (bundle 15).

Grabbed stills from Color Correction / Relight live in the user
data folder (``~/.amvfx/stills/`` + ``gallery.json`` index), so
updates and reinstalls never touch them -- same rule as settings
and custom presets. A still is a *copy* of a freshly rendered
preview frame: the preview files themselves are overwritten by
the next slider move, so the library must own its pixels.

The index is validated on every read: a hand-edited or corrupt
entry is dropped (and named in ``warnings``) instead of crashing
the studio or pointing the wipe compare at a missing file.
"""
import json
import os
import re
import shutil
import tempfile
import threading
import time
import uuid

from . import settings as _settings

_LOCK = threading.RLock()
MAX_STILLS = 60
MAX_BYTES = 32 * 1024 * 1024
_SOURCES = {"cc", "relight", "reference"}
_ID_RE = re.compile(r"[A-Za-z0-9_-]{1,64}\Z")


def stills_dir():
    path = os.path.join(_settings.user_dir(), "stills")
    os.makedirs(path, exist_ok=True)
    return path


def _index_path():
    return os.path.join(_settings.user_dir(), "gallery.json")


def _clean_entry(entry, warnings):
    if not isinstance(entry, dict):
        warnings.append("gallery entry was not an object -- dropped")
        return None
    sid = str(entry.get("id") or "")
    if not _ID_RE.match(sid):
        warnings.append(f"gallery entry id {sid!r} is invalid "
                        "-- dropped")
        return None
    filename = os.path.basename(str(entry.get("file") or ""))
    if not filename or filename != str(entry.get("file")):
        warnings.append(f"gallery still {sid} has no safe file "
                        "name -- dropped")
        return None
    path = os.path.join(stills_dir(), filename)
    if not os.path.isfile(path):
        warnings.append(f"gallery still "
                        f"{str(entry.get('name') or sid)!r} is "
                        "missing its image file -- dropped")
        return None
    source = entry.get("source")
    frame = entry.get("frame", 0)
    if isinstance(frame, bool) or not isinstance(frame, (int, float)):
        frame = 0
    return {
        "id": sid,
        "name": str(entry.get("name") or "Still")[:120],
        "source": source if source in _SOURCES else "cc",
        "job_dir": str(entry.get("job_dir") or "")[:4096],
        "frame": max(0, min(1000000, int(frame))),
        "created_at": str(entry.get("created_at") or "")[:64],
        "file": filename,
        "path": path,
        "layers": entry.get("layers")
        if isinstance(entry.get("layers"), int) else None,
    }


def list_stills():
    """(stills, warnings) -- newest first, corrupt entries named."""
    warnings = []
    try:
        with open(_index_path(), "rb") as fh:
            raw = json.loads(fh.read())
    except FileNotFoundError:
        return [], warnings
    except Exception as exc:
        return [], [f"gallery index is unreadable ({exc}) -- "
                    "stills on disk are untouched"]
    entries = raw.get("stills") if isinstance(raw, dict) else None
    if not isinstance(entries, list):
        return [], ["gallery index had no stills list -- ignored"]
    stills = []
    seen = set()
    for entry in entries:
        clean = _clean_entry(entry, warnings)
        if clean and clean["id"] not in seen:
            seen.add(clean["id"])
            stills.append(clean)
    return stills, warnings


def _write_index(stills):
    rows = [{k: v for k, v in s.items() if k != "path"}
            for s in stills]
    _settings._atomic_write_json(_index_path(), {"stills": rows})


def save_still(image_path, name="", source="cc", job_dir="",
               frame=0, layers=None):
    """Copy a rendered frame into the library; returns the entry.

    Refuses (ValueError, named) a missing/oversized/non-image
    source instead of storing a broken still. Oldest stills past
    MAX_STILLS are removed with their files, and the caller is
    told via ``evicted`` so the UI can say so.
    """
    if source not in _SOURCES:
        raise ValueError(f"still source must be cc, relight or "
                         f"reference, not {source!r}")
    if not image_path or not os.path.isfile(image_path):
        raise ValueError("no rendered frame to grab -- preview "
                         "the job first")
    ext = os.path.splitext(image_path)[1].lower()
    if ext not in (".png", ".jpg", ".jpeg", ".webp"):
        raise ValueError(f"cannot grab a still from a {ext or '?'} "
                         "file")
    size = os.path.getsize(image_path)
    if size <= 0 or size > MAX_BYTES:
        raise ValueError("rendered frame is empty or over 32 MB "
                         "-- still not saved")
    with _LOCK:
        stills, _warnings = list_stills()
        sid = uuid.uuid4().hex[:16]
        filename = f"still_{sid}{ext}"
        dest = os.path.join(stills_dir(), filename)
        # Copy via temp + replace so a crash never leaves a
        # half-written still the index then points at.
        fd, tmp = tempfile.mkstemp(dir=stills_dir(),
                                   prefix=".amvfx-", suffix=".tmp")
        os.close(fd)
        try:
            shutil.copyfile(image_path, tmp)
            os.replace(tmp, dest)
        except BaseException:
            try:
                os.remove(tmp)
            except OSError:
                pass
            raise
        source_label = {"cc": "Color Correction",
                        "relight": "Relight",
                        "reference": "Reference"}[source]
        label = str(name or "").strip()[:120] or (
            f"{source_label} still {len(stills) + 1}")
        entry = {
            "id": sid, "name": label, "source": source,
            "job_dir": str(job_dir or "")[:4096],
            "frame": max(0, int(frame or 0)),
            "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "file": filename, "path": dest,
            "layers": layers if isinstance(layers, int) else None,
        }
        stills.insert(0, entry)
        evicted = stills[MAX_STILLS:]
        stills = stills[:MAX_STILLS]
        _write_index(stills)
        for old in evicted:
            try:
                os.remove(old["path"])
            except OSError:
                pass
        return {**entry, "evicted": len(evicted)}


def delete_still(still_id):
    """Remove one still (index + file). False if unknown id."""
    sid = str(still_id or "")
    if not _ID_RE.match(sid):
        raise ValueError("still id is invalid")
    with _LOCK:
        stills, _warnings = list_stills()
        keep = [s for s in stills if s["id"] != sid]
        if len(keep) == len(stills):
            return False
        _write_index(keep)
        for gone in stills:
            if gone["id"] == sid:
                try:
                    os.remove(gone["path"])
                except OSError:
                    pass
        return True


def get_still(still_id):
    """One still entry by id, or None (validated index)."""
    sid = str(still_id or "")
    if not _ID_RE.match(sid):
        raise ValueError("still id is invalid")
    stills, _warnings = list_stills()
    for still in stills:
        if still["id"] == sid:
            return still
    return None


_REFERENCE_EXTS = (".png", ".jpg", ".jpeg", ".webp", ".bmp",
                   ".tif", ".tiff")


def import_reference(path=None, data_url=None, name=None):
    """Import a user reference image (bundle 19: drag-drop a
    reference onto Color Correction to match the frame to it).

    Accepts a filesystem path (Electron drop) or a base64 data
    URL (file picker / plain-browser drop). The image is
    decode-validated and copied into the stills library as a
    ``reference`` still, so Match strength re-estimates and the
    wipe compare work exactly as for a grabbed still. BMP/TIFF
    are converted to PNG (the library stores png/jpg/webp).
    Refuses non-images, oversized files and undecodable data by
    name -- never stores a broken reference."""
    import base64
    from . import io_utils
    tmp_path = None
    try:
        if data_url:
            if not isinstance(data_url, str) or \
                    not data_url.startswith("data:image/"):
                raise ValueError(
                    "reference data must be an image data URL")
            header, _, encoded = data_url.partition(",")
            if ";base64" not in header or not encoded:
                raise ValueError(
                    "reference image data is not base64-encoded")
            if len(encoded) > (MAX_BYTES * 4 // 3 + 1024):
                raise ValueError(
                    "reference image is over 32 MB -- shrink it "
                    "before matching")
            try:
                raw = base64.b64decode(encoded, validate=True)
            except Exception:
                raise ValueError(
                    "reference image data is not valid base64")
            if not raw or len(raw) > MAX_BYTES:
                raise ValueError(
                    "reference image is empty or over 32 MB")
            fd, tmp_path = tempfile.mkstemp(
                dir=stills_dir(), prefix=".amvfx-ref-",
                suffix=".img")
            with os.fdopen(fd, "wb") as fh:
                fh.write(raw)
            source_path = tmp_path
        elif path:
            source_path = str(path)
            if not os.path.isfile(source_path):
                raise ValueError(
                    f"reference image not found: {source_path}")
            ext = os.path.splitext(source_path)[1].lower()
            if ext not in _REFERENCE_EXTS:
                raise ValueError(
                    f"reference must be an image "
                    f"({'/'.join(_REFERENCE_EXTS)}), not "
                    f"{ext or 'a file with no extension'}")
            size = os.path.getsize(source_path)
            if size <= 0 or size > MAX_BYTES:
                raise ValueError(
                    "reference image is empty or over 32 MB")
            if not name:
                name = os.path.splitext(
                    os.path.basename(source_path))[0]
        else:
            raise ValueError(
                "drop or pick a reference image first")
        try:
            image = io_utils.load_image(source_path, max_width=2048)
        except Exception:
            raise ValueError(
                "that file could not be decoded as an image -- "
                "drop a PNG/JPEG/WebP reference")
        if image is None or image.size == 0:
            raise ValueError("reference image decoded to nothing")
        ext = os.path.splitext(source_path)[1].lower()
        if ext in (".png", ".jpg", ".jpeg", ".webp") and \
                tmp_path is None:
            return save_still(source_path, name=name,
                              source="reference")
        # Convert (BMP/TIFF or data-URL bytes) through the same
        # PNG writer previews use; capped at 2048px wide, which
        # is plenty for colour statistics + wipe compare.
        fd, png_path = tempfile.mkstemp(
            dir=stills_dir(), prefix=".amvfx-ref-", suffix=".png")
        os.close(fd)
        try:
            io_utils.save_png(png_path, image)
            return save_still(png_path, name=name,
                              source="reference")
        finally:
            try:
                os.remove(png_path)
            except OSError:
                pass
    finally:
        if tmp_path:
            try:
                os.remove(tmp_path)
            except OSError:
                pass
