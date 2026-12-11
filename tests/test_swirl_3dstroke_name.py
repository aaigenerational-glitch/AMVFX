"""v0.69.0: swirl look field + Vortex Swirl built-in, Trapcode
3D Stroke plugin preset, null/non-string look-name fix."""
import numpy as np
import pytest

from amvfx import ae_plugins, looks


def _stripes(h=96, w=128):
    img = np.zeros((h, w, 3), dtype=np.float32)
    img[:, ::16] = 1.0
    img[::16, :] = 0.5
    return img


def test_swirl_warps_spares_flat_and_is_seeded():
    img = _stripes()
    out = looks.apply_look(img, looks.Look("T", swirl=1.0), seed=3)
    assert not np.array_equal(out, img)  # frame actually twists
    again = looks.apply_look(img, looks.Look("T", swirl=1.0), seed=3)
    assert np.array_equal(out, again)  # same seed, same twist
    other = looks.apply_look(img, looks.Look("T", swirl=1.0), seed=4)
    assert not np.array_equal(out, other)  # twist advances per frame
    flat = np.full((64, 80, 3), 0.5, dtype=np.float32)
    assert np.allclose(
        looks.apply_look(flat, looks.Look("T", swirl=1.0)), flat,
        atol=1e-6)
    odd = np.random.default_rng(0).random((37, 53, 3)).astype(np.float32)
    assert looks.apply_look(
        odd, looks.Look("T", swirl=0.7)).shape == odd.shape


def test_vortex_swirl_builtin_and_old_custom_look_loads():
    assert "Vortex Swirl" in looks.look_names()
    assert len(looks.BUILTIN_LOOKS) == 72
    look = looks.builtin_look("Vortex Swirl")
    assert look.swirl > 0 and looks.has_spatial(look)
    old = looks.Look.from_dict({"name": "Old", "ripple": 0.3})
    assert old.swirl == 0.0 and old.ripple == 0.3
    assert looks.Look("T", swirl=9).validated().swirl == 1.0


def test_swirl_stripped_from_cube_lut():
    lut = looks.make_lut(looks.Look("T", swirl=1.0), size=5)
    plain = looks.make_lut(looks.Look("T"), size=5)
    assert np.allclose(lut, plain)


def test_3d_stroke_unlocks_3d_stroke_preset():
    effects = [{"displayName": "Trapcode 3D Stroke",
                "matchName": "RG Trapcode 3D Stroke",
                "category": "Trapcode", "version": "3"}]
    det = ae_plugins.detect(effects)
    assert det["trapcode-3d-stroke"]["detected"]
    avail = ae_plugins.preset_availability(det)["3d-stroke"]
    assert avail["available"] and avail["via"] == ["trapcode-3d-stroke"]
    stack = ae_plugins.effect_stack("3d-stroke", det)
    assert stack["match_name"] == "RG Trapcode 3D Stroke"


def test_3d_stroke_locked_names_trapcode_3d_stroke():
    det = ae_plugins.detect([])
    avail = ae_plugins.preset_availability(det)["3d-stroke"]
    assert not avail["available"]
    assert "Trapcode 3D Stroke" in avail["needs_message"]
    with pytest.raises(ValueError, match="Trapcode 3D Stroke"):
        ae_plugins.effect_stack("3d-stroke", det)


def test_null_or_nonstring_look_name_falls_back():
    # "name": null in an imported preset used to become a look
    # literally named "None"; bytes became "b'x'".
    assert looks.Look.from_dict({"name": None}).name == "Look"
    assert looks.Look(name=b"x").validated().name == "Look"
    assert looks.Look(name=123).validated().name == "Look"
    assert looks.Look(name="   ").validated().name == "Look"
    assert looks.Look(name="  My Look  ").validated().name == "My Look"
