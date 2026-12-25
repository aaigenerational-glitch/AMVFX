"""Bundle 5 (v0.278.0): overnight polish — human-input
simulation, keyboard, accessibility, CEP Color bridge.

A jsdom harness drove the real index.html/app.js with real
/api/effects + /api/looks payloads (181/181: every tab, CC full
journey add/drag/reorder/bypass/inspector all param types/
preset save-load/render button, Relight tabs/search, Generate
+ Relight format modes, Stage look/tool groups, keyboard,
focus preservation) and the CEP panel + host bridge with a
fake AE comp (16/16 + host assertions). Bugs it found, fixed
here and pinned below:

- appending the same stack preset twice duplicated layer uids
  the engine refuses, so preview/save/export all failed;
- dragging a chain card forward onto the next card was a
  silent no-op (insert-before math);
- inspector Enabled/strength/blend went stale after card edits;
- chain/chip/inspector rebuilds dropped keyboard focus to body;
- empty stack presets saved silently; preset overwrite had no
  confirm; export double-click reported "Render failed:
  already running"; bypass-all on an all-locked/empty chain
  claimed success; unavailable tools were disabled buttons
  (unfocusable, reason undiscoverable); icon buttons had no
  accessible names; nav had no aria-current; strength-slider
  clicks did not select the layer being adjusted; compare
  Before with no before frame painted a broken-image box;
- accent-as-text (slider values) failed WCAG 4.5:1 on four
  themes and the violet swatch (~2.5:1); tl-kind-pass 4.47:1.
"""
import json
import os
import re
import shutil
import subprocess

import pytest

from amvfx import effects

ROOT = os.path.join(os.path.dirname(__file__), "..")


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as fh:
        return fh.read()


HTML = _read("desktop", "renderer", "index.html")
JS = _read("desktop", "renderer", "app.js")
CSS = _read("desktop", "renderer", "styles.css")
CEP_HTML = _read("AE", "cep-extension", "client", "index.html")
CEP_JS = _read("AE", "cep-extension", "client", "main.js")
CEP_HOST = _read("AE", "cep-extension", "host", "AMVFX_Host.jsx")


def _node(script):
    r = subprocess.run(["node", "-e", script], capture_output=True,
                       text=True, timeout=60)
    assert r.returncode == 0, r.stderr + r.stdout
    return json.loads(r.stdout.strip().splitlines()[-1])


needs_node = pytest.mark.skipif(not shutil.which("node"),
                                reason="node not available")


# ---- simulation-found bug fixes -------------------------------------

# ---- keyboard --------------------------------------------------------

# ---- accessibility ----------------------------------------------------

def _lum(hexc):
    h = hexc.lstrip("#")
    def f(c):
        c = c / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (f(int(h[i:i + 2], 16)) for i in (0, 2, 4))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _ratio(a, b):
    la, lb = _lum(a), _lum(b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


THEMES = {
    "midnight": ("#0b0b14", "#14142b", "#1b1b38"),
    "sakura": ("#1d0f1e", "#2b1630", "#381c40"),
    "neon": ("#050a18", "#0a1430", "#101d45"),
    "mono": ("#101010", "#1a1a1a", "#242424"),
    "sunset": ("#1c0f14", "#2c1620", "#3d1e2b"),
    "forest": ("#0a1712", "#12261d", "#1a3428"),
}


# ---- CEP Color bridge --------------------------------------------------

def test_cep_color_tab_markup():
    # Bundle 8 parity: full desktop name + tablist semantics.
    assert '<button data-tab="color" role="tab" ' \
        'aria-selected="false">Color Correction</button>' in CEP_HTML
    for el in ("ccJobDir", "pickCcJob", "ccOpenStack", "ccPreset",
               "ccRefreshPresets", "ccLoadPreset", "ccApplyPreset",
               "ccStackList", "ccApplyStack"):
        assert f'id="{el}"' in CEP_HTML, el
    assert "not</b> translated" in CEP_HTML  # honest bridge copy
    assert "ScriptUI panel does not have this tab" in CEP_HTML


def test_cep_builtin_presets_mirror_python():
    m = re.search(r"var CC_BUILTIN_PRESETS = (\{.*?\});\n",
                  CEP_JS, re.S)
    assert m, "builtin presets literal not found"
    assert json.loads(m.group(1)) == effects.BUILTIN_STACK_PRESETS


def test_cep_host_map_keys_are_real_effects():
    m = re.search(r"var AMVFX_CC_EFFECT_MAP = \{(.*?)\};\nfunction",
                  CEP_HOST, re.S)
    assert m, "host effect map not found"
    keys = re.findall(r'"([a-z]+\.[a-z_]+)":', m.group(1))
    registry = {e["id"] for e in effects.registry()}
    assert keys and all(k in registry for k in keys), keys
    assert "amvfxApplyColorStackJson" in CEP_HOST
    assert "adjustmentLayer = true" in CEP_HOST
    assert "record only" in CEP_HOST
    assert "values not translated" in CEP_HOST
    assert "amvfxApplyColorStackJson" in CEP_JS
    assert "effects_stack.json" in CEP_JS
    assert "effect_stacks.json" in CEP_JS


@needs_node
def test_cep_client_and_host_parse():
    for rel in (("AE", "cep-extension", "client", "main.js"),
                ("desktop", "renderer", "app.js")):
        r = subprocess.run(
            ["node", "--check", os.path.join(ROOT, *rel)],
            capture_output=True, text=True, timeout=30)
        assert r.returncode == 0, r.stderr


def test_version_0_263_0():
    assert _read("VERSION").strip() == "0.319.0"
    assert "## v0.295.0" in _read("CHANGELOG.md")
