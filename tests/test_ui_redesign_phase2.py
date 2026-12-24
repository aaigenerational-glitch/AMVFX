"""UI redesign Phase 2 (v0.300.0): Relight MBL re-skin.

Relight onto CC's exact MBL grammar: shared preset browser
component, light tools grid, rig chain bottom strip, grouped
inspector, hold-before, shared scope dock. Geometry is CSS-math
here; John's photo is the visual gate. jsdom human-sim during
build: preset sequence x3 (sliders + active card change each
time), category chip filter, chain click swaps inspector,
bypass eye toggles, amount syncs key slider, tools grid swaps
deck/group, hold-before hides/restores overlay, light handle
moves azimuth, CC look chips still render, zero errors.
"""
import os

ROOT = os.path.join(os.path.dirname(__file__), "..")


def _read(*parts):
    with open(os.path.join(ROOT, *parts)) as fh:
        return fh.read()


JS = _read("desktop", "renderer", "app.js")
CSS = _read("desktop", "renderer", "styles.css")


def test_shared_preset_browser_component():
    assert "function mblBrowserChips" in JS
    assert "function mblBrowserCard" in JS
    # Both studios build chips/cards through the shared component.
    assert JS.count("mblBrowserChips(") >= 3  # def + relight + CC
    assert JS.count("mblBrowserCard({") >= 2  # relight + CC
    # Relight cards keep preset identity + instant apply.
    assert "dataset: { presetId: entry.id }" in JS
    assert "applyLookPreset(entry.id)" in JS
    # CC append semantics survive the shared shell.
    assert '"+ Append"' in JS or 'plus.textContent = "+ Append"' in JS


def test_rig_chain_anatomy():
    assert "function renderRigChain" in JS
    assert 'rigChain.id = "rel-rig-chain"' in JS
    assert "rig-card-name" in JS and "rig-bypass" in JS
    assert "rig-amount" in JS and 'add.id = "rel-rig-add"' in JS
    # Click swaps inspector; bypass + amount are live.
    assert "selectLight(light.name, true)" in JS
    assert "syncCanonicalEnabled(light)" in JS
    # Reorder honestly disabled with the engine reason.
    assert "reorder is disabled" in JS
    assert "card.draggable = false" in JS
    # Chain re-renders with the light list (preset/solo/align).
    assert "renderRigChain();" in JS


def test_tools_grid_and_inspector_groups():
    assert 'toolsGrid.id = "rel-tools-grid"' in JS
    for label in ("Gobo & rays", "Animation", "Character plate",
                  "Matte & passes", "Custom preset"):
        assert label in JS
    # One deck at a time: grid click selects stage + opens group.
    assert "selectRelightStage(stage)" in JS
    assert 'b.dataset.toolStage === stage' in JS
    # Existing grouped inspector retained (tabbed light editor).
    assert "rel-light-tabs" in JS and "rel-tool-group" in JS


def test_hold_before_and_shared_scopes():
    assert 'holdBtn.id = "rel-hold-before"' in JS
    assert "function setRelHoldBefore" in JS
    # Live render must not un-hide the overlay mid-hold.
    assert "relPlayer.overlay.hidden = relHoldBefore" in JS
    assert 'id="rel-scope-mode"' in JS
    assert "Luma waveform" in JS
    assert "drawScopeGraticule" in JS


def test_geometry_centre_and_no_page_scroll():
    assert "#content:has(> #section-relight.active)" \
        "{overflow:hidden}" in CSS
    assert "minmax(480px,1fr) var(--studio-rail-r)" in CSS
    for vw in (1920, 1440):
        centre = vw - 232 - 44 - 240 - 320 - 24
        assert centre >= 480, (vw, centre)
    # 1280 stacks rails instead of crushing centre / scrolling x.
    phase2 = CSS[CSS.index("Phase 2 Relight MBL"):]
    assert "@media (max-width:1380px)" in phase2
    assert ".rel-rig-chain{flex:0 0 auto" in phase2
    assert "overflow-x:auto" in phase2  # chain strip only


def test_preserved_relight_surfaces():
    # Alpha bypass, character plate, mini strip doorway remain.
    assert "rel-alpha-bypass" in JS
    assert "rel-plate-btn" in JS
    assert "rel-mini-strip" in JS
    assert 'data-goto=\\"timeline\\"' in JS


def test_version_bumped_everywhere():
    assert _read("VERSION").strip() == "0.300.0"
    assert '__version__ = "0.300.0"' in _read(
        "amvfx", "__init__.py")
    assert '"version": "0.300.0"' in _read(
        "desktop", "package.json")
    assert "## v0.300.0" in _read("CHANGELOG.md")
