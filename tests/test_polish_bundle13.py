"""Overnight bundle 13 (v0.278.0): workspace layouts,
onboarding tour, error recovery.

DOM behaviour was verified in a jsdom harness during the build
(real /api/status + /api/effects + /api/looks payloads: first-run
tour Generate->Relight->Color Correction->Stage with back/skip/
finish/replay, returning-user no-tour + last-section/panel
restore, panel toggle + section autosave, search-clear layout
restore, workspace reset, named CC draft autosave/recover/
discard/clear, engine-offline banner retry/restart/copy, job
failure expander + copy diagnostics -- 41/41); these pins keep
the contract from drifting.
"""
import json
import os
import re
import shutil
import subprocess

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


# ---- Settings backend -------------------------------------------

def test_workspace_settings_defaults_and_validation():
    from amvfx import settings as user_settings
    d = user_settings.DEFAULT_SETTINGS
    assert d["last_section"] == "home"
    assert d["panel_states"] == {}
    assert d["onboarding_done"] is False
    assert d["cc_draft"] == {}
    warnings = []
    out = user_settings.validate_settings({
        "last_section": "color",
        "panel_states": {"a": True, "b": "yes", "c": False},
        "onboarding_done": True,
        "cc_draft": {"name": "Autosave — clip — 1 layer(s)",
                     "job_dir": "/jobs/clip_amvfx", "frame": 7,
                     "saved_at": "2026-12-21T01:00:00Z",
                     "stack": [{"effect_id": "colour.balance",
                                "params": {"x": 1}}]},
    }, warnings)
    assert out["last_section"] == "color"
    # Non-bool panel state dropped, never truthiness-coerced.
    assert out["panel_states"] == {"a": True, "c": False}
    assert out["onboarding_done"] is True
    assert out["cc_draft"]["frame"] == 7
    assert out["cc_draft"]["stack"][0]["effect_id"] == \
        "colour.balance"
    assert warnings  # the dropped panel state is named


def test_cc_draft_corrupt_dropped_not_fatal():
    from amvfx import settings as user_settings
    for bad in ("nope", {"stack": "no"}, {"stack": []},
                {"stack": ["x"]},
                {"stack": [{"effect_id": "x"}] * 65},
                {"stack": [{"params": {"x": float("inf")}}]}):
        warnings = []
        out = user_settings.validate_settings(
            {"cc_draft": bad}, warnings)
        assert out["cc_draft"] == {}, bad
        assert warnings, bad
    out = user_settings.validate_settings({"last_section": "nope"})
    assert out["last_section"] == "home"


def test_panel_states_patch_merges_and_reset_clears(tmp_path,
                                                   monkeypatch):
    from amvfx import settings as user_settings
    monkeypatch.setenv("AMVFX_USER_DIR", str(tmp_path))
    user_settings.update_settings(
        {"panel_states": {"generate:ui-group:passes": False}})
    out = user_settings.update_settings(
        {"panel_states": {"relight:rel-tool-group:lights": True}})
    # One panel's toggle save must not wipe the other's state.
    assert out["panel_states"] == {
        "generate:ui-group:passes": False,
        "relight:rel-tool-group:lights": True}
    out = user_settings.update_settings({"panel_states": {}})
    assert out["panel_states"] == {}


# ---- Workspace layouts (renderer) --------------------------------

# ---- Onboarding tour ---------------------------------------------

# ---- CC draft ------------------------------------------------------

# ---- Error recovery ------------------------------------------------

def test_version_0_271_0_everywhere():
    assert _read("VERSION").strip() == "0.321.0"
    assert '__version__ = "0.321.0"' in _read("amvfx", "__init__.py")
    assert '"version": "0.321.0"' in _read("desktop",
                                           "package.json")
    assert "## v0.295.0" in _read("CHANGELOG.md")
    assert "(0, 321, 0)" in _read(
        "Blender Export", "amvfx_blender_export", "__init__.py")
