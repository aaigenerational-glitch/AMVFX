"""v0.71.0: zoomblur look field + Zoom Rush built-in, Trapcode Mir
plugin preset, string/bytes look-field fix."""
import numpy as np
import pytest

from amvfx import ae_plugins, looks


def test_zoomblur_streaks_edges_spares_flat_and_centre():
    img = np.zeros((96, 128, 3), dtype=np.float32)
    img[44:52, 60:68] = 1.0  # bright block at the centre
    img[44:52, 96:104] = 1.0  # and one off-centre
    out = looks.apply_look(img, looks.Look("T", zoomblur=1.0))
    assert not np.array_equal(out, img)  # frame actually streaks
    # Streaks spread light outward past the off-centre block.
    assert out[48, 112].max() > 0.0
    assert out[48, 64].max() > 0.5  # centre stays bright/sharp
    again = looks.apply_look(img, looks.Look("T", zoomblur=1.0),
                             seed=9)
    assert np.array_equal(out, again)  # streak holds still per frame
    flat = np.full((64, 80, 3), 0.5, dtype=np.float32)
    assert np.allclose(
        looks.apply_look(flat, looks.Look("T", zoomblur=1.0)),
        flat, atol=1e-6)
    odd = np.random.default_rng(0).random((37, 53, 3)).astype(
        np.float32)
    assert looks.apply_look(
        odd, looks.Look("T", zoomblur=0.7)).shape == odd.shape


def test_zoom_rush_builtin_and_old_custom_look_loads():
    assert "Zoom Rush" in looks.look_names()
    assert len(looks.BUILTIN_LOOKS) == 72
    look = looks.builtin_look("Zoom Rush")
    assert look.zoomblur > 0 and looks.has_spatial(look)
    old = looks.Look.from_dict({"name": "Old", "kaleidoscope": 0.3})
    assert old.zoomblur == 0.0 and old.kaleidoscope == 0.3
    assert looks.Look(
        "T", zoomblur=9).validated().zoomblur == 1.0


def test_zoomblur_stripped_from_cube_lut():
    lut = looks.make_lut(looks.Look("T", zoomblur=1.0), size=5)
    plain = looks.make_lut(looks.Look("T"), size=5)
    assert np.allclose(lut, plain)


def test_trapcode_mir_unlocks_mir_surface_preset():
    effects = [{"displayName": "Trapcode Mir",
                "matchName": "Trapcode Mir",
                "category": "RG Trapcode", "version": "1"}]
    det = ae_plugins.detect(effects)
    assert det["trapcode-mir"]["detected"]
    avail = ae_plugins.preset_availability(det)["mir-surface"]
    assert avail["available"] and avail["via"] == ["trapcode-mir"]
    stack = ae_plugins.effect_stack("mir-surface", det)
    assert stack["match_name"] == "Trapcode Mir"


def test_trapcode_mir_locked_names_plugin():
    det = ae_plugins.detect([])
    avail = ae_plugins.preset_availability(det)["mir-surface"]
    assert not avail["available"]
    assert "Trapcode Mir" in avail["needs_message"]
    with pytest.raises(ValueError, match="Trapcode Mir"):
        ae_plugins.effect_stack("mir-surface", det)


def test_string_look_field_refused():
    # float("0.5") silently coerced a quoted number in an imported
    # preset and applied it; a string field is a type error.
    with pytest.raises(ValueError, match="must be a number"):
        looks.Look(glow="0.5").validated()
    with pytest.raises(ValueError, match="must be a number"):
        looks.Look.from_dict({"gamma": b"1.2"})
    # Ordinary numbers still work.
    assert looks.Look(glow=0.5).validated().glow == 0.5
