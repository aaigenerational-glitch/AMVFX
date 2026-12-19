"""Afternoon bundle truth (v0.215.0): desktop shell + player +
installer GUI.

Regressions: (1) launching the installer shortcut while AMVFX
was already running just focused the main window -- the
single-instance handler dropped the second instance's
--installer argv, so the installer never opened; on macOS a
relaunch with all windows closed also did nothing. (2) Clicking
the auto-update notification did nothing (no 'click' listener).
(3) A saved window larger than every display combined kept its
resize edges off-screen. (4) Player play/mute state only tracked
its own buttons: an external pause left ⏸ over a stopped clip,
mute in sequence mode silently muted the next video, the play
button exposed no state to assistive tech, and a failed relight
overlay painted a broken-image glyph. (5) The installer's
Restart button stayed live during a follow-up install, so it
could relaunch the app mid-apply.

Run: python tests/test_afternoon_shell_player_installer_truth.py
"""
import os
import re
import subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAIN = open(os.path.join(ROOT, "desktop/main.js")).read()
PRELOAD = open(os.path.join(ROOT, "desktop/preload.js")).read()
JS = open(os.path.join(ROOT, "desktop/renderer/app.js")).read()
INSTALLER = open(os.path.join(
    ROOT, "desktop/renderer/installer.html")).read()


def _node(script):
    r = subprocess.run(["node", "-e", script],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_second_instance_installer_argv_under_node():
    m = re.search(r"function secondInstanceWantsInstaller.*?\n\}\n",
                  MAIN, re.S)
    assert m, "secondInstanceWantsInstaller not found"
    _node(m.group(0) + """
const cases = [
  [["AMVFX", "--installer"], true],
  [["AMVFX"], false],
  [["AMVFX", "--installer=true"], false],  // exact token only
  [["AMVFX", "--original-process-start-time=1", "--installer"], true],
  [null, false], [undefined, false], ["--installer", false],
];
for (const [argv, want] of cases) {
  const got = secondInstanceWantsInstaller(argv);
  if (got !== want) {
    console.error(JSON.stringify(argv), "->", got, "want", want);
    process.exit(1);
  }
}
console.log("ok");
""")
    # wired: installer argv opens/focuses the one installer window,
    # plain relaunch focuses main, no-window relaunch boots again
    assert 'app.on("second-instance", (_e, argv)' in MAIN
    assert "secondInstanceWantsInstaller(argv) && !INSTALLER_MODE" in MAIN
    assert "openInstallerWindow();" in MAIN
    assert 'ipcMain.handle("open-installer", () => openInstallerWindow())' \
        in MAIN
    # boot is single-flight so activate + second-instance cannot
    # each open a window while the engine starts
    assert "if (booting) return;" in MAIN


def test_update_notification_click_lands_on_updates():
    assert 'note.on("click"' in MAIN
    assert 'mainWindow.webContents.send("show-section", "updates")' in MAIN
    assert "focusWindow(mainWindow)" in MAIN
    # bridge + renderer: only known sections navigate
    assert 'ipcRenderer.on("show-section"' in PRELOAD
    assert "window.amvfx.onShowSection" in JS
    assert 'document.getElementById("section-" + section)' in JS


def test_oversized_saved_window_clamped_to_display_union():
    m = re.search(r"function sanitizeWindowState.*?\n\}\n", MAIN, re.S)
    assert m, "sanitizeWindowState not found"
    _node(m.group(0) + """
const wa = [{x:0,y:0,width:1920,height:1040},
            {x:1920,y:0,width:1280,height:720}];
const d = {width:1280,height:820,minWidth:900,minHeight:600};
const eq = (got, want, label) => {
  if (JSON.stringify(got) !== JSON.stringify(want)) {
    console.error(label, JSON.stringify(got), "want",
                  JSON.stringify(want)); process.exit(1); } };
// bigger than both displays combined: clamped to the union box
eq(sanitizeWindowState({x:0,y:0,width:5000,height:3000}, wa, d),
   {x:0,y:0,width:3200,height:1040,maximized:false}, "oversize");
// spanning both monitors is still allowed exactly
eq(sanitizeWindowState({x:100,y:0,width:3000,height:700}, wa, d),
   {x:100,y:0,width:3000,height:700,maximized:false}, "span");
// single display: clamped to that display
eq(sanitizeWindowState({x:0,y:0,width:4000,height:2000},
                       [wa[0]], d),
   {x:0,y:0,width:1920,height:1040,maximized:false}, "single");
console.log("ok");
""")


def test_player_state_comes_from_media_element():
    # external play/pause flips sync the button (video mode only,
    # so sequence playback state is never stomped by the unload)
    assert 'this.video.addEventListener("play"' in JS
    assert 'this.video.addEventListener("pause"' in JS
    assert 'this.video.addEventListener("volumechange"' in JS
    # play button exposes state + next action, not just a glyph
    assert 'btn.setAttribute("aria-pressed", on ? "true" : "false")' in JS
    assert 'btn.setAttribute("aria-label", on ? "Pause" : "Play")' in JS
    # mute outside video mode explains instead of arming a silent
    # next clip; inside video mode it flips + syncs
    assert 'if (this.mode !== "video")' in JS
    assert "Frame sequences have no audio to mute" in JS
    assert "this.video.muted = !this.video.muted;\n    this.syncMute();" \
        in JS
    # failed relight overlay hides + names the fix
    assert 'this.overlay.addEventListener("error"' in JS
    assert "Live relight preview image could not load" in JS


def test_installer_restart_disabled_while_busy():
    assert '"install", "check", "restart",' in INSTALLER
    # progress bar announces percent, not just a raw number
    assert 'setAttribute("aria-valuetext", pct + " percent")' in INSTALLER
