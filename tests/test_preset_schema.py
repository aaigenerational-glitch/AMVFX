import json

import pytest

from amvfx import settings as user_settings


@pytest.fixture()
def user_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("AMVFX_USER_DIR", str(tmp_path))
    return tmp_path


def test_v1_bare_presets_load_unchanged_and_upgrade_on_save(user_dir):
    (user_dir / "custom_presets.json").write_text(
        json.dumps({"Old Look": {"cel_steps": 3}}))
    assert user_settings.load_custom_presets() == {
        "Old Look": {"cel_steps": 3}}
    user_settings.save_custom_preset("New", {"exposure": 1.2})
    on_disk = json.loads((user_dir / "custom_presets.json").read_text())
    assert on_disk["amvfx_presets_schema"] == user_settings.PRESET_SCHEMA
    assert user_settings.load_custom_presets() == {
        "Old Look": {"cel_steps": 3}, "New": {"exposure": 1.2}}


def test_future_schema_presets_are_not_wiped(user_dir):
    (user_dir / "custom_presets.json").write_text(json.dumps(
        {"amvfx_presets_schema": 99,
         "presets": {"Future": {"exposure": 2.0}}}))
    assert user_settings.load_custom_presets() == {
        "Future": {"exposure": 2.0}}


def test_single_preset_export_import_round_trip(user_dir):
    user_settings.save_custom_preset("Mine", {"cel_steps": 4})
    exported = user_settings.export_preset("Mine")
    user_settings.delete_custom_preset("Mine")
    assert user_settings.load_custom_presets() == {}
    user_settings.import_preset(exported)
    assert user_settings.load_custom_presets() == {"Mine": {"cel_steps": 4}}
    with pytest.raises(ValueError):
        user_settings.export_preset("missing")
    with pytest.raises(ValueError):
        user_settings.import_preset({"name": "x", "settings": {}})
