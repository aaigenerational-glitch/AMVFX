"""Tests for amvfx.second_background_animation — second-wash arc
sampling and Evaluation Time keys. The second wash sweeps WITH the
key (light_animation): right-to-left, against the first wash, so
the two washes cross each other while the back wash and the subject
lighting move the same way.
"""
import math

import pytest

from amvfx import (background_animation, light_animation, lighting,
                   path_animation, second_background_animation)


def test_arc_points_count_and_endpoints():
    pts = second_background_animation.bg2_arc_points()
    assert len(pts) == 6
    # Default: azimuth 180, elevation 20, arc 60, radius 5 — the arc
    # runs from az 210 (back-left, low) to az 150 (back-right, low),
    # right-to-left, behind the plate.
    r = 5.0
    for az_deg, p in ((210.0, pts[0]), (150.0, pts[-1])):
        exp = lighting.light_position(az_deg, 20.0)
        assert p == pytest.approx(tuple(v * r for v in exp))
    # Every point sits on the sphere of radius 5 at elevation 20,
    # BEHIND the plate (negative Z) — a back wash, not a second
    # front wash: it lights the floor pool in front of the plate
    # and the backs of the depth layers, not the plate's front faces.
    for p in pts:
        assert math.sqrt(sum(v * v for v in p)) == pytest.approx(5.0)
        assert p[1] == pytest.approx(5.0 * math.sin(math.radians(20.0)))
        assert p[2] < 0.0
    # Midpoint is the panel azimuth: the static second-wash position.
    mid = pts[len(pts) // 2 - 1] if len(pts) % 2 == 0 else pts[len(pts) // 2]
    assert mid == pytest.approx(
        tuple(v * 5.0 for v in lighting.light_position(180.0, 20.0)),
        abs=0.6)  # 6 steps: no exact midpoint sample, nearest is close


def test_arc_midpoint_exact_with_odd_steps():
    pts = second_background_animation.bg2_arc_points(steps=5)
    assert pts[2] == pytest.approx(
        tuple(v * 5.0 for v in lighting.light_position(180.0, 20.0)))


def test_arc_sweep_is_symmetric_around_the_second_wash():
    # Azimuths of the sampled points run +arc/2 -> -arc/2 around the
    # panel azimuth; the travel direction at each point is -position
    # (the light always shines at the plate centre).
    pts = second_background_animation.bg2_arc_points(
        azimuth_deg=180.0, elevation_deg=20.0, arc_degrees=90.0, steps=4)
    for p in pts:
        n = math.sqrt(sum(v * v for v in p))
        aim = tuple(-v / n for v in p)
        assert aim == pytest.approx(
            lighting.light_direction(
                math.degrees(math.atan2(p[0], p[2])) % 360.0, 20.0),
            abs=1e-9)


def test_bg2_sweeps_with_the_key():
    # Same centre, arc and steps: the second wash's points are the
    # key's points in the same order — the back wash and the subject
    # lighting move the same way.
    bg2 = second_background_animation.bg2_arc_points(
        azimuth_deg=180.0, elevation_deg=20.0, arc_degrees=60.0, steps=6)
    key = light_animation.light_arc_points(
        azimuth_deg=180.0, elevation_deg=20.0, arc_degrees=60.0, steps=6)
    assert len(bg2) == len(key)
    for b, k in zip(bg2, key):
        assert b == pytest.approx(k)


def test_bg2_sweeps_against_the_first_wash():
    # Same arc and steps, opposite centres: the second wash's points
    # are the first wash's points in reverse order, shifted half a
    # turn (x and z negated, y unchanged) — the two washes cross.
    bg2 = second_background_animation.bg2_arc_points()
    bg = background_animation.bg_arc_points()
    assert len(bg2) == len(bg)
    for s, f in zip(bg2, reversed(bg)):
        assert s == pytest.approx((-f[0], f[1], -f[2]))


def test_washes_cross():
    assert second_background_animation.washes_cross() is True


def test_custom_radius_and_elevation():
    pts = second_background_animation.bg2_arc_points(
        elevation_deg=45.0, radius=3.0)
    for p in pts:
        assert math.sqrt(sum(v * v for v in p)) == pytest.approx(3.0)
        assert p[1] == pytest.approx(3.0 * math.sin(math.radians(45.0)))


def test_defaults_are_the_classic_second_wash():
    # az 180 (behind the plate — the other side of the stage, the
    # second head of the background pair), el 20 (low, near floor
    # level), strength 1.0 (the same as the first wash — an even
    # pair, both heads delivering the same light).
    assert second_background_animation.DEFAULT_AZIMUTH == 180.0
    assert second_background_animation.DEFAULT_ELEVATION == 20.0
    assert second_background_animation.DEFAULT_STRENGTH == 1.0


def test_describe_calls_it_back():
    assert lighting.describe(180.0, 20.0) == "back, 20° above"


def test_default_keyframes():
    keys = second_background_animation.bg2_keyframes()
    assert keys == [(1, 0.0), (48, 48.0)]


def test_custom_start_and_length():
    keys = second_background_animation.bg2_keyframes(start_frame=25,
                                                     frames=24)
    assert keys == [(25, 0.0), (48, 24.0)]


def test_same_ramp_as_the_first_wash_key_fill_rim_camera_and_subject():
    # A second-wash move and a first-wash move with the same frame
    # count stay in step — the second-wash ramp must equal the
    # camera ramp.
    for start, frames in [(1, 48), (10, 30), (25, 24)]:
        assert second_background_animation.bg2_keyframes(start, frames) == \
            path_animation.path_keyframes(start, frames)
        for frame in (start, start + frames // 2, start + frames - 1):
            assert second_background_animation.bg2_eval_time_at(
                frame, start, frames) == pytest.approx(
                    path_animation.eval_time_at(frame, start, frames))


def test_eval_time_mid_move_is_linear():
    # start 1, frames 48: frame 25 is 24/47 of the way through.
    assert second_background_animation.bg2_eval_time_at(25) == \
        pytest.approx(48.0 * 24 / 47)
    assert second_background_animation.bg2_eval_time_at(1) == 0.0
    assert second_background_animation.bg2_eval_time_at(48) == 48.0


def test_eval_time_clamps_outside_the_move():
    assert second_background_animation.bg2_eval_time_at(0) == 0.0
    assert second_background_animation.bg2_eval_time_at(100) == 48.0


def test_keyframe_frames_are_ints():
    for frame, _ in second_background_animation.bg2_keyframes(
            start_frame=10, frames=30):
        assert isinstance(frame, int)


def test_validation():
    with pytest.raises(ValueError):
        second_background_animation.bg2_arc_points(arc_degrees=0.0)
    with pytest.raises(ValueError):
        second_background_animation.bg2_arc_points(arc_degrees=181.0)
    with pytest.raises(ValueError):
        second_background_animation.bg2_arc_points(steps=1)
    with pytest.raises(ValueError):
        second_background_animation.bg2_arc_points(radius=0.0)
    with pytest.raises(ValueError):
        second_background_animation.bg2_arc_points(azimuth_deg=361.0)
    with pytest.raises(ValueError):
        second_background_animation.bg2_arc_points(elevation_deg=91.0)
    with pytest.raises(ValueError):
        second_background_animation.bg2_keyframes(frames=1)
    with pytest.raises(ValueError):
        second_background_animation.bg2_keyframes(start_frame=0)
