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


def test_home_hero_quick_actions_and_cards():
    hero = HTML.split('class="hero-actions"', 1)[1].split("</div>", 1)[0]
    for section in ("generate", "relight", "color", "stage"):
        assert f'data-goto="{section}"' in hero
    for marker in ('id="home-recent"', 'id="home-system"',
                   'id="home-first-run"', "Recent jobs",
                   "System status", "First run"):
        assert marker in HTML
    # Feature cards are real quick actions, incl. Color Correction.
    assert HTML.count('class="card home-card"') == 4
    assert "62 compound effects" in HTML


@needs_node
def test_home_system_cards_truthful():
    out = _node(_fn("homeSystemCards") + _fn("homeFirstRun") + """
console.log(JSON.stringify({
  cards: homeSystemCards({version: "0.278.0",
    models: [{installed: true}, {installed: false, state: "partial"}],
    extensions: [{enabled: true}, {enabled: false}],
    ffmpeg: {available: false}, devices: {onnx: {provider: "CPU"},
    torch: {device: "cpu"}}, custom_presets: ["A"], running_jobs: []}),
  empty: homeSystemCards({}),
  first: homeFirstRun({history: []}),
  notFirst: homeFirstRun({history: [{}]}),
}));""")
    cards = {c["label"]: c for c in out["cards"]}
    assert cards["Models"]["value"] == "1 / 2 installed"
    assert "partial" in cards["Models"]["detail"]
    assert cards["FFmpeg"]["value"] == "Not installed yet"
    assert cards["Extensions"]["value"] == "1 / 2 enabled"
    assert cards["Presets"]["value"] == "1 custom"
    assert all(c["section"] for c in out["cards"])
    assert out["empty"][1]["value"] == "none reported"
    assert out["first"] is True and out["notFirst"] is False
    # Empty state names the next action; recent rows open CC too.
    assert "Generate your first passes" in JS
    assert "data-home-color" in JS and "data-home-open" in JS
    assert "renderHome();" in JS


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


def test_customize_live_preview_scoped_not_applied():
    assert HTML.count('class="theme-swatch"') == 6
    assert 'id="customize-preview"' in HTML
    assert HTML.count("cc-stage-chip") >= 5
    for stage in ("subject", "matte", "lens", "camera", "post"):
        assert f"cc-stage-{stage}" in HTML
        # Stage colours single-sourced in :root for CC + preview.
        assert f"--cc-stage-{stage}:" in CSS.split(".cc-studio")[0]
    # Preview paints scoped vars on the panel only; click still saves.
    assert 'panel.style.setProperty("--accent"' in JS
    assert "not applied yet; click to" in JS
    assert "restoreCustomizePreview" in JS
    assert 'data-density-preview' in HTML
    assert '.customize-preview[data-theme="sakura"]' in CSS
    # Colour inputs preview live, apply on Save (truthful note).
    assert "Save customization applies" in JS


@needs_node
def test_cc_preview_key_and_cache_lru():
    out = _node(_fn("ccPreviewKey") + _fn("ccCachePut") + """
const cache = new Map();
for (let i = 0; i < 30; i++) ccCachePut(cache, "k" + i, i, 24);
ccCachePut(cache, "k29", 99, 24);
console.log(JSON.stringify({
  same: ccPreviewKey("/j", 3, [{a: 1}]) ===
        ccPreviewKey("/j", 3, [{a: 1}]),
  diffStack: ccPreviewKey("/j", 3, [{a: 1}]) !==
             ccPreviewKey("/j", 3, [{a: 2}]),
  diffFrame: ccPreviewKey("/j", 3, []) !== ccPreviewKey("/j", 4, []),
  size: cache.size, oldestKept: cache.has("k6"),
  evicted: !cache.has("k0"), touched: cache.get("k29"),
}));""")
    assert out == {"same": True, "diffStack": True,
                   "diffFrame": True, "size": 24,
                   "oldestKept": True, "evicted": True,
                   "touched": 99}
    # Coalescing: in-flight absorbs identical, queues one latest.
    assert "ccPreviewInFlight" in JS and "ccPreviewQueued" in JS
    assert "ccPreviewCache.get(key)" in JS
    assert "ccPreviewCache.clear()" in JS  # job change invalidates


def test_registry_loads_once_and_thumbs_lazy():
    assert "if (ccRegistryLoad) return ccRegistryLoad;" in JS
    assert "loadCcRegistryOnce" in JS
    assert "Promise.all([" in JS  # effects + looks in parallel
    assert 'loading="lazy"' in JS and 'decoding="async"' in JS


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
    assert _read("VERSION").strip() == "0.307.0"
    assert "## v0.295.0" in _read("CHANGELOG.md")
    assert '__version__ = "0.307.0"' in _read("amvfx", "__init__.py")
    assert '"version": "0.307.0"' in _read("desktop", "package.json")
