"""Held-frame report + depth truth (research queue #5/#8).

Hold reuse lived only in provenance strings the manifest dropped;
depth was 1=near (EXR HALF) with the convention stated nowhere and
no way to export near-black for hosts expecting 0=near. Now:
manifest.hold_report {count, ratio, threshold, per_stage_skipped},
manifest depth_convention/depth_polarity, depth size in the depth
progress label, and a depth_polarity setting (settings/CLI/desktop)
that flips ONLY the exported depth pass -- internal depth for
normal/AO/relight stays 1=near (relight/stage flip a near-black
job's depth back on read)."""
import json

import numpy as np
import pytest

from amvfx import history, pipeline, relight
from amvfx import settings as user_settings


class _StubDepth:
    def __init__(self, device="auto", size=0):
        self.size = size
        self.device_info = {"provider": "CPUExecutionProvider"}

    def raw_depth(self, frame):
        return np.linspace(0, 1, frame.shape[1],
                           dtype=np.float32)[None, :].repeat(
                               frame.shape[0], axis=0)


def _depth_job(monkeypatch, polarity):
    import amvfx.backends as backends
    monkeypatch.setattr(backends, "DepthAnythingOnnx", _StubDepth)
    frames = [np.full((16, 16, 3), 0.4, np.float32)]
    seen = []
    results, provenance = pipeline.generate(
        frames, profile="lite", passes=["depth", "normal", "ao"],
        depth_polarity=polarity,
        progress=lambda m, f=None: seen.append(m))
    return results, provenance, seen


def test_depth_polarity_flips_exported_only(monkeypatch):
    white, prov_w, seen = _depth_job(monkeypatch, "near-white")
    black, prov_b, _ = _depth_job(monkeypatch, "near-black")
    # Exported depth flips exactly.
    assert np.allclose(black[0]["depth"], 1.0 - white[0]["depth"])
    assert white[0]["depth"][0, -1] > white[0]["depth"][0, 0]
    assert black[0]["depth"][0, -1] < black[0]["depth"][0, 0]
    # Internal depth unchanged: normal/AO derived from it identical.
    assert np.array_equal(white[0]["normal"], black[0]["normal"])
    assert np.array_equal(white[0]["ao"], black[0]["ao"])
    # Convention stated, progress label carries the depth size.
    assert prov_w["depth_convention"] == "white-near (1=near)"
    assert prov_b["depth_convention"] == "black-near (0=near, 1=far)"
    assert "white-near (1=near)" in prov_w["depth"]
    assert "black-near" in prov_b["depth"]
    assert any("Depth Anything V2 Small 384" in m for m in seen), seen


def test_depth_polarity_validation_and_helpers():
    assert pipeline.validate_depth_polarity(None) == "near-white"
    assert pipeline.validate_depth_polarity(" Near-Black ") == "near-black"
    with pytest.raises(ValueError):
        pipeline.validate_depth_polarity("inverted")
    with pytest.raises(ValueError):
        pipeline.generate([np.zeros((8, 8, 3), np.float32)],
                          passes=["source"],
                          depth_polarity="inverted")
    depth = np.array([[0.25, 1.0]], np.float32)
    flipped = pipeline.apply_depth_polarity(depth, "near-black")
    assert np.allclose(flipped, [[0.75, 0.0]])
    assert depth[0, 0] == 0.25  # internal array never mutated
    assert pipeline.apply_depth_polarity(depth, "near-white") is depth
    assert np.allclose(
        pipeline.internal_depth(flipped, "near-black"), depth)


def test_hold_report_in_provenance():
    frame = np.full((16, 16, 3), 0.2, np.float32)
    frame[:, :8] = (0.1, 0.8, 0.1)
    other = frame.copy()
    other[:, 8:] = 0.9
    frames = [frame.copy(), frame.copy(), frame.copy(),
              other.copy(), other.copy(), frame.copy()]
    _, provenance = pipeline.generate(
        frames, profile="lite", passes=["alpha"],
        alpha_backend="chroma", speed_profile="balanced")
    report = provenance["hold_report"]
    assert report["count"] == 3
    assert report["frames"] == 6
    assert report["ratio"] == 0.5
    assert report["threshold"] == 0.0005
    assert report["per_stage_skipped"] == {"alpha": 3}
    # No holds: report still present, zeroed (not dropped).
    moving = [np.full((16, 16, 3), 0.1 + 0.2 * i, np.float32)
              for i in range(3)]
    _, provenance = pipeline.generate(
        moving, profile="lite", passes=["alpha"],
        alpha_backend="chroma", speed_profile="ultra")
    assert provenance["hold_report"]["count"] == 0
    assert provenance["hold_report"]["ratio"] == 0.0
    assert provenance["hold_report"]["per_stage_skipped"] == {}


def _still(path):
    import cv2
    img = np.full((32, 32, 3), (30, 200, 30), np.uint8)
    img[8:24, 8:24] = (200, 30, 30)
    cv2.imwrite(str(path), img)
    return str(path)


def test_manifest_hold_report_and_depth_convention(tmp_path):
    src = _still(tmp_path / "in.png")
    manifest = pipeline.run(
        src, str(tmp_path / "job"), profile="lite",
        passes=["source", "alpha"], alpha_backend="chroma")
    assert manifest["hold_report"]["count"] == 0
    assert manifest["hold_report"]["frames"] == 1
    assert manifest["hold_report"]["threshold"] == 0.0005
    assert manifest["depth_polarity"] == "near-white"
    assert manifest["depth_convention"] == "white-near (1=near)"
    on_disk = json.loads(
        (tmp_path / "job" / "manifest.json").read_text())
    assert on_disk["hold_report"] == manifest["hold_report"]
    assert on_disk["depth_convention"] == "white-near (1=near)"


