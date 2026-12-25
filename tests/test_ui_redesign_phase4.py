"""UI redesign Phase 4 (v0.313.0): extension parity.

CEP tabs mirror the desktop WORK order/names at host scale,
match-AE-colour defaults ON with explicit opt-out preserved,
ScriptUI is an honest quick panel with plumbing collapsed last,
Blender sections follow Generate/Relight/Color/Timeline/Stage,
installer uses flat studio tokens. Syntax/static pins only --
real AE/Blender behaviour is John's machine.
"""
import os
import re

ROOT = os.path.join(os.path.dirname(__file__), "..")


def _read(*parts):
    with open(os.path.join(ROOT, *parts)) as fh:
        return fh.read()


CEP_HTML = _read("AE", "cep-extension", "client", "index.html")
CEP_JS = _read("AE", "cep-extension", "client", "main.js")
CEP_CSS = _read("AE", "cep-extension", "client", "styles.css")
SCRIPTUI = _read("AE", "AMVFX_Panel.jsx")
BLENDER = _read("Blender Export", "amvfx_blender_export", "__init__.py")
INSTALLER = _read("desktop", "renderer", "installer.html")


def test_cep_tab_order_and_names_mirror_work():
    tabs = re.findall(r'data-tab="([^"]+)"[^>]*>([^<]+)</button>',
                      CEP_HTML)
    # Phase 5: desktop mode order Generate/Relight/Stage/Color/
    # Timeline/Export, then Library/Customize.
    assert tabs == [("generate", "Generate"), ("studio", "Relight"),
                    ("stage", "Stage"),
                    ("color", "Color Correction"),
                    ("timeline", "Timeline"), ("export", "Export"),
                    ("library", "Library"),
                    ("customize", "Customize")]
    sections = re.findall(r'<section id="tab-([^"]+)"', CEP_HTML)
    assert sections == [t[0] for t in tabs]


def test_cep_timeline_tab_surfaces_builder_and_library():
    tl = CEP_HTML[CEP_HTML.index('id="tab-timeline"'):
                  CEP_HTML.index('id="tab-export"')]
    for kept in ('id="jobDir"', 'id="imp"', 'id="buildTimelineComp"',
                 'id="splitScenes"', 'id="zstack"',
                 'id="openLibraryFromTimeline"'):
        assert kept in tl
    assert 'showTab("library")' in CEP_JS


def test_cep_stage_tab_preview_top_run_last():
    stage = CEP_HTML[CEP_HTML.index('id="tab-stage"'):
                     CEP_HTML.index('id="tab-color"')]
    assert stage.index('id="stagePreview"') < \
        stage.index('id="stageChar"') < stage.index('id="stageRun"')
    # Stage controls left the Relight tab.
    relight = CEP_HTML[CEP_HTML.index('id="tab-studio"'):
                       CEP_HTML.index('id="tab-stage"')]
    assert 'id="stageChar"' not in relight
    assert 'id="relRender"' in relight


def test_cep_match_host_default_on_opt_out_preserved():
    assert 'id="matchHost" checked' in CEP_HTML
    assert "c.matchHost !== false" in CEP_JS
    assert "c.matchHost === true" not in CEP_JS
    # Explicit false still sanitises through and is saved.
    assert 'typeof c.matchHost === "boolean"' in CEP_JS
    assert "saveCustomize({matchHost:" in CEP_JS


def test_cep_flat_single_accent_no_gradients():
    assert "linear-gradient" not in CEP_CSS
    assert "linear-gradient" not in CEP_JS
    assert "backdrop-filter" not in CEP_CSS
    assert "--radius:6px" in CEP_CSS


def test_scriptui_quick_panel_plumbing_collapsed_last():
    work = SCRIPTUI.index('"Use Selected Clip')
    gen = SCRIPTUI.index('"1) Generate Passes')
    relight = SCRIPTUI.index('"Relight - preset quick controls')
    plumbing = SCRIPTUI.index('"Engine setup (install folder')
    assert work < gen < relight < plumbing
    assert "plumbing.visible = false" in SCRIPTUI
    assert "plumbingToggle.value = false" in SCRIPTUI
    assert '"AMVFX - Quick Panel"' in SCRIPTUI
    assert "Window > Extensions > AMVFX" in SCRIPTUI
    # Plumbing fields still exist and feed the same handlers.
    assert "amvfxDir.text" in SCRIPTUI and "pyCmd.text" in SCRIPTUI


def test_blender_sections_follow_work_order():
    draw = BLENDER[BLENDER.index("class AMVFX_PT_panel"):]
    # Phase 6: desktop mode order Generate/Relight/Stage/Color/
    # Timeline/Export at host scale.
    order = [draw.index('text="Generate"'),
             draw.index('text="Relight — Scene Planning Lights"'),
             draw.index('text="Stage"'),
             draw.index('text="Color — Z-Depth Displacement"'),
             draw.index('text="Timeline — Stacks (WIP)"'),
             draw.index('text="Export — Pieces Import (WIP)"')]
    assert order == sorted(order)
    assert 'bl_category = "AMVFX"' in draw
    assert 'stage_box.operator("amvfx.build_plate"' in draw


def test_installer_flat_studio_tokens():
    assert "linear-gradient" not in INSTALLER
    assert "background:var(--accent)" in INSTALLER
    assert "border-radius:6px" in INSTALLER
