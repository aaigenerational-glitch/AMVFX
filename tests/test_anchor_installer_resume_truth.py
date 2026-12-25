"""Anchor bundle v0.218.0 truth fixes.

Installer: frozen payload files bundled one directory too deep
(PyInstaller --add-data DEST is a directory), a lone app.py
bypassed the non-install target guard, payload-parent targets
destroyed the source, partial payloads deleted installed items,
mid-swap failures left mixed installs. Pipeline: resume
fingerprint omitted hold_threshold, corrupt pass movies resumed
as verified. Desktop: truncated engine response hung api()
forever. Settings: corrupt custom presets/looks silently
destroyed by the next save. AE: ScriptUI macOS tilde defaults
could not run + empty-source crash, CEP light drag snapped
back-half azimuths to the front. Resolve/Fusion/Nuke: partial
relight_settings.json silently dropped the relit.
"""
import importlib.util
import json
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(
        name, os.path.join(ROOT, rel))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _src(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


def _core_payload(payload):
    payload.mkdir(parents=True, exist_ok=True)
    (payload / "VERSION").write_text("1.0\n")
    (payload / "app.py").write_text("# new app\n")
    (payload / "launch_amvfx.py").write_text("# new\n")
    (payload / "requirements.txt").write_text("\n")
    (payload / "amvfx").mkdir(exist_ok=True)
    (payload / "amvfx" / "__init__.py").write_text("")
    (payload / "installer").mkdir(exist_ok=True)
    (payload / "desktop").mkdir(exist_ok=True)
    return payload


def _existing_install(target):
    target.mkdir(parents=True, exist_ok=True)
    (target / "VERSION").write_text("0.9\n")
    (target / "app.py").write_text("# old app\n")
    (target / "amvfx").mkdir(exist_ok=True)
    (target / "amvfx" / "__init__.py").write_text("")
    return target


# ---------------------------------------------------------- installer

def test_build_payload_args_files_land_at_top_level(tmp_path):
    build = _load("amvfx_installer_build",
                  os.path.join("installer", "build.py"))
    _core_payload(tmp_path)
    for item in build.PAYLOAD_ITEMS:
        p = tmp_path / item
        if not p.exists():
            if "." in item:
                p.write_text("x")
            else:
                p.mkdir(parents=True)
    args = build.payload_args(str(tmp_path), sep=":")
    by_src = {a.split("=", 1)[1].rsplit(":", 1)[0]:
              a.rsplit(":", 1)[1] for a in args}
    # Files dest "." (top level), dirs dest their own name.
    assert by_src[str(tmp_path / "app.py")] == "."
    assert by_src[str(tmp_path / "VERSION")] == "."
    assert by_src[str(tmp_path / "requirements.txt")] == "."
    assert by_src[str(tmp_path / "amvfx")] == "amvfx"
    assert by_src[str(tmp_path / "desktop")] == "desktop"


def test_build_payload_args_missing_item_fails(tmp_path):
    build = _load("amvfx_installer_build2",
                  os.path.join("installer", "build.py"))
    with pytest.raises(SystemExit, match="payload item missing"):
        build.payload_args(str(tmp_path), sep=":")


def test_install_refuses_unrelated_project_with_app_py(
        tmp_path, monkeypatch):
    inst = _load("amvfx_installer_a",
                 os.path.join("installer", "install.py"))
    payload = _core_payload(tmp_path / "payload")
    target = tmp_path / "my-project"
    (target / "docs").mkdir(parents=True)
    (target / "examples").mkdir()
    (target / "desktop").mkdir()
    (target / "app.py").write_text("# my own app\n")
    (target / "docs" / "mine.txt").write_text("mine")
    (target / "examples" / "mine.txt").write_text("mine")
    (target / "desktop" / "mine.txt").write_text("mine")
    monkeypatch.setattr(inst, "PAYLOAD", str(payload))
    with pytest.raises(SystemExit, match="not an AMVFX install"):
        inst.install_app(str(target), dry=False)
    assert (target / "docs" / "mine.txt").read_text() == "mine"
    assert (target / "app.py").read_text() == "# my own app\n"


def test_install_refuses_payload_parent_and_child(
        tmp_path, monkeypatch):
    inst = _load("amvfx_installer_b",
                 os.path.join("installer", "install.py"))
    payload = _core_payload(tmp_path / "parent" / "amvfx-payload")
    monkeypatch.setattr(inst, "PAYLOAD", str(payload))
    with pytest.raises(SystemExit, match="contains or sits inside"):
        inst.install_app(str(tmp_path / "parent"), dry=False)
    with pytest.raises(SystemExit, match="contains or sits inside"):
        inst.install_app(str(payload / "sub"), dry=False)
    assert (payload / "app.py").read_text() == "# new app\n"


def test_install_refuses_partial_payload_untouched(
        tmp_path, monkeypatch):
    inst = _load("amvfx_installer_c",
                 os.path.join("installer", "install.py"))
    payload = _core_payload(tmp_path / "payload")
    (payload / "desktop").rmdir()  # core item missing
    target = _existing_install(tmp_path / "target")
    (target / "desktop").mkdir()
    (target / "desktop" / "keep.txt").write_text("keep")
    monkeypatch.setattr(inst, "PAYLOAD", str(payload))
    with pytest.raises(SystemExit, match="payload is incomplete"):
        inst.install_app(str(target), dry=False)
    assert (target / "desktop" / "keep.txt").read_text() == "keep"
    assert (target / "app.py").read_text() == "# old app\n"


def test_install_rolls_back_on_copy_failure(tmp_path, monkeypatch):
    inst = _load("amvfx_installer_d",
                 os.path.join("installer", "install.py"))
    payload = _core_payload(tmp_path / "payload")
    target = _existing_install(tmp_path / "target")
    monkeypatch.setattr(inst, "PAYLOAD", str(payload))
    real_copytree = inst.shutil.copytree

    def boom(src, dst, **kw):
        if os.path.basename(src) == "desktop":
            raise OSError("disk full (injected)")
        return real_copytree(src, dst, **kw)

    monkeypatch.setattr(inst.shutil, "copytree", boom)
    with pytest.raises(OSError, match="disk full"):
        inst.install_app(str(target), dry=False)
    # Every swapped item restored; no backup left behind.
    assert (target / "app.py").read_text() == "# old app\n"
    assert (target / "VERSION").read_text() == "0.9\n"
    assert not (target / ".amvfx-install-backup").exists()


def test_updater_core_type_blind_archive_refused(tmp_path):
    from amvfx import updater
    import zipfile
    app = _existing_install(tmp_path / "app")
    (app / "desktop").mkdir()
    (app / "installer").mkdir()
    zpath = tmp_path / "bad.zip"
    with zipfile.ZipFile(zpath, "w") as z:
        z.writestr("AMVFX-main/VERSION", "2.0.0\n")
        z.writestr("AMVFX-main/app.py/", "")          # dir, not file
        z.writestr("AMVFX-main/launch_amvfx.py", "# x\n")
        z.writestr("AMVFX-main/amvfx/__init__.py", "")
        z.writestr("AMVFX-main/desktop", "a file")    # file, not dir
        z.writestr("AMVFX-main/installer/", "")
        z.writestr("AMVFX-main/requirements.txt", "\n")
    with pytest.raises(RuntimeError, match="incomplete"):
        updater.apply_update(str(app), source=str(zpath),
                             log=lambda m: None)
    assert (app / "app.py").read_text() == "# old app\n"
    assert (app / "desktop").is_dir()


# ----------------------------------------------------------- pipeline

def test_fingerprint_includes_hold_threshold(tmp_path):
    from amvfx import pipeline, speed
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"x" * 64)
    common = dict(profile="lite", passes=["source", "alpha"],
                  alpha_quality=False, marigold_steps=4, normal_format="opengl",
                  normal_backend="derived", alpha_backend="birefnet",
                  key_color=None, key_similarity=None,
                  key_smoothness=None, max_frames=0, max_width=0,
                  start_frame=0, end_frame=0, output_mode="sequence",
                  exr_companion=False, image_format="png",
                  video_container="mp4", video_codec="h264",
                  video_crf=18, export_fps=0, device="cpu")
    quality = speed.resolve("quality")
    balanced = speed.resolve("balanced", alpha_size=1024,
                             depth_size=518, marigold_steps=8)
    assert quality["hold_threshold"] != balanced["hold_threshold"]
    fp_q = pipeline.request_fingerprint(
        str(clip), speed_settings=quality, **common)
    fp_b = pipeline.request_fingerprint(
        str(clip), speed_settings=balanced, **common)
    assert fp_q != fp_b
    assert fp_q["speed"]["hold_threshold"] == 0.0
    assert fp_b["speed"]["hold_threshold"] == 0.0005


