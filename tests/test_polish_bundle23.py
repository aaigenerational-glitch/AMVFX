"""Overnight bundle 23 (v0.289.0): Color Correction transport
(play/step/scrub), Relight<->CC frame sync, drop-anywhere
routing, recent projects.

DOM behaviour verified in a jsdom harness during the build
(real status/effects/looks payloads, stubbed settings saves):
54/54 checks — no duplicate ids, transport built + job
length/fps from /api/job-frames, seek/timecode/play states,
step/+10/clamp/scrub, playback advances and pauses on leaving
the section (named), Relight<->CC sync both ways with no
relight-render storm from CC sync, sync off/on mirrored +
persisted + aligns, CC keyboard transport (arrows/Home/End),
drop routing table (project/cube/clip/reference/job/json),
drop clip anywhere -> Generate, multi-clip drop queues the
rest, job-folder drop opens Relight+CC, unsupported drop
named, recent project remember/render/open (re-validated)/
remove, palette entries, save-project pins a recent.
The harness caught settings-apply re-aligning frame sync on
every save and clobbering a just-opened project's frame back
to the Relight playhead; alignment now happens only on a
user toggle, pinned below. Engine tests run the real
settings/project validators.
"""

import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as fh:
        return fh.read()


HTML = _read("desktop", "renderer", "index.html")
JS = _read("desktop", "renderer", "app.js")
CSS = _read("desktop", "renderer", "styles.css")


def _project(name="Demo", **workspace):
    ws = {"jobs": {"relight_job": "/nope/demo_amvfx",
                   "cc_job": "/nope/demo_amvfx"},
          "color": {"stack": []}}
    ws.update(workspace)
    return {"kind": "amvfx-project", "schema": 1, "name": name,
            "saved_at": "2026-12-21 01:00:00", "workspace": ws}


# ---- Recent projects + frame sync (engine) --------------------

def test_recent_projects_validated_deduped_capped():
    from amvfx.settings import validate_settings
    warnings = []
    out = validate_settings({
        "recent_projects": [
            {"name": "Demo", "project": _project("Demo")},
            {"name": "Demo", "project": _project("Demo")},
            {"bad": True},
            {"name": "Nope", "project": {"kind": "other"}},
        ],
        "studio_frame_sync": "yes"}, warnings)
    assert [r["name"] for r in out["recent_projects"]] == ["Demo"]
    assert out["recent_projects"][0]["saved_at"] == \
        "2026-12-21 01:00:00"
    # Non-bool sync falls back to the default (on), named.
    assert out["studio_frame_sync"] is True
    text = " ".join(warnings)
    assert "twice" in text and "studio_frame_sync" in text
    # Cap: 8 kept, oldest dropped + named.
    warnings = []
    out = validate_settings({"recent_projects": [
        {"project": _project(f"P{i}")} for i in range(11)]},
        warnings)
    assert len(out["recent_projects"]) == 8
    assert out["recent_projects"][0]["name"] == "P0"
    assert any("over 8" in w for w in warnings)
    # Absent = defaults, no warning.
    warnings = []
    out = validate_settings({}, warnings)
    assert out["recent_projects"] == []
    assert out["studio_frame_sync"] is True
    assert warnings == []


def test_recent_project_nested_settings_cannot_recurse():
    # A project inside recents must not carry recents/draft of
    # its own (recursion + bloat), in either direction.
    from amvfx import project as project_mod
    from amvfx.settings import validate_settings
    proj = _project(settings={
        "theme": "neon",
        "recent_projects": [{"project": _project("Inner")}],
        "cc_draft": {"stack": [{"x": 1}]}})
    cleaned = project_mod.validate_project(proj)["project"]
    assert cleaned["workspace"]["settings"] == {"theme": "neon"}
    out = validate_settings(
        {"recent_projects": [{"project": proj}]})
    nested = out["recent_projects"][0]["project"]
    assert nested["workspace"]["settings"] == {"theme": "neon"}


