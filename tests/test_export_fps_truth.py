"""Export FPS truth (Generate + AE + Relight + player, v0.185.0).

Export FPS encoded the per-pass movies at the requested rate but
the manifest recorded the SOURCE rate, and every downstream
consumer times the job by the manifest: AE built/conformed the
comp at source fps, relight re-encoded at source fps (relit movie
a different length than the pass movies it stacks with), and the
desktop player scrubbed at source fps. Separately, desktop
Generate persisted the dialled rate with round(), silently
turning 23.976/29.97 into 24/30 on the next launch while the
field kept showing the fractional value. The ScriptUI panel
never read the manifest at all, building comps at AE's
sequence-default rate.
"""
import json
import os
from pathlib import Path

import cv2
import numpy as np
import pytest

from amvfx import pipeline, relight

ROOT = Path(__file__).resolve().parent.parent
HOST_JSX = (ROOT / "AE/cep-extension/host/AMVFX_Host.jsx").read_text()
PANEL_JSX = (ROOT / "AE/AMVFX_Panel.jsx").read_text()


def _clip(path, fps=24.0, frames=24):
    writer = cv2.VideoWriter(str(path),
                             cv2.VideoWriter_fourcc(*"mp4v"),
                             fps, (64, 48))
    assert writer.isOpened()
    for i in range(frames):
        writer.write(np.full((48, 64, 3), i * 10, np.uint8))
    writer.release()
    return str(path)


def _movie_fps(path):
    cap = cv2.VideoCapture(str(path))
    fps = cap.get(cv2.CAP_PROP_FPS)
    cap.release()
    return fps


def test_video_job_manifest_records_export_rate(tmp_path):
    src = _clip(tmp_path / "clip.mp4", fps=24.0)
    out = str(tmp_path / "job_amvfx")
    notes = []
    manifest = pipeline.run(
        src, out, profile="lite", passes=["source"],
        output_mode="video", video_container="mp4",
        video_codec="h264", export_fps=12.0,
        progress=lambda msg, *a: notes.append(msg))
    assert _movie_fps(os.path.join(out, "source.mp4")) == 12.0
    assert manifest["fps"] == 12.0
    assert manifest["source_fps"] == 24.0
    assert manifest["exports"]["fps"] == 12.0
    assert manifest["exports"]["export_fps"] == 12.0
    # Downstream timing agrees with the movie on disk.
    assert relight.job_fps(out) == 12.0
    assert pipeline.manifest_fps(manifest) == 12.0
    assert any("Export FPS" in n and "12" in n for n in notes)


def test_sequence_job_manifest_records_fractional_export_rate(tmp_path):
    src = _clip(tmp_path / "clip.mp4", fps=24.0, frames=6)
    out = str(tmp_path / "job_amvfx")
    manifest = pipeline.run(
        src, out, profile="lite", passes=["source"],
        output_mode="sequence", export_fps=23.976)
    assert manifest["fps"] == 23.976
    assert manifest["source_fps"] == 24.0
    assert relight.job_fps(out) == 23.976


def test_source_rate_job_unchanged(tmp_path):
    src = _clip(tmp_path / "clip.mp4", fps=24.0, frames=6)
    out = str(tmp_path / "job_amvfx")
    manifest = pipeline.run(
        src, out, profile="lite", passes=["source"],
        output_mode="sequence")
    assert manifest["fps"] == 24.0
    assert manifest["source_fps"] == 24.0
    assert manifest["exports"]["export_fps"] == 0


def test_manifest_fps_recovers_pre_fix_jobs_and_sanitises():
    # Pre-v0.185.0: fps = source, export rate only in fingerprint.
    old = {"fps": 24.0, "request": {"export_fps": 12.0},
           "exports": {"output_mode": "video"}}
    assert pipeline.manifest_fps(old) == 12.0
    # export_fps 0 meant source: fall through to fps.
    old["request"]["export_fps"] = 0
    assert pipeline.manifest_fps(old) == 24.0
    # exports.fps (explicit effective rate) wins.
    new = {"fps": 24.0, "request": {"export_fps": 12.0},
           "exports": {"fps": 23.976}}
    assert pipeline.manifest_fps(new) == 23.976
    # Corrupt values are skipped, never trusted.
    for bad in (float("nan"), float("inf"), True, "fast", -5, None):
        m = {"fps": 24.0, "exports": {"fps": bad},
             "request": {"export_fps": bad}}
        assert pipeline.manifest_fps(m) == 24.0, bad
    assert pipeline.manifest_fps({}) == 24.0
    assert pipeline.manifest_fps(None) == 24.0
    assert pipeline.manifest_fps({"fps": 9999}) == 240.0


