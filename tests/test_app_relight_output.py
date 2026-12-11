"""v0.147.0: Gradio Anime Relight parity with desktop/CLI/AE.

Bugs fixed: the Gradio preview decoded EVERY frame of EVERY pass to
show frame 1 (the desktop preview was fixed in v0.119.0, this one was
missed) with a stale "No source/frame_*.png" error; the render always
produced a PNG sequence and its ZIP only knew relit.mp4, so MOV/WebM/
MKV relits could never be made or downloaded here; the job-summary
note called every sequence "PNG sequences" even for JPEG/TIFF jobs.
"""
import json
import os
import zipfile

os.environ["no_proxy"] = "localhost,127.0.0.1"
os.environ["NO_PROXY"] = "localhost,127.0.0.1"

import numpy as np
import pytest

import app as app_module
from amvfx import io_utils, relight


def _job(tmp_path, frames=3, size=32):
    job = tmp_path / "job"
    src = np.full((size, size, 3), 0.5, np.float32)
    for i in range(frames):
        io_utils.save_png(str(job / "source" / f"frame_{i:04d}.png"),
                          np.clip(src + i * 0.1, 0, 1))
        io_utils.save_png(str(job / "depth" / f"frame_{i:04d}.png"),
                          np.full((size, size, 3), 0.5, np.float32))
    (job / "manifest.json").write_text(json.dumps(
        {"fps": 24.0, "frames": frames,
         "exports": {"output_mode": "sequence"}}))
    return job


def _values():
    return app_module.relight_controls_from_settings(
        relight.RelightSettings())


def test_preview_decodes_one_frame_per_pass(tmp_path, monkeypatch):
    job = _job(tmp_path)

    def boom(*a, **k):
        raise AssertionError("preview decoded the whole job")

    monkeypatch.setattr(relight, "_read_pass_frames", boom)
    monkeypatch.setattr(relight, "iter_pass_frames", boom)
    out, note = app_module.relight_preview(str(job), *_values())
    assert os.path.exists(out)
    assert "Passes used:" in note


def test_preview_missing_source_error_names_formats(tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(Exception) as exc:
        app_module.relight_preview(str(empty), *_values())
    msg = str(exc.value)
    assert "frame_*.png" not in msg
    assert "multi-layer EXR" in msg


def test_render_jpeg_sequence_zip_is_exact(tmp_path):
    job = _job(tmp_path)
    (job / "relit").mkdir()
    (job / "relit" / "notes.txt").write_text("mine")
    zip_path, note = app_module.relight_render(
        str(job), *_values(), output_mode="sequence",
        image_format="jpeg")
    names = zipfile.ZipFile(zip_path).namelist()
    assert names == ["relit/frame_0000.jpg", "relit/frame_0001.jpg",
                     "relit/frame_0002.jpg", "relight_settings.json"]
    assert "JPEG sequence" in note
    assert "lossy" in note  # JPEG warning surfaced, not swallowed


def test_render_video_zip_has_the_one_video(tmp_path):
    job = _job(tmp_path)
    zip_path, note = app_module.relight_render(
        str(job), *_values(), output_mode="video",
        video_container="webm", video_codec="vp9")
    names = zipfile.ZipFile(zip_path).namelist()
    assert names == ["relit.webm", "relight_settings.json"]
    assert "relit.webm (vp9)" in note
    assert not (job / "relit").exists()  # exclusive: no sequence too


def test_render_invalid_combo_refused_before_touching_output(tmp_path):
    job = _job(tmp_path)
    app_module.relight_render(str(job), *_values())
    before = sorted(os.listdir(job / "relit"))
    with pytest.raises(Exception):
        app_module.relight_render(
            str(job), *_values(), output_mode="video",
            video_container="mp4", video_codec="vp9")
    assert sorted(os.listdir(job / "relit")) == before


def test_job_note_names_sequence_format():
    m = {"profile": "lite", "frames": 2, "resolution": [64, 48],
         "passes": ["source"],
         "exports": {"output_mode": "sequence", "image_format": "tiff",
                     "multilayer_exr": False}}
    note = app_module.format_job_note(m, "/tmp/out")
    assert "TIFF sequences" in note
    assert "PNG sequences" not in note
