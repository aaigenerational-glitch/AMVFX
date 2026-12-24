"""Anchor bundle v0.290.0 (2026-12-23, bundle 2 today EST):
deferred v0.286 audit items closed -- also-EXR stale merge into
Generate exr/, CC source_pass=relit work area, timeline render
ignoring the work area. Research: Adobe helpx (Render Settings
Time Span Work Area Only renders the work area) + OpenEXR docs
(layers are name-grouped channels; one sequence = one render).
"""
import json
import os

import numpy as np
import pytest

from amvfx import desktop_api, effects, io_utils, relight, timeline

ROOT = os.path.join(os.path.dirname(__file__), "..")
STACK = [{"effect_id": "colour.exposure",
          "params": {"exposure": 1.6, "contrast": 1.0}}]


def _read(*parts):
    with open(os.path.join(ROOT, *parts)) as fh:
        return fh.read()


def _job(tmp_path, frames=6):
    job = tmp_path / "job"
    for name in relight.PASS_NAMES:
        d = job / name
        d.mkdir(parents=True)
        shape = (24, 32, 3) if name in (
            "source", "normal", "basecolor") else (24, 32)
        for i in range(frames):
            arr = np.full(shape, 0.2 + 0.1 * i, np.float32)
            if name == "normal":
                arr[..., 2] = 1.0
            io_utils.save_png(str(d / f"frame_{i:04d}.png"), arr)
    (job / "manifest.json").write_text(json.dumps(
        {"frames": frames, "fps": 24,
         "passes": list(relight.PASS_NAMES)}))
    return job


@pytest.mark.skipif(not io_utils.has_exr(),
                    reason="OpenEXR not available")
def test_also_exr_own_folder_exclusive(tmp_path):
    job = _job(tmp_path)
    # Generate's companion + a stale relit companion frame.
    (job / "exr").mkdir()
    (job / "exr" / "frame_0000.exr").write_bytes(b"generate")
    (job / "relit_exr").mkdir()
    (job / "relit_exr" / "frame_0099.exr").write_bytes(b"stale")
    r = relight.relight_job(str(job), preset="sunset",
                            also_exr=True, frame_range=[2, 3])
    assert r["also_exr_written"] is True
    assert r["relit_exr_dir"] == str(job / "relit_exr")
    assert sorted(os.listdir(job / "relit_exr")) == [
        "frame_0002.exr", "frame_0003.exr"]  # stale 0099 gone
    # Generate's exr/ untouched, byte-identical.
    assert (job / "exr" / "frame_0000.exr").read_bytes() == b"generate"
    # A render without the companion removes the previous one
    # (snapshot keeps it), never leaves it describing a new look.
    r2 = relight.relight_job(str(job), preset="sunset")
    assert r2["also_exr_written"] is False
    assert r2["relit_exr_dir"] is None
    assert not list((job / "relit_exr").glob("frame_*.exr"))
    assert any("relit_exr" in w for w in r2["warnings"])
    snaps = relight.list_relight_snapshots(str(job))
    assert snaps[-1]["exr_frames"] == 2
    # Revert restores the companion with its look.
    back = relight.revert_relight(str(job))
    assert back["exr_frames"] == 2
    assert sorted(os.listdir(job / "relit_exr")) == [
        "frame_0002.exr", "frame_0003.exr"]


def test_cc_relit_source_work_area_offset(tmp_path):
    job = _job(tmp_path)
    relight.relight_job(str(job), preset="sunset",
                        frame_range=[2, 4])  # relit = job frames 3-5
    # Work area in JOB frames inside the relit render.
    r = effects.render_stack_job(
        str(job), STACK, source_pass="relit", frame_range=[3, 4])
    assert r["source_offset"] == 2
    assert r["frames"] == 2
    assert r["frame_range"] == {"start": 3, "end": 4}
    assert sorted(os.listdir(job / "color")) == [
        "frame_0003.png", "frame_0004.png"]
    # No work area: whole relit, original numbers kept.
    r = effects.render_stack_job(str(job), STACK,
                                 source_pass="relit")
    assert r["frames"] == 3
    assert sorted(os.listdir(job / "color")) == [
        "frame_0002.png", "frame_0003.png", "frame_0004.png"]
    # Work area wholly outside the relit render: named refusal,
    # never a silent whole/wrong slice.
    with pytest.raises(ValueError, match="do not overlap"):
        effects.render_stack_job(str(job), STACK,
                                 source_pass="relit",
                                 frame_range=[0, 1])
    # Partial overlap grades the overlap and says so.
    r = effects.render_stack_job(str(job), STACK,
                                 source_pass="relit",
                                 frame_range=[0, 3])
    assert r["frames"] == 2
    assert any("overlap" in w for w in r["warnings"])


def test_timeline_render_work_area(tmp_path):
    job = _job(tmp_path)
    tl = timeline.build_timeline(str(job))
    assert tl["frames"] == 6
    out = tmp_path / "tl_out"
    report = timeline.render_timeline(
        tl, str(out), start_frame=2, end_frame=4,
        job_dir=str(job))
    assert report["frame_range"] == {"start": 2, "end": 3}
    assert sorted(os.listdir(out)) == [
        "frame_0003.png", "frame_0004.png"]
    # Desktop route honours frame_range (direct + queued share
    # the job implementation).
    result = desktop_api._run_job("timeline-render", {
        "timeline": tl, "job_dir": str(job),
        "out_dir": str(tmp_path / "tl_api"),
        "frame_range": {"start": 1, "end": 2}},
        lambda *a: None, None)
    assert result["frames"] == 2
    assert result["frame_range"] == {"start": 1, "end": 2}
    js = _read("desktop", "renderer", "app.js")
    assert js.count("frame_range: workAreaPayload(job)") >= 5
    assert 'frame_range: workAreaPayload(job) })' in js


def test_version_v290():
    assert _read("VERSION").strip() == "0.305.0"
    assert '__version__ = "0.305.0"' in _read("amvfx", "__init__.py")
    assert '"version": "0.305.0"' in _read(
        "desktop", "package.json")
    assert "## v0.295.0" in _read("CHANGELOG.md")
