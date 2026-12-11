"""v0.63.0: mosaic look field + Pixel Mosaic built-in, Flicker Free
deflicker plugin preset, apply_lut size-1/non-finite guard."""
import numpy as np
import pytest

from amvfx import ae_plugins, looks


def test_mosaic_blocks_gradient_and_spares_flat():
    ramp = np.tile(np.linspace(0.0, 1.0, 96, dtype=np.float32),
                   (96, 1))[..., None].repeat(3, axis=2)
    out = looks.apply_look(ramp, looks.Look("T", mosaic=1.0))
    # Piecewise-constant blocks: neighbours inside a block match,
    # and the blocky result differs from the smooth ramp.
    assert np.allclose(out[48, 10], out[48, 11], atol=1e-6)
    assert not np.allclose(out, ramp, atol=0.01)
    # Mean colour is preserved (block averaging, no exposure shift).
    assert abs(float(out.mean()) - float(ramp.mean())) < 0.02
    flat = np.full((64, 64, 3), 0.5, dtype=np.float32)
    assert np.allclose(
        looks.apply_look(flat, looks.Look("T", mosaic=1.0)),
        flat, atol=1e-5)
    # Odd sizes do not crash or change shape.
    odd = np.random.default_rng(0).random((37, 53, 3)).astype(np.float32)
    assert looks.apply_look(odd, looks.Look("T", mosaic=0.7)).shape \
        == odd.shape


def test_pixel_mosaic_builtin_and_old_custom_look_loads():
    assert "Pixel Mosaic" in looks.look_names()
    assert len(looks.BUILTIN_LOOKS) == 72
    look = looks.builtin_look("Pixel Mosaic")
    assert look.mosaic > 0 and looks.has_spatial(look)
    old = looks.Look.from_dict({"name": "Old", "outline": 0.3})
    assert old.mosaic == 0.0 and old.outline == 0.3
    assert looks.Look("T", mosaic=9).validated().mosaic == 1.0


def test_mosaic_stripped_from_cube_lut():
    lut = looks.make_lut(looks.Look("T", mosaic=1.0), size=5)
    plain = looks.make_lut(looks.Look("T"), size=5)
    assert np.allclose(lut, plain)


def test_flicker_free_unlocks_deflicker():
    effects = [{"displayName": "Flicker Free",
                "matchName": "Digital Anarchy Flicker Free",
                "category": "Digital Anarchy", "version": "2026"}]
    det = ae_plugins.detect(effects)
    assert det["flicker-free"]["detected"]
    avail = ae_plugins.preset_availability(det)["deflicker"]
    assert avail["available"] and avail["via"] == ["flicker-free"]
    stack = ae_plugins.effect_stack("deflicker", det)
    assert stack["match_name"] == "Digital Anarchy Flicker Free"


def test_deflicker_locked_names_flicker_free():
    det = ae_plugins.detect([])
    avail = ae_plugins.preset_availability(det)["deflicker"]
    assert not avail["available"]
    assert "Flicker Free" in avail["needs_message"]
    with pytest.raises(ValueError, match="Flicker Free"):
        ae_plugins.effect_stack("deflicker", det)


def test_apply_lut_refuses_size1_and_nonfinite():
    img = np.zeros((2, 2, 3), dtype=np.float32)
    # A 1x1x1 LUT used to silently apply as a constant colour.
    with pytest.raises(ValueError, match="at least 2"):
        looks.apply_lut(img, np.ones((1, 1, 1, 3)))
    lut = looks.make_lut(looks.Look("T"), size=2).astype(np.float64)
    lut[0, 0, 0, 0] = np.nan
    with pytest.raises(ValueError, match="non-finite"):
        looks.apply_lut(img, lut)
