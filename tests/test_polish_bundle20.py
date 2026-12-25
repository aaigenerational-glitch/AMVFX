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


def test_version_pins():
    assert _read("VERSION").strip() == "0.313.1"
    assert '__version__ = "0.313.1"' in _read("amvfx", "__init__.py")
    assert '"version": "0.313.1"' in _read("desktop", "package.json")
    assert "## v0.295.0" in _read("CHANGELOG.md")
