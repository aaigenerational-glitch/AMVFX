"""Overnight bundle 10 (v0.278.0): Relight Studio depth,
Generate pass/speed/preflight, Stage pickers/compare.

DOM behaviour was verified in a jsdom harness during the build
(57/57 with the real /api/status preset payload: pass cards
toggle/persist/defaults, speed cards, preflight checklist from
a probe report, look category/search/filter, labelled handles,
inspector sync incl. cone truth, timeline zoom/ruler, scope
graticules, stage picker previews + before/split/shadow
compare); these pins keep the contract from drifting.
"""
import json
import os
import re
import shutil
import subprocess

import numpy as np
import pytest

from amvfx import desktop_api, relight, settings
from amvfx.pipeline import ALL_PASSES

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


def test_relight_preset_categories_and_descriptions():
    assert set(relight.PRESET_CATEGORIES) == set(relight.PRESETS)
    assert set(relight.PRESET_DESCRIPTIONS) == set(relight.PRESETS)
    assert set(relight.PRESET_CATEGORIES.values()) == {
        "Clean", "Daylight", "Warm", "Night", "Genre",
        "Stage", "Neon"}
    for name in relight.preset_names():
        assert relight.preset_category(name)
        assert len(relight.preset_description(name)) > 20
    with pytest.raises(ValueError):
        relight.preset_category("nope")
    api = _read("amvfx", "desktop_api.py")
    assert '"category": relight.preset_category(n)' in api
    assert '"description":' in api


def test_passes_setting_validation():
    assert list(settings.PASS_NAMES) == ALL_PASSES
    assert settings.DEFAULT_SETTINGS["passes"] == []
    out = settings.validate_settings(
        {"passes": ["depth", "depth", "bogus", 3, "alpha"]})
    assert out["passes"] == ["depth", "alpha"]
    warnings = []
    out = settings.validate_settings({"passes": "depth"}, warnings)
    assert out["passes"] == []  # [] = profile defaults
    assert warnings and "profile defaults" in warnings[0]


def test_generate_persist_passes_only_when_explicit(
        tmp_path, monkeypatch):
    monkeypatch.setenv("AMVFX_USER_DIR", str(tmp_path))
    om = {"exr_companion": False, "image_format": "png",
          "video_container": "mp4", "video_codec": "h264"}
    nums = {"video_crf": 18, "export_fps": 0, "max_width": 0,
            "alpha_size": 0, "depth_size": 0, "marigold_steps": 0}
    saved = desktop_api._persist_generate_settings(
        "lite", "sequence", om, nums,
        {"speed_profile": "balanced",
         "passes": ["source", "depth"]})
    assert saved["passes"] == ["source", "depth"]
    # Omitted passes = profile defaults for that job; it must
    # not freeze the resolved list over the standing selection.
    saved = desktop_api._persist_generate_settings(
        "gpu", "sequence", om, nums,
        {"speed_profile": "balanced"})
    assert saved["passes"] == ["source", "depth"]


def test_stage_preview_returns_plate_and_shadow(
        tmp_path, monkeypatch):
    monkeypatch.setenv("AMVFX_USER_DIR", str(tmp_path / "user"))
    from amvfx import io_utils
    char = np.zeros((40, 30, 4), np.float32)
    char[8:36, 10:20] = (1.0, 0.4, 0.6, 1.0)
    plate = np.tile(np.linspace(0.1, 0.5, 60, dtype=np.float32),
                    (48, 1))
    plate = np.dstack([plate, plate * 0.8, plate * 1.2])
    char_path = tmp_path / "char.png"
    plate_path = tmp_path / "plate.png"
    io_utils.save_png(str(char_path), char)
    io_utils.save_png(str(plate_path), plate)
    result = desktop_api.stage_preview(
        {"character": str(char_path), "plate": str(plate_path)})
    for key in ("path", "shadow_path", "plate_path"):
        assert os.path.isfile(result[key]), key
    composite = io_utils.load_image(result["path"])
    before = io_utils.load_image(result["plate_path"])
    # Before frame is the plate as composited on: same canvas,
    # so the split compare lines up pixel for pixel.
    assert before.shape == composite.shape
    assert not np.allclose(before, composite)


@needs_node
def test_preflight_items_builder():
    cards = re.search(r"const PASS_CARDS = \[.*?\n\];", JS, re.S)
    assert cards
    out = _node(cards.group(0) + """
const GPU_ONLY_PASS_IDS = PASS_CARDS
  .filter((c) => c.profile === "gpu").map((c) => c.id);
""" + _fn("fmtBytes") + _fn("preflightItems") + """
const empty = preflightItems({phase: "empty",
  passes: ["source"], profile: "lite"});
const ok = preflightItems({phase: "ok", name: "clip.mp4",
  passes: ["source", "basecolor"], profile: "lite",
  outputMode: "sequence", speedProfile: "balanced",
  report: {errors: [], warnings: ["careful"],
    info: {resolution: [1280, 720], kind: "video", fps: 24,
      frames_estimate: 240, speed_profile: "balanced",
      output_preview: {output_dir: "/tmp/clip_amvfx",
        mode: "sequence",
        example_files: ["source/frame_0000.png"]},
      output_estimate_bytes: 50000000,
      disk_free_bytes: 10000000,
      devices: {onnx: {provider: "CPU", device: "cpu"},
        torch: {device: "cpu"}},
      time_estimates: {balanced: 120}}}});
const bad = preflightItems({phase: "invalid",
  message: "fix CRF", passes: [], profile: "lite"});
console.log(JSON.stringify({empty, ok, bad}));""")
    assert out["empty"][0]["status"] == "pending"
    texts = [i["text"] for i in out["ok"]]
    assert any("switches lite" in t for t in texts)
    assert any(t.startswith("Disk:") for t in texts)
    # Estimate exceeds free space: warn, never a green tick.
    disk = [i for i in out["ok"] if i["text"].startswith("Disk:")]
    assert disk[0]["status"] == "warn"
    assert any(i["status"] == "warn" and i["text"] == "careful"
               for i in out["ok"])
    assert out["ok"][-1]["text"].startswith("Ready")
    assert out["bad"][0]["status"] == "error"


