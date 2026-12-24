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

def test_appended_preset_uids_deduped():
    assert "const seen = new Set();" in JS
    assert "dedupe(layers)" in JS  # recursive (groups, bundle 17)
    assert "duplicate stack uid" in JS  # the failure it prevents


def test_drag_drop_takes_target_place():
    assert "Drop ON a card = take that card's place" in JS
    assert "if (from < to) to -= 1;" not in JS


def test_inspector_syncs_from_card_edits():
    # bypass + blend card handlers re-render the inspector;
    # strength syncs fields in place (no rebuild under pointer)
    assert "Inspector Enabled checkbox must not go stale" in JS
    assert "cc-insp-opacity-num" in JS


def test_focus_preserved_across_rebuilds():
    for fn in ("ccRenderChain", "ccRenderLooks", "ccRenderTools",
               "ccRenderInspector"):
        body = JS[JS.index(f"function {fn}("):]
        body = body[:body.index("\nfunction ", 10)]
        assert "captureFocusKey" in body, fn
        assert "restoreFocusKey" in body, fn
    assert JS.count("data-focus-key") >= 10
    assert "dataset.focusKey" in JS


def test_empty_preset_and_overwrite_guard():
    assert "Chain is empty — add a tool or look before" in JS
    assert "Replace the existing stack preset" in JS


def test_export_button_disabled_while_running():
    assert "exportBtn.disabled = true" in JS
    assert "exportBtn.disabled = false" in JS


def test_bypass_all_truthful_status():
    assert "Every layer is locked — unlock one first." in JS
    assert "Chain is empty — nothing to bypass." in JS


def test_unavailable_tools_focusable_and_explain():
    assert 'btn.setAttribute("aria-disabled", "true")' in JS
    assert "btn.disabled = desc.previewable === false" not in JS
    assert "cc-tool-unavailable" in CSS


def test_locked_replace_and_clear_confirm():
    assert "ccConfirmReplaceLocked" in JS
    assert "locked layer(s)" in JS


def test_compare_before_without_frame_guarded():
    assert "No before frame rendered yet" in JS


def test_slider_click_selects_without_rebuild():
    assert "function ccSelectLayer(uid)" in JS
    assert 'opacity.addEventListener("click"' not in JS


# ---- keyboard --------------------------------------------------------

def test_keyboard_shortcuts_wired():
    for token in ('e.key === "?"', 'e.ctrlKey && e.key === "Tab"',
                  "/^[1-9]$/", 'e.key === "/"',
                  'e.key === "\\\\"', "ccHoldBefore(true)",
                  '"ArrowLeft"', "ccDeleteLayer(layer.uid)",
                  "ccDuplicateLayer(layer.uid)",
                  "ccToggleLayer(layer.uid)",
                  "ccMoveLayer(layer.uid"):
        assert token in JS, token
    # typing guard + player keys untouched
    assert "if (typing || (e.metaKey && !/^[zZyY]$/.test(e.key))) return;" in JS
    assert 'player.toggle()' in JS  # Space still the player's


def test_shortcuts_overlay_markup():
    assert 'id="shortcuts-overlay"' in HTML
    assert 'role="dialog"' in HTML
    assert 'aria-modal="true"' in HTML
    assert 'id="shortcuts-open"' in HTML
    assert 'id="cc-hold-before"' in HTML
    for label in ("Ctrl", "Alt", "Delete", "Hold for Before"):
        assert label in HTML


# ---- accessibility ----------------------------------------------------

def test_nav_and_section_aria():
    assert '<nav id="nav-items" aria-label="Sections">' in HTML
    assert HTML.count('aria-hidden="true">') >= 12
    assert 'aria-current", "page"' in JS
    for label in ("Color Correction", "Generate Passes",
                  "Anime Relight", "Stage"):  # renamed v0.295.0
        assert f'aria-label="{label}"' in HTML


def test_chain_card_aria_labels():
    for token in ('role", "listitem"', "Layer ${idx + 1} of",
                  "Select layer ${idx + 1}",
                  "Enable layer ${esc(layer.name)}",
                  "Move layer ${esc(layer.name)} earlier",
                  "Duplicate layer ${esc(layer.name)}",
                  "Delete layer ${esc(layer.name)}",
                  "Strength of layer ${esc(layer.name)}",
                  "Blend mode of layer ${esc(layer.name)}"):
        assert token in JS, token
    assert 'id="cc-chain" class="cc-chain" role="list"' in HTML


def test_inspector_labels_associated():
    assert "label.htmlFor = controlId" in JS
    assert 'canvas.setAttribute("role", "img")' in JS
    assert "esc(name)} point" not in JS  # no double-escaping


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


def test_text_tokens_contrast_all_themes():
    # text + muted on every theme surface; pill/micro lifted
    # colours; stage chips on the dark card surface.
    for theme, surfaces in THEMES.items():
        for fg in ("#f4f1ff", "#a7a3c7", "#d6d2f2", "#c2bde0"):
            for bg in surfaces:
                assert _ratio(fg, bg) >= 4.5, (theme, fg, bg)
    for chip in ("#ff7eb6", "#ffd166", "#08d9d6", "#7b9ff7",
                 "#b18cff"):
        assert _ratio(chip, "#10101f") >= 4.5, chip
    assert _ratio("#c2bde0", "#3a3a5e") >= 4.5  # tl-kind-pass
    assert ".tl-kind-pass{color:#c2bde0}" in CSS
    assert ".slider-value{color:var(--accent-text" in CSS


@needs_node
def test_accent_text_color_clears_4_5():
    start = JS.index("function _relLuminance")
    end = JS.index("const THEME_ACCENTS")
    script = JS[start:end] + """
const accents = ["#ff2e63","#7b2ff7","#00e5ff","#ff7eb6",
  "#ffd166","#2ee66b","#8a8a8a","#123456","#000000","bogus"];
const panels = ["#1b1b38","#381c40","#101d45","#242424",
  "#3d1e2b","#1a3428"];
function ratio(a,b){const x=_relLuminance(a),y=_relLuminance(b);
  return (Math.max(x,y)+.05)/(Math.min(x,y)+.05);}
console.log(JSON.stringify(accents.map(a=>{
  const t=accentTextColor(a);
  return {a,t,min:Math.min(...panels.map(p=>ratio(t,p)))};
})));"""
    for row in _node(script):
        assert row["min"] >= 4.5, row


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
    assert _read("VERSION").strip() == "0.300.0"
    assert "## v0.295.0" in _read("CHANGELOG.md")
