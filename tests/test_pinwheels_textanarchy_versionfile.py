"""v0.100.0: pinwheels look field + Pinwheel Garden built-in,
Text Anarchy plugin preset, corrupt VERSION file fix."""
import os

import numpy as np

from amvfx import __version__, ae_plugins, looks, updater


def test_pinwheels_deterministic_seed_moves():
    flat = np.full((160, 200, 3), 0.35, dtype=np.float32)
    out = looks.apply_look(flat, looks.Look("T", pinwheels=1.0))
    assert not np.allclose(out, flat)
    # Pinwheels sit in the upper frame: top half changes more.
    assert (np.abs(out[:80] - 0.35).sum()
            > np.abs(out[80:] - 0.35).sum())
    again = looks.apply_look(flat, looks.Look("T", pinwheels=1.0))
    assert np.array_equal(out, again)
    moved = looks.apply_look(flat, looks.Look("T", pinwheels=1.0),
                             seed=7)
    assert not np.array_equal(out, moved)
    weak = looks.apply_look(flat, looks.Look("T", pinwheels=0.1))
    assert (np.abs(weak - 0.35).sum()
            < np.abs(out - 0.35).sum())
    odd = np.full((37, 53, 3), 0.1, dtype=np.float32)
    assert looks.apply_look(
        odd, looks.Look("T", pinwheels=0.7)).shape == odd.shape
    tiny = np.full((1, 1, 3), 0.1, dtype=np.float32)
    assert np.isfinite(looks.apply_look(
        tiny, looks.Look("T", pinwheels=1.0))).all()


def test_pinwheel_garden_builtin_and_old_custom_look_loads():
    assert "Pinwheel Garden" in looks.look_names()
    assert len(looks.BUILTIN_LOOKS) == 72
    look = looks.builtin_look("Pinwheel Garden")
    assert look.pinwheels > 0 and looks.has_spatial(look)
    old = looks.Look.from_dict({"name": "Old", "kites": 0.3})
    assert old.pinwheels == 0.0 and old.kites == 0.3
    assert looks.Look("T", pinwheels=9).validated().pinwheels == 1.0


def test_pinwheels_stripped_from_cube_lut():
    lut = looks.make_lut(looks.Look("T", pinwheels=1.0), size=5)
    plain = looks.make_lut(looks.Look("T"), size=5)
    assert np.allclose(lut, plain)


def test_text_anarchy_unlocks_animated_title():
    effects = [{"displayName": "Text Anarchy",
                "matchName": "Text Anarchy",
                "category": "Digital Anarchy", "version": "1"},
               {"displayName": "Deep Glow",
                "matchName": "Deep Glow",
                "category": "Plugin Everything", "version": "1"}]
    det = ae_plugins.detect(effects)
    assert det["text-anarchy"]["detected"]
    avail = ae_plugins.preset_availability(det)["text-anarchy-title"]
    assert avail["available"] and avail["via"] == ["text-anarchy"]
    assert [s["plugin"] for s in avail["steps"]] == [
        "text-anarchy", "deep-glow"]
    locked = ae_plugins.preset_availability(
        ae_plugins.detect([]))["text-anarchy-title"]
    assert not locked["available"]
    assert "Text Anarchy" in locked["needs_message"]


def test_local_version_survives_corrupt_version_file(tmp_path):
    # Binary bytes in VERSION used to raise UnicodeDecodeError
    # and kill the whole update check before it started.
    (tmp_path / "VERSION").write_bytes(b"\xff\xfe\x00bad")
    assert updater.local_version(str(tmp_path)) == __version__
    # A good VERSION still wins, and a missing one falls back.
    (tmp_path / "VERSION").write_text("9.9.9\n")
    assert updater.local_version(str(tmp_path)) == "9.9.9"
    os.remove(tmp_path / "VERSION")
    assert updater.local_version(str(tmp_path)) == __version__