@needs_node
def test_speed_work_index_and_timeline_ruler_step():
    profiles = re.search(
        r"const SPEED_PROFILES = \{.*?\}\s*\};", JS, re.S)
    assert profiles
    out = _node(profiles.group(0) + _fn("speedWorkIndex") +
                _fn("timelineRulerStep") + """
console.log(JSON.stringify({
  ultra: speedWorkIndex("ultra"),
  balanced: speedWorkIndex("balanced"),
  quality: speedWorkIndex("quality"),
  steps: [timelineRulerStep(240, 1), timelineRulerStep(240, 6),
          timelineRulerStep(24, 1), timelineRulerStep(10000, 1)],
}));""")
    assert out["balanced"] == pytest.approx(1.0)
    assert out["ultra"] < out["balanced"] < out["quality"]
    assert out["steps"] == [20, 5, 2, 1000]


@needs_node
def test_scope_vector_targets_and_handle_clamp():
    out = _node(_fn("scopeVectorTarget") +
                _fn("lightHandlePos") + """
console.log(JSON.stringify({
  r: scopeVectorTarget(1, 0, 0), g: scopeVectorTarget(0, 1, 0),
  b: scopeVectorTarget(0, 0, 1), grey: scopeVectorTarget(.5, .5, .5),
  edge: lightHandlePos(0, 90, 21),
  mid: lightHandlePos(180, 15, 17),
}));""")
    # Grey plots dead centre; primaries land in their quadrants
    # under the engine's Cb/Cr projection (Cr up).
    assert out["grey"] == {"x": 0.5, "y": 0.5}
    assert out["r"]["y"] < 0.1 and out["r"]["x"] < 0.5
    assert out["g"]["y"] > 0.9 and out["g"]["x"] < 0.5
    assert out["b"]["x"] > 0.9
    assert out["edge"]["left"].startswith("clamp(21px, 0%")
    assert "50%" in out["mid"]["left"]


def test_generate_ui_contract():
    for marker in ('id="gen-pass-cards"', 'id="gen-pass-defaults"',
                   'id="gen-speed-compare"',
                   'id="gen-preflight-list"'):
        assert marker in HTML, marker
    # Explicit selection rides payloads; defaults omit passes.
    assert JS.count("...(genPassSelection") == 2
    assert "passes: genPassSelection ? [...genPassSelection] : []" \
        in JS
    assert "function renderPassCards()" in JS
    assert "function renderSpeedCompare()" in JS
    assert "function renderPreflightChecklist(state)" in JS
    assert "markPreflightStale()" in JS
    # Schematic thumbs are labelled as schematics, not the clip.
    assert "Thumbnails are schematics" in HTML


def test_relight_ui_contract():
    for marker in ("rel-look-search", "rel-look-cats",
                   "applyLookFilter", "renderLookCategoryChips",
                   "light-handle-label", "selectLight",
                   "rel-selected-light", "rel-le-cone-hint",
                   "rel-tl-zoom", "setTimelineZoom",
                   "rel-timeline-zoom", "drawScopeGraticule",
                   "scopeVectorTarget"):
        assert marker in JS or marker in HTML, marker
    # Stale-object keyboard bug: handles look the light up fresh.
    assert "btn.dataset.lightName);\n        if (!light) return;" \
        in JS
    # Cone truth: disabled unless spot.
    assert 'light.kind === "spot"' in JS


def test_stage_ui_contract():
    for marker in ('id="stage-char-preview-img"',
                   'id="stage-plate-preview-img"',
                   'id="stage-plate-job"',
                   'data-stage-compare="shadow"',
                   'data-stage-compare="split"',
                   'id="stage-before-img"',
                   'id="stage-shadow-img"',
                   'id="stage-split"'):
        assert marker in HTML, marker
    for marker in ("refreshStagePickerPreview",
                   "applyStageCompare", "stageCompareReady",
                   "r.plate_path", "r.shadow_path"):
        assert marker in JS, marker


def test_wall_and_overlap_css():
    # Toolbars scroll on one row instead of wrapping into the
    # preview; timeline lanes scroll under zoom.
    assert ".studio-toolbar{flex-wrap:nowrap" in CSS
    assert ".studio-toolbar label.check{flex:1 1 150px" in CSS
    assert ".tl-scroll{overflow-x:auto" in CSS
    assert ".light-handle.label-left" in CSS
    assert ".gen-pass-cards{display:grid" in CSS
    assert ".stage-picker-previews{display:grid" in CSS
    assert "@media (max-width:720px)" in CSS


def test_version_pins():
    assert _read("VERSION").strip() == "0.308.0"
    assert "## v0.295.0" in _read("CHANGELOG.md")
    assert '__version__ = "0.308.0"' in _read("amvfx", "__init__.py")
    assert '"version": "0.308.0"' in _read("desktop", "package.json")
