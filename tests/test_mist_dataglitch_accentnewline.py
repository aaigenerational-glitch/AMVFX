"""v0.93.0: mist look field + Morning Mist built-in,
Data Glitch plugin preset, accent-colour newline fix."""
import numpy as np
import pytest

from amvfx import ae_plugins, looks, settings as user_settings


def test_mist_pools_low_deterministic_seed_moves():
    flat = np.full((160, 200, 3), 0.05, dtype=np.float32)
    out = looks.apply_look(flat, looks.Look("T", mist=1.0))
    # Fog pools low: bottom rows brighten far more than the top.
    assert out[-10:].mean() > out[:10].mean() + 0.2
    # Pale blue-white mist: blue gains more than red.
    assert (out[..., 2] - 0.05).sum() > (out[..., 0] - 0.05).sum()
    again = looks.apply_look(flat, looks.Look("T", mist=1.0))
    assert np.array_equal(out, again)
    moved = looks.apply_look(flat, looks.Look("T", mist=1.0), seed=7)
    assert not np.array_equal(out, moved)
    weak = looks.apply_look(flat, looks.Look("T", mist=0.1))
    assert (weak - 0.05).sum() < (out - 0.05).sum()
    odd = np.full((37, 53, 3), 0.1, dtype=np.float32)
    assert looks.apply_look(
        odd, looks.Look("T", mist=0.7)).shape == odd.shape
    tiny = np.full((1, 1, 3), 0.1, dtype=np.float32)
    assert np.isfinite(looks.apply_look(
        tiny, looks.Look("T", mist=1.0))).all()


def test_morning_mist_builtin_and_old_custom_look_loads():
    assert "Morning Mist" in looks.look_names()
    assert len(looks.BUILTIN_LOOKS) == 72
    look = looks.builtin_look("Morning Mist")
    assert look.mist > 0 and looks.has_spatial(look)
    old = looks.Look.from_dict({"name": "Old", "pollen": 0.3})
    assert old.mist == 0.0 and old.pollen == 0.3
    assert looks.Look("T", mist=9).validated().mist == 1.0


def test_mist_stripped_from_cube_lut():
    lut = looks.make_lut(looks.Look("T", mist=1.0), size=5)
    plain = looks.make_lut(looks.Look("T"), size=5)
    assert np.allclose(lut, plain)


def test_data_glitch_unlocks_data_glitch_cut():
    effects = [{"displayName": "Data Glitch",
                "matchName": "Rowbyte Data Glitch",
                "category": "Rowbyte", "version": "2"},
               {"displayName": "Deep Glow",
                "matchName": "Deep Glow",
                "category": "Plugin Everything", "version": "1"}]
    det = ae_plugins.detect(effects)
    assert det["data-glitch"]["detected"]
    avail = ae_plugins.preset_availability(det)["data-glitch-cut"]
    assert avail["available"] and avail["via"] == ["data-glitch"]
    locked = ae_plugins.preset_availability(
        ae_plugins.detect([]))["data-glitch-cut"]
    assert not locked["available"]
    assert "Data Glitch" in locked["needs_message"]


def test_accent_colour_trailing_newline_refused():
    # "#aabbcc\n" used to validate (regex $ matches before a final
    # newline) and the newline was stored into the accent setting.
    default = user_settings.DEFAULT_SETTINGS["accent"]
    for bad in ("#aabbcc\n", "#aabbcc\r\n", " #aabbcc", "#aabbcc ",
                "#aabbc", "#aabbccd", "#gggggg"):
        got = user_settings.validate_settings({"accent": bad})
        assert got["accent"] == default, bad
    ok = user_settings.validate_settings({"accent": "#AaBbCc"})
    assert ok["accent"] == "#aabbcc"
