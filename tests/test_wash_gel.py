"""Tests for amvfx/wash_gel.py — gel colours for the scene-planning
lights (the two background washes from v0.19.0, the key/fill/rim
from v0.20.0) — including the parity check that the Blender add-on's
standalone copy of the gel table matches this module exactly (the
add-on ships standalone, so it duplicates the table; the two must
never drift, or the panel's gel and the Sun's colour would disagree
with the pure-math values the tests pin down).

Run:  .venv/bin/python -m pytest tests/test_wash_gel.py -q
"""
import re
from pathlib import Path

import pytest

from amvfx import wash_gel

ADDON = Path(__file__).resolve().parent.parent / "Blender Export" \
    / "amvfx_blender_export" / "__init__.py"


def test_defaults_are_the_two_arrow_colours():
    # The defaults reproduce the washes as they already looked: the
    # first wash's arrow was green, the second wash's was magenta.
    assert wash_gel.DEFAULT_BG_GEL == "green"
    assert wash_gel.DEFAULT_BG2_GEL == "magenta"
    assert wash_gel.gel_rgb("green") == (0.30, 0.85, 0.40)
    assert wash_gel.gel_rgb("magenta") == (0.95, 0.35, 0.75)


def test_key_fill_rim_defaults_are_the_split():
    # The three-point rig defaults are the warm-key/cool-fill split
    # the guides describe: a pale warm key (kept light so skin stays
    # believable), a pale cool fill, a warm orange rim.
    assert wash_gel.DEFAULT_KEY_GEL == "warm"
    assert wash_gel.DEFAULT_FILL_GEL == "cool"
    assert wash_gel.DEFAULT_RIM_GEL == "orange"
    assert wash_gel.gel_rgb("warm") == (1.00, 0.80, 0.55)
    assert wash_gel.gel_rgb("cool") == (0.65, 0.82, 1.00)
    assert wash_gel.gel_rgb("orange") == (1.00, 0.55, 0.15)
    # The key's gel is LIGHT — a pale warm, not the saturated
    # orange: a full orange on the key would turn the face orange.
    key_r, key_g, key_b = wash_gel.gel_rgb("warm")
    assert key_b > 0.5, "the key gel must stay pale, not saturated"
    assert key_r == 1.0 and key_g > key_b


def test_lamp_gel_defaults_are_tungsten():
    # The lamps default to tungsten — the warm bulb they already
    # had — so the default look of the stage is unchanged by gels.
    assert wash_gel.DEFAULT_LAMP_GEL == "tungsten"
    assert wash_gel.DEFAULT_LAMP2_GEL == "tungsten"
    assert wash_gel.gel_rgb("tungsten") == (1.00, 0.65, 0.35)
    assert wash_gel.gel_label("tungsten") == "Warm tungsten (~2700 K)"
    # Tungsten is the bulb colour, not the pale-CTO key gel: the
    # lamp's warm is deeper than the key's pale warm.
    assert wash_gel.gel_rgb("tungsten") != wash_gel.gel_rgb("warm")


def test_recommended_lamp_pair_is_opposite_temperatures():
    first, second, why = wash_gel.recommended_lamp_pair()
    assert (first, second) == ("tungsten", "cool")
    for gel in (first, second):
        assert gel in wash_gel.gel_names(), gel
    assert why, "the recommended lamp pair needs its reason stated"
    # The lamps do NOT ship on the recommended pair: a
    # mixed-temperature room is a look an editor chooses, not a
    # default — the defaults stay tungsten + tungsten.
    assert (wash_gel.DEFAULT_LAMP_GEL, wash_gel.DEFAULT_LAMP2_GEL) \
        != (first, second)


def test_recommended_key_fill_rim_is_real_gels_and_default():
    key, fill, rim, why = wash_gel.recommended_key_fill_rim()
    assert wash_gel.default_key_fill_rim_is_recommended()
    for gel in (key, fill, rim):
        assert gel in wash_gel.gel_names(), gel
    assert why, "the recommended split needs its reason stated"
    assert (key, fill, rim) == ("warm", "cool", "orange")


def test_gel_rgb_values_are_linear_unit_triples():
    for name in wash_gel.gel_names():
        rgb = wash_gel.gel_rgb(name)
        assert len(rgb) == 3, name
        assert all(0.0 <= c <= 1.0 for c in rgb), (name, rgb)
    # "None" is plain white light, not a tint.
    assert wash_gel.gel_rgb("none") == (1.0, 1.0, 1.0)


def test_unknown_gel_fails_loudly():
    with pytest.raises(ValueError, match="unknown gel"):
        wash_gel.gel_rgb("chartreuse")
    with pytest.raises(ValueError, match="unknown gel"):
        wash_gel.gel_label("chartreuse")


def test_labels_are_human_readable():
    assert wash_gel.gel_label("green") == "Green"
    assert wash_gel.gel_label("none") == "None (white)"
    assert wash_gel.gel_label("blue") == "Blue"


