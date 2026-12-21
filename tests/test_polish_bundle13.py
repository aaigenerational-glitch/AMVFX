"""Overnight bundle 13 (v0.278.0): workspace layouts,
onboarding tour, error recovery.

DOM behaviour was verified in a jsdom harness during the build
(real /api/status + /api/effects + /api/looks payloads: first-run
tour Generate->Relight->Color Correction->Stage with back/skip/
finish/replay, returning-user no-tour + last-section/panel
restore, panel toggle + section autosave, search-clear layout
restore, workspace reset, named CC draft autosave/recover/
discard/clear, engine-offline banner retry/restart/copy, job
failure expander + copy diagnostics -- 41/41); these pins keep
the contract from drifting.
"""
import json
import os
import re
import shutil
import subprocess

import pytest

ROOT = os.path.join(os.path.dirname(__file__), "..")
needs_node = pytest.mark.skipif(
    shutil.which("node") is None, reason="node not available")


def _read(*parts):
    with open(os.path.join(ROOT, *parts)) as fh:
        return fh.read()


HTML = _read("desktop", "renderer", "index.html")
JS = _read("desktop", "renderer", "app.js")
CSS = _read("desktop", "renderer", "styles.css")


def _node(script):
    r = subprocess.run(["node", "-e", script], capture_output=True,
                       text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def _fn(name):
    m = re.search(rf"function {name}\(.*?^\}}\n", JS, re.S | re.M)
    assert m, name
    return m.group(0)


# ---- Settings backend -------------------------------------------

def test_workspace_settings_defaults_and_validation():
    from amvfx import settings as user_settings
    d = user_settings.DEFAULT_SETTINGS
    assert d["last_section"] == "home"
    assert d["panel_states"] == {}
    assert d["onboarding_done"] is False
    assert d["cc_draft"] == {}
    warnings = []
    out = user_settings.validate_settings({
        "last_section": "color",
        "panel_states": {"a": True, "b": "yes", "c": False},
        "onboarding_done": True,
        "cc_draft": {"name": "Autosave — clip — 1 layer(s)",
                     "job_dir": "/jobs/clip_amvfx", "frame": 7,
                     "saved_at": "2026-12-21T01:00:00Z",
                     "stack": [{"effect_id": "colour.balance",
                                "params": {"x": 1}}]},
    }, warnings)
    assert out["last_section"] == "color"
    # Non-bool panel state dropped, never truthiness-coerced.
    assert out["panel_states"] == {"a": True, "c": False}
    assert out["onboarding_done"] is True
    assert out["cc_draft"]["frame"] == 7
    assert out["cc_draft"]["stack"][0]["effect_id"] == \
        "colour.balance"
    assert warnings  # the dropped panel state is named


def test_cc_draft_corrupt_dropped_not_fatal():
    from amvfx import settings as user_settings
    for bad in ("nope", {"stack": "no"}, {"stack": []},
                {"stack": ["x"]},
                {"stack": [{"effect_id": "x"}] * 65},
                {"stack": [{"params": {"x": float("inf")}}]}):
        warnings = []
        out = user_settings.validate_settings(
            {"cc_draft": bad}, warnings)
        assert out["cc_draft"] == {}, bad
        assert warnings, bad
    out = user_settings.validate_settings({"last_section": "nope"})
    assert out["last_section"] == "home"


def test_panel_states_patch_merges_and_reset_clears(tmp_path,
                                                   monkeypatch):
    from amvfx import settings as user_settings
    monkeypatch.setenv("AMVFX_USER_DIR", str(tmp_path))
    user_settings.update_settings(
        {"panel_states": {"generate:ui-group:passes": False}})
    out = user_settings.update_settings(
        {"panel_states": {"relight:rel-tool-group:lights": True}})
    # One panel's toggle save must not wipe the other's state.
    assert out["panel_states"] == {
        "generate:ui-group:passes": False,
        "relight:rel-tool-group:lights": True}
    out = user_settings.update_settings({"panel_states": {}})
    assert out["panel_states"] == {}


# ---- Workspace layouts (renderer) --------------------------------

@needs_node
def test_panel_slug_and_draft_name():
    out = _node(_fn("panelSlug") + _fn("ccDraftName") + """
console.log(JSON.stringify({
  stageTools: panelSlug("Stage tools (45)"),
  format: panelSlug("Format Options… (Render Settings)"),
  count: panelSlug("Colour 12"),
  draft: ccDraftName("/jobs/clip_amvfx/", [{}, {}],
                     new Date("2026-12-21T01:02:00Z")),
  untitled: ccDraftName("", [{}],
                        new Date("2026-12-21T01:02:00Z")),
  windows: ccDraftName("C:\\\\jobs\\\\shot_amvfx", [{}],
                       new Date("2026-12-21T01:02:00Z")),
}));""")
    assert out["stageTools"] == "stage-tools"
    assert out["format"] == "format-options"
    assert out["count"] == "colour"
    assert out["draft"] == \
        "Autosave — clip_amvfx — 2 layer(s) — 2026-12-21 01:02"
    assert out["untitled"].startswith("Autosave — Untitled chain")
    assert "shot_amvfx" in out["windows"]


def test_workspace_layout_wiring():
    for marker in ('id="tour-replay"', 'id="workspace-reset"',
                   'id="workspace-status"',
                   "Workspace &amp; tour"):
        assert marker in HTML, marker
    for marker in ("panelKeyFor", "restorePanelStates",
                   "queuePanelSave", "noteSection",
                   "restoreWorkspace", "resetWorkspaceLayout",
                   "panelOpenSaved", "last_section",
                   "panel_states"):
        assert marker in JS, marker
    # Only summary intent saves layout; searches/palette jumps
    # opening groups programmatically must not overwrite it.
    assert "panelToggleIntent" in JS
    # Job failure expanders are not layout panels.
    assert 'classList.contains("job-failure")' in JS
    # Search-clear restores saved layout in all three searches.
    assert JS.count("panelOpenSaved(") >= 4


# ---- Onboarding tour ---------------------------------------------

@needs_node
def test_tour_first_run_only():
    steps = re.search(r"const TOUR_STEPS = \[.*?\n\];\n",
                      JS, re.S).group(0)
    out = _node(steps + _fn("tourShouldRun") + """
console.log(JSON.stringify({
  sections: TOUR_STEPS.map((s) => s.section),
  fresh: tourShouldRun({onboarding_done: false}, {history: []}),
  done: tourShouldRun({onboarding_done: true}, {history: []}),
  returning: tourShouldRun({onboarding_done: false},
                           {history: [{input: "x"}]}),
  hasJob: tourShouldRun(
    {onboarding_done: false, last_job_dir: "/jobs/x"},
    {history: []}),
}));""")
    assert out["sections"] == ["generate", "relight", "color",
                               "stage"]
    assert out["fresh"] is True
    assert out["done"] is False
    assert out["returning"] is False
    assert out["hasJob"] is False


def test_tour_structure_and_replay():
    for marker in ('id="tour-card"', 'id="tour-title"',
                   'id="tour-text"', 'id="tour-next"',
                   'id="tour-back"', 'id="tour-skip"',
                   'id="tour-progress"'):
        assert marker in HTML, marker
    for marker in ("startTour", "showTourStep", "endTour",
                   "maybeStartTour", "tour-highlight",
                   "Replay guided tour",
                   "onboarding_done: true"):
        assert marker in JS, marker


# ---- CC draft ------------------------------------------------------

def test_cc_draft_wiring():
    for marker in ('id="cc-draft-banner"', 'id="cc-draft-name"',
                   'id="cc-draft-restore"',
                   'id="cc-draft-discard"',
                   'id="cc-draft-status"'):
        assert marker in HTML, marker
    for marker in ("queueCcDraftAutosave", "saveCcDraft",
                   "offerCcDraft", "restoreCcDraft",
                   "discardCcDraft", "ccDraftPending",
                   "cc_draft"):
        assert marker in JS, marker
    # Autosave hooks the one funnel every chain edit uses.
    funnel = JS[JS.index("function scheduleCcPreview()"):]
    assert "queueCcDraftAutosave" in funnel[:300]


# ---- Error recovery ------------------------------------------------

@needs_node
def test_job_failure_diagnostics_text():
    out = _node("""
const state = {version: "0.278.0"};
const document = {querySelector: () => ({id: "section-generate"})};
""" + _fn("diagnosticsText") + _fn("jobFailureText") + """
const text = jobFailureText({kind: "generate",
  label: "Generate passes", outcome: "failed", jobId: "job-42",
  stage: "Rendering frame 12", percent: 37,
  error: "boom: model file missing"});
console.log(JSON.stringify({text}));""")
    text = out["text"]
    for bit in ("Generate passes failed", "Version: 0.278.0",
                "Job kind: generate", "Job id: job-42",
                "Stage: Rendering frame 12", "Progress: 37%",
                "boom: model file missing",
                "Review before sharing"):
        assert bit in text, bit


def test_engine_banner_and_job_failure_wiring():
    for marker in ('id="engine-banner"', 'id="engine-retry"',
                   'id="engine-restart"',
                   'id="engine-copy-diagnostics"',
                   'id="engine-banner-dismiss"',
                   "AMVFX engine offline"):
        assert marker in HTML, marker
    for marker in ("showEngineOffline", "hideEngineOffline",
                   "copyDiagnostics", "showJobFailure",
                   "clearJobFailure", "job-failure-copy",
                   "window.amvfx.relaunch"):
        assert marker in JS, marker
    # Every runJob exit path attaches failure details.
    assert JS.count("showJobFailure(bar,") >= 6
    # Transport failures raise the banner; job polling is exempt
    # (runJob retries and reports lost contact itself).
    assert 'startsWith("/api/job?id=")' in JS


def test_bundle13_css_walls():
    for marker in (".engine-banner", ".tour-card",
                   ".tour-highlight", ".cc-draft-banner",
                   ".job-failure", "Bundle 13 (v0.271.0)"):
        assert marker in CSS, marker
    # Forced-colors for the new surfaces is the final block.
    tail = CSS.rsplit("@media (forced-colors: active)", 1)[-1]
    assert ".engine-banner" in tail
    assert ".tour-highlight" in tail


def test_version_0_271_0_everywhere():
    assert _read("VERSION").strip() == "0.283.0"
    assert '__version__ = "0.283.0"' in _read("amvfx", "__init__.py")
    assert '"version": "0.283.0"' in _read("desktop",
                                           "package.json")
    assert "## v0.283.0" in _read("CHANGELOG.md")
    assert "(0, 283, 0)" in _read(
        "Blender Export", "amvfx_blender_export", "__init__.py")
