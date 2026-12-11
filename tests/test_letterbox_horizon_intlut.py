"""v0.76.0: letterbox look field + Cinema Bars built-in,
Trapcode Horizon plugin preset, integer LUT scaling fix."""
import numpy as np
import pytest

from amvfx import ae_plugins, looks


def test_letterbox_bars_black_centre_untouched():
    img = np.full((100, 80, 3), 0.6, dtype=np.float32)
    out = looks.apply_look(img, looks.Look("T", letterbox=1.0))
    # Full strength: ~14 rows of pure black top and bottom.
    assert out[0].max() == 0.0 and out[-1].max() == 0.0
    assert out[10].max() == 0.0 and out[-11].max() == 0.0
    # Centre untouched; feather row is between black and full.
    assert np.allclose(out[50], 0.6)
    assert 0.0 < out[14].max() <= 0.6
    # Bars hold still frame to frame (seed-independent) and stay
    # pure black even with grain on (applied last).
    grainy = looks.apply_look(
        img, looks.Look("T", letterbox=1.0, grain=1.0), seed=3)
    assert grainy[0].max() == 0.0 and grainy[-1].max() == 0.0
    again = looks.apply_look(img, looks.Look("T", letterbox=1.0),
                             seed=9)
    assert np.array_equal(out, again)
    # Half strength = roughly half-height bars.
    half = looks.apply_look(img, looks.Look("T", letterbox=0.5))
    assert half[3].max() == 0.0 and half[10].max() > 0.0
    odd = np.random.default_rng(0).random((37, 53, 3)).astype(
        np.float32)
    assert looks.apply_look(
        odd, looks.Look("T", letterbox=0.7)).shape == odd.shape


def test_cinema_bars_builtin_and_old_custom_look_loads():
    assert "Cinema Bars" in looks.look_names()
    assert len(looks.BUILTIN_LOOKS) == 72
    look = looks.builtin_look("Cinema Bars")
    assert look.letterbox > 0 and looks.has_spatial(look)
    old = looks.Look.from_dict({"name": "Old", "lightleak": 0.3})
    assert old.letterbox == 0.0 and old.lightleak == 0.3
    assert looks.Look("T", letterbox=9).validated().letterbox == 1.0


def test_letterbox_stripped_from_cube_lut():
    lut = looks.make_lut(looks.Look("T", letterbox=1.0), size=5)
    plain = looks.make_lut(looks.Look("T"), size=5)
    assert np.allclose(lut, plain)


def test_trapcode_horizon_unlocks_backdrop_preset():
    effects = [{"displayName": "Trapcode Horizon",
                "matchName": "Trapcode Horizon",
                "category": "RG Trapcode", "version": "1"}]
    det = ae_plugins.detect(effects)
    assert det["trapcode-horizon"]["detected"]
    avail = ae_plugins.preset_availability(det)["horizon-backdrop"]
    assert avail["available"] and avail["via"] == ["trapcode-horizon"]
    stack = ae_plugins.effect_stack("horizon-backdrop", det)
    assert stack["match_name"] == "Trapcode Horizon"


def test_trapcode_horizon_locked_names_plugin():
    det = ae_plugins.detect([])
    avail = ae_plugins.preset_availability(det)["horizon-backdrop"]
    assert not avail["available"]
    assert "Trapcode Horizon" in avail["needs_message"]
    with pytest.raises(ValueError, match="Trapcode Horizon"):
        ae_plugins.effect_stack("horizon-backdrop", det)


def test_integer_luts_scale_instead_of_clipping_white():
    # An 8/16-bit LUT used to fall through to the float clip, so
    # every entry above 1 applied as clipped white.
    img = np.full((4, 4, 3), 0.5, dtype=np.float32)
    lut8 = np.full((2, 2, 2, 3), 128, dtype=np.uint8)
    assert np.allclose(looks.apply_lut(img, lut8), 128 / 255,
                       atol=1e-5)
    lut16 = np.full((2, 2, 2, 3), 32768, dtype=np.uint16)
    assert np.allclose(looks.apply_lut(img, lut16), 32768 / 65535,
                       atol=1e-5)
    # Float LUTs unchanged.
    lut_f = np.full((2, 2, 2, 3), 0.25, dtype=np.float32)
    assert np.allclose(looks.apply_lut(img, lut_f), 0.25, atol=1e-6)
    # Other integer dtypes have no known range: refused plainly
    # rather than clipped to white.
    for dtype in (np.int32, np.int16, np.uint32):
        bad = np.full((2, 2, 2, 3), 128, dtype=dtype)
        with pytest.raises(ValueError, match="no known range"):
            looks.apply_lut(img, bad)
