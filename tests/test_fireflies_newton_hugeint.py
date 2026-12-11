"""v0.83.0: fireflies look field + Firefly Night built-in,
Newton plugin preset, huge-integer look crash fix."""
import numpy as np

from amvfx import ae_plugins, looks


def test_fireflies_glow_deterministic_seed_moves():
    flat = np.full((120, 160, 3), 0.05, dtype=np.float32)
    out = looks.apply_look(flat, looks.Look("T", fireflies=1.0))
    # Warm yellow-green glow: green channel gains most, blue least.
    gain = out.reshape(-1, 3).max(axis=0) - 0.05
    assert gain[1] > gain[0] > gain[2] > 0
    again = looks.apply_look(flat, looks.Look("T", fireflies=1.0))
    assert np.array_equal(out, again)
    moved = looks.apply_look(flat, looks.Look("T", fireflies=1.0),
                             seed=7)
    assert not np.array_equal(out, moved)
    weak = looks.apply_look(flat, looks.Look("T", fireflies=0.15))
    assert weak.max() < out.max()
    odd = np.full((37, 53, 3), 0.1, dtype=np.float32)
    assert looks.apply_look(
        odd, looks.Look("T", fireflies=0.7)).shape == odd.shape


def test_firefly_night_builtin_and_old_custom_look_loads():
    assert "Firefly Night" in looks.look_names()
    assert len(looks.BUILTIN_LOOKS) == 72
    look = looks.builtin_look("Firefly Night")
    assert look.fireflies > 0 and looks.has_spatial(look)
    old = looks.Look.from_dict({"name": "Old", "leaves": 0.3})
    assert old.fireflies == 0.0 and old.leaves == 0.3
    assert looks.Look("T", fireflies=9).validated().fireflies == 1.0


def test_fireflies_stripped_from_cube_lut():
    lut = looks.make_lut(looks.Look("T", fireflies=1.0), size=5)
    plain = looks.make_lut(looks.Look("T"), size=5)
    assert np.allclose(lut, plain)


def test_newton_unlocks_physics_preset():
    effects = [{"displayName": "Newton",
                "matchName": "Newton",
                "category": "Motion Boutique", "version": "1"},
               {"displayName": "Deep Glow",
                "matchName": "Deep Glow",
                "category": "Plugin Everything", "version": "1"}]
    det = ae_plugins.detect(effects)
    assert det["newton"]["detected"]
    avail = ae_plugins.preset_availability(det)["newton-physics"]
    assert avail["available"] and avail["via"] == ["newton"]
    stack = ae_plugins.effect_stack("newton-physics", det)
    assert stack["match_name"] == "Newton"
    assert any(s["role"] == "glow finish" for s in stack["steps"])
    locked = ae_plugins.preset_availability({})["newton-physics"]
    assert not locked["available"]
    assert "Newton" in locked["needs_message"]


def test_huge_integer_look_field_clamps_not_crashes():
    look = looks.Look("T", gain=10 ** 400,
                      lift=-(10 ** 400)).validated()
    assert look.gain == 3.0 and look.lift == -0.5
    imported = looks.Look.from_dict({"name": "X",
                                     "fireflies": 10 ** 400})
    assert imported.fireflies == 1.0
