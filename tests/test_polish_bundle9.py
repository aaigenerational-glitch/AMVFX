"""Overnight bundle 9 (v0.278.0): Color Correction production
grade — colour wheels, channel curves, qualifier eyedropper,
undo/redo + snapshots, categorised starter looks.

DOM behaviour was verified in a jsdom harness during the build
(28/28 with the real /api/effects payload: starter-look
categories + apply, undo/redo buttons + Ctrl+Z/Y, snapshot
compare keeps chain, 4 wheels drag/master/numeric sync, curve
tabs + drag-add/drag-move/reset, hue-vs tabs, qualifier
show-mask + eyedropper sampling a stub pixel to hue ~150);
these pins keep the contract from drifting.
"""
import json
import os
import re
import shutil
import subprocess

import numpy as np
import pytest

from amvfx import effects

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


def test_colour_wheels_alias_passthrough_neutral_fill():
    assert effects.resolve_effect_id("colour.wheels") == \
        "colour.lift_gamma_gain"
    layer = effects.validate_stack([{
        "effect_id": "colour.wheels",
        "params": {"lift_b": 0.1, "gain_r": 1.2}}])[0]
    assert layer["effect_id"] == "colour.lift_gamma_gain"
    assert layer["params"]["lift_b"] == 0.1
    assert layer["params"]["gain_r"] == 1.2
    # Missing params fill neutral, not the add-effect defaults.
    assert layer["params"]["lift_r"] == 0.0
    assert layer["params"]["gamma_g"] == 1.0
    desc = effects.registry_by_id()["colour.lift_gamma_gain"]
    assert "colour.wheels" in desc["aliases"]
    # Registry size unchanged: wheels is an alias, not a 61st tool.
    assert len(effects.registry()) == 62
    assert sum(len(e["params"]) for e in effects.registry()) == 342


def test_starter_looks_categorised_and_render():
    cats = effects.BUILTIN_STACK_PRESET_CATEGORIES
    assert set(cats) == set(effects.BUILTIN_STACK_PRESETS)
    for name in ("Anime Clean", "Neon Night", "Sunset Film",
                 "Horror", "Mono Ink"):
        assert name in effects.BUILTIN_STACK_PRESETS, name
    assert set(cats.values()) == {"Clean", "Film", "Night",
                                  "Genre", "Mono"}
    img = np.tile(np.linspace(0.1, 0.9, 48, dtype=np.float32),
                  (32, 1))
    img = np.dstack([img, img[::-1], np.full_like(img, 0.4)])
    for name, stack in effects.BUILTIN_STACK_PRESETS.items():
        validated = effects.validate_stack(stack)
        assert len(validated) >= 3, name
        out, _notes = effects.apply_stack(img.copy(), validated)
        assert out.shape == img.shape, name
        assert np.isfinite(out).all(), name
        # A starter look must visibly grade, not no-op.
        assert np.abs(out - img).mean() > 0.005, name
    # Mono Ink really is mono.
    out, _ = effects.apply_stack(
        img.copy(),
        effects.validate_stack(
            effects.BUILTIN_STACK_PRESETS["Mono Ink"]))
    assert np.abs(out[..., 0] - out[..., 2]).max() < 0.05


def test_preset_categories_api_and_cep_mirror():
    api = _read("amvfx", "desktop_api.py")
    assert '"preset_categories"' in api
    cep = _read("AE", "cep-extension", "client", "main.js")
    m = re.search(r"var CC_BUILTIN_PRESETS = (\{.*\});", cep)
    assert m
    assert json.loads(m.group(1)) == effects.BUILTIN_STACK_PRESETS


@needs_node
def test_wheel_math_round_trip():
    out = _node(_fn("ccWheelProject") + _fn("ccWheelCompose") + """
const devs = [0.3, -0.1, 0.05];
const p = ccWheelProject(devs, 0.5);
const back = ccWheelCompose(p.master, p.u, p.v, 0.5);
const neutral = ccWheelProject([0, 0, 0], 1);
const red = ccWheelCompose(0, 1, 0, 0.5);
console.log(JSON.stringify({back, master: p.master,
  neutral, red}));""")
    assert out["back"] == pytest.approx([0.3, -0.1, 0.05])
    assert out["master"] == pytest.approx(0.25 / 3)
    assert out["neutral"] == {"master": 0, "u": 0, "v": 0}
    # Puck fully toward red raises R most, drops G/B equally.
    assert out["red"][0] > 0 and out["red"][1] == out["red"][2] < 0


