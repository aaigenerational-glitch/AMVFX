"""v0.112.0: dew look field + Dewdrop Dawn built-in,
Magic Bullet Mojo plugin preset, changelog semicolon/dot/
bullet/slash/tilde separator heading fix."""
import numpy as np

from amvfx import ae_plugins, looks
from amvfx.changelog import parse_changelog


def test_dew_deterministic_seed_moves():
    flat = np.full((160, 200, 3), 0.35, dtype=np.float32)
    out = looks.apply_look(flat, looks.Look("T", dew=1.0))
    assert not np.allclose(out, flat)
    again = looks.apply_look(flat, looks.Look("T", dew=1.0))
    assert np.array_equal(out, again)
    moved = looks.apply_look(flat, looks.Look("T", dew=1.0),
                             seed=7)
    assert not np.array_equal(out, moved)
    weak = looks.apply_look(flat, looks.Look("T", dew=0.1))
    assert (np.abs(weak - 0.35).sum()
            < np.abs(out - 0.35).sum())
    odd = np.full((37, 53, 3), 0.1, dtype=np.float32)
    assert looks.apply_look(
        odd, looks.Look("T", dew=0.7)).shape == odd.shape
    tiny = np.full((1, 1, 3), 0.1, dtype=np.float32)
    assert np.isfinite(looks.apply_look(
        tiny, looks.Look("T", dew=1.0))).all()


def test_dewdrop_dawn_builtin_and_old_custom_look_loads():
    assert "Dewdrop Dawn" in looks.look_names()
    assert len(looks.BUILTIN_LOOKS) == 72
    look = looks.builtin_look("Dewdrop Dawn")
    assert look.dew > 0 and looks.has_spatial(look)
    old = looks.Look.from_dict({"name": "Old", "frost": 0.3})
    assert old.dew == 0.0 and old.frost == 0.3
    assert looks.Look("T", dew=9).validated().dew == 1.0


def test_dew_stripped_from_cube_lut():
    lut = looks.make_lut(looks.Look("T", dew=1.0), size=5)
    plain = looks.make_lut(looks.Look("T"), size=5)
    assert np.allclose(lut, plain)


def test_mojo_unlocks_blockbuster_grade():
    effects = [{"displayName": "Magic Bullet Mojo II",
                "matchName": "Red Giant Mojo",
                "category": "Magic Bullet", "version": "2"},
               {"displayName": "Deep Glow",
                "matchName": "Deep Glow",
                "category": "Plugin Everything", "version": "2"}]
    det = ae_plugins.detect(effects)
    assert det["mojo"]["detected"]
    avail = ae_plugins.preset_availability(
        det)["mojo-blockbuster-grade"]
    assert avail["available"]
    assert avail["via"] == ["mojo"]
    assert [s["plugin"] for s in avail["steps"]] == [
        "mojo", "deep-glow"]
    locked = ae_plugins.preset_availability(
        ae_plugins.detect([]))["mojo-blockbuster-grade"]
    assert not locked["available"]
    assert "Magic Bullet Mojo" in locked["needs_message"]


def test_changelog_heading_dot_separator_variants():
    # Semicolon/middle-dot/bullet/slash/tilde separators
    # polluted the date ("; 2026-12-11" shown in Updates).
    for heading in ("## v0.112.0; 2026-12-11",
                    "## v0.112.0 · 2026-12-11",
                    "## v0.112.0 • 2026-12-11",
                    "## v0.112.0 / 2026-12-11",
                    "## v0.112.0 ~ 2026-12-11",
                    "## v0.112.0;2026-12-11"):
        entries = parse_changelog(
            heading + "\n\n- item one\n- item two\n")
        assert entries[0]["version"] == "v0.112.0", heading
        assert entries[0]["date"] == "2026-12-11", heading
        assert entries[0]["items"] == ["item one", "item two"]
    # Earlier heading shapes still parse as before.
    entries = parse_changelog(
        "## v0.112.0 — 2026-12-11\n\n- item\n")
    assert entries[0]["date"] == "2026-12-11"
    entries = parse_changelog("## v0.112.0 —\n\n- item\n")
    assert entries[0]["date"] == ""
