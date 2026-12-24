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


def test_picker_filter_covers_every_accepted_type():
    m = re.search(r'\{ name: "Clips & images",\s*'
                  r'extensions: \[([^\]]+)\]', MAIN)
    assert m, "picker filter not found"
    exts = set(re.findall(r'"([a-z0-9]+)"', m.group(1)))
    # renderer preview regexes are the accepted-type source of truth
    video = set(re.search(r"/\\\.\(([^)]+)\)\$/i\.test\(path\)",
                          JS).group(1).split("|"))
    still = {"png", "jpg", "jpeg", "gif", "webp", "bmp", "tif", "tiff"}
    assert video <= exts, video - exts
    assert still <= exts, still - exts
    # unsupported-type message names the same accepted types
    assert "MP4/MOV/MKV/WebM/M4V/AVI" in JS
    assert "PNG/JPEG/GIF/WebP/BMP/TIFF" in JS


def test_drag_light_dispatches_elevation_too():
    # pointer drag + keyboard both set az and el programmatically;
    # each must dispatch both inputs so readouts/listeners sync
    assert JS.count('$("rel-el").dispatchEvent(new Event("input"))') == 2
    assert JS.count('$("rel-az").dispatchEvent(new Event("input"))') == 2


def test_seek_slider_announces_time_and_frame():
    # clear + sequence + video paths all set aria-valuetext
    assert JS.count('this.seek.setAttribute("aria-valuetext"') == 3
    assert "frame " in JS and "of ${this.frames.length}" in JS


def test_installer_status_is_live_region():
    assert 'id="status" role="status" aria-live="polite"' in INSTALLER
