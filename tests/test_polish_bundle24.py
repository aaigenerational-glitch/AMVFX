"""Overnight bundle 24 (v0.289.0): proxy preview quality,
render work area, CC split two grades, Relight light gizmo.

DOM behaviour verified in a jsdom harness during the build
(real status/effects/looks payloads, stubbed settings/job
routes): 56/56 checks — no duplicate ids, proxy selects
balanced, work-area bars + gizmo canvas + grade-B overlay
built, preview widths (balanced 960 / drag 480 / full 0 /
full-drag cap 720), gizmo projection front/right/back,
Relight live preview at 960, work-area set-in/O-key/typed
1-based/sync/note/payload/other-job-null, queued relight +
CC render carry frame_range, CC preview 960, snapshot Split
button, grades mode renders B clipped right with A/B labels,
split slider, A edit leaves B stack untouched, Swap A/B,
Clear B, proxy change syncs both selects + saves + both
previews at 480, Full at width 0, gizmo arrows orbit key,
+ distance, gizmo moves selected fill not key, CC status
names work area, clear work area, palette entries, no
uncaught errors. Engine tests below run real renders.
"""

import json
import os
import shutil

import numpy as np
import pytest

from amvfx import desktop_api, effects, io_utils, relight

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as fh:
        return fh.read()


HTML = _read("desktop", "renderer", "index.html")
JS = _read("desktop", "renderer", "app.js")
CSS = _read("desktop", "renderer", "styles.css")

STACK = [{"effect_id": "colour.exposure",
          "params": {"exposure": 1.6, "contrast": 1.0}}]


def _job(tmp_path, frames=6, width=64, height=36):
    job = tmp_path / "clip_amvfx"
    (job / "source").mkdir(parents=True)
    (job / "alpha").mkdir()
    for i in range(frames):
        img = np.full((height, width, 3), 0.25 + 0.05 * i,
                      np.float32)
        img[..., 0] = 0.5
        io_utils.save_png(
            str(job / "source" / f"frame_{i:04d}.png"), img)
        alpha = np.zeros((height, width), np.float32)
        alpha[6:30, 16:48] = 1.0
        io_utils.save_png(
            str(job / "alpha" / f"frame_{i:04d}.png"), alpha)
    (job / "manifest.json").write_text(json.dumps(
        {"frames": frames, "fps": 24}))
    return job


# ---- Proxy preview quality (engine) ---------------------------

def test_preview_quality_setting_validated():
    from amvfx.settings import (PREVIEW_QUALITY_WIDTHS,
                                validate_settings)
    assert PREVIEW_QUALITY_WIDTHS == {"proxy": 480,
                                      "balanced": 960,
                                      "full": 0}
    warnings = []
    out = validate_settings({}, warnings)
    assert out["preview_quality"] == "balanced"
    assert warnings == []
    out = validate_settings({"preview_quality": "Proxy"})
    assert out["preview_quality"] == "proxy"
    warnings = []
    out = validate_settings({"preview_quality": "ultra"},
                            warnings)
    assert out["preview_quality"] == "balanced"
    assert any("preview_quality" in w for w in warnings)


def test_cc_apply_preview_width_downscales_and_names(tmp_path):
    job = _job(tmp_path, frames=2, width=320, height=180)
    code, body = desktop_api.handle(
        "POST", "/api/effects/apply",
        {"job_dir": str(job), "frame": 0, "stack": STACK,
         "preview_width": 160})
    assert code == 200, body
    assert body["preview_width"] == 160
    assert any("proxy preview at 160px" in n
               for n in body["notes"])
    out = io_utils.load_image(body["path"])
    assert out.shape[1] == 160
    before = io_utils.load_image(body["before_path"])
    assert before.shape[1] == 160  # registered with after
    # Full width: no downscale, no proxy note.
    code, body = desktop_api.handle(
        "POST", "/api/effects/apply",
        {"job_dir": str(job), "frame": 0, "stack": STACK,
         "preview_width": 0})
    assert code == 200 and body["preview_width"] == 320
    assert not any("proxy preview" in n for n in body["notes"])
    # Junk widths refused by name, never silently full-res.
    for bad in ("wide", True, 80, 99999):
        code, body = desktop_api.handle(
            "POST", "/api/effects/apply",
            {"job_dir": str(job), "frame": 0, "stack": STACK,
             "preview_width": bad})
        assert code == 400, (bad, body)
        assert "preview_width" in body["error"]


