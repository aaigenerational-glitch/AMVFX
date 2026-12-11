"""Stage & Looks on generated jobs (sequence + video mode), v0.120.0.

Stage used to accept still files only: a video-mode job could not be
staged at all, and a job folder pasted into Looks failed with
"Could not read image" despite source/alpha/depth passes existing.
"""
import json
import os

import cv2
import numpy as np
import pytest

from amvfx import desktop_api, io_utils


def _frame(color, alpha_box=True):
    img = np.zeros((40, 60, 3), np.float32)
    img[:] = color
    alpha = np.zeros((40, 60), np.float32)
    if alpha_box:
        alpha[10:35, 20:40] = 1.0
        img[10:35, 20:40] = (1.0, 0.2, 0.2)
    return img, alpha


def _seq_job(tmp_path, with_alpha=True):
    job = tmp_path / "job"
    for i in range(3):
        img, alpha = _frame((0.1 * i, 0.2, 0.3))
        io_utils.save_png(str(job / "source" / f"frame_{i:04d}.png"), img)
        if with_alpha:
            io_utils.save_png(str(job / "alpha" / f"frame_{i:04d}.png"),
                              alpha)
        io_utils.save_png(str(job / "depth" / f"frame_{i:04d}.png"),
                          np.full((40, 60), 0.5, np.float32))
    (job / "manifest.json").write_text(json.dumps(
        {"frames": 3, "fps": 24, "exports": {"output_mode": "sequence"}}))
    return str(job)


def _plate(tmp_path):
    plate = np.zeros((60, 90, 3), np.float32)
    plate[:] = (0.2, 0.4, 0.6)
    path = str(tmp_path / "plate.png")
    io_utils.save_png(path, plate)
    return path


def test_stage_from_sequence_job_uses_alpha_and_depth(tmp_path, monkeypatch):
    monkeypatch.setenv("AMVFX_USER_DIR", str(tmp_path / "user"))
    job = _seq_job(tmp_path)
    code, r = desktop_api.handle("POST", "/api/stage", {
        "character": job, "plate": _plate(tmp_path), "frame": 99})
    assert code == 200, r
    assert r["frame_info"]["frame"] == 2  # clamped, not an error
    assert r["frame_info"]["frame_count"] == 3
    assert r["frame_info"]["alpha_from"] == "alpha pass"
    assert r["frame_info"]["depth_from"] == "depth pass"
    # The clamp is named, not silent (frame 99 of a 3-frame job).
    assert r["warnings"] == [
        "frame index 99 is outside this job's 3 frame(s); "
        "showing frame index 2"]
    assert os.path.isfile(r["path"])


def test_stage_from_video_job_and_plate_job(tmp_path, monkeypatch):
    monkeypatch.setenv("AMVFX_USER_DIR", str(tmp_path / "user"))
    job = tmp_path / "vjob"
    job.mkdir()
    for name in ("source", "alpha"):
        writer = cv2.VideoWriter(
            str(job / f"{name}.mp4"),
            cv2.VideoWriter_fourcc(*"mp4v"), 24, (60, 40))
        assert writer.isOpened()
        for i in range(3):
            img, alpha = _frame((0.0, 0.2, 0.3))
            arr = img if name == "source" else np.repeat(
                alpha[:, :, None], 3, axis=2)
            writer.write(cv2.cvtColor(io_utils.to_uint8(arr),
                                      cv2.COLOR_RGB2BGR))
        writer.release()
    (job / "manifest.json").write_text(json.dumps(
        {"frames": 3, "fps": 24, "exports": {"output_mode": "video"}}))
    plate_job = _seq_job(tmp_path / "p")
    code, r = desktop_api.handle("POST", "/api/stage", {
        "job_dir": str(job), "plate": plate_job, "frame": 1})
    assert code == 200, r
    assert r["frame_info"]["alpha_from"] == "alpha pass"
    assert r["frame_info"]["plate_job_dir"] == plate_job
    assert os.path.isfile(r["path"])


def test_stage_job_without_alpha_warns_opaque(tmp_path, monkeypatch):
    monkeypatch.setenv("AMVFX_USER_DIR", str(tmp_path / "user"))
    job = _seq_job(tmp_path, with_alpha=False)
    code, r = desktop_api.handle("POST", "/api/stage", {
        "character": job, "plate": _plate(tmp_path)})
    assert code == 200, r
    assert r["frame_info"]["alpha_from"] is None
    assert any("no alpha pass" in w for w in r["warnings"])


def test_stage_empty_job_and_bad_frame_are_clean_errors(tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    code, r = desktop_api.handle("POST", "/api/stage", {
        "character": str(empty), "plate": _plate(tmp_path)})
    assert code == 400 and "no source frames" in r["error"]
    job = _seq_job(tmp_path / "j")
    code, r = desktop_api.handle("POST", "/api/stage", {
        "character": job, "plate": _plate(tmp_path), "frame": 1.5})
    assert code == 400 and "bad frame" in r["error"]


def test_looks_previews_and_apply_on_job_frame(tmp_path, monkeypatch):
    monkeypatch.setenv("AMVFX_USER_DIR", str(tmp_path / "user"))
    job = _seq_job(tmp_path)
    code, r = desktop_api.handle("POST", "/api/looks/previews",
                                 {"image": job, "frame": 2})
    assert code == 200, r
    assert r["frame_info"] == {"job_dir": job, "frame": 2,
                               "frame_count": 3}
    assert r["previews"] and os.path.isfile(r["previews"][0]["path"])
    code, r = desktop_api.handle("POST", "/api/looks/apply", {
        "image": job, "frame": 1, "look": r["previews"][0]["name"],
        "export_cube": True})
    assert code == 200, r
    assert r["out"] == os.path.join(job, "look_frame_0001.png")
    assert os.path.isfile(r["out"]) and os.path.isfile(r["exported_cube"])
    # source frames untouched
    assert os.path.isfile(os.path.join(job, "source", "frame_0001.png"))
