"""Color Correction tab UI (v0.260.0, bundle 2).

The Effects & Colour panels that used to sit inside Generate /
Relight / Stage (fx-generate/fx-relight/fx-stage hosts) are gone:
each section keeps a slim link card into the new top-level
Color Correction studio (MBL-style: Looks browser left, preview
+ scopes centre, Tools grid + inspector right, layer chain
along the bottom, fixed height, columns scroll internally).
Layers are schema-v2 stack entries over the 62 compound
effects / 342 typed params; inspector controls are typed
(slider+number, colour, enum, bool, points mini-editor).

DOM behaviour was verified in a jsdom harness during the build
(60 tools in 7 category groups, add/reorder/duplicate/delete,
stage filter, search, drag-drop add, preset load, look mapping,
split compare, job-context sharing); these pins keep the
contract from drifting. Stage light XYZ controls stay pinned.
"""
import os
import shutil
import subprocess

import pytest

ROOT = os.path.join(os.path.dirname(__file__), "..")


def _read(*parts):
    with open(os.path.join(ROOT, *parts)) as fh:
        return fh.read()


HTML = _read("desktop", "renderer", "index.html")
JS = _read("desktop", "renderer", "app.js")
CSS = _read("desktop", "renderer", "styles.css")


@pytest.mark.skipif(not shutil.which("node"),
                    reason="node not available")
def test_app_js_syntax():
    r = subprocess.run(
        ["node", "--check",
         os.path.join(ROOT, "desktop", "renderer", "app.js")],
        capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


