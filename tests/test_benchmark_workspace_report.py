"""v0.222.0: benchmark harness + workspace report.

Benchmark: fixed synthetic clip (held + moving), lite stages from
cached weights only -- never downloads, honest uncalibrated/no-model
labelling when models are absent, per-stage sec/fps + effective
settings + provider + hold count in markdown and JSON.
Workspace report: read-only model-cache total/by-model, stale and
active incomplete downloads, .amvfx_export_* staging orphans with
age/size, history jobs missing on disk; nothing is deleted.
"""
import json
import os
import time

import numpy as np
import pytest

from amvfx import benchmark, cli, desktop_api, system_check
from amvfx import workspace_report


# ---- benchmark ------------------------------------------------------

def test_synthetic_clip_is_fixed_with_held_and_moving_frames():
    clip = benchmark.synthetic_clip(12, 320, 180)
    again = benchmark.synthetic_clip(12, 320, 180)
    assert len(clip) == 12
    for a, b in zip(clip, again):
        assert np.array_equal(a, b)  # fixed clip, byte for byte
    # Held frames are pixel-exact copies of their pose anchor...
    assert np.array_equal(clip[0], clip[1])
    assert np.array_equal(clip[1], clip[2])
    assert np.array_equal(clip[3], clip[4])
    # ...and a new pose really moves.
    assert not np.array_equal(clip[2], clip[3])
    assert [benchmark.pose_index(i) for i in range(12)] == \
        [0, 0, 0, 1, 1, 2, 2, 2, 3, 3, 4, 4]


def test_benchmark_no_models_is_uncalibrated_and_downloads_nothing(
        tmp_path, monkeypatch):
    # Any download attempt explodes: the harness must not fetch.
    import huggingface_hub
    monkeypatch.setattr(
        huggingface_hub, "hf_hub_download",
        lambda *a, **k: (_ for _ in ()).throw(
            AssertionError("benchmark tried to download")))
    report = benchmark.run_benchmark(
        device="cpu", cache_dir=str(tmp_path / "empty-cache"))
    assert report["calibrated"] is False
    assert "uncalibrated/no model" in report["calibration_label"]
    assert report["downloaded_anything"] is False
    assert report["real_model_stages"] == {"depth": False,
                                           "alpha": False}
    assert report["clip"]["frames"] == 12
    assert report["clip"]["held_frames"] == 7
    assert report["clip"]["computed_frames"] == 5
    assert report["effective_settings"]["speed_profile"] == "balanced"
    assert report["effective_settings"]["alpha_size"] == 512
    assert report["effective_settings"]["depth_size"] == 384
    assert report["provider"] == "CPUExecutionProvider"
    stages = {s["name"]: s for s in report["stages"]}
    for name in ("depth", "alpha", "normal", "ao"):
        assert stages[name]["computed_frames"] == 5
        assert stages[name]["skipped_held"] == 7
        assert stages[name]["seconds"] > 0
        assert stages[name]["fps"] > 0
        assert stages[name]["sec_per_frame"] > 0
    assert stages["depth"]["mode"] == "fake-derived"
    assert stages["depth"]["provider"] == "none (no model)"
    assert stages["alpha"]["mode"] == "derived-no-model"
    assert stages["export_png"]["computed_frames"] == 12
    assert report["pipeline_fps"] > 0
    assert len(report["warnings"]) == 2
    # JSON-safe end to end, and the markdown carries the same truth.
    json.dumps(report)
    md = benchmark.format_markdown(report)
    assert "uncalibrated/no model" in md
    assert "7 held" in md and "alpha 512" in md
    assert "CPUExecutionProvider" in md
    assert "Downloaded anything: no" in md


class _FakeDepth:
    device_info = {"provider": "CPUExecutionProvider"}

    def raw_depth(self, frame):
        return np.linspace(0, 1, frame.shape[0],
                           dtype=np.float32)[:, None] \
            * np.ones(frame.shape[:2], np.float32)


class _FakeAlpha:
    device_info = {"provider": "CPUExecutionProvider"}

    def alpha(self, frame):
        return np.full(frame.shape[:2], 0.5, np.float32)


def test_benchmark_with_models_is_calibrated(tmp_path):
    report = benchmark.run_benchmark(
        device="cpu", cache_dir=str(tmp_path),
        _model_factories={"depth": _FakeDepth, "alpha": _FakeAlpha})
    assert report["calibrated"] is True
    assert report["calibration_label"].startswith("calibrated")
    stages = {s["name"]: s for s in report["stages"]}
    assert stages["depth"]["mode"] == "model"
    assert stages["alpha"]["mode"] == "model"
    assert stages["depth"]["model"] == benchmark.DEPTH_REPO
    assert "depth_model_load" in stages
    assert stages["depth_model_load"]["fps"] is None
    assert report["warnings"] == []


