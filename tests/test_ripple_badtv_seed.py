"""v0.68.0: ripple look field + Ripple Wave built-in, Bad TV
bad-tv plugin preset, huge-seed glitch crash fix."""
import numpy as np
import pytest

from amvfx import ae_plugins, looks


def _stripes(h=96, w=128):
    img = np.zeros((h, w, 3), dtype=np.float32)
    img[:, ::16] = 1.0  # vertical stripes: a sideways sway shows
    img[::16, :] = 0.5
    return img


def test_ripple_warps_spares_flat_and_is_seeded():
    img = _stripes()
    out = looks.apply_look(img, looks.Look("T", ripple=1.0), seed=3)
    assert not np.array_equal(out, img)  # frame actually warps
    again = looks.apply_look(img, looks.Look("T", ripple=1.0), seed=3)
    assert np.array_equal(out, again)  # same seed, same wave
    other = looks.apply_look(img, looks.Look("T", ripple=1.0), seed=4)
    assert not np.array_equal(out, other)  # phase flows per frame
    flat = np.full((64, 80, 3), 0.5, dtype=np.float32)
    assert np.allclose(
        looks.apply_look(flat, looks.Look("T", ripple=1.0)), flat,
        atol=1e-6)
    odd = np.random.default_rng(0).random((37, 53, 3)).astype(np.float32)
    assert looks.apply_look(
        odd, looks.Look("T", ripple=0.7)).shape == odd.shape


def test_ripple_wave_builtin_and_old_custom_look_loads():
    assert "Ripple Wave" in looks.look_names()
    assert len(looks.BUILTIN_LOOKS) == 72
    look = looks.builtin_look("Ripple Wave")
    assert look.ripple > 0 and looks.has_spatial(look)
    old = looks.Look.from_dict({"name": "Old", "glitch": 0.3})
    assert old.ripple == 0.0 and old.glitch == 0.3
    assert looks.Look("T", ripple=9).validated().ripple == 1.0


def test_ripple_stripped_from_cube_lut():
    lut = looks.make_lut(looks.Look("T", ripple=1.0), size=5)
    plain = looks.make_lut(looks.Look("T"), size=5)
    assert np.allclose(lut, plain)


def test_bad_tv_unlocks_bad_tv_preset():
    effects = [{"displayName": "Bad TV", "matchName": "Rowbyte Bad TV",
                "category": "Rowbyte", "version": "2"}]
    det = ae_plugins.detect(effects)
    assert det["bad-tv"]["detected"]
    avail = ae_plugins.preset_availability(det)["bad-tv"]
    assert avail["available"] and avail["via"] == ["bad-tv"]
    stack = ae_plugins.effect_stack("bad-tv", det)
    assert stack["match_name"] == "Rowbyte Bad TV"


def test_bad_tv_locked_names_bad_tv():
    det = ae_plugins.detect([])
    avail = ae_plugins.preset_availability(det)["bad-tv"]
    assert not avail["available"]
    assert "Bad TV" in avail["needs_message"]
    with pytest.raises(ValueError, match="Bad TV"):
        ae_plugins.effect_stack("bad-tv", det)


def test_huge_seed_no_longer_crashes_glitch_or_grain():
    img = _stripes()
    huge = 10 ** 30  # e.g. a nanosecond timestamp used as a seed
    out = looks.apply_look(img, looks.Look("T", glitch=0.7), seed=huge)
    assert out.shape == img.shape and np.all(np.isfinite(out))
    out = looks.apply_look(
        img, looks.Look("T", grain=0.5, ripple=0.5), seed=huge)
    assert out.shape == img.shape and np.all(np.isfinite(out))
    # Ordinary frame-count seeds are unchanged by the normalisation.
    a = looks.apply_look(img, looks.Look("T", glitch=0.7), seed=7)
    b = looks.apply_look(img, looks.Look("T", glitch=0.7), seed=7)
    assert np.array_equal(a, b)
