"""v0.85.0: confetti look field + Party Confetti built-in,
RubberHose plugin preset, control-character look-name fix."""
import numpy as np

from amvfx import ae_plugins, looks


def test_confetti_palette_deterministic_seed_moves():
    flat = np.full((160, 200, 3), 0.05, dtype=np.float32)
    out = looks.apply_look(flat, looks.Look("T", confetti=1.0))
    # Bright palette pieces: every channel gains somewhere.
    gain = out.reshape(-1, 3).max(axis=0) - 0.05
    assert (gain > 0.3).all()
    again = looks.apply_look(flat, looks.Look("T", confetti=1.0))
    assert np.array_equal(out, again)
    moved = looks.apply_look(flat, looks.Look("T", confetti=1.0),
                             seed=7)
    assert not np.array_equal(out, moved)
    weak = looks.apply_look(flat, looks.Look("T", confetti=0.1))
    assert (weak > 0.05).sum() < (out > 0.05).sum()
    odd = np.full((37, 53, 3), 0.1, dtype=np.float32)
    assert looks.apply_look(
        odd, looks.Look("T", confetti=0.7)).shape == odd.shape
    tiny = np.full((1, 1, 3), 0.1, dtype=np.float32)
    assert np.isfinite(looks.apply_look(
        tiny, looks.Look("T", confetti=1.0))).all()


def test_party_confetti_builtin_and_old_custom_look_loads():
    assert "Party Confetti" in looks.look_names()
    assert len(looks.BUILTIN_LOOKS) == 72
    look = looks.builtin_look("Party Confetti")
    assert look.confetti > 0 and looks.has_spatial(look)
    old = looks.Look.from_dict({"name": "Old", "bubbles": 0.3})
    assert old.confetti == 0.0 and old.bubbles == 0.3
    assert looks.Look("T", confetti=9).validated().confetti == 1.0


def test_confetti_stripped_from_cube_lut():
    lut = looks.make_lut(looks.Look("T", confetti=1.0), size=5)
    plain = looks.make_lut(looks.Look("T"), size=5)
    assert np.allclose(lut, plain)


def test_rubberhose_unlocks_limbs_preset():
    effects = [{"displayName": "RubberHose",
                "matchName": "RubberHose",
                "category": "BattleAxe", "version": "1"},
               {"displayName": "Deep Glow",
                "matchName": "Deep Glow",
                "category": "Plugin Everything", "version": "1"}]
    det = ae_plugins.detect(effects)
    assert det["rubberhose"]["detected"]
    avail = ae_plugins.preset_availability(det)["rubberhose-limbs"]
    assert avail["available"] and avail["via"] == ["rubberhose"]
    stack = ae_plugins.effect_stack("rubberhose-limbs", det)
    assert stack["match_name"] == "RubberHose"
    assert any(s["role"] == "glow finish" for s in stack["steps"])
    locked = ae_plugins.preset_availability({})["rubberhose-limbs"]
    assert not locked["available"]
    assert "RubberHose" in locked["needs_message"]


def test_control_characters_in_look_name_collapsed():
    # A newline/control char in an imported preset name broke
    # one-line surfaces (preset lists, .cube TITLE, logs).
    look = looks.Look("Party\nTime\t\x00\x7f  Mix").validated()
    assert look.name == "Party Time Mix"
    assert looks.Look("\n\t ").validated().name == "Look"
    assert looks.Look("  Dream   Bubbles ").validated().name == \
        "Dream Bubbles"
