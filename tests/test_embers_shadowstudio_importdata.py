"""v0.90.0: embers look field + Rising Embers built-in,
Shadow Studio plugin preset, import_user_data preset bypass fix."""
import numpy as np
import pytest

from amvfx import ae_plugins, looks, settings as user_settings


@pytest.fixture()
def user_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("AMVFX_USER_DIR", str(tmp_path))
    return tmp_path


def test_embers_deterministic_seed_moves():
    flat = np.full((160, 200, 3), 0.05, dtype=np.float32)
    out = looks.apply_look(flat, looks.Look("T", embers=1.0))
    assert out.max() > 0.5
    # Warm sparks: red channel gains more than blue.
    assert (out[..., 0] - 0.05).sum() > (out[..., 2] - 0.05).sum()
    again = looks.apply_look(flat, looks.Look("T", embers=1.0))
    assert np.array_equal(out, again)
    moved = looks.apply_look(flat, looks.Look("T", embers=1.0),
                             seed=7)
    assert not np.array_equal(out, moved)
    weak = looks.apply_look(flat, looks.Look("T", embers=0.1))
    assert (weak != 0.05).sum() < (out != 0.05).sum()
    odd = np.full((37, 53, 3), 0.1, dtype=np.float32)
    assert looks.apply_look(
        odd, looks.Look("T", embers=0.7)).shape == odd.shape
    tiny = np.full((1, 1, 3), 0.1, dtype=np.float32)
    assert np.isfinite(looks.apply_look(
        tiny, looks.Look("T", embers=1.0))).all()


def test_rising_embers_builtin_and_old_custom_look_loads():
    assert "Rising Embers" in looks.look_names()
    assert len(looks.BUILTIN_LOOKS) == 72
    look = looks.builtin_look("Rising Embers")
    assert look.embers > 0 and looks.has_spatial(look)
    old = looks.Look.from_dict({"name": "Old", "feathers": 0.3})
    assert old.embers == 0.0 and old.feathers == 0.3
    assert looks.Look("T", embers=9).validated().embers == 1.0


def test_embers_stripped_from_cube_lut():
    lut = looks.make_lut(looks.Look("T", embers=1.0), size=5)
    plain = looks.make_lut(looks.Look("T"), size=5)
    assert np.allclose(lut, plain)


def test_shadow_studio_unlocks_ground_preset():
    effects = [{"displayName": "Shadow Studio 3",
                "matchName": "Shadow Studio 3",
                "category": "Plugin Everything", "version": "3"},
               {"displayName": "Deep Glow",
                "matchName": "Deep Glow",
                "category": "Plugin Everything", "version": "1"}]
    det = ae_plugins.detect(effects)
    assert det["shadow-studio"]["detected"]
    avail = ae_plugins.preset_availability(
        det)["shadow-studio-ground"]
    assert avail["available"] and avail["via"] == ["shadow-studio"]
    locked = ae_plugins.preset_availability(
        ae_plugins.detect([]))["shadow-studio-ground"]
    assert not locked["available"]
    assert "Shadow Studio" in locked["needs_message"]


def test_import_user_data_presets_validated(user_dir):
    # Raw-written imports bypassed every preset guard: a lone
    # surrogate name crashed the UTF-8 write, Infinity wrote
    # invalid JSON, case-duplicates both landed and reload
    # dropped one. All entries now go through save_custom_preset;
    # corrupt ones drop, good ones land cleaned.
    result = user_settings.import_user_data({
        "settings": {},
        "custom_presets": {
            "Mine": {"gain": 1.0},
            "MINE": {"gain": 2.0},
            "Bad\ud800Name": {"gain": 1.0},
            "Inf": {"gain": float("inf")},
            "Set": {"gain": {1, 2}},
            "NotDict": 5,
            "x" * 90: {"gain": 1.0},
        },
        "custom_looks": {},
    })
    presets = user_settings.load_custom_presets()
    assert presets["MINE"] == {"gain": 2.0}
    assert "Mine" not in presets
    assert presets["Bad Name"] == {"gain": 1.0}
    assert "Inf" not in presets and "Set" not in presets
    assert "NotDict" not in presets
    assert set(result["custom_presets"]) == set(presets)
