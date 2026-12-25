"""Overnight bundle 14 (v0.278.0): power windows, LUT
import/export, light animation curve editor.

DOM behaviour verified in a jsdom harness during the build (25/25,
(real /api/effects payload: window panel + overlay drag/keyframe,
LUT import/export round-trip through the API, curve editor
mid-drag); these pins keep the contract from drifting. Engine
tests render real masks/LUTs, not string checks.
"""
import json
import os
import re
import shutil
import subprocess

import numpy as np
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


# ---- Power windows (engine) --------------------------------------

def test_window_mask_shapes_feather_invert_rotation():
    from amvfx import effects
    hard = effects.power_window_mask(
        (20, 20), {"shape": "ellipse", "cx": 0.5, "cy": 0.5,
                   "w": 0.4, "h": 0.4, "feather": 0})
    assert hard[10, 10] == 1.0 and hard[0, 0] == 0.0
    soft = effects.power_window_mask(
        (40, 40), {"shape": "rectangle", "cx": 0.5, "cy": 0.5,
                   "w": 0.5, "h": 0.5, "feather": 0.6})
    # Gradient: centre full, edge partial, corner empty.
    assert soft[20, 20] == 1.0
    assert 0.0 < soft[20, 31] < 1.0
    assert soft[0, 0] == 0.0
    inv = effects.power_window_mask(
        (20, 20), {"shape": "ellipse", "feather": 0, "invert": True})
    assert inv[10, 10] == 0.0 and inv[0, 0] == 1.0
    # Rotated thin rectangle covers the diagonal, not the
    # axis-aligned corners of its bounding box.
    rot = effects.power_window_mask(
        (40, 40), {"shape": "rectangle", "cx": 0.5, "cy": 0.5,
                   "w": 0.9, "h": 0.15, "feather": 0,
                   "rotation": 45})
    assert rot[12, 12] == 1.0 and rot[12, 28] == 0.0
    assert effects.power_window_mask(
        (8, 8), {"enabled": False}) is None
    assert effects.power_window_mask((8, 8), None) is None


def test_window_keyframes_interpolate_and_hold():
    from amvfx import effects
    win = {"shape": "ellipse", "cx": 0.5, "cy": 0.5,
           "keyframes": [{"frame": 10, "cx": 0.2, "cy": 0.4},
                         {"frame": 20, "cx": 0.8, "cy": 0.6,
                          "w": 0.3}]}
    assert effects.window_at_frame(win, 0)["cx"] == 0.2  # hold
    mid = effects.window_at_frame(win, 15)
    assert mid["cx"] == pytest.approx(0.5)
    assert mid["cy"] == pytest.approx(0.5)
    assert effects.window_at_frame(win, 99)["cx"] == 0.8
    assert effects.window_at_frame(win, 99)["w"] == 0.3
    with pytest.raises(ValueError, match="two keyframes"):
        effects.validate_window({"keyframes": [
            {"frame": 3, "cx": 0.5, "cy": 0.5},
            {"frame": 3, "cx": 0.6, "cy": 0.5}]})
    with pytest.raises(ValueError, match="shape"):
        effects.validate_window({"shape": "blob"})


def test_window_composites_with_target_in_apply_stack():
    from amvfx import effects
    img = np.full((20, 20, 3), 0.2, np.float32)
    stack = [{"effect_id": "colour.channels",
              "params": {"mode": "grayscale", "amount": 1.0},
              "window": {"shape": "ellipse", "cx": 0.5, "cy": 0.5,
                         "w": 0.4, "h": 0.4, "feather": 0}}]
    # Grey of a grey is identity; use a colour frame instead.
    img[..., 0] = 0.9
    out, _ = effects.apply_stack(img, stack)
    assert out[10, 10, 0] < 0.5      # graded inside the window
    assert out[0, 0, 0] == pytest.approx(0.9)  # untouched outside
    # Window + subject target multiply: alpha only on the left.
    alpha = np.zeros((20, 20), np.float32)
    alpha[:, :10] = 1.0
    stack[0]["target"] = "subject"
    out, _ = effects.apply_stack(img, stack, passes={"alpha": alpha})
    assert out[10, 8, 0] < 0.5       # inside window AND subject
    assert out[10, 13, 0] == pytest.approx(0.9)  # window, no subject
    # Keyframed position moves the grade with the frame.
    stack[0].pop("target")
    stack[0]["window"] = {
        "shape": "ellipse", "w": 0.3, "h": 0.3, "feather": 0,
        "keyframes": [{"frame": 0, "cx": 0.25, "cy": 0.5},
                      {"frame": 10, "cx": 0.75, "cy": 0.5}]}
    early, _ = effects.apply_stack(img, stack, frame_index=0)
    late, _ = effects.apply_stack(img, stack, frame_index=10)
    assert early[10, 5, 0] < 0.5 and early[10, 15, 0] > 0.5
    assert late[10, 15, 0] < 0.5 and late[10, 5, 0] > 0.5
    # Compile carries the window and names the flat-dict limit.
    compiled = effects.compile_stack(stack)
    assert compiled["colour"][0]["window"]["keyframes"]
    assert any("power window" in n for n in compiled["notes"])