def test_resume_repairs_pre_fix_manifest_instead_of_regenerating(
        tmp_path):
    src = _clip(tmp_path / "clip.mp4", fps=24.0, frames=6)
    out = str(tmp_path / "job_amvfx")
    kwargs = dict(profile="lite", passes=["source"],
                  output_mode="video", video_container="mp4",
                  video_codec="h264", export_fps=12.0)
    pipeline.run(src, out, **kwargs)
    # Rewind the manifest to its pre-v0.185.0 shape.
    path = os.path.join(out, "manifest.json")
    with open(path) as f:
        manifest = json.load(f)
    manifest["fps"] = 24.0
    manifest.pop("source_fps")
    manifest["exports"].pop("fps")
    manifest["exports"].pop("export_fps")
    with open(path, "w") as f:
        json.dump(manifest, f)
    again = pipeline.run(src, out, **kwargs)
    assert again["resumed"] is True
    assert "repaired" in again["resume_reason"]
    assert again["fps"] == 12.0
    with open(path) as f:
        on_disk = json.load(f)
    assert on_disk["fps"] == 12.0
    assert on_disk["source_fps"] == 24.0
    assert on_disk["exports"]["fps"] == 12.0


def test_desktop_persist_keeps_fractional_export_fps(
        tmp_path, monkeypatch):
    monkeypatch.setenv("AMVFX_USER_DIR", str(tmp_path))
    from amvfx import desktop_api, settings
    om = {"exr_companion": False, "image_format": "png",
          "video_container": "mp4", "video_codec": "h264"}
    nums = {"video_crf": 18, "export_fps": 23.976, "max_width": 0}
    saved = desktop_api._persist_generate_settings(
        "lite", "video", om, nums)
    assert saved["export_fps"] == 23.976
    assert settings.load_settings()["export_fps"] == 23.976
    nums["export_fps"] = 29.97
    desktop_api._persist_generate_settings("lite", "video", om, nums)
    assert settings.load_settings()["export_fps"] == 29.97


def test_player_uses_effective_rate_for_pre_fix_job(tmp_path):
    job = tmp_path / "job_amvfx"
    (job / "source").mkdir(parents=True)
    for i in range(3):
        cv2.imwrite(str(job / "source" / f"frame_{i:04d}.png"),
                    np.zeros((8, 8, 3), np.uint8))
    (job / "manifest.json").write_text(json.dumps({
        "fps": 24.0, "frames": 3, "passes": ["source"],
        "request": {"export_fps": 12.0},
        "exports": {"output_mode": "sequence",
                    "image_format": "png"}}))
    from amvfx import desktop_api
    info = desktop_api.job_frames(str(job), "source")
    assert info["fps"] == 12.0


def test_ae_hosts_time_by_effective_rate():
    # CEP host: one helper, used by conform and comp creation.
    assert "function amvfxManifestFps(manifest)" in HOST_JSX
    assert "exports_.fps" in HOST_JSX
    assert "request.export_fps" in HOST_JSX
    assert "var fps = amvfxManifestFps(manifest)" in HOST_JSX
    assert "amvfxManifestFps(manifest) || (first.frameRate" in HOST_JSX
    # ScriptUI panel: reads the manifest, conforms sequences,
    # builds the comp at the job rate (was AE's default).
    assert "function amvfxManifestFps(manifest)" in PANEL_JSX
    assert "amvfxReadManifest(out.fsName)" in PANEL_JSX
    assert "item.mainSource.conformFrameRate = jobFps" in PANEL_JSX
    assert "var compFps = jobFps || first.frameRate || 30" in PANEL_JSX
    assert "manifest.frames / compFps" in PANEL_JSX
