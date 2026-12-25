"""Overnight bundle 25 (v0.289.0): final human-simulation
sweep, timeline-save reply guard, overnight summary complete.

DOM behaviour verified in a jsdom harness during the build
(real status/effects/looks payloads regenerated at v0.282.0,
stubbed settings/job routes, full preload bridge stubbed):
all 12 tabs, 624 button clicks (each distinct control at
most twice, so re-rendered rows cannot loop), 297 input
edits, 138 keyboard events incl. command palette open/
search/Escape and shortcuts help, duplicate-id /
unnamed-button / unlabelled-input / img-alt audits clean,
zero uncaught errors and zero unhandled rejections after
the fix below. The bundle-24 harness also re-ran 56/56.

Bug found by the sweep and fixed: Save timeline to library
crashed with an unhandled rejection ("Cannot read
properties of undefined (reading 'name')") when the engine
reply carried neither an error nor a saved record -- the
success path dereferenced r.saved unguarded. A reply that
does not confirm a saved timeline now names the failure
instead, like every other save path.
"""

import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as fh:
        return fh.read()


JS = _read("desktop", "renderer", "app.js")


def test_timeline_save_guards_unconfirmed_reply():
    start = JS.index("async function saveTimelineToLibrary()")
    body = JS[start:JS.index("async function renderTimelineJob()",
                             start)]
    assert "if (!r || r.error || !r.saved)" in body
    assert "did not confirm a saved timeline" in body
    # The success dereference stays, now behind the guard.
    assert body.index("!r.saved") < body.index("r.saved.name")


def test_summary_doc_complete_through_bundle25():
    doc = _read("docs", "UI_REDO_SUMMARY_2026-12-21.md")
    assert "v0.259.0–v0.283.0" in doc
    for bundle in range(21, 26):
        assert f"## Bundle {bundle} " in doc
    assert "624 button clicks" in doc
    assert "297 input" in doc
    assert "Save timeline to" in doc


def test_version_truth():
    assert _read("VERSION").strip() == "0.307.0"
    assert '__version__ = "0.307.0"' in _read(
        "amvfx", "__init__.py")
    assert '"version": "0.307.0"' in _read(
        "desktop", "package.json")
