"""Desktop start / picker / player truth (v0.190.0 afternoon bundle).

Regressions: (1) if the Python engine failed to start (broken venv,
missing Python, crash before announcing its port) the shell's
unhandled rejection opened no window at all — AMVFX looked like it
simply did not launch, with no error and no fix; a spawn 'error'
(missing Python) had no handler at all. (2) Browse… hid m4v/avi/
bmp/tif/tiff even though preview + preflight accept them, and the
unsupported-type message omitted accepted types. (3) Dragging the
relight light (or arrowing it) dispatched only the azimuth input,
so the elevation readout kept showing the pre-drag value while the
render used the new one. (4) The seek slider announced its raw
0-1000 value to screen readers, not the time/frame. (5) The
installer status line was not a live region.
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAIN = open(os.path.join(ROOT, "desktop/main.js")).read()
JS = open(os.path.join(ROOT, "desktop/renderer/app.js")).read()
INSTALLER = open(os.path.join(
    ROOT, "desktop/renderer/installer.html")).read()


def test_engine_start_failure_shows_error_with_fix():
    assert 'apiProc.on("error"' in MAIN
    assert "dialog.showErrorBox" in MAIN
    assert "run the AMVFX installer again" in MAIN
    assert "models, settings and custom presets" in MAIN
    # boot() is the only start path, for first launch and macOS
    # re-activate alike; no bare await startApi() rejection path
    assert MAIN.count("await startApi()") == 1
    assert ("app.whenReady().then(() => {\n    "
            "installPermissionHandler();\n    boot();") in MAIN
    # timeout kills the hung engine instead of leaving it behind
    assert "if (apiProc) apiProc.kill()" in MAIN
    # engine stderr tail rides along in the failure message
    assert "errTail" in MAIN


def test_installer_status_is_live_region():
    assert 'id="status" role="status" aria-live="polite"' in INSTALLER
