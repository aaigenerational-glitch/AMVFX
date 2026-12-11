#!/usr/bin/env python3
"""AMVFX launcher - what the desktop shortcut points at.

Opens the real desktop application (Electron shell in desktop/) when
Node/Electron is available; otherwise falls back to the web UI so the
app still runs anywhere. `--web` forces the browser UI,
`--installer` opens the installer GUI.
"""
import os
import shutil
import subprocess
import sys
import threading
import time
import webbrowser

HERE = os.path.dirname(os.path.abspath(__file__))
URL = "http://127.0.0.1:7860"


def venv_python():
    cand = os.path.join(HERE, ".venv",
                        "Scripts" if os.name == "nt" else "bin",
                        "python.exe" if os.name == "nt" else "python")
    return cand if os.path.exists(cand) else sys.executable


def electron_cmd():
    local = os.path.join(HERE, "desktop", "node_modules", ".bin",
                         "electron.cmd" if os.name == "nt" else "electron")
    if os.path.exists(local):
        return [local, os.path.join(HERE, "desktop")]
    npx = shutil.which("npx")
    if npx and os.path.isfile(os.path.join(HERE, "desktop",
                                           "package.json")):
        return [npx, "--yes", "electron", os.path.join(HERE, "desktop")]
    return None


def _open_browser():
    time.sleep(5)
    webbrowser.open(URL)


if __name__ == "__main__":
    args = sys.argv[1:]
    try:
        sys.path.insert(0, os.path.join(HERE, "desktop"))
        import make_icons
        make_icons.ensure_icons()
    except Exception:
        pass
    if "--web" not in args:
        cmd = electron_cmd()
        if cmd:
            if "--installer" in args:
                cmd.append("--installer")
            raise SystemExit(subprocess.call(cmd, cwd=HERE))
    threading.Thread(target=_open_browser, daemon=True).start()
    raise SystemExit(subprocess.call(
        [venv_python(), os.path.join(HERE, "app.py")], cwd=HERE))
