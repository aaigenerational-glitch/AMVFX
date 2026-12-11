"""Sync Stage/Looks writes vs a running Generate (v0.176.0).

The job-conflict guard (v0.137.0) only covered job starts. The
synchronous Stage composite, Looks preview/apply and relight-frame
preview read passes from -- and write look_frame_*.png / .cube /
relit_preview.png into -- a job folder with no check at all, so while
Generate was republishing that folder (clean managed outputs, then
move new pass files in one by one) a Stage composite could mix
source/alpha/depth from two different generations, and a look apply
reported "saved" into a folder whose passes were being replaced
under it. These routes now refuse, naming the running job, while a
Generate (or an update) owns the folder. A running Relight does not
block them: it never replaces passes.

Feature: Stage gains a real "Save composite..." button (save dialog
+ explicit out path); before, the desktop only ever wrote the
overwritten preview file while the status line said "saved".
"""
import os

import numpy as np
import pytest

from amvfx import desktop_api, io_utils, looks


@pytest.fixture(autouse=True)
def clean_jobs():
    desktop_api.JOBS.clear()
    desktop_api._JOB_CANCEL.clear()
    yield
    desktop_api.JOBS.clear()
    desktop_api._JOB_CANCEL.clear()


@pytest.fixture()
def job_dir(tmp_path):
    folder = tmp_path / "job"
    (folder / "source").mkdir(parents=True)
    img = np.full((16, 16, 3), 0.5, np.float32)
    io_utils.save_png(str(folder / "source" / "frame_0000.png"), img)
    return str(folder)


def running_generate(folder):
    job, _ = desktop_api._register_job(
        "generate", {"input": "/tmp/clip.mp4", "out": folder})
    return job


def test_looks_apply_refused_while_generate_owns_folder(job_dir):
    running_generate(job_dir)
    code, payload = desktop_api.handle(
        "POST", "/api/looks/apply",
        {"job_dir": job_dir, "look": looks.BUILTIN_LOOKS[0].name,
         "export_cube": True})
    assert code == 400
    assert "generate" in payload["error"]
    assert "already running" in payload["error"]
    # Nothing was written into the folder being republished.
    assert not os.path.exists(
        os.path.join(job_dir, "look_frame_0000.png"))


def test_stage_and_previews_refused_while_generate_owns_folder(
        job_dir, tmp_path):
    plate = tmp_path / "plate.png"
    io_utils.save_png(str(plate), np.full((16, 16, 3), 0.2, np.float32))
    running_generate(job_dir)
    code, payload = desktop_api.handle(
        "POST", "/api/stage",
        {"character": job_dir, "plate": str(plate)})
    assert code == 400 and "generate" in payload["error"]
    code, payload = desktop_api.handle(
        "POST", "/api/looks/previews", {"image": job_dir})
    assert code == 400 and "generate" in payload["error"]
    code, payload = desktop_api.handle(
        "POST", "/api/relight-frame", {"job_dir": job_dir})
    assert code == 400 and "generate" in payload["error"]
    assert not os.path.exists(
        os.path.join(job_dir, "relit_preview.png"))


def test_explicit_out_inside_running_generate_refused(job_dir,
                                                      tmp_path):
    # Even from a still image: writing into the folder Generate is
    # republishing is refused, wherever the input came from.
    still = tmp_path / "still.png"
    io_utils.save_png(str(still), np.full((16, 16, 3), 0.5, np.float32))
    running_generate(job_dir)
    code, payload = desktop_api.handle(
        "POST", "/api/looks/apply",
        {"image": str(still), "look": looks.BUILTIN_LOOKS[0].name,
         "out": os.path.join(job_dir, "mine.png")})
    assert code == 400 and "generate" in payload["error"]
    assert not os.path.exists(os.path.join(job_dir, "mine.png"))


def test_relight_running_does_not_block_stage_or_looks(job_dir,
                                                       tmp_path):
    # Relight never replaces passes, so reading them beside it is
    # truthful and stays allowed.
    desktop_api._register_job("relight", {"job_dir": job_dir})
    code, payload = desktop_api.handle(
        "POST", "/api/looks/apply",
        {"job_dir": job_dir, "look": looks.BUILTIN_LOOKS[0].name})
    assert code == 200, payload
    assert os.path.exists(payload["out"])


def test_update_apply_blocks_sync_writes(job_dir):
    desktop_api._register_job("update-apply", {})
    code, payload = desktop_api.handle(
        "POST", "/api/looks/apply",
        {"job_dir": job_dir, "look": looks.BUILTIN_LOOKS[0].name})
    assert code == 400 and "update" in payload["error"]


def test_stage_save_composite_wiring():
    root = os.path.join(os.path.dirname(__file__), "..")
    html = open(os.path.join(
        root, "desktop/renderer/index.html")).read()
    app = open(os.path.join(root, "desktop/renderer/app.js")).read()
    main = open(os.path.join(root, "desktop/main.js")).read()
    preload = open(os.path.join(root, "desktop/preload.js")).read()
    assert 'id="stage-save"' in html
    assert "Save composite" in html
    assert "stage-save" in app and "saveFile" in app
    assert "showSaveDialog" in main and "save-file" in main
    assert "saveFile" in preload
