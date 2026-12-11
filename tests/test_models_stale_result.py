"""Desktop Models busy/stale-result truth.

Regressions: every model action button stayed enabled during a long
download/remove, so a second click hit the job guard and surfaced as
an "already running" alert (and filter re-renders recreated enabled
buttons mid-job); overlapping Hugging Face discovery searches raced —
the slower, older response overwrote the newer results; a discovered
model still showed an Install button after it was installed; and
removing a catalog model left its discovery card claiming installed.
"""
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JS = open(os.path.join(ROOT, "desktop/renderer/app.js")).read()
MODELS = JS[JS.index("// ---- model library ----"):
            JS.index("// ---- character stage")]


def test_model_actions_disabled_while_job_runs():
    assert "let modelsBusy" in MODELS
    assert "function setModelsBusy" in MODELS
    assert "async function runModelJob" in MODELS
    # all entry points go through the busy wrapper, not bare runJob
    assert MODELS.count('runJob("install-model"') == 0
    assert MODELS.count('runJob("remove-model"') == 0
    assert MODELS.count('runJob("install-profile"') == 0
    assert MODELS.count('runJob("prune-model-incomplete"') == 0
    # re-renders (filter/refresh) respect the busy state
    assert "modelsBusy ? \" disabled\" : \"\"" in MODELS
    # busy always released, even on error
    assert "finally" in MODELS


def test_discovery_searches_cannot_race():
    assert "let discoverSeq" in MODELS
    assert "const seq = ++discoverSeq" in MODELS
    # stale response dropped before painting
    assert "if (seq !== discoverSeq) return;" in MODELS
    # search button busy while searching; Enter submits
    assert '$("discover-run").disabled = true' in MODELS
    assert '"Enter"' in MODELS


def test_discovery_results_stay_truthful_after_install_remove():
    assert "let discoverResults" in MODELS
    assert "function renderDiscover" in MODELS
    # successful discover install flips its card to installed
    assert "installed = true" in MODELS
    # catalog refresh syncs discovery cards by repo (remove path)
    assert "syncDiscoverInstalled" in MODELS
    # results header names the query and count it belongs to
    assert "discoverQuery" in MODELS
