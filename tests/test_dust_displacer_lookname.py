"""v0.91.0: dust look field + Dust Motes built-in,
Displacer Pro plugin preset, look-name lookup cleaning fix."""
import numpy as np
import pytest

from amvfx import ae_plugins, looks, settings as user_settings


@pytest.fixture()
def user_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("AMVFX_USER_DIR", str(tmp_path))
    return tmp_path


def test_dust_deterministic_seed_moves():
    flat = np.full((160, 200, 3), 0.05, dtype=np.float32)
    out = looks.apply_look(flat, looks.Look("T", dust=1.0))
    assert out.max() > 0.2
    # Warm-white motes: red channel gains at least as much as blue.
    assert (out[..., 0] - 0.05).sum() >= (out[..., 2] - 0.05).sum()
    again = looks.apply_look(flat, looks.Look("T", dust=1.0))
    assert np.array_equal(out, again)
    moved = looks.apply_look(flat, looks.Look("T", dust=1.0), seed=7)
    assert not np.array_equal(out, moved)
    weak = looks.apply_look(flat, looks.Look("T", dust=0.1))
    assert (weak != 0.05).sum() < (out != 0.05).sum()
    odd = np.full((37, 53, 3), 0.1, dtype=np.float32)
    assert looks.apply_look(
        odd, looks.Look("T", dust=0.7)).shape == odd.shape
    tiny = np.full((1, 1, 3), 0.1, dtype=np.float32)
    assert np.isfinite(looks.apply_look(
        tiny, looks.Look("T", dust=1.0))).all()


def test_dust_motes_builtin_and_old_custom_look_loads():
    assert "Dust Motes" in looks.look_names()
    assert len(looks.BUILTIN_LOOKS) == 72
    look = looks.builtin_look("Dust Motes")
    assert look.dust > 0 and looks.has_spatial(look)
    old = looks.Look.from_dict({"name": "Old", "embers": 0.3})
    assert old.dust == 0.0 and old.embers == 0.3
    assert looks.Look("T", dust=9).validated().dust == 1.0


def test_dust_stripped_from_cube_lut():
    lut = looks.make_lut(looks.Look("T", dust=1.0), size=5)
    plain = looks.make_lut(looks.Look("T"), size=5)
    assert np.allclose(lut, plain)


def test_displacer_pro_unlocks_depth_displace():
    effects = [{"displayName": "Displacer Pro",
                "matchName": "Displacer Pro",
                "category": "Plugin Everything", "version": "1"},
               {"displayName": "Deep Glow",
                "matchName": "Deep Glow",
                "category": "Plugin Everything", "version": "1"}]
    det = ae_plugins.detect(effects)
    assert det["displacer-pro"]["detected"]
    avail = ae_plugins.preset_availability(det)["depth-displace"]
    assert avail["available"] and avail["via"] == ["displacer-pro"]
    locked = ae_plugins.preset_availability(
        ae_plugins.detect([]))["depth-displace"]
    assert not locked["available"]
    assert "Displacer Pro" in locked["needs_message"]


def test_look_name_lookup_cleans_like_save(user_dir):
    # Save cleans the stored name ("My  Look" -> "My Look"), but
    # find/export/delete/builtin lookup only stripped, so a
    # pasted newline or double space silently missed the look
    # it plainly named (delete left it in place).
    user_settings.save_custom_look({"name": "My  Look", "glow": 0.5})
    assert user_settings.find_look("My\nLook").glow == 0.5
    assert user_settings.find_look("my   look").glow == 0.5
    exported = user_settings.export_look("My\tLook")
    assert exported["look"]["name"] == "My Look"
    assert looks.builtin_look("Rising  Embers").embers > 0
    assert looks.builtin_look("Dust\nMotes").dust > 0
    assert user_settings.delete_custom_look("My\nLook") == {}
