"""v0.88.0: butterflies look field + Butterfly Garden built-in,
Joysticks 'n Sliders plugin preset, custom-preset name fix."""
import numpy as np
import pytest

from amvfx import ae_plugins, looks, settings as user_settings


@pytest.fixture()
def user_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("AMVFX_USER_DIR", str(tmp_path))
    return tmp_path


def test_butterflies_deterministic_seed_moves():
    flat = np.full((160, 200, 3), 0.05, dtype=np.float32)
    out = looks.apply_look(flat, looks.Look("T", butterflies=1.0))
    assert out.max() > 0.5
    again = looks.apply_look(flat, looks.Look("T", butterflies=1.0))
    assert np.array_equal(out, again)
    moved = looks.apply_look(flat, looks.Look("T", butterflies=1.0),
                             seed=7)
    assert not np.array_equal(out, moved)
    weak = looks.apply_look(flat, looks.Look("T", butterflies=0.1))
    assert (weak != 0.05).sum() < (out != 0.05).sum()
    odd = np.full((37, 53, 3), 0.1, dtype=np.float32)
    assert looks.apply_look(
        odd, looks.Look("T", butterflies=0.7)).shape == odd.shape
    tiny = np.full((1, 1, 3), 0.1, dtype=np.float32)
    assert np.isfinite(looks.apply_look(
        tiny, looks.Look("T", butterflies=1.0))).all()


def test_butterfly_garden_builtin_and_old_custom_look_loads():
    assert "Butterfly Garden" in looks.look_names()
    assert len(looks.BUILTIN_LOOKS) == 72
    look = looks.builtin_look("Butterfly Garden")
    assert look.butterflies > 0 and looks.has_spatial(look)
    old = looks.Look.from_dict({"name": "Old", "stars": 0.3})
    assert old.butterflies == 0.0 and old.stars == 0.3
    assert looks.Look("T", butterflies=9).validated().butterflies == 1.0


def test_butterflies_stripped_from_cube_lut():
    lut = looks.make_lut(looks.Look("T", butterflies=1.0), size=5)
    plain = looks.make_lut(looks.Look("T"), size=5)
    assert np.allclose(lut, plain)


def test_joysticks_unlocks_face_preset():
    effects = [{"displayName": "Joysticks 'n Sliders",
                "matchName": "Joysticks 'n Sliders",
                "category": "aescripts + aeplugins", "version": "1"},
               {"displayName": "Deep Glow",
                "matchName": "Deep Glow",
                "category": "Plugin Everything", "version": "1"}]
    det = ae_plugins.detect(effects)
    assert det["joysticks"]["detected"]
    avail = ae_plugins.preset_availability(det)["joysticks-face"]
    assert avail["available"] and avail["via"] == ["joysticks"]
    stack = ae_plugins.effect_stack("joysticks-face", det)
    assert stack["match_name"] == "Joysticks 'n Sliders"
    assert any(s["role"] == "glow finish" for s in stack["steps"])
    locked = ae_plugins.preset_availability({})["joysticks-face"]
    assert not locked["available"]
    assert "Joysticks 'n Sliders" in locked["needs_message"]


def test_preset_name_surrogate_control_and_case(user_dir):
    # A "\ud800" escape in an imported preset's name crashed the
    # UTF-8 write of custom_presets.json; control characters
    # broke one-line preset lists. Both collapse to spaces now.
    saved = user_settings.save_custom_preset(
        "Bad\ud800Name\nEnd", {"cel_steps": 4})
    assert list(saved) == ["Bad Name End"]
    assert list(user_settings.load_custom_presets()) == ["Bad Name End"]
    # Case-insensitive like custom looks: re-save replaces the
    # case-variant, export/delete match any case.
    user_settings.save_custom_preset("Mine", {"a": 1})
    user_settings.save_custom_preset("MINE", {"a": 2})
    presets = user_settings.load_custom_presets()
    assert presets["MINE"] == {"a": 2} and "Mine" not in presets
    assert user_settings.export_preset("mine")["name"] == "MINE"
    user_settings.delete_custom_preset("mine")
    assert "MINE" not in user_settings.load_custom_presets()
    # Import path cleans too.
    user_settings.import_preset(
        {"amvfx_preset": 1, "name": "Imp\ud800orted",
         "settings": {"b": 1}})
    assert "Imp orted" in user_settings.load_custom_presets()
