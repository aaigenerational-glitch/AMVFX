"""Installer / update / player truth (v0.181.0).

The installer GUI's three checkboxes were never read: unchecking
"Update host extensions" or "Auto-update" changed nothing, the
models tick promised a choice the updater never offered, a failed
update check reported "Already on the latest version (vundefined)",
and neither button had a busy guard. Desktop Apply likewise had no
busy guard (the auto-update countdown could re-click it mid-update),
overlapping update checks raced, a 0s countdown setting became 60s
in the Electron shell, and the shell posted a stale whole-settings
copy back after a check. The sequence player could not replay from
the last frame, scrubbing fought playback sync for the seek thumb,
and an empty sequence load left the previous clip's time/seek up.

Run: python tests/test_installer_update_player_truth.py
"""
import os
import sys
import tempfile
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from amvfx import desktop_api, updater  # noqa: E402


def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


def _fixture(tmp):
    app = os.path.join(tmp, "AMVFX")
    _write(os.path.join(app, "VERSION"), "0.2.0\n")
    _write(os.path.join(app, "app.py"), "# old app\n")
    _write(os.path.join(app, "AE", "panel.jsx"), "// old AE\n")
    _write(os.path.join(app, "blender", "addon.py"), "# old blender\n")
    _write(os.path.join(app, ".venv", "keep.txt"), "precious\n")
    src = os.path.join(tmp, "src", "AMVFX-main")
    _write(os.path.join(src, "VERSION"), "9.9.9\n")
    _write(os.path.join(src, "app.py"), "# new app\n")
    _write(os.path.join(src, "amvfx", "newtool.py"), "# new\n")
    _write(os.path.join(src, "AE", "panel.jsx"), "// new AE\n")
    _write(os.path.join(src, "blender", "addon.py"), "# new blender\n")
    _write(os.path.join(src, "amvfx", "__init__.py"), "")
    for core in ("launch_amvfx.py", "requirements.txt",
                 "desktop/main.js", "installer/install.py"):
        _write(os.path.join(src, core), "# core\n")
    zpath = os.path.join(tmp, "update.zip")
    with zipfile.ZipFile(zpath, "w") as z:
        for root, _dirs, files in os.walk(os.path.join(tmp, "src")):
            for fn in files:
                full = os.path.join(root, fn)
                z.write(full, os.path.relpath(
                    full, os.path.join(tmp, "src")))
    return app, zpath


def test_skip_extensions_leaves_host_payload():
    with tempfile.TemporaryDirectory() as tmp:
        app, zpath = _fixture(tmp)
        logs = []
        new = updater.apply_update(app, source=zpath, log=logs.append,
                                   skip_extensions=True)
        assert new == "9.9.9", new
        with open(os.path.join(app, "app.py")) as f:
            assert "new app" in f.read(), "app payload still updates"
        with open(os.path.join(app, "AE", "panel.jsx")) as f:
            assert "old AE" in f.read(), "AE payload left as installed"
        with open(os.path.join(app, "blender", "addon.py")) as f:
            assert "old blender" in f.read()
        with open(os.path.join(app, ".venv", "keep.txt")) as f:
            assert "precious" in f.read()
        assert any("Skipping host extension" in m for m in logs), logs
        assert not os.path.exists(
            os.path.join(app, ".amvfx-update-backup"))
    print("PASS test_skip_extensions_leaves_host_payload")


def test_default_update_still_replaces_extensions():
    with tempfile.TemporaryDirectory() as tmp:
        app, zpath = _fixture(tmp)
        updater.apply_update(app, source=zpath, log=lambda m: None)
        with open(os.path.join(app, "AE", "panel.jsx")) as f:
            assert "new AE" in f.read()
    print("PASS test_default_update_still_replaces_extensions")


def test_api_update_apply_passes_extension_choice():
    calls = []
    real_check, real_apply = (updater.check_for_update,
                              updater.apply_update)
    updater.check_for_update = lambda app_dir: {
        "update_available": True, "latest": "9.9.9",
        "current": "0.2.0", "model_changes": []}
    updater.apply_update = lambda app_dir, log=None, \
        skip_extensions=False, result=None: (
            calls.append(skip_extensions) or "9.9.9")
    try:
        r = desktop_api._run_job(
            "update-apply", {"update_extensions": False},
            lambda m, p: None)
        assert r["updated"] and r["extensions_updated"] is False, r
        r = desktop_api._run_job("update-apply", {}, lambda m, p: None)
        assert r["extensions_updated"] is True, r
        # Only an explicit False opts out; junk values keep the
        # safe default of updating extensions with the app.
        r = desktop_api._run_job(
            "update-apply", {"update_extensions": "no"},
            lambda m, p: None)
        assert r["extensions_updated"] is True, r
    finally:
        updater.check_for_update, updater.apply_update = (
            real_check, real_apply)
    assert calls == [True, False, False], calls
    print("PASS test_api_update_apply_passes_extension_choice")


def _read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


def test_installer_reads_its_checkboxes():
    html = _read("desktop/renderer/installer.html")
    assert '$("opt-extensions").checked' in html
    assert '$("opt-auto").checked' in html
    # v0.239.0: apply is a polled job; the checkbox choice rides
    # the job body instead of the old synchronous route.
    assert "update_extensions: updateExtensions" in html
    assert 'kind: "update-apply"' in html
    assert "{ auto_update: autoUpdate }" in html
    # Saved preference shown on load, not a hardcoded tick.
    assert '$("opt-auto").checked = !!s.settings.auto_update' in html
    # Models are always preserved - no fake choice.
    assert 'id="opt-models" checked disabled' in html
    # Failed check is an error, never "already on the latest".
    assert html.count("info.error") >= 2
    assert "nothing was installed or changed" in html
    # Busy guard on both actions.
    assert "installerBusy" in html and "setInstallerBusy(true)" in html
    print("PASS test_installer_reads_its_checkboxes")


def test_desktop_update_and_player_guards():
    app = _read("desktop/renderer/app.js")
    assert "updateCheckSeq" in app
    assert "if (updateApplying) return;" in app
    # Manual apply cancels a pending auto-update countdown.
    apply_at = app.index('$("update-apply").addEventListener')
    assert "clearInterval(countdownTimer)" in app[apply_at:apply_at + 600]
    # Player: replay from last frame, scrub guard, empty sequence.
    assert "this.frame >= this.frames.length - 1" in app
    assert "this.scrubbing" in app
    assert "if (!frames || !frames.length) { this.clear(); return; }" in app
    main = _read("desktop/main.js")
    # 0s countdown honoured; settings patched, not stale-copied.
    assert "update_countdown_seconds || 60" not in main
    assert "{ last_update_check:" in main
    print("PASS test_desktop_update_and_player_guards")


if __name__ == "__main__":
    test_skip_extensions_leaves_host_payload()
    test_default_update_still_replaces_extensions()
    test_api_update_apply_passes_extension_choice()
    test_installer_reads_its_checkboxes()
    test_desktop_update_and_player_guards()
    print("all installer/update/player truth tests passed")
