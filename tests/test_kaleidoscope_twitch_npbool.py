"""v0.70.0: kaleidoscope look field + Kaleidoscope built-in, Twitch
plugin preset, np.bool_ look-field fix."""
import numpy as np
import pytest

from amvfx import ae_plugins, looks


def _stripes(h=96, w=128):
    img = np.zeros((h, w, 3), dtype=np.float32)
    img[:, ::16] = 1.0
    img[::16, :] = 0.5
    return img


def test_kaleidoscope_folds_symmetric_and_spares_flat():
    img = np.random.default_rng(1).random((96, 128, 3)).astype(
        np.float32)
    out = looks.apply_look(img, looks.Look("T", kaleidoscope=1.0))
    assert not np.array_equal(out, img)  # frame actually folds
    # Fully folded: symmetric across both centre axes.
    assert np.array_equal(out, out[:, ::-1])
    assert np.array_equal(out, out[::-1, :])
    again = looks.apply_look(img, looks.Look("T", kaleidoscope=1.0),
                             seed=9)
    assert np.array_equal(out, again)  # fold holds still per frame
    flat = np.full((64, 80, 3), 0.5, dtype=np.float32)
    assert np.allclose(
        looks.apply_look(flat, looks.Look("T", kaleidoscope=1.0)),
        flat, atol=1e-6)
    odd = np.random.default_rng(0).random((37, 53, 3)).astype(
        np.float32)
    assert looks.apply_look(
        odd, looks.Look("T", kaleidoscope=0.7)).shape == odd.shape


def test_kaleidoscope_builtin_and_old_custom_look_loads():
    assert "Kaleidoscope" in looks.look_names()
    assert len(looks.BUILTIN_LOOKS) == 72
    look = looks.builtin_look("Kaleidoscope")
    assert look.kaleidoscope > 0 and looks.has_spatial(look)
    old = looks.Look.from_dict({"name": "Old", "swirl": 0.3})
    assert old.kaleidoscope == 0.0 and old.swirl == 0.3
    assert looks.Look(
        "T", kaleidoscope=9).validated().kaleidoscope == 1.0


def test_kaleidoscope_stripped_from_cube_lut():
    lut = looks.make_lut(looks.Look("T", kaleidoscope=1.0), size=5)
    plain = looks.make_lut(looks.Look("T"), size=5)
    assert np.allclose(lut, plain)


def test_twitch_unlocks_twitch_glitch_preset():
    effects = [{"displayName": "Twitch",
                "matchName": "Video Copilot Twitch",
                "category": "Video Copilot", "version": "1"}]
    det = ae_plugins.detect(effects)
    assert det["twitch"]["detected"]
    avail = ae_plugins.preset_availability(det)["twitch-glitch"]
    assert avail["available"] and avail["via"] == ["twitch"]
    stack = ae_plugins.effect_stack("twitch-glitch", det)
    assert stack["match_name"] == "Video Copilot Twitch"


def test_twitch_locked_names_twitch():
    det = ae_plugins.detect([])
    avail = ae_plugins.preset_availability(det)["twitch-glitch"]
    assert not avail["available"]
    assert "Twitch" in avail["needs_message"]
    with pytest.raises(ValueError, match="Twitch"):
        ae_plugins.effect_stack("twitch-glitch", det)


def test_np_bool_look_field_refused():
    # np.bool_ is not a bool subclass, so it slipped past the guard
    # and float(np.True_) silently became a full-strength 1.0 field.
    with pytest.raises(ValueError, match="must be a number"):
        looks.Look(glow=np.True_).validated()
    with pytest.raises(ValueError, match="must be a number"):
        looks.Look.from_dict({"gamma": np.False_})
    # Ordinary numpy numbers still work.
    assert looks.Look(glow=np.float64(0.5)).validated().glow == 0.5
