"""Desktop job conflict guard (v0.137.0).

The renderer only disables the progress bar a job started from, so
tabs could run conflicting work at once: Generate while Models
removed its model, two Generates into one folder, relight into a
folder being regenerated, update swapping code under a running job.
The engine now refuses conflicting starts (async and legacy sync
routes alike) with a plain reason.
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


def fake_running(kind, body=None):
    job, _ = desktop_api._register_job(kind, body or {})
    return job


def test_generate_blocks_model_removal_and_second_generate(tmp_path):
    fake_running("generate", {"input": str(tmp_path / "clip.mp4")})
    with pytest.raises(ValueError, match="already running"):
        desktop_api._register_job("remove-model", {"model": "alpha"})
    with pytest.raises(ValueError, match="two Generate"):
        desktop_api._register_job(
            "generate", {"input": str(tmp_path / "other.mp4")})
    code, payload = desktop_api.handle(
        "POST", "/api/job/start",
        {"kind": "install-profile", "profile": "gpu"})
    assert code == 400 and "already running" in payload["error"]


def test_same_folder_dir_jobs_conflict_different_folders_pass(tmp_path):
    a, b = str(tmp_path / "jobA"), str(tmp_path / "jobB")
    fake_running("relight", {"job_dir": a})
    with pytest.raises(ValueError, match="same job folder"):
        desktop_api._register_job("preset-previews", {"job_dir": a + "/"})
    job, _ = desktop_api._register_job("preset-previews",
                                       {"job_dir": b})
    assert job["target"].endswith("jobB")


def test_generate_default_folder_conflicts_with_relight_of_it(tmp_path):
    src = str(tmp_path / "clip.mp4")
    fake_running("generate", {"input": src})
    default_out = desktop_api._default_out(src)
    with pytest.raises(ValueError, match="same job folder"):
        desktop_api._register_job("relight", {"job_dir": default_out})


def test_update_apply_conflicts_with_any_job_and_vice_versa(tmp_path):
    fake_running("preset-previews", {"job_dir": str(tmp_path)})
    with pytest.raises(ValueError, match="replaces the app code"):
        desktop_api._register_job("update-apply", {})
    desktop_api.JOBS.clear()
    fake_running("update-apply", {})
    with pytest.raises(ValueError, match="already running"):
        desktop_api._register_job("install-model", {"model": "x"})


def test_model_jobs_serialise_but_relight_can_run_beside(tmp_path):
    fake_running("install-model", {"model": "alpha"})
    with pytest.raises(ValueError, match="model cache"):
        desktop_api._register_job("remove-model", {"model": "depth"})
    job, _ = desktop_api._register_job(
        "relight", {"job_dir": str(tmp_path / "job")})
    assert job["status"] == "running"


def test_finished_jobs_do_not_block_and_unknown_kinds_unchanged():
    job = fake_running("generate", {"input": "/tmp/clip.mp4"})
    desktop_api._finish_sync_job(job)
    job2, _ = desktop_api._register_job("remove-model",
                                        {"model": "alpha"})
    assert job2["status"] == "running"
    # legacy unknown kind still registers (async error path)
    job3, _ = desktop_api._register_job("bogus-kind", {})
    assert job3["kind"] == "bogus-kind"


def test_sync_routes_share_the_guard(tmp_path):
    fake_running("generate", {"input": str(tmp_path / "clip.mp4")})
    code, payload = desktop_api.handle(
        "POST", "/api/relight",
        {"job_dir": desktop_api._default_out(
            str(tmp_path / "clip.mp4"))})
    assert code == 400 and "already running" in payload["error"]
    code, payload = desktop_api.handle("POST", "/api/update/apply", {})
    assert code == 400 and "already running" in payload["error"]


def test_running_jobs_snapshot_for_status(tmp_path):
    fake_running("relight", {"job_dir": str(tmp_path / "job")})
    snap = desktop_api.running_jobs()
    assert len(snap) == 1
    assert snap[0]["kind"] == "relight"
    assert snap[0]["target"].endswith("job")
    assert snap[0]["started_at"] > 0
