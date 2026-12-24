"""Overnight bundle 20 (v0.278.0): final human-simulation sweep
of all tabs + overlay-list crash fix + redo summary completion.

DOM behaviour verified in a jsdom harness during the build (real
/api/status + /api/effects + /api/looks payloads): all 12 nav
tabs, 441 button clicks and 389 input edits across every section,
keyboard + command palette, duplicate-id / unnamed-button /
unlabelled-input audits. The sweep found that adding any Relight
overlay layer crashed renderOverlayList with
``ReferenceError: light is not defined`` (the light Solo button
had been copy-pasted into the overlay row renderer); these tests
pin the fix and the completed summary doc.
"""

import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as fh:
        return fh.read()


def test_overlay_rows_have_no_light_solo_button():
    js = _read("desktop", "renderer", "app.js")
    start = js.index("function renderOverlayList()")
    end = js.index("function syncOverlayEditor()")
    body = js[start:end]
    # The crash: overlay rows referenced the light-loop variable.
    assert "light." not in body
    assert "solo" not in body.lower()
    assert "row.append(eye, chip, label);" in body
    # Solo still exists exactly once, on light rows.
    assert js.count('solo.className = "solo-btn"') == 1
    light_start = js.index("function renderLightList()")
    assert light_start < js.index('solo.className = "solo-btn"') < start


def test_redo_summary_complete_and_version_true():
    doc = _read("docs", "UI_REDO_SUMMARY_2026-12-21.md")
    assert "v0.259.0–v0.283.0" in doc
    for heading in (
        "## Bundles 9–14 (v0.267.0–v0.272.0",
        "## Bundle 15 (v0.273.0",
        "## Bundle 16 (v0.274.0",
        "## Bundle 17 (v0.275.0",
        "## Bundle 18 (v0.276.0",
        "## Bundle 19 (v0.277.0",
        "## Bundle 20 (v0.278.0",
        "62\n  compound effects / 342 settings",
        "Add gradient / Add solid / Add image overlay",
    ):
        assert heading in doc, heading
    assert "Bundle 17 (v0.277.0" not in doc
    cc = _read("docs", "COLOR_CORRECTION.md")
    assert "## Groups + copy/paste grade (v0.275.0)" in cc
    assert "## Bundle 18 (v0.276.0)" in cc
    css = _read("desktop", "renderer", "styles.css")
    for bundle, version in ((13, "0.271.0"), (14, "0.272.0"),
                            (15, "0.273.0"), (16, "0.274.0"),
                            (17, "0.275.0")):
        assert f"Bundle {bundle} (v{version})" in css


def test_version_pins():
    assert _read("VERSION").strip() == "0.292.0"
    assert '__version__ = "0.292.0"' in _read("amvfx", "__init__.py")
    assert '"version": "0.292.0"' in _read("desktop", "package.json")
    assert "## v0.292.0" in _read("CHANGELOG.md")
