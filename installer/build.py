#!/usr/bin/env python3
"""Build the standalone AMVFX installer executable for THIS platform.

PyInstaller cannot cross-compile: run this on Windows to get the .exe,
on macOS to get the Mac binary, on Linux for a Linux binary. The GitHub
Actions workflow in .github/workflows/release.yml does exactly that on
all three runners and attaches the results to a GitHub Release.

    pip install pyinstaller
    python installer/build.py            # -> dist/AMVFX-Installer[.exe]

The whole AMVFX payload (app, add-ons, docs) is bundled inside the
executable as data files; install.py finds it via sys._MEIPASS.
"""
import os
import platform
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

from install import PAYLOAD_ITEMS  # noqa: E402


def payload_args(root=ROOT, sep=None):
    """PyInstaller --add-data args for the payload.

    DEST is a destination DIRECTORY (PyInstaller docs): a top-level
    file needs dest "." or it lands at _MEIPASS/<item>/<item> --
    which is exactly what the old f"{src}{sep}{item}" did to every
    payload file (app.py, VERSION, requirements.txt, ...), so an
    offline frozen install copied directories named app.py etc.
    A missing payload item fails the build instead of silently
    shipping an installer without it.
    """
    if sep is None:
        sep = ";" if platform.system() == "Windows" else ":"
    args = []
    for item in PAYLOAD_ITEMS:
        src = os.path.join(root, item)
        if not os.path.exists(src):
            raise SystemExit(
                f"AMVFX installer build: payload item missing: {src}")
        dest = item if os.path.isdir(src) else "."
        args.append(f"--add-data={src}{sep}{dest}")
    return args


def main():
    try:
        import PyInstaller.__main__
    except ImportError:
        print("PyInstaller is required: pip install pyinstaller")
        return 1
    sep = ";" if platform.system() == "Windows" else ":"
    args = [
        os.path.join(HERE, "install.py"),
        "--onefile",
        "--name", "AMVFX-Installer",
        "--distpath", os.path.join(ROOT, "dist"),
        "--workpath", os.path.join(ROOT, "build"),
        "--specpath", os.path.join(ROOT, "build"),
        "--noconfirm",
    ]
    if platform.system() in ("Windows", "Darwin"):
        args.append("--windowed")  # GUI-first; no console window
    args.extend(payload_args(ROOT, sep))
    print("PyInstaller args:", " ".join(args))
    PyInstaller.__main__.run(args)
    out = os.path.join(ROOT, "dist",
                       "AMVFX-Installer.exe" if platform.system() == "Windows"
                       else "AMVFX-Installer")
    print("Built:", out, os.path.getsize(out), "bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
