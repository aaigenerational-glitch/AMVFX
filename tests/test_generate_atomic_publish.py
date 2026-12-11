"""v0.139.0: Generate exports publish atomically.

Bug fixed: the previous job in the output folder was cleaned at
export start, so cancelling (or failing) mid-export destroyed the
previous complete job and left partial files with no manifest.
Exports now build in a staging folder and replace the previous job
only after every primary file is verified on disk. A failed primary
video encode / unavailable EXR primary is an error, not a manifest
claiming a finished job with no output files.
"""
import os
import threading

import cv2
import numpy as np
import pytest

from amvfx import io_utils, pipeline


def _still(tmp_path, value=128):
    src = str(tmp_path / "still.png")
    cv2.imwrite(src, np.full((8, 8, 3), value, np.uint8))
    return src


def _snapshot(out):
    snap = {}
    for root, _dirs, files in os.walk(out):
        for name in files:
            path = os.path.join(root, name)
            snap[os.path.relpath(path, out)] = open(path, "rb").read()
    return snap


def test_cancel_mid_export_keeps_previous_job(tmp_path, monkeypatch):
    out = str(tmp_path / "out")
    pipeline.run(_still(tmp_path), out, passes=["source"])
    before = _snapshot(out)
    assert "manifest.json" in before

    # Second job, different input so resume does not short-circuit;
    # cancel fires during the sequence export.
    event = threading.Event()
    real_save = io_utils.save_image

    def save_then_cancel(*a, **k):
        real_save(*a, **k)
        event.set()

    monkeypatch.setattr(io_utils, "save_image", save_then_cancel)
    frame = np.full((8, 8, 3), 0.5, np.float32)
    monkeypatch.setattr(
        pipeline, "generate",
        lambda frames, **k: ([{"source": frame, "alpha": frame}],
                             {"source": "x", "alpha": "x"}))
    # Two passes so a cancel check runs between pass exports.
    with pytest.raises(pipeline.CancelledError):
        pipeline.run(_still(tmp_path, 200), out,
                     passes=["source", "alpha"], cancel_event=event)
    assert _snapshot(out) == before
    assert not [d for d in os.listdir(out)
                if d.startswith(".amvfx_export_")]


def test_failed_video_encode_keeps_previous_job(tmp_path, monkeypatch):
    out = str(tmp_path / "out")
    pipeline.run(_still(tmp_path), out, passes=["source"])
    before = _snapshot(out)

    clip = str(tmp_path / "clip.mp4")
    writer = cv2.VideoWriter(clip, cv2.VideoWriter_fourcc(*"mp4v"),
                             24.0, (8, 8))
    writer.write(np.zeros((8, 8, 3), np.uint8))
    writer.release()
    monkeypatch.setattr(
        io_utils, "extract_frames",
        lambda *a, **k: ([np.full((8, 8, 3), 0.5, np.float32)], 24.0))
    monkeypatch.setattr(io_utils, "encode_video", lambda *a, **k: False)
    monkeypatch.setattr(io_utils, "last_encode_error",
                        lambda: "ffmpeg exploded")
    with pytest.raises(RuntimeError, match="previous job"):
        pipeline.run(clip, out, passes=["source"], output_mode="video")
    assert _snapshot(out) == before


def test_successful_rerun_reports_replacement_and_keeps_user_files(
        tmp_path):
    out = tmp_path / "out"
    first = pipeline.run(_still(tmp_path), str(out), passes=["source"])
    assert first["exports"]["output_published"] is True
    assert first["exports"]["previous_job_replaced"] is False
    (out / "notes.txt").write_text("mine")
    second = pipeline.run(_still(tmp_path, 64), str(out),
                          passes=["source"])
    assert second["exports"]["previous_job_replaced"] is True
    assert (out / "notes.txt").read_text() == "mine"
    assert not [d for d in os.listdir(out)
                if d.startswith(".amvfx_export_")]


def test_exr_primary_without_openexr_fails_before_generate(
        tmp_path, monkeypatch):
    monkeypatch.setattr(io_utils, "has_exr", lambda: False)
    with pytest.raises(ValueError, match="OpenEXR"):
        pipeline.run(_still(tmp_path), str(tmp_path / "out"),
                     passes=["source"], output_mode="exr")
    assert not (tmp_path / "out").exists()
