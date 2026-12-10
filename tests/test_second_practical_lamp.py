"""Tests for amvfx.second_practical_lamp — the second visible
practical lamp's floor position, part dimensions and bulb colour.
The lamp stands on the ground plane behind the plate, at the second
background wash's azimuth by default, so the back wash has a visible
source in frame — the pair to the first lamp, which motivates the
front wash from the other side.
"""
import math

import pytest

from amvfx import practical_lamp, second_practical_lamp


def test_default_position_is_on_the_floor_behind():
    # Default: azimuth 180 (directly behind the plate), distance
    # 2.5 — on the floor (y = -1, the ground plane's height),
    # behind the plate (negative Z), centred across.
    assert second_practical_lamp.practical2_position() == pytest.approx(
        (0.0, -1.0, -2.5))


def test_position_follows_the_azimuth_compass():
    # Same compass as amvfx/lighting.py: 0 = front (+Z), 90 = right
    # (+X), 180 = behind (-Z), 270 = left (-X) — always on the floor.
    for az_deg, exp in ((0.0, (0.0, -1.0, 2.5)),
                        (90.0, (2.5, -1.0, 0.0)),
                        (180.0, (0.0, -1.0, -2.5)),
                        (270.0, (-2.5, -1.0, 0.0))):
        assert second_practical_lamp.practical2_position(az_deg) \
            == pytest.approx(exp)


def test_position_distance_and_floor():
    p = second_practical_lamp.practical2_position(225.0, 4.0)
    assert p[1] == pytest.approx(-1.0)  # on the floor, whatever the angle
    assert math.hypot(p[0], p[2]) == pytest.approx(4.0)
    assert p == pytest.approx((4.0 * math.sin(math.radians(225.0)), -1.0,
                               4.0 * math.cos(math.radians(225.0))))
    # A custom floor height is honoured (the ground plane is -1 by
    # default, but the function does not hard-code it).
    assert second_practical_lamp.practical2_position(180.0, 2.5,
                                                     floor_y=-0.5)[1] \
        == pytest.approx(-0.5)


def test_lamp2_parts_are_the_first_lamps_parts():
    # The two lamps are the same lamp, built twice: same parts,
    # same proportions, same scaling with height.
    assert second_practical_lamp.lamp2_parts() == \
        practical_lamp.lamp_parts()
    assert second_practical_lamp.lamp2_parts(1.8) == \
        practical_lamp.lamp_parts(1.8)


def test_defaults_are_a_floor_lamp_not_a_streetlight():
    # 0.9 tall against a 2-unit plate, 2.5 out on a floor 4 deep by
    # default, ~2 W — about an 800 lm LED bulb (Blender manual's
    # "Power of Lights" table: 800 lm LED = 2.1 W) — the first
    # lamp's equal, not a main and a spare.
    assert second_practical_lamp.DEFAULT_HEIGHT == pytest.approx(0.9)
    assert second_practical_lamp.DEFAULT_DISTANCE == pytest.approx(2.5)
    assert second_practical_lamp.DEFAULT_STRENGTH == pytest.approx(2.0)
    assert second_practical_lamp.DEFAULT_AZIMUTH == pytest.approx(180.0)


def test_bulb_is_the_same_warm_tungsten():
    # ~2700 K domestic tungsten, the same warm bulb as the first
    # lamp: the two lamps are the same kind of fixture in the same
    # room (the wash gels are planning colours for the Suns, not
    # the lamps' bulbs).
    assert second_practical_lamp.bulb_color() == \
        practical_lamp.bulb_color()
    r, g, b, a = second_practical_lamp.bulb_color()
    assert r == pytest.approx(1.0)
    assert 0.6 < g < 0.7
    assert 0.3 < b < 0.4
    assert a == pytest.approx(1.0)


def test_bulb_color_for_gel_matches_first_lamp():
    # The second lamp takes gels from the same table as the first,
    # so the two lamps can hold different gels — the pair is only
    # independent if both lamps read the same table.
    for gel in ("tungsten", "cool", "none", "magenta"):
        assert second_practical_lamp.bulb_color_for_gel(gel) == \
            pytest.approx(practical_lamp.bulb_color_for_gel(gel))
    assert second_practical_lamp.bulb_color_for_gel() == pytest.approx(
        second_practical_lamp.bulb_color())


def test_lamp2_motivates_the_second_wash():
    # At the defaults the second lamp stands at the second wash's
    # centre azimuth, behind the plate, while the first lamp stands
    # at the first wash's centre azimuth in front of it — the pair
    # straddles the plate the way the two washes straddle the
    # backdrop.
    assert second_practical_lamp.lamp2_motivates_wash2()
    # A lamp moved to the front no longer motivates the back wash.
    assert not second_practical_lamp.lamp2_motivates_wash2(0.0)
    # A lamp at the wrong azimuth does not motivate it either.
    assert not second_practical_lamp.lamp2_motivates_wash2(90.0)


def test_the_two_lamps_straddle_the_plate():
    # The pair is symmetric about the plate: same distance out,
    # opposite sides — front lamp z > 0, back lamp z < 0.
    first = practical_lamp.practical_position()
    second = second_practical_lamp.practical2_position()
    assert first[2] > 0.0 and second[2] < 0.0
    assert abs(first[2] + second[2]) < 1e-9
    assert math.hypot(first[0], first[2]) == pytest.approx(
        math.hypot(second[0], second[2]))


def test_validation_rejects_bad_inputs():
    with pytest.raises(ValueError):
        second_practical_lamp.practical2_position(361.0)
    with pytest.raises(ValueError):
        second_practical_lamp.practical2_position(180.0, 0.0)
    with pytest.raises(ValueError):
        second_practical_lamp.practical2_position(180.0, 11.0)
    with pytest.raises(ValueError):
        second_practical_lamp.lamp2_parts(0.2)
    with pytest.raises(ValueError):
        second_practical_lamp.lamp2_parts(2.5)
