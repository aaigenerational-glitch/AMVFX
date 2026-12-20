"""v0.233.0: confirmed workspace cleanup + settings-in-output-name.

Cleanup deletes ONLY stale incomplete downloads and old
.amvfx_export_* staging orphans, dry-run by default, explicit
confirm required; active partials / finished models / job folders
are always kept. Settings-in-output-name is opt-in (default off):
the job folder carries _amvfx_<profile>_a<alpha>_d<depth> via
safe_component, previewed by preflight and recorded in the
fingerprint/manifest.
"""
import json
import os
import time

import numpy as np
import pytest

from amvfx import (cli, desktop_api, io_utils, naming, pipeline,
                   preflight, settings, speed, workspace_report)

DAY = 24 * 3600


def _write(path, data=b"x", age_days=0):
    path = str(path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)
    if age_days:
        old = time.time() - age_days * DAY
        os.utime(path, (old, old))
    return path


def _fixture(tmp_path):
    """Cache + job folder with every keep/delete class present."""
    cache = tmp_path / "hub"
    blobs = cache / "models--org--depth" / "blobs"
    model = _write(blobs / "abc123", b"w" * 1000, age_days=30)
    stale_old = _write(blobs / "abc123.etag.incomplete",
                       b"s" * 50, age_days=10)
    stale_young = _write(blobs / "abc123.other.incomplete",
                         b"s" * 30, age_days=1)
    active_old = _write(
        cache / "models--org--alpha" / "blobs"
        / "def456.etag.incomplete", b"p" * 200, age_days=30)
    job = tmp_path / "clip_amvfx"
    manifest = _write(job / "manifest.json", b"{}", age_days=30)
    frame = _write(job / "source" / "frame_0000.png", b"png",
                   age_days=30)
    orphan_old = job / ".amvfx_export_old"
    _write(orphan_old / "alpha" / "frame_0000.png", b"o" * 40,
           age_days=10)
    old = time.time() - 10 * DAY
    os.utime(orphan_old / "alpha", (old, old))
    os.utime(orphan_old, (old, old))
    # Dir mtime old but a file inside is young: a live export.
    orphan_young = job / ".amvfx_export_live"
    _write(orphan_young / "f.bin", b"o" * 10)
    os.utime(orphan_young, (old, old))
    # Symlinked staging name pointing outside the job folder.
    outside = tmp_path / "outside"
    outside_file = _write(outside / "keep.bin", b"k" * 10,
                          age_days=30)
    link = job / ".amvfx_export_link"
    os.symlink(outside, link)
    return {
        "cache": str(cache), "job": str(job), "model": model,
        "stale_old": stale_old, "stale_young": stale_young,
        "active_old": active_old, "manifest": manifest,
        "frame": frame, "orphan_old": str(orphan_old),
        "orphan_young": str(orphan_young),
        "outside_file": outside_file, "link": str(link),
    }


def _cleanup(fx, **kw):
    kw.setdefault("cache_dir", fx["cache"])
    kw.setdefault("history_entries", [])
    kw.setdefault("extra_dirs", [fx["job"]])
    kw.setdefault("last_job_dir", "")
    return workspace_report.cleanup_workspace(**kw)


def test_cleanup_dry_run_lists_bytes_and_deletes_nothing(tmp_path):
    fx = _fixture(tmp_path)
    result = _cleanup(fx)  # default: dry run, 7 days
    assert result["dry_run"] is True
    assert result["confirmed"] is False
    assert result["deleted"] == [] and result["deleted_bytes"] == 0
    kinds = {(c["kind"], c["path"]) for c in result["candidates"]}
    assert kinds == {("stale_incomplete", fx["stale_old"]),
                     ("staging_orphan", fx["orphan_old"])}
    assert result["candidate_bytes"] == 90
    assert "dry run" in result["summary"]
    assert "90 B" in result["summary"] or "90" in result["summary"]
    # Nothing moved.
    for key in ("model", "stale_old", "active_old", "manifest",
                "frame", "outside_file"):
        assert os.path.exists(fx[key]), key
    assert os.path.isdir(fx["orphan_old"])
    json.dumps(result)
    md = workspace_report.format_cleanup_markdown(result)
    assert "dry run" in md and "--confirm" in md


