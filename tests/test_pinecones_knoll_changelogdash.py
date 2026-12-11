"""v0.107.0: pinecones look field + Pinecone Hollow built-in,
Knoll Light Factory plugin preset, changelog trailing-dash fix."""
import numpy as np

from amvfx import ae_plugins, looks
from amvfx.changelog import parse_changelog


def test_pinecones_deterministic_seed_moves():
    flat = np.full((160, 200, 3), 0.35, dtype=np.float32)
    out = looks.apply_look(flat, looks.Look("T", pinecones=1.0))
    assert not np.allclose(out, flat)
    again = looks.apply_look(flat, looks.Look("T", pinecones=1.0))
    assert np.array_equal(out, again)
    moved = looks.apply_look(flat, looks.Look("T", pinecones=1.0),
                             seed=7)
    assert not np.array_equal(out, moved)
    weak = looks.apply_look(flat, looks.Look("T", pinecones=0.1))
    assert (np.abs(weak - 0.35).sum()
            < np.abs(out - 0.35).sum())
    odd = np.full((37, 53, 3), 0.1, dtype=np.float32)
    assert looks.apply_look(
        odd, looks.Look("T", pinecones=0.7)).shape == odd.shape
    tiny = np.full((1, 1, 3), 0.1, dtype=np.float32)
    assert np.isfinite(looks.apply_look(
        tiny, looks.Look("T", pinecones=1.0))).all()


def test_pinecone_hollow_builtin_and_old_custom_look_loads():
    assert "Pinecone Hollow" in looks.look_names()
    assert len(looks.BUILTIN_LOOKS) == 72
    look = looks.builtin_look("Pinecone Hollow")
    assert look.pinecones > 0 and looks.has_spatial(look)
    old = looks.Look.from_dict({"name": "Old", "mushrooms": 0.3})
    assert old.pinecones == 0.0 and old.mushrooms == 0.3
    assert looks.Look("T", pinecones=9).validated().pinecones == 1.0


def test_pinecones_stripped_from_cube_lut():
    lut = looks.make_lut(looks.Look("T", pinecones=1.0), size=5)
    plain = looks.make_lut(looks.Look("T"), size=5)
    assert np.allclose(lut, plain)


def test_knoll_light_factory_unlocks_flare_finish():
    effects = [{"displayName": "Knoll Light Factory",
                "matchName": "Knoll Light Factory",
                "category": "RG VFX", "version": "3"},
               {"displayName": "Deep Glow",
                "matchName": "Deep Glow",
                "category": "Plugin Everything", "version": "2"}]
    det = ae_plugins.detect(effects)
    assert det["knoll-light-factory"]["detected"]
    avail = ae_plugins.preset_availability(det)[
        "knoll-flare-finish"]
    assert avail["available"]
    assert avail["via"] == ["knoll-light-factory"]
    assert [s["plugin"] for s in avail["steps"]] == [
        "knoll-light-factory", "deep-glow"]
    locked = ae_plugins.preset_availability(
        ae_plugins.detect([]))["knoll-flare-finish"]
    assert not locked["available"]
    assert "Knoll Light Factory" in locked["needs_message"]


def test_changelog_heading_trailing_dash_no_date():
    # "## v0.107.0 —" (dash typed, date never filled in) failed
    # the heading match, so that release and its items vanished
    # from Latest/Archive.
    for heading in ("## v0.107.0 —", "## v0.107.0 -",
                    "## v0.107.0 — "):
        entries = parse_changelog(
            heading + "\n\n- item one\n- item two\n")
        assert entries[0]["version"] == "v0.107.0"
        assert entries[0]["date"] == ""
        assert entries[0]["items"] == ["item one", "item two"]
    # A dated heading still carries its date.
    entries = parse_changelog(
        "## v0.107.0 — 2026-12-11\n\n- item\n")
    assert entries[0]["date"] == "2026-12-11"
