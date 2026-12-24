"""Unified Workspace Phase 1 (v0.305.0): one AE-like frame.

John 2026-12-24 16:59 photos: CC preview 0-height, Relight strip,
Stage void, Generate scroll, Timeline good. Workspace generalises
Timeline: big centre preview ALWAYS, timeline bottom ALWAYS,
Generate/Relight/Stage/Color modes swap rails only. Geometry here
is CSS-math (preview AREA, not just width); John's photos gate.
"""
import os
import re

ROOT = os.path.join(os.path.dirname(__file__), "..")


def _read(*parts):
    with open(os.path.join(ROOT, *parts)) as fh:
        return fh.read()


HTML = _read("desktop", "renderer", "index.html")
JS = _read("desktop", "renderer", "app.js")
CSS = _read("desktop", "renderer", "styles.css")


def test_workspace_is_work_home_modes_not_rooms():
    nav = HTML[HTML.index('id="nav-items"'):]
    nav = nav[:nav.index("</nav>")]
    sections = re.findall(r'data-section="(\w+)"', nav)
    assert sections == ["workspace", "home", "presets", "models",
                        "extensions", "updates", "settings"]
    assert 'id="section-workspace"' in HTML
    assert 'class="section ws-section active"' in HTML
    for mode in ("generate", "relight", "stage", "color"):
        assert f'data-ws-mode="{mode}"' in HTML
        assert f'data-ws-panel="{mode}"' in HTML
    # Old studio links route into Workspace modes.
    assert 'const WS_MODES = ["generate", "relight", "stage",' in JS
    assert 'section = "workspace"' in JS


def test_centre_children_exactly_preview_transport():
    centre = HTML[HTML.index('id="ws-centre"'):]
    centre = centre[:centre.index('id="ws-right"')]
    kids = re.findall(r'id="(ws-[\w-]+)"', centre)
    assert kids == ["ws-centre", "ws-preview", "ws-transport"]
    # Nothing auxiliary ever stacks above the preview again.
    for junk in ("history", "gallery", "snapshot", "scopes"):
        assert junk not in centre.lower()


def test_preview_timeline_mounted_once_never_unmount():
    assert "function initUnifiedWorkspace" in JS
    assert '$("ws-preview").appendChild(previewBox)' in JS
    assert '$("ws-transport").appendChild(transport)' in JS
    assert '$("ws-timeline").appendChild(host)' in JS
    # Mode switch only toggles panels/tabs: no node moves, so
    # playhead/selection/frame are preserved by construction.
    body = JS[JS.index("function setWorkspaceMode"):]
    body = body[:body.index("function initUnifiedWorkspace")]
    assert "appendChild" not in body
    assert "removeChild" not in body
    assert "currentTime" not in body


def test_internal_studio_previews_hidden():
    for sel in (".ws-mode-panel .mbl-centre",
                ".ws-mode-panel .cc-centre",
                ".ws-mode-panel .stage-centre"):
        assert sel in CSS
    assert "display:none!important" in CSS


def test_geometry_preview_area_all_viewports():
    # CSS-math: nav 232, content padding 24, gaps 16.
    # (vw, vh, left, right, timeline)
    cases = [(1920, 1080, 248, 336, 240),
             (1440, 900, 208, 288, 240),
             (1280, 720, 48, 288, 176)]  # 150% scaling equiv.
    for vw, vh, left, right, timeline in cases:
        main_w = vw - 232 - 24
        centre = main_w - left - right - 16
        ws_h = vh - 24
        main_h = ws_h - 48 - 8 - timeline - 8
        preview_h = main_h - 40 - 8
        assert centre >= 480, (vw, centre)
        assert preview_h >= 320, (vh, preview_h)
        assert centre / main_w >= 0.55, (vw, centre / main_w)
        assert preview_h / ws_h >= 0.50, (vh, preview_h / ws_h)
    assert "--ws-left:248px" in CSS
    assert "--ws-right:336px" in CSS
    assert "minmax(480px,1fr)" in CSS
    assert "@media (max-width:1380px)" in CSS
    assert "--ws-left:48px" in CSS  # rail collapses, no stacking


def test_no_page_scroll_internal_only():
    assert "#content:has(> #section-workspace.active)" \
        "{overflow:hidden;padding:12px}" in CSS
    assert "height:calc(100dvh - 24px)" in CSS
    assert "#ws-left,#ws-right{min-height:0;overflow-y:auto" in CSS
    assert "#ws-timeline{flex:0 0 var(--ws-timeline)" in CSS


def test_version_bumped():
    assert _read("VERSION").strip() == "0.305.0"
