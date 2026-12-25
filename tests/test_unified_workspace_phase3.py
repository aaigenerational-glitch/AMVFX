"""Unified Workspace Phase 3 (v0.313.0): Stage + Color modes +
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


def test_version_bumped():
    assert _read("VERSION").strip() == "0.318.0"
