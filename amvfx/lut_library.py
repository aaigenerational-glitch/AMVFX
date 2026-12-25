"""LUT library (v0.317.2): ~/.amvfx/luts auto-sync folder.

Drop .cube files into the folder (or use Find LUT in Color) and
they appear in the LUT tool with a preview thumbnail rendered on
the current frame. Listing is cheap (header scan only) so the
renderer can poll the signature for auto-sync; the full table is
parsed only when a LUT is applied or previewed. Bad files are
listed with their error named, never silently dropped.
"""
import hashlib
import os
import shutil

from . import settings as user_settings


def lut_dir():
    path = os.path.join(user_settings.user_dir(), "luts")
    os.makedirs(path, exist_ok=True)
    return path


def _scan():
    root = lut_dir()
    entries = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames.sort()
        for fn in sorted(filenames):
            if not fn.lower().endswith(".cube"):
                continue
            full = os.path.join(dirpath, fn)
            rel = os.path.relpath(full, root)
            try:
                st = os.stat(full)
            except OSError:
                continue
            entry = {"name": os.path.splitext(fn)[0], "file": rel,
                     "path": full, "bytes": st.st_size,
                     "mtime": int(st.st_mtime), "size": None,
                     "title": None, "error": None}
            try:
                with open(full, "rb") as f:
                    head = f.read(65536).decode("utf-8", "replace")
                for line in head.splitlines():
                    parts = line.strip().split(None, 1)
                    if not parts:
                        continue
                    key = parts[0].upper()
                    if key == "LUT_3D_SIZE" and len(parts) > 1:
                        entry["size"] = int(parts[1].split()[0])
                    elif key == "TITLE" and len(parts) > 1:
                        entry["title"] = parts[1].strip().strip('"')
                    elif key == "LUT_1D_SIZE":
                        entry["error"] = "1D LUT (3D .cube needed)"
            except (OSError, ValueError) as exc:
                entry["error"] = f"unreadable header: {exc}"
            if entry["size"] is None and not entry["error"]:
                entry["error"] = "no LUT_3D_SIZE in header"
            entries.append(entry)
    return entries


def signature(entries=None):
    entries = _scan() if entries is None else entries
    h = hashlib.sha1()
    for e in entries:
        h.update(f"{e['file']}\0{e['bytes']}\0{e['mtime']}\n"
                 .encode("utf-8"))
    return h.hexdigest()[:16]


def list_luts():
    entries = _scan()
    return {"dir": lut_dir(), "luts": entries,
            "signature": signature(entries),
            "count": len(entries)}


def _safe_path(rel):
    if not isinstance(rel, str) or not rel.strip():
        raise ValueError("LUT file name required")
    root = os.path.realpath(lut_dir())
    full = os.path.realpath(os.path.join(root, rel))
    if full != root and not full.startswith(root + os.sep):
        raise ValueError("LUT path escapes the LUT folder")
    if not full.lower().endswith(".cube") or not os.path.isfile(full):
        raise ValueError(f"no such LUT in the folder: {rel}")
    return full


def load_lut(rel):
    """Full parsed table for layer.lut (validated by effects)."""
    from . import effects
    full = _safe_path(rel)
    with open(full, encoding="utf-8", errors="replace") as f:
        lut = effects.parse_cube(
            f.read(), name=os.path.splitext(
                os.path.basename(full))[0])
    return lut


def import_lut(path):
    """Copy a picked .cube into the folder after validating it
    parses; name collisions get a numeric suffix, never overwrite
    a different LUT silently (identical bytes = already there)."""
    from . import effects
    if not isinstance(path, str) or not os.path.isfile(path):
        raise ValueError(f"LUT file not found: {path!r}")
    if not path.lower().endswith(".cube"):
        raise ValueError("Find LUT needs a .cube file")
    with open(path, encoding="utf-8", errors="replace") as f:
        text = f.read()
    lut = effects.parse_cube(
        text, name=os.path.splitext(os.path.basename(path))[0])
    root = lut_dir()
    base = os.path.basename(path)
    stem, ext = os.path.splitext(base)
    dest = os.path.join(root, base)
    n = 2
    while os.path.exists(dest):
        with open(dest, encoding="utf-8", errors="replace") as f:
            if f.read() == text:
                break
        dest = os.path.join(root, f"{stem} ({n}){ext}")
        n += 1
    copied = os.path.realpath(dest) != os.path.realpath(path)
    if copied and not (os.path.exists(dest) and
                       open(dest, encoding="utf-8",
                            errors="replace").read() == text):
        shutil.copyfile(path, dest)
    return {"file": os.path.relpath(dest, root), "path": dest,
            "name": lut["name"], "size": lut["size"],
            "copied": copied, **list_luts()}


def preview_thumbs(image, preview_dir, width=192):
    """Apply every valid LUT to the (already small) frame; cache
    by LUT signature + frame bytes so polling is free. Returns
    {file: thumb_path} plus named errors per bad LUT."""
    import numpy as np
    from . import effects, io_utils
    img = effects._rgb(image)
    if img.shape[1] > width:
        import cv2
        img = cv2.resize(
            img, io_utils.scaled_dimensions(
                img.shape[1], img.shape[0], width),
            interpolation=cv2.INTER_AREA)
    frame_key = hashlib.sha1(
        np.ascontiguousarray(
            (np.clip(img, 0, 1) * 255).astype(np.uint8))
        .tobytes()).hexdigest()[:12]
    os.makedirs(preview_dir, exist_ok=True)
    thumbs, errors = {}, {}
    for entry in _scan():
        if entry["error"]:
            errors[entry["file"]] = entry["error"]
            continue
        key = hashlib.sha1(
            f"{entry['file']}\0{entry['bytes']}\0{entry['mtime']}"
            f"\0{frame_key}".encode()).hexdigest()[:16]
        out = os.path.join(preview_dir, f"lut_{key}.png")
        if not os.path.isfile(out):
            try:
                lut = load_lut(entry["file"])
                io_utils.save_png(out, effects.apply_lut(img, lut))
            except (ValueError, OSError) as exc:
                errors[entry["file"]] = str(exc)
                continue
        thumbs[entry["file"]] = out
    return {"thumbs": thumbs, "errors": errors,
            "frame_key": frame_key}
