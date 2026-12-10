"""Tests for amvfx/lighting_presets.py — named lighting presets for
the scene-planning rig (Interview / Music video / Noir, v0.21.0) —
including the parity check that the Blender add-on's standalone
copy of the preset table matches this module exactly (the add-on
ships standalone, so it duplicates the table; the two must never
drift, or the panel's preset and the pure-math values would
disagree), and the wiring checks that the add-on actually offers
the preset and applies it.

Run:  .venv/bin/python -m pytest tests/test_lighting_presets.py -q
"""
import re
from pathlib import Path

import pytest

from amvfx import lighting_presets, wash_gel

ADDON = Path(__file__).resolve().parent.parent / "Blender Export" \
    / "amvfx_blender_export" / "__init__.py"


def test_three_presets_with_labels_and_descriptions():
    assert lighting_presets.preset_names() == [
        "interview", "music_video", "noir"]
    assert lighting_presets.preset_label("interview") == "Interview"
    assert lighting_presets.preset_label("music_video") == "Music video"
    assert lighting_presets.preset_label("noir") == "Noir"
    for name in lighting_presets.preset_names():
        assert lighting_presets.preset_description(name), name
    assert lighting_presets.DEFAULT_PRESET == "interview"


def test_interview_is_the_panel_defaults():
    # Applying Interview to a fresh panel changes nothing: the rig
    # ships as an interview look, and the preset just names it.
    assert lighting_presets.interview_is_the_panel_defaults()
    settings = lighting_presets.preset_settings("interview")
    assert settings["key"] == {"azimuth": 315.0, "elevation": 45.0,
                               "strength": 3.0, "gel": "warm"}
    assert settings["fill"] == {"azimuth": 45.0, "elevation": 30.0,
                                "strength": 1.5, "gel": "cool"}
    assert settings["rim"] == {"azimuth": 225.0, "elevation": 45.0,
                               "strength": 1.5, "gel": "orange"}
    assert settings["bg"] == {"azimuth": 0.0, "elevation": 20.0,
                              "strength": 1.0, "gel": "green"}
    assert settings["bg2"] == {"azimuth": 180.0, "elevation": 20.0,
                               "strength": 1.0, "gel": "magenta"}


def test_key_fill_ratios_are_the_looks_the_guides_quote():
    # Interview is the 2:1 the interview guides quote; noir is
    # 15:1, the 16:1 end of the 8:1-16:1+ noir band (the shadow side
    # goes nearly black); the music video sits between, at 3:1, so
    # the contrast bites without going noir.
    assert lighting_presets.preset_key_fill_ratio("interview") == 2.0
    assert lighting_presets.preset_key_fill_ratio("music_video") == 3.0
    assert lighting_presets.preset_key_fill_ratio("noir") == 15.0
    assert lighting_presets.preset_key_fill_ratio("noir") >= 8.0


def test_music_video_is_the_saturated_complementary_look():
    settings = lighting_presets.preset_settings("music_video")
    # Orange key against a blue fill: the complementary pair the
    # music-video guides name, warm key first so it reads warmer.
    assert settings["key"]["gel"] == "orange"
    assert settings["fill"]["gel"] == "blue"
    # The rim runs near the key's strength in magenta, so the edge
    # pops off the background instead of sitting at half the key.
    assert settings["rim"]["strength"] == 2.5
    assert settings["rim"]["gel"] == "magenta"
    # Both washes run at 1.5 in the green + magenta split, so the
    # colour lives behind the subject too.
    assert settings["bg"]["strength"] == 1.5
    assert settings["bg2"]["strength"] == 1.5
    assert (settings["bg"]["gel"], settings["bg2"]["gel"]) == \
        ("green", "magenta")


def test_noir_is_low_key_white_hard_light():
    settings = lighting_presets.preset_settings("noir")
    # No gels anywhere: noir is white hard light and shadow, and a
    # gelled key would tint the one face the frame has.
    assert all(v["gel"] == "none" for v in settings.values())
    # A steep key, at the top of the 45-60 deg band the guides quote.
    assert settings["key"]["elevation"] == 60.0
    # Almost no fill: 0.2 against a 3.0 key.
    assert settings["fill"]["strength"] == 0.2
    # A strong rim for separation — the backlight the noir
    # checklist keeps.
    assert settings["rim"]["strength"] == 2.5
    # The backdrop falls off into darkness.
    assert settings["bg"]["strength"] == 0.3
    assert settings["bg2"]["strength"] == 0.3


def test_every_preset_covers_all_five_lights_in_panel_range():
    for name in lighting_presets.preset_names():
        settings = lighting_presets.preset_settings(name)
        assert set(settings) == set(lighting_presets.LIGHTS), name
        for light, values in settings.items():
            assert 0.0 <= values["azimuth"] <= 360.0, (name, light)
            # The panel's elevation range is 5-89, not 0-90.
            assert 5.0 <= values["elevation"] <= 89.0, (name, light)
            assert 0.1 <= values["strength"] <= 10.0, (name, light)
            # Every gel is one the panel can actually offer.
            assert values["gel"] in wash_gel.gel_names(), (name, light)


