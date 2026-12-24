"""Overnight bundle 17 (v0.278.0): timeline transitions /
markers / ripple trim, CC group layers + copy/paste grade
between jobs, Stage multi-character staging.

DOM behaviour verified in a jsdom harness during the build
(29/29, real /api/effects payload); these pins keep the contract
from drifting. Engine tests exercise the real timeline /
effects / stage compositors, not string checks.
"""
import os

import numpy as np
import pytest

ROOT = os.path.join(os.path.dirname(__file__), "..")


def _read(*parts):
    with open(os.path.join(ROOT, *parts)) as fh:
        return fh.read()


HTML = _read("desktop", "renderer", "index.html")
JS = _read("desktop", "renderer", "app.js")
CSS = _read("desktop", "renderer", "styles.css")


def _timeline():
    from amvfx import timeline as T
    return {
        "kind": "amvfx-timeline", "schema": 1, "name": "t",
        "job_dir": "", "fps": 24, "frames": 100, "width": 4,
        "height": 4, "scene_cuts": [50], "markers": [],
        "layers": [
            T.new_layer("a", "A", "source", 50),
            T.new_layer("b", "B", "source", 50, start_frame=50),
        ],
        "lights": [], "ambient": {}, "relight_settings": {},
        "warnings": [], "missing": [],
    }


# ---- Timeline transitions --------------------------------------

def test_cross_dissolve_blends_between_clips():
    from amvfx import timeline as T
    tl, info = T.apply_transition(
        _timeline(), "b", "cross_dissolve", 10)
    # Outgoing clip extended under the transition.
    assert info["extended"] == "a"
    assert tl["layers"][0]["duration_frames"] == 60
    imgs = {"a": np.zeros((4, 4, 3), np.float32),
            "b": np.ones((4, 4, 3), np.float32)}
    means = [float(T.composite_timeline(
        tl, f, layer_images=imgs).mean())
        for f in (49, 50, 54, 59, 60)]
    assert means[0] == 0.0
    assert 0 < means[1] < means[2] < means[3] < 1.0
    assert means[4] == 1.0
    assert T.validate_timeline(tl)["ok"]


def test_dip_to_black_and_white():
    from amvfx import timeline as T
    imgs = {"a": np.full((4, 4, 3), 0.8, np.float32),
            "b": np.full((4, 4, 3), 0.2, np.float32)}
    tl, _ = T.apply_transition(
        _timeline(), "b", "dip_to_black", 10)
    # First half: A dips toward black, B still out.
    early = float(T.composite_timeline(
        tl, 52, layer_images=imgs).mean())
    mid = float(T.composite_timeline(
        tl, 54, layer_images=imgs).mean())
    late = float(T.composite_timeline(
        tl, 58, layer_images=imgs).mean())
    assert 0.8 > early > mid
    assert mid < 0.2  # through black, below both clips
    assert late == pytest.approx(0.2, abs=0.05)
    tl, _ = T.apply_transition(
        _timeline(), "b", "dip_to_white", 10)
    mid = float(T.composite_timeline(
        tl, 54, layer_images=imgs).mean())
    assert mid > 0.8  # through white, above both clips


def test_transition_validation_and_split_clears():
    from amvfx import timeline as T
    with pytest.raises(ValueError):
        T.apply_transition(_timeline(), "b", "wipe", 10)
    with pytest.raises(ValueError):
        T.apply_transition(_timeline(), "b",
                           "cross_dissolve", 99)
    tl, info = T.apply_transition(
        _timeline(), "b", "cross_dissolve", 10,
        extend_previous=False)
    assert info["extended"] is None
    assert "fades from" in info["note"]
    split = T.split_layer(tl, "b", 70)
    right = split["layers"][-1]
    assert right["transition_in"] is None
    bad = _timeline()
    bad["layers"][1]["transition_in"] = {
        "type": "spin", "duration_frames": 5}
    assert not T.validate_timeline(bad)["ok"]


# ---- Markers + ripple trim --------------------------------------

def test_markers_add_delete_validate():
    from amvfx import timeline as T
    tl = T.add_marker(_timeline(), 60, "Beat")
    tl = T.add_marker(tl, 10)
    assert [m["frame"] for m in tl["markers"]] == [10, 60]
    assert tl["markers"][1]["name"] == "Beat"
    tl = T.delete_marker(tl, tl["markers"][1]["id"])
    assert len(tl["markers"]) == 1
    with pytest.raises(ValueError):
        T.add_marker(tl, 100)  # outside the timeline
    with pytest.raises(ValueError):
        T.delete_marker(tl, "nope")
    bad = _timeline()
    bad["markers"] = [{"id": "m", "frame": -1, "name": "x"}]
    assert not T.validate_timeline(bad)["ok"]


