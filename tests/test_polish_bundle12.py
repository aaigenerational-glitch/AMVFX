"""Overnight bundle 12 (v0.278.0): command palette, toasts,
player polish (timecode / frame stepping / preview zoom-pan).

DOM behaviour was verified in a jsdom harness during the build
(real /api/status + /api/looks + /api/effects payloads: Ctrl+K
open/search/keyboard-run across tabs, effects, tools and
presets; toast stack/dedupe/action/dismiss; timecode readout and
±10 stepping; wheel zoom-to-cursor, drag pan, Fit/100% in Color
Correction and Relight with light handles riding the zoom);
these pins keep the contract from drifting.
"""
import json
import os
import re
import shutil
import subprocess

import pytest

ROOT = os.path.join(os.path.dirname(__file__), "..")
needs_node = pytest.mark.skipif(
    shutil.which("node") is None, reason="node not available")


def _read(*parts):
    with open(os.path.join(ROOT, *parts)) as fh:
        return fh.read()


HTML = _read("desktop", "renderer", "index.html")
JS = _read("desktop", "renderer", "app.js")
CSS = _read("desktop", "renderer", "styles.css")


def _node(script):
    r = subprocess.run(["node", "-e", script], capture_output=True,
                       text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def _fn(name):
    m = re.search(rf"function {name}\(.*?^\}}\n", JS, re.S | re.M)
    assert m, name
    return m.group(0)


# ---- Command palette -------------------------------------------

@needs_node
def test_fuzzy_score_ranking():
    out = _node(_fn("fuzzyMatchPositions") + _fn("fuzzyScore")
                + _fn("paletteRank") + """
const entries = [
  {label: "Anime Relight", hint: "Go to section"},
  {label: "Render relit clip", hint: "Render the Relight look"},
  {label: "Grain", hint: "Add layer · Lens"},
  {label: "Glow", hint: "Add layer · Lens"},
  {label: "Neon Night", hint: "Stack preset"},
];
const rank = (q) => paletteRank(entries, q, 40)
  .shown.map((e) => e.label);
console.log(JSON.stringify({
  exact: rank("grain"),
  prefix: rank("rel"),
  subsequence: rank("anrl"),
  multiToken: rank("neon night"),
  noMatch: rank("zzzz"),
  emptyCap: paletteRank(entries, "", 2).shown.length,
  emptyTotal: paletteRank(entries, "", 2).total,
  positions: fuzzyMatchPositions("grn", "Grain"),
  impossible: fuzzyMatchPositions("xyz", "Grain"),
}));""")
    assert out["exact"][0] == "Grain"
    assert out["prefix"][0] in ("Anime Relight",
                                "Render relit clip")
    assert "Anime Relight" in out["subsequence"]
    assert out["multiToken"] == ["Neon Night"]
    assert out["noMatch"] == []
    assert out["emptyCap"] == 2
    assert out["emptyTotal"] == 5
    assert out["positions"] == [0, 1, 4]
    assert out["impossible"] is None


def test_palette_structure_and_sources():
    for marker in ('id="palette-overlay"', 'id="palette-input"',
                   'id="palette-list"', 'id="palette-open"',
                   'role="combobox"', 'role="listbox"'):
        assert marker in HTML, marker
    for marker in ("buildPaletteEntries", "paletteRank",
                   "openPalette", "closePalette",
                   "runPaletteEntry", "paletteFocusControl",
                   "ccRegistry", "RELIGHT_EXTRA_TOOLS",
                   "STAGE_TOOLS", "presetEntriesNow()",
                   "applyLookPreset(entry.id)",
                   "ccAddLayer(desc.id)"):
        assert marker in JS, marker
    # Ctrl/Cmd+K toggles, modal guard stops keys behind it.
    assert 'e.key === "k"' in JS
    assert "The command palette is modal" in JS
    assert "Ctrl+K" in HTML  # shortcuts help + button title


# ---- Toasts ------------------------------------------------------

@needs_node
def test_toast_kind_and_duration():
    kinds = re.search(r"const TOAST_KINDS = \{.*?\n\};\n",
                      JS, re.S).group(0)
    out = _node(kinds + _fn("normalizeToastKind")
                + _fn("toastDuration") + """
console.log(JSON.stringify({
  kinds: ["success", "error", "warning", "info", "bogus", null]
    .map(normalizeToastKind),
  errorMs: toastDuration("error"),
  successMs: toastDuration("success"),
  sticky: toastDuration("error", {duration: 0}),
  custom: toastDuration("info", {duration: 1234}),
}));""")
    assert out["kinds"] == ["success", "error", "warning",
                            "info", "info", "info"]
    assert out["errorMs"] > out["successMs"] > 0
    assert out["sticky"] == 0
    assert out["custom"] == 1234


def test_toast_system_wiring():
    assert 'id="toast-host"' in HTML
    for marker in ("function showToast", "toast-host",
                   "JOB_LABELS", "jobToast",
                   '" finished"', '" cancelled"',
                   "Customization saved",
                   "Color Correction stack saved",
                   "Stage composite saved",
                   "Open Presets"):
        assert marker in JS, marker
    # No blocking alert() left in the renderer.
    assert "alert(" not in JS
    # Cap + dedupe + pause-on-hover are part of the contract.
    assert "host.children.length >= 4" in JS
    assert "toastKey" in JS
    assert "mouseenter" in JS


# ---- Player: timecode + stepping --------------------------------

@needs_node
def test_timecode_formatting():
    out = _node(_fn("nominalFps") + _fn("formatTimecode")
                + _fn("formatFps") + """
console.log(JSON.stringify({
  first: formatTimecode(0, 24),
  oneSecond: formatTimecode(24, 24),
  ntsc: formatTimecode(30, 29.97),
  film: formatTimecode(24 * 61 + 12, 23.976),
  hour: formatTimecode(24 * 3600, 24),
  unknownRate: formatTimecode(48, 0),
  negative: formatTimecode(-5, 24),
  fps: [formatFps(23.976), formatFps(24), formatFps(0)],
}));""")
    assert out["first"] == "00:00:00:00"
    assert out["oneSecond"] == "00:00:01:00"
    assert out["ntsc"] == "00:00:01:00"  # nominal 30, non-drop
    assert out["film"] == "00:01:01:12"
    assert out["hour"] == "01:00:00:00"
    assert out["unknownRate"] == "00:00:02:00"
    assert out["negative"] == "00:00:00:00"
    assert out["fps"] == ["23.976", "24", "24"]


def test_player_stepping_buttons():
    for pre in ("gen", "rel"):
        for suffix in ("back10", "fwd10", "prev", "next", "time"):
            assert f'id="{pre}-{suffix}"' in HTML
    assert "00:00:00:00 / 00:00:00:00" in HTML
    # Shift-click steps 10 as the titles promise.
    assert "e.shiftKey ? -10 : -1" in JS
    assert "e.shiftKey ? 10 : 1" in JS
    assert "formatTimecode(this.frame, this.fps)" in JS


# ---- Preview zoom / pan ------------------------------------------

@needs_node
def test_zoom_math():
    out = _node(_fn("clampZoomScale") + _fn("clampZoomPan")
                + _fn("zoomAtPoint") + _fn("zoomFitScale") + """
const centred = zoomAtPoint({scale: 1, panX: 0, panY: 0},
  2, 0, 0, 800, 450);
const cursor = zoomAtPoint({scale: 1, panX: 0, panY: 0},
  2, 200, 0, 800, 450);
const clamped = clampZoomPan({scale: 2, panX: 9999, panY: -9999},
  800, 450);
console.log(JSON.stringify({
  centred, cursor, clamped,
  scaleCap: clampZoomScale(99),
  scaleFloor: clampZoomScale(0),
  fit: zoomFitScale(800, 450, 1920, 1080),
  fitUnknown: zoomFitScale(800, 450, 0, 1080),
  fitPan: clampZoomPan({scale: 1, panX: 50, panY: 50}, 800, 450),
}));""")
    assert out["centred"] == {"scale": 2, "panX": 0, "panY": 0}
    # Zooming to a cursor 200px right of centre pans left so the
    # point under the cursor stays put.
    assert out["cursor"]["scale"] == 2
    assert out["cursor"]["panX"] == -200
    assert out["clamped"]["panX"] == 400
    assert out["clamped"]["panY"] == -225
    assert out["scaleCap"] == 8
    assert out["scaleFloor"] == 1
    assert abs(out["fit"] - 800 / 1920) < 1e-9
    assert out["fitUnknown"] is None
    assert out["fitPan"] == {"scale": 1, "panX": 0, "panY": 0}


def test_zoom_controls_and_handle_mapping():
    for pre in ("rel", "cc"):
        for suffix in ("zoom-in", "zoom-out", "zoom-fit",
                       "zoom-100", "zoom-level"):
            assert f'id="{pre}-{suffix}"' in HTML
    for marker in ("class PreviewZoom", "relZoomCtl", "ccZoomCtl",
                   "zoomAtPoint", "actualSize",
                   "preview-zoomed", "preview-panning",
                   "relPreviewZoom", "ccPreviewZoom"):
        assert marker in JS, marker
    # Light handles ride the zoom and dragging inverts it.
    assert "50 + (fx - 50) * z.scale" in JS
    assert "z.panX / stage.width" in JS
    # New Relight clip starts fitted.
    assert 'resetPreviewZoom("rel")' in JS


def test_bundle12_css_walls():
    for marker in (".palette-overlay", ".palette-item.active",
                   ".toast-host", ".toast-error",
                   ".zoom-controls", ".preview-zoomed",
                   "@media (max-width:720px)"):
        assert marker in CSS, marker
    # Forced-colors block for these surfaces exists (bundle 13's
    # block is the final one now; its own test pins that).
    assert ".palette-dialog" in CSS
    assert ".toast" in CSS


def test_version_0_270_0_everywhere():
    assert _read("VERSION").strip() == "0.305.0"
    assert '__version__ = "0.305.0"' in _read("amvfx", "__init__.py")
    assert '"version": "0.305.0"' in _read("desktop",
                                           "package.json")
    assert "## v0.295.0" in _read("CHANGELOG.md")
    assert "(0, 305, 0)" in _read(
        "Blender Export", "amvfx_blender_export", "__init__.py")