def _video_job(tmp_path, movie_bytes=None):
    from amvfx import pipeline
    job = tmp_path / "job"
    job.mkdir()
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"x" * 64)
    fp = pipeline.request_fingerprint(
        str(clip), profile="lite", passes=["source"],
        alpha_quality=False, marigold_steps=4, normal_format="opengl",
        normal_backend="derived", alpha_backend="birefnet",
        key_color=None, key_similarity=None, key_smoothness=None,
        max_frames=0, max_width=0, start_frame=0, end_frame=0,
        output_mode="video", exr_companion=False,
        image_format="png", video_container="mp4",
        video_codec="h264", video_crf=18, export_fps=0,
        device="cpu", speed_settings={})
    manifest = {
        "frames": 5, "passes": ["source"], "request": fp,
        "resolution": [64, 64],
        "exports": {"output_mode": "video",
                    "video_container": "mp4",
                    "video_files": ["source.mp4"],
                    "video_resolution": [64, 64],
                    "multilayer_exr": False}}
    (job / "manifest.json").write_text(json.dumps(manifest))
    (job / "source.mp4").write_bytes(
        movie_bytes if movie_bytes is not None
        else b"NOTAVIDEO" * 100)
    return job, fp


def test_resume_refuses_corrupt_movie(tmp_path):
    from amvfx import pipeline
    job, fp = _video_job(tmp_path)
    manifest, reason = pipeline.check_resume(str(job), fp)
    assert manifest is None
    assert "source.mp4" in reason and "corrupt" in reason


