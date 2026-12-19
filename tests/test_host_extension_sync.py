"""App + host extensions always move together (John, 2026-12-11).

The installer folder showed the old Tk installer, and the copies
inside After Effects / Blender / Resolve were written once at
install time: the in-app updater replaced only the payload in the
AMVFX folder, and the installer GUI stopped at "already latest"
without touching host copies. Now: the installer self-updates its
payload, defaults every extension on, and sync_host_extensions
repairs stale host copies after updates, from the installer GUI,
on sidecar startup, and via --sync-extensions.

Run: python tests/test_host_extension_sync.py
"""
import os
import sys
import tempfile
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from amvfx import desktop_api, host_extensions, updater  # noqa: E402


def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


def _app(tmp, version="9.9.9"):
    app = os.path.join(tmp, "AMVFX")
    _write(os.path.join(app, "VERSION"), version + "\n")
    _write(os.path.join(app, "AE", "AMVFX_Panel.jsx"), "// new panel\n")
    _write(os.path.join(app, "AE", "cep-extension", "CSXS",
                        "manifest.xml"), "<new/>\n")
    _write(os.path.join(app, "Blender Export", "amvfx_blender_export",
                        "__init__.py"), "# new blender\n")
    _write(os.path.join(app, "DaVinci", "AMVFX_Resolve.py"),
           "# new resolve\n")
    return app


def _hosts(tmp, stale=True):
    addons = os.path.join(tmp, "blender", "4.2", "scripts", "addons")
    panels = os.path.join(tmp, "ae_panels")
    cep = os.path.join(tmp, "cep_extensions")
    resolve = os.path.join(tmp, "resolve_scripts")
    for d in (addons, panels, cep, resolve):
        os.makedirs(d, exist_ok=True)
    if stale:
        _write(os.path.join(panels, "AMVFX_Panel.jsx"), "// OLD\n")
        _write(os.path.join(cep, "com.amvfx.panel", "CSXS",
                            "manifest.xml"), "<old/>\n")
        _write(os.path.join(tmp, "blender", "4.2", "extensions",
                            "user_default", "amvfx_blender_export",
                            "__init__.py"), "# OLD\n")
        _write(os.path.join(resolve, "AMVFX_Resolve.py"), "# OLD\n")
    env = {"AMVFX_BLENDER_ADDONS_DIRS": addons,
           "AMVFX_AE_PANEL_DIRS": panels,
           "AMVFX_CEP_DIR": cep,
           "AMVFX_RESOLVE_SCRIPTS_DIR": resolve}
    return env, panels, cep, resolve


class _Env:
    def __init__(self, env):
        self.env, self.old = env, {}

    def __enter__(self):
        for k, v in self.env.items():
            self.old[k] = os.environ.get(k)
            os.environ[k] = v

    def __exit__(self, *a):
        for k, v in self.old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def test_sync_replaces_every_stale_host_copy():
    with tempfile.TemporaryDirectory() as tmp:
        app = _app(tmp)
        env, panels, cep, resolve = _hosts(tmp)
        with _Env(env):
            report = host_extensions.sync_host_extensions(
                app, log=lambda m: None)
        assert report and all(r["status"] == "updated"
                              for r in report), report
        assert "new panel" in open(os.path.join(
            panels, "AMVFX_Panel.jsx")).read()
        assert "<new/>" in open(os.path.join(
            cep, "com.amvfx.panel", "CSXS", "manifest.xml")).read()
        assert "new resolve" in open(os.path.join(
            resolve, "AMVFX_Resolve.py")).read()
        blender_dst = os.path.join(
            tmp, "blender", "4.2", "extensions", "user_default",
            "amvfx_blender_export")
        assert "new blender" in open(os.path.join(
            blender_dst, "__init__.py")).read()
        assert open(os.path.join(
            blender_dst, ".amvfx-version")).read().strip() == "9.9.9"
        # Second sync: everything current, nothing rewritten.
        with _Env(env):
            report = host_extensions.sync_host_extensions(
                app, log=lambda m: None)
        assert all(r["status"] == "current" for r in report), report
    print("PASS test_sync_replaces_every_stale_host_copy")


