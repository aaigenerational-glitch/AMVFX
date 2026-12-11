"""v0.103.0: bees look field + Honeybee Drift built-in,
Real Glow plugin preset, changelog bullet-marker fix."""
import numpy as np

from amvfx import ae_plugins, looks
from amvfx.changelog import parse_changelog


def test_bees_deterministic_seed_moves():
    flat = np.full((160, 200, 3), 0.35, dtype=np.float32)
    out = looks.apply_look(flat, looks.Look("T", bees=1.0))
    assert not np.allclose(out, flat)
    # Bees drift in the upper frame: top half changes more.
    assert (np.abs(out[:80] - 0.35).sum()
            > np.abs(out[80:] - 0.35).sum())
    again = looks.apply_look(flat, looks.Look("T", bees=1.0))
    assert np.array_equal(out, again)
    moved = looks.apply_look(flat, looks.Look("T", bees=1.0),
                             seed=7)
    assert not np.array_equal(out, moved)
    weak = looks.apply_look(flat, looks.Look("T", bees=0.1))
    assert (np.abs(weak - 0.35).sum()
            < np.abs(out - 0.35).sum())
    odd = np.full((37, 53, 3), 0.1, dtype=np.float32)
    assert looks.apply_look(
        odd, looks.Look("T", bees=0.7)).shape == odd.shape
    tiny = np.full((1, 1, 3), 0.1, dtype=np.float32)
    assert np.isfinite(looks.apply_look(
        tiny, looks.Look("T", bees=1.0))).all()


def test_honeybee_drift_builtin_and_old_custom_look_loads():
    assert "Honeybee Drift" in looks.look_names()
    assert len(looks.BUILTIN_LOOKS) == 72
    look = looks.builtin_look("Honeybee Drift")
    assert look.bees > 0 and looks.has_spatial(look)
    old = looks.Look.from_dict({"name": "Old", "dragonflies": 0.3})
    assert old.bees == 0.0 and old.dragonflies == 0.3
    assert looks.Look("T", bees=9).validated().bees == 1.0


def test_bees_stripped_from_cube_lut():
    lut = looks.make_lut(looks.Look("T", bees=1.0), size=5)
    plain = looks.make_lut(looks.Look("T"), size=5)
    assert np.allclose(lut, plain)


def test_real_glow_unlocks_real_glow_finish():
    effects = [{"displayName": "Real Glow",
                "matchName": "Real Glow",
                "category": "Plugin Everything", "version": "1"},
               {"displayName": "Deep Glow",
                "matchName": "Deep Glow",
                "category": "Plugin Everything", "version": "1"}]
    det = ae_plugins.detect(effects)
    assert det["real-glow"]["detected"]
    avail = ae_plugins.preset_availability(det)["real-glow-finish"]
    assert avail["available"] and avail["via"] == ["real-glow"]
    assert [s["plugin"] for s in avail["steps"]] == [
        "real-glow", "deep-glow"]
    locked = ae_plugins.preset_availability(
        ae_plugins.detect([]))["real-glow-finish"]
    assert not locked["available"]
    assert "Real Glow" in locked["needs_message"]


def test_changelog_tab_and_star_bullets_keep_items():
    # Editors autoformat bullets to "-\titem" or "* item";
    # requiring exactly "- " silently dropped those items from
    # Latest/Archive.
    entries = parse_changelog(
        "## v0.103.0 — 2026-12-11\n\n-\ttabbed\n* starred\n"
        "- plain\n")
    assert entries[0]["items"] == ["tabbed", "starred", "plain"]
