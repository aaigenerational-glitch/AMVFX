import numpy as np
import pytest

from amvfx import character_stage as cs


def _plate_with_light(side="right"):
    plate = np.full((40, 60, 3), 0.2, np.float32)
    if side == "right":
        plate[:, 45:] = [1.0, 0.6, 0.2]
    elif side == "left":
        plate[:, :15] = [0.2, 0.4, 1.0]
    elif side == "top":
        plate[:10, :] = [1.0, 1.0, 1.0]
    return plate


def _alpha():
    a = np.zeros((40, 60), np.float32)
    a[8:36, 25:35] = 1.0
    return a


def test_sample_plate_finds_light_side_and_colour():
    s = cs.sample_plate(_plate_with_light("right"))
    assert 45 < s["azimuth_deg"] < 135
    assert s["bright_color"][0] > 0.9 and s["bright_color"][2] < 0.4
    s = cs.sample_plate(_plate_with_light("left"))
    assert 225 < s["azimuth_deg"] < 315
    s = cs.sample_plate(_plate_with_light("top"))
    assert s["azimuth_deg"] > 135  # backlight
    flat = cs.sample_plate(np.full((10, 10, 3), 0.5, np.float32))
    assert flat["direction_confidence"] == 0.0


def test_contact_shadow_grounds_at_feet_and_falls_away_from_light():
    a = _alpha()
    shadow = cs.contact_shadow(a, light_azimuth_deg=90)  # light right
    assert shadow.max() > 0.1
    # shadow mass sits left of / below the silhouette, not on its head
    ys, xs = np.where(shadow > 0.05)
    assert xs.mean() < 30
    assert shadow[34:].mean() > shadow[:12].mean()
    assert cs.contact_shadow(np.zeros_like(a)).max() == 0.0
    near = cs.contact_shadow(a, depth=np.ones_like(a))
    far = cs.contact_shadow(a, depth=np.zeros_like(a))
    assert near.max() > far.max()  # nearer = darker


def test_rim_light_tints_edge_toward_plate_light():
    char = np.full((40, 60, 3), 0.3, np.float32)
    a = _alpha()
    lit = cs.rim_light(char, a, [1.0, 0.0, 0.0], azimuth_deg=90,
                       strength=1.0)
    right_edge = lit[20, 34, 0]
    left_edge = lit[20, 25, 0]
    centre = lit[20, 30, 0]
    assert right_edge > left_edge > centre - 0.01
    assert centre == pytest.approx(0.3, abs=0.01)


def test_composite_darkens_plate_under_character_and_keeps_shape():
    plate = _plate_with_light("right")
    char = np.full((40, 60, 3), 0.8, np.float32)
    out = cs.composite(char, _alpha(), plate)
    assert out["image"].shape == plate.shape
    assert out["image"][20, 30].mean() > 0.7  # character visible
    assert out["shadow"].max() > 0.05
    assert 45 < out["plate_sample"]["azimuth_deg"] < 135
    with pytest.raises(ValueError):
        cs.composite(char[:10], _alpha()[:10], plate)


def test_placement_and_validation():
    near = cs.placement_for_depth(1.0)
    far = cs.placement_for_depth(0.0)
    assert near["scale"] > far["scale"]
    assert near["y_offset_frac"] > far["y_offset_frac"]
    with pytest.raises(ValueError):
        cs.contact_shadow(np.full((4, 4), np.nan, np.float32))
    with pytest.raises(ValueError):
        cs.sample_plate(np.zeros((4, 4), np.float32))


def test_contact_shadow_faint_alpha_does_not_crash():
    # Regression: max alpha <= 0.05 left the feet-row list empty and
    # contact_shadow raised IndexError.
    import numpy as np
    from amvfx import character_stage
    shadow = character_stage.contact_shadow(
        np.full((20, 20), 0.03, np.float32))
    assert shadow.shape == (20, 20)
    assert 0.0 <= shadow.max() <= 1.0
