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


def test_look_options_refresh_is_sequenced_and_reports_failure():
    assert "lookOptionsSeq" in APP_JS
    assert "if (seq !== lookOptionsSeq) return true;" in APP_JS
    # Failure is a return value callers can surface, not silence.
    assert "return false;" in APP_JS
    assert "Stage look picker could not refresh" in APP_JS


def test_saved_or_imported_look_becomes_stage_selection():
    assert "refreshLookOptions(selectName)" in APP_JS
    assert "await refreshLookOptions(r.saved || look.name)" in APP_JS
    assert "await refreshLookOptions(r.saved || importName)" in APP_JS


def test_look_actions_share_one_busy_guard():
    assert "lookActionBusy" in APP_JS
    # save + export + delete + import all enter through the guard.
    assert APP_JS.count("beginLookAction()") >= 5  # def + 4 sites
    assert APP_JS.count("endLookAction()") >= 4


def test_look_thumbnail_apply_is_single_flight():
    assert "looksApplyBusy" in APP_JS
    assert "if (looksApplyBusy) return;" in APP_JS
