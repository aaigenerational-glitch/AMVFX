"""Key-light direction math tests (amvfx/lighting.py).

Pure stdlib, no Blender needed. Run: python tests/test_lighting.py
"""
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from amvfx import lighting


def _close(a, b, tol=1e-9):
    assert len(a) == len(b)
    assert all(abs(x - y) <= tol for x, y in zip(a, b)), (a, b)


def test_cardinal_directions():
    # azimuth 0, level: light straight in front (camera side, +Z)
    _close(lighting.light_position(0, 0), (0.0, 0.0, 1.0))
    _close(lighting.light_direction(0, 0), (0.0, 0.0, -1.0))
    # azimuth 90: camera-right; 180: behind; 270: camera-left
    _close(lighting.light_position(90, 0), (1.0, 0.0, 0.0))
    _close(lighting.light_position(180, 0), (0.0, 0.0, -1.0))
    _close(lighting.light_position(270, 0), (-1.0, 0.0, 0.0))
    # elevation 90: directly overhead (azimuth irrelevant)
    _close(lighting.light_position(123, 90), (0.0, 1.0, 0.0), tol=1e-9)
    print("PASS test_cardinal_directions")


def test_classic_key_315_45():
    # The default key: front-left, 45 deg up. Position = (-1/2, sqrt(2)/2,
    # 1/2): sin(315)*cos(45) = -0.5, sin(45) = 0.7071, cos(315)*cos(45) = 0.5.
    s = math.sqrt(2.0) / 2.0
    _close(lighting.light_position(315, 45), (-0.5, s, 0.5))
    _close(lighting.light_direction(315, 45), (0.5, -s, -0.5))
    print("PASS test_classic_key_315_45")


def test_unit_and_opposite():
    # Every position is a unit vector, and direction is exactly its opposite.
    for az in range(0, 361, 15):
        for el in (0, 5, 30, 45, 60, 89, 90):
            p = lighting.light_position(az, el)
            d = lighting.light_direction(az, el)
            assert abs(math.sqrt(sum(v * v for v in p)) - 1.0) < 1e-9, p
            _close(d, tuple(-v for v in p))
    print("PASS test_unit_and_opposite")


def test_describe():
    assert lighting.describe(0, 45) == "front, 45° above"
    assert lighting.describe(315, 45) == "front-left, 45° above"
    assert lighting.describe(90, 30) == "right, 30° above"
    assert lighting.describe(180, 5) == "back, 5° above"
    # sector boundaries round to the nearest 45-degree label
    assert lighting.describe(22, 45) == "front, 45° above"
    assert lighting.describe(23, 45) == "front-right, 45° above"
    print("PASS test_describe")


def test_invalid_inputs_rejected():
    for bad in ((-1, 45), (361, 45), (0, -1), (0, 91)):
        try:
            lighting.light_position(*bad)
        except ValueError:
            continue
        raise AssertionError(f"no ValueError for {bad}")
    print("PASS test_invalid_inputs_rejected")


if __name__ == "__main__":
    test_cardinal_directions()
    test_classic_key_315_45()
    test_unit_and_opposite()
    test_describe()
    test_invalid_inputs_rejected()
    print("all lighting tests passed")
