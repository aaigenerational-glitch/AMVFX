"""v0.75.0: lightleak look field + Film Light Leak built-in,
Trapcode Sound Keys plugin preset, uint16 image scaling fix."""
import numpy as np
import pytest

from amvfx import ae_plugins, looks


def test_lightleak_warms_top_right_spares_opposite():
    img = np.zeros((64, 80, 3), dtype=np.float32)
    out = looks.apply_look(img, looks.Look("T", lightleak=1.0))
    # Warm wash at the leaking corner: red strongest, blue weakest.
    assert out[0, -1, 0] > out[0, -1, 1] > out[0, -1, 2] > 0.0
    # Opposite corner is untouched; falloff is gradual, not a step.
    assert out[-1, 0].max() == 0.0
    assert out[0, -1, 0] > out[32, 40, 0] > 0.0
    again = looks.apply_look(img, looks.Look("T", lightleak=1.0),
                             seed=9)
    assert np.array_equal(out, again)  # leak holds still per frame
    # Screen blend: an already-white frame cannot blow past white.
    white = np.ones((16, 16, 3), dtype=np.float32)
    assert np.allclose(
        looks.apply_look(white, looks.Look("T", lightleak=1.0)),
        white, atol=1e-6)
    odd = np.random.default_rng(0).random((37, 53, 3)).astype(
        np.float32)
    assert looks.apply_look(
        odd, looks.Look("T", lightleak=0.7)).shape == odd.shape


def test_film_light_leak_builtin_and_old_custom_look_loads():
    assert "Film Light Leak" in looks.look_names()
    assert len(looks.BUILTIN_LOOKS) == 72
    look = looks.builtin_look("Film Light Leak")
    assert look.lightleak > 0 and looks.has_spatial(look)
    old = looks.Look.from_dict({"name": "Old", "echo": 0.3})
    assert old.lightleak == 0.0 and old.echo == 0.3
    assert looks.Look("T", lightleak=9).validated().lightleak == 1.0


def test_lightleak_stripped_from_cube_lut():
    lut = looks.make_lut(looks.Look("T", lightleak=1.0), size=5)
    plain = looks.make_lut(looks.Look("T"), size=5)
    assert np.allclose(lut, plain)


def test_trapcode_sound_keys_unlocks_reactive_preset():
    effects = [{"displayName": "Trapcode Sound Keys",
                "matchName": "Trapcode Sound Keys",
                "category": "RG Trapcode", "version": "1"}]
    det = ae_plugins.detect(effects)
    assert det["trapcode-sound-keys"]["detected"]
    avail = ae_plugins.preset_availability(det)["sound-keys-reactive"]
    assert avail["available"] and avail["via"] == ["trapcode-sound-keys"]
    stack = ae_plugins.effect_stack("sound-keys-reactive", det)
    assert stack["match_name"] == "Trapcode Sound Keys"


def test_trapcode_sound_keys_locked_names_plugin():
    det = ae_plugins.detect([])
    avail = ae_plugins.preset_availability(det)["sound-keys-reactive"]
    assert not avail["available"]
    assert "Trapcode Sound Keys" in avail["needs_message"]
    with pytest.raises(ValueError, match="Trapcode Sound Keys"):
        ae_plugins.effect_stack("sound-keys-reactive", det)


def test_uint16_images_scale_instead_of_clipping_white():
    # A uint16 mid-grey used to fall through to the float clip and
    # grade as clipped white (every value above 1.0).
    mid = np.full((4, 4, 3), 32768, dtype=np.uint16)
    out = looks.apply_look(mid, looks.Look("T"))
    assert np.allclose(out, 32768 / 65535, atol=1e-5)
    lut = looks.make_lut(looks.Look("T"), size=2)
    assert np.allclose(looks.apply_lut(mid, lut), 32768 / 65535,
                       atol=1e-5)
    # uint8 scaling is unchanged.
    grey8 = np.full((4, 4, 3), 128, dtype=np.uint8)
    assert np.allclose(looks.apply_look(grey8, looks.Look("T")),
                       128 / 255, atol=1e-5)
    # Other integer dtypes have no known range: refused plainly
    # rather than clipped to white.
    for dtype in (np.int32, np.int16, np.uint32):
        bad = np.full((4, 4, 3), 128, dtype=dtype)
        with pytest.raises(ValueError, match="no known range"):
            looks.apply_look(bad, looks.Look("T"))
