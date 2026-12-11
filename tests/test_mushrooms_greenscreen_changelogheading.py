"""v0.106.0: mushrooms look field + Toadstool Grove built-in,
Goodbye Greenscreen plugin preset, changelog heading fix."""
import numpy as np

from amvfx import ae_plugins, looks
from amvfx.changelog import parse_changelog


def test_mushrooms_deterministic_seed_moves():
    flat = np.full((160, 200, 3), 0.35, dtype=np.float32)
    out = looks.apply_look(flat, looks.Look("T", mushrooms=1.0))
    assert not np.allclose(out, flat)
    again = looks.apply_look(flat, looks.Look("T", mushrooms=1.0))
    assert np.array_equal(out, again)
    moved = looks.apply_look(flat, looks.Look("T", mushrooms=1.0),
                             seed=7)
    assert not np.array_equal(out, moved)
    weak = looks.apply_look(flat, looks.Look("T", mushrooms=0.1))
    assert (np.abs(weak - 0.35).sum()
            < np.abs(out - 0.35).sum())
    odd = np.full((37, 53, 3), 0.1, dtype=np.float32)
    assert looks.apply_look(
        odd, looks.Look("T", mushrooms=0.7)).shape == odd.shape
    tiny = np.full((1, 1, 3), 0.1, dtype=np.float32)
    assert np.isfinite(looks.apply_look(
        tiny, looks.Look("T", mushrooms=1.0))).all()


def test_toadstool_grove_builtin_and_old_custom_look_loads():
    assert "Toadstool Grove" in looks.look_names()
    assert len(looks.BUILTIN_LOOKS) == 72
    look = looks.builtin_look("Toadstool Grove")
    assert look.mushrooms > 0 and looks.has_spatial(look)
    old = looks.Look.from_dict({"name": "Old", "acorns": 0.3})
    assert old.mushrooms == 0.0 and old.acorns == 0.3
    assert looks.Look("T", mushrooms=9).validated().mushrooms == 1.0


def test_mushrooms_stripped_from_cube_lut():
    lut = looks.make_lut(looks.Look("T", mushrooms=1.0), size=5)
    plain = looks.make_lut(looks.Look("T"), size=5)
    assert np.allclose(lut, plain)


def test_goodbye_greenscreen_unlocks_clean_key():
    effects = [{"displayName": "Goodbye Greenscreen",
                "matchName": "Goodbye Greenscreen",
                "category": "Plugin Everything", "version": "1"},
               {"displayName": "Deep Glow",
                "matchName": "Deep Glow",
                "category": "Plugin Everything", "version": "2"}]
    det = ae_plugins.detect(effects)
    assert det["goodbye-greenscreen"]["detected"]
    avail = ae_plugins.preset_availability(det)[
        "clean-key-composite"]
    assert avail["available"]
    assert avail["via"] == ["goodbye-greenscreen"]
    assert [s["plugin"] for s in avail["steps"]] == [
        "goodbye-greenscreen", "deep-glow"]
    locked = ae_plugins.preset_availability(
        ae_plugins.detect([]))["clean-key-composite"]
    assert not locked["available"]
    assert "Goodbye Greenscreen" in locked["needs_message"]


def test_changelog_heading_without_space_or_v():
    # "##v0.106.0" (no space after the hashes) and "## 0.106.0"
    # (no v) both failed the heading match, so that release and
    # its items vanished from Latest/Archive.
    for heading in ("##v0.106.0 — 2026-12-11",
                    "## 0.106.0 — 2026-12-11"):
        entries = parse_changelog(
            heading + "\n\n- item one\n- item two\n")
        assert entries[0]["version"] == "v0.106.0"
        assert entries[0]["items"] == ["item one", "item two"]