def test_recommended_pairs_are_real_gels_and_default_first():
    pairs = wash_gel.recommended_pairs()
    assert len(pairs) >= 3
    assert wash_gel.default_pair_is_recommended()
    for bg_gel, bg2_gel, why in pairs:
        # Every pair member must be a gel the panel can actually offer.
        assert bg_gel in wash_gel.gel_names(), bg_gel
        assert bg2_gel in wash_gel.gel_names(), bg2_gel
        assert why, "a recommended pair needs its reason stated"
    # The complementary pairs the guides agree on are all in the list.
    pair_ids = {(a, b) for a, b, _ in pairs}
    assert ("blue", "orange") in pair_ids
    assert ("red", "teal") in pair_ids
    assert ("none", "none") in pair_ids


def _addon_gel_table():
    src = ADDON.read_text()
    m = re.search(r"GEL_RGB\s*=\s*\{(.*?)\n\}", src, re.S)
    assert m, "add-on GEL_RGB table not found"
    table = {}
    for name, r, g, b in re.findall(
            r'"([a-z]+)":\s*\(\s*([0-9.]+),\s*([0-9.]+),\s*([0-9.]+)\s*\)',
            m.group(1)):
        table[name] = (float(r), float(g), float(b))
    assert table, "add-on GEL_RGB table parsed empty"
    return src, table


def test_addon_gel_table_matches_pure_module():
    # The add-on ships standalone, so it carries its own copy of the
    # gel table — pinned equal here so the panel gel and the Sun
    # colour can never disagree with the pure-math values.
    _src, table = _addon_gel_table()
    expected = {name: wash_gel.gel_rgb(name)
                for name in wash_gel.gel_names()}
    assert table == expected, (
        f"add-on GEL_RGB drifted from amvfx/wash_gel.py: "
        f"add-on={table} pure={expected}")


def test_addon_gel_enum_items_match_pure_module():
    src, _table = _addon_gel_table()
    m = re.search(r"GEL_ITEMS\s*=\s*\[(.*?)\n\]", src, re.S)
    assert m, "add-on GEL_ITEMS not found"
    ids = re.findall(r'\(\s*"([a-z]+)",', m.group(1))
    assert ids == wash_gel.gel_names(), (
        f"add-on GEL_ITEMS drifted: {ids} vs {wash_gel.gel_names()}")
    # Every enum item carries the same label as the pure module.
    for name in wash_gel.gel_names():
        label = wash_gel.gel_label(name)
        assert f'("{name}", "{label}"' in m.group(1), \
            f"add-on GEL_ITEMS label for {name!r} is not {label!r}"


def test_addon_defaults_match_pure_module():
    src, _table = _addon_gel_table()
    assert 'bg_gel: EnumProperty(' in src
    assert 'bg2_gel: EnumProperty(' in src
    assert 'default="green"' in src
    assert 'default="magenta"' in src
    # The build functions must colour BOTH the Sun and its arrow from
    # the panel gel — a gel that only recolours the arrow, or only the
    # Sun, is half a feature.
    assert "light_data.color = GEL_RGB[props.bg_gel]" in src
    assert "light_data.color = GEL_RGB[props.bg2_gel]" in src
    assert "(*GEL_RGB[props.bg_gel], 1.0)" in src
    assert "(*GEL_RGB[props.bg2_gel], 1.0)" in src
    # The key/fill/rim take gels the same way (v0.20.0): each of the
    # three props exists, defaults to the warm-key/cool-fill split,
    # and colours BOTH its Sun and its arrow from the panel gel.
    assert 'light_gel: EnumProperty(' in src
    assert 'fill_gel: EnumProperty(' in src
    assert 'rim_gel: EnumProperty(' in src
    assert 'default="warm"' in src
    assert 'default="cool"' in src
    assert 'default="orange"' in src
    assert "light_data.color = GEL_RGB[props.light_gel]" in src
    assert "light_data.color = GEL_RGB[props.fill_gel]" in src
    assert "light_data.color = GEL_RGB[props.rim_gel]" in src
    assert "(*GEL_RGB[props.light_gel], 1.0)" in src
    assert "(*GEL_RGB[props.fill_gel], 1.0)" in src
    assert "(*GEL_RGB[props.rim_gel], 1.0)" in src
    # The lamps take gels the same way (v0.24.0): each lamp has its
    # own prop, defaulting to tungsten, and colours BOTH its bulb
    # material and its Point light from the panel gel — a gel that
    # only recolours the bulb, or only the light, leaves the glow
    # and the light disagreeing.
    assert 'lamp_gel: EnumProperty(' in src
    assert 'lamp2_gel: EnumProperty(' in src
    assert src.count('default="tungsten"') >= 2
    assert "light_data.color = GEL_RGB[props.lamp_gel]" in src
    assert "light_data.color = GEL_RGB[props.lamp2_gel]" in src
    assert "(*GEL_RGB[props.lamp_gel], 1.0)" in src
    assert "(*GEL_RGB[props.lamp2_gel], 1.0)" in src


def test_unhashable_gel_name_is_value_error():
    from amvfx import wash_gel
    with pytest.raises(ValueError):
        wash_gel.gel_rgb(["blue"])
    with pytest.raises(ValueError):
        wash_gel.gel_label({"gel": "blue"})
