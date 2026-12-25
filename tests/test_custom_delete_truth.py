"""Custom preset/look delete truth (v0.162.0).

Regressions: the desktop Delete-preset button had no confirm (one
misclick destroyed a kept-forever preset) and no error handling --
an error response set state.custom_presets to undefined and
renderPresets threw, breaking the list until reload. The backend
delete silently succeeded for a name that matched nothing, so the
UI could report a delete that never happened. And custom looks
could be saved/exported/imported in the desktop but never deleted
there, even though the API supported it.
"""
import os

import pytest

from amvfx import desktop_api, settings as user_settings

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HTML = open(os.path.join(ROOT, "desktop/renderer/index.html")).read()
JS = open(os.path.join(ROOT, "desktop/renderer/app.js")).read()


@pytest.fixture()
def user_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("AMVFX_USER_DIR", str(tmp_path / "user"))
    return tmp_path / "user"


def test_delete_missing_preset_raises_naming_it(user_dir):
    with pytest.raises(ValueError, match="no custom preset named 'Nope'"):
        user_settings.delete_custom_preset("Nope")


def test_delete_missing_look_raises_naming_it(user_dir):
    with pytest.raises(ValueError, match="no custom look named 'Nope'"):
        user_settings.delete_custom_look("Nope")


def test_delete_existing_still_case_insensitive(user_dir):
    user_settings.save_custom_preset("Mine", {"cel_steps": 3})
    assert user_settings.delete_custom_preset(" mine ") == {}
    user_settings.save_custom_look({"name": "My Grade"})
    assert user_settings.delete_custom_look("MY GRADE") == {}


def test_api_delete_reports_deleted_and_missing_is_400(user_dir):
    user_settings.save_custom_preset("Mine", {"cel_steps": 3})
    code, payload = desktop_api.handle(
        "POST", "/api/custom-preset", {"name": "Mine", "delete": True})
    assert code == 200
    assert payload == {"custom_presets": [], "deleted": "Mine",
                       "saved": None, "replaced": None,
                       "custom_preset_settings": {}}
    code, payload = desktop_api.handle(
        "POST", "/api/custom-preset", {"name": "Mine", "delete": True})
    assert code == 400
    assert "already be deleted" in payload["error"]


def test_api_look_delete_reports_deleted_and_missing_is_400(user_dir):
    user_settings.save_custom_look({"name": "My Grade"})
    code, payload = desktop_api.handle(
        "POST", "/api/custom-look", {"name": "My Grade", "delete": True})
    assert code == 200
    assert payload["deleted"] == "My Grade"
    assert payload["custom_looks"] == []
    code, payload = desktop_api.handle(
        "POST", "/api/custom-look", {"name": "My Grade", "delete": True})
    assert code == 400
    assert "no custom look" in payload["error"]


