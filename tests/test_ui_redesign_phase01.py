"""UI redesign Phase 0+1 (v0.295.0): grouped nav, shared job
context, top-level Timeline under Color Correction.

John 2026-12-24: no AI-hodgepodge, AE outside/inside sections,
Timeline top-level under CC, Relight/CC one MBL grammar (Phase 2
next). Geometry is CSS-math here; John's photo is the visual
gate. jsdom human-sim during build: nav sweep all 11 sections,
Timeline active + editor mounted in host + mini strip in
Relight, job-context sync to rel/cc fields, Updates sub-view
keeps Updates nav lit, zero uncaught errors.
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


def _nav_sections():
    nav = HTML[HTML.index('id="nav-items"'):]
    nav = nav[:nav.index("</nav>")]
    return nav, re.findall(r'data-section="(\w+)"', nav)


def test_nav_grouped_work_library_system_order():
    nav, sections = _nav_sections()
    assert sections == ["home", "generate", "relight", "color",
                        "timeline", "stage", "presets", "models",
                        "extensions", "updates", "settings"]
    # Timeline directly under Color Correction (John's order).
    assert sections.index("timeline") == \
        sections.index("color") + 1
    for group in ("Work", "Library", "System"):
        assert f'class="nav-group" aria-hidden="true">{group}<' \
            in nav
    # Latest/Archive are Updates sub-views, not nav peers.
    assert "latest" not in sections and "archive" not in sections
    assert 'data-goto="latest"' in HTML
    assert 'data-goto="archive"' in HTML
    assert HTML.count('data-goto="updates"') >= 2  # back buttons


def test_nav_drawn_svg_icons_no_emoji_glyphs():
    nav, _ = _nav_sections()
    assert nav.count('class="nav-icon"') == 11
    for glyph in ("◆", "✦", "☀", "◐", "◑", "▦", "⬇", "⧉",
                  "↻", "★", "☰", "⚙"):
        assert glyph not in nav


def test_timeline_workspace_anatomy():
    assert 'id="section-timeline"' in HTML
    assert HTML.index('id="section-color"') < \
        HTML.index('id="section-timeline"') < \
        HTML.index('id="section-presets"')
    for el in ("tl-editor-host", "tl-preview", "tl-play",
               "tl-prev", "tl-next", "tl-frame-readout",
               "tl-inspector-note"):
        assert f'id="{el}"' in HTML
    assert "WIP - experimental, may not work yet" in HTML
    # Existing editor mounts in the workspace; Relight keeps a
    # mini strip doorway instead of the full editor.
    assert '$("tl-editor-host")' in JS
    assert "rel-mini-strip" in JS
    assert 'data-goto=\\"timeline\\"' in JS
    # Split shortcut works in both Relight and Timeline.
    assert '"section-timeline"' in JS


def test_shared_job_context_bar():
    assert 'id="job-context"' in HTML
    assert 'id="ctx-job"' in HTML and 'id="ctx-pick"' in HTML
    assert "function syncJobContext" in JS
    for section in ("home", "generate", "relight", "color",
                    "timeline", "stage"):
        assert f'body[data-section="{section}"] .job-context' \
            in CSS
    # Same player serves Relight+Timeline: leaving one for the
    # other must not pause playback.
    assert "sectionPlayers[activeSection] === player" in JS
    assert "timeline: relPlayer" in JS


def test_geometry_centre_never_crushed():
    # CSS-math at 1920x1080 / 1440x900 / 1280x720: nav 232 +
    # content padding 44; rails 240+320 + gaps 24.
    assert "--studio-rail-l:240px" in CSS
    assert "--studio-rail-r:320px" in CSS
    assert "minmax(480px,1fr)" in CSS
    for vw in (1920, 1440):
        centre = vw - 232 - 44 - 240 - 320 - 24
        assert centre >= 480, (vw, centre)
    # 1280 would crush the centre to 420px, so rails stack
    # at/below 1380 instead of squeezing (no horizontal scroll).
    assert "@media (max-width:1380px)" in CSS
    assert "#content:has(> #section-timeline.active)" \
        "{overflow:hidden}" in CSS


def test_stage_and_presets_renamed():
    assert "<h2>Stage " in HTML
    assert "<h2>Looks &amp; Presets</h2>" in HTML
    assert 'aria-label="Stage"' in HTML


def test_version_bumped_everywhere():
    assert _read("VERSION").strip() == "0.300.0"
    assert '__version__ = "0.300.0"' in _read(
        "amvfx", "__init__.py")
    assert '"version": "0.300.0"' in _read(
        "desktop", "package.json")
