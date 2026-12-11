"""v0.74.0: echo look field + Ghost Echo built-in, Trapcode Lux
plugin preset, non-numeric LUT dtype refusal."""
import numpy as np
import pytest

from amvfx import ae_plugins, looks


def test_echo_ghosts_trail_up_left_spares_flat():
    img = np.zeros((64, 128, 3), dtype=np.float32)
    img[28:36, 60:68] = 1.0  # bright block
    out = looks.apply_look(img, looks.Look("T", echo=1.0))
    assert not np.array_equal(out, img)
    # Distinct fading afterimages trail up-left of the block;
    # nothing is invented down-right of it.
    assert 0.0 < out[32, 55].max() < 1.0
    assert out[32, 72].max() == 0.0
    assert out[40, 64].max() == 0.0
    again = looks.apply_look(img, looks.Look("T", echo=1.0), seed=9)
    assert np.array_equal(out, again)  # ghosts hold still per frame
    flat = np.full((64, 80, 3), 0.5, dtype=np.float32)
    assert np.allclose(
        looks.apply_look(flat, looks.Look("T", echo=1.0)),
        flat, atol=1e-6)
    odd = np.random.default_rng(0).random((37, 53, 3)).astype(
        np.float32)
    assert looks.apply_look(
        odd, looks.Look("T", echo=0.7)).shape == odd.shape


def test_ghost_echo_builtin_and_old_custom_look_loads():
    assert "Ghost Echo" in looks.look_names()
    assert len(looks.BUILTIN_LOOKS) == 72
    look = looks.builtin_look("Ghost Echo")
    assert look.echo > 0 and looks.has_spatial(look)
    old = looks.Look.from_dict({"name": "Old", "motionblur": 0.3})
    assert old.echo == 0.0 and old.motionblur == 0.3
    assert looks.Look("T", echo=9).validated().echo == 1.0


def test_echo_stripped_from_cube_lut():
    lut = looks.make_lut(looks.Look("T", echo=1.0), size=5)
    plain = looks.make_lut(looks.Look("T"), size=5)
    assert np.allclose(lut, plain)


def test_trapcode_lux_unlocks_flare_preset():
    effects = [{"displayName": "Trapcode Lux",
                "matchName": "Trapcode Lux",
                "category": "RG Trapcode", "version": "1"}]
    det = ae_plugins.detect(effects)
    assert det["trapcode-lux"]["detected"]
    avail = ae_plugins.preset_availability(det)["lux-flare"]
    assert avail["available"] and avail["via"] == ["trapcode-lux"]
    stack = ae_plugins.effect_stack("lux-flare", det)
    assert stack["match_name"] == "Trapcode Lux"


def test_trapcode_lux_locked_names_plugin():
    det = ae_plugins.detect([])
    avail = ae_plugins.preset_availability(det)["lux-flare"]
    assert not avail["available"]
    assert "Trapcode Lux" in avail["needs_message"]
    with pytest.raises(ValueError, match="Trapcode Lux"):
        ae_plugins.effect_stack("lux-flare", det)


def test_non_numeric_lut_dtypes_refused(tmp_path):
    # astype(float) silently coerced a bool LUT to 0/1, a string
    # LUT ("0.5") to numbers and datetimes to day counts in both
    # apply_lut and write_cube.
    img = np.full((4, 4, 3), 0.5, dtype=np.float32)
    for bad in (np.ones((2, 2, 2, 3), dtype=bool),
                np.full((2, 2, 2, 3), "0.5"),
                np.full((2, 2, 2, 3), 0.5, dtype=object),
                np.zeros((2, 2, 2, 3), dtype="datetime64[D]")):
        with pytest.raises(ValueError, match="numeric values"):
            looks.apply_lut(img, bad)
        with pytest.raises(ValueError, match="numeric values"):
            looks.write_cube(str(tmp_path / "x.cube"), bad)
    # Ordinary numeric LUTs still apply and write fine.
    good = looks.make_lut(looks.Look("T"), size=2)
    assert looks.apply_lut(img, good).shape == img.shape
    looks.write_cube(str(tmp_path / "ok.cube"), good)
