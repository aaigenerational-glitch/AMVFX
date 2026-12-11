"""v0.64.0: scanlines look field + CRT Scanlines built-in, Trapcode
Shine light-rays plugin preset, numpy-integer grain seed fix."""
import numpy as np
import pytest

from amvfx import ae_plugins, looks


def test_scanlines_rows_oscillate_and_mean_holds():
    flat = np.full((180, 64, 3), 0.5, dtype=np.float32)
    out = looks.apply_look(flat, looks.Look("T", scanlines=1.0))
    row_mean = out[:, 0, 0]
    # Rows alternate bright/dark (the tube's line gaps) ...
    assert row_mean.max() > 0.6 and row_mean.min() < 0.4
    # ... while mean exposure is preserved and black stays black.
    assert abs(float(out.mean()) - 0.5) < 0.02
    black = np.zeros((90, 32, 3), dtype=np.float32)
    assert np.allclose(
        looks.apply_look(black, looks.Look("T", scanlines=1.0)),
        black, atol=1e-6)
    # Odd sizes do not crash or change shape; zero is a no-op.
    odd = np.random.default_rng(0).random((37, 53, 3)).astype(np.float32)
    assert looks.apply_look(odd, looks.Look("T", scanlines=0.7)).shape \
        == odd.shape
    assert np.allclose(looks.apply_look(odd, looks.Look("T")), odd,
                       atol=1e-6)


def test_crt_scanlines_builtin_and_old_custom_look_loads():
    assert "CRT Scanlines" in looks.look_names()
    assert len(looks.BUILTIN_LOOKS) == 72
    look = looks.builtin_look("CRT Scanlines")
    assert look.scanlines > 0 and looks.has_spatial(look)
    old = looks.Look.from_dict({"name": "Old", "mosaic": 0.3})
    assert old.scanlines == 0.0 and old.mosaic == 0.3
    assert looks.Look("T", scanlines=9).validated().scanlines == 1.0


def test_scanlines_stripped_from_cube_lut():
    lut = looks.make_lut(looks.Look("T", scanlines=1.0), size=5)
    plain = looks.make_lut(looks.Look("T"), size=5)
    assert np.allclose(lut, plain)


def test_trapcode_shine_unlocks_light_rays():
    effects = [{"displayName": "Trapcode Shine",
                "matchName": "RG Trapcode Shine",
                "category": "Trapcode", "version": "2026"}]
    det = ae_plugins.detect(effects)
    assert det["trapcode-shine"]["detected"]
    avail = ae_plugins.preset_availability(det)["light-rays"]
    assert avail["available"] and avail["via"] == ["trapcode-shine"]
    stack = ae_plugins.effect_stack("light-rays", det)
    assert stack["match_name"] == "RG Trapcode Shine"


def test_light_rays_locked_names_trapcode_shine():
    det = ae_plugins.detect([])
    avail = ae_plugins.preset_availability(det)["light-rays"]
    assert not avail["available"]
    assert "Trapcode Shine" in avail["needs_message"]
    with pytest.raises(ValueError, match="Trapcode Shine"):
        ae_plugins.effect_stack("light-rays", det)


def test_numpy_integer_grain_seed_accepted():
    img = np.full((32, 32, 3), 0.5, dtype=np.float32)
    look = looks.Look("T", grain=0.5)
    # Sequence code counting frames with numpy hands over np.int64;
    # it used to raise ValueError and break grain on sequences.
    a = looks.apply_look(img, look, seed=np.int64(7))
    b = looks.apply_look(img, look, seed=7)
    assert np.allclose(a, b)
    with pytest.raises(ValueError, match="non-negative integer"):
        looks.apply_look(img, look, seed=np.int64(-1))
    with pytest.raises(ValueError, match="non-negative integer"):
        looks.apply_look(img, look, seed=True)
