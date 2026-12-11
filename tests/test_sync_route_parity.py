"""Sync-route parity (v0.161.0).

The legacy synchronous routes carried their own copies of the job
logic and had drifted from the async job API the desktop UI uses:
POST /api/generate ignored the Output Module (a video request
silently produced a PNG sequence), trim, max_width (hardcoded
1024px / 48 frames), collision policy, resume, preflight and
settings persistence; POST /api/relight dropped the
settings-adjustment warnings. All four sync routes now run through
the same _run_job, and return its progress stages as progress_log.
"""
import pytest

from amvfx import desktop_api


@pytest.fixture(autouse=True)
def clean_jobs():
    desktop_api.JOBS.clear()
    desktop_api._JOB_CANCEL.clear()
    yield
    desktop_api.JOBS.clear()
    desktop_api._JOB_CANCEL.clear()


@pytest.mark.parametrize("path,kind", [
    ("/api/generate", "generate"),
    ("/api/preset-previews", "preset-previews"),
    ("/api/relight", "relight"),
    ("/api/update/apply", "update-apply"),
])
def test_sync_routes_delegate_to_run_job(monkeypatch, path, kind):
    seen = {}

    def fake_run_job(k, body, progress, cancel_event=None):
        seen["kind"], seen["body"] = k, body
        progress("Working…", 0.5)
        return {"ok": True}

    monkeypatch.setattr(desktop_api, "_run_job", fake_run_job)
    code, payload = desktop_api.handle("POST", path, {"x": 1})
    assert code == 200 and payload["ok"] is True
    assert seen == {"kind": kind, "body": {"x": 1}}
    assert payload["progress_log"] == [
        {"stage": "Working…", "percent": 0.5}]
    # Registered as a job that finished cleanly (conflict guard).
    jobs = list(desktop_api.JOBS.values())
    assert len(jobs) == 1 and jobs[0]["kind"] == kind
    assert jobs[0]["status"] == "done"


def test_sync_generate_refuses_bad_trim_before_models(tmp_path):
    # Old sync route never validated trim: end<=start ran the whole
    # pipeline (after model installs). Now the shared validation
    # refuses it up front, naming the field.
    src = tmp_path / "clip.mp4"
    src.write_bytes(b"not a real clip")
    code, payload = desktop_api.handle("POST", "/api/generate", {
        "input": str(src), "start_frame": 10, "end_frame": 5})
    assert code == 400 and "end_frame" in payload["error"]


def test_sync_generate_refuses_invalid_output_module(tmp_path):
    # VP9 does not belong in MP4; the old sync route ignored the
    # Output Module entirely and would have written a PNG sequence.
    src = tmp_path / "clip.mp4"
    src.write_bytes(b"not a real clip")
    code, payload = desktop_api.handle("POST", "/api/generate", {
        "input": str(src), "output_mode": "video",
        "video_container": "mp4", "video_codec": "vp9"})
    assert code == 400 and "vp9" in payload["error"].lower()


def test_sync_route_error_marks_job_error(monkeypatch):
    def boom(kind, body, progress, cancel_event=None):
        raise RuntimeError("nope")

    monkeypatch.setattr(desktop_api, "_run_job", boom)
    code, payload = desktop_api.handle("POST", "/api/relight", {})
    assert code == 400 and payload["error"] == "nope"
    jobs = list(desktop_api.JOBS.values())
    assert jobs[0]["status"] == "error"
