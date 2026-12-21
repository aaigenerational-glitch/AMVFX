"""Batch E truth fixes: desktop shell/renderer/installer GUI,
desktop_api job honesty, updater rollback/reporting, host-extension
sync, installer option truth, AE CEP + ScriptUI panels.

API-level where the engine can be exercised directly; source-pinned
for Electron/renderer/ExtendScript surfaces that cannot run here.
"""
import importlib.util
import io
import os
import sys
import threading
import zipfile

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from amvfx import desktop_api, host_extensions, updater  # noqa: E402


def _src(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


@pytest.fixture(autouse=True)
def _clean_jobs():
    desktop_api.JOBS.clear()
    desktop_api._JOB_CANCEL.clear()
    yield
    desktop_api.JOBS.clear()
    desktop_api._JOB_CANCEL.clear()


def _installer():
    spec = importlib.util.spec_from_file_location(
        "amvfx_installer_e", os.path.join(ROOT, "installer", "install.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ---------------------------------------------------------- desktop_api

def test_query_string_does_not_truncate_body_lists(monkeypatch):
    seen = {}
    monkeypatch.setattr(desktop_api, "start_job",
                        lambda kind, body: seen.update(body) or "job1")
    code, _ = desktop_api.handle(
        "POST", "/api/job/start?x=1",
        {"kind": "generate", "passes": ["alpha", "depth"]})
    assert code == 202
    assert seen["passes"] == ["alpha", "depth"]


@pytest.mark.parametrize("route,name", [
    ("/api/custom-preset", "preset"), ("/api/custom-look", "look")])
def test_delete_string_false_deletes_nothing(route, name):
    code, payload = desktop_api.handle(
        "POST", route, {"name": "whatever", "delete": "false"})
    assert code == 400
    assert "nothing was deleted" in payload["error"]


def test_cancel_finished_job_never_claims_cancelling():
    desktop_api.JOBS["j1"] = {"id": "j1", "kind": "generate",
                              "status": "done", "cancel_requested": False}
    desktop_api._JOB_CANCEL["j1"] = threading.Event()
    code, payload = desktop_api.handle(
        "POST", "/api/job/cancel", {"id": "j1"})
    assert code == 200
    assert payload["cancelling"] is False
    assert desktop_api.JOBS["j1"]["cancel_requested"] is False
    assert not desktop_api._JOB_CANCEL["j1"].is_set()


def test_progress_nan_never_paints_100(monkeypatch):
    captured = {}
    done = threading.Event()

    def fake_run(kind, body, progress, cancel_event=None):
        progress("working", float("nan"))
        progress("working", float("inf"))
        captured["percent"] = desktop_api.JOBS[
            next(iter(desktop_api.JOBS))]["percent"]
        done.set()
        return {}

    monkeypatch.setattr(desktop_api, "_run_job", fake_run)
    desktop_api.start_job("generate", {"input": "/tmp/x.mp4",
                                       "out": "/tmp/x_out_e"})
    assert done.wait(5)
    assert captured["percent"] < 100


def test_sync_job_error_keeps_real_percent():
    job, _ = desktop_api._register_job(
        "relight", {"job_dir": "/tmp/job_e"})
    job["percent"] = 40
    desktop_api._finish_sync_job(job, RuntimeError("boom"))
    assert job["status"] == "error"
    assert job["percent"] == 40


def test_preset_preview_failure_keeps_finished_job(monkeypatch):
    from amvfx import relight

    def boom(*a, **k):
        raise RuntimeError("preview render died")

    monkeypatch.setattr(relight, "preset_previews", boom)
    previews, warning = desktop_api._preset_previews_best_effort(
        "/tmp/job_e", lambda *a: None)
    assert previews == []
    assert "passes are complete" in warning
    assert "retry" in warning


def test_looks_apply_refuses_overwriting_pass_frame(tmp_path):
    job = tmp_path / "clip_amvfx"
    (job / "source").mkdir(parents=True)
    code, payload = desktop_api.handle("POST", "/api/looks/apply", {
        "image": str(job), "look": "Neutral",
        "out": str(job / "source" / "frame_0000.png")})
    assert code == 400
    assert "pass folder" in payload["error"]


def test_stage_refuses_overwriting_pass_frame(tmp_path):
    job = tmp_path / "clip_amvfx"
    (job / "alpha").mkdir(parents=True)
    code, payload = desktop_api.handle("POST", "/api/stage", {
        "character": str(job), "plate": str(tmp_path / "plate.png"),
        "out": str(job / "alpha" / "frame_0000.png")})
    assert code == 400
    assert "pass folder" in payload["error"]


def test_extensions_sync_and_ffmpeg_refuse_under_update():
    desktop_api.JOBS["u1"] = {"id": "u1", "kind": "update-apply",
                              "status": "running", "stage": "applying",
                              "target": "", "started_at": 0}
    for route in ("/api/extensions/sync", "/api/ffmpeg/install"):
        code, payload = desktop_api.handle("POST", route, {})
        assert code == 400, route
        assert "update" in payload["error"]


@pytest.mark.parametrize("limit", [0, -1, 101, True])
def test_discover_limit_bounded(limit):
    code, payload = desktop_api.handle(
        "GET", "/api/models/discover", {"limit": limit})
    assert code == 400
    assert "limit" in payload["error"]


# ------------------------------------------------------- host extensions

def test_sync_tree_failure_restores_old_copy(tmp_path, monkeypatch):
    src = tmp_path / "src"
    src.mkdir()
    (src / "panel.jsx").write_text("new")
    dst = tmp_path / "host" / "ext"
    dst.mkdir(parents=True)
    (dst / "panel.jsx").write_text("old")
    real_replace = os.replace

    def flaky(a, b):
        if str(a).endswith(".amvfx-new"):
            raise OSError("locked")
        return real_replace(a, b)

    monkeypatch.setattr(host_extensions.os, "replace", flaky)
    report = []
    host_extensions._sync_tree("X", str(src), str(dst), "1.0",
                               lambda m: None, report)
    assert report[0]["status"] == "error"
    assert (dst / "panel.jsx").read_text() == "old"
    assert not os.path.exists(str(dst) + ".amvfx-new")


def test_sync_serialised(monkeypatch):
    active = []
    peak = []

    def slow(app_dir, log=print, version=None):
        active.append(1)
        peak.append(len(active))
        threading.Event().wait(0.05)
        active.pop()
        return []

    monkeypatch.setattr(host_extensions, "_sync_host_extensions", slow)
    threads = [threading.Thread(
        target=host_extensions.sync_host_extensions, args=("/tmp",))
        for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert max(peak) == 1


def test_ae_per_user_fallback_per_install_deduped(tmp_path, monkeypatch):
    app = tmp_path / "app"
    (app / "AE").mkdir(parents=True)
    (app / "AE" / "AMVFX_Panel.jsx").write_text("panel")
    app_dirs = []
    for year in ("2024", "2025"):
        d = tmp_path / f"ae{year}"
        # A directory where the file belongs: copy fails OSError.
        (d / "AMVFX_Panel.jsx").mkdir(parents=True)
        app_dirs.append(str(d))
    user_dir = tmp_path / "user" / "ScriptUI Panels"
    monkeypatch.setattr(host_extensions, "detect_blender_addons_dirs",
                        lambda: [])
    monkeypatch.setattr(host_extensions, "detect_ae_panel_dirs",
                        lambda: app_dirs)
    monkeypatch.setattr(host_extensions, "detect_ae_user_panel_map",
                        lambda dirs=None: {"2024": str(user_dir),
                                           "2025": str(user_dir)})
    monkeypatch.setattr(host_extensions, "detect_cep_dir",
                        lambda: str(tmp_path / "nope" / "cep" / "ext"))
    monkeypatch.setattr(host_extensions, "detect_resolve_scripts_dir",
                        lambda: str(tmp_path / "nope2" / "scripts"))
    monkeypatch.delenv("AMVFX_CEP_DIR", raising=False)
    monkeypatch.delenv("AMVFX_RESOLVE_SCRIPTS_DIR", raising=False)
    report = host_extensions.sync_host_extensions(
        str(app), log=lambda m: None, version="1.0")
    user_rows = [r for r in report
                 if str(user_dir) in r["destination"]]
    # Per-install fallback (John 2026-12-19), deduped to one row
    # per destination; no raw error row survives.
    assert len(user_rows) == 1
    assert user_rows[0]["status"] in ("updated", "current")
    assert not [r for r in report if r["status"] == "error"]


# --------------------------------------------------------------- updater

def _update_zip(tmp_path, version="9.9.9"):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("__MACOSX/._junk", "x")
        z.writestr("AMVFX-main/VERSION", version + "\n")
        z.writestr("AMVFX-main/amvfx/__init__.py", "")
        for core in ("app.py", "launch_amvfx.py", "requirements.txt",
                     "desktop/main.js", "installer/install.py"):
            z.writestr("AMVFX-main/" + core, "# core\n")
    path = tmp_path / "update.zip"
    path.write_bytes(buf.getvalue())
    return str(path)


def test_apply_update_macosx_root_and_sync_failure_reported(
        tmp_path, monkeypatch):
    app = tmp_path / "app"
    app.mkdir()
    (app / "VERSION").write_text("0.1.0\n")
    from amvfx import host_extensions as he

    def boom(*a, **k):
        raise RuntimeError("host folder locked")

    monkeypatch.setattr(he, "sync_host_extensions", boom)
    result = {}
    new = updater.apply_update(str(app), source=_update_zip(tmp_path),
                               log=lambda m: None, result=result)
    assert new == "9.9.9"
    assert (app / "VERSION").read_text().strip() == "9.9.9"
    rows = result["extension_sync"]
    assert rows[0]["status"] == "error"
    assert "after the app updated" in rows[0]["detail"]


def test_apply_update_stale_backup_refuses_before_touching(
        tmp_path, monkeypatch):
    app = tmp_path / "app"
    app.mkdir()
    (app / "VERSION").write_text("0.1.0\n")
    backup = app / ".amvfx-update-backup"
    backup.mkdir()
    (backup / "VERSION").write_text("stale")
    real_rmtree = updater.shutil.rmtree

    def keep_backup(path, ignore_errors=False):
        if str(path).endswith(".amvfx-update-backup"):
            return
        return real_rmtree(path, ignore_errors=ignore_errors)

    monkeypatch.setattr(updater.shutil, "rmtree", keep_backup)
    with pytest.raises(RuntimeError, match="delete that folder"):
        updater.apply_update(str(app), source=_update_zip(tmp_path),
                             log=lambda m: None)
    assert (app / "VERSION").read_text().strip() == "0.1.0"


# ------------------------------------------------------------- installer

def test_installer_version_tuple():
    inst = _installer()
    assert inst._ver_tuple("0.94.0-rc1") == (0, 94, 0)
    assert inst._ver_tuple("1.2.3+build5") == (1, 2, 3)
    assert inst._ver_tuple("1.².3") == (1, 0, 3)
    assert inst._ver_tuple("9" * 5000 + ".0")  # no int-limit crash


def test_install_app_refuses_payload_as_target(tmp_path, monkeypatch):
    inst = _installer()
    monkeypatch.setattr(inst, "PAYLOAD", str(tmp_path))
    with pytest.raises(SystemExit, match="payload folder itself"):
        inst.install_app(str(tmp_path), dry=False)


def test_install_app_removes_dropped_item_and_type_mismatch(
        tmp_path, monkeypatch):
    inst = _installer()
    payload = tmp_path / "payload"
    payload.mkdir()
    # Complete core payload + strong install marker (v0.218.0:
    # a lone app.py no longer counts as an AMVFX install, and a
    # payload missing core items refuses before touching target).
    (payload / "VERSION").write_text("1.0\n")
    (payload / "app.py").write_text("# new\n")
    (payload / "launch_amvfx.py").write_text("# new\n")
    (payload / "requirements.txt").write_text("\n")
    (payload / "amvfx").mkdir()
    (payload / "amvfx" / "__init__.py").write_text("")
    (payload / "installer").mkdir()
    (payload / "desktop").mkdir()
    target = tmp_path / "target"
    (target / "docs").mkdir(parents=True)
    (target / "app.py").write_text("# existing install\n")
    (target / "VERSION").write_text("0.9\n")
    (target / "amvfx").mkdir()
    (target / "amvfx" / "__init__.py").write_text("")
    (target / "docs" / "old.md").write_text("stale")
    (target / "desktop").write_text("a file where a dir belongs")
    monkeypatch.setattr(inst, "PAYLOAD", str(payload))
    inst.install_app(str(target), dry=False)
    assert not (target / "docs").exists()
    assert (target / "desktop").is_dir()


def test_do_install_without_auto_update_keeps_saved_preference(
        tmp_path, monkeypatch):
    inst = _installer()
    home = tmp_path / "home"
    (home / ".amvfx").mkdir(parents=True)
    settings = home / ".amvfx" / "settings.json"
    settings.write_text('{"auto_update": false}')
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr(inst.os.path, "expanduser",
                        lambda p: str(home) if p == "~" else p)
    for name in ("install_app", "install_venv", "install_models",
                 "install_blender_addon", "install_ae_panel",
                 "install_cep", "install_davinci", "install_shortcut"):
        monkeypatch.setattr(inst, name, lambda *a, **k: None)
    monkeypatch.setattr(inst, "_venv_python",
                        lambda *a, **k: str(tmp_path / "no-python"))
    state = dict(inst.DEFAULTS)
    state.update(target=str(tmp_path / "target"), skip_venv=True,
                 models=False, blender=False, ae_panel=False,
                 cep=False, davinci=False, shortcut=False)
    assert "auto_update" not in state
    inst.do_install(state, dry=False)
    assert '"auto_update": false' in settings.read_text()


def test_installer_skips_absent_cep_and_resolve(tmp_path, monkeypatch):
    inst = _installer()
    monkeypatch.delenv("AMVFX_CEP_DIR", raising=False)
    monkeypatch.delenv("AMVFX_RESOLVE_SCRIPTS_DIR", raising=False)
    cep_base = tmp_path / "no-adobe" / "CEP" / "extensions"
    monkeypatch.setattr(inst, "detect_cep_dir", lambda: str(cep_base))
    inst.install_cep(str(tmp_path), dry=False)
    assert not (tmp_path / "no-adobe").exists()
    resolve_dir = tmp_path / "no-resolve" / "Scripts" / "Utility"
    monkeypatch.setattr(inst, "detect_resolve_scripts_dir",
                        lambda: str(resolve_dir))
    inst.install_davinci(str(tmp_path), dry=False)
    assert not (tmp_path / "no-resolve").exists()


# ------------------------------------------------- shell / renderer pins

def test_main_single_flight_and_stale_settings():
    js = _src("desktop/main.js")
    assert "if (apiStarting) return apiStarting;" in js
    assert "AMVFX engine is not running" in js
    assert "fresh.auto_update" in js  # re-read before countdown
    assert "focusWindow(installerWindow)" in js  # restore+focus
    assert "updateScheduleSeq++" in js


def test_renderer_progress_and_honesty_pins():
    js = _src("desktop/renderer/app.js")
    assert "shownPercent = Math.max(shownPercent" in js
    assert 'bar.setAttribute("aria-valuenow"' in js
    assert "staleCancel.onclick = null" in js
    assert "el._thumbSeq" in js
    assert "syncBad" in js
    assert "Number.isFinite(Number(seconds))" in js
    # Stage/Looks busy flags survive invalidation until settle.
    assert "Do NOT clear stageBusy" in js
    assert "Busy flags stay set" in js
    html = _src("desktop/renderer/index.html")
    # generate/relight/models/updates + FFmpeg install (v0.239.0)
    assert html.count('role="progressbar"') == 7  # + cc-progress, + batch queue overall (v0.278.0)


def test_installer_html_init_and_sync_honesty_pins():
    html = _src("desktop/renderer/installer.html")
    assert "installerReady" in html
    assert "host extensions were not synced" in html
    assert "left as installed" in html
    assert "some host extensions could not" in html


def test_ae_panel_pins():
    cep = _src("AE/cep-extension/client/main.js")
    assert "LOCALAPPDATA" in cep
    assert "previewChild.kill()" in cep
    assert "var jobDir = state.jobDir;" in cep  # render snapshot
    assert 'state.lights.some' in cep  # unique light names
    panel = _src("AE/AMVFX_Panel.jsx")
    assert '$.getenv("LOCALAPPDATA")' in panel
    assert "priorStamp" in panel  # stale manifest cannot certify
    assert "Choose at least one pass" in panel
    assert "srcPath.onChange" in panel
