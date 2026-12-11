"""v0.67.0: glitch look field + Glitch Cut built-in, Plexus
plexus-geometry plugin preset, spatial-on-batch refusal."""
import numpy as np
import pytest

from amvfx import ae_plugins, looks


def _stripes(h=96, w=128):
    img = np.zeros((h, w, 3), dtype=np.float32)
    img[:, ::16] = 1.0  # vertical stripes: a sideways tear shows
    return img


def test_glitch_tears_some_bands_spares_flat_and_is_seeded():
    img = _stripes()
    out = looks.apply_look(img, looks.Look("T", glitch=1.0), seed=3)
    changed = [not np.array_equal(out[y], img[y]) for y in range(96)]
    assert any(changed) and not all(changed)  # torn, not shifted
    again = looks.apply_look(img, looks.Look("T", glitch=1.0), seed=3)
    assert np.array_equal(out, again)  # same seed, same tear
    other = looks.apply_look(img, looks.Look("T", glitch=1.0), seed=4)
    assert not np.array_equal(out, other)  # sequence re-rolls
    flat = np.full((64, 80, 3), 0.5, dtype=np.float32)
    assert np.allclose(
        looks.apply_look(flat, looks.Look("T", glitch=1.0)), flat,
        atol=1e-6)
    odd = np.random.default_rng(0).random((37, 53, 3)).astype(np.float32)
    assert looks.apply_look(
        odd, looks.Look("T", glitch=0.7)).shape == odd.shape


def test_glitch_cut_builtin_and_old_custom_look_loads():
    assert "Glitch Cut" in looks.look_names()
    assert len(looks.BUILTIN_LOOKS) == 72
    look = looks.builtin_look("Glitch Cut")
    assert look.glitch > 0 and looks.has_spatial(look)
    old = looks.Look.from_dict({"name": "Old", "speedlines": 0.3})
    assert old.glitch == 0.0 and old.speedlines == 0.3
    assert looks.Look("T", glitch=9).validated().glitch == 1.0


def test_glitch_stripped_from_cube_lut():
    lut = looks.make_lut(looks.Look("T", glitch=1.0), size=5)
    plain = looks.make_lut(looks.Look("T"), size=5)
    assert np.allclose(lut, plain)


def test_plexus_unlocks_plexus_geometry():
    effects = [{"displayName": "Plexus", "matchName": "Rowbyte Plexus",
                "category": "Rowbyte", "version": "3"}]
    det = ae_plugins.detect(effects)
    assert det["plexus"]["detected"]
    avail = ae_plugins.preset_availability(det)["plexus-geometry"]
    assert avail["available"] and avail["via"] == ["plexus"]
    stack = ae_plugins.effect_stack("plexus-geometry", det)
    assert stack["match_name"] == "Rowbyte Plexus"


def test_plexus_geometry_locked_names_plexus():
    det = ae_plugins.detect([])
    avail = ae_plugins.preset_availability(det)["plexus-geometry"]
    assert not avail["available"]
    assert "Plexus" in avail["needs_message"]
    with pytest.raises(ValueError, match="Plexus"):
        ae_plugins.effect_stack("plexus-geometry", det)


def test_spatial_look_on_batch_refused_not_silently_dropped():
    batch = np.zeros((2, 16, 16, 3), dtype=np.float32)
    with pytest.raises(ValueError, match="spatial"):
        looks.apply_look(batch, looks.Look("T", glitch=0.5))
    with pytest.raises(ValueError, match="spatial"):
        looks.apply_look(batch, looks.Look("T", glow=0.5))
    # Colour-only looks still batch (the LUT grid path needs it),
    # and a single frame with spatial fields still works.
    assert looks.apply_look(batch, looks.Look("T")).shape == batch.shape
    frame = np.zeros((16, 16, 3), dtype=np.float32)
    assert looks.apply_look(
        frame, looks.Look("T", glitch=0.5)).shape == frame.shape
