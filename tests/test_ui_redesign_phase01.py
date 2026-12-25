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


def test_version_bumped_everywhere():
    assert _read("VERSION").strip() == "0.317.2"
    assert '__version__ = "0.317.2"' in _read(
        "amvfx", "__init__.py")
    assert '"version": "0.317.2"' in _read(
        "desktop", "package.json")
