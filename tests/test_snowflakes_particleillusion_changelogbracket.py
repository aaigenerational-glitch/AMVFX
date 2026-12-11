"""v0.109.0: snowflakes look field + Snowflake Waltz built-in,
Boris FX Particle Illusion plugin preset, changelog
bracketed-version (Keep-a-Changelog) heading fix."""
import numpy as np

from amvfx import ae_plugins, looks
from amvfx.changelog import parse_changelog


def test_snowflakes_deterministic_seed_moves():
    flat = np.full((160, 200, 3), 0.35, dtype=np.float32)
    out = looks.apply_look(flat, looks.Look("T", snowflakes=1.0))
    assert not np.allclose(out, flat)
    again = looks.apply_look(flat, looks.Look("T", snowflakes=1.0))
    assert np.array_equal(out, again)
    moved = looks.apply_look(flat, looks.Look("T", snowflakes=1.0),
                             seed=7)
    assert not np.array_equal(out, moved)
    weak = looks.apply_look(flat, looks.Look("T", snowflakes=0.1))
    assert (np.abs(weak - 0.35).sum()
            < np.abs(out - 0.35).sum())
    odd = np.full((37, 53, 3), 0.1, dtype=np.float32)
    assert looks.apply_look(
        odd, looks.Look("T", snowflakes=0.7)).shape == odd.shape
    tiny = np.full((1, 1, 3), 0.1, dtype=np.float32)
    assert np.isfinite(looks.apply_look(
        tiny, looks.Look("T", snowflakes=1.0))).all()


def test_snowflake_waltz_builtin_and_old_custom_look_loads():
    assert "Snowflake Waltz" in looks.look_names()
    assert len(looks.BUILTIN_LOOKS) == 72
    look = looks.builtin_look("Snowflake Waltz")
    assert look.snowflakes > 0 and looks.has_spatial(look)
    old = looks.Look.from_dict({"name": "Old", "seashells": 0.3})
    assert old.snowflakes == 0.0 and old.seashells == 0.3
    assert looks.Look("T", snowflakes=9).validated().snowflakes == 1.0


def test_snowflakes_stripped_from_cube_lut():
    lut = looks.make_lut(looks.Look("T", snowflakes=1.0), size=5)
    plain = looks.make_lut(looks.Look("T"), size=5)
    assert np.allclose(lut, plain)


def test_particle_illusion_unlocks_burst():
    effects = [{"displayName": "BCC Particle Illusion",
                "matchName": "BCC Particle Illusion",
                "category": "Boris FX", "version": "2024"},
               {"displayName": "Deep Glow",
                "matchName": "Deep Glow",
                "category": "Plugin Everything", "version": "2"}]
    det = ae_plugins.detect(effects)
    assert det["particle-illusion"]["detected"]
    avail = ae_plugins.preset_availability(det)[
        "particle-illusion-burst"]
    assert avail["available"]
    assert avail["via"] == ["particle-illusion"]
    assert [s["plugin"] for s in avail["steps"]] == [
        "particle-illusion", "deep-glow"]
    locked = ae_plugins.preset_availability(
        ae_plugins.detect([]))["particle-illusion-burst"]
    assert not locked["available"]
    assert "Boris FX Particle Illusion" in locked["needs_message"]


def test_changelog_heading_bracketed_version():
    # Keep-a-Changelog "## [v0.109.0] - 2026-12-11" failed the
    # heading match, so that release vanished from Latest/Archive.
    for heading, date in (
            ("## [v0.109.0] - 2026-12-11", "2026-12-11"),
            ("## [0.109.0] — 2026-12-11", "2026-12-11"),
            ("## [v0.109.0]", ""),
            ("## v0.109.0 - [2026-12-11]", "2026-12-11")):
        entries = parse_changelog(
            heading + "\n\n- item one\n- item two\n")
        assert entries[0]["version"] == "v0.109.0"
        assert entries[0]["date"] == date
        assert entries[0]["items"] == ["item one", "item two"]
    # Earlier heading shapes still parse as before.
    entries = parse_changelog(
        "## v0.109.0 (2026-12-11)\n\n- item\n")
    assert entries[0]["date"] == "2026-12-11"
    entries = parse_changelog("## v0.109.0 —\n\n- item\n")
    assert entries[0]["date"] == ""
