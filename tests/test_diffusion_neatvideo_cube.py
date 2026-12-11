"""v0.58.0: soft-focus diffusion look field + Soft Diffusion built-in,
Neat Video denoise plugin preset, .cube keyword-prefix bug fix."""
import numpy as np
import pytest

from amvfx import ae_plugins, looks


def _edge():
    img = np.zeros((64, 64, 3), dtype=np.float32)
    img[:, 32:] = 1.0
    return img


def test_diffusion_softens_edge_but_flat_frame_unchanged():
    out = looks.apply_look(_edge(), looks.Look("T", diffusion=1.0))
    # Edge columns move toward mid-grey (melted), far sides stay put.
    assert 0.05 < out[32, 31, 0] < 0.5
    assert 0.5 < out[32, 32, 0] < 0.95
    assert out[32, 0, 0] == pytest.approx(0.0, abs=0.01)
    flat = np.full((32, 32, 3), 0.4, dtype=np.float32)
    assert np.allclose(
        looks.apply_look(flat, looks.Look("T", diffusion=1.0)), flat,
        atol=1e-5)


def test_soft_diffusion_builtin_and_old_custom_look_loads():
    assert "Soft Diffusion" in looks.look_names()
    assert len(looks.BUILTIN_LOOKS) == 72
    look = looks.builtin_look("Soft Diffusion")
    assert look.diffusion > 0 and looks.has_spatial(look)
    # A custom look saved before diffusion existed loads unchanged.
    old = looks.Look.from_dict({"name": "Old", "glow": 0.3})
    assert old.diffusion == 0.0 and old.glow == 0.3
    # Clamped like every other spatial field.
    assert looks.Look("T", diffusion=9).validated().diffusion == 1.0


def test_diffusion_stripped_from_cube_lut():
    lut = looks.make_lut(looks.Look("T", diffusion=1.0), size=5)
    plain = looks.make_lut(looks.Look("T"), size=5)
    assert np.allclose(lut, plain)


def test_neat_video_unlocks_denoise():
    effects = [{"displayName": "Reduce Noise v6",
                "matchName": "NeatVideoReduceNoise",
                "category": "Neat Video", "version": "6"}]
    det = ae_plugins.detect(effects)
    assert det["neat-video"]["detected"]
    avail = ae_plugins.preset_availability(det)["denoise"]
    assert avail["available"] and avail["via"] == ["neat-video"]
    stack = ae_plugins.effect_stack("denoise", det)
    assert stack["match_name"] == "NeatVideoReduceNoise"


def test_denoise_locked_names_neat_video():
    det = ae_plugins.detect([])
    avail = ae_plugins.preset_availability(det)["denoise"]
    assert not avail["available"]
    assert "Neat Video" in avail["needs_message"]
    with pytest.raises(ValueError, match="Neat Video"):
        ae_plugins.effect_stack("denoise", det)


def test_cube_keyword_prefix_is_not_the_keyword(tmp_path):
    # "LUT_3D_SIZES 2" used to be read as LUT_3D_SIZE by prefix
    # matching, silently reinterpreting the file.
    rows = "\n".join("0 0 0" for _ in range(8))
    bad = tmp_path / "bad.cube"
    bad.write_text(f"LUT_3D_SIZES 2\n{rows}\n")
    with pytest.raises(ValueError):
        looks.read_cube(bad)
    bad2 = tmp_path / "bad2.cube"
    bad2.write_text(f'TITLEX "x"\nLUT_3D_SIZE 2\n{rows}\n')
    with pytest.raises(ValueError):
        looks.read_cube(bad2)
    good = tmp_path / "good.cube"
    good.write_text(f'TITLE "x"\nLUT_3D_SIZE 2\n'
                    f"DOMAIN_MIN 0 0 0\nDOMAIN_MAX 1 1 1\n{rows}\n")
    assert looks.read_cube(good).shape == (2, 2, 2, 3)
