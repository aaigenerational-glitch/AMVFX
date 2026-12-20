"""Pass-monitor contact sheet + scene-cut list (v0.229.0,
research #10/#12).

The sheet is built at publish from the actual per-frame pass
arrays (all requested passes x up to 3 keyframes, labelled,
missing/empty passes named in the manifest report); a sheet
failure is a non-fatal warning. Scene cuts are detected once per
generate (hard-cut threshold, distinct from holds), recorded
top-level in the manifest, and alpha temporal smoothing resets
at exactly those frames.
"""
import json
import os

import cv2
import numpy as np
import pytest

from amvfx import contact_sheet, history, io_utils, keying, pipeline

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _cut_hold_frames():
    """6 frames: green-screen shot (hold), hard cut at 3 to a
    blue shot (hold)."""
    frames = []
    for i in range(6):
        f = np.zeros((32, 48, 3), np.float32)
        f[:, :, 1] = 0.9
        f[8:24, 10:30] = [1.0, 0.0, 0.0]
        if i >= 3:
            f[:] = [0.1, 0.1, 0.9]
            f[4:20, 20:40] = [1.0, 1.0, 0.0]
        frames.append(f)
    return frames


# ---------------------------------------------------------- sheet

def test_keyframe_indices_first_middle_last():
    assert contact_sheet.keyframe_indices(0) == []
    assert contact_sheet.keyframe_indices(1) == [0]
    assert contact_sheet.keyframe_indices(2) == [0, 1]
    assert contact_sheet.keyframe_indices(3) == [0, 1, 2]
    assert contact_sheet.keyframe_indices(6) == [0, 2, 5]
    assert contact_sheet.keyframe_indices(100) == [0, 49, 99]


def test_contact_sheet_from_actual_frames_names_missing_empty(
        tmp_path):
    per_frame = []
    for i in range(5):
        source = np.zeros((24, 32, 3), np.float32)
        source[:, :] = [1.0, 0.0, 0.0] if i < 3 else [0.0, 0.0, 1.0]
        per_frame.append({
            "source": source,
            "alpha": np.zeros((24, 32), np.float32),   # empty
            "metallic": np.full((24, 32), np.nan, np.float32),
            # depth deliberately absent -> missing
        })
    out = str(tmp_path / "contact_sheet.png")
    report = contact_sheet.build_contact_sheet(
        per_frame, ["source", "alpha", "depth", "metallic"], out,
        scene_cuts=[3])
    assert report["error"] is None
    assert report["file"] == "contact_sheet.png"
    assert report["path"] == out
    assert report["keyframes"] == [0, 2, 4]
    assert report["missing_passes"] == ["depth"]
    assert report["empty_passes"] == ["alpha"]
    assert report["invalid_passes"] == ["metallic"]
    assert report["scene_cuts"] == [3]
    tiles = {(t["pass"], t["frame"]): t["status"]
             for t in report["tiles"]}
    assert tiles[("source", 0)] == "ok"
    assert tiles[("alpha", 4)] == "empty"
    assert tiles[("depth", 2)] == "missing"
    assert os.path.getsize(out) > 0
    sheet = cv2.imread(out)
    assert sheet is not None
    assert (sheet.shape[1], sheet.shape[0]) == (
        report["width"], report["height"])
    # Actual pass pixels, not a synthetic placeholder: the red
    # source keyframe and the blue post-cut keyframe are in the
    # sheet (BGR decode: red = high R, blue = high B).
    b, g, r = sheet[:, :, 0], sheet[:, :, 1], sheet[:, :, 2]
    assert int(((r > 200) & (b < 80)).sum()) > 1000
    assert int(((b > 200) & (r < 80)).sum()) > 1000


def test_contact_sheet_failure_is_reported_not_raised(
        tmp_path, monkeypatch):
    def boom(*a, **k):
        raise OSError("disk full")
    monkeypatch.setattr(io_utils, "save_png", boom)
    report = contact_sheet.build_contact_sheet(
        [{"source": np.ones((8, 8, 3), np.float32)}],
        ["source", "depth"], str(tmp_path / "contact_sheet.png"))
    assert report["file"] is None and report["path"] is None
    assert "disk full" in report["error"]
    # The missing-pass truth survives the write failure.
    assert report["missing_passes"] == ["depth"]


# ------------------------------------------------------ scene cuts

