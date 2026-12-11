"""v0.79.0: petals look field + Sakura Petals built-in,
Orb plugin preset, matchName-less effect fix."""
import numpy as np
import pytest

from amvfx import ae_plugins, looks


def test_petals_scatter_pink_deterministic_seed_moves():
    flat = np.full((120, 120, 3), 0.2, dtype=np.float32)
    out = looks.apply_look(flat, looks.Look("T", petals=1.0))
    # Petals land pink: red lifted well above blue somewhere,
    # and most of the frame stays untouched.
    assert (out[..., 0] - out[..., 2]).max() > 0.1
    changed = np.abs(out - 0.2).max(axis=-1) > 0.02
    assert 0 < changed.sum() < flat.shape[0] * flat.shape[1] // 2
    # Same seed = same fall; a new seed re-scatters.
    again = looks.apply_look(flat, looks.Look("T", petals=1.0))
    assert np.array_equal(out, again)
    moved = looks.apply_look(flat, looks.Look("T", petals=1.0),
                             seed=3)
    assert not np.array_equal(out, moved)
    # Stronger = more petal coverage; odd shapes fine.
    weak = looks.apply_look(flat, looks.Look("T", petals=0.15))
    weak_changed = np.abs(weak - 0.2).max(axis=-1) > 0.02
    assert weak_changed.sum() < changed.sum()
    odd = np.random.default_rng(0).random((37, 53, 3)).astype(
        np.float32)
    assert looks.apply_look(
        odd, looks.Look("T", petals=0.7)).shape == odd.shape


def test_sakura_petals_builtin_and_old_custom_look_loads():
    assert "Sakura Petals" in looks.look_names()
    assert len(looks.BUILTIN_LOOKS) == 72
    look = looks.builtin_look("Sakura Petals")
    assert look.petals > 0 and looks.has_spatial(look)
    old = looks.Look.from_dict({"name": "Old", "sparkle": 0.3})
    assert old.petals == 0.0 and old.sparkle == 0.3
    assert looks.Look("T", petals=9).validated().petals == 1.0


def test_petals_stripped_from_cube_lut():
    lut = looks.make_lut(looks.Look("T", petals=1.0), size=5)
    plain = looks.make_lut(looks.Look("T"), size=5)
    assert np.allclose(lut, plain)


def test_orb_unlocks_planet_preset_no_color_balance_false_hit():
    effects = [{"displayName": "Orb", "matchName": "VC Orb",
                "category": "Video Copilot", "version": "1"},
               {"displayName": "Deep Glow",
                "matchName": "Deep Glow",
                "category": "Plugin Everything", "version": "1"}]
    det = ae_plugins.detect(effects)
    assert det["orb"]["detected"]
    avail = ae_plugins.preset_availability(det)["orb-planet"]
    assert avail["available"] and avail["via"] == ["orb"]
    stack = ae_plugins.effect_stack("orb-planet", det)
    assert stack["match_name"] == "VC Orb"
    assert any(s["role"] == "glow finish" for s in stack["steps"])
    # AE's built-in Color Balance must not read as Orb.
    builtin = ae_plugins.detect(
        [{"displayName": "Color Balance",
          "matchName": "ADBE Color Balance",
          "category": "Color Correction", "version": "1"}])
    assert not builtin["orb"]["detected"]
    locked = ae_plugins.preset_availability({})["orb-planet"]
    assert not locked["available"]
    assert "Orb" in locked["needs_message"]


def test_matchnameless_effect_never_applied():
    # Display name but no matchName: used to hand CEP
    # match_name "" — a dead Apply. Now locked, plainly.
    det = {"saber": {"effects": [
        {"displayName": "Saber", "matchName": "",
         "category": "Video Copilot", "version": "1"}]}}
    avail = ae_plugins.preset_availability(det)["character-aura"]
    assert not avail["available"]
    assert "no effect that fits" in avail["needs_message"]
    with pytest.raises(ValueError):
        ae_plugins.effect_stack("character-aura", det)
    # A real effect beside the nameless one still applies.
    det["saber"]["effects"].append(
        {"displayName": "Saber", "matchName": "VC Saber",
         "category": "Video Copilot", "version": "1"})
    stack = ae_plugins.effect_stack("character-aura", det)
    assert stack["match_name"] == "VC Saber"
