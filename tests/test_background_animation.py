"""Tests for amvfx.background_animation — background-light arc
sampling and Evaluation Time keys. The background light sweeps
WITH the fill (fill_animation): left-to-right, against the key,
so the backdrop wash travels against the subject lighting.
"""
import math

import pytest

from amvfx import (background_animation, fill_animation,
                   light_animation, lighting, path_animation)


def test_arc_points_count_and_endpoints():
    pts = background_animation.bg_arc_points()
    assert len(pts) == 6
    # Default: azimuth 0, elevation 20, arc 60, radius 5 — the arc
    # runs from az 330 (front-left, low) to az 30 (front-right, low),
    # crossing the 0/360 seam.
    r = 5.0
    for az_deg, p in ((330.0, pts[0]), (30.0, pts[-1])):
        exp = lighting.light_position(az_deg, 20.0)
        assert p == pytest.approx(tuple(v * r for v in exp))
    # Every point sits on the sphere of radius 5 at elevation 20,
    # in FRONT of the plate (positive Z) — a wash aimed at the
    # backdrop the camera sees, not a back light.
    for p in pts:
        assert math.sqrt(sum(v * v for v in p)) == pytest.approx(5.0)
        assert p[1] == pytest.approx(5.0 * math.sin(math.radians(20.0)))
        assert p[2] > 0.0
    # Midpoint is the panel azimuth: the static background position.
    mid = pts[len(pts) // 2 - 1] if len(pts) % 2 == 0 else pts[len(pts) // 2]
    assert mid == pytest.approx(
        tuple(v * 5.0 for v in lighting.light_position(0.0, 20.0)),
        abs=0.6)  # 6 steps: no exact midpoint sample, nearest is close


def test_arc_midpoint_exact_with_odd_steps():
    pts = background_animation.bg_arc_points(steps=5)
    assert pts[2] == pytest.approx(
        tuple(v * 5.0 for v in lighting.light_position(0.0, 20.0)))


def test_arc_sweep_is_symmetric_around_the_background():
    # Azimuths of the sampled points run -arc/2 -> +arc/2 around the
    # panel azimuth; the travel direction at each point is -position
    # (the light always shines at the plate centre).
    pts = background_animation.bg_arc_points(azimuth_deg=180.0,
                                             elevation_deg=20.0,
                                             arc_degrees=90.0, steps=4)
    for p in pts:
        n = math.sqrt(sum(v * v for v in p))
        aim = tuple(-v / n for v in p)
        assert aim == pytest.approx(
            lighting.light_direction(
                math.degrees(math.atan2(p[0], p[2])) % 360.0, 20.0),
            abs=1e-9)


def test_bg_sweeps_with_the_fill():
    # Same centre, arc and steps: the background light's points are
    # the fill's points in the same order — the two lights travel
    # together, against the key.
    bg = background_animation.bg_arc_points(azimuth_deg=0.0,
                                            elevation_deg=20.0,
                                            arc_degrees=60.0, steps=6)
    fill = fill_animation.fill_arc_points(azimuth_deg=0.0,
                                          elevation_deg=20.0,
                                          arc_degrees=60.0, steps=6)
    assert len(bg) == len(fill)
    for b, f in zip(bg, fill):
        assert b == pytest.approx(f)


def test_bg_sweeps_against_the_key():
    # Same centre, arc and steps: the background light's points are
    # the key's points in reverse order — the wash moves against
    # the key.
    bg = background_animation.bg_arc_points(azimuth_deg=0.0,
                                            elevation_deg=20.0,
                                            arc_degrees=60.0, steps=6)
    key = light_animation.light_arc_points(azimuth_deg=0.0,
                                           elevation_deg=20.0,
                                           arc_degrees=60.0, steps=6)
    assert len(bg) == len(key)
    for b, k in zip(bg, reversed(key)):
        assert b == pytest.approx(k)


def test_custom_radius_and_elevation():
    pts = background_animation.bg_arc_points(elevation_deg=45.0,
                                             radius=3.0)
    for p in pts:
        assert math.sqrt(sum(v * v for v in p)) == pytest.approx(3.0)
        assert p[1] == pytest.approx(3.0 * math.sin(math.radians(45.0)))


def test_defaults_are_the_classic_background_wash():
    # az 0 (straight in front, camera side — a wash aimed at the
    # backdrop the camera sees), el 20 (low, near floor level),
    # strength 1.0 (a third of the key's 3.0 — lifts the backdrop
    # without competing with the subject lighting).
    assert background_animation.DEFAULT_AZIMUTH == 0.0
    assert background_animation.DEFAULT_ELEVATION == 20.0
    assert background_animation.DEFAULT_STRENGTH == 1.0


def test_describe_calls_it_front():
    assert lighting.describe(0.0, 20.0) == "front, 20° above"


def test_default_keyframes():
    keys = background_animation.bg_keyframes()
    assert keys == [(1, 0.0), (48, 48.0)]


def test_custom_start_and_length():
    keys = background_animation.bg_keyframes(start_frame=25, frames=24)
    assert keys == [(25, 0.0), (48, 24.0)]


def test_same_ramp_as_the_key_fill_rim_camera_and_subject_moves():
    # A background move and a key move with the same frame count
    # stay in step — the background ramp must equal the camera ramp.
    for start, frames in [(1, 48), (10, 30), (25, 24)]:
        assert background_animation.bg_keyframes(start, frames) == \
            path_animation.path_keyframes(start, frames)
        for frame in (start, start + frames // 2, start + frames - 1):
            assert background_animation.bg_eval_time_at(
                frame, start, frames) == pytest.approx(
                    path_animation.eval_time_at(frame, start, frames))


def test_eval_time_mid_move_is_linear():
    # start 1, frames 48: frame 25 is 24/47 of the way through.
    assert background_animation.bg_eval_time_at(25) == \
        pytest.approx(48.0 * 24 / 47)
    assert background_animation.bg_eval_time_at(1) == 0.0
    assert background_animation.bg_eval_time_at(48) == 48.0


def test_eval_time_clamps_outside_the_move():
    assert background_animation.bg_eval_time_at(0) == 0.0
    assert background_animation.bg_eval_time_at(100) == 48.0


def test_keyframe_frames_are_ints():
    for frame, _ in background_animation.bg_keyframes(start_frame=10,
                                                      frames=30):
        assert isinstance(frame, int)


def test_validation():
    with pytest.raises(ValueError):
        background_animation.bg_arc_points(arc_degrees=0.0)
    with pytest.raises(ValueError):
        background_animation.bg_arc_points(arc_degrees=181.0)
    with pytest.raises(ValueError):
        background_animation.bg_arc_points(steps=1)
    with pytest.raises(ValueError):
        background_animation.bg_arc_points(radius=0.0)
    with pytest.raises(ValueError):
        background_animation.bg_arc_points(azimuth_deg=361.0)
    with pytest.raises(ValueError):
        background_animation.bg_arc_points(elevation_deg=91.0)
    with pytest.raises(ValueError):
        background_animation.bg_keyframes(frames=1)
    with pytest.raises(ValueError):
        background_animation.bg_keyframes(start_frame=0)