def test_relight_frame_preview_width_full_and_proxy(tmp_path):
    job = _job(tmp_path, frames=2, width=320, height=180)
    body = desktop_api.relight_frame_preview(
        {"job_dir": str(job), "frame": 0, "preview_width": 160})
    assert body["preview_width"] == 160
    assert body["preview_scale"] == pytest.approx(0.5)
    body = desktop_api.relight_frame_preview(
        {"job_dir": str(job), "frame": 0, "preview_width": 0})
    assert body["preview_width"] == 320  # full, not capped 720
    assert body["preview_scale"] == 1.0


# ---- Render work area (engine) --------------------------------

def test_clean_frame_range_contract():
    assert relight.clean_frame_range(None, 10) == (0, None, [])
    assert relight.clean_frame_range([2, 5], 10)[:2] == (2, 5)
    assert relight.clean_frame_range(
        {"start": 3, "end": None}, 10)[:2] == (3, None)
    start, end, warnings = relight.clean_frame_range(
        [2, 99], 10)
    assert (start, end) == (2, 9)
    assert any("clamped" in w for w in warnings)
    for bad in ([5, 2], [-1, 3], [10, 12], [1.5, 3],
                [True, 3], "2-5", [1], {"start": "x"}):
        with pytest.raises(ValueError):
            relight.clean_frame_range(bad, 10)


def test_relight_work_area_sequence_keeps_numbers(tmp_path):
    job = _job(tmp_path, frames=6)
    progress = []
    record = relight.relight_job(
        str(job), frame_range={"start": 2, "end": 4},
        progress=lambda msg, frac: progress.append((msg, frac)))
    assert record["frames"] == 3
    assert record["frame_range"] == {"start": 2, "end": 4}
    assert sorted(os.listdir(job / "relit")) == [
        "frame_0002.png", "frame_0003.png", "frame_0004.png"]
    assert record["first_frame"].endswith("frame_0002.png")
    assert any("work area: rendering frames 3-5 of 6" in w
               for w in record["warnings"])
    assert progress[-1][0].startswith("Relighting frame 3/3")
    assert progress[-1][1] == 1.0
    # A full render afterwards replaces the partial sequence
    # exclusively (no stale partial tail survives).
    record = relight.relight_job(str(job))
    assert record["frames"] == 6
    assert record["frame_range"] is None
    assert len(os.listdir(job / "relit")) == 6


def test_cc_work_area_sequence_and_single_frame(tmp_path):
    job = _job(tmp_path, frames=6)
    record = effects.render_stack_job(
        str(job), STACK, frame_range=[1, 3])
    assert record["frames"] == 3
    assert record["frame_range"] == {"start": 1, "end": 3}
    assert sorted(os.listdir(job / "color")) == [
        "frame_0001.png", "frame_0002.png", "frame_0003.png"]
    assert record["first_frame"].endswith("frame_0001.png")
    # One-frame work area forces sequence like a 1-frame job.
    record = effects.render_stack_job(
        str(job), STACK, output_mode="video",
        frame_range=[2, 2])
    assert record["output_mode"] == "sequence"
    assert any("single-frame work area" in w
               for w in record["warnings"])
    assert sorted(os.listdir(job / "color")) == [
        "frame_0002.png"]


@pytest.mark.skipif(not shutil.which("ffmpeg"),
                    reason="ffmpeg not available")
def test_work_area_video_renders_range_only(tmp_path):
    job = _job(tmp_path, frames=6)
    record = effects.render_stack_job(
        str(job), STACK, output_mode="video",
        frame_range=[2, 4])
    assert record["frames"] == 3
    assert (job / "color.mp4").is_file()
    assert not list((job / "color").glob("frame_*.png")) \
        if (job / "color").is_dir() else True
    record = relight.relight_job(
        str(job), output_mode="video", frame_range=[3, 5])
    assert record["frames"] == 3
    assert (job / "relit.mp4").is_file()
    assert record["frame_range"] == {"start": 3, "end": 5}


def test_work_area_refusals_before_writing(tmp_path):
    job = _job(tmp_path, frames=4)
    with pytest.raises(ValueError, match="work area"):
        relight.relight_job(str(job), frame_range=[9, 10])
    with pytest.raises(ValueError, match="work area"):
        effects.render_stack_job(str(job), STACK,
                                 frame_range=[3, 1])
    assert not (job / "relit").exists()
    assert not (job / "color").exists()


