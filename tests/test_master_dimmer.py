"""Tests for amvfx/master_dimmer.py — the rig master dimmer
(v0.26.0): one exposure slider scaling all five Suns and both
practical lamps' Point lights by the same factor, ratios preserved,
gels/positions untouched — including the parity check that the
Blender add-on's standalone constants match this module, and wiring
checks that the add-on actually offers and applies the dimmer.

Run:  .venv/bin/python -m pytest tests/test_master_dimmer.py -q
"""
import re
from pathlib import Path

import pytest

from amvfx import master_dimmer

ADDON = Path(__file__).resolve().parent.parent / "Blender Export" \
    / "amvfx_blender_export" / "__init__.py"

# Interview panel strengths: key/fill/rim/bg/bg2 Suns + lamp Points.
INTERVIEW = {"key": 3.0, "fill": 1.5, "rim": 1.5, "bg": 1.0,
             "bg2": 1.0, "lamp": 2.0, "lamp2": 2.0}


def test_default_dimmer_is_the_rig_as_built():
    assert master_dimmer.MASTER_DIMMER_DEFAULT == 1.0
    assert master_dimmer.scaled_rig(INTERVIEW, 1.0) == INTERVIEW
    assert master_dimmer.exposure_stops(1.0) == 0.0


def test_half_dimmer_halves_every_light_and_keeps_ratios():
    scaled = master_dimmer.scaled_rig(INTERVIEW, 0.5)
    assert scaled == {role: value / 2
                      for role, value in INTERVIEW.items()}
    # The 2:1 key:fill and the even wash pair survive the ride.
    assert scaled["key"] / scaled["fill"] == 2.0
    assert scaled["bg"] == scaled["bg2"]
    assert master_dimmer.exposure_stops(0.5) == -1.0


def test_double_dimmer_is_one_stop_up():
    scaled = master_dimmer.scaled_rig(INTERVIEW, 2.0)
    assert scaled["key"] == 6.0 and scaled["lamp"] == 4.0
    assert master_dimmer.exposure_stops(2.0) == 1.0


def test_zero_is_a_blackout_not_a_stop():
    assert master_dimmer.scaled_rig(INTERVIEW, 0.0) == {
        role: 0.0 for role in INTERVIEW}
    assert master_dimmer.bulb_emission(0.0) == 0.0
    with pytest.raises(ValueError):
        master_dimmer.exposure_stops(0.0)


def test_bulb_glow_scales_with_the_dimmer():
    assert master_dimmer.bulb_emission(1.0) == \
        master_dimmer.BULB_EMISSION
    assert master_dimmer.bulb_emission(0.5) == \
        master_dimmer.BULB_EMISSION / 2


def test_out_of_range_and_bad_inputs_fail_loudly():
    for bad in (-0.1, 2.1, float("inf"), float("nan"), "1", True):
        with pytest.raises(ValueError):
            master_dimmer.scaled_energy(3.0, bad)
    with pytest.raises(ValueError):
        master_dimmer.scaled_energy(-1.0, 1.0)
    with pytest.raises(ValueError):
        master_dimmer.scaled_rig({"key": 3.0}, 1.0)  # missing roles
    with pytest.raises(ValueError):
        master_dimmer.scaled_rig({**INTERVIEW, "spot": 1.0}, 1.0)


def test_addon_constants_match_the_module():
    text = ADDON.read_text()
    for name in ("MASTER_DIMMER_MIN", "MASTER_DIMMER_MAX",
                 "MASTER_DIMMER_DEFAULT", "BULB_EMISSION"):
        match = re.search(rf"^{name} = ([0-9.]+)$", text, re.M)
        assert match, name
        assert float(match.group(1)) == getattr(master_dimmer, name), name


def test_addon_wiring_offers_and_applies_the_dimmer():
    text = ADDON.read_text()
    # Panel prop with a live update callback, shown as a slider.
    assert "master_dimmer: FloatProperty(" in text
    assert "update=_on_master_dimmer_change" in text
    assert 'plan_box.prop(props, "master_dimmer", slider=True)' in text
    # Every rig light's energy goes through the dimmer: five Suns in
    # their builders, both lamp Points, and the live-apply helper.
    for prop in ("light_strength", "fill_strength", "rim_strength",
                 "bg_strength", "bg2_strength"):
        assert f"_scaled_energy(props.{prop}," in text, prop
    assert text.count("_scaled_energy(strength,") == 3  # lamps + live apply
    assert "_apply_master_dimmer(context)" in text
    # No rig light may set energy straight from a panel strength.
    assert not re.search(r"light_data\.energy = props\.", text)
    assert "light_data.energy = strength" not in text


