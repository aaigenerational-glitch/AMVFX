"""Unified Workspace Phase 2 (v0.313.0): Generate + Relight modes.

Generate splits rails (source+passes left, inspector right, primary
in top bar, progress in timeline status). Relight: looks left,
inspector right, rig chain as timeline lane group, light handles
overlay programme preview, scopes collapsed dock, hold-before
reachable. Centre children invariant + preview area gates remain.
"""
import os

ROOT = os.path.join(os.path.dirname(__file__), "..")


def _read(*parts):
    with open(os.path.join(ROOT, *parts)) as fh:
        return fh.read()


HTML = _read("desktop", "renderer", "index.html")
JS = _read("desktop", "renderer", "app.js")
CSS = _read("desktop", "renderer", "styles.css")


def test_version_bumped():
    assert _read("VERSION").strip() == "0.319.0"