def test_ripple_trim_tail_shifts_downstream():
    from amvfx import timeline as T
    tl = T.add_marker(_timeline(), 80, "Beat")
    tl["layers"][1]["keyframes"] = [
        {"frame": 60, "property": "opacity", "value": 50}]
    out = T.ripple_trim(tl, "a", delta_frames=-10)
    assert out["frames"] == 90
    a, b = out["layers"]
    assert (a["duration_frames"], b["start_frame"]) == (40, 40)
    assert b["keyframes"][0]["frame"] == 50
    assert out["markers"][0]["frame"] == 70
    assert out["scene_cuts"] == [40]
    assert T.validate_timeline(out)["ok"]
    # Input untouched.
    assert tl["frames"] == 100


def test_ripple_trim_head_and_transition_overlap():
    from amvfx import timeline as T
    out = T.ripple_trim(_timeline(), "b", edge="head",
                        delta_frames=-10)
    b = out["layers"][1]
    assert (b["start_frame"], b["in_frame"],
            b["duration_frames"]) == (50, 10, 40)
    assert out["frames"] == 90
    with pytest.raises(ValueError):
        T.ripple_trim(_timeline(), "b", edge="head",
                      delta_frames=10)  # no earlier handle
    with pytest.raises(ValueError):
        T.ripple_trim(_timeline(), "a", delta_frames=-50)
    # A clip overlapping only for its transition is downstream.
    tl, _ = T.apply_transition(
        _timeline(), "b", "cross_dissolve", 10)
    out = T.ripple_trim(tl, "a", delta_frames=-10)
    assert out["layers"][1]["start_frame"] == 40
    assert out["frames"] == 90
    assert T.validate_timeline(out)["ok"]


# ---- CC group layers ---------------------------------------------

def _group_stack(**group_kw):
    group = {"uid": "g1", "group": True, "name": "Warm",
             "children": [
                 {"uid": "a", "effect_id": "colour.exposure",
                  "params": {"exposure": 2.0}}]}
    group.update(group_kw)
    return [group]


def test_group_renders_as_folder():
    from amvfx import effects
    img = np.full((8, 8, 3), 0.4, np.float32)
    grouped, _ = effects.apply_stack(
        img, _group_stack(opacity=0.5))
    flat, _ = effects.apply_stack(img, [
        {"uid": "a", "effect_id": "colour.exposure",
         "opacity": 0.5, "params": {"exposure": 2.0}}])
    assert np.allclose(grouped, flat)
    bypassed, _ = effects.apply_stack(
        img, _group_stack(enabled=False))
    assert np.allclose(bypassed, img)
    nested = [{"uid": "outer", "group": True, "name": "O",
               "children": _group_stack()}]
    out, _ = effects.apply_stack(img, nested)
    assert out.mean() > img.mean()
    assert [e["uid"] for e in effects.flatten_stack(nested)] \
        == ["a"]


def test_group_validation_compile_and_lut():
    from amvfx import effects
    with pytest.raises(ValueError):
        effects.validate_stack([{"group": True,
                                 "children": "nope"}])
    with pytest.raises(ValueError):
        effects.validate_stack([{
            "group": True, "uid": "x",
            "children": [{"uid": "x",
                          "effect_id": "colour.exposure"}]}])
    deep = {"group": True, "children": []}
    for _ in range(5):
        deep = {"group": True, "children": [deep]}
    with pytest.raises(ValueError):
        effects.validate_stack([deep])
    compiled = effects.compile_stack(_group_stack(opacity=0.5))
    assert any("folder opacity" in n
               for n in compiled["notes"])
    assert effects.stack_colour_only_problems(
        _group_stack()) == []
    assert effects.stack_to_cube(
        _group_stack(), size=5)["layers"] == 1
    problems = effects.stack_colour_only_problems(
        _group_stack(blend="multiply"))
    assert any("Group" in p or "Warm" in p for p in problems)


# ---- Stage multi-character ---------------------------------------

def _placed(color, cx):
    rgb = np.zeros((40, 60, 3), np.float32)
    alpha = np.zeros((40, 60), np.float32)
    rgb[10:35, cx - 8:cx + 8] = color
    alpha[10:35, cx - 8:cx + 8] = 1
    return rgb, alpha


