"""UI redesign Phase 2 (v0.313.0): Relight MBL re-skin.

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


def test_version_bumped_everywhere():
    assert _read("VERSION").strip() == "0.313.1"
    assert '__version__ = "0.313.1"' in _read(
        "amvfx", "__init__.py")
    assert '"version": "0.313.1"' in _read(
        "desktop", "package.json")
    assert "## v0.313.0" in _read("CHANGELOG.md")
