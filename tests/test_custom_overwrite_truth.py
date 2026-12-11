"""Custom preset/look overwrite truth (v0.163.0).

Regressions: saving or importing a custom preset/look under an
existing name (case-insensitive) silently replaced the kept-forever
item -- the desktop just said "Saved"/"Imported". Worse, a filled
Relight custom-name field overwrote that preset on every Render,
not only on Save preset, with nothing in the status line. The API
now reports saved/replaced by stored name, and the desktop confirms
a replacement by name before save/import/render.
"""
import os

import pytest

from amvfx import desktop_api, settings as user_settings

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JS = open(os.path.join(ROOT, "desktop/renderer/app.js")).read()


@pytest.fixture()
def user_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("AMVFX_USER_DIR", str(tmp_path / "user"))
    return tmp_path / "user"


def test_existing_name_lookup_cleaned_case_insensitive(user_dir):
    user_settings.save_custom_preset("My  Look", {"cel_steps": 3})
    assert user_settings.existing_custom_preset_name(
        " my look ") == "My Look"
    assert user_settings.existing_custom_preset_name("Other") is None
    assert user_settings.existing_custom_preset_name(None) is None
    assert user_settings.existing_custom_preset_name(42) is None
    user_settings.save_custom_look({"name": "My Grade"})
    assert user_settings.existing_custom_look_name(
        "MY  GRADE") == "My Grade"
    assert user_settings.existing_custom_look_name("") is None


def test_api_preset_save_and_import_report_replaced(user_dir):
    code, payload = desktop_api.handle(
        "POST", "/api/custom-preset",
        {"name": "Mine", "settings": {"cel_steps": 3}})
    assert code == 200
    assert payload["saved"] == "Mine"
    assert payload["replaced"] is None
    code, payload = desktop_api.handle(
        "POST", "/api/custom-preset",
        {"name": "MINE", "settings": {"cel_steps": 5}})
    assert payload["saved"] == "MINE"
    assert payload["replaced"] == "Mine"
    exported = user_settings.export_preset("mine")
    code, payload = desktop_api.handle(
        "POST", "/api/custom-preset", {"import": exported})
    assert payload["replaced"] == "MINE"
    assert payload["saved"] == "MINE"


def test_api_look_save_and_import_report_replaced(user_dir):
    code, payload = desktop_api.handle(
        "POST", "/api/custom-look", {"look": {"name": "My Grade"}})
    assert code == 200
    assert payload["saved"] == "My Grade"
    assert payload["replaced"] is None
    code, payload = desktop_api.handle(
        "POST", "/api/custom-look",
        {"look": {"name": "my grade", "glow": 0.5}})
    assert payload["saved"] == "my grade"
    assert payload["replaced"] == "My Grade"
    exported = user_settings.export_look("MY GRADE")
    code, payload = desktop_api.handle(
        "POST", "/api/custom-look", {"import": exported})
    assert payload["replaced"] == "my grade"
    assert payload["saved"] == "my grade"


def test_api_delete_still_reports_no_replacement(user_dir):
    user_settings.save_custom_preset("Mine", {"cel_steps": 3})
    code, payload = desktop_api.handle(
        "POST", "/api/custom-preset", {"name": "Mine", "delete": True})
    assert payload["deleted"] == "Mine"
    assert payload["saved"] is None
    assert payload["replaced"] is None


def test_desktop_confirms_replacement_before_overwrite():
    assert "function existingCustomName" in JS
    assert "function confirmReplaceCustom" in JS
    # Relight render (not just Save preset), preset import,
    # look save and look import all confirm first.
    assert JS.count("confirmReplaceCustom(") >= 5
    assert "existingCustomName(state.custom_presets" in JS
    assert "existingCustomName(customLookNames" in JS
    assert "customLookNames = r.looks.filter" in JS


def test_desktop_status_names_replacement():
    assert "replaced_custom_preset" in JS
    assert "saved_custom_preset" in JS
    assert "Replaced custom preset" in JS
    assert "Replaced custom look" in JS
    # Import status uses the stored name the engine reports,
    # not the raw (possibly uncleaned) file name.
    assert "r.saved || data.name" in JS
    assert "r.saved || importName" in JS
