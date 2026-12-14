"""Desktop player end-of-clip + fullscreen truth.

Regressions: scrubbing the playhead to 100%, pressing End, or
stepping past the last frame seeked a video to exactly `duration`
— past the last frame — which fires `ended`; with Loop checked
(the default) the clip instantly restarted at 0 under the user's
drag, and the frame readout could show one past the end (frame N
of an N-frame clip, 0-based). The fullscreen button / F key only
ever entered fullscreen: pressing it again re-requested fullscreen
on the already-full element and dropped the rejected promise, and
a denied request did nothing with no explanation. The loop-restart
play() promise was likewise unhandled.
"""
import json
import os
import re
import shutil
import subprocess

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JS = open(os.path.join(ROOT, "desktop/renderer/app.js")).read()
HTML = open(os.path.join(ROOT, "desktop/renderer/index.html")).read()


def _helpers_js():
    start = JS.index("function lastFrameTime")
    end = JS.index("class Player")
    return JS[start:end]


@pytest.mark.skipif(not shutil.which("node"), reason="node not available")
def test_end_seek_lands_on_last_frame_not_past_it():
    script = _helpers_js() + """
const out = {
  // 240 frames at 24fps = 10.0s; last frame interval [9.9583, 10)
  seekEnd: videoSeekTime(1, 10, 24),
  seekHalf: videoSeekTime(0.5, 10, 24),
  seekZero: videoSeekTime(0, 10, 24),
  seekJunk: videoSeekTime("x", 10, 24),
  seekNoDur: videoSeekTime(1, NaN, 24),
  lastFrame: lastFrameTime(10, 24),
  // sub-frame clip clamps to 0, never negative
  tiny: lastFrameTime(0.01, 24),
  // frame readout never exceeds the last frame index
  frameAtEnd: videoFrameAt(10, 10, 24),
  framePastEnd: videoFrameAt(99, 10, 24),
  frameMid: videoFrameAt(5.0, 10, 24),
  frameNoDur: videoFrameAt(5.0, NaN, 24),
  // fractional rate: 240 frames at 23.976
  fracSeekEnd: videoSeekTime(1, 240 / 23.976, 23.976),
  fracFrameAtEnd: videoFrameAt(240 / 23.976, 240 / 23.976, 23.976),
};
console.log(JSON.stringify(out));
"""
    r = subprocess.run(["node", "-e", script], capture_output=True,
                       text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    assert out["seekEnd"] < 10
    assert out["seekEnd"] >= 239 / 24  # inside the last frame
    assert out["seekHalf"] == 5.0
    assert out["seekZero"] == 0
    assert out["seekJunk"] == 0
    assert out["seekNoDur"] == 0
    assert out["lastFrame"] == out["seekEnd"]
    assert out["tiny"] == 0
    assert out["frameAtEnd"] == 239
    assert out["framePastEnd"] == 239
    assert out["frameMid"] == 120
    assert out["frameNoDur"] == 120
    assert out["fracFrameAtEnd"] == 239
    assert out["fracSeekEnd"] < 240 / 23.976
    assert out["fracSeekEnd"] >= 239 / 23.976


def test_player_uses_last_frame_helpers_everywhere():
    assert "videoSeekTime(frac, this.video.duration, this.fps)" in JS
    assert "videoFrameAt(v.currentTime, v.duration, this.fps)" in JS
    assert "lastFrameTime(this.video.duration, this.fps)" in JS
    # the old past-the-end seeks are gone
    assert "frac * this.video.duration" not in JS
    assert "Math.min(dur, Math.max(0," not in JS


def test_fullscreen_toggles_and_surfaces_denial():
    assert "document.exitFullscreen()" in JS
    assert "pending.catch(fail)" in JS
    assert "Fullscreen unavailable" in JS
    assert "maximise the AMVFX window instead" in JS
    # button and F key share the one toggle path
    assert JS.count("this.fullscreen()") >= 1
    assert "player.fullscreen()" in JS
    assert "el.requestFullscreen(); }" not in JS
    # pressed state tracks real fullscreen changes (Esc exit too)
    assert '"fullscreenchange"' in JS
    assert 'btn.title = on ? "Exit fullscreen (F)"' in JS


def test_loop_restart_rejection_clears_playing_state():
    assert "restarted.catch(() => this.setPlaying(false))" in JS


def test_player_controls_are_labelled():
    for prefix in ("gen", "rel"):
        assert re.search(rf'id="{prefix}-seek"[^>]*aria-label="Seek"', HTML)
        assert re.search(
            rf'id="{prefix}-speed"[^>]*aria-label="Playback speed"', HTML)
        assert re.search(rf'id="{prefix}-mute"[^>]*aria-pressed="false"',
                         HTML)
        assert re.search(rf'id="{prefix}-full"[^>]*aria-pressed="false"',
                         HTML)
    # mute pressed state/title follow the actual mute state
    assert 'btn.title = this.video.muted ? "Unmute (M)"' in JS
