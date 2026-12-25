"""Unified Workspace Phase 1 (v0.313.0): one AE-like frame.

John 2026-12-24 16:59 photos: CC preview 0-height, Relight strip,
Stage void, Generate scroll, Timeline good. Workspace generalises
Timeline: big centre preview ALWAYS, timeline bottom ALWAYS,
Generate/Relight/Stage/Color modes swap rails only. Geometry here
is CSS-math (preview AREA, not just width); John's photos gate.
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


def test_version_bumped():
    assert _read("VERSION").strip() == "0.319.0"
