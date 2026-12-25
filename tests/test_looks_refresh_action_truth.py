"""Looks refresh/action truth (Stage & Looks, v0.169.0).

refreshLookOptions had no sequence guard and swallowed failures:
overlapping refreshes (init, after save/import/delete) raced, so a
slower older /api/looks reply could resurrect a deleted look in the
Stage picker and in customLookNames (which drives the overwrite
confirmation), and a failed refresh after a save left the picker
stale while the status line claimed success.  Save/export/import
also had no busy guard (delete did), and clicking two look
thumbnails raced two applies writing the same output/.cube.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP_JS = (ROOT / "desktop/renderer/app.js").read_text()


