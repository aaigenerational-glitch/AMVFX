"""v0.99.0: kites look field + Kite Festival built-in,
Ray Dynamic Color plugin preset, model_changes removed-entry fix."""
import numpy as np

from amvfx import ae_plugins, looks, updater


def test_kites_bright_deterministic_seed_moves():
    flat = np.full((160, 200, 3), 0.35, dtype=np.float32)
    out = looks.apply_look(flat, looks.Look("T", kites=1.0))
    assert not np.allclose(out, flat)
    # Kites fly in the upper frame: top half changes more.
    assert (np.abs(out[:80] - 0.35).sum()
            > np.abs(out[80:] - 0.35).sum())
    again = looks.apply_look(flat, looks.Look("T", kites=1.0))
    assert np.array_equal(out, again)
    moved = looks.apply_look(flat, looks.Look("T", kites=1.0),
                             seed=7)
    assert not np.array_equal(out, moved)
    weak = looks.apply_look(flat, looks.Look("T", kites=0.1))
    assert (np.abs(weak - 0.35).sum()
            < np.abs(out - 0.35).sum())
    odd = np.full((37, 53, 3), 0.1, dtype=np.float32)
    assert looks.apply_look(
        odd, looks.Look("T", kites=0.7)).shape == odd.shape
    tiny = np.full((1, 1, 3), 0.1, dtype=np.float32)
    assert np.isfinite(looks.apply_look(
        tiny, looks.Look("T", kites=1.0))).all()


def test_kite_festival_builtin_and_old_custom_look_loads():
    assert "Kite Festival" in looks.look_names()
    assert len(looks.BUILTIN_LOOKS) == 72
    look = looks.builtin_look("Kite Festival")
    assert look.kites > 0 and looks.has_spatial(look)
    old = looks.Look.from_dict({"name": "Old", "balloons": 0.3})
    assert old.kites == 0.0 and old.balloons == 0.3
    assert looks.Look("T", kites=9).validated().kites == 1.0


def test_kites_stripped_from_cube_lut():
    lut = looks.make_lut(looks.Look("T", kites=1.0), size=5)
    plain = looks.make_lut(looks.Look("T"), size=5)
    assert np.allclose(lut, plain)


def test_ray_dynamic_color_unlocks_palette_grade():
    effects = [{"displayName": "Ray Dynamic Color",
                "matchName": "Ray Dynamic Color",
                "category": "aescripts", "version": "2"},
               {"displayName": "Deep Glow",
                "matchName": "Deep Glow",
                "category": "Plugin Everything", "version": "1"}]
    det = ae_plugins.detect(effects)
    assert det["ray-dynamic-color"]["detected"]
    avail = ae_plugins.preset_availability(det)["ray-palette-grade"]
    assert avail["available"] and avail["via"] == ["ray-dynamic-color"]
    assert [s["plugin"] for s in avail["steps"]] == [
        "ray-dynamic-color", "deep-glow"]
    locked = ae_plugins.preset_availability(
        ae_plugins.detect([]))["ray-palette-grade"]
    assert not locked["available"]
    assert "Ray Dynamic Color" in locked["needs_message"]


def test_model_changes_removed_malformed_entry():
    # The v0.98.0 malformed-manifest fix missed the removed
    # branch: a removed model whose old entry was a string/list
    # still crashed with AttributeError on info.get().
    got = updater.model_changes(
        {"models": {"old": "a-string", "older": ["x"],
                    "gone": {"repo": "r/gone"}}},
        {"models": {}})
    by_model = {n["model"]: n for n in got}
    assert by_model["old"]["change"] == "removed"
    assert by_model["older"]["change"] == "removed"
    assert "r/gone is no longer used" in by_model["gone"]["detail"]
    # No leading-space detail when the repo is unknown.
    assert not by_model["old"]["detail"].startswith(" ")
