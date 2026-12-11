"""v0.104.0: ladybugs look field + Ladybug Meadow built-in,
Quick Chromatic Aberration plugin preset, changelog
plus/indented-bullet fix."""
import numpy as np

from amvfx import ae_plugins, looks
from amvfx.changelog import parse_changelog


def test_ladybugs_deterministic_seed_moves():
    flat = np.full((160, 200, 3), 0.35, dtype=np.float32)
    out = looks.apply_look(flat, looks.Look("T", ladybugs=1.0))
    assert not np.allclose(out, flat)
    # Ladybugs crawl in the lower frame: bottom half changes more.
    assert (np.abs(out[80:] - 0.35).sum()
            > np.abs(out[:80] - 0.35).sum())
    again = looks.apply_look(flat, looks.Look("T", ladybugs=1.0))
    assert np.array_equal(out, again)
    moved = looks.apply_look(flat, looks.Look("T", ladybugs=1.0),
                             seed=7)
    assert not np.array_equal(out, moved)
    weak = looks.apply_look(flat, looks.Look("T", ladybugs=0.1))
    assert (np.abs(weak - 0.35).sum()
            < np.abs(out - 0.35).sum())
    odd = np.full((37, 53, 3), 0.1, dtype=np.float32)
    assert looks.apply_look(
        odd, looks.Look("T", ladybugs=0.7)).shape == odd.shape
    tiny = np.full((1, 1, 3), 0.1, dtype=np.float32)
    assert np.isfinite(looks.apply_look(
        tiny, looks.Look("T", ladybugs=1.0))).all()


def test_ladybug_meadow_builtin_and_old_custom_look_loads():
    assert "Ladybug Meadow" in looks.look_names()
    assert len(looks.BUILTIN_LOOKS) == 72
    look = looks.builtin_look("Ladybug Meadow")
    assert look.ladybugs > 0 and looks.has_spatial(look)
    old = looks.Look.from_dict({"name": "Old", "bees": 0.3})
    assert old.ladybugs == 0.0 and old.bees == 0.3
    assert looks.Look("T", ladybugs=9).validated().ladybugs == 1.0


def test_ladybugs_stripped_from_cube_lut():
    lut = looks.make_lut(looks.Look("T", ladybugs=1.0), size=5)
    plain = looks.make_lut(looks.Look("T"), size=5)
    assert np.allclose(lut, plain)


def test_quick_chromatic_aberration_unlocks_chromatic_fringe():
    effects = [{"displayName": "Quick Chromatic Aberration 3",
                "matchName": "Quick Chromatic Aberration",
                "category": "Plugin Everything", "version": "3"},
               {"displayName": "Deep Glow",
                "matchName": "Deep Glow",
                "category": "Plugin Everything", "version": "1"}]
    det = ae_plugins.detect(effects)
    assert det["quick-chromatic-aberration"]["detected"]
    avail = ae_plugins.preset_availability(det)["chromatic-fringe"]
    assert avail["available"]
    assert avail["via"] == ["quick-chromatic-aberration"]
    assert [s["plugin"] for s in avail["steps"]] == [
        "quick-chromatic-aberration", "deep-glow"]
    locked = ae_plugins.preset_availability(
        ae_plugins.detect([]))["chromatic-fringe"]
    assert not locked["available"]
    assert "Quick Chromatic Aberration" in locked["needs_message"]


def test_changelog_plus_and_indented_bullets_keep_items():
    # Editors autoformat bullets to "+ item" or an indented
    # "  - item"; requiring a flush-left dash/star silently
    # dropped the plus item and glued the indented one onto
    # the previous item in Latest/Archive.
    entries = parse_changelog(
        "## v0.104.0 — 2026-12-11\n\n+ plus\n  - indented\n"
        "- plain\n    wrapped tail\n")
    assert entries[0]["items"] == [
        "plus", "indented", "plain wrapped tail"]
