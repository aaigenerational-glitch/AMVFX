"""v0.81.0: rain look field + Rainy Day built-in,
Primatte Keyer plugin preset, custom-look name-case fix."""
import numpy as np
import pytest

from amvfx import ae_plugins, looks
from amvfx import settings as user_settings


def test_rain_streaks_blue_deterministic_seed_moves():
    flat = np.full((120, 120, 3), 0.2, dtype=np.float32)
    out = looks.apply_look(flat, looks.Look("T", rain=1.0))
    # Streaks are pale blue: blue lifted most, somewhere strongly,
    # most of the frame untouched.
    assert out[..., 2].max() > 0.6
    assert out[..., 2].max() > out[..., 0].max()
    changed = np.abs(out - 0.2).max(axis=-1) > 0.02
    assert 0 < changed.sum() < flat.shape[0] * flat.shape[1] // 2
    # Same seed = same fall; a new seed re-scatters.
    again = looks.apply_look(flat, looks.Look("T", rain=1.0))
    assert np.array_equal(out, again)
    moved = looks.apply_look(flat, looks.Look("T", rain=1.0),
                             seed=3)
    assert not np.array_equal(out, moved)
    # Stronger = more streak coverage; odd shapes fine.
    weak = looks.apply_look(flat, looks.Look("T", rain=0.15))
    weak_changed = np.abs(weak - 0.2).max(axis=-1) > 0.02
    assert weak_changed.sum() < changed.sum()
    odd = np.random.default_rng(0).random((37, 53, 3)).astype(
        np.float32)
    assert looks.apply_look(
        odd, looks.Look("T", rain=0.7)).shape == odd.shape


def test_rainy_day_builtin_and_old_custom_look_loads():
    assert "Rainy Day" in looks.look_names()
    assert len(looks.BUILTIN_LOOKS) == 72
    look = looks.builtin_look("Rainy Day")
    assert look.rain > 0 and looks.has_spatial(look)
    old = looks.Look.from_dict({"name": "Old", "snow": 0.3})
    assert old.rain == 0.0 and old.snow == 0.3
    assert looks.Look("T", rain=9).validated().rain == 1.0


def test_rain_stripped_from_cube_lut():
    lut = looks.make_lut(looks.Look("T", rain=1.0), size=5)
    plain = looks.make_lut(looks.Look("T"), size=5)
    assert np.allclose(lut, plain)


def test_primatte_unlocks_key_preset():
    effects = [{"displayName": "Primatte Keyer",
                "matchName": "RG Primatte Keyer",
                "category": "Red Giant", "version": "1"},
               {"displayName": "Deep Glow",
                "matchName": "Deep Glow",
                "category": "Plugin Everything", "version": "1"}]
    det = ae_plugins.detect(effects)
    assert det["primatte"]["detected"]
    avail = ae_plugins.preset_availability(det)["primatte-key"]
    assert avail["available"] and avail["via"] == ["primatte"]
    stack = ae_plugins.effect_stack("primatte-key", det)
    assert stack["match_name"] == "RG Primatte Keyer"
    assert any(s["role"] == "glow finish" for s in stack["steps"])
    locked = ae_plugins.preset_availability({})["primatte-key"]
    assert not locked["available"]
    assert "Primatte Keyer" in locked["needs_message"]


def test_custom_look_name_case_consistent(tmp_path, monkeypatch):
    monkeypatch.setenv("AMVFX_USER_DIR", str(tmp_path / "user"))
    user_settings.save_custom_look({"name": "Mine",
                                    "saturation": 1.1})
    # Re-saving under a different case replaces, not duplicates:
    # the reload used to keep the first and drop the new save.
    saved = user_settings.save_custom_look({"name": "MINE",
                                            "saturation": 1.9})
    assert list(saved) == ["MINE"]
    reloaded = user_settings.load_custom_looks()
    assert reloaded["MINE"]["saturation"] == 1.9
    # Export/delete agree with find_look's case-insensitivity.
    exported = user_settings.export_look("mine")
    assert exported["look"]["saturation"] == 1.9
    assert user_settings.delete_custom_look(" mine ") == {}
    with pytest.raises(ValueError):
        user_settings.export_look("mine")
