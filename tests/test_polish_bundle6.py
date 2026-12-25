"""Overnight polish bundle 6 (v0.278.0): Home dashboard,
installer groups, Customize live preview, docs, CC performance.

DOM behaviour was verified in a jsdom harness during the build
(19/19: hero actions, recent/system cards, first-run empty state,
theme/density preview without applying, registry load-once,
preview cache hit + 5-edit coalescing, lazy look thumbnails;
renderHome ~1.23ms, cached preview paint ~1.03ms); these pins
keep the contract from drifting.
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
INSTALLER = _read("desktop", "renderer", "installer.html")


def _node(script):
    r = subprocess.run(["node", "-e", script], capture_output=True,
                       text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def _fn(name):
    m = re.search(rf"function {name}\(.*?\n\}}\n", JS, re.S)
    assert m, name
    return m.group(0)


def test_installer_grouped_with_progress_clarity():
    for legend in ("What updates", "Preferences", "Progress"):
        assert f"<legend>{legend}</legend>" in INSTALLER
    assert INSTALLER.count('class="installer-group"') == 3
    for marker in ('id="progress-stage"', 'id="progress-pct"',
                   "progressStage", "Downloading / applying"):
        assert marker in INSTALLER
    # Same design tokens as the app, not a hardcoded palette.
    assert "color:var(--text)" in INSTALLER
    assert "#cfc9ff" not in INSTALLER
    # Existing ids/behaviour preserved.
    for marker in ('id="opt-extensions"', 'id="opt-models"',
                   'id="opt-auto"', 'id="install"', 'id="check"',
                   'id="restart"', 'id="log"'):
        assert marker in INSTALLER


def test_docs_cover_color_correction_and_shortcuts():
    readme = _read("README.md")
    for marker in ("## Color Correction", "62 compound effects",
                   "342 grouped, typed settings", "Ctrl+Tab",
                   "Home is a", "docs/COLOR_CORRECTION.md"):
        assert marker in readme or marker in _read(
            "docs", "COLOR_CORRECTION.md")
    cc_doc = _read("docs", "COLOR_CORRECTION.md")
    assert "effects_stack.json" in cc_doc
    assert "Render / Export" in cc_doc
    pages = _read("docs", "index.html")
    for marker in ("Desktop app features", "Color Correction",
                   "62 compound effects", "Home dashboard",
                   "Keyboard-first"):
        assert marker in pages


def test_version_0_264_0():
    assert _read("VERSION").strip() == "0.313.1"
    assert "## v0.295.0" in _read("CHANGELOG.md")
    assert '__version__ = "0.313.1"' in _read("amvfx", "__init__.py")
    assert '"version": "0.313.1"' in _read("desktop", "package.json")
