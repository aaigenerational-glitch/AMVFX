import numpy as np
import pytest

from amvfx import looks


def _img():
    rng = np.random.default_rng(7)
    return rng.random((12, 16, 3), dtype=np.float32)


def test_neutral_look_and_lut_are_identity():
    img = _img()
    assert np.allclose(looks.apply_look(img, looks.builtin_look("neutral")),
                       img, atol=1e-5)
    lut = looks.make_lut(looks.Look(), size=17)
    assert np.allclose(looks.apply_lut(img, lut), img, atol=1e-5)


def test_looks_change_image_and_mono_desaturates():
    img = _img()
    pop = looks.apply_look(img, looks.builtin_look("Anime Pop"))
    assert not np.allclose(pop, img)
    mono = looks.apply_look(img, looks.builtin_look("Mono Ink"))
    assert np.allclose(mono[..., 0], mono[..., 1], atol=1e-5)
    assert np.allclose(mono[..., 1], mono[..., 2], atol=1e-5)


def test_cube_round_trip_matches_direct_look(tmp_path):
    img = _img()
    look = looks.builtin_look("Golden Hour")
    path = tmp_path / "golden.cube"
    looks.write_cube(path, looks.make_lut(look, size=33), title=look.name)
    lut = looks.read_cube(path)
    assert lut.shape == (33, 33, 33, 3)
    via_lut = looks.apply_lut(img, lut)
    direct = looks.apply_look(img, look)
    assert np.abs(via_lut - direct).max() < 0.02


def test_cube_rejects_garbage(tmp_path):
    bad = tmp_path / "bad.cube"
    bad.write_text("LUT_3D_SIZE 2\n0 0 0\n")
    with pytest.raises(ValueError):
        looks.read_cube(bad)
    bad.write_text("LUT_1D_SIZE 2\n0 0 0\n1 1 1\n")
    with pytest.raises(ValueError):
        looks.read_cube(bad)


def test_look_validation_clamps_and_rejects():
    look = looks.Look.from_dict({"name": "X", "saturation": 99,
                                 "bogus": 1})
    assert look.saturation == 3.0
    with pytest.raises(ValueError):
        looks.Look(gamma=float("nan")).validated()
    with pytest.raises(ValueError):
        looks.builtin_look("nope")
    with pytest.raises(ValueError):
        looks.make_lut(looks.Look(), size=1)


def test_write_cube_rejects_unreadable_size(tmp_path):
    # Regression: a size-1 LUT wrote fine but read_cube rejected it.
    import numpy as np
    import pytest
    from amvfx import looks
    with pytest.raises(ValueError):
        looks.write_cube(str(tmp_path / "x.cube"),
                         np.zeros((1, 1, 1, 3)))


def test_read_cube_rejects_nondefault_domain(tmp_path):
    # A shifted domain silently recolours everything if ignored.
    import pytest
    from amvfx import looks
    p = tmp_path / "x.cube"
    p.write_text('LUT_3D_SIZE 2\nDOMAIN_MIN -0.1 -0.1 -0.1\n'
                 + "0 0 0\n" * 8)
    with pytest.raises(ValueError, match="domain"):
        looks.read_cube(str(p))
    p.write_text("LUT_3D_SIZE two\n" + "0 0 0\n" * 8)
    with pytest.raises(ValueError, match="LUT_3D_SIZE"):
        looks.read_cube(str(p))