def test_apply_update_syncs_hosts_and_opt_out_skips():
    with tempfile.TemporaryDirectory() as tmp:
        app = _app(tmp, version="0.2.0")
        _write(os.path.join(app, "app.py"), "# old\n")
        env, panels, _cep, _resolve = _hosts(tmp)
        src = os.path.join(tmp, "src", "AMVFX-main")
        for rel in ("VERSION", "app.py", "AE/AMVFX_Panel.jsx",
                    "AE/cep-extension/CSXS/manifest.xml",
                    "Blender Export/amvfx_blender_export/__init__.py",
                    "DaVinci/AMVFX_Resolve.py",
                    "amvfx/__init__.py", "launch_amvfx.py",
                    "requirements.txt", "desktop/main.js",
                    "installer/install.py"):
            _write(os.path.join(src, rel), "new\n")
        _write(os.path.join(src, "VERSION"), "9.9.9\n")
        _write(os.path.join(src, "AE", "AMVFX_Panel.jsx"),
               "// new panel\n")
        zpath = os.path.join(tmp, "u.zip")
        with zipfile.ZipFile(zpath, "w") as z:
            for root, _d, files in os.walk(os.path.join(tmp, "src")):
                for fn in files:
                    full = os.path.join(root, fn)
                    z.write(full, os.path.relpath(
                        full, os.path.join(tmp, "src")))
        with _Env(env):
            result = {}
            updater.apply_update(app, source=zpath,
                                 log=lambda m: None, result=result)
            assert "new panel" in open(os.path.join(
                panels, "AMVFX_Panel.jsx")).read(), \
                "host copy must move with the app update"
            assert result["extension_sync"], result
            # Opt-out: stale host copy left exactly as installed.
            _write(os.path.join(panels, "AMVFX_Panel.jsx"), "// OLD\n")
            updater.apply_update(app, source=zpath,
                                 log=lambda m: None,
                                 skip_extensions=True)
            assert "OLD" in open(os.path.join(
                panels, "AMVFX_Panel.jsx")).read()
    print("PASS test_apply_update_syncs_hosts_and_opt_out_skips")


def test_already_current_still_syncs_via_api():
    with tempfile.TemporaryDirectory() as tmp:
        app = _app(tmp)
        env, panels, _cep, _resolve = _hosts(tmp)
        real_check, real_dir = (updater.check_for_update,
                                desktop_api.APP_DIR)
        updater.check_for_update = lambda app_dir: {
            "update_available": False, "latest": "9.9.9",
            "current": "9.9.9", "model_changes": []}
        desktop_api.APP_DIR = app
        try:
            with _Env(env):
                r = desktop_api._run_job("update-apply", {},
                                         lambda m, p: None)
        finally:
            updater.check_for_update = real_check
            desktop_api.APP_DIR = real_dir
        assert r["updated"] is False and r["extension_sync"], r
        assert "new panel" in open(os.path.join(
            panels, "AMVFX_Panel.jsx")).read()
    print("PASS test_already_current_still_syncs_via_api")


def test_installer_folder_is_current_and_complete():
    with open(os.path.join(ROOT, "installer", "install.py"),
              encoding="utf-8") as f:
        src = f.read()
    # Self-updating payload + modern UI + every extension default on.
    assert "def self_update_payload" in src
    assert "self_update_payload(log_fn=boot_log.append)" in src
    assert "cep=True, davinci=True" in src
    assert "launch_amvfx.py" in src
    assert 'os.path.join(target, "app.py")' not in src.split(
        "Finished. AMVFX")[1][:400]
    html = open(os.path.join(ROOT, "desktop", "renderer",
                             "installer.html"),
                encoding="utf-8").read()
    assert "extension_sync" in html
    assert "Extensions and data left exactly as they are" not in html
    print("PASS test_installer_folder_is_current_and_complete")


if __name__ == "__main__":
    test_sync_replaces_every_stale_host_copy()
    test_apply_update_syncs_hosts_and_opt_out_skips()
    test_already_current_still_syncs_via_api()
    test_installer_folder_is_current_and_complete()
    print("all host extension sync tests passed")
