"""v0.65.0: fisheye look field + Fisheye Pop built-in, Trapcode Form
audio-reactive particles plugin preset, make_lut size fix."""
import numpy as np
import pytest

from amvfx import ae_plugins, looks


def test_fisheye_bulges_centre_and_anchors_edges():
    # A bright dot right of centre must move outward (centre
    # magnification), while a flat frame is unchanged.
    img = np.zeros((101, 101, 3), dtype=np.float32)
    img[50, 65] = 1.0
    out = looks.apply_look(img, looks.Look("T", fisheye=1.0))
    peak_x = int(np.unravel_index(np.argmax(out[..., 0]),
                                  out.shape[:2])[1])
    assert peak_x > 65
    flat = np.full((64, 80, 3), 0.4, dtype=np.float32)
    assert np.allclose(
        looks.apply_look(flat, looks.Look("T", fisheye=1.0)),
        flat, atol=1e-6)
    odd = np.random.default_rng(0).random((37, 53, 3)).astype(np.float32)
    assert looks.apply_look(odd, looks.Look("T", fisheye=0.7)).shape \
        == odd.shape
    assert np.allclose(looks.apply_look(odd, looks.Look("T")), odd,
                       atol=1e-6)


def test_fisheye_pop_builtin_and_old_custom_look_loads():
    assert "Fisheye Pop" in looks.look_names()
    assert len(looks.BUILTIN_LOOKS) == 72
    look = looks.builtin_look("Fisheye Pop")
    assert look.fisheye > 0 and looks.has_spatial(look)
    old = looks.Look.from_dict({"name": "Old", "scanlines": 0.3})
    assert old.fisheye == 0.0 and old.scanlines == 0.3
    assert looks.Look("T", fisheye=9).validated().fisheye == 1.0


def test_fisheye_stripped_from_cube_lut():
    lut = looks.make_lut(looks.Look("T", fisheye=1.0), size=5)
    plain = looks.make_lut(looks.Look("T"), size=5)
    assert np.allclose(lut, plain)


def test_trapcode_form_unlocks_audio_particles():
    effects = [{"displayName": "Trapcode Form",
                "matchName": "RG Trapcode Form",
                "category": "Trapcode", "version": "2026"}]
    det = ae_plugins.detect(effects)
    assert det["trapcode-form"]["detected"]
    avail = ae_plugins.preset_availability(det)["audio-particles"]
    assert avail["available"] and avail["via"] == ["trapcode-form"]
    stack = ae_plugins.effect_stack("audio-particles", det)
    assert stack["match_name"] == "RG Trapcode Form"


def test_audio_particles_locked_names_trapcode_form():
    det = ae_plugins.detect([])
    avail = ae_plugins.preset_availability(det)["audio-particles"]
    assert not avail["available"]
    assert "Trapcode Form" in avail["needs_message"]
    with pytest.raises(ValueError, match="Trapcode Form"):
        ae_plugins.effect_stack("audio-particles", det)


def test_make_lut_size_numpy_and_nonfinite():
    # np.int64 (from sequence code) used to be rejected, and
    # size=inf leaked a raw OverflowError past the ValueError
    # callers catch.
    lut = looks.make_lut(looks.Look("T"), size=np.int64(5))
    assert lut.shape == (5, 5, 5, 3)
    for bad in (float("inf"), float("-inf"), float("nan"), True, 1, 129):
        with pytest.raises(ValueError, match="LUT size"):
            looks.make_lut(looks.Look("T"), size=bad)
