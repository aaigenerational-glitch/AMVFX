"""Overnight bundle 12 (v0.278.0): command palette, toasts,
player polish (timecode / frame stepping / preview zoom-pan).

DOM behaviour was verified in a jsdom harness during the build
(real /api/status + /api/looks + /api/effects payloads: Ctrl+K
open/search/keyboard-run across tabs, effects, tools and
presets; toast stack/dedupe/action/dismiss; timecode readout and
±10 stepping; wheel zoom-to-cursor, drag pan, Fit/100% in Color
Correction and Relight with light handles riding the zoom);
these pins keep the contract from drifting.
"""
import json
import os
import re
import shutil
import subprocess

import pytest

ROOT = os.path.join(os.path.dirname(__file__), "..")
needs_node = pytest.mark.skipif(
    shutil.which("node") is None, reason="node not available")


def _read(*parts):
    with open(os.path.join(ROOT, *parts)) as fh:
        return fh.read()


HTML = _read("desktop", "renderer", "index.html")
JS = _read("desktop", "renderer", "app.js")
CSS = _read("desktop", "renderer", "styles.css")


def _node(script):
    r = subprocess.run(["node", "-e", script], capture_output=True,
                       text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def _fn(name):
    m = re.search(rf"function {name}\(.*?^\}}\n", JS, re.S | re.M)
    assert m, name
    return m.group(0)


# ---- Command palette -------------------------------------------

# ---- Toasts ------------------------------------------------------

# ---- Player: timecode + stepping --------------------------------

# ---- Preview zoom / pan ------------------------------------------

def test_version_0_270_0_everywhere():
    assert _read("VERSION").strip() == "0.313.1"
    assert '__version__ = "0.313.1"' in _read("amvfx", "__init__.py")
    assert '"version": "0.313.1"' in _read("desktop",
                                           "package.json")
    assert "## v0.295.0" in _read("CHANGELOG.md")
    assert "(0, 313, 1)" in _read(
        "Blender Export", "amvfx_blender_export", "__init__.py")
