"""v0.101.0: paperplanes look field + Paper Plane Flight built-in,
Beauty Box plugin preset, changelog date-with-spaces fix."""
import numpy as np

from amvfx import ae_plugins, looks
from amvfx.changelog import parse_changelog


def test_paperplanes_deterministic_seed_moves():
    flat = np.full((160, 200, 3), 0.35, dtype=np.float32)
    out = looks.apply_look(flat, looks.Look("T", paperplanes=1.0))
    assert not np.allclose(out, flat)
    # Planes glide in the upper frame: top half changes more.
    assert (np.abs(out[:80] - 0.35).sum()
            > np.abs(out[80:] - 0.35).sum())
    again = looks.apply_look(flat, looks.Look("T", paperplanes=1.0))
    assert np.array_equal(out, again)
    moved = looks.apply_look(flat, looks.Look("T", paperplanes=1.0),
                             seed=7)
    assert not np.array_equal(out, moved)
    weak = looks.apply_look(flat, looks.Look("T", paperplanes=0.1))
    assert (np.abs(weak - 0.35).sum()
            < np.abs(out - 0.35).sum())
    odd = np.full((37, 53, 3), 0.1, dtype=np.float32)
    assert looks.apply_look(
        odd, looks.Look("T", paperplanes=0.7)).shape == odd.shape
    tiny = np.full((1, 1, 3), 0.1, dtype=np.float32)
    assert np.isfinite(looks.apply_look(
        tiny, looks.Look("T", paperplanes=1.0))).all()


def test_paper_plane_flight_builtin_and_old_custom_look_loads():
    assert "Paper Plane Flight" in looks.look_names()
    assert len(looks.BUILTIN_LOOKS) == 72
    look = looks.builtin_look("Paper Plane Flight")
    assert look.paperplanes > 0 and looks.has_spatial(look)
    old = looks.Look.from_dict({"name": "Old", "pinwheels": 0.3})
    assert old.paperplanes == 0.0 and old.pinwheels == 0.3
    assert looks.Look("T", paperplanes=9).validated().paperplanes == 1.0


def test_paperplanes_stripped_from_cube_lut():
    lut = looks.make_lut(looks.Look("T", paperplanes=1.0), size=5)
    plain = looks.make_lut(looks.Look("T"), size=5)
    assert np.allclose(lut, plain)


def test_beauty_box_unlocks_beauty_pass():
    effects = [{"displayName": "Beauty Box",
                "matchName": "Beauty Box",
                "category": "Digital Anarchy", "version": "1"},
               {"displayName": "Deep Glow",
                "matchName": "Deep Glow",
                "category": "Plugin Everything", "version": "1"}]
    det = ae_plugins.detect(effects)
    assert det["beauty-box"]["detected"]
    avail = ae_plugins.preset_availability(det)["beauty-box-pass"]
    assert avail["available"] and avail["via"] == ["beauty-box"]
    assert [s["plugin"] for s in avail["steps"]] == [
        "beauty-box", "deep-glow"]
    locked = ae_plugins.preset_availability(
        ae_plugins.detect([]))["beauty-box-pass"]
    assert not locked["available"]
    assert "Beauty Box" in locked["needs_message"]


def test_changelog_date_with_spaces_keeps_entry():
    # A heading dated "Dec 11, 2026" used to fail the whole
    # heading match, vanishing the release from Latest/Archive.
    entries = parse_changelog(
        "## v0.101.0 — Dec 11, 2026\n\n- thing\n\n"
        "## v0.100.0 — 2026-12-11\n\n- older\n")
    assert [e["version"] for e in entries] == ["v0.101.0", "v0.100.0"]
    assert entries[0]["date"] == "Dec 11, 2026"
    assert entries[0]["items"] == ["thing"]
    assert entries[1]["date"] == "2026-12-11"
    # Missing date still parses.
    assert parse_changelog("## v1.0\n\n- x\n")[0]["date"] == ""