def test_cleanup_confirm_deletes_only_stale_and_old_orphans(tmp_path):
    fx = _fixture(tmp_path)
    result = _cleanup(fx, confirm=True)
    assert result["dry_run"] is False
    assert result["deleted_count"] == 2
    assert result["deleted_bytes"] == 90
    assert result["errors"] == []
    assert not os.path.exists(fx["stale_old"])
    assert not os.path.exists(fx["orphan_old"])
    # Always kept: active partial (any age), young stale, finished
    # model, the job itself, live staging, symlink + its target.
    for key in ("model", "stale_young", "active_old", "manifest",
                "frame", "outside_file"):
        assert os.path.exists(fx[key]), key
    assert os.path.isdir(fx["orphan_young"])
    assert os.path.islink(fx["link"])
    assert result["kept"]["active_incomplete"] == 1
    assert result["kept"]["active_incomplete_bytes"] == 200
    assert result["kept"]["young_stale_incomplete"] == 1
    assert result["kept"]["young_staging_orphans"] == 1
    assert result["kept"]["symlink_staging_orphans"] == 1


def test_cleanup_threshold_and_strict_confirm(tmp_path):
    fx = _fixture(tmp_path)
    # 20-day threshold: the 10-day items are no longer eligible.
    result = _cleanup(fx, older_than_seconds=20 * DAY,
                      confirm=True)
    assert result["candidate_count"] == 0
    assert os.path.exists(fx["stale_old"])
    assert os.path.isdir(fx["orphan_old"])
    # A truthy string never authorises deletion.
    with pytest.raises(ValueError, match="confirm"):
        _cleanup(fx, confirm="true")
    with pytest.raises(ValueError, match="older_than"):
        _cleanup(fx, older_than_seconds=-1)
    with pytest.raises(ValueError, match="older_than"):
        _cleanup(fx, older_than_seconds=float("inf"))


