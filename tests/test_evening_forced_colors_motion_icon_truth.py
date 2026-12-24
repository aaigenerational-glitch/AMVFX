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


def test_desktop_forced_colors_restates_gradient_state():
    block = forced_block(read("desktop", "renderer", "styles.css"))
    for sel in ("#nav-items button.active", ".pill.on",
                "button.primary", ".progress-fill", ".bar>div"):
        assert sel in block, sel
    assert "background:Highlight" in block
    assert "color:HighlightText" in block
    # Swatches must stay pickable: real colours + Highlight ring.
    assert ".swatch{forced-color-adjust:none" in block
    assert ".swatch.on" in block and "outline:3px solid Highlight" \
        in block
    # Decorative hero motion/art hides under the user's palette.
    assert "#hero-canvas,.hero-art{display:none}" in block
    assert "color:GrayText" in block


def test_cep_forced_colors_parity():
    block = forced_block(
        read("AE", "cep-extension", "client", "styles.css"))
    for sel in ("#tabs button.active", ".chip.on", "button.primary",
                "#progressBar"):
        assert sel in block, sel
    assert "background:Highlight" in block
    assert ".swatch{forced-color-adjust:none" in block
    assert "#bgMedia{display:none}" in block


def test_desktop_reduced_motion_change_reapplies_saved_state():
    js = read("desktop", "renderer", "app.js")
    assert 'reducedMotionQuery.addEventListener("change"' in js
    # Empty force set: unsaved Customize edits are not clobbered.
    assert "applySettings(state.settings, new Set())" in js
    assert "syncHeroVideo();" in js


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
    assert read("VERSION").strip() == "0.300.0"
    assert '__version__ = "0.300.0"' in read("amvfx", "__init__.py")
    assert '"version": "0.300.0"' in read("desktop", "package.json")
