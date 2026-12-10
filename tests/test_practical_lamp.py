"""Tests for amvfx.practical_lamp — the visible practical lamp's
floor position, part dimensions and bulb colour. The lamp stands on
the ground plane in front of the plate, at the background light's
azimuth by default, so the wash has a visible source in frame.
"""
import math

import pytest

from amvfx import practical_lamp


def test_default_position_is_on_the_floor_in_front():
    # Default: azimuth 0 (straight in front, camera side), distance
    # 2.5 — on the floor (y = -1, the ground plane's height), in
    # front of the plate (positive Z), centred across.
    assert practical_lamp.practical_position() == pytest.approx(
        (0.0, -1.0, 2.5))


def test_position_follows_the_azimuth_compass():
    # Same compass as amvfx/lighting.py: 0 = front (+Z), 90 = right
    # (+X), 180 = behind (-Z), 270 = left (-X) — always on the floor.
    for az_deg, exp in ((0.0, (0.0, -1.0, 2.5)),
                        (90.0, (2.5, -1.0, 0.0)),
                        (180.0, (0.0, -1.0, -2.5)),
                        (270.0, (-2.5, -1.0, 0.0))):
        assert practical_lamp.practical_position(az_deg) == pytest.approx(
            exp)


def test_position_distance_and_floor():
    p = practical_lamp.practical_position(45.0, 4.0)
    assert p[1] == pytest.approx(-1.0)  # on the floor, whatever the angle
    assert math.hypot(p[0], p[2]) == pytest.approx(4.0)
    assert p == pytest.approx((4.0 * math.sin(math.radians(45.0)), -1.0,
                               4.0 * math.cos(math.radians(45.0))))
    # A custom floor height is honoured (the ground plane is -1 by
    # default, but the function does not hard-code it).
    assert practical_lamp.practical_position(0.0, 2.5, floor_y=-0.5)[1] \
        == pytest.approx(-0.5)


def test_lamp_parts_scale_with_height_and_stack():
    parts = practical_lamp.lamp_parts()
    # The parts stack without gaps or overlaps: base on the floor,
    # stand from the base to the shade, shade on top, bulb mid-shade.
    assert parts["base_y"] == pytest.approx(parts["base_height"] / 2.0)
    assert parts["stand_y"] - parts["stand_height"] / 2.0 == pytest.approx(
        parts["base_height"])
    assert parts["stand_y"] + parts["stand_height"] / 2.0 == pytest.approx(
        parts["shade_y"] - parts["shade_height"] / 2.0)
    assert parts["bulb_y"] == pytest.approx(parts["shade_y"])
    assert parts["shade_y"] + parts["shade_height"] / 2.0 == pytest.approx(
        0.9)
    # The shade is wider at the bottom than the top, like a real
    # lampshade, and the bulb fits inside it.
    assert parts["shade_bottom_radius"] > parts["shade_top_radius"]
    assert parts["bulb_radius"] < parts["shade_top_radius"]
    assert parts["base_radius"] > parts["stand_radius"]


def test_lamp_parts_double_height_doubles_everything():
    small = practical_lamp.lamp_parts(0.9)
    tall = practical_lamp.lamp_parts(1.8)
    for key in small:
        assert tall[key] == pytest.approx(2.0 * small[key])


def test_defaults_are_a_floor_lamp_not_a_streetlight():
    # 0.9 tall against a 2-unit plate, 2.5 out on a floor 4 deep by
    # default, ~2 W — about an 800 lm LED bulb (Blender manual's
    # "Power of Lights" table: 800 lm LED = 2.1 W).
    assert practical_lamp.DEFAULT_HEIGHT == pytest.approx(0.9)
    assert practical_lamp.DEFAULT_DISTANCE == pytest.approx(2.5)
    assert practical_lamp.DEFAULT_STRENGTH == pytest.approx(2.0)
    assert practical_lamp.DEFAULT_AZIMUTH == pytest.approx(0.0)


def test_bulb_is_warm_tungsten():
    # ~2700 K domestic tungsten: full red, about two-thirds green,
    # about a third blue — warm, not white, not orange.
    r, g, b, a = practical_lamp.bulb_color()
    assert r == pytest.approx(1.0)
    assert 0.6 < g < 0.7
    assert 0.3 < b < 0.4
    assert a == pytest.approx(1.0)


def test_bulb_color_for_gel():
    # The default gel is the warm bulb the lamp already had, so the
    # default look is unchanged; any other gel recolours the bulb
    # AND its Point light together (the add-on reads the same value
    # for both), and "none" is a plain white bulb.
    assert practical_lamp.bulb_color_for_gel() == pytest.approx(
        practical_lamp.bulb_color())
    assert practical_lamp.bulb_color_for_gel("tungsten") == pytest.approx(
        (1.0, 0.65, 0.35, 1.0))
    assert practical_lamp.bulb_color_for_gel("cool") == pytest.approx(
        (0.65, 0.82, 1.00, 1.0))
    assert practical_lamp.bulb_color_for_gel("none") == pytest.approx(
        (1.0, 1.0, 1.0, 1.0))
    assert practical_lamp.bulb_color_for_gel("red") == pytest.approx(
        (1.00, 0.12, 0.08, 1.0))
    with pytest.raises(ValueError, match="unknown gel"):
        practical_lamp.bulb_color_for_gel("chartreuse")


def test_validation_rejects_bad_inputs():
    with pytest.raises(ValueError):
        practical_lamp.practical_position(361.0)
    with pytest.raises(ValueError):
        practical_lamp.practical_position(0.0, 0.0)
    with pytest.raises(ValueError):
        practical_lamp.practical_position(0.0, 11.0)
    with pytest.raises(ValueError):
        practical_lamp.lamp_parts(0.2)
    with pytest.raises(ValueError):
        practical_lamp.lamp_parts(2.5)
