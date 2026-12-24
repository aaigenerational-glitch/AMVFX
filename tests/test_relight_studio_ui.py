"""Relight Studio UI overhaul (v0.253.0).

Fixed-height studio (Looks 240 | centre flex | Tools 340, each
column scrolling internally), tabbed Tools at the top
(Lights/Colour/Effects/Matte/Lens/Post/Export, default Lights,
search + collapsible groups + dirty badges), Looks populated
immediately with preset cards (click = sliders + live preview,
auto previews once per job load), light list + selected-light
editor + per-light handles, overlay layers, AE-style timeline
with library + render, and pass-availability badges. Existing
rel-* ids/listeners are moved, never rebuilt.

DOM behaviour was verified in a jsdom harness during the build;
these pins keep the contract from drifting.
"""
import json
import os
import time

import numpy as np
import pytest

from amvfx import desktop_api, io_utils, timeline

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JS = open(os.path.join(ROOT, "desktop/renderer/app.js")).read()
CSS = open(os.path.join(ROOT, "desktop/renderer/styles.css")).read()
HTML = open(os.path.join(ROOT, "desktop/renderer/index.html")).read()


def test_fixed_height_studio_css():
    assert "#section-relight.active{display:flex" in CSS
    assert "#section-relight.active{display:flex;flex-direction:column;\n  height:100%" in CSS or "height:100%;min-height:0" in CSS
    assert ".panel.relight-studio{max-width:none" in CSS
    assert ("grid-template-columns:240px minmax(0,1fr) 340px"
            in CSS)
    # Each column scrolls internally; centre preview flexes large.
    assert ".mbl-looks,.mbl-tools,.mbl-centre" in CSS
    assert "overflow-y:auto" in CSS
    assert ".mbl-centre .player{flex:1" in CSS
    assert ".rel-timeline{flex:0 0 200px" in CSS
    assert ".rel-timeline.collapsed" in CSS
    assert 'panel.classList.add("relight-studio")' in JS


def test_tabbed_tools_at_top_default_lights():
    for stage, label in (("lights", "Lights"), ("colour", "Colour"),
                         ("effects", "Effects"),
                         ("matte", "Matte"), ("lens", "Lens"),
                         ("post", "Post"), ("export", "Export")):
        assert f'["{stage}", "{label}"' in JS, stage
    assert 'let currentRelightStage = "lights"' in JS
    assert 'tabBar.id = "rel-tool-tabs"' in JS
    assert 'setAttribute("role", "tablist")' in JS
    assert 'setAttribute("role", "tabpanel")' in JS
    assert '"ArrowLeft", "ArrowRight", "Home", "End"' in JS
    # Tabs are appended before the panels (top of tools column).
    assert JS.index("tools.append(toolsGrid, tabBar, search)") < \
        JS.index("tools.appendChild(panelEl)")
    # Search across tabs + collapsible groups + dirty badges.
    assert 'search.id = "rel-tool-search"' in JS
    assert "function applyToolSearch()" in JS
    assert '"details"' in JS and "rel-tool-group" in JS
    assert "dirty-badge" in JS and "refreshDirtyBadges" in JS
    assert "RELIGHT_GROUPS" in JS
    # Render persistent in centre toolbar; Export holds format.
    assert 'toolbar.id = "rel-centre-toolbar"' in JS
    assert 'toolbar.appendChild($("rel-render"))' in JS
    assert '"rel-output-mode", "rel-imgfmt"' in JS
    # Scopes collapsible in the centre column.
    assert 'scopesWrap.id = "rel-scopes-wrap"' in JS
    assert 'scopesToggle.id = "rel-scopes-toggle"' in JS


def test_looks_populated_immediately_apply_live():
    assert "function renderLookCards(force)" in JS
    assert "lookPresetEntries()" in JS
    assert "state.custom_preset_settings" in JS
    assert "dataset: { presetId: entry.id }" in JS  # shared MBL browser card (Phase 2)
    assert "lookColourChips" in JS and "look-chip" in JS
    assert 'empty.id = "rel-looks-empty"' in JS
    assert 'looksStatus.id = "rel-looks-status"' in JS
    # Previews button moved into the Looks header.
    assert 'looksHead.appendChild($("rel-previews-btn"))' in JS
    # Card click applies to sliders + live preview, not a render.
    body = JS.split("function applyLookPreset")[1] \
        .split("function ")[0]
    assert "applyPresetToSliders(presetId)" in body
    assert "liveRelight()" in body
    assert "renderRelight" not in body
    # Preview thumbs carry the preset id + active ring, and their
    # click also applies live (not the old full render).
    assert "btn.dataset.presetId = p.preset || p.id" in JS
    assert "(p) => applyLookPreset(p.preset)" in JS
    assert "b.dataset.presetId === relightActivePresetId" in JS
    # Auto-run previews once per job load.
    assert "relPreviewsAutoJob" in JS
    assert "relPreviewsAutoJob !== job" in JS
    assert "loadPresetPreviews();" in \
        JS.split("async function onRelightJobLoaded")[1] \
          .split("function ")[0]