@needs_node
def test_eyedropper_colour_math():
    out = _node(_fn("ccRgbToHsv") + _fn("ccContainRect") + """
console.log(JSON.stringify({
  green: ccRgbToHsv(0, 200/255, 100/255),
  red: ccRgbToHsv(1, 0, 0), grey: ccRgbToHsv(0.5, 0.5, 0.5),
  fit: ccContainRect(200, 100, 100, 100),
  bad: ccContainRect(0, 100, 100, 100)}));""")
    assert out["green"]["h"] == pytest.approx(150, abs=1)
    assert out["red"]["h"] == 0 and out["grey"]["s"] == 0
    assert out["fit"] == {"x": 50, "y": 0, "w": 100, "h": 100}
    assert out["bad"] is None


@needs_node
def test_history_note_coalesces_drags():
    out = _node(_fn("ccHistoryNote") + """
const h = {past: [], future: [], last: "[]", lastAt: 0};
const steps = [
  ccHistoryNote(h, "[1]", 10000),   // first edit: push []
  ccHistoryNote(h, "[2]", 10100),   // drag: coalesced
  ccHistoryNote(h, "[2]", 10200),   // no change
  ccHistoryNote(h, "[3]", 12000),   // later edit: push [2]
];
console.log(JSON.stringify({steps, past: h.past,
  last: h.last}));""")
    assert out["steps"] == [True, True, False, True]
    assert out["past"] == ["[]", "[2]"]
    assert out["last"] == "[3]"


def test_wheels_curves_qualifier_ui_wiring():
    for marker in ("ccWheelsPanel", "cc-wheel-puck",
                   "cc-wheel-master", "ccSyncWheels",
                   "ccSyncWheelNumerics", "ccChannelEditor",
                   "cc-curve-tab", "Reset curve",
                   "ccQualifierPanel", "cc-eyedropper",
                   "cc-show-mask", "ccSamplePreviewAt",
                   "ccEyedropperPick", "cc-picking"):
        assert marker in JS or marker in CSS, marker
    # Channel sets: curves RGB/R/G/B, hue-vs sat/lum.
    for label in ('label: "RGB"', 'label: "R"', 'label: "G"',
                  'label: "B"', "Hue vs Sat", "Hue vs Lum"):
        assert label in JS, label
    # Draggable points: pointer drag + dblclick remove, not
    # click-only.
    assert 'canvas.addEventListener("pointerdown"' in JS
    assert 'canvas.addEventListener("dblclick"' in JS
    assert "opts.overlay" in JS  # other channels drawn faint
    # Numeric edits sync the puck; puck/master sync numerics.
    assert "ccSyncWheels(layer);  // puck/master follow" in JS
    # Eyedropper samples the before frame when present and
    # refuses letterbox clicks truthfully.
    assert "letterbox" in JS and "near-grey" in JS
    assert ".cc-wheel{" in CSS and "conic-gradient" in CSS


def test_history_snapshots_ui_wiring():
    for cid in ("cc-undo", "cc-redo", "cc-snapshot",
                "cc-snapshots"):
        assert HTML.count(f'id="{cid}"') == 1, cid
    for marker in ("ccUndo", "ccRedo", "ccTakeSnapshot",
                   "ccCompareSnapshot", "ccRenderHistoryBar",
                   "ccNoteEdit();  // undo/redo capture"):
        assert marker in JS, marker
    # Ctrl+Z / Ctrl+Y in the CC keyboard handler + help overlay.
    assert 'e.key === "z"' in JS and 'e.key === "y"' in JS
    assert "Undo / redo chain edits" in HTML
    # Compare renders without touching the chain; restore is an
    # undoable replace.
    assert "the chain is unchanged" in JS
    assert "Restore" in JS and "undoable" in JS


def test_starter_looks_browser_categories():
    assert "ccPresetCategories" in JS
    assert "starterCats" in JS
    assert "Starter look · " in JS
    assert "preset_categories" in JS
    # Thumbnails still render every preset on the user's frame.
    assert "starter look / stack preset(s) included" in JS
    doc = _read("docs", "COLOR_CORRECTION.md")
    for marker in ("Colour wheels", "Eyedropper from preview",
                   "Anime Clean", "Neon Night", "Mono Ink",
                   "Ctrl+Z"):
        assert marker in doc, marker


def test_version_0_267_0():
    assert _read("VERSION").strip() == "0.307.0"
    assert "## v0.295.0" in _read("CHANGELOG.md")
    assert '__version__ = "0.307.0"' in _read("amvfx", "__init__.py")
    assert '"version": "0.307.0"' in _read(
        "desktop", "package.json")
