"""Desktop Anime Relight render/preview busy + stale-result truth.

Regressions: Render / Save preset / preset previews / preset
thumbnails shared one progress bar with no busy guard, so a second
click hit runJob's "already running" throw and painted it as an
Error over the job still running; neither render nor preset
previews checked the job field on completion, so switching jobs
mid-render painted the old job's result image and preset thumbnails
over the new clip; loading a new job left the previous job's result
and thumbnails on screen; and live-relight failures were swallowed
whole, so a job with missing passes simply never previewed.
"""
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JS = open(os.path.join(ROOT, "desktop/renderer/app.js")).read()


def _fn(name, end):
    return JS.split(name)[1].split(end)[0]


