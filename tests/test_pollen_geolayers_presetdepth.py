"""v0.92.0: pollen look field + Spring Pollen built-in,
GEOlayers plugin preset, deeply-nested preset settings fix."""
import numpy as np
import pytest

from amvfx import ae_plugins, looks, settings as user_settings


@pytest.fixture()
def user_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("AMVFX_USER_DIR", str(tmp_path))
    return tmp_path


def test_pollen_deterministic_seed_moves():
    flat = np.full((160, 200, 3), 0.05, dtype=np.float32)
    out = looks.apply_look(flat, looks.Look("T", pollen=1.0))
    assert out.max() > 0.2
    # Yellow-green pollen: green gains more than blue.
    assert (out[..., 1] - 0.05).sum() > (out[..., 2] - 0.05).sum()
    again = looks.apply_look(flat, looks.Look("T", pollen=1.0))
    assert np.array_equal(out, again)
    moved = looks.apply_look(flat, looks.Look("T", pollen=1.0), seed=7)
    assert not np.array_equal(out, moved)
    weak = looks.apply_look(flat, looks.Look("T", pollen=0.1))
    assert (weak != 0.05).sum() < (out != 0.05).sum()
    odd = np.full((37, 53, 3), 0.1, dtype=np.float32)
    assert looks.apply_look(
        odd, looks.Look("T", pollen=0.7)).shape == odd.shape
    tiny = np.full((1, 1, 3), 0.1, dtype=np.float32)
    assert np.isfinite(looks.apply_look(
        tiny, looks.Look("T", pollen=1.0))).all()


def test_spring_pollen_builtin_and_old_custom_look_loads():
    assert "Spring Pollen" in looks.look_names()
    assert len(looks.BUILTIN_LOOKS) == 72
    look = looks.builtin_look("Spring Pollen")
    assert look.pollen > 0 and looks.has_spatial(look)
    old = looks.Look.from_dict({"name": "Old", "dust": 0.3})
    assert old.pollen == 0.0 and old.dust == 0.3
    assert looks.Look("T", pollen=9).validated().pollen == 1.0


def test_pollen_stripped_from_cube_lut():
    lut = looks.make_lut(looks.Look("T", pollen=1.0), size=5)
    plain = looks.make_lut(looks.Look("T"), size=5)
    assert np.allclose(lut, plain)


def test_geolayers_unlocks_geo_map_backdrop():
    effects = [{"displayName": "GEOlayers 3",
                "matchName": "GEOlayers 3",
                "category": "aescripts", "version": "3"},
               {"displayName": "Deep Glow",
                "matchName": "Deep Glow",
                "category": "Plugin Everything", "version": "1"}]
    det = ae_plugins.detect(effects)
    assert det["geolayers"]["detected"]
    avail = ae_plugins.preset_availability(det)["geo-map-backdrop"]
    assert avail["available"] and avail["via"] == ["geolayers"]
    locked = ae_plugins.preset_availability(
        ae_plugins.detect([]))["geo-map-backdrop"]
    assert not locked["available"]
    assert "GEOlayers" in locked["needs_message"]


def test_deeply_nested_preset_settings_refused_plainly(user_dir):
    # Settings nested thousands of levels deep crashed the save
    # with a bare RecursionError; now a clear ValueError, and
    # existing presets stay untouched.
    user_settings.save_custom_preset("Keep", {"glow": 0.5})
    deep, cur = [], None
    cur = deep
    for _ in range(5000):
        nxt = []
        cur.append(nxt)
        cur = nxt
    with pytest.raises(ValueError, match="nested too deeply"):
        user_settings.save_custom_preset("Deep", {"a": deep})
    deep_dict, cur = {}, None
    cur = deep_dict
    for _ in range(5000):
        nxt = {}
        cur["a"] = nxt
        cur = nxt
    with pytest.raises(ValueError, match="nested too deeply"):
        user_settings.save_custom_preset("Deep2", deep_dict)
    assert user_settings.load_custom_presets() == {
        "Keep": {"glow": 0.5}}
    # Reasonable nesting still saves and reloads unchanged.
    ok = {"a": {"b": {"c": [1, [2, [3]]]}}}
    user_settings.save_custom_preset("Nested", ok)
    assert user_settings.load_custom_presets()["Nested"] == ok