def test_audio_carry_start_offset_named(monkeypatch, tmp_path):
    from amvfx import audio
    seen = {}

    def fake_mux(video, source, duration=None, start=0.0):
        seen.update(duration=duration, start=start)
        return {"ok": True, "mode": "copy", "note": "copied"}

    monkeypatch.setattr(
        audio, "job_audio_source",
        lambda job: ("/jobs/clip/source.mp4", "source.mp4"))
    monkeypatch.setattr(audio, "mux_audio", fake_mux)
    out = audio.carry_job_audio(
        str(tmp_path / "relit.mp4"), "/jobs/clip",
        duration=0.5, start=0.25)
    assert seen == {"duration": 0.5, "start": 0.25}
    assert out["start"] == 0.25
    assert "work area" in out["note"]


def test_render_queue_summary_keeps_frame_range():
    from amvfx.render_queue import _summary
    out = _summary({"frames": 3,
                    "frame_range": {"start": 2, "end": 4}})
    assert out["frame_range"] == {"start": 2, "end": 4}


# ---- Renderer contract -----------------------------------------

def test_proxy_quality_ui():
    for element_id in ("rel-preview-quality",
                       "cc-preview-quality"):
        assert HTML.count(f'id="{element_id}"') == 1
    for token in ("PREVIEW_QUALITY_WIDTHS", "previewQuality",
                  "previewWidthFor", "setPreviewQuality",
                  "cyclePreviewQuality",
                  "applyBundle24Settings",
                  "preview_width: previewWidthFor(false)",
                  "preview_width: previewWidthFor(relLightDragging)"):
        assert token in JS, token
    # Cache key includes quality: a proxy paint must never
    # answer a Full request.
    assert "quality: quality || \"\"" in JS
    assert ".proxy-quality" in CSS


def test_work_area_ui():
    for element_id in ("rel-work-area", "cc-work-area",
                       "rel-wa-use", "cc-wa-use", "rel-wa-in",
                       "rel-wa-out", "cc-wa-in", "cc-wa-out",
                       "rel-wa-set-in", "cc-wa-set-out",
                       "rel-wa-clear", "cc-wa-clear"):
        assert HTML.count(f'id="{element_id}"') == 1, element_id
    for token in ("workAreaPayload", "setWorkAreaPoint",
                  "setWorkAreaAtPlayhead", "clearWorkArea",
                  "syncWorkAreaUi",
                  "frame_range: workAreaPayload(job)",
                  "belong to", "Whole job renders",
                  '"rel-wa-use", "rel-wa-in", "rel-wa-out"'):
        assert token in JS, token
    # Direct + queued, both studios + timeline direct/queued
    # (v0.290.0): 6 payload sites.
    assert JS.count("frame_range: workAreaPayload(job)") == 6
    assert ".work-area" in CSS


def test_split_two_grades_ui():
    assert 'value="grades"' in HTML
    for element_id in ("cc-grade-b", "cc-grade-a-label",
                       "cc-grade-b-label", "cc-grade-swap",
                       "cc-grade-clear"):
        assert HTML.count(f'id="{element_id}"') == 1, element_id
    for token in ("ccSetGradeB", "ccRenderGradeB",
                  "ccSwapGrades", "ccClearGradeB",
                  "Split two grades", "Previous chain"):
        assert token in JS, token
    # Grade B rides preview zoom with grade A.
    assert '"cc-grade-b",' in JS
    assert "#cc-grade-b{z-index:3}" in CSS
    assert ".cc-grade-label" in CSS


def test_light_gizmo_ui():
    for token in ("rel-light-gizmo", "lightGizmoProject",
                  "drawLightGizmo", "gizmoMoveSelected",
                  "initLightGizmo", "behind the character",
                  "front 0° (camera)"):
        assert token in JS, token
    # Gizmo drives the same editor path as sliders/handles.
    move = JS.index("function gizmoMoveSelected")
    assert "lightEditorChanged" in JS[move:move + 900]
    assert "#rel-light-gizmo" in CSS


def test_bundle24_version_truth():
    from amvfx import __version__
    assert _read("VERSION").strip() == "0.300.0"
    assert __version__ == "0.300.0"
    assert '"version": "0.300.0"' in _read(
        "desktop", "package.json")
    assert "## v0.295.0" in _read("CHANGELOG.md")
