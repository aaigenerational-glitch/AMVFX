"""Overnight bundle 19 (v0.278.0): render queue, project file,
CC match frame to reference image (drag-drop).

DOM behaviour verified in a jsdom harness during the build;
these pins keep the contract from drifting. Engine tests run
the real queue worker, project validator and gallery import.
"""
import base64
import json
import os
import threading
import time

import numpy as np
import pytest

ROOT = os.path.join(os.path.dirname(__file__), "..")


def _read(*parts):
    with open(os.path.join(ROOT, *parts)) as fh:
        return fh.read()


HTML = _read("desktop", "renderer", "index.html")
JS = _read("desktop", "renderer", "app.js")
CSS = _read("desktop", "renderer", "styles.css")


def _wait_for(predicate, timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return predicate()


# ---- Render queue ------------------------------------------------

def test_queue_runs_sequentially_with_progress_and_history(
        tmp_path):
    from amvfx import render_queue
    order, gate = [], threading.Event()

    def runner(kind, payload, progress, cancel_event):
        order.append((kind, payload["job_dir"]))
        progress("half", 0.5)
        if payload["job_dir"].endswith("a"):
            gate.wait(5)
        progress("done", 1.0)
        return {"frames": 3, "relit_dir": payload["job_dir"] +
                "/relit", "audio": {"ok": False, "mode": "none",
                                     "note": "silent"}}

    history = str(tmp_path / "render_queue.json")
    queue = render_queue.RenderQueue(runner, history_path=history)
    first = queue.enqueue("relight", {"job_dir": "/jobs/a"})
    second = queue.enqueue("cc", {"job_dir": "/jobs/b",
                                   "stack": [{"uid": "x"}]},
                            label="Grade B")
    assert second["kind"] == "color-render"
    assert second["label"] == "Grade B"
    assert _wait_for(lambda: queue.snapshot()["running"]
                     == first["id"])
    snap = queue.snapshot()
    assert snap["queued_count"] == 1
    assert snap["items"][0]["percent"] >= 50
    gate.set()
    assert _wait_for(lambda: len(queue.snapshot()["history"])
                     == 2)
    assert order == [("relight", "/jobs/a"),
                     ("color-render", "/jobs/b")]
    snap = queue.snapshot()
    assert [h["status"] for h in snap["history"]] == \
        ["done", "done"]
    assert snap["history"][1]["result"]["frames"] == 3
    assert snap["history"][1]["result"]["audio"]["mode"] == \
        "none"
    # History persists across a fresh queue (restart).
    again = render_queue.RenderQueue(runner,
                                     history_path=history)
    assert len(again.snapshot()["history"]) == 2
    assert again.clear_history() == 2
    assert again.snapshot()["history"] == []


def test_queue_cancel_queued_running_pause_move_and_errors(
        tmp_path):
    from amvfx import render_queue
    from amvfx.pipeline import CancelledError
    started = threading.Event()

    def runner(kind, payload, progress, cancel_event):
        if payload["job_dir"].endswith("boom"):
            raise RuntimeError("disk full")
        started.set()
        while not cancel_event.is_set():
            time.sleep(0.01)
        raise CancelledError("stopped")

    queue = render_queue.RenderQueue(
        runner, history_path=str(tmp_path / "q.json"))
    queue.set_paused(True)
    a = queue.enqueue("relight", {"job_dir": "/j/a"})
    b = queue.enqueue("relight", {"job_dir": "/j/b"})
    c = queue.enqueue("timeline",
                      {"timeline": {"job_dir": "/j/c"},
                       "job_dir": "/j/c"})
    assert c["kind"] == "timeline-render"
    # Paused: nothing runs; reorder + cancel-queued work.
    assert queue.snapshot()["running"] is None
    queue.move(c["id"], -1)
    assert [i["id"] for i in queue.snapshot()["items"]] == \
        [a["id"], c["id"], b["id"]]
    result = queue.cancel(b["id"])
    assert result["status"] == "cancelled"
    assert queue.snapshot()["history"][0]["stage"].startswith(
        "Cancelled while queued")
    # Resume: a runs, cancel requests checkpoint stop, then the
    # timeline item runs and is cancelled the same way.
    queue.set_paused(False)
    assert started.wait(5)
    result = queue.cancel(a["id"])
    assert result["cancelling"] is True
    assert _wait_for(lambda: any(
        h["id"] == a["id"] and h["status"] == "cancelled"
        for h in queue.snapshot()["history"]))
    assert _wait_for(lambda: queue.snapshot()["running"]
                     == c["id"])
    queue.cancel(c["id"])
    assert _wait_for(lambda: not queue.snapshot()["items"])
    # Failure is named in history and does not poison the queue.
    queue.enqueue("relight", {"job_dir": "/j/boom"})
    assert _wait_for(lambda: queue.snapshot()["history"] and
                     queue.snapshot()["history"][0]["status"]
                     == "error")
    assert "disk full" in \
        queue.snapshot()["history"][0]["error"]
    assert queue.cancel("nope") is None


def test_queue_validation_and_payload_snapshot():
    from amvfx import render_queue
    queue = render_queue.RenderQueue(
        lambda *a: {}, history_path=None)
    queue.set_paused(True)
    with pytest.raises(ValueError, match="not queueable"):
        queue.enqueue("generate", {"job_dir": "/j"})
    with pytest.raises(ValueError, match="job folder"):
        queue.enqueue("relight", {})
    with pytest.raises(ValueError, match="layer chain"):
        queue.enqueue("color-render", {"job_dir": "/j"})
    with pytest.raises(ValueError, match="timeline"):
        queue.enqueue("timeline-render", {})
    payload = {"job_dir": "/j", "settings": {"glow": 1}}
    queue.enqueue("relight", payload)
    payload["settings"]["glow"] = 99
    snap = queue.snapshot(with_payloads=True)
    assert snap["items"][0]["payload"]["settings"]["glow"] == 1


def test_queue_corrupt_history_named(tmp_path):
    from amvfx import render_queue
    path = tmp_path / "render_queue.json"
    path.write_text("{not json")
    queue = render_queue.RenderQueue(lambda *a: {},
                                     history_path=str(path))
    assert "unreadable" in queue.snapshot()["warning"]
    assert queue.snapshot()["history"] == []


def test_render_queue_api_routes(monkeypatch, tmp_path):
    from amvfx import desktop_api, render_queue
    queue = render_queue.RenderQueue(
        lambda kind, payload, progress, cancel: {"frames": 1},
        history_path=str(tmp_path / "q.json"))
    monkeypatch.setattr(desktop_api, "_RENDER_QUEUE", queue)
    status, result = desktop_api.handle(
        "POST", "/api/render-queue/add",
        {"kind": "relight", "payload": {"job_dir": "/j/a"},
         "label": "A"})
    assert status == 202 and result["item"]["label"] == "A"
    assert _wait_for(lambda: desktop_api.handle(
        "GET", "/api/render-queue")[1]["history"])
    status, result = desktop_api.handle(
        "POST", "/api/render-queue/cancel", {"id": "missing"})
    assert status == 404
    status, result = desktop_api.handle(
        "POST", "/api/render-queue/add", {"kind": "generate"})
    assert status == 400 and "not queueable" in result["error"]
    status, result = desktop_api.handle(
        "POST", "/api/render-queue/pause", {"paused": True})
    assert status == 200 and result["paused"] is True


def test_timeline_render_cancellable(tmp_path):
    from amvfx import desktop_api, timeline
    assert "timeline-render" in desktop_api.CANCELLABLE_KINDS
    job = tmp_path / "job"
    (job / "source").mkdir(parents=True)
    from amvfx import io_utils
    for i in range(3):
        io_utils.save_png(str(job / "source" /
                              f"frame_{i + 1:04d}.png"),
                          np.full((8, 8, 3), 0.5, np.float32))
    (job / "manifest.json").write_text(json.dumps({
        "frames": 3, "fps": 24, "resolution": [8, 8],
        "passes": ["source"], "scene_cuts": []}))
    tl = timeline.build_timeline(str(job))
    event = threading.Event()
    event.set()
    from amvfx.pipeline import CancelledError
    with pytest.raises(CancelledError, match="partial"):
        timeline.render_timeline(
            tl, str(tmp_path / "out"), job_dir=str(job),
            cancel_event=event)


# ---- Project file --------------------------------------------------

def _project(job_dir):
    return {
        "kind": "amvfx-project", "schema": 1, "name": "My Shot!",
        "workspace": {
            "jobs": {"relight_job": job_dir, "cc_job": job_dir,
                     "generate_input": "/nope/clip.mp4"},
            "fields": {"gen-profile": "lite", "gen-crf": "18",
                       "bogus-field": 1, "gen-start": {"x": 1}},
            "relight": {"settings": {"glow_strength": 0.4},
                        "preset": ""},
            "color": {"stack": [{
                "uid": "a", "effect_id": "colour.exposure",
                "name": "Exposure", "enabled": True,
                "opacity": 100, "blend": "normal",
                "target": "frame", "locked": False,
                "params": {"exposure": 1.2}}]},
            "timeline": None,
            "settings": {"theme": "sakura", "cc_draft": {"x": 1},
                         "unknown_setting": True},
            "render_queue": [
                {"kind": "cc", "label": "Grade",
                 "payload": {"job_dir": job_dir, "stack": [1]}},
                {"kind": "generate", "payload": {}}],
        },
    }


def test_project_validate_cleans_and_warns(tmp_path):
    from amvfx import project
    result = project.validate_project(_project(str(tmp_path)))
    cleaned = result["project"]
    assert result["filename"] == "My_Shot.amvfxproj"
    ws = cleaned["workspace"]
    assert ws["fields"] == {"gen-profile": "lite",
                            "gen-crf": "18"}
    assert ws["settings"] == {"theme": "sakura"}
    assert ws["color"]["stack"][0]["effect_id"] == \
        "colour.exposure"
    assert ws["render_queue"][0]["kind"] == "color-render"
    assert len(ws["render_queue"]) == 1
    warnings = " ".join(result["warnings"])
    assert "bogus-field" in warnings
    assert "unknown_setting" in warnings
    assert "Generate input not found" in warnings
    # Round-trip through text (save -> open).
    again = project.parse_project_text(json.dumps(cleaned))
    assert again["project"]["name"] == "My Shot!"


def test_project_refuses_wrong_kind_schema_and_junk():
    from amvfx import project
    with pytest.raises(ValueError, match="not an AMVFX project"):
        project.validate_project({"kind": "other", "schema": 1,
                                  "workspace": {}})
    with pytest.raises(ValueError, match="schema 99"):
        project.validate_project(
            {"kind": "amvfx-project", "schema": 99,
             "workspace": {}})
    with pytest.raises(ValueError, match="not valid JSON"):
        project.parse_project_text("{oops")
    with pytest.raises(ValueError, match="empty"):
        project.parse_project_text("  ")
    with pytest.raises(ValueError, match="timeline is invalid"):
        bad = _project("/tmp")
        bad["workspace"]["timeline"] = {"kind": "nope"}
        project.validate_project(bad)


def test_project_api_route(tmp_path):
    from amvfx import desktop_api
    status, result = desktop_api.handle(
        "POST", "/api/project/validate",
        {"project": _project(str(tmp_path))})
    assert status == 200
    assert result["filename"].endswith(".amvfxproj")
    status, result = desktop_api.handle(
        "POST", "/api/project/validate",
        {"text": json.dumps(_project(str(tmp_path)))})
    assert status == 200 and result["project"]["schema"] == 1


# ---- Reference match ----------------------------------------------

def test_import_reference_path_and_data_url(tmp_path,
                                            monkeypatch):
    from amvfx import gallery, io_utils
    monkeypatch.setenv("AMVFX_USER_DIR", str(tmp_path / "user"))
    ref = tmp_path / "warm_reference.png"
    img = np.zeros((24, 32, 3), np.float32)
    img[..., 0], img[..., 1], img[..., 2] = 0.9, 0.55, 0.25
    io_utils.save_png(str(ref), img)
    still = gallery.import_reference(path=str(ref))
    assert still["source"] == "reference"
    assert still["name"] == "warm_reference"
    assert os.path.isfile(still["path"])
    data_url = "data:image/png;base64," + base64.b64encode(
        ref.read_bytes()).decode()
    still2 = gallery.import_reference(data_url=data_url,
                                      name="dropped")
    assert still2["source"] == "reference"
    stills, warnings = gallery.list_stills()
    assert len(stills) == 2 and not warnings
    with pytest.raises(ValueError, match="not found"):
        gallery.import_reference(path=str(tmp_path / "no.png"))
    junk = tmp_path / "junk.png"
    junk.write_bytes(b"not an image")
    with pytest.raises(ValueError, match="decoded"):
        gallery.import_reference(path=str(junk))
    with pytest.raises(ValueError, match="image data URL"):
        gallery.import_reference(data_url="data:text/plain,x")
    with pytest.raises(ValueError, match="must be an image"):
        gallery.import_reference(path=str(__file__))


def test_reference_shot_match_end_to_end(tmp_path, monkeypatch):
    """Dropped reference -> gallery -> shot-match estimate layers
    move a cool frame toward the warm reference."""
    from amvfx import desktop_api, gallery, io_utils
    monkeypatch.setenv("AMVFX_USER_DIR", str(tmp_path / "user"))
    job = tmp_path / "job"
    (job / "source").mkdir(parents=True)
    cool = np.zeros((24, 32, 3), np.float32)
    cool[..., 0], cool[..., 1], cool[..., 2] = 0.25, 0.45, 0.8
    io_utils.save_png(str(job / "source" / "frame_0001.png"),
                      cool)
    ref = tmp_path / "warm.png"
    warm = np.zeros((24, 32, 3), np.float32)
    warm[..., 0], warm[..., 1], warm[..., 2] = 0.85, 0.55, 0.3
    io_utils.save_png(str(ref), warm)
    status, result = desktop_api.handle(
        "POST", "/api/gallery/reference", {"path": str(ref)})
    assert status == 200
    still_id = result["still"]["id"]
    status, match = desktop_api.handle(
        "POST", "/api/gallery/shot-match",
        {"still_id": still_id, "job_dir": str(job), "frame": 0,
         "stack": [], "strength": 1.0})
    assert status == 200
    assert match["layers"], "estimate layers expected"
    assert match["params"]["temperature"] > 0  # warm it up


# ---- UI pins --------------------------------------------------------

def test_queue_project_reference_ui():
    for element_id in ("project-panel", "project-name",
                       "project-save", "project-open",
                       "project-file", "render-queue-panel",
                       "rq-items", "rq-history", "rq-pause",
                       "rq-clear-history", "rel-queue-render",
                       "cc-queue-render", "cc-reference-drop",
                       "cc-reference-file"):
        assert f'id="{element_id}"' in HTML, element_id
    assert 'accept=".amvfxproj,application/json"' in HTML
    assert "rel-tl-queue-render" in JS
    for fn in ("enqueueRender", "queueRelightRender",
               "queueCcRender", "queueTimelineRender",
               "refreshRenderQueue", "collectProject",
               "saveProject", "applyProject", "openProjectText",
               "importReferenceFile", "initReferenceDrop"):
        assert f"function {fn}" in JS or \
            f"async function {fn}" in JS, fn
    assert "/api/render-queue/add" in JS
    assert "/api/project/validate" in JS
    assert "/api/gallery/reference" in JS
    # Opening a project restores queued renders paused.
    assert "PAUSED (Resume queue" in JS
    # Palette actions.
    for label in ("Queue relight render",
                  "Save project (.amvfxproj)",
                  "Match frame to reference image"):
        assert label in JS
    # Reference stills are labelled as references, not CC grabs.
    assert '"Reference"' in JS


def test_walls_and_forced_colors_bundle19():
    for sel in (".rq-row", ".rq-bar", ".rq-fill",
                ".cc-reference-drop", ".project-panel",
                ".render-queue-panel"):
        assert sel in CSS, sel
    assert "@media (max-width:720px)" in CSS
    final = CSS[CSS.rindex("@media (forced-colors: active)"):]
    for sel in (".rq-row", ".rq-fill", ".cc-reference-drop",
                ".project-panel", ".cc-gallery",
                ".audio-wave canvas"):
        assert sel in final, sel
    assert "CanvasText" in final and "Highlight" in final
