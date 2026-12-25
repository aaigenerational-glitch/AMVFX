"""Afternoon bundle v0.295.0: live auto-update toggle, player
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


def test_installer_shows_real_stage():
    assert "progress(shown, job.stage || undefined);" in INSTALLER


def test_version_bumped_everywhere():
    assert read("VERSION").strip() == "0.319.0"
    assert '__version__ = "0.319.0"' in read("amvfx", "__init__.py")
    assert '"version": "0.319.0"' in read(
        "desktop", "package.json")
    assert "## v0.295.0" in read("CHANGELOG.md")
