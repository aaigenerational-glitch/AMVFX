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


def test_format_options_grouped_and_contextual():
    fields = re.findall(r'\["(\w+)", "', _table(
        "FORMAT_OPTION_FIELDS"))
    assert len(fields) == 26  # +resize_fit_only (bundle 22)
    groups = _table("FORMAT_OPTION_GROUPS")
    for name in ("Image", "Resize & Crop", "Video Encode",
                 "EXR", "Sequence"):
        assert f'"{name}"' in groups
    grouped = [k for k in re.findall(r'"(\w+)"', groups)
               if k in fields]
    # Every field in exactly one section: no control can vanish
    # or duplicate when the wall becomes groups.
    assert sorted(grouped) == sorted(fields)
    assert len(grouped) == len(set(grouped))
    # Visibility and payload share one relevance source.
    assert "function formatOptionRelevant(prefix)" in JS
    assert JS.count("formatOptionRelevant(prefix)") >= 3
    assert "const relevant = formatOptionRelevant(prefix);" in JS
    assert "function syncFormatOptions(prefix)" in JS
    assert 'syncFormatOptions("gen")' in JS
    assert 'syncFormatOptions("rel")' in JS
    # EXR companion widens the visible set like the payload.
    assert 'relevant.add("exr_depth")' in JS
    # Single build, ids preserved, first section open.
    assert "host.children.length" in JS
    assert 'data-fo-key="${key}"' in JS
    assert "`${prefix}-fo-${key}`" in JS
    assert 'class="fo-group"' in JS
    assert 'id="gen-format-options" class="fo-groups"' in HTML
    assert 'id="rel-format-options" class="fo-groups"' in HTML
    assert "Only the fields the selected format honours" in HTML


def test_look_sliders_grouped_searchable_badged():
    fields = re.findall(r'\["(\w+)"', _table("LOOK_FIELDS"))
    assert len(fields) == 70
    groups = _table("LOOK_GROUPS")
    for name in ("Colour", "Lens & Glow", "Distortion",
                 "Particles", "Atmosphere"):
        assert f'"{name}"' in groups
    grouped = [k for k in re.findall(r'"(\w+)"', groups)
               if k in fields]
    assert sorted(grouped) == sorted(fields)
    assert len(grouped) == len(set(grouped))
    # Ids and the once-bound listener survive grouping.
    assert 'id="look-${f}"' in JS
    assert 'id="look-${f}-v"' in JS
    assert '$("look-" + f).addEventListener("input"' in JS
    assert "function refreshLookBadges()" in JS
    assert "function applyLookSearch()" in JS
    assert 'id="look-search"' in HTML
    assert 'id="look-search-empty"' in HTML
    assert 'class="look-groups" id="look-sliders"' in HTML


def test_stage_tools_grouped_searchable_badged():
    seg = JS.split("const STAGE_TOOLS = [", 1)[1].split(
        "function syncStageToolValue", 1)[0]
    keys = re.findall(r'"key": "(\w+)"', seg)
    assert len(keys) == 45
    groups = _table("STAGE_TOOL_GROUPS")
    for name in ("Placement & Alpha", "Outline, Glow & Shadow",
                 "Reflection & Match", "Atmosphere & Backdrop",
                 "Character Finish"):
        assert f'"{name}"' in groups
    grouped = [k for k in re.findall(r'"(\w+)"', groups)
               if k in keys]
    assert sorted(grouped) == sorted(keys)
    assert len(grouped) == len(set(grouped))
    assert 'id="stage-x-${t.key}"' in JS
    assert "stage-x-${t.key}-value" in JS
    assert "function refreshStageToolBadges()" in JS
    assert "function applyStageToolSearch()" in JS
    assert 'id="stage-tool-search"' in HTML
    assert 'id="stage-tools" class="stage-tool-groups"' in HTML


def test_relight_selective_open_and_tabbar():
    # First group per tab open; the rest start closed (dirty
    # badges flag changes inside closed groups).
    assert "details.open = groupIndex === 0;" in JS
    assert "details.open = true;" not in JS
    # Clearing a tool search restores the saved workspace
    # layout (bundle 13), selective-open by default.
    assert "relToolSearchActive" in JS
    assert "panelOpenSaved(g, i === 0)" in JS
    # Tab bar scrolls sideways in the 340px column, never wraps
    # or clips; timeline height is viewport-responsive and the
    # centre player has floor sizes (1280x720 math in CSS).
    assert ".rel-tool-tabs{flex-wrap:nowrap;overflow-x:auto" in CSS
    assert "white-space:nowrap" in CSS
    assert "clamp(140px,26vh,220px)" in CSS
    assert ".mbl-centre .player{min-height:190px}" in CSS
    assert ".mbl-centre .player-stage{min-height:130px}" in CSS
    assert "@media (max-height:760px)" in CSS


def test_global_polish_tokens_and_groups():
    for token in ("--panel-gap:", "--content-max:",
                  "--control-h:", "--radius-s:", "--font-s:",
                  "margin:0 0 var(--panel-gap)",
                  "max-width:var(--content-max)",
                  "scrollbar-gutter:stable",
                  "::-webkit-scrollbar",
                  "summary:focus-visible",
                  ".slider-head{display:flex",
                  ".ui-group,.fo-group,.look-group",
                  ".group-search{width:100%",
                  "body[data-density=\"compact\"]"):
        assert token in CSS, token
    # Walls become collapsible sections per tab; core actions
    # (Generate run, Save customization) stay outside groups.
    for summary in ("Profile, device &amp; speed",
                    "Trim &amp; size", "Pass tools &amp; FFmpeg",
                    "Online discovery (Hugging Face)",
                    "Diagnostics &amp; cleanup",
                    "Auto-update settings", "Appearance",
                    "Home hero media", "Settings file"):
        assert summary in HTML, summary
    assert HTML.count('class="ui-group"') >= 8
    # Empty states instead of blank regions.
    assert "empty-state" in JS and ".empty-state" in CSS
    assert "No built-in presets" in JS
    assert "No extensions found" in JS


def test_presets_links_color_correction_looks():
    assert 'data-cc-from="presets"' in HTML
    presets = HTML.split('id="section-presets"', 1)[1].split(
        'id="section-models"', 1)[0]
    assert "Color Correction" in presets
    assert "Looks browser" in presets
    assert 'data-goto="color"' in presets


@pytest.mark.skipif(not shutil.which("node"),
                    reason="node not available")
def test_app_js_syntax():
    r = subprocess.run(
        ["node", "--check",
         os.path.join(ROOT, "desktop", "renderer", "app.js")],
        capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
