"""v0.98.0: balloons look field + Balloon Party built-in,
Flow plugin preset, model_changes malformed-manifest fix."""
import numpy as np

from amvfx import ae_plugins, looks, updater


def test_balloons_bright_deterministic_seed_moves():
    flat = np.full((160, 200, 3), 0.35, dtype=np.float32)
    out = looks.apply_look(flat, looks.Look("T", balloons=1.0))
    assert not np.allclose(out, flat)
    # Balloons drift in the upper frame: top half changes more.
    assert (np.abs(out[:80] - 0.35).sum()
            > np.abs(out[80:] - 0.35).sum())
    again = looks.apply_look(flat, looks.Look("T", balloons=1.0))
    assert np.array_equal(out, again)
    moved = looks.apply_look(flat, looks.Look("T", balloons=1.0),
                             seed=7)
    assert not np.array_equal(out, moved)
    weak = looks.apply_look(flat, looks.Look("T", balloons=0.1))
    assert (np.abs(weak - 0.35).sum()
            < np.abs(out - 0.35).sum())
    odd = np.full((37, 53, 3), 0.1, dtype=np.float32)
    assert looks.apply_look(
        odd, looks.Look("T", balloons=0.7)).shape == odd.shape
    tiny = np.full((1, 1, 3), 0.1, dtype=np.float32)
    assert np.isfinite(looks.apply_look(
        tiny, looks.Look("T", balloons=1.0))).all()


def test_balloon_party_builtin_and_old_custom_look_loads():
    assert "Balloon Party" in looks.look_names()
    assert len(looks.BUILTIN_LOOKS) == 72
    look = looks.builtin_look("Balloon Party")
    assert look.balloons > 0 and looks.has_spatial(look)
    old = looks.Look.from_dict({"name": "Old", "fireworks": 0.3})
    assert old.balloons == 0.0 and old.fireworks == 0.3
    assert looks.Look("T", balloons=9).validated().balloons == 1.0


def test_balloons_stripped_from_cube_lut():
    lut = looks.make_lut(looks.Look("T", balloons=1.0), size=5)
    plain = looks.make_lut(looks.Look("T"), size=5)
    assert np.allclose(lut, plain)


def test_flow_unlocks_ease_curves():
    effects = [{"displayName": "Flow",
                "matchName": "Flow",
                "category": "aescripts", "version": "1"},
               {"displayName": "Animation Composer",
                "matchName": "Animation Composer",
                "category": "Mister Horse", "version": "3"}]
    det = ae_plugins.detect(effects)
    assert det["flow"]["detected"]
    avail = ae_plugins.preset_availability(det)["flow-ease-curves"]
    assert avail["available"] and avail["via"] == ["flow"]
    assert [s["plugin"] for s in avail["steps"]] == [
        "flow", "animation-composer"]
    locked = ae_plugins.preset_availability(
        ae_plugins.detect([]))["flow-ease-curves"]
    assert not locked["available"]
    assert "Flow" in locked["needs_message"]


def test_model_changes_survives_malformed_manifests():
    # A hand-edited/corrupt models.json whose "models" or a model
    # entry is a string/list used to crash model_changes with
    # AttributeError; good entries must still produce notices.
    assert updater.model_changes({"models": "nope"},
                                 {"models": ["x"]}) == []
    assert updater.model_changes("junk", None) == []
    got = updater.model_changes(
        {"models": {"a": "old-shape", "gone": {"repo": "r/gone"}}},
        {"models": {"a": {"repo": "r/a"}, "b": "new-shape"}})
    by_model = {n["model"]: n for n in got}
    assert by_model["a"]["change"] == "replaced"
    assert by_model["b"] == {"model": "b", "change": "added",
                             "detail": ""}
    assert by_model["gone"]["change"] == "removed"
    # Well-formed manifests behave exactly as before.
    got = updater.model_changes(
        {"models": {"a": {"repo": "r/old"}}},
        {"models": {"a": {"repo": "r/new"}}})
    assert got[0]["detail"].startswith("r/old -> r/new")
