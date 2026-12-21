"""Overnight final polish bundle 8 (v0.278.0): CEP visual parity,
Gradio accordions + desktop-only Color Correction note, final
consistency sweep, UI redo summary doc.
"""
import os

ROOT = os.path.join(os.path.dirname(__file__), "..")


def _read(*parts):
    with open(os.path.join(ROOT, *parts)) as fh:
        return fh.read()


CEP_HTML = _read("AE", "cep-extension", "client", "index.html")
CEP_CSS = _read("AE", "cep-extension", "client", "styles.css")
CEP_JS = _read("AE", "cep-extension", "client", "main.js")
DESK_HTML = _read("desktop", "renderer", "index.html")
APP = _read("app.py")


def test_cep_fixed_chrome_internal_tab_scroll():
    # Header/tabs/status never scroll away; active tab scrolls.
    assert "height:100dvh" in CEP_CSS
    assert ".tab.active{flex:1 1 auto;min-height:0;overflow-y:auto" \
        in CEP_CSS
    assert "#app>header,#tabs,#status,#progressWrap,#log{flex:0 0 auto}" \
        in CEP_CSS
    # Desktop tokens at panel scale.
    for token in ("--space-1:4px", "--control-h:32px",
                  "--radius-s:8px", "--line-h:1.45"):
        assert token in CEP_CSS, token


def test_cep_collapsible_groups_core_outside():
    for summary in ("Engine setup", "Batch queue",
                    "Scene &amp; timeline tools", "Lights", "Look",
                    "Third-party plugins", "Character Stage",
                    "How the bridge works"):
        assert f"<summary>{summary}" in CEP_HTML, summary
    assert CEP_HTML.count('class="group"') >= 8
    # Core actions are not inside a folded group: Generate and
    # Render sit after the closing tag of their preceding group.
    assert CEP_HTML.index('id="gen"') > CEP_HTML.index("</details>")
    assert CEP_HTML.index('id="relRender"') > \
        CEP_HTML.rindex("</details>", 0, CEP_HTML.index('id="relRender"'))
    # ids the JS binds are all still present exactly once.
    for cid in ("amvfxDir", "queueList", "splitScenes", "lightList",
                "lookSliders", "pluginResults", "stageRun",
                "ccStackList", "ccApplyStack"):
        assert CEP_HTML.count(f'id="{cid}"') == 1, cid


def test_cep_tablist_and_color_name_parity():
    assert 'aria-label="Panel sections"' in CEP_HTML
    assert CEP_HTML.count('role="tab"') == 6
    assert CEP_HTML.count('role="tabpanel"') == 6
    assert ">Color Correction</button>" in CEP_HTML
    assert 'b.setAttribute("aria-selected"' in CEP_JS


def test_cep_empty_states_name_next_step():
    for text in ("No clips queued yet", "No saved timelines loaded",
                 "No generated jobs loaded yet",
                 "Not checked yet — detect plugins",
                 "No stack open yet — open a saved stack"):
        assert text in CEP_HTML, text
    # JS re-renders keep the same empty wording.
    assert "No clips queued " in CEP_JS
    assert "No stack open " in CEP_JS


def test_sentence_case_buttons_and_status_wording():
    for label in ("Generate passes", "Import passes + build comp",
                  "Render relight + import to AE",
                  "Stage character + import to AE", "System check"):
        assert label in CEP_HTML, label
    for stale in ("Generate Passes</button>", "System Check</button>",
                  "Render Relight + Import"):
        assert stale not in CEP_HTML, stale
    ready = ("Ready. Pick a clip and generate passes, or import a "
             "passes folder.")
    assert ready in CEP_HTML and ready in CEP_JS


def test_desktop_headings_match_nav():
    assert "<h2>Stage &amp; Looks" in DESK_HTML
    assert "<h2>Models</h2>" in DESK_HTML
    assert "Character Stage &amp; AMV Looks" not in DESK_HTML
    assert "<h2>Model Library</h2>" not in DESK_HTML
    # Relight empty state asks for a job folder, not a clip.
    assert 'id="rel-empty">Pick a job folder' in DESK_HTML
    assert 'id="gen-empty">Pick a clip' in DESK_HTML


def test_no_stale_153_tools_user_facing():
    for surface in (CEP_HTML, DESK_HTML, APP,
                    _read("README.md"), _read("docs", "index.html"),
                    _read("docs", "COLOR_CORRECTION.md")):
        assert "153 tools" not in surface
        assert "153 effects" not in surface
    assert "62 compound effects" in APP


def test_gradio_accordions_and_desktop_only_color():
    for label in ('gr.Accordion("Pass options", open=True)',
                  'gr.Accordion("Output format", open=False)',
                  'gr.Accordion("Lights", open=True)',
                  'gr.Accordion("Look & style", open=False)',
                  'gr.Accordion("Relight output", open=False)',
                  'gr.Accordion("Color Correction - desktop app only"'):
        assert label in APP, label
    assert "desktop-app only" in APP
    assert "docs/COLOR_CORRECTION.md" in APP
    assert "342" in APP
    # Core buttons stay outside the folded groups.
    assert APP.index('btn = gr.Button("Generate passes"') > \
        APP.index('gr.Accordion("Output format"')


def test_ui_redo_summary_doc():
    doc = _read("docs", "UI_REDO_SUMMARY_2026-12-21.md")
    for section in ("### Home", "### Generate Passes",
                    "### Anime Relight", "### Stage & Looks",
                    "### Color Correction", "After Effects CEP panel",
                    "Gradio fallback", "How to test on John's machine"):
        assert section in doc, section
    assert doc.count("- [ ]") >= 15


def test_version_pins():
    assert _read("VERSION").strip() == "0.283.0"
    from amvfx import __version__
    assert __version__ == "0.283.0"
    for rel in ("desktop/package.json",
                "AE/cep-extension/CSXS/manifest.xml",
                "DaVinci/AMVFX_Resolve.py",
                "Blender Export/amvfx_blender_export/"
                "blender_manifest.toml"):
        assert "0.283.0" in _read(*rel.split("/")), rel
    assert "## v0.283.0" in _read("CHANGELOG.md")
