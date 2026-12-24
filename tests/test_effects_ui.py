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


def test_color_correction_tab_between_stage_and_presets():
    # v0.295.0 IA: Relight -> Color Correction -> Timeline ->
    # Stage (Work), then Looks & Presets (Library).
    assert 'data-section="color"' in HTML
    assert "Color Correction</button>" in HTML
    assert HTML.index('data-section="relight"') < \
        HTML.index('data-section="color"') < \
        HTML.index('data-section="timeline"') < \
        HTML.index('data-section="stage"') < \
        HTML.index('data-section="presets"')
    assert '<section id="section-color" class="section cc-section" aria-label="Color Correction">' \
        in HTML


def test_old_effects_panels_replaced_by_link_cards():
    for host in ("fx-generate", "fx-relight", "fx-stage"):
        assert f'id="{host}"' not in HTML
        assert f'"{host}"' not in JS
    assert "Effects &amp; Colour" not in HTML
    assert "buildFxPanel" not in JS
    assert "loadFxRegistry" not in JS
    # One slim link card per old host section, sharing job
    # context; Presets gained the same card in v0.262.0 (its
    # looks shelf points at the CC looks browser). Home gained
    # three more in v0.264.0 (hero action, first-run step,
    # feature card) -- still no old panel anywhere.
    # v0.295.0 Timeline sources rail adds an eighth doorway.
    assert HTML.count('data-goto="color"') == 8
    assert HTML.count("Open Color Correction") == 4
    for ctx in ("generate", "relight", "stage", "presets"):
        assert f'data-cc-from="{ctx}"' in HTML
    assert "ccSyncFromRelight" in JS
    assert '$("rel-job").value' in JS


def test_studio_layout_regions():
    for eid in ("cc-job", "cc-frame", "cc-look-search",
                "cc-look-cats", "cc-look-list", "cc-look-thumbs",
                "cc-compare", "cc-split", "cc-after", "cc-before",
                "cc-scopes", "cc-scope-mode", "cc-scope-source",
                "cc-tool-search", "cc-tool-grid", "cc-inspector",
                "cc-stage-filter", "cc-chain", "cc-status",
                "cc-load-stack", "cc-save-stack",
                "cc-preset-save", "cc-preset-delete",
                "cc-bypass-all", "cc-clear"):
        assert f'id="{eid}"' in HTML, eid
    # Fixed-height studio, no page scroll, internal column scroll.
    assert "#section-color.active{display:flex" in CSS
    assert "height:100%;min-height:0" in CSS
    assert "#content:has(> #section-color.active){overflow:hidden}" \
        in CSS
    assert "grid-template-columns:250px minmax(0,1fr) 350px" in CSS
    for token in (".cc-look-list{flex:1;min-height:0;overflow-y:auto",
                  ".cc-tool-grid{flex:1;min-height:0;overflow-y:auto",
                  ".cc-inspector{flex:1;min-height:0;overflow-y:auto",
                  ".cc-chain{display:flex", "overflow-x:auto",
                  "@media (max-width:1100px)",
                  "#nav-items{overflow-y:auto"):
        assert token in CSS, token
    # Design tokens + themes/forced-colors/reduced-motion honoured.
    for token in ("--cc-gap:", "--cc-radius:", "--cc-font:",
                  "--cc-stage-subject:", ".cc-col-head",
                  "@media (forced-colors: active)",
                  ".cc-layer.selected{outline:2px solid Highlight",
                  "prefers-reduced-motion"):
        assert token in CSS, token
    # No settings attrs hijacked by new controls.
    color_section = HTML.split('id="section-color"')[1] \
        .split('id="section-presets"')[0]
    for attr in ("data-theme", "data-nav", "data-density"):
        assert attr not in color_section


def test_tools_looks_chain_inspector_wiring():
    for token in ("loadCcRegistry", 'api("GET", "/api/effects")',
                  'api("GET", "/api/looks")',
                  '"/api/looks/previews"',
                  '"/api/effects/apply"', '"/api/effects/stack"',
                  '"/api/effects/preset"',
                  "ccRenderTools", "ccRenderLooks", "ccRenderChain",
                  "ccRenderInspector", "ccParamControl",
                  "ccPointsEditor", "ccLookLayers",
                  "drawScopes", "waveform", "parade",
                  "vectorscope", "histogram", "before_scopes",
                  "before_path", "scheduleCcPreview",
                  "cc-stage-filter", "cc-bypass", "cc-opacity",
                  "cc-blend", "cc-dup", "cc-del", "cc-lock",
                  "cc-up", "cc-down", "cc-target",
                  "cc-insp-opacity", "cc-insp-blend"):
        assert token in JS, token
    # Typed inspector controls for every param type.
    for token in ('spec.type === "float"', 'spec.type === "color"',
                  'spec.type === "enum"', 'spec.type === "bool"',
                  'spec.type === "points"', "spec.group",
                  "cc-param-number", "cc-points-canvas"):
        assert token in JS, token
    # Layer schema v2 fields ride the chain + serialize.
    for token in ("opacity: l.opacity", "blend: l.blend",
                  "target: l.target", "locked: l.locked",
                  "ccSerializeStack"):
        assert token in JS, token
    # Stage vocabulary + targets come from the registry payload.
    assert "r.stages" in JS and "r.blend_modes" in JS
    assert "r.targets" in JS and "r.categories" in JS


def test_drag_drop_and_keyboard_reorder():
    for token in ("draggable = !layer.locked",
                  "draggable = desc.previewable !== false",
                  '"cc-tool"', '"cc-layer"', "ccHandleDrop",
                  "dragover", "drop-target", "ccMoveLayer",
                  "keyboard reorder"):
        assert token in JS, token
    assert ".cc-layer.drop-target" in CSS


@pytest.mark.skipif(not shutil.which("node"),
                    reason="node not available")
def test_app_js_syntax():
    r = subprocess.run(
        ["node", "--check",
         os.path.join(ROOT, "desktop", "renderer", "app.js")],
        capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_stage_light_xyz_controls():
    for eid in ("stage-light-pad", "stage-light-x",
                "stage-light-y", "stage-light-z",
                "stage-light-align", "stage-alpha-quality"):
        assert f'id="{eid}"' in HTML
    assert 'value="1024" selected' in HTML
    assert "syncStageLightPad" in JS
    assert "light_position" in JS
    assert "alpha_quality" in JS
    assert "behind character" in JS.lower()