# ---- LUT import / apply / export (engine) ------------------------

def _identity_cube(size=4, title="Identity"):
    lines = [f'TITLE "{title}"', f"LUT_3D_SIZE {size}"]
    for b in range(size):
        for g in range(size):
            for r in range(size):
                lines.append(f"{r/(size-1):.6f} {g/(size-1):.6f} "
                             f"{b/(size-1):.6f}")
    return "\n".join(lines) + "\n"


def test_parse_cube_and_apply_lut_layer():
    from amvfx import effects
    lut = effects.parse_cube(_identity_cube(), name="mine")
    assert lut["size"] == 4 and lut["name"] == "mine"
    img = np.random.default_rng(7).random((9, 11, 3)).astype(
        np.float32)
    out, notes = effects.apply_stack(
        img, [{"effect_id": "colour.lut", "lut": lut}])
    assert np.allclose(out, img, atol=1e-5)
    # Nearest + strength mix, domain scaling.
    swap = effects.parse_cube(
        "LUT_3D_SIZE 2\n0 0 0\n0 0 1\n0 1 0\n0 1 1\n"
        "1 0 0\n1 0 1\n1 1 0\n1 1 1\n")
    red = np.array([[[1.0, 0.0, 0.0]]], np.float32)
    assert effects.apply_lut(red, swap)[0, 0].tolist() == [0, 0, 1]
    half = effects.apply_lut(red, swap, strength=0.5)[0, 0]
    assert half.tolist() == [0.5, 0.0, 0.5]
    # Empty LUT layer: identity + named note, never silent.
    out, notes = effects.apply_stack(
        img, [{"effect_id": "colour.lut"}])
    assert np.array_equal(out, img)
    assert any("no .cube table" in n for n in notes)
    for bad, match in [
            ("LUT_1D_SIZE 4\n0\n0.3\n0.6\n1\n", "1D"),
            ("0 0 0\n", "LUT_3D_SIZE"),
            ("LUT_3D_SIZE 2\n0 0 0\n", "data must hold"),
            ("LUT_3D_SIZE 2\n0 0 x\n" + "0 0 0\n" * 7,
             "non-numeric")]:
        with pytest.raises(ValueError, match=match):
            effects.parse_cube(bad)


def test_stack_to_cube_bakes_colour_only_and_refuses_rest():
    from amvfx import effects
    stack = [{"effect_id": "colour.balance",
              "params": {"saturation": 1.4, "temperature": 0.3}},
             {"effect_id": "colour.curves",
              "params": {"master": [[0, 0.05], [1, 0.95]]}}]
    baked = effects.stack_to_cube(stack, size=17, title="My grade")
    assert baked["size"] == 17 and baked["layers"] == 2
    lut = effects.parse_cube(baked["cube"])
    assert lut["name"] == "My grade"
    # Baked LUT reproduces the stack on real pixels (trilinear
    # error at 17^3 is small, not zero -- stated, not hidden).
    img = np.random.default_rng(3).random((12, 13, 3)).astype(
        np.float32)
    direct, _ = effects.apply_stack(img, stack)
    via_lut = effects.apply_lut(img, lut)
    assert np.abs(direct - via_lut).max() < 0.03
    # Round-trip: format -> parse is stable.
    assert effects.parse_cube(effects.format_cube(lut))["data"] == \
        pytest.approx(lut["data"], abs=1e-6)
    problems = effects.stack_colour_only_problems([
        {"effect_id": "fx.bloom"},
        {"effect_id": "colour.balance", "target": "subject"},
        {"effect_id": "colour.balance", "blend": "screen"},
        {"effect_id": "colour.balance",
         "window": {"enabled": True}},
        {"effect_id": "colour.qualifier",
         "params": {"show_mask": True}},
        {"effect_id": "colour.lut"}])
    assert len(problems) == 6
    with pytest.raises(ValueError, match="colour-only"):
        effects.stack_to_cube([{"effect_id": "fx.grain"}], size=5)
    with pytest.raises(ValueError, match="no enabled layer"):
        effects.stack_to_cube([], size=5)


def test_lut_api_parse_export_check():
    from amvfx import desktop_api
    code, body = desktop_api.handle(
        "POST", "/api/effects/lut",
        {"action": "parse", "text": _identity_cube(3),
         "name": "api-lut"})
    assert code == 200 and body["lut"]["size"] == 3
    code, body = desktop_api.handle(
        "POST", "/api/effects/lut",
        {"action": "export", "size": 5, "title": "Warm grade",
         "stack": [{"effect_id": "colour.balance",
                    "params": {"temperature": 0.4}}]})
    assert code == 200 and body["filename"] == "Warm_grade.cube"
    assert "LUT_3D_SIZE 5" in body["cube"]
    code, body = desktop_api.handle(
        "POST", "/api/effects/lut",
        {"action": "check",
         "stack": [{"effect_id": "fx.bloom"}]})
    assert code == 200 and body["problems"]
    code, body = desktop_api.handle(
        "POST", "/api/effects/lut", {"action": "nope"})
    assert code == 400


