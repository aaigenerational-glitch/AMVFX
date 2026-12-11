"""v0.61.0: halftone look field + Manga Halftone built-in, Red Giant
Universe glitch/RGB-split plugin preset, .cube LUT_3D_SIZE fix."""
import numpy as np
import pytest

from amvfx import ae_plugins, looks


def test_halftone_dots_midtone_and_spares_extremes():
    mid = np.full((96, 96, 3), 0.5, dtype=np.float32)
    out = looks.apply_look(mid, looks.Look("T", halftone=1.0))
    # A flat midtone gains a dot pattern: some pixels ink-dark,
    # some lifted toward paper, mean stays near the original tone.
    assert out.min() < 0.25 and out.max() > 0.52
    assert out.mean() == pytest.approx(0.5, abs=0.08)
    for value in (0.0, 1.0):
        flat = np.full((64, 64, 3), value, dtype=np.float32)
        assert np.allclose(
            looks.apply_look(flat, looks.Look("T", halftone=1.0)),
            flat, atol=1e-5)


def test_manga_halftone_builtin_and_old_custom_look_loads():
    assert "Manga Halftone" in looks.look_names()
    assert len(looks.BUILTIN_LOOKS) == 72
    look = looks.builtin_look("Manga Halftone")
    assert look.halftone > 0 and looks.has_spatial(look)
    old = looks.Look.from_dict({"name": "Old", "streak": 0.3})
    assert old.halftone == 0.0 and old.streak == 0.3
    assert looks.Look("T", halftone=9).validated().halftone == 1.0


def test_halftone_stripped_from_cube_lut():
    lut = looks.make_lut(looks.Look("T", halftone=1.0), size=5)
    plain = looks.make_lut(looks.Look("T"), size=5)
    assert np.allclose(lut, plain)


def test_universe_unlocks_glitch_rgb():
    effects = [{"displayName": "Uni.Glitch",
                "matchName": "RG Universe Glitch",
                "category": "Red Giant Universe", "version": "2026"}]
    det = ae_plugins.detect(effects)
    assert det["red-giant-universe"]["detected"]
    avail = ae_plugins.preset_availability(det)["glitch-rgb"]
    assert avail["available"] and avail["via"] == ["red-giant-universe"]
    stack = ae_plugins.effect_stack("glitch-rgb", det)
    assert stack["match_name"] == "RG Universe Glitch"


def test_glitch_rgb_locked_names_universe():
    det = ae_plugins.detect([])
    avail = ae_plugins.preset_availability(det)["glitch-rgb"]
    assert not avail["available"]
    assert "Red Giant Universe" in avail["needs_message"]
    with pytest.raises(ValueError, match="Red Giant Universe"):
        ae_plugins.effect_stack("glitch-rgb", det)


def test_cube_size_extra_token_refused(tmp_path):
    rows = "\n".join("0 0 0" for _ in range(8))
    p = tmp_path / "badsize.cube"
    # Used to take the last token (2) and read happily at grid 2.
    p.write_text(f"LUT_3D_SIZE 33 2\n{rows}\n")
    with pytest.raises(ValueError, match="bad LUT_3D_SIZE"):
        looks.read_cube(p)
    p.write_text("LUT_3D_SIZE 2\n0 0 x\n" + "\n".join(
        "0 0 0" for _ in range(7)) + "\n")
    with pytest.raises(ValueError, match="bad .cube row"):
        looks.read_cube(p)
