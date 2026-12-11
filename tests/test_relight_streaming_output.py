"""v0.119.0: Anime Relight streaming reads + exclusive output.

Bugs fixed: live/preset previews decoded every frame of every pass
for one frame; relight_job held all frames in memory, wrote BOTH a
PNG sequence and relit.mp4, and encoded at hardcoded 24 fps.
"""
import json
import os
import threading

import numpy as np
import pytest

from amvfx import desktop_api, io_utils, relight


def _job(tmp_path, frames=3, fps=30.0, size=32):
    job = tmp_path / "job"
    src = np.full((size, size, 3), 0.5, np.float32)
    src[:, :, 0] = np.linspace(0, 1, size)[None, :]
    for i in range(frames):
        frame = np.clip(src + i * 0.1, 0, 1)
        io_utils.save_png(str(job / "source" / f"frame_{i:04d}.png"), frame)
        io_utils.save_png(str(job / "depth" / f"frame_{i:04d}.png"),
                          np.full((size, size, 3), 0.5, np.float32))
    (job / "manifest.json").write_text(json.dumps(
        {"fps": fps, "frames": frames,
         "exports": {"output_mode": "sequence"}}))
    return job


def test_read_pass_frame_decodes_only_requested_and_clamps(tmp_path):
    job = _job(tmp_path)
    first = relight.read_pass_frame(str(job), "source", 0)
    last = relight.read_pass_frame(str(job), "source", 99)
    assert first.mean() < last.mean()  # clamped to frame 2, brighter
    assert relight.pass_frame_count(str(job), "source") == 3
    assert relight.read_pass_frame(str(job), "normal", 0) is None
    assert relight.pass_frame_count(str(job), "normal") == 0


def test_preview_uses_single_frame_path(tmp_path, monkeypatch):
    job = _job(tmp_path)
    def boom(*a, **k):
        raise AssertionError("preview decoded the whole job")
    monkeypatch.setattr(relight, "_read_pass_frames", boom)
    monkeypatch.setattr(relight, "iter_pass_frames", boom)
    out = desktop_api.relight_frame_preview(
        {"job_dir": str(job), "frame": 2})
    assert out["frame"] == 2 and os.path.exists(out["path"])


def test_sequence_mode_is_exclusive_and_cleans_stale(tmp_path):
    job = _job(tmp_path, frames=2)
    (job / "relit.mp4").write_bytes(b"old video")
    stale = job / "relit" / "frame_0009.png"
    io_utils.save_png(str(stale), np.zeros((4, 4, 3), np.float32))
    keep = job / "relit" / "notes.txt"
    keep.write_text("mine")
    record = relight.relight_job(str(job))
    assert record["output_mode"] == "sequence"
    assert record["relit_mp4"] is None and record["fps"] == 30.0
    assert not (job / "relit.mp4").exists()
    assert not stale.exists() and keep.exists()
    assert (job / "relit" / "frame_0001.png").exists()


def test_video_mode_is_exclusive_at_manifest_fps(tmp_path):
    job = _job(tmp_path, frames=3, fps=12.0)
    io_utils.save_png(str(job / "relit" / "frame_0000.png"),
                      np.zeros((4, 4, 3), np.float32))
    record = relight.relight_job(str(job), output_mode="video")
    assert record["output_mode"] == "video" and record["fps"] == 12.0
    assert record["relit_dir"] is None and record["first_frame"] is None
    assert os.path.exists(record["relit_video"])
    assert not list((job / "relit").glob("frame_*.png"))
    assert not [d for d in os.listdir(job) if d.startswith(".relit_tmp")]
    saved = json.loads((job / "relight_settings.json").read_text())
    assert saved["output_mode"] == "video" and saved["fps"] == 12.0


def test_single_frame_forces_sequence_and_bad_mode_rejected(tmp_path):
    job = _job(tmp_path, frames=1)
    record = relight.relight_job(str(job), output_mode="video")
    assert record["output_mode"] == "sequence"
    assert record["warnings"] and not (job / "relit.mp4").exists()
    with pytest.raises(ValueError, match="output_mode"):
        relight.relight_job(str(job), output_mode="both")


def test_shorter_pass_holds_last_and_cancel(tmp_path):
    job = _job(tmp_path, frames=3)
    os.remove(job / "depth" / "frame_0002.png")
    os.remove(job / "depth" / "frame_0001.png")
    record = relight.relight_job(str(job))
    assert record["frames"] == 3
    event = threading.Event()
    event.set()
    from amvfx.pipeline import CancelledError
    with pytest.raises(CancelledError):
        relight.relight_job(str(job), cancel_event=event)


def test_corrupt_manifest_fps_falls_back(tmp_path):
    job = _job(tmp_path, frames=1)
    (job / "manifest.json").write_text('{"fps": "fast"}')
    assert relight.job_fps(str(job)) == 24.0
    (job / "manifest.json").write_text('{"fps": 9999}')
    assert relight.job_fps(str(job)) == 240.0