def test_benchmark_partial_models_still_uncalibrated(tmp_path):
    report = benchmark.run_benchmark(
        device="cpu", cache_dir=str(tmp_path),
        _model_factories={"depth": _FakeDepth, "alpha": lambda: None})
    assert report["calibrated"] is False
    assert "uncalibrated/no model for alpha" in \
        report["calibration_label"]


def test_benchmark_rejects_bad_sizes():
    for kwargs in ({"frames": 1}, {"frames": 121}, {"width": 10},
                   {"height": "180"}, {"frames": True}):
        with pytest.raises(ValueError):
            benchmark.run_benchmark(**kwargs)


def test_benchmark_cli_markdown_json_and_files(tmp_path, capsys,
                                               monkeypatch):
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path / "cache"))
    md_path = tmp_path / "bench.md"
    json_path = tmp_path / "bench.json"
    assert cli.main(["benchmark", "--device", "cpu",
                     "--out-md", str(md_path),
                     "--out-json", str(json_path)]) == 0
    out = capsys.readouterr().out
    assert "uncalibrated/no model" in out
    assert md_path.read_text() == out
    data = json.loads(json_path.read_text())
    assert data["kind"] == "amvfx-benchmark"
    assert cli.main(["benchmark", "--device", "cpu", "--json",
                     "--frames", "4"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["clip"]["frames"] == 4
    with pytest.raises(SystemExit):
        cli.main(["benchmark", "--out-md", str(md_path),
                  "--out-json", str(md_path)])


def test_benchmark_desktop_endpoint(monkeypatch, tmp_path):
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path / "cache"))
    code, payload = desktop_api.handle(
        "POST", "/api/benchmark", {"device": "cpu", "frames": 4})
    assert code == 200
    assert payload["calibrated"] is False
    assert "uncalibrated/no model" in payload["markdown"]
    code, payload = desktop_api.handle(
        "POST", "/api/benchmark", {"frames": "lots"})
    assert code == 400 and "frames" in payload["error"]


# ---- workspace report ----------------------------------------------

def _write(path, data=b"x"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)
    return path


def _fake_cache(tmp_path):
    cache = tmp_path / "hub"
    # Installed depth model: blob + snapshot symlink to it.
    blob = _write(str(cache / "models--onnx-community--"
                  "depth-anything-v2-small" / "blobs" / "abc123"),
                  b"w" * 1000)
    snap = (cache / "models--onnx-community--"
            "depth-anything-v2-small" / "snapshots" / "rev1" /
            "onnx" / "model.onnx")
    snap.parent.mkdir(parents=True)
    os.symlink(blob, snap)
    # Stale incomplete: finished blob exists beside it.
    _write(str(cache / "models--onnx-community--"
               "depth-anything-v2-small" / "blobs" /
               "abc123.etag.incomplete"), b"s" * 50)
    # Active partial alpha download, 10 days old.
    active = _write(str(cache / "models--onnx-community--"
                    "BiRefNet_512x512-ONNX" / "blobs" /
                    "def456.etag.incomplete"), b"p" * 200)
    old = time.time() - 10 * 24 * 3600
    os.utime(active, (old, old))
    # A model no catalog entry claims.
    _write(str(cache / "models--someone--other-model" / "blobs" /
               "zzz"), b"u" * 300)
    return cache


def test_workspace_report_cache_incomplete_and_unknown(tmp_path):
    cache = _fake_cache(tmp_path)
    report = workspace_report.workspace_report(
        cache_dir=str(cache), history_entries=[], last_job_dir="")
    assert report["read_only"] is True
    assert "nothing deleted" in report["summary"]
    mc = report["model_cache"]
    # Blob counted once despite the snapshot symlink: 1000 + 50
    # stale + 200 active + 300 unknown.
    assert mc["total_bytes"] == 1550
    by_id = {m["id"]: m for m in mc["by_model"]}
    assert by_id["depth"]["state"] == "installed"
    assert by_id["depth"]["size_bytes"] == 1050
    assert by_id["alpha"]["state"] == "partial"
    assert mc["unknown_models"][0]["repo"] == "someone/other-model"
    assert mc["unknown_models"][0]["size_bytes"] == 300
    assert mc["stale_incomplete_count"] == 1
    assert mc["stale_incomplete_bytes"] == 50
    assert mc["active_incomplete_count"] == 1
    assert mc["active_incomplete_bytes"] == 200
    kinds = {e["repo"]: e for e in mc["incomplete_downloads"]}
    stale = kinds["onnx-community/depth-anything-v2-small"]
    assert stale["kind"] == "stale" and stale["stale"] is True
    active = kinds["onnx-community/BiRefNet_512x512-ONNX"]
    assert active["kind"] == "active" and active["old"] is True
    assert active["age_seconds"] > 9 * 24 * 3600
    json.dumps(report)
    md = workspace_report.format_markdown(report)
    assert "Model cache" in md and "stale:" in md
    assert "nothing was deleted" in md


