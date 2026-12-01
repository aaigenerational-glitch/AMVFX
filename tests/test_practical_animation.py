"""Tests for amvfx.practical_animation — practical-lamp arc
sampling and Evaluation Time keys. The lamp sweeps WITH the
background wash (background_animation): left-to-right, against the
key, on the floor at its own distance, so the visible source
travels with the light it motivates.
"""
import math

import pytest

from amvfx import (background_animation, light_animation,
                   path_animation, practical_animation, practical_lamp)


def test_arc_points_count_and_endpoints():
    pts = practical_animation.practical_arc_points()
    assert len(pts) == 6
    # Default: azimuth 0, distance 2.5, arc 60, floor y -1 — the arc
    # runs from az 330 (front-left, on the floor) to az 30
    # (front-right, on the floor), crossing the 0/360 seam.
    for az_deg, p in ((330.0, pts[0]), (30.0, pts[-1])):
        assert p == pytest.approx(
            practical_lamp.practical_position(az_deg, 2.5))
    # Every point sits on the floor (y = -1) at the panel distance,
    # in FRONT of the plate (positive Z) — a lamp walking the floor
    # in front of the plate, not a light in the air.
    for p in pts:
        assert p[1] == -1.0
        assert math.hypot(p[0], p[2]) == pytest.approx(2.5)
        assert p[2] > 0.0
    # Midpoint is the panel azimuth: where the static lamp stands.
    mid = pts[len(pts) // 2 - 1] if len(pts) % 2 == 0 else pts[len(pts) // 2]
    assert mid == pytest.approx(practical_lamp.practical_position(0.0, 2.5),
                                abs=0.6)  # 6 steps: no exact midpoint


def test_arc_midpoint_exact_with_odd_steps():
    pts = practical_animation.practical_arc_points(steps=5)
    assert pts[2] == pytest.approx(
        practical_lamp.practical_position(0.0, 2.5))


def test_lamp_travels_with_the_wash():
    # Same centre, arc and steps: the lamp's azimuth at every step
    # equals the background wash's azimuth — the two travel
    # together, against the key — even though the radii differ
    # (the wash rides at 5.0, the lamp walks the floor at 2.5).
    assert practical_animation.lamp_travels_with_the_wash()
    assert practical_animation.lamp_travels_with_the_wash(
        azimuth_deg=180.0, distance=3.0, arc_degrees=90.0, steps=4)
    assert practical_animation.lamp_travels_with_the_wash(
        azimuth_deg=350.0, distance=2.5, arc_degrees=60.0, steps=6)


def test_lamp_sweeps_against_the_key():
    # Same centre, arc and steps: the lamp's points are the key
    # light's points in reverse order (azimuth-wise) — the lamp
    # moves against the key, with the wash and the fill.
    lamp = practical_animation.practical_arc_points(
        azimuth_deg=0.0, distance=2.5, arc_degrees=60.0, steps=6)
    key = light_animation.light_arc_points(azimuth_deg=0.0,
                                           elevation_deg=20.0,
                                           arc_degrees=60.0, steps=6)
    lamp_az = [math.degrees(math.atan2(p[0], p[2])) % 360.0 for p in lamp]
    key_az = [math.degrees(math.atan2(p[0], p[2])) % 360.0 for p in key]
    assert lamp_az == pytest.approx(list(reversed(key_az)))


def test_lamp_arc_matches_wash_arc_azimuth_for_azimuth():
    # Step by step, the lamp and the wash share an azimuth — the
    # source is never left behind by the light it motivates.
    lamp = practical_animation.practical_arc_points(steps=6)
    wash = background_animation.bg_arc_points(steps=6)
    for (lx, _, lz), (wx, _, wz) in zip(lamp, wash):
        lamp_az = math.degrees(math.atan2(lx, lz)) % 360.0
        wash_az = math.degrees(math.atan2(wx, wz)) % 360.0
        assert lamp_az == pytest.approx(wash_az)


def test_custom_distance_and_arc():
    pts = practical_animation.practical_arc_points(distance=4.0,
                                                   arc_degrees=90.0)
    for p in pts:
        assert math.hypot(p[0], p[2]) == pytest.approx(4.0)
        assert p[1] == -1.0
    # 90-degree arc centred on 0: starts at 315, ends at 45.
    assert pts[0] == pytest.approx(
        practical_lamp.practical_position(315.0, 4.0))
    assert pts[-1] == pytest.approx(
        practical_lamp.practical_position(45.0, 4.0))


def test_defaults_are_the_floor_lamp():
    # az 0 (straight in front, camera side — where the wash comes
    # from), distance 2.5 (on the floor in front of the plate,
    # inside the ground plane's default depth of 4.0), arc 60 (the
    # same default sweep as the four lights).
    assert practical_animation.DEFAULT_AZIMUTH == 0.0
    assert practical_animation.DEFAULT_DISTANCE == 2.5
    assert practical_animation.DEFAULT_ARC_DEGREES == 60.0


def test_default_keyframes():
    keys = practical_animation.practical_keyframes()
    assert keys == [(1, 0.0), (48, 48.0)]


def test_custom_start_and_length():
    keys = practical_animation.practical_keyframes(start_frame=25,
                                                   frames=24)
    assert keys == [(25, 0.0), (48, 24.0)]


def test_same_ramp_as_the_wash_key_fill_rim_camera_and_subject():
    # A lamp move and a wash move with the same frame count stay in
    # step — the lamp ramp must equal the camera ramp.
    for start, frames in [(1, 48), (10, 30), (25, 24)]:
        assert practical_animation.practical_keyframes(start, frames) == \
            path_animation.path_keyframes(start, frames)
        for frame in (start, start + frames // 2, start + frames - 1):
            assert practical_animation.practical_eval_time_at(
                frame, start, frames) == pytest.approx(
                    path_animation.eval_time_at(frame, start, frames))


def test_eval_time_mid_move_is_linear():
    # start 1, frames 48: frame 25 is 24/47 of the way through.
    assert practical_animation.practical_eval_time_at(25) == \
        pytest.approx(48.0 * 24 / 47)
    assert practical_animation.practical_eval_time_at(1) == 0.0
    assert practical_animation.practical_eval_time_at(48) == 48.0


def test_eval_time_clamps_outside_the_move():
    assert practical_animation.practical_eval_time_at(0) == 0.0
    assert practical_animation.practical_eval_time_at(100) == 48.0


def test_keyframe_frames_are_ints():
    for frame, _ in practical_animation.practical_keyframes(
            start_frame=10, frames=30):
        assert isinstance(frame, int)


def test_validation():
    with pytest.raises(ValueError):
        practical_animation.practical_arc_points(arc_degrees=0.0)
    with pytest.raises(ValueError):
        practical_animation.practical_arc_points(arc_degrees=181.0)
    with pytest.raises(ValueError):
        practical_animation.practical_arc_points(steps=1)
    with pytest.raises(ValueError):
        practical_animation.practical_arc_points(distance=0.0)
    with pytest.raises(ValueError):
        practical_animation.practical_arc_points(distance=11.0)
    with pytest.raises(ValueError):
        practical_animation.practical_arc_points(azimuth_deg=361.0)
    with pytest.raises(ValueError):
        practical_animation.practical_keyframes(frames=1)
    with pytest.raises(ValueError):
        practical_animation.practical_keyframes(start_frame=0)