def test_resume_accepts_real_movie(tmp_path):
    cv2 = pytest.importorskip("cv2")
    import numpy as np
    path = tmp_path / "real.mp4"
    writer = cv2.VideoWriter(
        str(path), cv2.VideoWriter_fourcc(*"mp4v"), 24, (64, 64))
    if not writer.isOpened():
        pytest.skip("mp4v writer unavailable")
    for _ in range(5):
        writer.write(np.zeros((64, 64, 3), dtype="uint8"))
    writer.release()
    from amvfx import pipeline
    job, fp = _video_job(tmp_path, path.read_bytes())
    manifest, reason = pipeline.check_resume(str(job), fp)
    assert manifest is not None, reason


# ---------------------------------------------------- desktop/settings

def test_desktop_api_settles_on_truncated_response():
    main = _src(os.path.join("desktop", "main.js"))
    assert 'res.on("error"' in main
    assert 'res.on("aborted"' in main
    assert "let settled = false" in main


def test_corrupt_presets_and_looks_backed_up_on_save(
        tmp_path, monkeypatch):
    from amvfx import settings
    monkeypatch.setattr(settings, "_path",
                        lambda name: str(tmp_path / name))
    (tmp_path / "custom_presets.json").write_text('{"presets": {')
    (tmp_path / "custom_looks.json").write_text("not json")
    warnings = settings.user_data_warnings()
    assert len(warnings) == 2
    assert any("custom_presets.json" in w for w in warnings)
    settings.save_custom_preset("New", {"exposure": 1.0})
    assert (tmp_path / "custom_presets.json.bak").read_text() \
        == '{"presets": {'
    assert "New" in settings.load_custom_presets()
    settings.save_custom_look({"name": "Mine"})
    assert (tmp_path / "custom_looks.json.bak").read_text() \
        == "not json"
    assert settings.user_data_warnings() == []


# ----------------------------------------------------------------- AE

def test_scriptui_tilde_defaults_and_empty_source_guard():
    panel = _src(os.path.join("AE", "AMVFX_Panel.jsx"))
    assert "function expandHome(p)" in panel
    assert 'var defaultDir = Folder("~").fsName + "/AMVFX";' in panel
    assert 'var defaultDir = "~/AMVFX";' not in panel
    assert "if (!srcPath.text)" in panel
    assert panel.count("!out || !out.exists") >= 4


def test_cep_light_drag_is_absolute_one_to_one():
    # v0.307.0 (John: circles "move away"): relative dAz made the
    # handle move ~2.64x the mouse. Absolute grab-offset tracking
    # with continuity-branch asin inverse replaces it; the old
    # snap-180-to-0 inverse chose the front branch unconditionally.
    main = _src(os.path.join("AE", "cep-extension", "client",
                             "main.js"))
    assert "dragTargetPercent" in main
    assert "lightFromHandlePos" in main
    assert "var startAz = light.azimuth" not in main


# ------------------------------------------------- Resolve/host_layout

@pytest.mark.parametrize("record", [{}, {"fps": 24},
                                    {"output_mode": "bogus"}])
def test_partial_relight_record_still_imports_relit(
        tmp_path, record):
    from amvfx import host_layout
    job = tmp_path / "job"
    (job / "source").mkdir(parents=True)
    (job / "relit").mkdir()
    (job / "source" / "frame_0000.png").write_bytes(b"x")
    (job / "relit" / "frame_0000.png").write_bytes(b"x")
    (job / "manifest.json").write_text(json.dumps({
        "passes": ["source"], "frames": 1,
        "exports": {"output_mode": "sequence",
                    "image_format": "png"}}))
    (job / "relight_settings.json").write_text(json.dumps(record))
    plan = host_layout.layout_plan(str(job))
    assert "relit" in [p["name"] for p in plan["passes"]]
    assert "relit" not in plan["missing"]

    resolve = _load("amvfx_resolve_anchor",
                    os.path.join("DaVinci", "AMVFX_Resolve.py"))
    rplan = resolve.job_import_plan(str(job))
    assert "relit" in [name for name, *_ in rplan["items"]]
