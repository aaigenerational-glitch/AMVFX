"""Tests for amvfx.motion_path — camera/subject motion-path sampling."""
import math

import pytest

from amvfx import motion_path


def _dist(p):
    return math.sqrt(p[0] ** 2 + p[1] ** 2 + p[2] ** 2)


def test_dolly_in_straight_toward_plate():
    pts = motion_path.sample_path("dolly-in", steps=5,
                                  start_distance=3.0, length=1.2)
    assert len(pts) == 5
    # On the Z axis, moving steadily toward the plate, ending 1.2 closer.
    assert all(p[0] == 0.0 and p[1] == 0.0 for p in pts)
    zs = [p[2] for p in pts]
    assert zs[0] == 3.0 and zs[-1] == pytest.approx(1.8)
    assert all(zs[i] > zs[i + 1] for i in range(4))
    assert all(abs((zs[i] - zs[i + 1]) - 0.3) < 1e-9 for i in range(4))


def test_arc_constant_radius_subject_centred():
    pts = motion_path.sample_path("arc", steps=5, start_distance=3.0,
                                  arc_degrees=60.0)
    assert len(pts) == 5
    # Constant distance from the plate centre, sweeping right -> left.
    assert all(abs(_dist(p) - 3.0) < 1e-9 for p in pts)
    assert all(p[1] == 0.0 for p in pts)
    xs = [p[0] for p in pts]
    assert xs[0] > 0.0 and xs[-1] < 0.0  # starts camera-right, ends left
    assert abs(xs[0] + xs[-1]) < 1e-9  # symmetric about the centre line
    assert abs(xs[0] - 3.0 * math.sin(math.radians(30.0))) < 1e-9


def test_truck_lateral_at_fixed_depth():
    pts = motion_path.sample_path("truck", steps=4, start_distance=3.0,
                                  length=2.0)
    assert len(pts) == 4
    assert all(p[2] == 3.0 and p[1] == 0.0 for p in pts)
    xs = [p[0] for p in pts]
    assert xs[0] == -1.0 and xs[-1] == 1.0
    assert all(abs((xs[i + 1] - xs[i]) - 2.0 / 3.0) < 1e-9
               for i in range(3))


def test_aim_direction_points_at_plate_centre():
    for path_type in motion_path.PATH_TYPES:
        for p in motion_path.sample_path(path_type, steps=4):
            d = motion_path.aim_direction(p)
            assert abs(_dist(d) - 1.0) < 1e-9  # unit vector
            # Looking back along the aim must reach the origin:
            # point + |point| * direction == (0, 0, 0).
            back = tuple(p[i] + _dist(p) * d[i] for i in range(3))
            assert all(abs(v) < 1e-9 for v in back)


def test_aim_direction_at_target_raises():
    with pytest.raises(ValueError):
        motion_path.aim_direction((0.0, 0.0, 0.0))


def test_invalid_inputs_raise():
    with pytest.raises(ValueError):
        motion_path.sample_path("pan")  # rotation, not a travel path
    with pytest.raises(ValueError):
        motion_path.sample_path("dolly-in", steps=1)
    with pytest.raises(ValueError):
        motion_path.sample_path("dolly-in", start_distance=3.0, length=3.0)
    with pytest.raises(ValueError):
        motion_path.sample_path("arc", arc_degrees=270.0)
    with pytest.raises(ValueError):
        motion_path.sample_path("truck", start_distance=0.0)


def test_non_finite_and_wrong_type_inputs_raise():
    for kwargs in ({"start_distance": float("nan")},
                   {"length": float("inf")},
                   {"arc_degrees": float("nan")},
                   {"steps": 2.5}, {"steps": True},
                   {"start_distance": "3"}):
        with pytest.raises(ValueError):
            motion_path.sample_path("arc", **kwargs)
    for point in ((float("nan"), 0, 0), (1, 2), "abc", None):
        with pytest.raises(ValueError):
            motion_path.aim_direction(point)
