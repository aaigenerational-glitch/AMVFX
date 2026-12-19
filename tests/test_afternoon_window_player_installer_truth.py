"""Afternoon bundle truth (v0.211.0): desktop window + player +
installer.

Regressions: (1) every launch reopened the desktop/installer
window at the default size wherever the OS put it — monitor and
layout choices were lost (Electron 33 has no built-in window-state
persistence). (2) Sequence playback counted setInterval ticks, so
each frame's load latency stacked on the interval: 24fps played
slow, 4x far slower than labelled, drifting the longer it ran.
(3) Holding Space/M/L/F auto-repeated keydown and flip-flopped
play/mute/loop/fullscreen, landing on a random state. (4) The
installer bar sat at a milestone percent for a whole download
under the previous run's status line, with no sign of life.

Run: python tests/test_afternoon_window_player_installer_truth.py
"""
import os
import re
import subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAIN = open(os.path.join(ROOT, "desktop/main.js")).read()
JS = open(os.path.join(ROOT, "desktop/renderer/app.js")).read()
INSTALLER = open(os.path.join(
    ROOT, "desktop/renderer/installer.html")).read()


def _node(script):
    r = subprocess.run(["node", "-e", script],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_window_state_sanitizer_under_node():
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
// no/corrupt saved state -> defaults, no position
eq(sanitizeWindowState(null, wa, d),
   {width:1280,height:820,maximized:false}, "null");
eq(sanitizeWindowState({x:"a",y:0,width:1000,height:700}, wa, d),
   {width:1280,height:820,maximized:false}, "corrupt");
// valid saved bounds on second monitor kept exactly
eq(sanitizeWindowState({x:2000,y:50,width:1100,height:700,
                        maximized:true}, wa, d),
   {x:2000,y:50,width:1100,height:700,maximized:true}, "second");
// undersized saved window raised to the minimums
eq(sanitizeWindowState({x:10,y:10,width:400,height:200}, wa, d),
   {x:10,y:10,width:900,height:600,maximized:false}, "min");
// stranded off-screen (monitor unplugged): centred, size kept
eq(sanitizeWindowState({x:5000,y:3000,width:1100,height:700}, wa, d),
   {x:410,y:170,width:1100,height:700,maximized:false}, "stranded");
// barely-grabbable sliver also recentres; half-offscreen stays
eq(sanitizeWindowState({x:1900,y:0,width:1100,height:700}, wa, d).x,
   1900, "half-offscreen kept");
console.log("ok");
""")


def test_window_state_wired_both_windows():
    # normal bounds (not maximized bounds) + maximized flag saved
    assert "win.getNormalBounds()" in MAIN
    assert "maximized: win.isMaximized()" in MAIN
    # preserved-data home, atomic write, never blocks close
    assert '".amvfx",' in MAIN and '"window-state.json"' in MAIN
    assert "fs.renameSync(tmp, WINDOW_STATE_FILE)" in MAIN
    assert 'win.on("close", save)' in MAIN
    # main + installer windows both restore and track
    assert MAIN.count("trackWindowState(") == 3  # def + 2 windows
    assert 'loadWindowState("installer"' in MAIN
    assert "if (state.maximized) mainWindow.maximize();" in MAIN
    assert "if (state.maximized) win.maximize();" in MAIN
    # maximized is not a BrowserWindow constructor option
    assert "...state, minWidth" not in MAIN


def test_sequence_due_frame_under_node():
    m = re.search(r"function sequenceDueFrame.*?\n\}\n", JS, re.S)
    assert m, "sequenceDueFrame not found"
    _node(m.group(0) + """
const cases = [
  // anchor, elapsed, fps, speed, count, loop -> due
  [0, 0, 24, 1, 48, true, 0],
  [0, 1000, 24, 1, 48, true, 24],      // wall clock, not tick count
  [10, 500, 24, 2, 48, true, 34],      // 2x really is 2x
  [0, 1000, 24, 4, 48, true, 0],       // 96 steps wraps twice
  [40, 1000, 24, 1, 48, true, 16],     // loop wrap
  [40, 1000, 24, 1, 48, false, -1],    // ran past the end
  [47, 10, 24, 1, 48, false, 47],      // still on last frame
  [0, 1000, 0, 0, 48, true, 24],       // bad fps/speed fall back
  [0, 1000, 24, 1, 0, true, -1],       // empty sequence
];
for (const [a, e, f, s, n, l, want] of cases) {
  const got = sequenceDueFrame(a, e, f, s, n, l);
  if (got !== want) {
    console.error([a, e, f, s, n, l], "->", got, "want", want);
    process.exit(1);
  }
}
console.log("ok");
""")
    # deadline scheduling replaces the interval counter, and a
    # scrub while playing re-anchors instead of snapping back
    assert "setInterval(() => {\n      let next" not in JS
    assert "sequenceDueFrame(anchorFrame," in JS
    assert "if (this.playing) this.playSeq();" in JS
    assert "clearInterval(this.timer)" not in JS


def test_held_toggle_keys_do_not_flip_flop():
    assert "e.repeat && (e.code === \"Space\"" in JS
    assert "/^[mlf]$/i.test(e.key)" in JS
    # arrows are NOT repeat-guarded: holding one scrubs frames
    assert 'e.key === "ArrowLeft"' in JS
    assert "isContentEditable" in JS


def test_installer_elapsed_ticker():
    m = re.search(r"function fmtElapsed.*?\n\}\n", INSTALLER, re.S)
    assert m, "fmtElapsed not found"
    _node(m.group(0) + """
const cases = [[0,"0s"],[9,"9s"],[59,"59s"],[60,"1m 00s"],
               [754,"12m 34s"],[-5,"0s"],["x","0s"]];
for (const [input, want] of cases) {
  const got = fmtElapsed(input);
  if (got !== want) {
    console.error(input, "->", got, "want", want); process.exit(1);
  }
}
console.log("ok");
""")
    # ticker runs only for real actions (not initial settings load),
    # and un-busying never erases an outcome status
    assert "if (busy && installerReady)" in INSTALLER
    assert 'startsWith("Working…")' in INSTALLER
    assert "clearInterval(busyTimer)" in INSTALLER
    # a successful check now sets the status line too
    assert "to apply it." in INSTALLER
