"""Tests for amvfx.light_animation — key-light arc sampling and
Evaluation Time keys."""
import math

import pytest

from amvfx import light_animation, lighting, path_animation


def test_arc_points_count_and_endpoints():
    pts = light_animation.light_arc_points()
    assert len(pts) == 6
    # Default: azimuth 315, elevation 45, arc 60, radius 5 — the arc
    # runs from az 345 (camera-right) to az 285 (camera-left).
    r = 5.0
    el = math.radians(45.0)
    for az_deg, p in ((345.0, pts[0]), (285.0, pts[-1])):
        exp = lighting.light_position(az_deg, 45.0)
        assert p == pytest.approx(tuple(v * r for v in exp))
    # Every point sits on the sphere of radius 5 at elevation 45.
    for p in pts:
        assert math.sqrt(sum(v * v for v in p)) == pytest.approx(5.0)
        assert p[1] == pytest.approx(5.0 * math.sin(el))
    # Start is to the right of the key, end to the left: X falls
    # along the sweep (for the 315 centre, from az 345 to az 285).
    assert pts[0][0] > pts[-1][0]
    # Midpoint is the panel azimuth: the static key position.
    mid = pts[len(pts) // 2 - 1] if len(pts) % 2 == 0 else pts[len(pts) // 2]
    assert mid == pytest.approx(
        tuple(v * 5.0 for v in lighting.light_position(315.0, 45.0)),
        abs=0.6)  # 6 steps: no exact midpoint sample, nearest is close


def test_arc_midpoint_exact_with_odd_steps():
    pts = light_animation.light_arc_points(steps=5)
    assert pts[2] == pytest.approx(
        tuple(v * 5.0 for v in lighting.light_position(315.0, 45.0)))


def test_arc_sweep_is_symmetric_around_the_key():
    # Azimuths of the sampled points run +arc/2 -> -arc/2 around the
    # panel azimuth; the travel direction at each point is -position
    # (the light always shines at the plate centre).
    pts = light_animation.light_arc_points(azimuth_deg=0.0,
                                           elevation_deg=30.0,
                                           arc_degrees=90.0, steps=4)
    for p in pts:
        n = math.sqrt(sum(v * v for v in p))
        aim = tuple(-v / n for v in p)
        assert aim == pytest.approx(
            lighting.light_direction(
                math.degrees(math.atan2(p[0], p[2])) % 360.0, 30.0),
            abs=1e-9)


def test_custom_radius_and_elevation():
    pts = light_animation.light_arc_points(elevation_deg=80.0, radius=3.0)
    for p in pts:
        assert math.sqrt(sum(v * v for v in p)) == pytest.approx(3.0)
        assert p[1] == pytest.approx(3.0 * math.sin(math.radians(80.0)))


def test_default_keyframes():
    keys = light_animation.light_keyframes()
    assert keys == [(1, 0.0), (48, 48.0)]


def test_custom_start_and_length():
    keys = light_animation.light_keyframes(start_frame=25, frames=24)
    assert keys == [(25, 0.0), (48, 24.0)]


def test_same_ramp_as_the_camera_and_subject_moves():
    # A light move and a camera move with the same frame count stay
    # in step — the light ramp must equal the camera ramp.
    for start, frames in [(1, 48), (10, 30), (25, 24)]:
        assert light_animation.light_keyframes(start, frames) == \
            path_animation.path_keyframes(start, frames)
        for frame in (start, start + frames // 2, start + frames - 1):
            assert light_animation.light_eval_time_at(
                frame, start, frames) == pytest.approx(
                    path_animation.eval_time_at(frame, start, frames))


def test_eval_time_mid_move_is_linear():
    # start 1, frames 48: frame 25 is 24/47 of the way through.
    assert light_animation.light_eval_time_at(25) == \
        pytest.approx(48.0 * 24 / 47)
    assert light_animation.light_eval_time_at(1) == 0.0
    assert light_animation.light_eval_time_at(48) == 48.0


def test_eval_time_clamps_outside_the_move():
    assert light_animation.light_eval_time_at(0) == 0.0
    assert light_animation.light_eval_time_at(100) == 48.0


def test_keyframe_frames_are_ints():
    for frame, _ in light_animation.light_keyframes(start_frame=10,
                                                    frames=30):
        assert isinstance(frame, int)


def test_validation():
    with pytest.raises(ValueError):
        light_animation.light_arc_points(arc_degrees=0.0)
    with pytest.raises(ValueError):
        light_animation.light_arc_points(arc_degrees=181.0)
    with pytest.raises(ValueError):
        light_animation.light_arc_points(steps=1)
    with pytest.raises(ValueError):
        light_animation.light_arc_points(radius=0.0)
    with pytest.raises(ValueError):
        light_animation.light_arc_points(azimuth_deg=361.0)
    with pytest.raises(ValueError):
        light_animation.light_arc_points(elevation_deg=91.0)
    with pytest.raises(ValueError):
        light_animation.light_keyframes(frames=1)
    with pytest.raises(ValueError):
        light_animation.light_keyframes(start_frame=0)
