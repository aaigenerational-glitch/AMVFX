"""Job-folder alias conflict truth (v0.178.0).

The job-conflict guard compared folders with abspath, so the same job
folder reached through a symlink/junction alias (a linked jobs drive,
a synced folder, macOS /tmp -> /private/tmp) did not match: a Relight
and preset-previews could write one folder at once, and the sync
Stage/Looks guard let composites read a folder Generate was
republishing under its alias. _refuse_same_file already used
realpath; the folder guard now does too.
"""
import os
import time

import pytest

from amvfx import desktop_api


@pytest.fixture(autouse=True)
def clean_jobs():
    desktop_api.JOBS.clear()
    desktop_api._JOB_CANCEL.clear()
    yield
    desktop_api.JOBS.clear()
    desktop_api._JOB_CANCEL.clear()


@pytest.fixture()
def aliased(tmp_path):
    real = tmp_path / "jobA"
    real.mkdir()
    alias = tmp_path / "alias"
    try:
        os.symlink(real, alias, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks unavailable")
    return str(real), str(alias)


def test_dir_jobs_conflict_through_symlink_alias(aliased):
    real, alias = aliased
    desktop_api._register_job("relight", {"job_dir": real})
    with pytest.raises(ValueError, match="same job folder"):
        desktop_api._register_job("preset-previews",
                                  {"job_dir": alias})


def test_sync_guard_blocks_alias_folder_and_write_path(aliased):
    real, alias = aliased
    desktop_api._register_job("generate",
                              {"out": real, "input": "clip.mp4"})
    with pytest.raises(ValueError, match="republishing"):
        desktop_api._refuse_job_folder_busy("stage composite",
                                            folders=[alias])
    with pytest.raises(ValueError, match="republishing"):
        desktop_api._refuse_job_folder_busy(
            "look apply",
            write_paths=[os.path.join(alias, "look_frame.png")])


def test_norm_path_resolves_alias_parent_of_new_folder(aliased):
    real, alias = aliased
    assert desktop_api._norm_path(os.path.join(alias, "new_job")) == \
        desktop_api._norm_path(os.path.join(real, "new_job"))


def test_conflict_message_names_how_long_blocker_has_run(tmp_path):
    job, _ = desktop_api._register_job(
        "generate", {"input": str(tmp_path / "clip.mp4")})
    job["started_at"] = time.time() - 185
    with pytest.raises(ValueError, match=r"running for 3m 0\ds"):
        desktop_api._register_job("remove-model", {"model": "alpha"})


def test_running_jobs_reports_elapsed_seconds(tmp_path):
    job, _ = desktop_api._register_job(
        "relight", {"job_dir": str(tmp_path / "jobA")})
    job["started_at"] = time.time() - 42
    rows = desktop_api.running_jobs()
    assert len(rows) == 1
    assert 42 <= rows[0]["elapsed_seconds"] < 60
