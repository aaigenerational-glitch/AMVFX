"""Afternoon bundle truth (v0.207.0): desktop shell + installer +
player + auto-update countdown.

Regressions: (1) the Electron shell had no navigation guard — the
preload bridge (engine API + session token) is injected on every
navigation, and dropping a clip anywhere except the Generate
player stage navigated the window to that file, app gone with the
bridge live on the dropped page; renderer-created windows were
likewise unguarded. (2) File dialogs parented to a hardcoded
mainWindow, not the asking window. (3) In installer mode (or with
the main window closed) the auto-update notification promised
"Auto-updating in Xs" while nobody received the countdown, and a
countdown landing mid-Generate clicked Apply, ate the engine's
job-conflict refusal, and lost the update until the next check
interval. (4) The installer GUI wrote its hardcoded auto-update
tick back over the saved preference when settings failed to load,
and offered no restart after a successful update. (5) A corrupt
sequence frame in the preview player said nothing, and loading a
sequence left the previous video buffered behind it.

Run: python tests/test_afternoon_nav_installer_countdown_truth.py
"""
import os
import re
import subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAIN = open(os.path.join(ROOT, "desktop/main.js")).read()
JS = open(os.path.join(ROOT, "desktop/renderer/app.js")).read()
INSTALLER = open(os.path.join(
    ROOT, "desktop/renderer/installer.html")).read()


def test_navigation_limited_to_renderer_pages():
    assert 'win.webContents.on("will-navigate"' in MAIN
    assert "if (!isRendererPage(url)) e.preventDefault();" in MAIN
    # only the two app pages, resolved as real paths (no prefix
    # tricks like renderer-evil/index.html)
    assert '["index.html", "installer.html"]' in MAIN
    assert "path.dirname(p) === RENDERER_DIR" in MAIN
    assert "fileURLToPath" in MAIN
    # renderer-created windows denied; http(s) goes to the browser
    assert "setWindowOpenHandler" in MAIN
    assert '{ action: "deny" }' in MAIN
    assert "shell.openExternal(url)" in MAIN
    assert "will-attach-webview" in MAIN
    # both windows guarded, not just the main one
    assert MAIN.count("guardWindow(") == 3  # def + main + installer


def test_dialogs_parent_to_asking_window():
    assert "BrowserWindow.fromWebContents(e.sender)" in MAIN
    assert "dialog.showOpenDialog(mainWindow" not in MAIN
    assert "dialog.showSaveDialog(mainWindow" not in MAIN
    # parentless call omits the argument (Electron wants no null)
    assert "dialog.showOpenDialog(options)" in MAIN
    assert "dialog.showSaveDialog(options)" in MAIN


def test_open_path_validates_input():
    assert 'typeof p === "string" && p.trim()' in MAIN
    assert '"no path to open"' in MAIN


def test_countdown_not_promised_without_main_renderer():
    assert "const canCountdown = !!mainWindow && !INSTALLER_MODE &&" in MAIN
    assert "!info.apply_blocked" in MAIN  # v0.290.0 packaged
    assert "Open AMVFX (Updates tab) to install it. " in MAIN
    # the countdown IPC is only sent when someone can receive it
    assert re.search(r"if \(canCountdown\) \{\s*"
                     r"mainWindow\.webContents\.send", MAIN)


def test_installer_never_overwrites_unread_preference():
    assert "let settingsLoaded = false;" in INSTALLER
    assert "settingsLoaded = true;" in INSTALLER
    # tick disabled until read, even after busy toggling
    assert 'if (!settingsLoaded) $("opt-auto").disabled = true;' \
        in INSTALLER
    # the settings POST only happens when the value was read
    assert re.search(r"if \(settingsLoaded\) \{\s*"
                     r"const saved = await api\(\"POST\", "
                     r"\"/api/settings\"", INSTALLER)
    assert "left as saved (it could not be read)" in INSTALLER
    # autoNote must not recurse into itself
    body = re.search(r"function autoNote.*?\n\}", INSTALLER, re.S)
    assert body and body.group(0).count("autoNote(") == 1


def test_installer_offers_restart_after_update():
    assert 'id="restart" hidden>Restart AMVFX now</button>' in INSTALLER
    assert '$("restart").hidden = false;' in INSTALLER
    assert '$("restart").hidden = true;' in INSTALLER  # stale reset
    assert "window.amvfx.relaunch()" in INSTALLER


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print("PASS", name)
