"""Tests for amvfx.rim_animation — back/rim-light arc sampling and
Evaluation Time keys. The rim sweeps WITH the key (light_animation):
right-to-left, so the edge light stays on the key side while the fill
moves against both.
"""
import math

import pytest

from amvfx import fill_animation, light_animation, lighting, path_animation, rim_animation


def test_arc_points_count_and_endpoints():
    pts = rim_animation.rim_arc_points()
    assert len(pts) == 6
    # Default: azimuth 225, elevation 45, arc 60, radius 5 — the arc
    # runs from az 255 (back-left, more to the left) to az 195
    # (back-right, behind the plate).
    r = 5.0
    for az_deg, p in ((255.0, pts[0]), (195.0, pts[-1])):
        exp = lighting.light_position(az_deg, 45.0)
        assert p == pytest.approx(tuple(v * r for v in exp))
    # Every point sits on the sphere of radius 5 at elevation 45,
    # behind the plate (negative Z) — a back light, not a front one.
    for p in pts:
        assert math.sqrt(sum(v * v for v in p)) == pytest.approx(5.0)
        assert p[1] == pytest.approx(5.0 * math.sin(math.radians(45.0)))
        assert p[2] < 0.0
    # Midpoint is the panel azimuth: the static rim position.
    mid = pts[len(pts) // 2 - 1] if len(pts) % 2 == 0 else pts[len(pts) // 2]
    assert mid == pytest.approx(
        tuple(v * 5.0 for v in lighting.light_position(225.0, 45.0)),
        abs=0.6)  # 6 steps: no exact midpoint sample, nearest is close


def test_arc_midpoint_exact_with_odd_steps():
    pts = rim_animation.rim_arc_points(steps=5)
    assert pts[2] == pytest.approx(
        tuple(v * 5.0 for v in lighting.light_position(225.0, 45.0)))


def test_arc_sweep_is_symmetric_around_the_rim():
    # Azimuths of the sampled points run +arc/2 -> -arc/2 around the
    # panel azimuth; the travel direction at each point is -position
    # (the light always shines at the plate centre).
    pts = rim_animation.rim_arc_points(azimuth_deg=180.0,
                                       elevation_deg=45.0,
                                       arc_degrees=90.0, steps=4)
    for p in pts:
        n = math.sqrt(sum(v * v for v in p))
        aim = tuple(-v / n for v in p)
        assert aim == pytest.approx(
            lighting.light_direction(
                math.degrees(math.atan2(p[0], p[2])) % 360.0, 45.0),
            abs=1e-9)


def test_rim_sweeps_with_the_key():
    # Same centre, arc and steps: the rim's points are the key's
    # points in the same order — the two lights travel together, so
    # the edge light stays on the key side.
    rim = rim_animation.rim_arc_points(azimuth_deg=225.0,
                                       elevation_deg=45.0,
                                       arc_degrees=60.0, steps=6)
    key = light_animation.light_arc_points(azimuth_deg=225.0,
                                           elevation_deg=45.0,
                                           arc_degrees=60.0, steps=6)
    assert len(rim) == len(key)
    for r, k in zip(rim, key):
        assert r == pytest.approx(k)


def test_rim_sweeps_against_the_fill():
    # Same centre, arc and steps: the rim's points are the fill's
    # points in reverse order — the fill moves against both.
    rim = rim_animation.rim_arc_points(azimuth_deg=225.0,
                                       elevation_deg=45.0,
                                       arc_degrees=60.0, steps=6)
    fill = fill_animation.fill_arc_points(azimuth_deg=225.0,
                                          elevation_deg=45.0,
                                          arc_degrees=60.0, steps=6)
    assert len(rim) == len(fill)
    for r, f in zip(rim, reversed(fill)):
        assert r == pytest.approx(f)


def test_custom_radius_and_elevation():
    pts = rim_animation.rim_arc_points(elevation_deg=80.0, radius=3.0)
    for p in pts:
        assert math.sqrt(sum(v * v for v in p)) == pytest.approx(3.0)
        assert p[1] == pytest.approx(3.0 * math.sin(math.radians(80.0)))


def test_defaults_are_the_classic_rim():
    # az 225 (back-left, same side as the 315 key — Campus
    # Technology's explicit angle), el 45 (above head height),
    # strength 1.5 (half the key's 3.0 — the back-light starting
    # level the guides agree on).
    assert rim_animation.DEFAULT_AZIMUTH == 225.0
    assert rim_animation.DEFAULT_ELEVATION == 45.0
    assert rim_animation.DEFAULT_STRENGTH == 1.5


def test_describe_calls_it_back_left():
    assert lighting.describe(225.0, 45.0) == "back-left, 45° above"


def test_default_keyframes():
    keys = rim_animation.rim_keyframes()
    assert keys == [(1, 0.0), (48, 48.0)]


def test_custom_start_and_length():
    keys = rim_animation.rim_keyframes(start_frame=25, frames=24)
    assert keys == [(25, 0.0), (48, 24.0)]


def test_same_ramp_as_the_key_fill_camera_and_subject_moves():
    # A rim move and a key move with the same frame count stay in
    # step — the rim ramp must equal the camera ramp.
    for start, frames in [(1, 48), (10, 30), (25, 24)]:
        assert rim_animation.rim_keyframes(start, frames) == \
            path_animation.path_keyframes(start, frames)
        for frame in (start, start + frames // 2, start + frames - 1):
            assert rim_animation.rim_eval_time_at(
                frame, start, frames) == pytest.approx(
                    path_animation.eval_time_at(frame, start, frames))


def test_eval_time_mid_move_is_linear():
    # start 1, frames 48: frame 25 is 24/47 of the way through.
    assert rim_animation.rim_eval_time_at(25) == \
        pytest.approx(48.0 * 24 / 47)
    assert rim_animation.rim_eval_time_at(1) == 0.0
    assert rim_animation.rim_eval_time_at(48) == 48.0


def test_eval_time_clamps_outside_the_move():
    assert rim_animation.rim_eval_time_at(0) == 0.0
    assert rim_animation.rim_eval_time_at(100) == 48.0


def test_keyframe_frames_are_ints():
    for frame, _ in rim_animation.rim_keyframes(start_frame=10,
                                                frames=30):
        assert isinstance(frame, int)


def test_validation():
    with pytest.raises(ValueError):
        rim_animation.rim_arc_points(arc_degrees=0.0)
    with pytest.raises(ValueError):
        rim_animation.rim_arc_points(arc_degrees=181.0)
    with pytest.raises(ValueError):
        rim_animation.rim_arc_points(steps=1)
    with pytest.raises(ValueError):
        rim_animation.rim_arc_points(radius=0.0)
    with pytest.raises(ValueError):
        rim_animation.rim_arc_points(azimuth_deg=361.0)
    with pytest.raises(ValueError):
        rim_animation.rim_arc_points(elevation_deg=91.0)
    with pytest.raises(ValueError):
        rim_animation.rim_keyframes(frames=1)
    with pytest.raises(ValueError):
        rim_animation.rim_keyframes(start_frame=0)
