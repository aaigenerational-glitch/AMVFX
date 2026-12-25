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


