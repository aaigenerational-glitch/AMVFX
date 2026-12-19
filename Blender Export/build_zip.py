"""Build both AMVFX Blender packages from amvfx_blender_export/.

1. AMVFX_Blender_Extension.zip — Blender 4.2+ / 5.x (incl. 5.2.2 LTS)
   extension format: blender_manifest.toml + __init__.py at the ZIP
   ROOT (official extension layout). Install: Edit > Preferences >
   Add-ons > Install from Disk..., then enable "AMVFX Blender Export".
   A legacy-layout zip (folder at root, no manifest) does not show up
   reliably in 5.x Preferences — that was John's 2026-12-10 bug.
2. AMVFX_Blender_Export.zip — legacy add-on layout (folder at root)
   for Blender < 4.2.

Zips are gitignored (*.zip, snapshot push is text-only): rebuild here
after any add-on change. Run: python3 "Blender Export/build_zip.py"
"""
import os
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE / "amvfx_blender_export"
EXT_OUT = HERE / "AMVFX_Blender_Extension.zip"
LEGACY_OUT = HERE / "AMVFX_Blender_Export.zip"


_JUNK_SUFFIXES = (".tmp", ".pyc", ".zip")
_JUNK_NAMES = {".DS_Store", "Thumbs.db"}


def _files():
    return sorted(
        p for p in SRC.rglob("*")
        if p.is_file() and "__pycache__" not in p.parts
        and p.name not in _JUNK_NAMES
        and not p.name.endswith(_JUNK_SUFFIXES))


def _write_zip(out, entries):
    """entries: [(path, arcname)]; atomic via a temp sibling so an
    interrupted build never leaves a half-written, installable-
    looking zip (Blender's Install from Disk then fails cryptically
    or, worse, installs a truncated add-on)."""
    tmp = Path(str(out) + ".tmp")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        for p, arc in entries:
            z.write(p, arc)
    os.replace(tmp, out)


def build_extension(out=EXT_OUT):
    files = _files()
    names = [p.relative_to(SRC).as_posix() for p in files]
    assert "blender_manifest.toml" in names and "__init__.py" in names
    _write_zip(out, [(p, p.relative_to(SRC)) for p in files])
    return out, names


def build_legacy(out=LEGACY_OUT):
    files = _files()
    _write_zip(out, [(p, p.relative_to(HERE)) for p in files])
    return out, [p.relative_to(HERE).as_posix() for p in files]


def main():
    for build in (build_extension, build_legacy):
        out, names = build()
        print(f"{out.name}: {len(names)} file(s)")
        for n in names:
            print(" ", n)


if __name__ == "__main__":
    main()
