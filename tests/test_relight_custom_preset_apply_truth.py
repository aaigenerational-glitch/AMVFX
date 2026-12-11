"""Relight custom-preset save/apply truth (v0.170.0).

"Save preset" used to run a full relight render: it demanded a job
folder and a valid CRF, overwrote the job's relit output, and if the
render failed the preset was never saved -- even though a direct
save API existed.  Worse, a saved custom preset could not be applied
anywhere: its card offered only Export/Delete, and the relight job
resolved preset names against built-ins only, so applying one by
name raised "unknown relight preset".
"""
import os

import numpy as np
import pytest

from amvfx import desktop_api, io_utils, settings as user_settings

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JS = open(os.path.join(ROOT, "desktop/renderer/app.js")).read()


@pytest.fixture()
def user_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("AMVFX_USER_DIR", str(tmp_path / "user"))
    return tmp_path / "user"


def test_direct_save_normalizes_settings_and_reports_adjustments(user_dir):
    code, payload = desktop_api.handle(
        "POST", "/api/custom-preset",
        {"name": "My Look",
         "settings": {"cel_steps": 999, "style": "bogus",
                      "exposure": 9999,
                      "key": {"azimuth": 123}}})
    assert code == 200 and payload["saved"] == "My Look"
    stored = user_settings.load_custom_presets()["My Look"]
    # Stored form is the normalized renderable settings (same shape a
    # render-save stored), not the raw slider dict.
    assert stored["cel_steps"] != 999
    assert stored["lights"], "canonical lights present"
    key = [l for l in stored["lights"] if l["name"] == "key"][0]
    assert key["azimuth"] == 123
    assert payload["adjustments"], "clamped fields are named"


def test_custom_preset_applies_by_name_in_relight_job(user_dir, tmp_path):
    user_settings.save_custom_preset(
        "My Look", {"cel_steps": 2, "key": {"azimuth": 200}})
    job = tmp_path / "job"
    src = np.full((24, 24, 3), 0.6, np.float32)
    io_utils.save_png(str(job / "source" / "frame_0000.png"), src)
    code, payload = desktop_api.handle(
        "POST", "/api/relight",
        {"job_dir": str(job), "preset": "My Look"})
    assert code == 200, payload
    assert payload["frames"] == 1
    assert payload["preset"] == "My Look"
    assert payload["settings"]["cel_steps"] == 2
    assert (job / "relit" / "frame_0000.png").exists()


def test_unknown_preset_still_errors_by_name(user_dir, tmp_path):
    job = tmp_path / "job"
    src = np.full((24, 24, 3), 0.6, np.float32)
    io_utils.save_png(str(job / "source" / "frame_0000.png"), src)
    code, payload = desktop_api.handle(
        "POST", "/api/relight",
        {"job_dir": str(job), "preset": "No Such Preset"})
    assert code != 200
    assert "No Such Preset" in str(payload)


def test_save_preset_button_saves_directly_without_rendering():
    handler = JS.split('$("rel-save-custom")')[1].split("// ---- updates")[0]
    assert '"/api/custom-preset"' in handler
    assert "sliderSettings()" in handler
    assert "renderRelight" not in handler
    # Replacement is confirmed before the direct save, like render.
    assert "confirmReplaceCustom" in handler


def test_custom_preset_card_can_apply_in_relight():
    assert "data-use-custom" in JS
    assert "Use in Relight" in JS