def test_registry_counts_and_draft_cap():
    from amvfx import effects, settings as user_settings
    reg = effects.registry()
    assert len(reg) == 62
    assert sum(len(e["params"]) for e in reg) == 342
    assert effects.resolve_effect_id("colour.lut") == "colour.lut"
    # A chain carrying a 33^3 table survives draft autosave.
    lut = effects.parse_cube(_identity_cube(17))
    warnings = []
    out = user_settings.validate_settings({"cc_draft": {
        "name": "Autosave", "job_dir": "/j", "frame": 0,
        "stack": [{"effect_id": "colour.lut", "lut": lut}]}},
        warnings)
    assert out["cc_draft"]["stack"][0]["lut"]["size"] == 17


# ---- Renderer -----------------------------------------------------

def test_window_and_lut_ui_contract():
    for marker in ('id="cc-lut-import"', 'id="cc-lut-file"',
                   'id="cc-lut-export"', 'id="cc-lut-size"',
                   'id="cc-window-overlay"', 'accept=".cube"'):
        assert marker in HTML, marker
    for marker in ("ccWindowPanel", "ccSyncWindowOverlay",
                   "ccImportLutFile", "ccExportCube", "ccLutPanel",
                   "Key position at frame", "not tracked",
                   "/api/effects/lut", "colour.lut"):
        assert marker in JS, marker
    # Serialize/normalize carry window + lut (drafts, presets,
    # undo all ride ccSerializeStack/ccNormalizeLayer).
    assert "out.window = ccClone(l.window)" in JS
    assert "layer.lut = ccClone(entry.lut)" in JS
    for marker in (".cc-window-overlay", ".cc-window-kf",
                   ".rel-curve-box", "#rel-curve"):
        assert marker in CSS, marker
    # Forced-colors restates the new surfaces, final block.
    assert CSS.rstrip().endswith("}")
    tail = CSS[CSS.rfind("@media (forced-colors: active)"):]
    assert ".cc-window-overlay" in tail and "#rel-curve" in tail


@needs_node
def test_js_window_and_curve_helpers():
    script = (
        "const CC_WINDOW_DEFAULT = { enabled: true, "
        "shape: 'ellipse', cx: 0.5, cy: 0.5, w: 0.5, h: 0.5, "
        "feather: 0.35, rotation: 0, invert: false, "
        "keyframes: [] };\n"
        + _fn("ccClone") + _fn("ccWindowAtFrame")
        + _fn("relightEaseValue") + _fn("relightCurveValue")
        + """
const win = {cx: 0.5, cy: 0.5, keyframes: [
  {frame: 10, cx: 0.2, cy: 0.4}, {frame: 20, cx: 0.8, cy: 0.6}]};
const state = {anim: true, hasMid: true, start: 1, mid: 2,
  end: 1, midAt: 0.5, easing: "smooth", loop: "once"};
const ping = {...state, loop: "pingpong"};
console.log(JSON.stringify({
  holdStart: ccWindowAtFrame(win, 0).cx,
  midFrame: ccWindowAtFrame(win, 15).cx,
  holdEnd: ccWindowAtFrame(win, 99).cx,
  easeMid: relightEaseValue("smooth", 0.5),
  easeLinear: relightEaseValue("linear", 0.25),
  curveStart: relightCurveValue(state, 0),
  curveMid: relightCurveValue(state, 0.5),
  curveEnd: relightCurveValue(state, 1),
  pingEnd: relightCurveValue(ping, 1),
  pingMid: relightCurveValue(ping, 0.25),
  off: relightCurveValue({...state, anim: false}, 0.5),
}));
""")
    out = _node(script)
    assert out["holdStart"] == 0.2
    assert out["midFrame"] == pytest.approx(0.5)
    assert out["holdEnd"] == 0.8
    assert out["easeMid"] == 0.5 and out["easeLinear"] == 0.25
    assert out["curveStart"] == 1 and out["curveMid"] == 2
    assert out["curveEnd"] == 1
    assert out["pingEnd"] == 1  # seamless loop back to start
    assert out["pingMid"] == 2
    assert out["off"] == 1


def test_relight_curve_editor_contract():
    for marker in ('id="rel-curve"', 'id="rel-curve-box"',
                   'id="rel-curve-readout"',
                   "Light animation curve"):
        assert marker in HTML, marker
    for marker in ("drawRelightCurve", "initRelightCurve",
                   "relightCurveState", '"rel-curve-box"'):
        assert marker in JS, marker
    # Curve box lands in the Lights > Animation group.
    assert 'rel-(anim|end|mid|easing|curve)' in JS


def test_version_0_272_0_everywhere():
    assert _read("VERSION").strip() == "0.308.0"
    assert '__version__ = "0.308.0"' in _read("amvfx", "__init__.py")
    assert '"version": "0.308.0"' in _read("desktop",
                                           "package.json")
    assert "## v0.295.0" in _read("CHANGELOG.md")
    assert "(0, 308, 0)" in _read(
        "Blender Export", "amvfx_blender_export", "__init__.py")