def test_composite_multi_depth_order():
    from amvfx import character_stage as cs
    plate = np.full((40, 60, 3), 0.2, np.float32)
    red, ra = _placed((1, 0, 0), 28)
    blue, ba = _placed((0, 0, 1), 36)
    out = cs.composite_multi([
        {"name": "Red", "rgb": red, "alpha": ra,
         "depth_order": 0},
        {"name": "Blue", "rgb": blue, "alpha": ba,
         "depth_order": 1}],
        plate, rim_strength=0, shadow_opacity=0)
    assert [d["name"] for d in out["draw_order"]] == \
        ["Red", "Blue"]
    assert list(out["image"][20, 32]) == [0, 0, 1]  # overlap
    out = cs.composite_multi([
        {"name": "Red", "rgb": red, "alpha": ra,
         "depth_order": 5},
        {"name": "Blue", "rgb": blue, "alpha": ba,
         "depth_order": 1}],
        plate, rim_strength=0, shadow_opacity=0)
    assert list(out["image"][20, 32]) == [1, 0, 0]
    with pytest.raises(ValueError):
        cs.composite_multi([], plate)
    with pytest.raises(ValueError):
        cs.composite_multi(
            [{"rgb": red, "alpha": ra,
              "depth_order": "front"}], plate)


def test_stage_api_multi_character(tmp_path):
    from amvfx import desktop_api, io_utils
    plate = np.full((60, 90, 3), 0.2, np.float32)
    io_utils.save_png(str(tmp_path / "plate.png"), plate)
    for name, color in (("red", (1, 0, 0)),
                        ("blue", (0, 0, 1))):
        img = np.zeros((40, 20, 4), np.float32)
        img[..., :3] = color
        img[..., 3] = 1
        io_utils.save_png(str(tmp_path / f"{name}.png"), img)
    status, result = desktop_api.handle("POST", "/api/stage", {
        "character": str(tmp_path / "red.png"),
        "plate": str(tmp_path / "plate.png"),
        "center_x": 0.45, "depth_order": 0,
        "shadow_opacity": 0, "rim_strength": 0,
        "characters": [{
            "character": str(tmp_path / "blue.png"),
            "name": "Blue", "center_x": 0.55,
            "depth_order": 1}]})
    assert status == 200, result
    assert [c["name"] for c in result["characters"]] == \
        ["Character 1", "Blue"]
    img = io_utils.load_image(result["path"])
    assert list(img[30, 45]) == [0, 0, 1]
    status, result = desktop_api.handle("POST", "/api/stage", {
        "character": str(tmp_path / "red.png"),
        "plate": str(tmp_path / "plate.png"),
        "characters": [{"character": ""}]})
    assert status == 400
    assert "character 2" in result["error"]


# ---- UI contract --------------------------------------------------

def test_timeline_ui_contract():
    for marker in ("addTimelineMarker", "gotoTimelineMarker",
                   "applyTimelineTransition",
                   "rippleTimelineTrim", "rel-tl-marker-add",
                   "rel-tl-transition", "rel-tl-ripple-apply",
                   "tl-marker-chip", "tl-transition-",
                   "Alt = ripple"):
        assert marker in JS, marker
    assert ".tl-marker-chip" in CSS
    assert ".tl-transition-cross_dissolve" in CSS


def test_cc_group_and_grade_ui_contract():
    for marker in ('id="cc-group"', 'id="cc-copy-grade"',
                   'id="cc-paste-grade"'):
        assert marker in HTML, marker
    for marker in ("ccGroupSelected", "ccUngroupSelected",
                   "ccMoveLayerIntoGroup", "ccRemoveFromGroup",
                   "ccCopyGrade", "ccPasteGrade",
                   "amvfx-grade", "ccRenderGroupCard",
                   "Move layer into this group"):
        assert marker in JS, marker
    assert ".cc-group-children" in CSS


def test_stage_multi_ui_contract():
    for marker in ('id="stage-add-character"',
                   'id="stage-extras"',
                   'id="stage-depth-order"'):
        assert marker in HTML, marker
    for marker in ("addStageCharacter", "collectStageExtras",
                   "renderStageExtras", "back-to-front"):
        assert marker in JS, marker
    assert ".stage-extra-row" in CSS
    # Walls: new rows wrap; forced-colors restates them in the
    # final stylesheet block.
    assert "flex-wrap:wrap" in CSS
    tail = CSS[CSS.rindex("@media (forced-colors: active)"):]
    for marker in (".tl-marker-chip", ".stage-extra-row",
                   ".cc-group", ".tl-transition"):
        assert marker in tail, marker


def test_version_bundle17():
    assert _read("VERSION").strip() == "0.305.0"
    assert '__version__ = "0.305.0"' in _read(
        "amvfx", "__init__.py")
    assert '"version": "0.305.0"' in _read(
        "desktop", "package.json")
    assert "v0.295.0" in _read("CHANGELOG.md")
