"""v0.72.0: spinblur look field + Spin Streak built-in, Trapcode
Echospace plugin preset, custom-look load shadowing fix."""
import numpy as np
import pytest

from amvfx import ae_plugins, looks, settings


def test_spinblur_smears_along_arc_spares_flat_and_centre():
    img = np.zeros((96, 128, 3), dtype=np.float32)
    img[44:52, 60:68] = 1.0  # bright block at the centre
    img[44:52, 96:104] = 1.0  # and one off-centre (right of centre)
    out = looks.apply_look(img, looks.Look("T", spinblur=1.0))
    assert not np.array_equal(out, img)  # frame actually smears
    # Rotation smears tangentially: light spreads above/below the
    # off-centre block, not just radially outward.
    assert out[40, 100].max() > 0.0 or out[56, 100].max() > 0.0
    assert out[48, 64].max() > 0.5  # centre stays bright/sharp
    again = looks.apply_look(img, looks.Look("T", spinblur=1.0),
                             seed=9)
    assert np.array_equal(out, again)  # smear holds still per frame
    flat = np.full((64, 80, 3), 0.5, dtype=np.float32)
    assert np.allclose(
        looks.apply_look(flat, looks.Look("T", spinblur=1.0)),
        flat, atol=1e-6)
    odd = np.random.default_rng(0).random((37, 53, 3)).astype(
        np.float32)
    assert looks.apply_look(
        odd, looks.Look("T", spinblur=0.7)).shape == odd.shape


def test_spin_streak_builtin_and_old_custom_look_loads():
    assert "Spin Streak" in looks.look_names()
    assert len(looks.BUILTIN_LOOKS) == 72
    look = looks.builtin_look("Spin Streak")
    assert look.spinblur > 0 and looks.has_spatial(look)
    old = looks.Look.from_dict({"name": "Old", "zoomblur": 0.3})
    assert old.spinblur == 0.0 and old.zoomblur == 0.3
    assert looks.Look(
        "T", spinblur=9).validated().spinblur == 1.0


def test_spinblur_stripped_from_cube_lut():
    lut = looks.make_lut(looks.Look("T", spinblur=1.0), size=5)
    plain = looks.make_lut(looks.Look("T"), size=5)
    assert np.allclose(lut, plain)


def test_trapcode_echospace_unlocks_trails_preset():
    effects = [{"displayName": "Trapcode Echospace",
                "matchName": "Trapcode Echospace",
                "category": "RG Trapcode", "version": "1"}]
    det = ae_plugins.detect(effects)
    assert det["trapcode-echospace"]["detected"]
    avail = ae_plugins.preset_availability(det)["echospace-trails"]
    assert avail["available"] and avail["via"] == [
        "trapcode-echospace"]
    stack = ae_plugins.effect_stack("echospace-trails", det)
    assert stack["match_name"] == "Trapcode Echospace"


def test_trapcode_echospace_locked_names_plugin():
    det = ae_plugins.detect([])
    avail = ae_plugins.preset_availability(det)["echospace-trails"]
    assert not avail["available"]
    assert "Trapcode Echospace" in avail["needs_message"]
    with pytest.raises(ValueError, match="Trapcode Echospace"):
        ae_plugins.effect_stack("echospace-trails", det)


def test_custom_look_load_skips_builtin_shadow_and_case_dupes():
    # Save refused built-in shadowing but load did not: a
    # hand-edited file's "Zoom Rush" showed twice in the
    # film-strip while find_look always returned the built-in.
    loaded = settings._looks_from_data({
        "Zoom Rush": {"name": "Zoom Rush", "glow": 0.9},
        "Mine": {"name": "Mine", "glow": 0.2},
        "mine2": {"name": "MINE", "glow": 0.8},
    })
    assert list(loaded) == ["Mine"]
    assert loaded["Mine"]["glow"] == 0.2  # first name wins