def test_light_list_editor_handles_and_settings():
    assert "let relightLights = null" in JS
    assert "function ensureRelightLights()" in JS
    assert "seedRelightLightsFromSettings" in JS
    for token in ("rel-light-list", "rel-light-add",
                  "rel-light-duplicate", "rel-light-delete",
                  "rel-light-editor", "data-light-tab",
                  "rel-le-az", "rel-le-el",
                  "rel-le-intensity", "rel-le-color",
                  "rel-le-distance", "rel-le-radius",
                  "rel-le-wrap", "rel-le-cone", "rel-le-kind"):
        assert token in JS, token
    for tab in ("Position", "Colour", "Beam"):
        assert tab in JS
    # Eye/colour/name/kind/intensity rows; canonical delete
    # disables instead of removing a rig light.
    assert "eye-btn" in JS and "disabled-light" in JS
    assert "canonical delete = disable" in JS.lower() or \
        "disabled instead of deleted" in JS
    # Align/mirror/distribute/snap45.
    for action in ("left", "centre", "right", "top", "middle",
                   "bottom", "mirror", "distribute", "snap45"):
        assert f'"{action}"' in JS, action
    assert "function alignSelectedLight" in JS
    # Per-light handles, key handle id kept.
    assert 'id="rel-light-handle"' in HTML
    assert "rel-light-handle-extra" in JS
    assert "function renderLightHandles()" in JS
    # sliderSettings emits lights[]; extras stay dirty-only.
    assert "settings.lights = relightSettingsLights(settings)" in JS
    assert "if (!relightExtraDirty.has(t.key)) continue;" in JS


def test_overlay_layers_ui_and_settings():
    for token in ("rel-overlay-list", "rel-overlay-editor",
                  "rel-overlay-add-gradient",
                  "rel-overlay-add-solid",
                  "rel-overlay-add-image",
                  "rel-overlay-duplicate",
                  "rel-overlay-delete", "rel-overlay-up",
                  "rel-overlay-down", "rel-ov-blend",
                  "rel-ov-opacity", "rel-ov-scale",
                  "rel-ov-x", "rel-ov-y",
                  "rel-ov-rotation", "rel-ov-path"):
        assert token in JS, token
    # All 15 blend modes, same closed set as the backend.
    for mode in timeline.BLEND_MODES:
        assert f'"{mode}"' in JS, mode
    assert len(timeline.BLEND_MODES) == 15
    assert "settings.overlays = relightOverlays.map" in JS
    assert "let relightOverlays = []" in JS


def test_timeline_ui_contract():
    for token in ('timeline.id = "rel-timeline"',
                  "rel-timeline-ruler",
                  "rel-timeline-tracks",
                  "rel-timeline-playhead",
                  "rel-timeline-inspector",
                  "rel-timeline-library",
                  "rel-tl-split", "rel-tl-duplicate",
                  "rel-tl-delete", "rel-tl-up",
                  "rel-tl-down", "rel-tl-save-library",
                  "rel-tl-render", "rel-timeline-toggle"):
        assert token in JS, token
    # Built via the API on job load, local fallback layers.
    assert '"/api/timeline/build"' in JS
    assert "localTimelineFallback" in JS
    # Playhead bound to the player frame; ruler seeks.
    assert "syncTimelinePlayhead(frame, true)" in JS
    assert "seekRelPlayer" in JS
    # Trim edges drag, split button + Ctrl+Shift+D.
    assert "tl-trim-left" in JS and "tl-trim-right" in JS
    assert "e.ctrlKey && e.shiftKey" in JS
    assert "function splitTimelineLayer()" in JS
    # Per-layer blend/opacity/enabled/guide + summary.
    for token in ("rel-tl-blend", "rel-tl-opacity",
                  "rel-tl-enabled", "rel-tl-guide",
                  "layerSummary"):
        assert token in JS, token
    # Keyframe diamonds incl. light animation start/mid/end.
    assert "tl-keyframe" in JS
    assert "light animation start" in JS
    assert "light animation mid keyframe" in JS
    assert "light animation end" in JS
    # Library save/load/delete + render route with honest fallback.
    assert '"/api/timelines/save"' in JS
    assert '"/api/timelines/delete"' in JS
    assert '"/api/timelines/" + encodeURIComponent(entry.id)' in JS
    assert '"/api/timeline/render"' in JS
    assert "saved to the library instead" in JS


