"""v0.73.0: motionblur look field + Motion Rush built-in, Trapcode
Tao plugin preset, non-numeric image dtype refusal."""
import numpy as np
import pytest

from amvfx import ae_plugins, looks


def test_motionblur_smears_sideways_spares_flat():
    img = np.zeros((64, 128, 3), dtype=np.float32)
    img[28:36, 60:68] = 1.0  # bright block
    out = looks.apply_look(img, looks.Look("T", motionblur=1.0))
    assert not np.array_equal(out, img)
    # Trail spreads horizontally from the block, not vertically.
    assert out[32, 72].max() > 0.0
    assert out[20, 64].max() == 0.0
    again = looks.apply_look(img, looks.Look("T", motionblur=1.0),
                             seed=9)
    assert np.array_equal(out, again)  # smear holds still per frame
    flat = np.full((64, 80, 3), 0.5, dtype=np.float32)
    assert np.allclose(
        looks.apply_look(flat, looks.Look("T", motionblur=1.0)),
        flat, atol=1e-6)
    odd = np.random.default_rng(0).random((37, 53, 3)).astype(
        np.float32)
    assert looks.apply_look(
        odd, looks.Look("T", motionblur=0.7)).shape == odd.shape


def test_motion_rush_builtin_and_old_custom_look_loads():
    assert "Motion Rush" in looks.look_names()
    assert len(looks.BUILTIN_LOOKS) == 72
    look = looks.builtin_look("Motion Rush")
    assert look.motionblur > 0 and looks.has_spatial(look)
    old = looks.Look.from_dict({"name": "Old", "spinblur": 0.3})
    assert old.motionblur == 0.0 and old.spinblur == 0.3
    assert looks.Look(
        "T", motionblur=9).validated().motionblur == 1.0


def test_motionblur_stripped_from_cube_lut():
    lut = looks.make_lut(looks.Look("T", motionblur=1.0), size=5)
    plain = looks.make_lut(looks.Look("T"), size=5)
    assert np.allclose(lut, plain)


def test_trapcode_tao_unlocks_ribbons_preset():
    effects = [{"displayName": "Trapcode Tao",
                "matchName": "Trapcode Tao",
                "category": "RG Trapcode", "version": "1"}]
    det = ae_plugins.detect(effects)
    assert det["trapcode-tao"]["detected"]
    avail = ae_plugins.preset_availability(det)["tao-ribbons"]
    assert avail["available"] and avail["via"] == ["trapcode-tao"]
    stack = ae_plugins.effect_stack("tao-ribbons", det)
    assert stack["match_name"] == "Trapcode Tao"


def test_trapcode_tao_locked_names_plugin():
    det = ae_plugins.detect([])
    avail = ae_plugins.preset_availability(det)["tao-ribbons"]
    assert not avail["available"]
    assert "Trapcode Tao" in avail["needs_message"]
    with pytest.raises(ValueError, match="Trapcode Tao"):
        ae_plugins.effect_stack("tao-ribbons", det)


def test_non_numeric_image_dtypes_refused():
    # astype(float) silently coerced bool masks to 0/1, string
    # arrays ("0.5") to numbers and datetimes to day counts.
    for bad in (np.ones((4, 4, 3), dtype=bool),
                np.full((4, 4, 3), "0.5"),
                np.full((4, 4, 3), 0.5, dtype=object),
                np.zeros((4, 4, 3), dtype="datetime64[D]")):
        with pytest.raises(ValueError, match="numeric pixels"):
            looks.apply_look(bad, looks.Look("T"))
    # Ordinary numeric inputs still grade fine.
    for good in (np.full((4, 4, 3), 128, dtype=np.uint8),
                 np.full((4, 4, 3), 0.5, dtype=np.float64),
                 [[[0.5, 0.5, 0.5]]]):
        out = looks.apply_look(good, looks.Look("T"))
        assert out.shape[-1] == 3
