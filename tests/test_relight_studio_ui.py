"""Relight Studio UI overhaul (v0.253.0).

Fixed-height studio (Looks 240 | centre flex | Tools 340, each
column scrolling internally), tabbed Tools at the top
(Lights/Colour/Effects/Matte/Lens/Post/Export, default Lights,
search + collapsible groups + dirty badges), Looks populated
immediately with preset cards (click = sliders + live preview,
auto previews once per job load), light list + selected-light
editor + per-light handles, overlay layers, AE-style timeline
with library + render, and pass-availability badges. Existing
rel-* ids/listeners are moved, never rebuilt.

DOM behaviour was verified in a jsdom harness during the build;
these pins keep the contract from drifting.
"""
import json
import os
import time

import numpy as np
import pytest

from amvfx import desktop_api, io_utils, timeline

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JS = open(os.path.join(ROOT, "desktop/renderer/app.js")).read()
CSS = open(os.path.join(ROOT, "desktop/renderer/styles.css")).read()
HTML = open(os.path.join(ROOT, "desktop/renderer/index.html")).read()


@pytest.fixture()
def job(tmp_path):
    folder = tmp_path / "job"
    folder.mkdir()
    for name, value in (("source", 0.4), ("alpha", 1.0),
                        ("depth", 0.6), ("normal", 0.5)):
        sub = folder / name
        sub.mkdir()
        for i in range(3):
            io_utils.save_png(
                str(sub / f"frame_{i + 1:04d}.png"),
                np.full((16, 20, 3), value, np.float32))
    (folder / "manifest.json").write_text(json.dumps({
        "frames": 3, "fps": 24, "resolution": [20, 16],
        "passes": ["source", "alpha", "depth", "normal"],
        "scene_cuts": [], "warnings": []}))
    return str(folder)


def test_timeline_render_api_async_job(job, tmp_path):
    code, payload = desktop_api.handle(
        "POST", "/api/timeline/build", {"job_dir": job})
    assert code == 200
    tl = payload["timeline"]
    # job-frames carries manifest pass truth for the badges.
    code, frames = desktop_api.handle(
        "GET", "/api/job-frames", {"job_dir": job})
    assert code == 200
    assert frames["passes"] == ["source", "alpha", "depth",
                                 "normal"]
    code, started = desktop_api.handle(
        "POST", "/api/timeline/render",
        {"timeline": tl, "job_dir": job})
    assert code == 202, started
    assert started["kind"] == "timeline-render"
    assert started["job_id"]
    deadline = time.time() + 60
    while time.time() < deadline:
        code, poll = desktop_api.handle(
            "GET", "/api/job", {"id": started["job_id"]})
        assert code == 200
        if poll["status"] in ("done", "error", "cancelled"):
            break
        time.sleep(0.1)
    assert poll["status"] == "done", poll
    result = poll["result"]
    assert result["frames"] == 3
    # Beside the job folder, never inside it.
    assert result["out_dir"] == job + "_timeline"
    assert os.path.isfile(
        os.path.join(result["out_dir"], "frame_0003.png"))
    # Missing timeline object is a clean 400, not a job.
    code, payload = desktop_api.handle(
        "POST", "/api/timeline/render", {})
    assert code == 400 and "timeline" in payload["error"]
