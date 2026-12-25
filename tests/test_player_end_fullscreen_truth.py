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


