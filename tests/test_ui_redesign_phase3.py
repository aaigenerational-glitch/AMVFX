"""UI redesign Phase 3 (v0.305.0): CC polish + Stage shell.

CC aligned to Relight's exact grammar (overflow header, one
deck right, flat panels, chain=rig card, group badges,
bypass-all state); Stage onto the studio shell (browser rail
Sources/Looks, centre preview+hold-before+scopes, grouped
inspector, bottom chain with honest bypass/amount). Geometry
is CSS-math; John's photo is the visual gate.
"""
import os

ROOT = os.path.join(os.path.dirname(__file__), "..")


def _read(*parts):
    with open(os.path.join(ROOT, *parts)) as fh:
        return fh.read()


JS = _read("desktop", "renderer", "app.js")
CSS = _read("desktop", "renderer", "styles.css")
HTML = _read("desktop", "renderer", "index.html")
PHASE3 = CSS[CSS.index("Phase 3 CC polish"):]


def test_cc_header_overflow_primary():
    assert "function buildCcPhase3" in JS
    assert 'overflow.className = "cc-overflow"' in JS
    for moved in ("cc-load-stack", "cc-save-stack",
                  "cc-lut-import", "cc-lut-export"):
        assert moved in JS
    assert ".cc-head #cc-export{margin-left:auto}" in PHASE3
    # Primary action + queue stay in the static header.
    assert 'id="cc-export"' in HTML
    assert 'id="cc-queue-render"' in HTML


def test_cc_one_deck_and_tools_one_open():
    assert "function selectCcDeck" in JS
    assert "data-cc-deck" in JS or "dataset.ccDeck" in JS
    assert 'tools.hidden = name !== "tools"' in JS
    assert 'insp.hidden = name !== "inspector"' in JS
    # Chain click / tool add swaps to inspector like rig cards.
    assert 'selectCcDeck("inspector")' in JS
    # Tools categories one open at a time outside search.
    assert "ccFirstCat" in JS
    assert "g.open = false" in JS


def test_cc_badges_bypass_flat():
    assert "cc-group-badge" in JS and "changed</span>" in JS
    assert 'bypass.setAttribute("aria-pressed"' in JS
    # Flat panels: Phase 3 overrides gradient surfaces.
    assert ".cc-col,.cc-chainbar,.cc-layer" in PHASE3
    assert "background:var(--panel)" in PHASE3
    assert "linear-gradient" not in PHASE3
    assert "backdrop-filter" not in PHASE3
    # Chain card = rig card geometry.
    assert ".cc-layer{flex:0 0 168px" in PHASE3


def test_stage_shell_anatomy():
    assert "function buildStageShell" in JS
    for cls in ("stage-studio", "stage-grid", "stage-browser",
                "stage-centre", "stage-inspector", "stage-chain"):
        assert cls in JS and cls in PHASE3
    assert "function selectStageDeck" in JS
    assert '"sources", "Sources"' in JS
    assert '"looks", "Looks"' in JS
    for group in ("placement", "shadow", "light", "grade"):
        assert f'group("{group}"' in JS
    assert 'hold.id = "stage-hold-before"' in JS
    assert 'id="stage-scopes"' in JS
    assert "Luma waveform" in JS


def test_stage_chain_honest_bypass_amount():
    for card in ("character", "plate", "shadow", "grade"):
        assert f'"{card}"' in JS
    assert "data-stage-card" in JS or "dataset.stageCard" in JS
    # Shadow/grade bypass map to real engine fields.
    assert "stagePrevShadow" in JS and "stagePrevLook" in JS
    assert '$("stage-shadow-opacity")' in JS
    # Character/plate bypass + plate/grade amount honestly off.
    assert "Bypass disabled: the engine always composites" in JS
    assert "plate is the background" in JS
    assert "finish look has no strength" in JS
    assert "eye.disabled = true" in JS
    assert "amt.disabled = true" in JS


def test_stage_preserved_surfaces():
    # Alpha 1024, XYZ pad, multi-character, compare, tools.
    for keep in ("stage-alpha-quality", "stage-light-pad",
                 "stage-add-character", "stage-extras",
                 "data-stage-compare", "stage-tools",
                 "stage-look", "look-sliders"):
        assert keep in HTML or keep in JS
    assert "contact + floor cast" in JS


def test_geometry_centre_stack_no_page_scroll():
    assert "#content:has(> #section-stage.active)" \
        "{overflow:hidden}" in PHASE3
    assert "minmax(480px,1fr) var(--studio-rail-r)" in PHASE3
    for vw in (1920, 1440):
        centre = vw - 232 - 44 - 240 - 320 - 24
        assert centre >= 480, (vw, centre)
    assert "@media (max-width:1380px)" in PHASE3
    assert ".cc-grid,.cc-grid.has-splitters,.stage-grid" in PHASE3


def test_version_bumped_everywhere():
    assert _read("VERSION").strip() == "0.305.0"
    assert '__version__ = "0.305.0"' in _read(
        "amvfx", "__init__.py")
    assert '"version": "0.305.0"' in _read(
        "desktop", "package.json")
    assert "## v0.305.0" in _read("CHANGELOG.md")
