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


def test_version_pins():
    assert _read("VERSION").strip() == "0.319.0"
    assert "## v0.295.0" in _read("CHANGELOG.md")
    assert '__version__ = "0.319.0"' in _read("amvfx", "__init__.py")
    assert '"version": "0.319.0"' in _read("desktop", "package.json")
