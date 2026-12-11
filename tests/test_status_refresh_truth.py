"""Desktop status-refresh truth (Models + Relight preset save).

Regressions: refreshStatus had no sequence guard, so overlapping
refreshes (Models Refresh button, post-model-job refresh, post-
Relight-preset-save refresh) raced and the slower OLDER response
painted stale model counts / preset lists over newer state. The
Models Refresh button used the bare async function as its handler:
no busy guard, an unhandled rejection on engine error (old counts
stayed up claiming to be current), and discovery cards were never
re-synced after a manual refresh. The post-job refresh swallowed
failures silently, so a just-installed model could keep showing
"not installed" with no explanation, and the Relight preset-save
refresh was an unhandled rejection.
"""
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JS = open(os.path.join(ROOT, "desktop/renderer/app.js")).read()
MODELS = JS[JS.index("// ---- model library ----"):
            JS.index("// ---- character stage")]


def test_status_refreshes_cannot_race():
    assert "let statusRefreshSeq = 0;" in JS
    assert "const seq = ++statusRefreshSeq;" in JS
    # stale success AND stale failure are both dropped
    assert JS.count("if (seq !== statusRefreshSeq) return false;") == 2
    # applied refresh reports itself + stamps when state was fetched
    assert "lastStatusRefreshAt = new Date().toLocaleTimeString();" in JS
    assert "return true;" in JS


def test_models_refresh_button_busy_and_error_visible():
    assert '$("models-refresh").addEventListener("click", refreshStatus);' \
        not in JS
    handler = MODELS[MODELS.index('$("models-refresh")'):]
    assert "if (modelsBusy) return;" in handler
    assert 'btn.textContent = "Refreshing…";' in handler
    assert "noteModelsRefreshFailure(e);" in handler
    assert 'btn.textContent = "Refresh";' in handler
    # manual refresh re-syncs discovery cards like the job path does
    assert "syncDiscoverInstalled();" in handler
    assert "renderDiscover();" in handler


def test_refresh_failure_keeps_last_known_state_labelled():
    assert "function noteModelsRefreshFailure(e)" in MODELS
    assert "showing last known" in MODELS
    # status line carries the fetch time so stale data is datable
    assert "refreshed ${lastStatusRefreshAt}" in MODELS


def test_post_job_and_relight_refresh_failures_not_swallowed():
    # model-job finally surfaces a failed refresh instead of the old
    # silent "keep last state"
    assert "/* keep last state */" not in MODELS
    assert "noteModelsRefreshFailure(refreshError);" in MODELS
    # Relight preset-save refresh no longer an unhandled rejection
    assert "refreshStatus().catch(() => {});" in JS
    assert "if (body.save_custom_preset && !r.error) refreshStatus();" \
        not in JS
