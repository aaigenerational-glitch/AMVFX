"""Evening bundle truth (v0.240.0): forced-colors, live reduced
motion, updater icon completeness.

- Windows High Contrast / forced-colors drops gradient
  background-images and shadows, so gradient-only state (active
  nav/tab, .on toggles, progress fill) vanished on desktop + CEP.
  Both stylesheets now restate it in system colours; accent
  swatches keep real colours with a Highlight ring.
- OS reduced-motion toggled while the app/panel is open was read
  live by motionReduced/motionOff but never re-applied, so hero /
  background video kept its old state until the next save.
- The updater's generated-icon restore list omitted
  apple-touch-icon.png, so an update deleted it and the fallback
  restore (Pillow absent) never brought it back.
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as fh:
        return fh.read()


def forced_block(css):
    m = re.search(r"@media \(forced-colors: active\)\{(.*)\n\}\s*$",
                  css, re.S)
    assert m, "forced-colors block missing at end of stylesheet"
    return m.group(1)


def test_cep_forced_colors_parity():
    block = forced_block(
        read("AE", "cep-extension", "client", "styles.css"))
    for sel in ("#tabs button.active", ".chip.on", "button.primary",
                "#progressBar"):
        assert sel in block, sel
    assert "background:Highlight" in block
    assert ".swatch{forced-color-adjust:none" in block
    assert "#bgMedia{display:none}" in block


def test_cep_reduced_motion_change_reapplies_customize():
    js = read("AE", "cep-extension", "client", "main.js")
    assert 'reducedMotionQuery.addEventListener("change"' in js
    assert "applyCustomize(loadCustomize())" in js


def test_updater_restores_every_generated_icon():
    from amvfx import updater
    names = {os.path.basename(p) for p in updater._GENERATED_ICONS}
    # Everything make_icons.make_icons writes, by basename.
    expected = {"icon.png", "icon-512.png", "icon-256.png",
                "icon-128.png", "icon.ico", "favicon.ico",
                "favicon.png", "apple-touch-icon.png",
                "IconLight.png", "IconLight@2X.png",
                "IconDark.png", "IconDark@2X.png"}
    assert expected <= names, expected - names
    # And make_icons really is the source of that set.
    src = read("desktop", "make_icons.py")
    for name in expected:
        assert name in src, name


def test_version_bumped_everywhere():
    assert read("VERSION").strip() == "0.321.0"
    assert '__version__ = "0.321.0"' in read("amvfx", "__init__.py")
    assert '"version": "0.321.0"' in read("desktop", "package.json")
