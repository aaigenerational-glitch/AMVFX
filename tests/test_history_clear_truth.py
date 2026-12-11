"""Generate history clear truth + Open in Stage (v0.164.0).

clear_history's boolean conflated "already empty" with "delete
failed", the API always returned an empty list, and the desktop
ignored the flag and claimed "History cleared" with no confirm or
busy guard -- a locked/read-only history.json survived and every
row reappeared on reload. History rows also only opened in Relight
even though Stage accepts a job folder as the character.

Run: python -m pytest tests/test_history_clear_truth.py
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from amvfx import desktop_api, history  # noqa: E402

ROOT = os.path.join(os.path.dirname(__file__), "..")


def _seed(path, n=2):
    for i in range(n):
        history.record_job(f"clip{i}.mp4", "lite", ["alpha"],
                           f"/tmp/job{i}", 3, (64, 64), path=path)


def test_clear_status_distinguishes_empty_cleared_failed(tmp_path,
                                                         monkeypatch):
    path = str(tmp_path / "history.json")
    assert history.clear_history_status(path) == ("already_empty", 0)
    _seed(path)
    assert history.clear_history_status(path) == ("cleared", 2)
    assert not os.path.exists(path)
    _seed(path, 1)

    def boom(_p):
        raise PermissionError("locked")
    monkeypatch.setattr(history.os, "remove", boom)
    assert history.clear_history_status(path) == ("failed", 1)
    assert os.path.exists(path)


def test_clear_history_bool_compat(tmp_path):
    path = str(tmp_path / "history.json")
    assert history.clear_history(path) is False
    _seed(path, 1)
    assert history.clear_history(path) is True


def test_api_clear_reports_count_and_failure_keeps_rows(tmp_path,
                                                        monkeypatch):
    hist = tmp_path / "history.json"
    monkeypatch.setattr(history, "default_history_path",
                        lambda: str(hist))
    code, payload = desktop_api.handle("POST", "/api/history/clear", {})
    assert code == 200 and payload["already_empty"] is True
    assert payload["cleared"] is False and payload["history"] == []

    _seed(str(hist), 2)
    code, payload = desktop_api.handle("POST", "/api/history/clear", {})
    assert code == 200 and payload["cleared"] is True
    assert payload["cleared_count"] == 2 and payload["history"] == []

    _seed(str(hist), 1)
    monkeypatch.setattr(history, "clear_history_status",
                        lambda path=None: ("failed", 1))
    code, payload = desktop_api.handle("POST", "/api/history/clear", {})
    assert code == 500 and "still listed" in payload["error"]
    assert len(payload["history"]) == 1  # surviving rows handed back


def test_desktop_clear_confirm_busy_and_stage_open():
    app_js = open(os.path.join(ROOT, "desktop", "renderer",
                               "app.js")).read()
    assert "historyClearBusy" in app_js
    assert "Clear the ${jobCount} job(s) from history?" in app_js
    assert "History was already empty." in app_js
    assert "cleared_count" in app_js
    # failed delete keeps surviving rows instead of emptying the list
    assert "state.history = r.history; renderHistory(r.history);" in app_js
    # feature: history rows can open in Stage & Looks, not only Relight
    assert "data-history-stage" in app_js
    assert '$("stage-char").value = e.output;' in app_js
    assert 'goto("stage")' in app_js
