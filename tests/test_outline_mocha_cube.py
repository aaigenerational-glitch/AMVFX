"""v0.62.0: outline look field + Toon Outline built-in, Mocha Pro
planar-track plugin preset, .cube title control-character fix."""
import numpy as np
import pytest

from amvfx import ae_plugins, looks


def test_outline_inks_step_edge_and_spares_flat():
    img = np.full((96, 96, 3), 0.85, dtype=np.float32)
    img[:, 48:] = 0.25  # hard vertical step at x=48
    out = looks.apply_look(img, looks.Look("T", outline=1.0))
    # Ink line at the boundary, interiors far from it untouched.
    assert out[48, 47].max() < 0.85 - 0.15
    assert out[48, 48].max() < 0.25
    assert np.allclose(out[48, 8], 0.85, atol=1e-5)
    assert np.allclose(out[48, 88], 0.25, atol=1e-5)
    flat = np.full((64, 64, 3), 0.5, dtype=np.float32)
    assert np.allclose(
        looks.apply_look(flat, looks.Look("T", outline=1.0)),
        flat, atol=1e-5)
    # A gentle ramp is shading, not an edge: no ink line.
    ramp = np.tile(np.linspace(0.4, 0.6, 96, dtype=np.float32),
                   (96, 1))[..., None].repeat(3, axis=2)
    assert np.allclose(
        looks.apply_look(ramp, looks.Look("T", outline=1.0)),
        ramp, atol=0.02)


def test_toon_outline_builtin_and_old_custom_look_loads():
    assert "Toon Outline" in looks.look_names()
    assert len(looks.BUILTIN_LOOKS) == 72
    look = looks.builtin_look("Toon Outline")
    assert look.outline > 0 and looks.has_spatial(look)
    old = looks.Look.from_dict({"name": "Old", "halftone": 0.3})
    assert old.outline == 0.0 and old.halftone == 0.3
    assert looks.Look("T", outline=9).validated().outline == 1.0


def test_outline_stripped_from_cube_lut():
    lut = looks.make_lut(looks.Look("T", outline=1.0), size=5)
    plain = looks.make_lut(looks.Look("T"), size=5)
    assert np.allclose(lut, plain)


def test_mocha_unlocks_planar_track():
    effects = [{"displayName": "Mocha Pro",
                "matchName": "BorisFX Mocha Pro",
                "category": "Boris FX", "version": "2026"}]
    det = ae_plugins.detect(effects)
    assert det["mocha-pro"]["detected"]
    avail = ae_plugins.preset_availability(det)["planar-track"]
    assert avail["available"] and avail["via"] == ["mocha-pro"]
    stack = ae_plugins.effect_stack("planar-track", det)
    assert stack["match_name"] == "BorisFX Mocha Pro"


def test_planar_track_locked_names_mocha():
    det = ae_plugins.detect([])
    avail = ae_plugins.preset_availability(det)["planar-track"]
    assert not avail["available"]
    assert "Mocha Pro" in avail["needs_message"]
    with pytest.raises(ValueError, match="Mocha Pro"):
        ae_plugins.effect_stack("planar-track", det)


def test_cube_title_control_chars_roundtrip(tmp_path):
    # A \r in the title used to split the TITLE line, so the file
    # AMVFX just wrote failed read-back as a bad .cube row.
    lut = looks.make_lut(looks.Look("T"), size=2)
    p = tmp_path / "look.cube"
    looks.write_cube(str(p), lut, title="My\rLook\t#1")
    back = looks.read_cube(str(p))
    assert back.shape == (2, 2, 2, 3)
    assert np.allclose(back, lut, atol=1e-6)
