"""Desktop Generate trim/max-width truth.

The backend (pipeline/preflight/desktop_api) has long accepted
start_frame/end_frame/max_width, but the desktop Generate tab never
sent them -- a long clip could only be generated whole, at source
width. Worse, a trim sent for a still image was silently ignored:
preflight said OK, the manifest recorded no frame_range, and the
user got the full still believing it was trimmed.
"""
import os

import numpy as np

from amvfx import desktop_api, io_utils, preflight, settings

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JS = open(os.path.join(ROOT, "desktop/renderer/app.js")).read()
HTML = open(os.path.join(ROOT, "desktop/renderer/index.html")).read()


def _still(tmp_path):
    img = tmp_path / "still.png"
    io_utils.save_png(str(img), np.full((32, 64, 3), 0.5, np.float32))
    return str(img)


def test_still_trim_is_named_not_silently_ignored(tmp_path):
    img = _still(tmp_path)
    r = preflight.check_generate(img, str(tmp_path / "out"),
                                 passes=["source"],
                                 start_frame=5, end_frame=9)
    assert r["ok"]
    assert any("trim" in w and "still" in w for w in r["warnings"]), \
        r["warnings"]
    r2 = preflight.check_generate(img, str(tmp_path / "out"),
                                  passes=["source"], max_frames=3)
    assert any("still" in w for w in r2["warnings"]), r2["warnings"]
    r3 = preflight.check_generate(img, str(tmp_path / "out"),
                                  passes=["source"])
    assert not any("trim" in w for w in r3["warnings"]), r3["warnings"]


def test_max_width_is_a_persisted_setting():
    assert settings.DEFAULT_SETTINGS["max_width"] == 0
    warnings = []
    out = settings.validate_settings({"max_width": 99999}, warnings)
    assert 0 < out["max_width"] < 99999
    assert any("max_width" in w for w in warnings)
    out = settings.validate_settings({"max_width": 1280})
    assert out["max_width"] == 1280


def test_generate_persists_max_width(monkeypatch):
    saved = {}
    monkeypatch.setattr(settings, "update_settings",
                        lambda patch: saved.update(patch) or patch)
    om = {"exr_companion": False, "image_format": "png",
          "video_container": "mp4", "video_codec": "h264"}
    nums = {"video_crf": 18, "export_fps": 0.0, "max_width": 1280}
    desktop_api._persist_generate_settings("lite", "sequence", om, nums)
    assert saved["max_width"] == 1280


def test_preflight_probe_honours_trim_and_max_width(tmp_path):
    img = _still(tmp_path)
    code, r = desktop_api.handle("POST", "/api/preflight", {
        "input": img, "passes": ["source"], "max_width": 32,
        "start_frame": 5, "end_frame": 9})
    assert code == 200, r
    assert r["info"]["output_resolution"] == [32, 16]
    assert any("still" in w for w in r["warnings"]), r["warnings"]


def test_desktop_ui_wires_trim_and_max_width():
    for el in ("gen-start", "gen-end", "gen-max-width"):
        assert f'id="{el}"' in HTML
    # Sent to the engine on Generate and on the pick-probe.
    assert JS.count("start_frame:") >= 2
    assert JS.count("end_frame:") >= 2
    assert JS.count("max_width:") >= 2
    # Empty fields refuse instead of Number("") === 0 silently
    # meaning "whole clip / source width".
    assert "Trim start" in JS and "Max width" in JS
    # Trim is per-clip: picking a different input resets it, so a
    # trim dialled for one clip never silently cuts the next.
    assert "trim reset" in JS.lower()
    # Max width is a standing preference, restored from settings.
    assert "s.max_width" in JS
