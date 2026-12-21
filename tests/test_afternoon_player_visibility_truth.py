"""Desktop preview players pause when nobody is watching them.

Regression: goto() paused the hero video off Home, but not the
Generate/Relight preview players. Leaving Relight while it played
kept stepping frames and firing a live-relight engine render per
frame indefinitely (Loop on by default), competing with the work
the user switched to; a Generate video kept its audio playing in a
section where Space no longer targets it. A hidden/minimised
window did the same (Page Visibility: document.hidden). Players
now pause on section leave and on window hide, keep their place,
and say so in the section status; no auto-resume.
"""
import json
import os
import shutil
import subprocess

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JS = open(os.path.join(ROOT, "desktop/renderer/app.js")).read()


def _pause_js():
    start = JS.index("let sectionPlayers")
    end = JS.index("function goto(section)")
    return JS[start:end]


@pytest.mark.skipif(not shutil.which("node"), reason="node not available")
def test_pause_offscreen_players_behaviour():
    script = """
const statuses = { "gen-status": { textContent: "" },
                   "rel-status": { textContent: "old" } };
const $ = (id) => statuses[id] || null;
""" + _pause_js() + """
function fakePlayer(pre, playing) {
  return { pre, playing, pauses: 0,
           pause() { this.pauses++; this.playing = false; } };
}
const out = {};
// Registry not filled yet (startup goto): must be a no-op.
pauseOffscreenPlayers("home", "x");
out.startupNoop = true;
const gen = fakePlayer("gen", true), rel = fakePlayer("rel", true);
sectionPlayers = { generate: gen, relight: rel };
// Leaving to Home pauses both playing players and notes why.
pauseOffscreenPlayers("home", "you left this section");
out.bothPaused = [gen.pauses, rel.pauses];
out.genNote = statuses["gen-status"].textContent;
// Staying in the player's own section never pauses it; the other
// (already paused) player is untouched and its note not rewritten.
gen.playing = true;
statuses["rel-status"].textContent = "keep me";
pauseOffscreenPlayers("generate", "you left this section");
out.ownSectionKept = gen.playing && gen.pauses === 1;
out.pausedNoteKept = statuses["rel-status"].textContent;
// Window hidden (activeSection null) pauses everything playing.
rel.playing = true;
pauseOffscreenPlayers(null, "the AMVFX window was hidden");
out.hiddenPaused = [gen.pauses, rel.pauses];
out.hiddenNote = statuses["rel-status"].textContent;
console.log(JSON.stringify(out));
"""
    r = subprocess.run(["node", "-e", script], capture_output=True,
                       text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    assert out["startupNoop"] is True
    assert out["bothPaused"] == [1, 1]
    assert "Preview paused (you left this section)" in out["genNote"]
    assert "press Play to resume" in out["genNote"]
    assert out["ownSectionKept"] is True
    assert out["pausedNoteKept"] == "keep me"
    assert out["hiddenPaused"] == [2, 2]
    assert "window was hidden" in out["hiddenNote"]


def test_goto_and_visibility_wiring():
    assert 'pauseOffscreenPlayers(section, "you left this section")' in JS
    assert "sectionPlayers = { generate: genPlayer, relight: relPlayer };" in JS
    handler = JS[JS.index('document.addEventListener("visibilitychange", () => {\n  if (document.hidden)'):]
    handler = handler[:handler.index("});")]
    assert "pauseOffscreenPlayers(null" in handler
    # Pause only: returning to the window/section must not restart
    # audio or live-relight renders unasked.
    assert ".play(" not in handler
    assert "toggle()" not in handler