def test_manifest_hold_report_held_video(tmp_path):
    import cv2
    src = str(tmp_path / "held.mp4")
    writer = cv2.VideoWriter(
        src, cv2.VideoWriter_fourcc(*"mp4v"), 24, (64, 64))
    frame = np.full((64, 64, 3), (30, 200, 30), np.uint8)
    frame[16:48, 16:48] = (200, 30, 30)
    for _ in range(4):
        writer.write(frame)
    writer.release()
    manifest = pipeline.run(
        src, str(tmp_path / "job"), profile="lite",
        passes=["source", "alpha"], alpha_backend="chroma",
        depth_polarity="near-black")
    report = manifest["hold_report"]
    assert report["frames"] == 4
    assert report["count"] == 3, report
    assert report["ratio"] == 0.75
    assert report["per_stage_skipped"].get("alpha") == 3
    assert manifest["depth_convention"] == "black-near (0=near, 1=far)"


def test_fingerprint_includes_polarity_only_with_depth(tmp_path):
    src = _still(tmp_path / "in.png")
    base = dict(profile="lite", alpha_quality=False, marigold_steps=4,
                normal_format="opengl", normal_backend="auto",
                alpha_backend="birefnet", key_color="green",
                key_similarity=0.25, key_smoothness=0.15,
                max_frames=0, max_width=0, start_frame=0, end_frame=0,
                output_mode="sequence", exr_companion=False,
                image_format="png", video_container="mp4",
                video_codec="h264", video_crf=18, export_fps=0,
                device="auto", speed_settings={})
    white = pipeline.request_fingerprint(
        src, passes=["depth"], depth_polarity="near-white", **base)
    black = pipeline.request_fingerprint(
        src, passes=["depth"], depth_polarity="near-black", **base)
    assert white != black
    assert black["depth_polarity"] == "near-black"
    # No depth pass: polarity decides nothing, canonical None.
    no_depth = pipeline.request_fingerprint(
        src, passes=["alpha"], depth_polarity="near-black", **base)
    assert no_depth["depth_polarity"] is None


def test_settings_cli_desktop_threading(tmp_path, capsys):
    assert user_settings.DEFAULT_SETTINGS["depth_polarity"] == \
        "near-white"
    warnings = []
    fixed = user_settings.validate_settings(
        {"depth_polarity": "near-black"}, warnings)
    assert fixed["depth_polarity"] == "near-black"
    fixed = user_settings.validate_settings(
        {"depth_polarity": "sideways"}, warnings)
    assert fixed["depth_polarity"] == "near-white" and warnings

    from amvfx import cli, desktop_api
    assert desktop_api._depth_polarity({}) == "near-white"
    assert desktop_api._depth_polarity(
        {"depth_polarity": "near-black"}) == "near-black"
    with pytest.raises(ValueError):
        desktop_api._depth_polarity({"depth_polarity": "x"})

    src = _still(tmp_path / "in.png")
    rc = cli.main([src, "-o", str(tmp_path / "job"),
                   "--passes", "source,alpha",
                   "--alpha-backend", "chroma",
                   "--depth-polarity", "near-black"])
    assert rc == 0
    manifest = json.loads(capsys.readouterr().out)
    assert manifest["depth_polarity"] == "near-black"
    assert manifest["depth_convention"].startswith("black-near")
    assert "hold_report" in manifest

    app_js = open("desktop/renderer/app.js").read()
    index = open("desktop/renderer/index.html").read()
    api = open("amvfx/desktop_api.py").read()
    assert 'id="gen-depth-polarity"' in index
    assert "gen-depth-polarity" in app_js
    assert "depth_polarity=depth_polarity" in api
    assert "hold_report" in app_js  # result + history surfaces


def test_relight_and_history_read_truth_back(tmp_path):
    job = tmp_path / "job"
    (job / "source").mkdir(parents=True)
    (job / "source" / "frame_0000.png").write_bytes(b"x")
    (job / "manifest.json").write_text(json.dumps({
        "passes": ["source", "depth"],
        "depth_polarity": "near-black",
        "depth_convention": "black-near (0=near, 1=far)",
        "hold_report": {"count": 3, "frames": 4, "ratio": 0.75,
                        "threshold": 0.0005,
                        "per_stage_skipped": {"depth": 3}}}))
    assert relight.job_depth_polarity(str(job)) == "near-black"
    exported = np.array([[[0.0], [1.0]]], np.float32)  # 0 = near
    internal = relight.internal_depth_frame(str(job), exported)
    assert np.allclose(internal, [[[1.0], [0.0]]])  # back to 1=near
    # Legacy job (no polarity field): untouched.
    (job / "manifest.json").write_text(json.dumps(
        {"passes": ["source"]}))
    assert relight.job_depth_polarity(str(job)) == "near-white"
    assert relight.internal_depth_frame(str(job), exported) is exported

    # History: recorded fields + manifest backfill for old entries.
    (job / "manifest.json").write_text(json.dumps({
        "passes": ["source"],
        "depth_convention": "black-near (0=near, 1=far)",
        "hold_report": {"count": 3, "frames": 4, "ratio": 0.75,
                        "threshold": 0.0005,
                        "per_stage_skipped": {}}}))
    rows = history.annotate_history(
        [{"output": str(job), "input": "in.png"}])
    assert rows[0]["hold_report"]["count"] == 3
    assert rows[0]["depth_convention"].startswith("black-near")
    entry = history.record_job(
        "in.png", "lite", ["depth"], str(job), 4, [64, 64],
        path=str(tmp_path / "history.json"),
        hold_report={"count": 3}, depth_convention="black-near")
    assert entry["hold_report"] == {"count": 3}
    assert entry["depth_convention"] == "black-near"
