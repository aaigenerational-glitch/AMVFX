"""v0.110.0: icicles look field + Icicle Cathedral built-in,
The Foundry Keylight plugin preset, changelog spelled-out
Version/Release heading fix."""
import numpy as np

from amvfx import ae_plugins, looks
from amvfx.changelog import parse_changelog


def test_icicles_deterministic_seed_moves():
    flat = np.full((160, 200, 3), 0.35, dtype=np.float32)
    out = looks.apply_look(flat, looks.Look("T", icicles=1.0))
    assert not np.allclose(out, flat)
    again = looks.apply_look(flat, looks.Look("T", icicles=1.0))
    assert np.array_equal(out, again)
    moved = looks.apply_look(flat, looks.Look("T", icicles=1.0),
                             seed=7)
    assert not np.array_equal(out, moved)
    weak = looks.apply_look(flat, looks.Look("T", icicles=0.1))
    assert (np.abs(weak - 0.35).sum()
            < np.abs(out - 0.35).sum())
    odd = np.full((37, 53, 3), 0.1, dtype=np.float32)
    assert looks.apply_look(
        odd, looks.Look("T", icicles=0.7)).shape == odd.shape
    tiny = np.full((1, 1, 3), 0.1, dtype=np.float32)
    assert np.isfinite(looks.apply_look(
        tiny, looks.Look("T", icicles=1.0))).all()


def test_icicle_cathedral_builtin_and_old_custom_look_loads():
    assert "Icicle Cathedral" in looks.look_names()
    assert len(looks.BUILTIN_LOOKS) == 72
    look = looks.builtin_look("Icicle Cathedral")
    assert look.icicles > 0 and looks.has_spatial(look)
    old = looks.Look.from_dict({"name": "Old", "snowflakes": 0.3})
    assert old.icicles == 0.0 and old.snowflakes == 0.3
    assert looks.Look("T", icicles=9).validated().icicles == 1.0


def test_icicles_stripped_from_cube_lut():
    lut = looks.make_lut(looks.Look("T", icicles=1.0), size=5)
    plain = looks.make_lut(looks.Look("T"), size=5)
    assert np.allclose(lut, plain)


def test_keylight_unlocks_finish():
    effects = [{"displayName": "Keylight (1.2)",
                "matchName": "KEYLIGHT",
                "category": "Keying", "version": "1.2"},
               {"displayName": "Deep Glow",
                "matchName": "Deep Glow",
                "category": "Plugin Everything", "version": "2"}]
    det = ae_plugins.detect(effects)
    assert det["keylight"]["detected"]
    avail = ae_plugins.preset_availability(det)["keylight-finish"]
    assert avail["available"]
    assert avail["via"] == ["keylight"]
    assert [s["plugin"] for s in avail["steps"]] == [
        "keylight", "deep-glow"]
    locked = ae_plugins.preset_availability(
        ae_plugins.detect([]))["keylight-finish"]
    assert not locked["available"]
    assert "Keylight" in locked["needs_message"]


def test_changelog_heading_version_release_prefix():
    # "## Version 0.110.0 — 2026-12-11" and "## Release
    # v0.110.0 — 2026-12-11" failed the heading match, so that
    # release vanished from Latest/Archive.
    for heading, date in (
            ("## Version 0.110.0 — 2026-12-11", "2026-12-11"),
            ("## Release v0.110.0 — 2026-12-11", "2026-12-11"),
            ("## version v0.110.0", ""),
            ("## RELEASE 0.110.0 - 2026-12-11", "2026-12-11")):
        entries = parse_changelog(
            heading + "\n\n- item one\n- item two\n")
        assert entries[0]["version"] == "v0.110.0"
        assert entries[0]["date"] == date
        assert entries[0]["items"] == ["item one", "item two"]
    # Earlier heading shapes still parse as before.
    entries = parse_changelog(
        "## [v0.110.0] - 2026-12-11\n\n- item\n")
    assert entries[0]["date"] == "2026-12-11"
    entries = parse_changelog("## v0.110.0 —\n\n- item\n")
    assert entries[0]["date"] == ""
