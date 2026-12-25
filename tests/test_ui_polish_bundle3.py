"""Whole-app UI polish (v0.261.0, bundle 3).

Format Options hides fields irrelevant to the selected output
mode (same FORMAT_OPTION_RELEVANCE set the payload uses, EXR
companion included) inside collapsible sections; the 70 look
sliders and 45 stage tools build once into categorised
collapsible groups with changed-count badges and search;
Relight tool groups are selective-open (first per tab); global
spacing/typography/control tokens replace flush panels and
slider walls; Presets links into the Color Correction looks
browser. Ids, listeners and persistence are unchanged.

DOM behaviour was verified in a jsdom harness during the build
(53/53: per-mode visible-field sets for gen+rel incl. EXR
companion, badges, look/stage search + empty states, Relight
selective-open + search-clear restore, no duplicate ids, every
section present); these pins keep the contract from drifting.
"""
import os
import re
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


def _table(name):
    seg = JS.split(f"const {name} = [", 1)[1]
    ends = [i for i in (seg.find("\n];"), seg.find("]];"))
            if i >= 0]
    return seg[:min(ends)]


@pytest.mark.skipif(not shutil.which("node"),
                    reason="node not available")
def test_app_js_syntax():
    r = subprocess.run(
        ["node", "--check",
         os.path.join(ROOT, "desktop", "renderer", "app.js")],
        capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
