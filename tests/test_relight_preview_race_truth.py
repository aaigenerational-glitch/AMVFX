"""Relight live-preview race + silent frame clamp.

Regressions: relight_frame_preview wrote through a temp file named
only by PID (relit_preview.png.tmp<pid>.png) even though the engine
is a ThreadingHTTPServer and save_png is already atomic via a unique
temp file. Two overlapping previews (slider drag while a slow frame
renders, AE panel + desktop) shared that one temp path: both wrote
it, the first os.replace moved it, and the second preview died with
FileNotFoundError -- or moved the other request's image while
reporting its own frame index. The preview also clamped an
out-of-range frame index silently, unlike Stage/Looks previews,
which name the clamp.
"""
import json
import os
import threading

import numpy as np

from amvfx import desktop_api, io_utils

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JS = open(os.path.join(ROOT, "desktop/renderer/app.js")).read()


def _job(tmp_path, frames=3, size=16):
    job = tmp_path / "job"
    for i in range(frames):
        io_utils.save_png(
            str(job / "source" / f"frame_{i:04d}.png"),
            np.full((size, size, 3), 0.2 + 0.2 * i, np.float32))
    (job / "manifest.json").write_text(json.dumps(
        {"fps": 24.0, "frames": frames,
         "exports": {"output_mode": "sequence"}}))
    return job


def test_concurrent_previews_do_not_share_a_temp_file(tmp_path,
                                                      monkeypatch):
    job = _job(tmp_path)
    real_save = io_utils.save_png
    barrier = threading.Barrier(2)

    def synced_save(path, arr):
        # Both previews write, then publish together, as overlapping
        # slider-drag requests do on the threaded engine.
        real_save(path, arr)
        barrier.wait(timeout=10)

    monkeypatch.setattr(io_utils, "save_png", synced_save)
    results, errors = {}, {}

    def run(frame):
        try:
            results[frame] = desktop_api.relight_frame_preview(
                {"job_dir": str(job), "frame": frame})
        except Exception as exc:  # noqa: BLE001 - asserted below
            errors[frame] = exc

    threads = [threading.Thread(target=run, args=(f,)) for f in (0, 2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert not errors, errors
    assert results[0]["frame"] == 0 and results[2]["frame"] == 2
    assert os.path.exists(job / "relit_preview.png")
    leftovers = [n for n in os.listdir(job) if ".tmp" in n]
    assert leftovers == []


def test_out_of_range_frame_clamp_is_named(tmp_path):
    job = _job(tmp_path)
    out = desktop_api.relight_frame_preview(
        {"job_dir": str(job), "frame": 99})
    assert out["frame"] == 2
    assert out["requested_frame"] == 99
    assert out["frame_count"] == 3
    assert any("99" in w and "frame index 2" in w
               for w in out["warnings"])
    ok = desktop_api.relight_frame_preview(
        {"job_dir": str(job), "frame": 1})
    assert ok["warnings"] == []


def test_desktop_surfaces_preview_warnings():
    live = JS.split("async function liveRelight()", 1)[1]
    live = live.split("\nconst relPlayer", 1)[0]
    assert "r.warnings" in live
    assert "rel-status" in live
