"""Rebuild AMVFX_Blender_Export.zip from amvfx_blender_export/.

The zip is the installable add-on (Blender: Edit > Preferences >
Add-ons > Install...). It is gitignored by design (*.zip) — the
snapshot push flow is text-only, so the zip is a local distribution
artifact: rebuild it here after any add-on change, and ship the
tracked source folder for the GitHub copy.

Run:  python3 "Blender Export/build_zip.py"

Skips __pycache__ and *.pyc — a stale bytecode file rode along in
the zip until 2026-11-25.
"""
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE / "amvfx_blender_export"
OUT = HERE / "AMVFX_Blender_Export.zip"


def main():
    files = sorted(
        p for p in SRC.rglob("*")
        if p.is_file() and "__pycache__" not in p.parts
        and p.suffix != ".pyc")
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as z:
        for p in files:
            z.write(p, p.relative_to(HERE))
    print(f"{OUT.name}: {len(files)} file(s)")
    for p in files:
        print(" ", p.relative_to(HERE))


if __name__ == "__main__":
    main()
