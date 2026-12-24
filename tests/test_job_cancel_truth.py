"""Job Cancel truth (v0.165.0).

Every desktop job used to show a Cancel button, but only generate
and relight ever checked the cancel event: preset previews, model
installs, update-apply and model remove/prune ignored it while the
UI said "Cancelling..." and the job ran to completion. The desktop
also ignored the cancel response, so a failed/refused cancel left a
disabled "Cancelling..." button, and the poll loop painted the
job's stage over the cancelling text within 350 ms. Cancelled
messages were generate-worded for every kind.
"""
import os
import threading

import pytest

from amvfx import desktop_api, models_library, pipeline, relight

APP_JS = os.path.join(os.path.dirname(__file__), "..", "desktop",
                      "renderer", "app.js")


def _running_job(job_id, kind):
    desktop_api.JOBS[job_id] = {
        "id": job_id, "kind": kind, "status": "running",
        "percent": 10, "stage": "Working", "result": None,
        "error": None, "target": "",
        "cancellable": kind in desktop_api.CANCELLABLE_KINDS,
        "cancel_requested": False, "started_at": 0}
    desktop_api._JOB_CANCEL[job_id] = threading.Event()


def _drop(job_id):
    desktop_api.JOBS.pop(job_id, None)
    desktop_api._JOB_CANCEL.pop(job_id, None)


def test_only_checkpointed_kinds_are_cancellable():
    assert desktop_api.CANCELLABLE_KINDS == {
        "generate", "relight", "preset-previews",
        "install-model", "install-profile", "color-render",
        "timeline-render", "export-pieces"}
    for kind in ("update-apply", "remove-model",
                 "prune-model-incomplete"):
        assert kind in desktop_api._NON_CANCELLABLE_REASON


def test_cancel_refused_for_non_cancellable_running_job():
    _running_job("updjob165", "update-apply")
    try:
        code, payload = desktop_api.handle(
            "POST", "/api/job/cancel", {"id": "updjob165"})
        assert code == 200 and payload["cancelling"] is False
        assert "half-updated" in payload["reason"]
        assert not desktop_api._JOB_CANCEL["updjob165"].is_set()
        assert desktop_api.JOBS["updjob165"]["cancel_requested"] is False
    finally:
        _drop("updjob165")


def test_cancel_accepted_records_request_and_repeat():
    _running_job("genjob165", "generate")
    try:
        code, payload = desktop_api.handle(
            "POST", "/api/job/cancel", {"id": "genjob165"})
        assert code == 200 and payload["cancelling"] is True
        assert payload["already_requested"] is False
        assert desktop_api._JOB_CANCEL["genjob165"].is_set()
        assert desktop_api.JOBS["genjob165"]["cancel_requested"] is True
        code, payload = desktop_api.handle(
            "POST", "/api/job/cancel", {"id": "genjob165"})
        assert payload["cancelling"] is True
        assert payload["already_requested"] is True
        running = {j["id"]: j for j in desktop_api.running_jobs()}
        assert running["genjob165"]["cancellable"] is True
        assert running["genjob165"]["cancel_requested"] is True
    finally:
        _drop("genjob165")


def test_cancelled_stage_wording_is_per_kind():
    assert "no manifest" in desktop_api._CANCELLED_STAGE["generate"]
    assert "previous render" in desktop_api._CANCELLED_STAGE["relight"]
    assert "Repair" in desktop_api._CANCELLED_STAGE["install-model"]
    for kind in desktop_api.CANCELLABLE_KINDS:
        assert kind in desktop_api._CANCELLED_STAGE


def test_preset_previews_cancel_checkpoint(tmp_path):
    import cv2
    import numpy as np
    job = tmp_path / "job"
    (job / "source").mkdir(parents=True)
    cv2.imwrite(str(job / "source" / "frame_0000.png"),
                np.zeros((8, 8, 3), np.uint8))
    event = threading.Event()
    event.set()
    with pytest.raises(pipeline.CancelledError,
                       match="preset previews cancelled"):
        relight.preset_previews(str(job), cancel_event=event)


def test_model_install_cancel_checkpoints_no_network():
    event = threading.Event()
    event.set()
    with pytest.raises(pipeline.CancelledError,
                       match="model install cancelled"):
        models_library.install_model("depth", cancel_event=event)
    with pytest.raises(pipeline.CancelledError,
                       match="model install cancelled"):
        models_library.ensure_profile_ready("lite",
                                            cancel_event=event)


def test_desktop_cancel_button_truth():
    src = open(APP_JS).read()
    assert "cancelBtn.hidden = !started.cancellable" in src
    assert "Cancel not accepted" in src
    assert "job.cancel_requested" in src
    # Cancelled message comes from the engine's per-kind stage, not
    # a hardcoded generate sentence for every kind.
    assert "no manifest written, partial files incomplete" not in src