def test_cleanup_cli_dry_run_then_confirm(tmp_path, capsys,
                                          monkeypatch):
    fx = _fixture(tmp_path)
    monkeypatch.setenv("AMVFX_USER_DIR", str(tmp_path / "user"))
    args = ["workspace-cleanup", "--cache-dir", fx["cache"],
            "--dir", fx["job"], "--json"]
    assert cli.main(args) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["dry_run"] is True
    assert data["candidate_bytes"] == 90
    assert os.path.exists(fx["stale_old"])
    assert cli.main(args + ["--confirm"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["deleted_bytes"] == 90
    assert not os.path.exists(fx["stale_old"])
    assert os.path.exists(fx["active_old"])
    assert os.path.exists(fx["model"])


def test_cleanup_desktop_api_strict_and_job_conflict(tmp_path,
                                                     monkeypatch):
    monkeypatch.setenv("AMVFX_USER_DIR", str(tmp_path / "user"))
    code, payload = desktop_api.handle(
        "POST", "/api/workspace-cleanup", {"confirm": "true"})
    assert code == 400 and "confirm" in payload["error"]
    code, payload = desktop_api.handle(
        "POST", "/api/workspace-cleanup",
        {"confirm": False, "older_than_days": "7"})
    assert code == 400 and "older_than_days" in payload["error"]
    # Dry run is read-only and allowed any time.
    code, payload = desktop_api.handle(
        "POST", "/api/workspace-cleanup", {"confirm": False})
    assert code == 200 and payload["dry_run"] is True
    assert payload["deleted"] == []
    # Confirmed deletion is job-conflict guarded: a running
    # generate blocks it, with the reason named.
    fake = {"id": "fake-cleanup-guard", "kind": "generate",
            "status": "running", "percent": 10,
            "stage": "alpha", "result": None, "error": None,
            "target": "", "cancellable": True,
            "cancel_requested": False,
            "started_at": time.time()}
    with desktop_api._JOBS_LOCK:
        desktop_api.JOBS[fake["id"]] = fake
    try:
        code, payload = desktop_api.handle(
            "POST", "/api/workspace-cleanup", {"confirm": True})
        assert code == 400
        assert "workspace-cleanup" in payload["error"]
        # And cleanup blocks a generate starting under it.
        reason = desktop_api._job_conflict(
            "generate", "", {"kind": "workspace-cleanup"})
        assert reason and "cleanup" in reason
    finally:
        with desktop_api._JOBS_LOCK:
            desktop_api.JOBS.pop(fake["id"], None)


# ---- settings-in-output-name -----------------------------------------

def test_settings_suffix_naming():
    eff = speed.resolve("balanced")
    suffix = naming.settings_suffix(eff)
    assert suffix == "_amvfx_balanced_a512_d384"
    # Derived folder: suffix replaces the bare _amvfx marker.
    assert naming.apply_settings_suffix(
        "/jobs/clip_amvfx", suffix) == \
        "/jobs/clip_amvfx_balanced_a512_d384"
    # Custom folder: suffix appended.
    assert naming.apply_settings_suffix("/jobs/custom", suffix) == \
        "/jobs/custom_amvfx_balanced_a512_d384"
    # Idempotent, including a version-policy _2 sibling.
    once = naming.apply_settings_suffix("/jobs/clip_amvfx", suffix)
    assert naming.apply_settings_suffix(once, suffix) == once
    assert naming.apply_settings_suffix(once + "_2", suffix) == \
        once + "_2"
    # Effective sizes, not profile labels: quality + overrides.
    assert naming.settings_suffix(speed.resolve("quality")) == \
        "_amvfx_quality_a1024_d518"
    assert naming.settings_suffix(speed.resolve(
        "balanced", alpha_size=1024, depth_size=256)) == \
        "_amvfx_balanced_a1024_d256"
    # Long stems truncate/hash before the suffix (safe_component),
    # suffix intact, component within the derived-folder cap.
    long_out = naming.apply_settings_suffix(
        "/jobs/" + "a" * 250 + "_amvfx", suffix)
    name = long_out.rsplit("/", 1)[1]
    assert name.endswith(suffix) and len(name) <= 200
    # Illegal stem characters are sanitised, suffix intact.
    bad = naming.apply_settings_suffix("/jobs/a:b?c_amvfx", suffix)
    assert bad.rsplit("/", 1)[1].endswith(suffix)
    assert ":" not in bad and "?" not in bad


def test_settings_in_output_name_default_off_and_strict():
    assert settings.DEFAULT_SETTINGS[
        "settings_in_output_name"] is False
    out = settings.validate_settings(
        {"settings_in_output_name": True})
    assert out["settings_in_output_name"] is True
    warnings = []
    out = settings.validate_settings(
        {"settings_in_output_name": "true"}, warnings)
    assert out["settings_in_output_name"] is False and warnings
    assert desktop_api._settings_in_output_name({}) is False
    with pytest.raises(ValueError, match="settings_in_output_name"):
        desktop_api._settings_in_output_name(
            {"settings_in_output_name": "true"})


def test_preflight_preview_shows_settings_suffix(tmp_path):
    src = tmp_path / "clip.png"
    io_utils.save_png(str(src),
                      np.full((16, 20, 3), 0.5, np.float32))
    out = str(tmp_path / "clip_amvfx")
    rep = preflight.check_generate(
        str(src), out, passes=["source"], export_video=False,
        export_exr=False, settings_in_output_name=True)
    preview = rep["info"]["output_preview"]
    assert preview["job_folder"] == \
        "clip_amvfx_balanced_a512_d384"
    assert preview["output_dir"].endswith(
        "clip_amvfx_balanced_a512_d384")
    assert preview["settings_suffix"] == \
        "_amvfx_balanced_a512_d384"
    assert "_amvfx_balanced_a512_d384" in \
        preflight.summary_line(rep)
    # Default off: preview is the plain folder, no suffix recorded.
    rep = preflight.check_generate(
        str(src), out, passes=["source"], export_video=False,
        export_exr=False)
    preview = rep["info"]["output_preview"]
    assert preview["job_folder"] == "clip_amvfx"
    assert preview["settings_suffix"] == ""


def _fingerprint(tmp_path, **over):
    clip = tmp_path / "clip.mp4"
    if not clip.exists():
        clip.write_bytes(b"fake")
    kw = dict(
        profile="lite", passes=["source"], alpha_quality=False,
        marigold_steps=0, normal_format="opengl",
        normal_backend="auto", alpha_backend="birefnet",
        key_color="green", key_similarity=0.25,
        key_smoothness=0.15, max_frames=0, max_width=0,
        start_frame=0, end_frame=0, output_mode="sequence",
        exr_companion=False, image_format="png",
        video_container="mp4", video_codec="h264", video_crf=18,
        export_fps=0, device="auto",
        speed_settings={"alpha_size": 512, "depth_size": 384,
                        "marigold_steps": 4,
                        "encode_preset": "medium",
                        "hold_threshold": 0.0005,
                        "keep_blinks": True,
                        "alpha_quality": False})
    kw.update(over)
    return pipeline.request_fingerprint(str(clip), **kw)


def test_fingerprint_records_settings_suffix(tmp_path):
    off = _fingerprint(tmp_path)
    on = _fingerprint(
        tmp_path, settings_in_output_name=True,
        settings_suffix="_amvfx_balanced_a512_d384")
    assert off["settings_in_output_name"] is False
    assert off["settings_suffix"] == ""
    assert on["settings_in_output_name"] is True
    assert on["settings_suffix"] == "_amvfx_balanced_a512_d384"
    assert on != off  # suffixed job never resumes an unsuffixed one


def test_pipeline_run_settings_in_output_name(tmp_path):
    src = tmp_path / "clip.png"
    io_utils.save_png(str(src),
                      np.full((16, 20, 3), 0.5, np.float32))
    manifest = pipeline.run(
        str(src), str(tmp_path / "clip_amvfx"),
        passes=["source"], settings_in_output_name=True)
    out = tmp_path / "clip_amvfx_balanced_a512_d384"
    assert manifest["output_dir"] == str(out)
    assert (out / "manifest.json").is_file()
    assert manifest["settings_in_output_name"] is True
    assert manifest["settings_suffix"] == \
        "_amvfx_balanced_a512_d384"
    assert manifest["exports"]["settings_suffix"] == \
        "_amvfx_balanced_a512_d384"
    assert manifest["exports"]["job_folder"] == \
        "clip_amvfx_balanced_a512_d384"
    assert manifest["request"]["settings_in_output_name"] is True
    assert manifest["request"]["settings_suffix"] == \
        "_amvfx_balanced_a512_d384"
    # Identical re-run resumes the suffixed folder.
    again = pipeline.run(
        str(src), str(tmp_path / "clip_amvfx"),
        passes=["source"], settings_in_output_name=True)
    assert again["resumed"] is True
    assert again["output_dir"] == str(out)
    # Default off keeps the plain folder.
    plain = pipeline.run(str(src), str(tmp_path / "plain_amvfx"),
                         passes=["source"])
    assert plain["output_dir"] == str(tmp_path / "plain_amvfx")
    assert plain["settings_in_output_name"] is False
    assert plain["settings_suffix"] == ""


def test_surfaces_carry_both_features():
    root = os.path.dirname(os.path.dirname(
        os.path.abspath(__file__)))
    with open(os.path.join(root, "desktop/renderer/app.js")) as f:
        app_js = f.read()
    with open(os.path.join(root,
                           "desktop/renderer/index.html")) as f:
        index = f.read()
    with open(os.path.join(root, "amvfx/cli.py")) as f:
        cli_src = f.read()
    assert 'id="gen-settings-in-output-name"' in index
    assert 'id="workspace-cleanup"' in index
    assert "settings_in_output_name:" in app_js
    assert '"/api/workspace-cleanup"' in app_js
    assert "confirm: false" in app_js  # dry run first
    assert "confirm: true" in app_js
    assert "--settings-in-output-name" in cli_src
    assert "workspace-cleanup" in cli_src
    assert "--confirm" in cli_src
