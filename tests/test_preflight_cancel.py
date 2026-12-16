"""v0.116.0: generate preflight + cooperative cancellation.

Preflight must fail fast (missing/undecodable input, output path is a
file, trim past EOF) before any model work; cancellation must stop a
generate at a frame checkpoint and never write a manifest.
"""
import os
import threading

import numpy as np
import pytest

from amvfx import desktop_api, pipeline, preflight


def _write_png(path, h=16, w=20):
    import cv2
    img = np.zeros((h, w, 3), np.uint8)
    img[:, :, 1] = 200  # green screen for chroma
    assert cv2.imwrite(str(path), img)
    return str(path)


def test_preflight_ok_image(tmp_path):
    src = _write_png(tmp_path / "in.png")
    rep = preflight.check_generate(src, str(tmp_path / "out"),
                                   passes=["source", "alpha"],
                                   alpha_backend="chroma")
    assert rep["ok"], rep["errors"]
    assert rep["info"]["kind"] == "image"
    assert rep["info"]["resolution"] == [20, 16]
    assert rep["info"]["frames_estimate"] == 1
    assert "Preflight OK" in preflight.summary_line(rep)


def test_preflight_missing_input_blocks(tmp_path):
    rep = preflight.check_generate(str(tmp_path / "nope.png"),
                                   str(tmp_path / "out"),
                                   passes=["source"])
    assert not rep["ok"]
    assert any("input not found" in e for e in rep["errors"])


def test_preflight_undecodable_and_output_is_file(tmp_path):
    bad = tmp_path / "bad.png"
    bad.write_bytes(b"not an image at all")
    out_file = tmp_path / "afile"
    out_file.write_text("x")
    rep = preflight.check_generate(str(bad), str(out_file),
                                   passes=["source"])
    assert not rep["ok"]
    assert any("could not decode image" in e for e in rep["errors"])
    assert any("not a folder" in e for e in rep["errors"])


def test_preflight_missing_ffmpeg_is_warning_not_block(tmp_path,
                                                        monkeypatch):
    import cv2
    src = str(tmp_path / "clip.mp4")
    writer = cv2.VideoWriter(src, cv2.VideoWriter_fourcc(*"mp4v"),
                             12.0, (20, 16))
    assert writer.isOpened()
    writer.write(np.full((16, 20, 3), 128, np.uint8))
    writer.release()
    monkeypatch.setattr(preflight.shutil, "which", lambda _: None)
    rep = preflight.check_generate(src, str(tmp_path / "out"),
                                   passes=["source"], export_video=True)
    assert any("ffmpeg not found" in w for w in rep["warnings"])


def test_preflight_gpu_dep_missing_blocks(tmp_path, monkeypatch):
    src = _write_png(tmp_path / "in.png")
    monkeypatch.setattr(preflight, "_dep_missing",
                        lambda name: name in ("torch", "diffusers"))
    rep = preflight.check_generate(src, str(tmp_path / "out"),
                                   profile="gpu",
                                   passes=["basecolor"])
    assert not rep["ok"]
    assert any("torch is not installed" in e for e in rep["errors"])


def test_run_preflight_failure_writes_no_manifest(tmp_path):
    out = tmp_path / "out"
    with pytest.raises(RuntimeError, match="preflight failed"):
        pipeline.run(str(tmp_path / "missing.png"), str(out),
                     passes=["source"])
    assert not (out / "manifest.json").exists()


def test_generate_cancel_mid_stage():
    # Distinct frames (identical = held, reused since v0.205).
    frames = [np.full((8, 8, 3), 0.15 * i, np.float32)
              for i in range(5)]
    for f in frames:
        f[:, :, 1] = 0.8
    event = threading.Event()
    seen = []

    def progress(msg, fraction=None):
        seen.append(msg)
        if "frame 2/5" in msg:
            event.set()

    with pytest.raises(pipeline.CancelledError, match="cancelled"):
        pipeline.generate(frames, passes=["alpha"],
                          alpha_backend="chroma", progress=progress,
                          cancel_event=event)
    assert any("frame 2/5" in m for m in seen)
    assert not any("frame 4/5" in m for m in seen)


def test_run_cancelled_writes_no_manifest(tmp_path):
    src = _write_png(tmp_path / "in.png")
    out = tmp_path / "out"
    event = threading.Event()
    event.set()
    with pytest.raises(pipeline.CancelledError):
        pipeline.run(src, str(out), passes=["source", "alpha"],
                     alpha_backend="chroma", cancel_event=event)
    assert not (out / "manifest.json").exists()


def test_run_records_preflight_in_manifest(tmp_path):
    src = _write_png(tmp_path / "in.png")
    out = tmp_path / "out"
    manifest = pipeline.run(src, str(out), passes=["source", "alpha"],
                            alpha_backend="chroma", export_mp4=False,
                            export_exr=False)
    assert manifest["preflight"]["info"]["kind"] == "image"
    assert manifest["preflight"]["info"]["resolution"] == [20, 16]
    assert (out / "manifest.json").exists()


def test_desktop_cancel_unknown_and_finished_job():
    code, payload = desktop_api.handle(
        "POST", "/api/job/cancel", {"id": "nope"})
    assert code == 404
    desktop_api.JOBS["donejob123"] = {
        "id": "donejob123", "kind": "generate", "status": "done",
        "percent": 100, "stage": "Done", "result": None, "error": None}
    try:
        code, payload = desktop_api.handle(
            "POST", "/api/job/cancel", {"id": "donejob123"})
        assert code == 200 and payload["cancelling"] is False
    finally:
        desktop_api.JOBS.pop("donejob123", None)


def test_desktop_preflight_endpoint(tmp_path):
    src = _write_png(tmp_path / "in.png")
    code, payload = desktop_api.handle(
        "POST", "/api/preflight",
        {"input": src, "out": str(tmp_path / "out"),
         "passes": ["source"]})
    assert code == 200 and payload["ok"]
    code, payload = desktop_api.handle(
        "POST", "/api/preflight",
        {"input": str(tmp_path / "gone.png"), "passes": ["source"]})
    assert code == 200 and not payload["ok"] and payload["errors"]


def test_desktop_generate_preflight_runs_before_model_install(
        tmp_path, monkeypatch):
    """Regression: missing input used to surface only after models
    were installed. ensure_profile_ready must not be reached."""
    from amvfx import models_library
    called = []
    monkeypatch.setattr(models_library, "ensure_profile_ready",
                        lambda *a, **k: called.append(True))
    with pytest.raises(RuntimeError, match="preflight failed"):
        desktop_api._run_job(
            "generate",
            {"input": str(tmp_path / "missing.png"), "profile": "lite"},
            progress=lambda *a: None)
    assert called == []
