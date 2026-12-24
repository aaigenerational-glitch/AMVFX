"""Anchor bundle v0.289.0 (2026-12-22): core-truth fixes from a
three-way audit (frame_range downstream, CC/Relight render truth,
installer/updater/host sync).

- Project file: work-area fields + owning job survive save/open
  (engine dropped rel-wa-* as unknown; restore guessed the job).
- Resolve: whole-job "frame_range": null is normal, not invalid.
- Fusion/Nuke: trimmed relit movie + starting_frame sequence
  align via the recorded frame_range (Global = timeline frames,
  Trim/Read = source frames; Nuke frame expression).
- Updater/installer: packaged Electron builds refuse in-app
  payload update by name (asar shell never loads the swapped
  copy); desktop/node_modules survives update + install.
- Relight revert: reverting to the oldest snapshot on a full
  shelf no longer prunes/destroys the target.
- CLI relight: --frame-range (1-based) and recorded range from
  --settings honoured instead of silently whole-job.

Real AE/Blender/Resolve/Fusion/Nuke/Electron execution still
needs John's machine; host text is pinned here.
"""
import importlib.util
import json
import os
import zipfile

import pytest

from amvfx import host_layout, project, relight, updater

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(*parts):
    with open(os.path.join(ROOT, *parts)) as f:
        return f.read()


