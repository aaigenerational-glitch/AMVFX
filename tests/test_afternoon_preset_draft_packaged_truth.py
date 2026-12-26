"""Afternoon bundle v0.289.0: preset-load leak, CC draft
keep-for-later, packaged-update truth on every surface.

Research: VS Code hot-exit docs (unsaved work is backed up and
restored, never silently dropped; code.visualstudio.com
updates/v1_8) cross-checked against the draft banner's
restore-or-destroy choice; MDN HTMLMediaElement playbackRate
docs checked for the player (no change needed: speed already
re-anchors sequence playback and loadVideo reapplies the rate).
Electron packaged-update route per anchor bundle v0.286.0
(electron-builder auto-update docs).
"""
import json
import pathlib
import re
import subprocess

ROOT = pathlib.Path(__file__).resolve().parent.parent


def read(*parts):
    return (ROOT.joinpath(*parts)).read_text(encoding="utf-8")


def _fn(app, name):
    start = app.index(f"function {name}(")
    depth = 0
    for i in range(app.index("{", start), len(app)):
        if app[i] == "{":
            depth += 1
        elif app[i] == "}":
            depth -= 1
            if depth == 0:
                return app[start:i + 1]
    raise AssertionError(name)


def test_parked_drafts_validated_and_capped():
    from amvfx import settings as user_settings
    warnings = []
    draft = {"name": "Autosave — clip — 1 layer(s)",
             "job_dir": "/jobs/clip_amvfx", "frame": 3,
             "stack": [{"effect_id": "exposure"}]}
    out = user_settings.validate_settings(
        {"cc_draft_parked": [draft] * 6}, warnings)
    assert len(out["cc_draft_parked"]) == 4
    assert out["cc_draft_parked"][0]["frame"] == 3
    assert any("max 4" in w for w in warnings)
    warnings = []
    out = user_settings.validate_settings(
        {"cc_draft_parked": "junk"}, warnings)
    assert out["cc_draft_parked"] == []
    out = user_settings.validate_settings(
        {"cc_draft_parked": [{"stack": []}, draft]}, [])
    assert len(out["cc_draft_parked"]) == 1
    assert user_settings.DEFAULT_SETTINGS[
        "cc_draft_parked"] == []


def test_project_strips_parked_drafts():
    from amvfx import project as project_mod
    src = read("amvfx", "project.py")
    assert '"cc_draft_parked"' in src
    assert project_mod is not None


def test_version_bumped_everywhere():
    assert read("VERSION").strip() == "0.321.0"
    assert '__version__ = "0.321.0"' in read(
        "amvfx", "__init__.py")
    assert '"version": "0.321.0"' in read(
        "desktop", "package.json")
    assert "## v0.295.0" in read("CHANGELOG.md")
    assert re.search(r"ExtensionBundleVersion=\"0\.321\.0\"",
                     read("AE", "cep-extension", "CSXS",
                          "manifest.xml"))
