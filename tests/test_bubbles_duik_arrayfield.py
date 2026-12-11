"""v0.84.0: bubbles look field + Dream Bubbles built-in,
Duik plugin preset, array/memoryview look-field fix."""
import numpy as np
import pytest

from amvfx import ae_plugins, looks


def test_bubbles_rim_deterministic_seed_moves():
    flat = np.full((160, 200, 3), 0.05, dtype=np.float32)
    out = looks.apply_look(flat, looks.Look("T", bubbles=1.0))
    # Pale-cyan rim/highlight: blue gains most, red least.
    gain = out.reshape(-1, 3).max(axis=0) - 0.05
    assert gain[2] > gain[1] > gain[0] > 0
    again = looks.apply_look(flat, looks.Look("T", bubbles=1.0))
    assert np.array_equal(out, again)
    moved = looks.apply_look(flat, looks.Look("T", bubbles=1.0),
                             seed=7)
    assert not np.array_equal(out, moved)
    weak = looks.apply_look(flat, looks.Look("T", bubbles=0.15))
    assert weak.max() < out.max()
    odd = np.full((37, 53, 3), 0.1, dtype=np.float32)
    assert looks.apply_look(
        odd, looks.Look("T", bubbles=0.7)).shape == odd.shape
    tiny = np.full((1, 1, 3), 0.1, dtype=np.float32)
    assert np.isfinite(looks.apply_look(
        tiny, looks.Look("T", bubbles=1.0))).all()


def test_dream_bubbles_builtin_and_old_custom_look_loads():
    assert "Dream Bubbles" in looks.look_names()
    assert len(looks.BUILTIN_LOOKS) == 72
    look = looks.builtin_look("Dream Bubbles")
    assert look.bubbles > 0 and looks.has_spatial(look)
    old = looks.Look.from_dict({"name": "Old", "fireflies": 0.3})
    assert old.bubbles == 0.0 and old.fireflies == 0.3
    assert looks.Look("T", bubbles=9).validated().bubbles == 1.0


def test_bubbles_stripped_from_cube_lut():
    lut = looks.make_lut(looks.Look("T", bubbles=1.0), size=5)
    plain = looks.make_lut(looks.Look("T"), size=5)
    assert np.allclose(lut, plain)


def test_duik_unlocks_rig_preset():
    effects = [{"displayName": "Duik",
                "matchName": "Duik",
                "category": "RxLab", "version": "1"},
               {"displayName": "Deep Glow",
                "matchName": "Deep Glow",
                "category": "Plugin Everything", "version": "1"}]
    det = ae_plugins.detect(effects)
    assert det["duik"]["detected"]
    avail = ae_plugins.preset_availability(det)["duik-rig"]
    assert avail["available"] and avail["via"] == ["duik"]
    stack = ae_plugins.effect_stack("duik-rig", det)
    assert stack["match_name"] == "Duik"
    assert any(s["role"] == "glow finish" for s in stack["steps"])
    locked = ae_plugins.preset_availability({})["duik-rig"]
    assert not locked["available"]
    assert "Duik" in locked["needs_message"]


def test_array_and_memoryview_look_fields_refused():
    # 1-element ndarrays only float() via a deprecated conversion;
    # memoryview/bytearray of b"0.5" silently coerced like bytes.
    for bad in (np.array([0.5]), np.array([[0.5]]),
                memoryview(b"0.5"), bytearray(b"0.5")):
        with pytest.raises(ValueError, match="must be a number"):
            looks.Look("T", gain=bad).validated()
    # 0-d arrays and numpy scalars stay valid numbers.
    assert looks.Look("T", gain=np.array(0.5)).validated().gain == 0.5
    assert looks.Look(
        "T", gain=np.float64(0.5)).validated().gain == 0.5
