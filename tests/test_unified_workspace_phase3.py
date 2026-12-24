"""Unified Workspace Phase 3 (v0.305.0): Stage + Color modes +
flow wiring.

Stage sources left / inspector right / composite always in the
programme preview / stage chain lane group. Color looks left /
tools-inspector right / CC chain lane group / scopes collapsed
dock / history+gallery collapsed rail decks, never centre. Rig
key light azimuth/elevation drives stage shadow geometry with
the XYZ pad as named override; job alpha auto-offered in Stage.
Centre [preview, transport] invariant + preview gates remain.
"""
import os

ROOT = os.path.join(os.path.dirname(__file__), "..")


def _read(*parts):
    with open(os.path.join(ROOT, *parts)) as fh:
        return fh.read()


HTML = _read("desktop", "renderer", "index.html")
JS = _read("desktop", "renderer", "app.js")
CSS = _read("desktop", "renderer", "styles.css")


def test_stage_and_color_left_rails_and_lanes():
    assert 'data-ws-left="stage"' in HTML
    assert 'data-ws-left="color"' in HTML
    assert 'id="ws-stage-lanes"' in HTML
    assert 'id="ws-cc-lanes"' in HTML
    assert "function initWorkspacePhase3" in JS
    assert "stageLeft.appendChild(browser)" in JS
    assert "colorLeft.appendChild(looks)" in JS
    # Chains are timeline lane groups, shown only in their mode
    assert "lanes.appendChild(chain)" in JS
    assert "lanes.appendChild(chainbar)" in JS
    assert 'stageLanes.hidden = mode !== "stage"' in JS
    assert 'ccLanes.hidden = mode !== "color"' in JS


def test_composite_always_never_void():
    # Stage preview falls back to plate/source frame pre-composite
    assert ('stage: ["stage-img", "stage-plate-preview-img",'
            in JS)
    # Grade shows the composite/relit frame it will grade
    assert ('color: ["cc-after", "stage-img", "rel-overlay",'
            in JS)


def test_history_gallery_collapsed_decks_never_centre():
    assert '"Gallery stills",' in JS
    assert '["Snapshots", $("cc-snapshots")]' in JS
    assert '["Draft recovery", $("cc-draft-banner")]' in JS
    assert "history.open = false" in JS
    assert 'wsDeck("Scopes", scopes)' in JS
    centre = HTML[HTML.index('id="ws-centre"'):]
    centre = centre[:centre.index('id="ws-right"')]
    for junk in ("history", "gallery", "snapshot", "scopes",
                 "chain", "looks"):
        assert junk not in centre.lower()


def test_rig_key_drives_stage_shadow_sign():
    from amvfx.character_stage import (
        light_shadow_geometry, rig_key_light_position)
    # Right key (az 90) -> shadow falls left; left key -> right
    right = light_shadow_geometry(rig_key_light_position(90, 35))
    left = light_shadow_geometry(rig_key_light_position(270, 35))
    assert right["dir_x"] < -0.9
    assert left["dir_x"] > 0.9
    # Back key -> shadow toward camera; front key -> away behind
    back = light_shadow_geometry(rig_key_light_position(180, 35))
    front = light_shadow_geometry(rig_key_light_position(0, 35))
    assert back["toward_camera"] is True
    assert front["behind_character"] is True
    # Higher key -> shorter shadow
    high = light_shadow_geometry(rig_key_light_position(90, 75))
    low = light_shadow_geometry(rig_key_light_position(90, 10))
    assert high["length"] < low["length"]


def test_follow_key_override_toggle_and_auto_offer():
    assert 'id="stage-follow-key" checked' in JS
    assert "Follow rig key light" in JS
    assert "override with XYZ pad" in JS
    assert "function wsRigKeyToStageXyz" in JS
    assert "function wsSyncStageShadowFromRig" in JS
    assert "function wsStageAutoOffer" in JS
    assert "Character = current job alpha" in JS
    # Clean-plate background replace stays one click in Sources
    assert 'id="stage-clean-plate"' in HTML


def test_version_bumped():
    assert _read("VERSION").strip() == "0.305.0"