def _write(path, data=b"x"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    mode = "wb" if isinstance(data, bytes) else "w"
    with open(path, mode) as f:
        f.write(data)
    return path


# --- project work area -------------------------------------------

def test_project_work_area_fields_and_job_survive(tmp_path):
    job = str(tmp_path)
    result = project.validate_project({
        "kind": "amvfx-project", "schema": 1, "name": "t",
        "workspace": {
            "jobs": {"relight_job": job, "cc_job": job,
                     "work_area_job": job},
            "fields": {"rel-wa-use": True, "rel-wa-in": 49,
                       "rel-wa-out": 60},
        }})
    ws = result["project"]["workspace"]
    assert ws["fields"]["rel-wa-use"] is True
    assert ws["fields"]["rel-wa-in"] == 49
    assert ws["fields"]["rel-wa-out"] == 60
    assert ws["jobs"]["work_area_job"] == job
    assert not [w for w in result["warnings"]
                if "rel-wa" in w], result["warnings"]


def test_project_field_inf_dropped():
    result = project.validate_project({
        "kind": "amvfx-project", "schema": 1,
        "workspace": {"fields": {"rel-wa-in": float("inf")}}})
    assert "rel-wa-in" not in \
        result["project"]["workspace"]["fields"]


def test_renderer_collects_and_restores_work_area_job():
    app = _read("desktop", "renderer", "app.js")
    assert "work_area_job: (bundle24.workArea &&" in app
    assert "job: jobs.work_area_job || jobs.cc_job ||" in app


# --- Resolve null frame_range ------------------------------------

def _resolve_module():
    spec = importlib.util.spec_from_file_location(
        "amvfx_resolve_anchor",
        os.path.join(ROOT, "DaVinci", "AMVFX_Resolve.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_resolve_whole_job_null_frame_range_is_clean():
    mod = _resolve_module()
    problems = []
    assert mod._relit_start_frame(
        {"frame_range": None}, problems) == 0
    assert problems == []
    problems = []
    assert mod._relit_start_frame(
        {"frame_range": {"start": 48, "end": 59}},
        problems) == 48
    assert problems == []
    problems = []
    assert mod._relit_start_frame(
        {"frame_range": "junk"}, problems) == 0
    assert problems and "invalid" in problems[0]


# --- Fusion / Nuke alignment -------------------------------------

def _job(tmp_path, record, relit_files):
    job = str(tmp_path)
    for i in range(60):
        _write(os.path.join(job, f"source/frame_{i:04d}.png"))
    for rel in relit_files:
        _write(os.path.join(job, rel))
    with open(os.path.join(job, "manifest.json"), "w") as f:
        json.dump({"frames": 60, "passes": ["source"], "fps": 24,
                   "exports": {"output_mode": "sequence",
                               "image_format": "png",
                               "fps": 24}}, f)
    with open(os.path.join(job, "relight_settings.json"), "w") as f:
        json.dump(record, f)
    return job


def test_fusion_nuke_trimmed_relit_movie_aligns(tmp_path):
    job = _job(tmp_path,
               {"output_mode": "video", "video_container": "mp4",
                "fps": 24, "frames": 12,
                "frame_range": {"start": 48, "end": 59}},
               ["relit.mp4"])
    fusion = host_layout.fusion_setting(job)
    assert "GlobalIn = Input { Value = 48 }" in fusion
    assert "GlobalOut = Input { Value = 59 }" in fusion
    assert "TrimIn = Input { Value = 0 }" in fusion
    assert "TrimOut = Input { Value = 11 }" in fusion
    nuke = host_layout.nuke_script(job)
    assert " first 0" in nuke and " last 11" in nuke
    assert "frame_mode expression" in nuke
    assert 'frame "frame-48"' in nuke


def test_fusion_nuke_starting_frame_sequence_aligns(tmp_path):
    job = _job(tmp_path,
               {"output_mode": "sequence", "image_format": "png",
                "fps": 24, "frames": 12,
                "frame_range": {"start": 48, "end": 59}},
               [f"relit/frame_{i:04d}.png"
                for i in range(1049, 1061)])
    fusion = host_layout.fusion_setting(job)
    assert "GlobalIn = Input { Value = 48 }" in fusion
    assert "GlobalOut = Input { Value = 59 }" in fusion
    assert "TrimIn = Input { Value = 1049 }" in fusion
    assert "TrimOut = Input { Value = 1060 }" in fusion
    nuke = host_layout.nuke_script(job)
    assert " first 1049" in nuke and " last 1060" in nuke
    assert 'frame "frame+1001"' in nuke


def test_fusion_whole_job_relit_unchanged(tmp_path):
    job = _job(tmp_path,
               {"output_mode": "sequence", "image_format": "png",
                "fps": 24, "frames": 60, "frame_range": None},
               [f"relit/frame_{i:04d}.png" for i in range(60)])
    fusion = host_layout.fusion_setting(job)
    assert "GlobalIn" not in fusion
    nuke = host_layout.nuke_script(job)
    assert "frame_mode" not in nuke


# --- packaged update guard + node_modules ------------------------

def _update_zip(tmp_path):
    src = os.path.join(str(tmp_path), "src", "AMVFX-main")
    _write(os.path.join(src, "VERSION"), "9.9.9\n")
    _write(os.path.join(src, "app.py"), "# new\n")
    _write(os.path.join(src, "amvfx/__init__.py"), "")
    for core in ("launch_amvfx.py", "requirements.txt",
                 "desktop/main.js", "installer/install.py"):
        _write(os.path.join(src, core), "# core\n")
    zpath = os.path.join(str(tmp_path), "update.zip")
    with zipfile.ZipFile(zpath, "w") as z:
        for root, _dirs, files in os.walk(
                os.path.join(str(tmp_path), "src")):
            for fn in files:
                full = os.path.join(root, fn)
                z.write(full, os.path.relpath(
                    full, os.path.join(str(tmp_path), "src")))
    return zpath


def test_packaged_apply_refused_before_touching(tmp_path):
    app = os.path.join(str(tmp_path), "AMVFX")
    _write(os.path.join(app, "VERSION"), "0.2.0\n")
    _write(os.path.join(app, "app.py"), "# old\n")
    with pytest.raises(RuntimeError, match="packaged"):
        updater.apply_update(app, source=_update_zip(tmp_path),
                             log=lambda m: None, packaged=True)
    assert _read_abs(os.path.join(app, "app.py")) == "# old\n"


def _read_abs(path):
    with open(path) as f:
        return f.read()


def test_update_preserves_desktop_node_modules(tmp_path):
    app = os.path.join(str(tmp_path), "AMVFX")
    _write(os.path.join(app, "VERSION"), "0.2.0\n")
    _write(os.path.join(app, "app.py"), "# old\n")
    _write(os.path.join(
        app, "desktop/node_modules/electron/sentinel.txt"),
        "electron\n")
    new = updater.apply_update(app, source=_update_zip(tmp_path),
                               log=lambda m: None, packaged=False)
    assert new == "9.9.9"
    assert _read_abs(os.path.join(
        app, "desktop/node_modules/electron/sentinel.txt")) \
        == "electron\n"


def test_packaged_flag_wiring():
    main = _read("desktop", "main.js")
    assert 'AMVFX_PACKAGED: app.isPackaged ? "1" : "0"' in main
    api = _read("amvfx", "desktop_api.py")
    assert 'info.get("packaged")' in api
    app = _read("desktop", "renderer", "app.js")
    assert "info.apply_blocked" in app


# --- snapshot revert ---------------------------------------------

def test_revert_oldest_on_full_shelf_keeps_target(tmp_path):
    out = str(tmp_path)
    for version in range(1, 11):
        snap = os.path.join(out, "relight_snapshots",
                            f"v{version}")
        _write(os.path.join(snap, "relit/frame_0000.png"),
               f"look{version}".encode())
        _write(os.path.join(snap, "snapshot.json"),
               json.dumps({"version": version}))
    _write(os.path.join(out, "relit/frame_0000.png"), b"current")
    record = relight.revert_relight(out, version=1)
    assert record["reverted_to_version"] == 1
    with open(os.path.join(out, "relit/frame_0000.png"),
              "rb") as f:
        assert f.read() == b"look1"
    # The replaced current look was snapshotted, not destroyed.
    assert record["replaced_snapshot"]["version"] == 11


# --- CLI frame range ---------------------------------------------

def test_cli_frame_range_flag_and_recorded():
    cli = _read("amvfx", "cli.py")
    assert '"--frame-range"' in cli
    assert 'recorded_range = data["frame_range"]' in cli
    assert "frame_range=frame_range" in cli
    assert '"start": lo - 1, "end": hi - 1' in cli
