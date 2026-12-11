"""v0.60.0: anamorphic streak look field + Anamorphic Streak
built-in, Trapcode Particular particle-burst plugin preset, .cube
inline-comment bug fix."""
import numpy as np
import pytest

from amvfx import ae_plugins, looks


def test_streak_smears_bright_point_horizontally_not_vertically():
    img = np.zeros((64, 128, 3), dtype=np.float32)
    img[32, 64] = 1.0
    out = looks.apply_look(img, looks.Look("T", streak=1.0))
    # Same row, well away from the point: streak light arrives.
    assert out[32, 90, 2] > 0.01
    assert out[32, 38, 2] > 0.01
    # Rows above/below stay dark — this is not glow.
    assert out[10, 64, 2] == pytest.approx(0.0, abs=1e-6)
    assert out[54, 64, 2] == pytest.approx(0.0, abs=1e-6)
    # Blue-weighted tint: blue channel carries more than red.
    assert out[32, 90, 2] > out[32, 90, 0]
    # A dark frame gains nothing.
    dark = np.full((32, 32, 3), 0.2, dtype=np.float32)
    assert np.allclose(
        looks.apply_look(dark, looks.Look("T", streak=1.0)), dark,
        atol=1e-5)


def test_anamorphic_streak_builtin_and_old_custom_look_loads():
    assert "Anamorphic Streak" in looks.look_names()
    assert len(looks.BUILTIN_LOOKS) == 72
    look = looks.builtin_look("Anamorphic Streak")
    assert look.streak > 0 and looks.has_spatial(look)
    old = looks.Look.from_dict({"name": "Old", "tiltshift": 0.3})
    assert old.streak == 0.0 and old.tiltshift == 0.3
    assert looks.Look("T", streak=9).validated().streak == 1.0


def test_streak_stripped_from_cube_lut():
    lut = looks.make_lut(looks.Look("T", streak=1.0), size=5)
    plain = looks.make_lut(looks.Look("T"), size=5)
    assert np.allclose(lut, plain)


def test_particular_unlocks_particle_burst():
    effects = [{"displayName": "Trapcode Particular",
                "matchName": "tc Particular",
                "category": "Trapcode", "version": "17"}]
    det = ae_plugins.detect(effects)
    assert det["trapcode-particular"]["detected"]
    avail = ae_plugins.preset_availability(det)["particle-burst"]
    assert avail["available"] and avail["via"] == ["trapcode-particular"]
    stack = ae_plugins.effect_stack("particle-burst", det)
    assert stack["match_name"] == "tc Particular"


def test_particle_burst_locked_names_particular():
    det = ae_plugins.detect([])
    avail = ae_plugins.preset_availability(det)["particle-burst"]
    assert not avail["available"]
    assert "Trapcode Particular" in avail["needs_message"]
    with pytest.raises(ValueError, match="Trapcode Particular"):
        ae_plugins.effect_stack("particle-burst", det)


def test_cube_inline_comments_read(tmp_path):
    # Some exporters annotate rows/size inline; the comment used to
    # fail the row as a bad row and the size as unparsable.
    rows = "\n".join("0 0 0 # black" for _ in range(8))
    p = tmp_path / "inline.cube"
    p.write_text('TITLE "look #1"\nLUT_3D_SIZE 2 # grid\n'
                 f"{rows}\n")
    assert looks.read_cube(p).shape == (2, 2, 2, 3)