def test_detect_scene_cuts_distinct_from_holds_and_motion():
    base = np.zeros((16, 16, 3), np.float32)
    moved = base.copy()
    moved[4:8, 4:8] = 0.5          # ordinary motion, small diff
    other = np.ones((16, 16, 3), np.float32)
    frames = [base, base.copy(), moved, other, other.copy()]
    assert pipeline.detect_scene_cuts(frames) == [3]
    # The cut threshold is nowhere near hold territory.
    assert pipeline.SCENE_CUT_THRESHOLD > 0.1
    assert pipeline.ALPHA_SCENE_CUT_THRESHOLD == \
        pipeline.SCENE_CUT_THRESHOLD


def test_generate_records_cuts_and_alpha_reset_synthetic_clip():
    frames = _cut_hold_frames()
    per_frame, prov = pipeline.generate(
        frames, passes=["source", "alpha"],
        alpha_backend="chroma")
    assert prov["scene_cuts"] == [3]
    report = prov["scene_cut_report"]
    assert report["count"] == 1 and report["frames"] == 6
    assert report["alpha_temporal_applied"] is True
    assert report["alpha_temporal_reset_frames"] == [3]
    assert prov["alpha_temporal"]["scene_cuts"] == [3]
    # Holds still reuse (frames 1,2,4,5), cuts are not holds.
    assert prov["hold_report"]["count"] == 4
    # Reset verified: the cut frame's alpha is its own raw key,
    # unblended with the previous shot's matte.
    raw_cut_alpha = keying.chroma_key(frames[3], key="green")[0]
    assert np.allclose(per_frame[3]["alpha"], raw_cut_alpha)


def test_generate_source_only_records_cuts_without_alpha_claim():
    _per, prov = pipeline.generate(
        _cut_hold_frames(), passes=["source"])
    assert prov["scene_cuts"] == [3]
    assert prov["scene_cut_report"]["alpha_temporal_applied"] \
        is False
    assert prov["scene_cut_report"][
        "alpha_temporal_reset_frames"] == []


def test_smooth_alpha_known_cuts_are_the_reset_frames():
    alphas = [np.full((4, 4), v, np.float32)
              for v in (1.0, 0.0, 0.0)]
    # No recorded cut: frame 1 blends with the previous matte.
    info = {}
    out = pipeline._smooth_alpha(alphas, info=info, scene_cuts=[])
    assert info["scene_cuts"] == []
    assert float(out[1].mean()) == pytest.approx(0.35)
    # Recorded cut at 1: exact reset, recorded back verbatim.
    info = {}
    out = pipeline._smooth_alpha(alphas, info=info, scene_cuts=[1])
    assert info["scene_cuts"] == [1]
    assert float(out[1].mean()) == pytest.approx(0.0)


# --------------------------------------------------------- run()

def _write_clip(path, frames):
    h, w = frames[0].shape[:2]
    writer = cv2.VideoWriter(
        path, cv2.VideoWriter_fourcc(*"mp4v"), 24.0, (w, h))
    assert writer.isOpened()
    for f in frames:
        writer.write(cv2.cvtColor(
            io_utils.to_uint8(f), cv2.COLOR_RGB2BGR))
    writer.release()


def test_run_publishes_contact_sheet_and_scene_cuts(tmp_path):
    clip = str(tmp_path / "clip.mp4")
    _write_clip(clip, _cut_hold_frames())
    out = str(tmp_path / "job")
    messages = []
    manifest = pipeline.run(
        clip, out, passes=["source", "alpha"],
        alpha_backend="chroma",
        progress=lambda m, f=None: messages.append(m))
    assert manifest["scene_cuts"] == [3]
    assert manifest["scene_cut_report"]["count"] == 1
    assert manifest["scene_cut_report"][
        "alpha_temporal_reset_frames"] == [3]
    sheet = manifest["contact_sheet"]
    assert sheet["error"] is None
    assert sheet["file"] == "contact_sheet.png"
    assert sheet["path"] == os.path.join(out, "contact_sheet.png")
    assert sheet["passes"] == ["source", "alpha"]
    assert sheet["keyframes"] == [0, 2, 5]
    assert sheet["missing_passes"] == []
    assert os.path.getsize(sheet["path"]) > 0
    assert "contact_sheet.png" in manifest["exports"]["files"]
    assert any("Scene cuts: 1" in m for m in messages)
    assert any("Contact sheet:" in m for m in messages)
    on_disk = json.load(open(os.path.join(out, "manifest.json")))
    assert on_disk["scene_cuts"] == [3]
    assert on_disk["contact_sheet"]["path"] == sheet["path"]


