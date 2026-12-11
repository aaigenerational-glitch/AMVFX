"""Tests for amvfx.subject_path — subject motion-path sampling."""
import math

import pytest

from amvfx import subject_path


def _dist(p):
    return math.sqrt(p[0] ** 2 + p[1] ** 2 + p[2] ** 2)


def test_walk_crosses_left_to_right_at_fixed_depth():
    pts = subject_path.sample_subject_path("walk", steps=5, span=1.6,
                                           depth=0.25)
    assert len(pts) == 5
    # A lateral cross at mid-height, in front of the plate.
    assert all(p[1] == 0.0 and p[2] == 0.25 for p in pts)
    xs = [p[0] for p in pts]
    assert xs[0] == -0.8 and xs[-1] == 0.8
    assert all(xs[i] < xs[i + 1] for i in range(4))
    assert all(abs((xs[i + 1] - xs[i]) - 0.4) < 1e-9 for i in range(4))


def test_rise_climbs_bottom_to_top():
    pts = subject_path.sample_subject_path("rise", steps=4, span=1.6,
                                           depth=0.25)
    assert len(pts) == 4
    assert all(p[0] == 0.0 and p[2] == 0.25 for p in pts)
    ys = [p[1] for p in pts]
    assert ys[0] == -0.8 and ys[-1] == 0.8
    assert all(ys[i] < ys[i + 1] for i in range(3))


def test_circle_turns_in_place_no_duplicate_close():
    pts = subject_path.sample_subject_path("circle", steps=6, span=1.6,
                                           depth=0.25)
    assert len(pts) == 6
    # Constant radius from the plate centre, all at the same depth,
    # evenly spaced around the loop — and no point repeats another
    # (the closing point is not duplicated; the spline is cyclic).
    assert all(abs(_dist((p[0], p[1], 0.0)) - 0.8) < 1e-9 for p in pts)
    assert all(p[2] == 0.25 for p in pts)
    assert len({(round(p[0], 9), round(p[1], 9)) for p in pts}) == 6
    # Starts at angle 0 (camera-right of centre) and steps round.
    assert pts[0][0] == pytest.approx(0.8) and pts[0][1] == pytest.approx(0.0)
    assert pts[1][1] > 0.0  # moving counter-clockwise (up first)


def test_travel_direction_along_the_move():
    # Walk: every step heads +X; the last step reuses the segment.
    pts = subject_path.sample_subject_path("walk", steps=4, span=2.0)
    for i in range(4):
        d = subject_path.travel_direction(pts, i)
        assert d == pytest.approx((1.0, 0.0, 0.0))
    # Rise: every step heads +Y.
    pts = subject_path.sample_subject_path("rise", steps=4, span=2.0)
    for i in range(4):
        d = subject_path.travel_direction(pts, i)
        assert d == pytest.approx((0.0, 1.0, 0.0))
    # Circle: directions are unit tangents; the last step wraps to
    # the first point instead of reusing the previous segment.
    pts = subject_path.sample_subject_path("circle", steps=4, span=2.0)
    for i in range(4):
        d = subject_path.travel_direction(pts, i, closed=True)
        assert abs(_dist(d) - 1.0) < 1e-9
    # First step of the 4-point circle (0 deg -> 90 deg) heads along
    # the chord, diagonally (-X, +Y) — with 4 steps the chords are
    # diagonal, not axis-aligned.
    assert subject_path.travel_direction(pts, 0, closed=True) == \
        pytest.approx((-1.0 / math.sqrt(2.0), 1.0 / math.sqrt(2.0), 0.0))
    # Last step (270 deg -> 0 deg) wraps to the first point: the chord
    # heads diagonally (+X, +Y), not along the previous segment.
    assert subject_path.travel_direction(pts, 3, closed=True) == \
        pytest.approx((1.0 / math.sqrt(2.0), 1.0 / math.sqrt(2.0), 0.0))
    assert subject_path.travel_direction(pts, 3, closed=False) == \
        pytest.approx((1.0 / math.sqrt(2.0), -1.0 / math.sqrt(2.0), 0.0))


def test_travel_direction_bad_inputs_raise():
    with pytest.raises(ValueError):
        subject_path.travel_direction([(0.0, 0.0, 0.25)], 0)
    pts = subject_path.sample_subject_path("walk", steps=3)
    with pytest.raises(ValueError):
        subject_path.travel_direction(pts, 3)


def test_invalid_inputs_raise():
    with pytest.raises(ValueError):
        subject_path.sample_subject_path("truck")  # a camera move
    with pytest.raises(ValueError):
        subject_path.sample_subject_path("walk", steps=1)
    with pytest.raises(ValueError):
        subject_path.sample_subject_path("circle", steps=2)
    with pytest.raises(ValueError):
        subject_path.sample_subject_path("walk", span=0.0)
    with pytest.raises(ValueError):
        subject_path.sample_subject_path("walk", depth=-0.1)


def test_non_finite_and_wrong_type_inputs_raise():
    for kwargs in ({"span": float("nan")}, {"depth": float("inf")},
                   {"steps": 2.5}, {"steps": True}):
        with pytest.raises(ValueError):
            subject_path.sample_subject_path("walk", **kwargs)
    pts = subject_path.sample_subject_path("walk", steps=3)
    for bad_i in (1.5, True, "1"):
        with pytest.raises(ValueError):
            subject_path.travel_direction(pts, bad_i)
    with pytest.raises(ValueError):
        subject_path.travel_direction([(0, 0, float("nan"))] * 2, 0)
    with pytest.raises(ValueError):
        subject_path.travel_direction(None, 0)
