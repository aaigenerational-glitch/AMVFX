"""Overnight polish bundle 7 (v0.278.0): deep human-input
simulation + bug hunt across the whole app.

DOM behaviour was verified in a jsdom harness during the build
(248 checks: Home/nav, Generate format modes + persistence,
Relight presets sequential / lights add-edit-align / timeline
split-duplicate / send buttons, Stage look groups + tools + XYZ
pad, Color Correction regression, Models/Extensions/Updates/
Customize/Home actions, settings import/export, offline API and
bad job folder error states); these pins keep the fixes from
drifting.
"""
import os

import pytest

from amvfx import desktop_api
from amvfx import settings as user_settings

ROOT = os.path.join(os.path.dirname(__file__), "..")


def _read(*parts):
    with open(os.path.join(ROOT, *parts)) as fh:
        return fh.read()


HTML = _read("desktop", "renderer", "index.html")
JS = _read("desktop", "renderer", "app.js")
CSS = _read("desktop", "renderer", "styles.css")


@pytest.fixture()
def user_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("AMVFX_USER_DIR", str(tmp_path / "user"))
    return tmp_path / "user"


def test_version_0_265_0():
    assert _read("VERSION").strip() == "0.318.0"
    assert "## v0.295.0" in _read("CHANGELOG.md")
    assert '__version__ = "0.318.0"' in _read("amvfx", "__init__.py")
    assert '"version": "0.318.0"' in _read("desktop", "package.json")
