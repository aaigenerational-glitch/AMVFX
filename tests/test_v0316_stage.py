"""v0.319.0 Stage: richer shadow, rig-driven shadow/blend,
character/bg colour match.

Pins: shadow length/direction/contact/floor/colour change the
composite, Relight rig key drives direction+rim+opacity,
masked colour-match stats, stage_options shadow keys, API
passthrough, renderer sliders/rig-follow wiring.
"""
import os

import numpy as np

from amvfx import character_stage as cs

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(*parts):
    with open(os.path.join(ROOT, *parts)) as f:
        return f.read()


def scene():
    char = np.zeros((60, 80, 3), np.float32)
    alpha = np.zeros((60, 80), np.float32)
    char[10:55, 30:50] = [0.8, 0.3, 0.3]
    alpha[10:55, 30:50] = 1.0
    plate = np.full((60, 80, 3), 0.4, np.float32)
    plate[..., 2] = 0.6
    return char, alpha, plate


def test_shadow_shaping_controls():
    char, alpha, plate = scene()
    base = cs.composite(char, alpha, plate)
    longer = cs.composite(char, alpha, plate, shadow_length=2.5)
    assert longer["shadow"].sum() > base["shadow"].sum()
    contact = cs.composite(char, alpha, plate,
                           shadow_contact=2.0)
    assert contact["shadow"].max() >= base["shadow"].max()
    turned = cs.composite(char, alpha, plate,
                          shadow_direction=60)
    assert not np.allclose(turned["shadow"], base["shadow"])
    floored = cs.composite(char, alpha, plate, shadow_floor=0.15)
    assert not np.allclose(floored["shadow"], base["shadow"])
    coloured = cs.composite(char, alpha, plate,
                            shadow_color="#2244aa")
    assert np.abs(coloured["image"]
                  - base["image"]).mean() > 0.001
    soft = cs.composite(char, alpha, plate, shadow_softness=20)
    assert soft["shadow"].std() != base["shadow"].std()


def test_rig_drives_shadow_and_rim():
    char, alpha, plate = scene()
    left = cs.composite(
        char, alpha, plate,
        rig_light={"azimuth": 270, "elevation": 30,
                   "color": "#ffaa33", "intensity": 2.4,
                   "role": "key"})
    right = cs.composite(
        char, alpha, plate,
        rig_light={"azimuth": 90, "elevation": 30,
                   "color": "#33aaff", "intensity": 0.6,
                   "role": "key"})
    # Opposite key -> shadow mass flips sides.
    assert left["shadow"][:, :40].sum() != \
        right["shadow"][:, :40].sum()
    assert left["light"]["rig"]["color"] == "#ffaa33"
    # Stronger key -> darker shadow.
    assert left["shadow"].sum() > right["shadow"].sum()
    assert not np.allclose(left["image"], right["image"])


def test_colour_match_masked_stats():
    char, alpha, plate = scene()
    matched, report = cs.match_character_to_plate(
        char, alpha, plate, strength=0.8)
    # Masked mean is the character colour, not matte-black mix.
    assert report["character_mean"][0] > 0.7
    assert matched.shape == char.shape
    via_options = cs.composite(
        char, alpha, plate,
        options={"color_match": 0.8, "blend_screen": 0.3,
                 "shadow_length": 1.8, "shadow_contact": 1.5})
    plain = cs.composite(char, alpha, plate)
    assert not np.allclose(via_options["image"], plain["image"])
    opts = cs.validate_stage_options({"shadow_direction": 45})
    assert opts["shadow_direction"] == 45


def test_stage_api_and_renderer_wiring():
    api = read("amvfx", "desktop_api.py")
    for pin in ("shadow_length", "shadow_direction",
                "shadow_contact", "shadow_floor",
                "shadow_color", "rig_light"):
        assert pin in api, pin
    app = read("desktop", "renderer", "app.js")
    for pin in ("stage:shadowLength", "stage:shadowDirection",
                "stage:shadowContact", "stage:shadowFloor",
                "stage:colorMatch", "stage:blendScreen",
                "rigFollow", "rigKeyLight", "stageBody",
                "Shadow + rim follow Relight rig key"):
        assert pin in app, pin
