"""v0.66.0: speedlines look field + Speed Lines built-in, Trapcode
Starglow star-glow plugin preset, complex-input refusal."""
import numpy as np
import pytest

from amvfx import ae_plugins, looks


def test_speedlines_darkens_edges_spares_centre_and_black():
    img = np.full((161, 161, 3), 0.8, dtype=np.float32)
    out = looks.apply_look(img, looks.Look("T", speedlines=1.0))
    # Centre stays clear where the character sits.
    assert np.allclose(out[75:86, 75:86], 0.8, atol=1e-6)
    # Edges gain dark radial streaks: mean drops, some pixels much
    # darker, gaps between lines stay near the original tone.
    edge = out[:12]
    assert edge.mean() < 0.78
    assert edge.min() < 0.55
    assert edge.max() > 0.75
    # Deterministic frame to frame, and pure black stays black.
    again = looks.apply_look(img, looks.Look("T", speedlines=1.0))
    assert np.array_equal(out, again)
    black = np.zeros((64, 80, 3), dtype=np.float32)
    assert np.allclose(
        looks.apply_look(black, looks.Look("T", speedlines=1.0)),
        black, atol=1e-6)
    odd = np.random.default_rng(0).random((37, 53, 3)).astype(np.float32)
    assert looks.apply_look(
        odd, looks.Look("T", speedlines=0.7)).shape == odd.shape


def test_speed_lines_builtin_and_old_custom_look_loads():
    assert "Speed Lines" in looks.look_names()
    assert len(looks.BUILTIN_LOOKS) == 72
    look = looks.builtin_look("Speed Lines")
    assert look.speedlines > 0 and looks.has_spatial(look)
    old = looks.Look.from_dict({"name": "Old", "fisheye": 0.3})
    assert old.speedlines == 0.0 and old.fisheye == 0.3
    assert looks.Look("T", speedlines=9).validated().speedlines == 1.0


def test_speedlines_stripped_from_cube_lut():
    lut = looks.make_lut(looks.Look("T", speedlines=1.0), size=5)
    plain = looks.make_lut(looks.Look("T"), size=5)
    assert np.allclose(lut, plain)


def test_trapcode_starglow_unlocks_star_glow():
    effects = [{"displayName": "Trapcode Starglow",
                "matchName": "RG Trapcode Starglow",
                "category": "Trapcode", "version": "2026"}]
    det = ae_plugins.detect(effects)
    assert det["trapcode-starglow"]["detected"]
    avail = ae_plugins.preset_availability(det)["star-glow"]
    assert avail["available"] and avail["via"] == ["trapcode-starglow"]
    stack = ae_plugins.effect_stack("star-glow", det)
    assert stack["match_name"] == "RG Trapcode Starglow"


def test_star_glow_locked_names_trapcode_starglow():
    det = ae_plugins.detect([])
    avail = ae_plugins.preset_availability(det)["star-glow"]
    assert not avail["available"]
    assert "Trapcode Starglow" in avail["needs_message"]
    with pytest.raises(ValueError, match="Trapcode Starglow"):
        ae_plugins.effect_stack("star-glow", det)


def test_complex_image_and_lut_refused_plainly(tmp_path):
    # astype(float) used to silently discard the imaginary part and
    # grade the wrong image behind a lone ComplexWarning.
    img = np.ones((4, 4, 3), dtype=complex) * (0.5 + 2j)
    with pytest.raises(ValueError, match="complex"):
        looks.apply_look(img, looks.Look())
    lut = np.ones((2, 2, 2, 3), dtype=complex)
    real = np.full((4, 4, 3), 0.5, dtype=np.float32)
    with pytest.raises(ValueError, match="complex"):
        looks.apply_lut(real, lut)
    with pytest.raises(ValueError, match="complex"):
        looks.write_cube(tmp_path / "x.cube", lut)
    # Real inputs still work.
    assert looks.apply_look(real, looks.Look()).shape == real.shape
