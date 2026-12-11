"""v0.138.0: Anime Relight renders publish atomically.

Bug fixed: a cancelled/failed sequence render overwrote the first
frames of the previous good render in place (frame 0 new look,
frames 1+ old look) while relight_settings.json still described the
old look; a failed video encode truncated the previous relit.mp4
(ffmpeg -y writes the destination directly).
"""
import json
import os
import threading

import numpy as np
import pytest

from amvfx import io_utils, relight
from amvfx.pipeline import CancelledError


def _job(tmp_path, frames=3):
    job = tmp_path / "job"
    for i in range(frames):
        io_utils.save_png(str(job / "source" / f"frame_{i:04d}.png"),
                          np.full((16, 16, 3), 0.2, np.float32))
        io_utils.save_png(str(job / "depth" / f"frame_{i:04d}.png"),
                          np.full((16, 16, 3), 0.5, np.float32))
    (job / "manifest.json").write_text(
        json.dumps({"fps": 24, "frames": frames}))
    return job


def _bytes(job, i):
    return (job / "relit" / f"frame_{i:04d}.png").read_bytes()


def test_cancelled_sequence_render_keeps_previous_render(tmp_path):
    job = _job(tmp_path)
    first = relight.relight_job(str(job))
    assert first["output_published"] is True
    assert first["previous_output_replaced"] is False
    before = [_bytes(job, i) for i in range(3)]
    settings_before = (job / "relight_settings.json").read_bytes()

    event = threading.Event()
    bright = relight.RelightSettings()
    bright.exposure = 3.0
    with pytest.raises(CancelledError):
        relight.relight_job(
            str(job), settings=bright, cancel_event=event,
            progress=lambda *_: event.set())  # cancel after frame 0

    assert [_bytes(job, i) for i in range(3)] == before
    assert (job / "relight_settings.json").read_bytes() == settings_before
    assert not [d for d in os.listdir(job)
                if d.startswith(".relit_tmp")]


def test_failed_video_encode_keeps_previous_video_and_sequence(
        tmp_path, monkeypatch):
    job = _job(tmp_path)
    relight.relight_job(str(job))                    # sequence render
    (job / "relit.mp4").write_bytes(b"previous good video")
    monkeypatch.setattr(io_utils, "encode_video",
                        lambda *a, **k: False)
    monkeypatch.setattr(io_utils, "last_encode_error",
                        lambda: "ffmpeg exploded")
    with pytest.raises(RuntimeError, match="previous render"):
        relight.relight_job(str(job), output_mode="video")
    assert (job / "relit.mp4").read_bytes() == b"previous good video"
    assert (job / "relit" / "frame_0000.png").exists()
    assert not [d for d in os.listdir(job)
                if d.startswith(".relit_tmp")]


def test_successful_render_replaces_and_reports_previous(tmp_path):
    job = _job(tmp_path, frames=2)
    relight.relight_job(str(job))
    stale = job / "relit" / "frame_0007.jpg"
    stale.write_bytes(b"stale frame from another render")
    keep = job / "relit" / "notes.txt"
    keep.write_text("mine")
    record = relight.relight_job(str(job), output_mode="video")
    assert record["previous_output_replaced"] is True
    assert record["output_published"] is True
    assert (job / "relit.mp4").stat().st_size > 0
    assert not list((job / "relit").glob("frame_*"))
    assert keep.exists()
    saved = json.loads((job / "relight_settings.json").read_text())
    assert saved["output_published"] is True
    assert not [d for d in os.listdir(job)
                if d.startswith(".relit")]
