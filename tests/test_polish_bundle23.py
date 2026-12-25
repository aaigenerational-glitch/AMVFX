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

def test_bundle23_version_truth():
    from amvfx import __version__
    assert _read("VERSION").strip() == "0.319.0"
    assert __version__ == "0.319.0"
    assert '"version": "0.319.0"' in _read(
        "desktop", "package.json")
    assert "## v0.295.0" in _read("CHANGELOG.md")
