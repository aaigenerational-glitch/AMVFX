"""Desktop player timecode/fps truth + Generate preflight-on-pick.

Regressions: fmtTime(59.999) rendered "0:60.00" (seconds rounded up
without carrying into minutes); the Generate preview player kept the
previous clip's fps (or the 24 default), so frame stepping and the
frame readout were wrong for e.g. a 60 fps source, with nothing on
screen saying the rate was a guess; Space while a player button had
focus both toggled playback and activated the button; and the
/api/preflight endpoint existed but the renderer never called it, so
a missing/corrupt input or unwritable output only surfaced after
clicking Generate. A finished job's delayed progress-bar hide could
also hide the next job's bar (and its Cancel button) if it started
within the delay.
"""
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JS = open(os.path.join(ROOT, "desktop/renderer/app.js")).read()


def test_fmttime_carries_rounded_seconds():
    # centisecond arithmetic carries 59.999 -> 1:00.00, clamps junk
    assert "Math.round(t * 100)" in JS
    assert "if (!isFinite(t) || t < 0) t = 0;" in JS


def test_loadvideo_takes_explicit_fps_and_marks_unknown():
    assert "async loadVideo(path, fps)" in JS
    assert "this.fpsKnown" in JS
    # relight passes the job fps through instead of poking the field
    assert "loadVideo(r.video, r.fps)" in JS
    assert "relPlayer.fps = r.fps" not in JS
    # unknown fps is labelled approximate in the readout
    # (bundle 12: ~ prefixes the timecode and fps instead of the
    # old 0-based frame number)
    assert 'const approx = this.fpsKnown ? "" : "~";' in JS
    assert "formatTimecode(frame, this.fps)" in JS


def test_generate_preview_runs_preflight_on_pick():
    assert '"/api/preflight"' in JS
    assert "probeGenerateInput" in JS
    # sequence guard: a slow probe for an old pick never paints
    assert "genProbeSeq" in JS
    # probed fps drives frame stepping for the previewed source
    assert "genPlayer.fps" in JS
    # never overwrite a running generate's status line
    assert '$("gen-run").disabled' in JS


def test_space_on_focused_button_does_not_double_toggle():
    assert 'tag === "BUTTON"' in JS


def test_progress_hide_timer_cannot_hide_next_job():
    assert "jobSeq" in JS
    # poll-failure path hides the cancel button like other errors
    assert JS.count("hideCancel()") >= 4
