"""Afternoon bundle v0.292.0: live auto-update toggle, player
seek re-anchor, timeline-render progress truth, installer stage.

- Auto-update toggle only saved settings: enabling after booting
  with it off scheduled nothing until relaunch; disabling left an
  armed countdown to apply the declined update; a deferral's
  "waiting" note was overwritten by the generic countdown.
- Waveform / timeline-ruler / CC-sync seeks called showFrame
  without re-anchoring deadline playback, so the next tick
  snapped the playhead back to the pre-seek due frame.
- Timeline render hand-polled its bar: stale done/error class
  and live Cancel from the previous job, unclamped percent,
  errored jobs reported as poll failures, one transient poll
  failure abandoned a running render, bar never hid.
- Installer bar never showed the engine's real stage.
"""
import os

ROOT = os.path.join(os.path.dirname(__file__), "..")


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


APP = read("desktop", "renderer", "app.js")
MAIN = read("desktop", "main.js")
PRELOAD = read("desktop", "preload.js")
INSTALLER = read("desktop", "renderer", "installer.html")


def test_auto_update_toggle_is_live():
    assert 'ipcMain.handle("reschedule-auto-update"' in MAIN
    assert "scheduleAutoUpdate();" in MAIN.split(
        '"reschedule-auto-update"')[1][:300]
    assert "rescheduleAutoUpdate" in PRELOAD
    assert "window.amvfx.rescheduleAutoUpdate()" in APP
    # disabling cancels an armed countdown
    assert "the pending countdown was cancelled" in APP
    # deferral waiting note survives the following ticks
    assert "waitingFor = defer;" in APP
    assert "update waiting — a ${waitingFor}" in APP


def test_external_seeks_reanchor_playback():
    assert "seekFrame(i) {" in APP
    body = APP.split("seekFrame(i) {")[1][:300]
    assert "this.showFrame(i)" in body
    assert "if (this.playing && this.mode === \"sequence\")" \
        " this.playSeq();" in body
    assert "this.seekFrame(Math.round(frac *" in APP  # waveform
    assert "relPlayer.seekFrame(target);" in APP  # timeline ruler
    assert "relPlayer.seekFrame(frame);" in APP  # CC frame sync


def test_timeline_render_progress_truth():
    seg = APP.split("async function renderTimelineJob()")[1]
    seg = seg.split("// Send to After Effects")[0]
    assert 'bar.classList.remove("done", "error");' in seg
    assert "staleCancel.onclick = null;" in seg
    assert "pollFails >= 20" in seg
    assert "poll.error && !poll.status" in seg
    assert "Math.min(100, Math.max(0, Math.round(n)))" in seg
    assert 'bar.classList.add("done");' in seg
    assert "bar.hidden = true;" in seg


def test_installer_shows_real_stage():
    assert "progress(shown, job.stage || undefined);" in INSTALLER


def test_version_bumped_everywhere():
    assert read("VERSION").strip() == "0.292.0"
    assert '__version__ = "0.292.0"' in read("amvfx", "__init__.py")
    assert '"version": "0.292.0"' in read(
        "desktop", "package.json")
    assert "## v0.292.0" in read("CHANGELOG.md")