def test_settings_are_a_copy_not_the_table():
    settings = lighting_presets.preset_settings("noir")
    settings["key"]["strength"] = 99.0
    settings["key"]["gel"] = "red"
    fresh = lighting_presets.preset_settings("noir")
    assert fresh["key"]["strength"] == 3.0
    assert fresh["key"]["gel"] == "none"


def test_interview_lamps_are_the_panel_defaults():
    # Applying Interview to a fresh panel changes nothing about
    # the lamps either: both stay warm tungsten at 2.0 W.
    assert lighting_presets.interview_lamps_are_the_panel_defaults()
    lamps = lighting_presets.preset_lamp_settings("interview")
    assert lamps == {"lamp": {"gel": "tungsten", "strength": 2.0},
                     "lamp2": {"gel": "tungsten", "strength": 2.0}}


def test_music_video_lamps_are_warm_and_saturated():
    # The lamps join the colour: the first takes a warm gel, the
    # second a saturated magenta — the magenta bulb matches the
    # back wash it motivates, so the visible source and the wash
    # agree. Both stay at full strength; the colour is the look,
    # not a dimming.
    lamps = lighting_presets.preset_lamp_settings("music_video")
    assert lamps["lamp"] == {"gel": "warm", "strength": 2.0}
    assert lamps["lamp2"] == {"gel": "magenta", "strength": 2.0}


def test_noir_lamps_are_dim_and_warm():
    # The lamps are the one exception to noir's "no gels anywhere":
    # the noir guides name a low-powered practical with a warm
    # bulb as the single pool of light in the dark room — so both
    # lamps drop to a warm gel at 0.5 W, a quarter of their
    # interview strength, while the Suns stay white.
    lamps = lighting_presets.preset_lamp_settings("noir")
    assert lamps["lamp"] == {"gel": "warm", "strength": 0.5}
    assert lamps["lamp2"] == {"gel": "warm", "strength": 0.5}


def test_every_preset_covers_both_lamps_in_panel_range():
    for name in lighting_presets.preset_names():
        lamps = lighting_presets.preset_lamp_settings(name)
        assert set(lamps) == set(lighting_presets.LAMPS), name
        for lamp, values in lamps.items():
            # The panel's lamp-strength range is 0.05-22.0 W.
            assert 0.05 <= values["strength"] <= 22.0, (name, lamp)
            assert values["gel"] in wash_gel.gel_names(), (name, lamp)


def test_lamp_settings_are_a_copy_not_the_table():
    lamps = lighting_presets.preset_lamp_settings("noir")
    lamps["lamp"]["strength"] = 99.0
    lamps["lamp"]["gel"] = "red"
    fresh = lighting_presets.preset_lamp_settings("noir")
    assert fresh["lamp"]["strength"] == 0.5
    assert fresh["lamp"]["gel"] == "warm"


def test_unknown_preset_fails_loudly():
    with pytest.raises(ValueError, match="unknown lighting preset"):
        lighting_presets.preset_settings("golden_hour")
    with pytest.raises(ValueError, match="unknown lighting preset"):
        lighting_presets.preset_lamp_settings("golden_hour")
    with pytest.raises(ValueError, match="unknown lighting preset"):
        lighting_presets.preset_label("golden_hour")
    with pytest.raises(ValueError, match="unknown lighting preset"):
        lighting_presets.preset_description("golden_hour")


def _addon_preset_table():
    src = ADDON.read_text()
    m = re.search(r"PRESETS\s*=\s*\{(.*?)\n\}", src, re.S)
    assert m, "add-on PRESETS table not found"
    table = {}
    for preset, body in re.findall(
            r'"([a-z_]+)":\s*\{(.*?)\n    \},', m.group(1), re.S):
        lights = {}
        for light, az, el, strength, gel in re.findall(
                r'"([a-z0-9]+)":\s*\(\s*([0-9.]+),\s*([0-9.]+),'
                r'\s*([0-9.]+),\s*"([a-z]+)"\s*\)', body):
            lights[light] = {"azimuth": float(az),
                             "elevation": float(el),
                             "strength": float(strength),
                             "gel": gel}
        label = re.search(r'"label":\s*"([^"]+)"', body)
        assert label, f"add-on preset {preset!r} has no label"
        # The lamp entries are 2-tuples (gel, watts), not the
        # lights' 4-tuples, so they need their own pattern — the
        # lights pattern above cannot match a quoted gel first.
        lamps = {}
        for lamp, gel, strength in re.findall(
                r'"(lamp2?)":\s*\(\s*"([a-z]+)"\s*,\s*([0-9.]+)\s*\)',
                body):
            lamps[lamp] = {"gel": gel, "strength": float(strength)}
        table[preset] = (label.group(1), lights, lamps)
    assert table, "add-on PRESETS table parsed empty"
    return src, table


