"""v0.89.0: feathers look field + Floating Feathers built-in,
Animation Composer plugin preset, JSON-safe preset settings fix."""
import numpy as np
import pytest

from amvfx import ae_plugins, looks, settings as user_settings


@pytest.fixture()
def user_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("AMVFX_USER_DIR", str(tmp_path))
    return tmp_path


def test_feathers_deterministic_seed_moves():
    flat = np.full((160, 200, 3), 0.05, dtype=np.float32)
    out = looks.apply_look(flat, looks.Look("T", feathers=1.0))
    assert out.max() > 0.5
    again = looks.apply_look(flat, looks.Look("T", feathers=1.0))
    assert np.array_equal(out, again)
    moved = looks.apply_look(flat, looks.Look("T", feathers=1.0),
                             seed=7)
    assert not np.array_equal(out, moved)
    weak = looks.apply_look(flat, looks.Look("T", feathers=0.1))
    assert (weak != 0.05).sum() < (out != 0.05).sum()
    odd = np.full((37, 53, 3), 0.1, dtype=np.float32)
    assert looks.apply_look(
        odd, looks.Look("T", feathers=0.7)).shape == odd.shape
    tiny = np.full((1, 1, 3), 0.1, dtype=np.float32)
    assert np.isfinite(looks.apply_look(
        tiny, looks.Look("T", feathers=1.0))).all()


def test_floating_feathers_builtin_and_old_custom_look_loads():
    assert "Floating Feathers" in looks.look_names()
    assert len(looks.BUILTIN_LOOKS) == 72
    look = looks.builtin_look("Floating Feathers")
    assert look.feathers > 0 and looks.has_spatial(look)
    old = looks.Look.from_dict({"name": "Old", "butterflies": 0.3})
    assert old.feathers == 0.0 and old.butterflies == 0.3
    assert looks.Look("T", feathers=9).validated().feathers == 1.0


def test_feathers_stripped_from_cube_lut():
    lut = looks.make_lut(looks.Look("T", feathers=1.0), size=5)
    plain = looks.make_lut(looks.Look("T"), size=5)
    assert np.allclose(lut, plain)


def test_animation_composer_unlocks_transitions_preset():
    effects = [{"displayName": "Animation Composer",
                "matchName": "Animation Composer",
                "category": "Mister Horse", "version": "3"},
               {"displayName": "Deep Glow",
                "matchName": "Deep Glow",
                "category": "Plugin Everything", "version": "1"}]
    det = ae_plugins.detect(effects)
    assert det["animation-composer"]["detected"]
    avail = ae_plugins.preset_availability(
        det)["animation-composer-transitions"]
    assert avail["available"] and avail["via"] == ["animation-composer"]
    locked = ae_plugins.preset_availability(
        ae_plugins.detect([]))["animation-composer-transitions"]
    assert not locked["available"]
    assert "Animation Composer" in locked["needs_message"]


def test_preset_settings_json_safe(user_dir):
    # Lossless conversions: tuples, numpy scalars, int keys.
    user_settings.save_custom_preset(
        "Mine", {"pair": (1, 2), "gain": np.float64(1.5),
                 "count": np.int64(3), 7: "seven"})
    loaded = user_settings.load_custom_presets()["Mine"]
    assert loaded == {"pair": [1, 2], "gain": 1.5,
                      "count": 3, "7": "seven"}
    # Refused with a clear error, existing presets untouched.
    for bad in ({"x": {1, 2}}, {"x": b"bytes"},
                {"x": float("inf")}, {"x": float("nan")},
                {True: 1}, {"x": object()}):
        with pytest.raises(ValueError):
            user_settings.save_custom_preset("Bad", bad)
    circular = {}
    circular["self"] = circular
    with pytest.raises(ValueError):
        user_settings.save_custom_preset("Bad", circular)
    assert list(user_settings.load_custom_presets()) == ["Mine"]
    # Shared (non-circular) sub-objects still save fine.
    shared = {"a": 1}
    user_settings.save_custom_preset(
        "Shared", {"one": shared, "two": shared})
    assert user_settings.load_custom_presets()["Shared"] == {
        "one": {"a": 1}, "two": {"a": 1}}
