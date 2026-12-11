"""v0.82.0: leaves look field + Autumn Leaves built-in,
Lockdown plugin preset, non-finite settings crash fix."""
import json

import numpy as np

from amvfx import ae_plugins, looks
from amvfx import settings as user_settings


def test_leaves_warm_deterministic_seed_moves():
    flat = np.full((120, 120, 3), 0.2, dtype=np.float32)
    out = looks.apply_look(flat, looks.Look("T", leaves=1.0))
    # Leaves are warm: red lifted most, somewhere strongly,
    # most of the frame untouched.
    assert out[..., 0].max() > 0.6
    assert out[..., 0].max() > out[..., 2].max()
    changed = np.abs(out - 0.2).max(axis=-1) > 0.02
    assert 0 < changed.sum() < flat.shape[0] * flat.shape[1] // 2
    again = looks.apply_look(flat, looks.Look("T", leaves=1.0))
    assert np.array_equal(out, again)
    moved = looks.apply_look(flat, looks.Look("T", leaves=1.0),
                             seed=3)
    assert not np.array_equal(out, moved)
    weak = looks.apply_look(flat, looks.Look("T", leaves=0.15))
    weak_changed = np.abs(weak - 0.2).max(axis=-1) > 0.02
    assert weak_changed.sum() < changed.sum()
    odd = np.random.default_rng(0).random((37, 53, 3)).astype(
        np.float32)
    assert looks.apply_look(
        odd, looks.Look("T", leaves=0.7)).shape == odd.shape


def test_autumn_leaves_builtin_and_old_custom_look_loads():
    assert "Autumn Leaves" in looks.look_names()
    assert len(looks.BUILTIN_LOOKS) == 72
    look = looks.builtin_look("Autumn Leaves")
    assert look.leaves > 0 and looks.has_spatial(look)
    old = looks.Look.from_dict({"name": "Old", "rain": 0.3})
    assert old.leaves == 0.0 and old.rain == 0.3
    assert looks.Look("T", leaves=9).validated().leaves == 1.0


def test_leaves_stripped_from_cube_lut():
    lut = looks.make_lut(looks.Look("T", leaves=1.0), size=5)
    plain = looks.make_lut(looks.Look("T"), size=5)
    assert np.allclose(lut, plain)


def test_lockdown_unlocks_surface_track_preset():
    effects = [{"displayName": "Lockdown",
                "matchName": "Lockdown",
                "category": "aescripts", "version": "1"},
               {"displayName": "Deep Glow",
                "matchName": "Deep Glow",
                "category": "Plugin Everything", "version": "1"}]
    det = ae_plugins.detect(effects)
    assert det["lockdown"]["detected"]
    avail = ae_plugins.preset_availability(det)["lockdown-track"]
    assert avail["available"] and avail["via"] == ["lockdown"]
    stack = ae_plugins.effect_stack("lockdown-track", det)
    assert stack["match_name"] == "Lockdown"
    assert any(s["role"] == "glow finish" for s in stack["steps"])
    locked = ae_plugins.preset_availability({})["lockdown-track"]
    assert not locked["available"]
    assert "Lockdown" in locked["needs_message"]


def test_nonfinite_int_setting_falls_back_not_crash(tmp_path,
                                                    monkeypatch):
    monkeypatch.setenv("AMVFX_USER_DIR", str(tmp_path / "user"))
    # JSON parses Infinity / 1e999 to float inf; int(inf) used to
    # raise OverflowError past validate_settings' except clause.
    int_key = next(iter(user_settings._INT_RANGES))
    for bad in (float("inf"), float("-inf"), float("nan")):
        out = user_settings.validate_settings({int_key: bad})
        assert out[int_key] == user_settings.DEFAULT_SETTINGS[int_key]
    # A settings file with 1e999 keeps its other preferences
    # instead of dropping everything to defaults.
    user_dir = tmp_path / "user"
    user_dir.mkdir(parents=True)
    (user_dir / "settings.json").write_text(
        '{"theme": "neon", "%s": 1e999}' % int_key)
    loaded = user_settings.load_settings()
    assert loaded["theme"] == "neon"
    assert loaded[int_key] == user_settings.DEFAULT_SETTINGS[int_key]
    # And updating over it does not crash.
    merged = user_settings.update_settings({int_key: float("inf")})
    assert merged[int_key] == user_settings.DEFAULT_SETTINGS[int_key]
    json.dumps(merged)  # still serialisable
