"""Desktop player load-reset + decode-error truth.

Regressions: loadVideo() never paused the previous clip (only the
button said paused), never reset frame/seek/readout, and removing
src without load() does not unload it — so the old clip kept
playing under the new name until the new metadata arrived, and
live relight rendered the PREVIOUS clip's frame (relPlayer.frame
was stale) over the new clip at frame 0. A clip the browser
cannot decode sat as a silent black player under a
"Previewing/Loaded" status: no error listener existed.
"""
import json
import os
import shutil
import subprocess

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JS = open(os.path.join(ROOT, "desktop/renderer/app.js")).read()


def _helpers_js():
    start = JS.index("function mediaErrorMessage")
    end = JS.index("class Player")
    return JS[start:end]


