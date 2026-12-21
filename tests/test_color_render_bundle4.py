"""Bundle 4 (v0.262.0): visual-verification fixes + Color
Correction render/export.

No headless browser exists on the build VM (bundled Chromium is
policy-gated to the user's browser; Playwright/Puppeteer downloads
are blocked), so visual verification was a jsdom DOM harness
(63/63: every tab activates alone with content, CC tools/looks
render, export flow honours stack+mode, no duplicate ids, named
buttons, CSS fixes present, layout math at 1920x1080/1440x900/
1280x720, WCAG contrast) plus a CSS audit. These pins keep the
fixes and the new render path from drifting.
"""
import json
import os
import shutil

import numpy as np
import pytest

from amvfx import desktop_api, effects, io_utils, timeline

ROOT = os.path.join(os.path.dirname(__file__), "..")


def _read(*parts):
    with open(os.path.join(ROOT, *parts)) as fh:
        return fh.read()


HTML = _read("desktop", "renderer", "index.html")
JS = _read("desktop", "renderer", "app.js")
CSS = _read("desktop", "renderer", "styles.css")

STACK = [{"effect_id": "colour.exposure",
          "params": {"exposure": 1.6, "contrast": 1.0}}]


def _job(tmp_path, frames=3):
    job = tmp_path / "clip_amvfx"
    (job / "source").mkdir(parents=True)
    (job / "alpha").mkdir()
    for i in range(frames):
        img = np.full((36, 64, 3), 0.25 + 0.1 * i, np.float32)
        img[..., 0] = 0.5
        io_utils.save_png(str(job / "source" / f"frame_{i:04d}.png"),
                          img)
        alpha = np.zeros((36, 64), np.float32)
        alpha[6:30, 16:48] = 1.0
        io_utils.save_png(str(job / "alpha" / f"frame_{i:04d}.png"),
                          alpha)
    (job / "manifest.json").write_text(json.dumps(
        {"frames": frames, "fps": 24}))
    return job


def test_render_stack_sequence_honours_stack(tmp_path):
    job = _job(tmp_path)
    record = effects.render_stack_job(str(job), STACK)
    assert record["frames"] == 3
    assert record["output_mode"] == "sequence"
    out = sorted(os.listdir(job / "color"))
    assert out == [f"frame_{i:04d}.png" for i in range(3)]
    # Exposure 1.6 actually applied vs the 0.5-red source.
    frame = io_utils.load_image(str(job / "color" / "frame_0000.png"))
    assert float(frame[..., 0].mean()) > 0.6
    # Stack + record persisted for reproducibility.
    saved = effects.load_stack_from_job(str(job))
    assert saved["stack"][0]["effect_id"] == "colour.exposure"
    assert (job / "color_render.json").is_file()
    assert not list(job.glob("color.*"))  # exclusive: no video


@pytest.mark.skipif(not shutil.which("ffmpeg"),
                    reason="ffmpeg not available")
def test_render_stack_video_exclusive(tmp_path):
    job = _job(tmp_path)
    effects.render_stack_job(str(job), STACK)  # sequence first
    assert (job / "color" / "frame_0000.png").is_file()
    record = effects.render_stack_job(
        str(job), STACK, output_mode="video")
    assert record["output_mode"] == "video"
    assert (job / "color.mp4").is_file()
    assert (job / "color.mp4").stat().st_size > 0
    # Exclusive: the previous sequence frames are gone.
    assert not list((job / "color").glob("frame_*.png"))


def test_render_stack_single_frame_forces_sequence(tmp_path):
    job = _job(tmp_path, frames=1)
    record = effects.render_stack_job(
        str(job), STACK, output_mode="video")
    assert record["output_mode"] == "sequence"
    assert any("single-frame" in w for w in record["warnings"])
    assert (job / "color" / "frame_0000.png").is_file()


def test_render_stack_refusals_before_writing(tmp_path):
    job = _job(tmp_path)
    with pytest.raises(ValueError, match="no enabled layer"):
        effects.render_stack_job(str(job), [])
    with pytest.raises(ValueError, match="no enabled layer"):
        effects.render_stack_job(str(job), [
            {**STACK[0], "enabled": False}])
    with pytest.raises(ValueError):
        effects.render_stack_job(
            str(job), STACK, output_mode="video",
            video_container="mp4", video_codec="prores")
    with pytest.raises(ValueError, match="output_mode"):
        effects.render_stack_job(str(job), STACK,
                                 output_mode="exr")
    assert not (job / "color").exists()


def test_color_render_api_kind_and_sync_route(tmp_path):
    job = _job(tmp_path)
    assert "color-render" in desktop_api.JOB_KINDS
    assert "color-render" in desktop_api.CANCELLABLE_KINDS
    assert "color-render" in desktop_api._DIR_KINDS
    code, body = desktop_api.handle("POST", "/api/effects/render", {
        "job_dir": str(job), "stack": STACK,
        "output_mode": "sequence"})
    assert code == 200, body
    assert body["frames"] == 3
    assert (job / "color" / "frame_0002.png").is_file()


def test_timeline_layer_colour_stack_applies():
    img = np.full((20, 30, 3), 0.3, np.float32)
    out = timeline.apply_effects(img, STACK)
    assert float(out.mean()) > 0.4  # exposure lifted it
    # Legacy subset still works alongside, stack first.
    both = timeline.apply_effects(
        img, STACK + [{"type": "invert", "params": {}}])
    assert float(both.mean()) < 0.6
    # Unknown stack layer is noted, not fatal.
    notes = []
    timeline.apply_effects(
        img, [{"effect_id": "nope.nope", "params": {}}],
        notes=notes)
    assert any("colour stack" in n for n in notes)


def test_timeline_validation_accepts_stack_layers(tmp_path):
    job = _job(tmp_path)
    (job / "manifest.json").write_text(json.dumps({
        "frames": 3, "fps": 24, "width": 64, "height": 36,
        "passes": ["source", "alpha"]}))
    tl = timeline.build_timeline(str(job))
    layer = timeline.get_layer(tl, "relight")
    layer["effects"] = STACK
    report = timeline.validate_timeline(tl)
    assert report["ok"], report
    layer["effects"] = [{"effect_id": "nope.nope"}]
    assert not timeline.validate_timeline(tl)["ok"]


def test_export_ui_wired():
    assert 'id="cc-export"' in HTML
    assert 'id="cc-export-mode"' in HTML
    assert 'id="cc-progress"' in HTML
    assert 'runJob("color-render"' in JS
    assert "ccSerializeStack()" in JS.split('runJob("color-render"')[1][:300]


def test_visual_audit_css_fixes_pinned():
    # Nav perforations must not swallow clicks.
    assert "#nav::after{pointer-events:none}" in CSS
    # Nested row inputs must not grow vertically.
    assert ".row label input{flex:none}" in CSS
    assert ".row>input{flex:1;min-width:0}" in CSS
    # Dead-space cap/centre, studios full-bleed.
    assert "max-width:1280px;margin-inline:auto" in CSS
    assert "#section-relight,#section-color{max-width:none" in CSS
    # 720p colour-studio floors + 1280-wide studio columns.
    assert "@media (max-height:760px)" in CSS
    assert "grid-template-columns:228px" in CSS
    assert ".cc-studio button,.cc-studio input,.cc-studio select" in CSS