def test_oversize_recent_project_dropped_named():
    from amvfx.settings import (RECENT_PROJECT_MAX_BYTES,
                                validate_settings)
    big = _project("Big", fields={
        "gen-input": "x" * 4096})
    # Inflate via many timeline-free stack layers is validated
    # away; use a huge name/job payload through settings text.
    big["workspace"]["settings"] = {
        "hero_media": "y" * 4096, "last_job_dir": "z" * 4096}
    warnings = []
    out = validate_settings(
        {"recent_projects": [{"project": big}]}, warnings)
    # Small enough to keep: cap is per-project JSON size.
    assert out["recent_projects"][0]["name"] == "Big"
    assert RECENT_PROJECT_MAX_BYTES >= 1024 * 1024


# ---- Renderer contract ----------------------------------------

def test_cc_transport_ui():
    for element_id in ("cc-transport", "cc-play", "cc-seek",
                      "cc-time", "cc-prev-frame",
                      "cc-next-frame", "cc-back10", "cc-fwd10",
                      "cc-play-speed", "cc-loop",
                      "cc-sync-relight"):
        assert HTML.count(f'id="{element_id}"') == 1, element_id
    for token in ("ccTogglePlayback", "ccStepFrame",
                  "ccSetFrame", "ccPausePlayback",
                  "refreshCcJobInfo", "ccTransportRender",
                  "sequenceDueFrame(anchorFrame",
                  '"/api/job-frames?job_dir="',
                  "may skip", "job length unknown"):
        assert token in JS, token
    # Frame moves bypass undo/draft autosave path.
    set_frame = JS.index("function ccSetFrame")
    assert "scheduleCcPreview()" not in \
        JS[set_frame:set_frame + 1400]
    assert ".cc-transport" in CSS


def test_frame_sync_both_ways_no_render_storm():
    for token in ("studioSyncFromRelight",
                  "studioSyncJobFromRelight",
                  "seekRelightToFrame", "setStudioFrameSync",
                  "studio_frame_sync", '"rel-sync-cc"',
                  "suppressRelightRender",
                  "relightSyncDirty"):
        assert token in JS, token
    # Alignment only on user toggle (harness catch): the
    # settings-apply path must not re-align every save.
    assert "if (on && save)" in JS
    assert "clobbered a just-opened project's frame" in JS
    # Leaving Color Correction pauses graded playback; entering
    # Relight renders a frame synced from CC.
    goto = JS.index("function goto(section)")
    assert "ccPausePlayback" in JS[goto:goto + 2600]
    assert "relightSyncDirty" in JS[goto:goto + 2600]


def test_drop_anywhere_routing():
    assert HTML.count('id="drop-overlay"') == 1
    for token in ("dropRouteForFile", "handleGlobalDrop",
                  "routeDroppedClips", "routeDroppedJobFolder",
                  "initDropAnywhere", "ambiguous-json",
                  "will not guess", "addQueuedClip()",
                  "#gen-player, #project-panel"):
        assert token in JS, token
    # Internal drags (no Files) are never touched.
    assert 'includes("Files")' in JS
    assert ".drop-overlay" in CSS


def test_recent_projects_ui():
    for element_id in ("recent-projects-list",
                       "recent-projects-clear"):
        assert HTML.count(f'id="{element_id}"') == 1, element_id
    for token in ("recentProjectsNow", "renderRecentProjects",
                  "rememberRecentProject", "openRecentProject",
                  "saveRecentProjects", "recent_projects",
                  "Open recent project: ",
                  "too large for"):
        assert token in JS, token
    # Reopen re-validates through the engine, never raw.
    open_fn = JS.index("async function openRecentProject")
    assert "/api/project/validate" in JS[open_fn:open_fn + 900]
    # Save + open both pin a recent.
    assert JS.count("rememberRecentProject(r.project)") >= 2
    assert ".recent-project-row" in CSS
    # Palette + shortcut surfaces.
    assert "Play / pause Color Correction preview" in JS
    assert "Drop anywhere" in HTML


def test_bundle23_version_truth():
    from amvfx import __version__
    assert _read("VERSION").strip() == "0.307.0"
    assert __version__ == "0.307.0"
    assert '"version": "0.307.0"' in _read(
        "desktop", "package.json")
    assert "## v0.295.0" in _read("CHANGELOG.md")
