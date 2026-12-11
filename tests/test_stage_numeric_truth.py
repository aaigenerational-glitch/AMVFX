"""Stage & Looks numeric-field truth.

The Stage number inputs were read with bare Number(value): clearing
Centre X (default 0.5) sent center_x 0 -- character slammed to the
left edge -- clearing Feet Y sent 0 (top), and clearing shadow
opacity / rim sent 0 (no shadow, no rim), all silently, because
Number("") === 0. Typed-but-invalid text reads as "" too. The frame
fields used Number(value) || 0, so a negative frame was silently
clamped by the backend and a fractional one failed with a generic
error. The backend already refuses empty/non-numeric stage numbers;
the renderer was converting them to a real 0 before they got there.
"""
import os

import numpy as np

from amvfx import desktop_api, io_utils

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JS = open(os.path.join(ROOT, "desktop/renderer/app.js")).read()
HTML = open(os.path.join(ROOT, "desktop/renderer/index.html")).read()


def _job(tmp_path, frames=3):
    job = tmp_path / "job"
    for name in ("source", "alpha"):
        d = job / name
        d.mkdir(parents=True)
        for i in range(frames):
            io_utils.save_png(
                str(d / f"frame_{i:04d}.png"),
                np.full((20, 30, 3), 0.4 + 0.1 * i, np.float32))
    plate = tmp_path / "plate.png"
    io_utils.save_png(str(plate), np.full((40, 60, 3), 0.2, np.float32))
    return str(job), str(plate)


def test_stage_frame_out_of_range_is_named_not_silently_clamped(tmp_path):
    job, plate = _job(tmp_path)
    status, payload = desktop_api.handle(
        "POST", "/api/stage",
        {"job_dir": job, "plate": plate, "frame": 99,
         "out": str(tmp_path / "out.png")})
    assert status == 200, payload
    assert payload["frame_info"]["frame"] == 2
    assert any("frame index 99" in w and "showing frame index 2" in w
               for w in payload["warnings"]), payload["warnings"]
    # An in-range frame carries no such warning.
    status, payload = desktop_api.handle(
        "POST", "/api/stage",
        {"job_dir": job, "plate": plate, "frame": 1,
         "out": str(tmp_path / "out2.png")})
    assert status == 200, payload
    assert not any("frame index" in w for w in payload["warnings"])


def test_looks_frame_out_of_range_is_named_not_silently_clamped(
        tmp_path, monkeypatch):
    monkeypatch.setenv("AMVFX_HOME", str(tmp_path / "home"))
    job, _plate = _job(tmp_path)
    status, payload = desktop_api.handle(
        "POST", "/api/looks/previews", {"image": job, "frame": -5})
    assert status == 200, payload
    assert payload["frame_info"]["frame"] == 0
    assert any("frame index -5" in w and "showing frame index 0" in w
               for w in payload["warnings"]), payload.get("warnings")


def test_desktop_stage_numbers_refuse_empty_instead_of_zero():
    # No bare Number() reads of the stage fields remain.
    for el in ("stage-cx", "stage-by", "stage-shadow-opacity",
               "stage-shadow-softness", "stage-rim", "stage-frame",
               "looks-frame"):
        assert f'Number($("{el}").value)' not in JS, el
    assert "readStageNumbers" in JS
    assert "badInput" in JS  # typed-but-invalid is not "empty = auto"
    # The refusal names the field and its default, before any request.
    assert "must be a number" in JS


def test_desktop_stage_reset_placement_button():
    assert 'id="stage-reset"' in HTML
    assert '$("stage-reset").addEventListener' in JS
    # Reset restores every placement default and drops the stale
    # composite rather than leaving it under reset inputs.
    for frag in ('$("stage-cx").value = "0.5"',
                 '$("stage-by").value = "1"',
                 '$("stage-shadow-opacity").value = "0.55"',
                 '$("stage-rim").value = "0.8"'):
        assert frag in JS, frag
