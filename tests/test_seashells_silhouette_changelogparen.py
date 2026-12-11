"""v0.108.0: seashells look field + Seashell Shore built-in,
Boris FX Silhouette plugin preset, changelog parenthesised-date fix."""
import numpy as np

from amvfx import ae_plugins, looks
from amvfx.changelog import parse_changelog


def test_seashells_deterministic_seed_moves():
    flat = np.full((160, 200, 3), 0.35, dtype=np.float32)
    out = looks.apply_look(flat, looks.Look("T", seashells=1.0))
    assert not np.allclose(out, flat)
    again = looks.apply_look(flat, looks.Look("T", seashells=1.0))
    assert np.array_equal(out, again)
    moved = looks.apply_look(flat, looks.Look("T", seashells=1.0),
                             seed=7)
    assert not np.array_equal(out, moved)
    weak = looks.apply_look(flat, looks.Look("T", seashells=0.1))
    assert (np.abs(weak - 0.35).sum()
            < np.abs(out - 0.35).sum())
    odd = np.full((37, 53, 3), 0.1, dtype=np.float32)
    assert looks.apply_look(
        odd, looks.Look("T", seashells=0.7)).shape == odd.shape
    tiny = np.full((1, 1, 3), 0.1, dtype=np.float32)
    assert np.isfinite(looks.apply_look(
        tiny, looks.Look("T", seashells=1.0))).all()


def test_seashell_shore_builtin_and_old_custom_look_loads():
    assert "Seashell Shore" in looks.look_names()
    assert len(looks.BUILTIN_LOOKS) == 72
    look = looks.builtin_look("Seashell Shore")
    assert look.seashells > 0 and looks.has_spatial(look)
    old = looks.Look.from_dict({"name": "Old", "pinecones": 0.3})
    assert old.seashells == 0.0 and old.pinecones == 0.3
    assert looks.Look("T", seashells=9).validated().seashells == 1.0


def test_seashells_stripped_from_cube_lut():
    lut = looks.make_lut(looks.Look("T", seashells=1.0), size=5)
    plain = looks.make_lut(looks.Look("T"), size=5)
    assert np.allclose(lut, plain)


def test_silhouette_unlocks_roto_finish():
    effects = [{"displayName": "Silhouette",
                "matchName": "Silhouette",
                "category": "Boris FX", "version": "2024"},
               {"displayName": "Deep Glow",
                "matchName": "Deep Glow",
                "category": "Plugin Everything", "version": "2"}]
    det = ae_plugins.detect(effects)
    assert det["silhouette"]["detected"]
    avail = ae_plugins.preset_availability(det)[
        "silhouette-roto-finish"]
    assert avail["available"]
    assert avail["via"] == ["silhouette"]
    assert [s["plugin"] for s in avail["steps"]] == [
        "silhouette", "deep-glow"]
    locked = ae_plugins.preset_availability(
        ae_plugins.detect([]))["silhouette-roto-finish"]
    assert not locked["available"]
    assert "Boris FX Silhouette" in locked["needs_message"]


def test_changelog_heading_parenthesised_date():
    # "## v0.108.0 (2026-12-11)" failed the heading match, so
    # that release and its items vanished from Latest/Archive.
    for heading in ("## v0.108.0 (2026-12-11)",
                    "## v0.108.0 — (2026-12-11)",
                    "## v0.108.0 - (Dec 11, 2026)"):
        entries = parse_changelog(
            heading + "\n\n- item one\n- item two\n")
        assert entries[0]["version"] == "v0.108.0"
        assert "(" not in entries[0]["date"]
        assert ")" not in entries[0]["date"]
        assert entries[0]["items"] == ["item one", "item two"]
    entries = parse_changelog(
        "## v0.108.0 (2026-12-11)\n\n- item\n")
    assert entries[0]["date"] == "2026-12-11"
    # Plain and trailing-dash headings still parse as before.
    entries = parse_changelog("## v0.108.0 —\n\n- item\n")
    assert entries[0]["date"] == ""
    entries = parse_changelog(
        "## v0.108.0 — 2026-12-11\n\n- item\n")
    assert entries[0]["date"] == "2026-12-11"