def test_workspace_report_orphans_and_missing_history(tmp_path):
    job = tmp_path / "job1"
    _write(str(job / "manifest.json"),
           json.dumps({"passes": ["source", "alpha"]}).encode())
    _write(str(job / "source" / "frame_0001.png"), b"png")
    orphan = job / ".amvfx_export_abc123"
    _write(str(orphan / "alpha" / "frame_0001.png"), b"o" * 40)
    old = time.time() - 3 * 3600
    os.utime(orphan, (old, old))
    # An orphan one level under a caller-named parent folder.
    parent = tmp_path / "outputs"
    _write(str(parent / "job2" / ".amvfx_export_xyz" / "f.bin"),
           b"o" * 10)
    entries = [
        {"time": "2026-12-19T10:00:00", "input": "a.mp4",
         "output": str(job)},
        {"time": "2026-12-18T10:00:00", "input": "gone.mp4",
         "output": str(tmp_path / "deleted-job")},
    ]
    before = sorted(str(p) for p in tmp_path.rglob("*"))
    report = workspace_report.workspace_report(
        cache_dir=str(tmp_path / "no-cache"),
        history_entries=entries, extra_dirs=[str(parent)],
        last_job_dir="")
    # Report only: the tree is untouched.
    assert sorted(str(p) for p in tmp_path.rglob("*")) == before
    assert report["staging_orphan_count"] == 2
    assert report["staging_orphan_bytes"] == 50
    by_path = {e["path"]: e for e in report["staging_orphans"]}
    assert by_path[str(orphan)]["age_seconds"] > 2 * 3600
    assert by_path[str(orphan)]["files"] == 1
    hist = report["history"]
    assert hist["total"] == 2
    # job1 lacks its alpha pass: partial, not missing.
    assert [e["input"] for e in hist["partial"]] == ["a.mp4"]
    assert hist["partial"][0]["missing_passes"] == ["alpha"]
    assert [e["input"] for e in hist["missing"]] == ["gone.mp4"]
    assert hist["missing"][0]["status"] == "folder_missing"
    md = workspace_report.format_markdown(report)
    assert ".amvfx_export_abc123" in md and "gone.mp4" in md


def test_workspace_report_missing_cache_is_empty_not_error(tmp_path):
    report = workspace_report.workspace_report(
        cache_dir=str(tmp_path / "nope"), history_entries=[],
        last_job_dir="")
    assert report["model_cache"]["exists"] is False
    assert report["model_cache"]["total_bytes"] == 0
    assert report["staging_orphans"] == []


def test_workspace_cli_and_desktop(tmp_path, capsys, monkeypatch):
    cache = _fake_cache(tmp_path)
    monkeypatch.setenv("AMVFX_USER_DIR", str(tmp_path / "user"))
    assert cli.main(["workspace-report", "--cache-dir", str(cache),
                     "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["kind"] == "amvfx-workspace-report"
    assert data["model_cache"]["total_bytes"] == 1550
    assert cli.main(["workspace-report",
                     "--cache-dir", str(cache)]) == 0
    assert "read-only" in capsys.readouterr().out
    code, payload = desktop_api.handle("GET", "/api/workspace-report")
    assert code == 200 and payload["read_only"] is True
    code, payload = desktop_api.handle(
        "GET", "/api/workspace-report", {"dirs": [42]})
    assert code == 400


def test_system_check_surfaces_workspace(monkeypatch, tmp_path):
    cache = _fake_cache(tmp_path)
    monkeypatch.setenv("HF_HUB_CACHE", str(cache))
    monkeypatch.setenv("AMVFX_USER_DIR", str(tmp_path / "user"))
    report = system_check.system_check(str(tmp_path))
    names = [r["name"] for r in report["rows"]]
    assert "Model cache" in names and "Workspace" in names
    cache_row = next(r for r in report["rows"]
                     if r["name"] == "Model cache")
    assert cache_row["status"] == "warn"  # stale incomplete present
    assert "stale incomplete" in cache_row["detail"]
    assert cache_row["fix"]
    assert report["workspace"]["model_cache"]["total_bytes"] == 1550
    for r in report["rows"]:
        if r["status"] != "ok":
            assert r["fix"], r