def test_dimmer_fade_keyframes_and_values():
    keys = master_dimmer.dimmer_fade_keyframes(1, 48, 0.0, 1.0)
    assert keys == ((1, 0.0), (49, 1.0))
    at = master_dimmer.dimmer_at_frame
    assert at(0, 1, 48, 0.0, 1.0) == 0.0      # holds before
    assert at(99, 1, 48, 0.0, 1.0) == 1.0     # holds after
    assert at(25, 1, 48, 0.0, 1.0, "linear") == 0.5
    assert at(25, 1, 48, 0.0, 1.0, "smooth") == 0.5
    # Smooth starts slower than linear, ends faster.
    assert at(13, 1, 48, 0.0, 1.0, "smooth") < 0.25
    assert at(37, 1, 48, 0.0, 1.0, "smooth") > 0.75
    # Fade down to blackout works too.
    assert at(49, 1, 48, 1.0, 0.0) == 0.0
    for bad in ((0, 48, 0.0, 1.0), (1, 0, 0.0, 1.0),
                (1, 48, -0.1, 1.0), (1, 48, 0.0, 2.1),
                (True, 48, 0.0, 1.0)):
        with pytest.raises(ValueError):
            master_dimmer.dimmer_fade_keyframes(*bad)
    with pytest.raises(ValueError):
        master_dimmer.dimmer_fade_keyframes(1, 48, 0.0, 1.0, "bounce")


def test_addon_dimmer_fade_wiring():
    text = ADDON.read_text()
    for name in ("DIMMER_FADE_DEFAULT_FRAMES",):
        match = re.search(rf"^{name} = ([0-9.]+)$", text, re.M)
        assert match and int(float(match.group(1))) == \
            getattr(master_dimmer, name)
    assert 'bl_idname = "amvfx.animate_master_dimmer"' in text
    assert 'props.keyframe_insert(data_path="master_dimmer"' in text
    # Playback needs the frame-change handler (update callbacks do
    # not fire when animation drives a property).
    assert "_on_frame_change_apply_dimmer" in text
    assert "frame_change_post.append" in text
    assert "frame_change_post.remove" in text
    assert 'plan_box.operator("amvfx.animate_master_dimmer"' in text


def test_dimmer_envelope_keyframes_and_values():
    keys = master_dimmer.dimmer_envelope_keyframes(1, 48, 96, 48)
    assert keys == ((1, 0.0), (49, 1.0), (145, 1.0), (193, 0.0))
    # Zero hold: the fades meet at a single peak point.
    assert master_dimmer.dimmer_envelope_keyframes(
        1, 48, 0, 48, 0.2, 1.5) == ((1, 0.2), (49, 1.5), (97, 0.2))
    at = master_dimmer.dimmer_envelope_at_frame
    assert at(0, 1, 48, 96, 48) == 0.0       # holds before
    assert at(25, 1, 48, 96, 48, easing="linear") == 0.5
    assert at(100, 1, 48, 96, 48) == 1.0     # the hold
    assert at(169, 1, 48, 96, 48, easing="linear") == 0.5
    assert at(999, 1, 48, 96, 48) == 0.0     # holds after
    for bad in ((0, 48, 96, 48), (1, 0, 96, 48), (1, 48, -1, 48),
                (1, 48, 96, 0), (1, 48, 96, 48, -0.1),
                (1, 48, 96, 48, 0.0, 2.1)):
        with pytest.raises(ValueError):
            master_dimmer.dimmer_envelope_keyframes(*bad)
    with pytest.raises(ValueError):
        master_dimmer.dimmer_envelope_keyframes(
            1, 48, 96, 48, easing="bounce")


def test_addon_dimmer_envelope_wiring():
    text = ADDON.read_text()
    for name in ("DIMMER_ENVELOPE_DEFAULT_FADE_IN_FRAMES",
                 "DIMMER_ENVELOPE_DEFAULT_HOLD_FRAMES",
                 "DIMMER_ENVELOPE_DEFAULT_FADE_OUT_FRAMES",
                 "DIMMER_ENVELOPE_DEFAULT_FLOOR",
                 "DIMMER_ENVELOPE_DEFAULT_PEAK"):
        match = re.search(rf"^{name} = ([0-9.]+)$", text, re.M)
        assert match, name
        assert float(match.group(1)) == getattr(master_dimmer, name), name
    assert 'bl_idname = "amvfx.animate_master_dimmer_envelope"' in text
    assert "AMVFX_OT_animate_dimmer_envelope," in text  # registered
    assert 'plan_box.operator("amvfx.animate_master_dimmer_envelope"' \
        in text
    # Re-running replaces old dimmer keys instead of stacking segments.
    assert "_clear_master_dimmer_keyframes(context.scene)" in text
    assert "keyframe_points.remove(kp)" in text
