"""v0.105.0: acorns look field + Acorn Drop built-in,
VC Reflect plugin preset, changelog flush-left wrap fix."""
import numpy as np

from amvfx import ae_plugins, looks
from amvfx.changelog import parse_changelog


def test_acorns_deterministic_seed_moves():
    flat = np.full((160, 200, 3), 0.35, dtype=np.float32)
    out = looks.apply_look(flat, looks.Look("T", acorns=1.0))
    assert not np.allclose(out, flat)
    again = looks.apply_look(flat, looks.Look("T", acorns=1.0))
    assert np.array_equal(out, again)
    moved = looks.apply_look(flat, looks.Look("T", acorns=1.0),
                             seed=7)
    assert not np.array_equal(out, moved)
    weak = looks.apply_look(flat, looks.Look("T", acorns=0.1))
    assert (np.abs(weak - 0.35).sum()
            < np.abs(out - 0.35).sum())
    odd = np.full((37, 53, 3), 0.1, dtype=np.float32)
    assert looks.apply_look(
        odd, looks.Look("T", acorns=0.7)).shape == odd.shape
    tiny = np.full((1, 1, 3), 0.1, dtype=np.float32)
    assert np.isfinite(looks.apply_look(
        tiny, looks.Look("T", acorns=1.0))).all()


def test_acorn_drop_builtin_and_old_custom_look_loads():
    assert "Acorn Drop" in looks.look_names()
    assert len(looks.BUILTIN_LOOKS) == 72
    look = looks.builtin_look("Acorn Drop")
    assert look.acorns > 0 and looks.has_spatial(look)
    old = looks.Look.from_dict({"name": "Old", "ladybugs": 0.3})
    assert old.acorns == 0.0 and old.ladybugs == 0.3
    assert looks.Look("T", acorns=9).validated().acorns == 1.0


def test_acorns_stripped_from_cube_lut():
    lut = looks.make_lut(looks.Look("T", acorns=1.0), size=5)
    plain = looks.make_lut(looks.Look("T"), size=5)
    assert np.allclose(lut, plain)


def test_vc_reflect_unlocks_floor_reflection():
    effects = [{"displayName": "VC Reflect",
                "matchName": "VC Reflect",
                "category": "Video Copilot", "version": "1"},
               {"displayName": "Shadow Studio",
                "matchName": "Shadow Studio",
                "category": "Plugin Everything", "version": "2"}]
    det = ae_plugins.detect(effects)
    assert det["vc-reflect"]["detected"]
    avail = ae_plugins.preset_availability(det)["floor-reflection"]
    assert avail["available"]
    assert avail["via"] == ["vc-reflect"]
    assert [s["plugin"] for s in avail["steps"]] == [
        "vc-reflect", "shadow-studio"]
    locked = ae_plugins.preset_availability(
        ae_plugins.detect([]))["floor-reflection"]
    assert not locked["available"]
    assert "VC Reflect" in locked["needs_message"]


def test_changelog_flush_left_wrap_keeps_continuation():
    # An editor hard-wrapping at a column leaves the continuation
    # flush-left and unindented; only indented lines counted as
    # wrapped, so the continuation vanished from Latest/Archive.
    # A blank line still breaks the wrap: the paragraph after it
    # must not glue onto the last item.
    entries = parse_changelog(
        "## v0.105.0 — 2026-12-11\n\n- first part\n"
        "continued flush left\n- second\n\nA paragraph.\n")
    assert entries[0]["items"] == [
        "first part continued flush left", "second"]
