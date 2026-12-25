"""Anchor v249 desktop fixes: payloads, extra tools, MBL chain,
Format Options persistence, stage ranges, API validation."""
import json
import os
import re

import pytest

from amvfx import desktop_api, settings as user_settings

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HTML = open(os.path.join(ROOT, "desktop/renderer/index.html")).read()
JS = open(os.path.join(ROOT, "desktop/renderer/app.js")).read()
CSS = open(os.path.join(ROOT, "desktop/renderer/styles.css")).read()


@pytest.fixture()
def user_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("AMVFX_USER_DIR", str(tmp_path / "user"))
    return tmp_path / "user"


def test_settings_output_options_and_also_exr(user_dir):
    assert user_settings.DEFAULT_SETTINGS["output_options"] == \
        {"gen": {}, "rel": {}}
    assert user_settings.DEFAULT_SETTINGS["also_exr"] is False
    saved = user_settings.update_settings({
        "output_options": {"gen": {"jpeg_quality": 80,
                                   "bogus": 1,
                                   "png_compression": 99}},
        "also_exr": True})
    assert saved["output_options"]["gen"] == {"jpeg_quality": 80}
    assert saved["also_exr"] is True
    # Patching one side keeps the other.
    saved = user_settings.update_settings(
        {"output_options": {"rel": {"exr_depth": "float"}}})
    assert saved["output_options"]["gen"] == {"jpeg_quality": 80}
    assert saved["output_options"]["rel"] == {"exr_depth": "float"}
    # Non-bool also_exr and junk sides repair to defaults.
    warnings = []
    cleaned = user_settings.validate_settings(
        {"also_exr": "false",
         "output_options": {"gen": "junk", "rel": {"depth": 16}}},
        warnings)
    assert cleaned["also_exr"] is False
    assert cleaned["output_options"] == {"gen": {}, "rel": {"depth": 16}}
    assert warnings
    # Defaults are not shared/mutated between loads.
    a = user_settings.load_settings()
    a["output_options"]["gen"]["jpeg_quality"] = 1
    assert user_settings.DEFAULT_SETTINGS["output_options"] == \
        {"gen": {}, "rel": {}}


def test_preview_cache_signature_includes_exr():
    src = open(os.path.join(ROOT, "amvfx/desktop_api.py")).read()
    block = src.split("def _preview_passes")[1].split(
        "def relight_frame_preview")[0]
    assert "_exr_files(job_dir)" in block
    assert 'sig.append(("exr", os.path.abspath(exr_path),' in block
    assert "st.st_mtime_ns, st.st_size" in block


def test_pass_tool_and_plate_validation():
    for path, body in (
            ("/api/pass-tool", {"job_dir": 42, "op": "invert"}),
            ("/api/pass-tool", {"job_dir": ["/x"], "op": "invert"}),
            ("/api/pass-tool", {"job_dir": "/x", "op": "invert",
                                "params": "nope"}),
            ("/api/character-plate", {"job_dir": 42}),
            ("/api/character-plate", {"job_dir": "/x",
                                      "decontaminate": "false"}),
            ("/api/character-plate", {"job_dir": "/x",
                                      "premultiplied": "true"})):
        code, payload = desktop_api.handle("POST", path, body)
        assert code == 400, (path, body, payload)
        assert "error" in payload