def test_addon_preset_table_matches_pure_module():
    # The add-on ships standalone, so it carries its own copy of
    # the preset table — pinned equal here so the panel's preset
    # can never disagree with the pure-math values.
    _src, table = _addon_preset_table()
    assert sorted(table) == lighting_presets.preset_names()
    for name in lighting_presets.preset_names():
        label, lights, _lamps = table[name]
        assert label == lighting_presets.preset_label(name), name
        assert lights == lighting_presets.preset_settings(name), name


def test_addon_preset_lamp_table_matches_pure_module():
    # The lamp half of the same table: the add-on's per-preset lamp
    # gels and watts must match the pure module's, or the panel's
    # preset would gel the lamps differently from the values the
    # tests and the docs describe.
    _src, table = _addon_preset_table()
    for name in lighting_presets.preset_names():
        _label, _lights, lamps = table[name]
        assert lamps == lighting_presets.preset_lamp_settings(name), \
            name


def test_addon_preset_enum_items_match_pure_module():
    src, _table = _addon_preset_table()
    m = re.search(r"PRESET_ITEMS\s*=\s*\[(.*?)\n\]", src, re.S)
    assert m, "add-on PRESET_ITEMS not found"
    ids = re.findall(r'\(\s*"([a-z_]+)",', m.group(1))
    assert ids == lighting_presets.preset_names(), (
        f"add-on PRESET_ITEMS drifted: {ids} vs "
        f"{lighting_presets.preset_names()}")
    for name in lighting_presets.preset_names():
        label = lighting_presets.preset_label(name)
        assert f'("{name}", "{label}"' in m.group(1), \
            f"add-on PRESET_ITEMS label for {name!r} is not {label!r}"


def test_addon_preset_wiring():
    src, _table = _addon_preset_table()
    # The panel offers the preset and the apply button, and the
    # operator is registered.
    assert 'preset: EnumProperty(' in src
    assert 'items=PRESET_ITEMS,' in src
    assert 'default="interview"' in src
    assert 'class AMVFX_OT_apply_preset(Operator):' in src
    assert 'bl_idname = "amvfx.apply_lighting_preset"' in src
    assert "AMVFX_OT_apply_preset," in src
    assert 'plan_box.prop(props, "preset")' in src
    assert 'plan_box.operator("amvfx.apply_lighting_preset"' in src
    # The operator writes all twenty panel values from the preset
    # (azimuth, elevation, strength, gel for each of the five
    # lights) and re-places any of the five lights already in the
    # scene — a preset that only set the props would leave the
    # scene's lights on the old look.
    for prefix in ("light", "fill", "rim", "bg", "bg2"):
        # The operator writes the four values per light through the
        # f-string template (the source holds the template, not the
        # expanded per-light line).
        assert 'setattr(props, f"{prefix}_azimuth", az)' in src, prefix
        assert 'setattr(props, f"{prefix}_elevation", el)' in src, prefix
        assert 'setattr(props, f"{prefix}_strength", strength)' in src, \
            prefix
        assert 'setattr(props, f"{prefix}_gel", gel)' in src, prefix
        # ...and the (light, prefix) pairs the loop runs over cover
        # all five lights.
    assert '(("key", "light"), ("fill", "fill"),' in src
    assert '("rim", "rim"), ("bg", "bg"),' in src
    assert '("bg2", "bg2"))' in src
    for builder in ("build_key_light", "build_fill_light",
                    "build_rim_light", "build_background_light",
                    "build_second_background_light"):
        assert f"{builder}(context)" in src, builder
    # The operator also sets both lamps' gel and strength from the
    # preset (v0.25.0 — a preset that sets a look sets the whole
    # look, lamps included) and re-places any lamp already in the
    # scene, so the bulb and its Point light take the preset's gel
    # and watts in place. A lamp not in the scene yet takes the
    # preset when it is added. The gel and strength props have
    # different prefixes (lamp_gel / practical_strength), so the
    # operator writes the four props explicitly, not through the
    # lights' f-string loop.
    assert 'lamp_gel, lamp_strength = preset["lamp"]' in src
    assert 'lamp2_gel, lamp2_strength = preset["lamp2"]' in src
    assert 'props.lamp_gel = lamp_gel' in src
    assert 'props.practical_strength = lamp_strength' in src
    assert 'props.lamp2_gel = lamp2_gel' in src
    assert 'props.practical2_strength = lamp2_strength' in src
    for builder in ("build_practical_lamp", "build_practical2_lamp"):
        assert f"{builder}(context)" in src, builder
    # The preset description no longer claims the lamp is never
    # touched — that rule ended with v0.25.0.
    assert ("Arcs, frame counts and the practical lamp are yours, "
            "and a preset never touches them") not in src
