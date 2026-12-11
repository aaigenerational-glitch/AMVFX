"""v0.111.0: frost look field + Frostbite Frame built-in,
Magic Bullet Cosmo plugin preset, changelog colon/comma/pipe
separator heading fix."""
import numpy as np

from amvfx import ae_plugins, looks
from amvfx.changelog import parse_changelog


def test_frost_deterministic_seed_moves():
    flat = np.full((160, 200, 3), 0.35, dtype=np.float32)
    out = looks.apply_look(flat, looks.Look("T", frost=1.0))
    assert not np.allclose(out, flat)
    again = looks.apply_look(flat, looks.Look("T", frost=1.0))
    assert np.array_equal(out, again)
    moved = looks.apply_look(flat, looks.Look("T", frost=1.0),
                             seed=7)
    assert not np.array_equal(out, moved)
    weak = looks.apply_look(flat, looks.Look("T", frost=0.1))
    assert (np.abs(weak - 0.35).sum()
            < np.abs(out - 0.35).sum())
    # Frost hugs the edges: corners change more than centre.
    corner = np.abs(out[:20, :20] - 0.35).mean()
    centre = np.abs(out[70:90, 90:110] - 0.35).mean()
    assert corner > centre
    odd = np.full((37, 53, 3), 0.1, dtype=np.float32)
    assert looks.apply_look(
        odd, looks.Look("T", frost=0.7)).shape == odd.shape
    tiny = np.full((1, 1, 3), 0.1, dtype=np.float32)
    assert np.isfinite(looks.apply_look(
        tiny, looks.Look("T", frost=1.0))).all()


def test_frostbite_frame_builtin_and_old_custom_look_loads():
    assert "Frostbite Frame" in looks.look_names()
    assert len(looks.BUILTIN_LOOKS) == 72
    look = looks.builtin_look("Frostbite Frame")
    assert look.frost > 0 and looks.has_spatial(look)
    old = looks.Look.from_dict({"name": "Old", "icicles": 0.3})
    assert old.frost == 0.0 and old.icicles == 0.3
    assert looks.Look("T", frost=9).validated().frost == 1.0


def test_frost_stripped_from_cube_lut():
    lut = looks.make_lut(looks.Look("T", frost=1.0), size=5)
    plain = looks.make_lut(looks.Look("T"), size=5)
    assert np.allclose(lut, plain)


def test_cosmo_unlocks_skin_finish():
    effects = [{"displayName": "Magic Bullet Cosmo II",
                "matchName": "Red Giant Cosmo",
                "category": "Magic Bullet", "version": "2"},
               {"displayName": "Deep Glow",
                "matchName": "Deep Glow",
                "category": "Plugin Everything", "version": "2"}]
    det = ae_plugins.detect(effects)
    assert det["cosmo"]["detected"]
    avail = ae_plugins.preset_availability(det)["cosmo-skin-finish"]
    assert avail["available"]
    assert avail["via"] == ["cosmo"]
    assert [s["plugin"] for s in avail["steps"]] == [
        "cosmo", "deep-glow"]
    locked = ae_plugins.preset_availability(
        ae_plugins.detect([]))["cosmo-skin-finish"]
    assert not locked["available"]
    assert "Magic Bullet Cosmo" in locked["needs_message"]


def test_changelog_heading_separator_variants():
    # "## v0.111.0: 2026-12-11" and "## v0.111.0, 2026-12-11"
    # failed the heading match, and "## v0.111.0 | 2026-12-11"
    # polluted the date with the pipe.
    for heading in ("## v0.111.0: 2026-12-11",
                    "## v0.111.0, 2026-12-11",
                    "## v0.111.0 | 2026-12-11",
                    "## v0.111.0:2026-12-11"):
        entries = parse_changelog(
            heading + "\n\n- item one\n- item two\n")
        assert entries[0]["version"] == "v0.111.0", heading
        assert entries[0]["date"] == "2026-12-11", heading
        assert entries[0]["items"] == ["item one", "item two"]
    # Earlier heading shapes still parse as before.
    entries = parse_changelog(
        "## [v0.111.0] - 2026-12-11\n\n- item\n")
    assert entries[0]["date"] == "2026-12-11"
    entries = parse_changelog("## v0.111.0 —\n\n- item\n")
    assert entries[0]["date"] == ""
