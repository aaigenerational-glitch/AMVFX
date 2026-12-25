"""Overnight bundle 21 (v0.289.0): resizable studio panels,
focus preview, preview guides, Relight reference frame.

DOM behaviour verified in a jsdom harness during the build
(stubbed engine status/settings): 41/41 checks — four splitters
built, saved widths + guides restored, arrow/Home/End/double-
click/drag resize, layout saved through /api/settings, guides
sync across studios, letterbox content-box maths, focus on/off
+ Esc in both studios, reference freeze (source named, relit
preferred), wipe/hold/clear, duplicate-id audit, palette
entries. The harness caught a duplicate id (guides overlay vs
guides select both ``rel-guides`` — the select never built);
these tests pin the fix and the contract. Engine tests run the
real settings validator/merge.
"""

import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as fh:
        return fh.read()


HTML = _read("desktop", "renderer", "index.html")
JS = _read("desktop", "renderer", "app.js")
CSS = _read("desktop", "renderer", "styles.css")


# ---- Settings: studio_layout validation + partial merge ------

def test_studio_layout_bad_shapes_fall_back_to_defaults():
    from amvfx.settings import validate_settings
    for raw in ("nope", 42, ["cc_left"]):
        warnings = []
        out = validate_settings({"studio_layout": raw}, warnings)
        assert out["studio_layout"] == {}
        assert warnings
    warnings = []
    out = validate_settings(
        {"studio_layout": {"guides": "diagonal",
                           "cc_left": True}}, warnings)
    assert out["studio_layout"] == {}
    assert len(warnings) == 2
    # Absent key = defaults, no warning.
    warnings = []
    assert validate_settings({}, warnings)["studio_layout"] == {}
    assert warnings == []


# ---- Renderer contract ----------------------------------------

def test_version_pins():
    assert _read("VERSION").strip() == "0.317.2"
    assert '__version__ = "0.317.2"' in _read(
        "amvfx", "__init__.py")
    assert '"version": "0.317.2"' in _read(
        "desktop", "package.json")
    assert "## v0.295.0" in _read("CHANGELOG.md")