def test_run_contact_sheet_failure_is_nonfatal_warning(
        tmp_path, monkeypatch):
    clip = str(tmp_path / "clip.mp4")
    _write_clip(clip, _cut_hold_frames()[:2])
    out = str(tmp_path / "job")
    # A stale sheet from a previous job must not survive to be
    # mistaken for this job's monitor when the rebuild fails.
    os.makedirs(out)
    with open(os.path.join(out, "contact_sheet.png"), "wb") as f:
        f.write(b"stale")
    real_build = contact_sheet.build_contact_sheet

    def failing_build(per_frame, passes, path, scene_cuts=None):
        report = contact_sheet.analyse(per_frame, passes)
        report.update({"file": None, "path": None, "width": None,
                       "height": None,
                       "scene_cuts": list(scene_cuts or []),
                       "error": "OSError: disk full"})
        return report
    monkeypatch.setattr(pipeline.contact_sheet,
                        "build_contact_sheet", failing_build)
    manifest = pipeline.run(clip, out, passes=["source"])
    assert manifest["contact_sheet"]["error"] == \
        "OSError: disk full"
    assert manifest["contact_sheet"]["path"] is None
    assert any("contact sheet could not be written" in w
               for w in manifest["warnings"])
    assert "contact_sheet.png" not in manifest["exports"]["files"]
    assert not os.path.exists(os.path.join(out,
                                           "contact_sheet.png"))
    # The passes themselves are complete.
    assert os.path.isfile(os.path.join(
        out, "source", "frame_0000.png"))
    assert real_build is not failing_build


# ------------------------------------------- history / UI wiring

def test_history_records_and_backfills_cuts_and_sheet(tmp_path):
    job = tmp_path / "job"
    job.mkdir()
    (job / "contact_sheet.png").write_bytes(b"png")
    (job / "source").mkdir()
    (job / "source" / "frame_0000.png").write_bytes(b"x")
    (job / "manifest.json").write_text(json.dumps({
        "passes": ["source"], "scene_cuts": [3, "bad", -1],
        "contact_sheet": {"file": "contact_sheet.png"}}))
    hist = str(tmp_path / "history.json")
    entry = history.record_job(
        "clip.mp4", "lite", ["source"], str(job), 6, [48, 32],
        scene_cuts=[3],
        contact_sheet=str(job / "contact_sheet.png"), path=hist)
    assert entry["scene_cuts"] == [3]
    rows = history.annotate_history(history.load_history(hist))
    assert rows[0]["scene_cuts"] == [3]
    assert rows[0]["contact_sheet"] == str(
        job / "contact_sheet.png")
    # Legacy entry (no recorded fields) backfills from manifest,
    # sanitising corrupt cut values; a deleted sheet un-trusts.
    legacy = [{"output": str(job), "passes": ["source"]}]
    rows = history.annotate_history(legacy)
    assert rows[0]["scene_cuts"] == [3]
    assert rows[0]["contact_sheet"].endswith("contact_sheet.png")
    os.unlink(job / "contact_sheet.png")
    rows = history.annotate_history(legacy)
    assert rows[0]["contact_sheet"] == ""


def test_desktop_and_cep_display_sheet_and_cut_count():
    app_js = open(os.path.join(
        ROOT, "desktop/renderer/app.js")).read()
    index = open(os.path.join(
        ROOT, "desktop/renderer/index.html")).read()
    assert 'id="gen-contact-sheet"' in index
    assert "renderContactSheet(r)" in app_js
    assert "scene cut(s) at frame(s)" in app_js
    assert "data-contact-sheet" in app_js  # history cards
    api = open(os.path.join(ROOT, "amvfx/desktop_api.py")).read()
    assert '"contact_sheet": manifest.get("contact_sheet")' in api
    assert '"scene_cut_count"' in api
    cep = open(os.path.join(
        ROOT, "AE/cep-extension/client/main.js")).read()
    cep_index = open(os.path.join(
        ROOT, "AE/cep-extension/client/index.html")).read()
    assert 'id="jobMonitor"' in cep_index
    assert "jobMonitorInfo" in cep
    assert "scene cut(s)" in cep       # Import/Library/generate
    assert "contact sheet" in cep      # Library card note


def test_version_0_239_0_everywhere():
    assert open(os.path.join(ROOT, "VERSION")).read().strip() == \
        "0.240.1"
    from amvfx import __version__
    assert __version__ == "0.240.1"
    for rel in ("desktop/package.json",
                "AE/cep-extension/CSXS/manifest.xml",
                "DaVinci/AMVFX_Resolve.py",
                "Blender Export/amvfx_blender_export/"
                "blender_manifest.toml"):
        assert "0.240.1" in open(os.path.join(ROOT, rel)).read(), rel
    assert "(0, 240, 1)" in open(os.path.join(
        ROOT, "Blender Export/amvfx_blender_export/"
              "__init__.py")).read()
    assert "## v0.238.0" in open(
        os.path.join(ROOT, "CHANGELOG.md")).read()
