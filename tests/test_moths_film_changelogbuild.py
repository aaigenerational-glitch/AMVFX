"""v0.114.0: moths look field + Mothlight built-in,
Magic Bullet Film plugin preset, changelog build-metadata
heading fix."""
import numpy as np

from amvfx import ae_plugins, looks
from amvfx.changelog import parse_changelog


def test_moths_deterministic_seed_moves():
    flat = np.full((160, 200, 3), 0.35, dtype=np.float32)
    out = looks.apply_look(flat, looks.Look("T", moths=1.0))
    assert not np.allclose(out, flat)
    again = looks.apply_look(flat, looks.Look("T", moths=1.0))
    assert np.array_equal(out, again)
    moved = looks.apply_look(flat, looks.Look("T", moths=1.0),
                             seed=7)
    assert not np.array_equal(out, moved)
    weak = looks.apply_look(flat, looks.Look("T", moths=0.1))
    assert (np.abs(weak - 0.35).sum()
            < np.abs(out - 0.35).sum())
    odd = np.full((37, 53, 3), 0.1, dtype=np.float32)
    assert looks.apply_look(
        odd, looks.Look("T", moths=0.7)).shape == odd.shape
    tiny = np.full((1, 1, 3), 0.1, dtype=np.float32)
    assert np.isfinite(looks.apply_look(
        tiny, looks.Look("T", moths=1.0))).all()


def test_mothlight_builtin_and_old_custom_look_loads():
    assert "Mothlight" in looks.look_names()
    assert len(looks.BUILTIN_LOOKS) == 72
    look = looks.builtin_look("Mothlight")
    assert look.moths > 0 and looks.has_spatial(look)
    old = looks.Look.from_dict({"name": "Old", "cobwebs": 0.3})
    assert old.moths == 0.0 and old.cobwebs == 0.3
    assert looks.Look("T", moths=9).validated().moths == 1.0


def test_moths_stripped_from_cube_lut():
    lut = looks.make_lut(looks.Look("T", moths=1.0), size=5)
    plain = looks.make_lut(looks.Look("T"), size=5)
    assert np.allclose(lut, plain)


def test_magic_bullet_film_unlocks_stock_grade():
    effects = [{"displayName": "Magic Bullet Film",
                "matchName": "Red Giant Magic Bullet Film",
                "category": "Magic Bullet", "version": "1"},
               {"displayName": "Deep Glow",
                "matchName": "Deep Glow",
                "category": "Plugin Everything", "version": "2"}]
    det = ae_plugins.detect(effects)
    assert det["magic-bullet-film"]["detected"]
    avail = ae_plugins.preset_availability(
        det)["mb-film-stock-grade"]
    assert avail["available"]
    assert avail["via"] == ["magic-bullet-film"]
    assert [s["plugin"] for s in avail["steps"]] == [
        "magic-bullet-film", "deep-glow"]
    locked = ae_plugins.preset_availability(
        ae_plugins.detect([]))["mb-film-stock-grade"]
    assert not locked["available"]
    assert "Magic Bullet Film" in locked["needs_message"]


def test_changelog_heading_build_metadata():
    # Build metadata polluted the date as
    # "+build5 — 2026-12-11".
    for heading, version in (
            ("## v0.114.0+build5 — 2026-12-11",
             "v0.114.0+build5"),
            ("## v0.114.0-rc.1+exp.2 — 2026-12-11",
             "v0.114.0-rc.1+exp.2"),
            ("## [v0.114.0+001] - 2026-12-11", "v0.114.0+001")):
        entries = parse_changelog(
            heading + "\n\n- item one\n- item two\n")
        assert entries[0]["version"] == version, heading
        assert entries[0]["date"] == "2026-12-11", heading
        assert entries[0]["items"] == ["item one", "item two"]
    # Earlier heading shapes still parse as before.
    entries = parse_changelog(
        "## v0.114.0-beta — 2026-12-11\n\n- item\n")
    assert entries[0]["version"] == "v0.114.0-beta"
    assert entries[0]["date"] == "2026-12-11"
    entries = parse_changelog(
        "## v0.114.0 — 2026-12-11\n\n- item\n")
    assert entries[0]["version"] == "v0.114.0"
    assert entries[0]["date"] == "2026-12-11"