def test_pass_availability_badges():
    assert "RELIGHT_PASS_REQUIREMENTS" in JS
    assert "function applyPassBadges()" in JS
    assert "pass-badge" in JS and "pass-missing" in JS
    # Disable only on known-missing; unknown = badge only.
    assert "relightKnownPasses = null" in JS
    assert "el.dataset.passDisabled" in JS
    for control, pass_name in (("rel-spec", "specular"),
                               ("rel-shadow", "depth"),
                               ("rel-alpha-bypass", "alpha")):
        assert f'"{control}": "{pass_name}"' in JS
    # Manifest pass truth comes from job-frames.
    assert '"passes": passes if isinstance(passes, list)' in \
        open(os.path.join(ROOT, "amvfx/desktop_api.py")).read()


def test_existing_relight_ids_preserved():
    for cid in ("rel-job", "rel-pick", "rel-previews-btn",
                "rel-player", "rel-stage", "rel-video",
                "rel-frame", "rel-overlay", "rel-light-handle",
                "rel-seek", "rel-play", "rel-scopes",
                "rel-extra-tools", "rel-alpha-bypass",
                "rel-plate-btn", "rel-live", "rel-previews",
                "rel-az", "rel-el", "rel-int", "rel-color",
                "rel-cel", "rel-spec", "rel-shadow", "rel-glow",
                "rel-gobo", "rel-rays", "rel-shadow-tint",
                "rel-style", "rel-anim", "rel-end-az",
                "rel-mid-az", "rel-output-mode", "rel-render",
                "rel-custom-name", "rel-save-custom",
                "rel-imgfmt", "rel-container", "rel-codec",
                "rel-crf", "rel-format-details", "rel-also-exr",
                "rel-om-hint", "rel-progress", "rel-status",
                "rel-result"):
        assert f'id="{cid}"' in HTML, cid


@pytest.fixture()
def job(tmp_path):
    folder = tmp_path / "job"
    folder.mkdir()
    for name, value in (("source", 0.4), ("alpha", 1.0),
                        ("depth", 0.6), ("normal", 0.5)):
        sub = folder / name
        sub.mkdir()
        for i in range(3):
            io_utils.save_png(
                str(sub / f"frame_{i + 1:04d}.png"),
                np.full((16, 20, 3), value, np.float32))
    (folder / "manifest.json").write_text(json.dumps({
        "frames": 3, "fps": 24, "resolution": [20, 16],
        "passes": ["source", "alpha", "depth", "normal"],
        "scene_cuts": [], "warnings": []}))
    return str(folder)


def test_timeline_render_api_async_job(job, tmp_path):
    code, payload = desktop_api.handle(
        "POST", "/api/timeline/build", {"job_dir": job})
    assert code == 200
    tl = payload["timeline"]
    # job-frames carries manifest pass truth for the badges.
    code, frames = desktop_api.handle(
        "GET", "/api/job-frames", {"job_dir": job})
    assert code == 200
    assert frames["passes"] == ["source", "alpha", "depth",
                                 "normal"]
    code, started = desktop_api.handle(
        "POST", "/api/timeline/render",
        {"timeline": tl, "job_dir": job})
    assert code == 202, started
    assert started["kind"] == "timeline-render"
    assert started["job_id"]
    deadline = time.time() + 60
    while time.time() < deadline:
        code, poll = desktop_api.handle(
            "GET", "/api/job", {"id": started["job_id"]})
        assert code == 200
        if poll["status"] in ("done", "error", "cancelled"):
            break
        time.sleep(0.1)
    assert poll["status"] == "done", poll
    result = poll["result"]
    assert result["frames"] == 3
    # Beside the job folder, never inside it.
    assert result["out_dir"] == job + "_timeline"
    assert os.path.isfile(
        os.path.join(result["out_dir"], "frame_0003.png"))
    # Missing timeline object is a clean 400, not a job.
    code, payload = desktop_api.handle(
        "POST", "/api/timeline/render", {})
    assert code == 400 and "timeline" in payload["error"]
