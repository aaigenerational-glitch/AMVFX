"""v0.80.0: snow look field + Winter Snow built-in,
VFX Supercomp plugin preset, whitespace/non-string matchName fix."""
import numpy as np
import pytest

from amvfx import ae_plugins, looks


def test_snow_scatters_white_deterministic_seed_moves():
    flat = np.full((120, 120, 3), 0.2, dtype=np.float32)
    out = looks.apply_look(flat, looks.Look("T", snow=1.0))
    # Flakes land near-white: every channel lifted somewhere,
    # most of the frame untouched.
    assert out.max() > 0.8
    changed = np.abs(out - 0.2).max(axis=-1) > 0.02
    assert 0 < changed.sum() < flat.shape[0] * flat.shape[1] // 2
    # Same seed = same fall; a new seed re-scatters.
    again = looks.apply_look(flat, looks.Look("T", snow=1.0))
    assert np.array_equal(out, again)
    moved = looks.apply_look(flat, looks.Look("T", snow=1.0),
                             seed=3)
    assert not np.array_equal(out, moved)
    # Stronger = more flake coverage; odd shapes fine.
    weak = looks.apply_look(flat, looks.Look("T", snow=0.15))
    weak_changed = np.abs(weak - 0.2).max(axis=-1) > 0.02
    assert weak_changed.sum() < changed.sum()
    odd = np.random.default_rng(0).random((37, 53, 3)).astype(
        np.float32)
    assert looks.apply_look(
        odd, looks.Look("T", snow=0.7)).shape == odd.shape


def test_winter_snow_builtin_and_old_custom_look_loads():
    assert "Winter Snow" in looks.look_names()
    assert len(looks.BUILTIN_LOOKS) == 72
    look = looks.builtin_look("Winter Snow")
    assert look.snow > 0 and looks.has_spatial(look)
    old = looks.Look.from_dict({"name": "Old", "petals": 0.3})
    assert old.snow == 0.0 and old.petals == 0.3
    assert looks.Look("T", snow=9).validated().snow == 1.0


def test_snow_stripped_from_cube_lut():
    lut = looks.make_lut(looks.Look("T", snow=1.0), size=5)
    plain = looks.make_lut(looks.Look("T"), size=5)
    assert np.allclose(lut, plain)


def test_supercomp_unlocks_finish_preset():
    effects = [{"displayName": "VFX Supercomp",
                "matchName": "RG VFX Supercomp",
                "category": "Red Giant", "version": "1"},
               {"displayName": "Deep Glow",
                "matchName": "Deep Glow",
                "category": "Plugin Everything", "version": "1"}]
    det = ae_plugins.detect(effects)
    assert det["supercomp"]["detected"]
    avail = ae_plugins.preset_availability(det)["supercomp-finish"]
    assert avail["available"] and avail["via"] == ["supercomp"]
    stack = ae_plugins.effect_stack("supercomp-finish", det)
    assert stack["match_name"] == "RG VFX Supercomp"
    assert any(s["role"] == "glow finish" for s in stack["steps"])
    locked = ae_plugins.preset_availability({})["supercomp-finish"]
    assert not locked["available"]
    assert "VFX Supercomp" in locked["needs_message"]


def test_whitespace_or_nonstring_matchname_never_applied():
    # Whitespace-only matchName passed the truthiness check and
    # reached CEP as match_name "   " — a dead Apply. A numeric
    # matchName was str()-coerced into one AE never reported.
    for bad in ("   ", 123, ["VC Saber"]):
        det = {"saber": {"effects": [
            {"displayName": "Saber", "matchName": bad,
             "category": "Video Copilot", "version": "1"}]}}
        avail = ae_plugins.preset_availability(det)["character-aura"]
        assert not avail["available"], bad
        assert "no effect that fits" in avail["needs_message"]
        with pytest.raises(ValueError):
            ae_plugins.effect_stack("character-aura", det)
    # detect() drops them too; a padded real name is trimmed.
    det = ae_plugins.detect(
        [{"displayName": "Saber", "matchName": "  VC Saber  "}])
    stack = ae_plugins.effect_stack("character-aura", det)
    assert stack["match_name"] == "VC Saber"
