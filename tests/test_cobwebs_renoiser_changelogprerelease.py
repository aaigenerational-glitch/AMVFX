"""v0.113.0: cobwebs look field + Cobweb Corner built-in,
Magic Bullet Renoiser plugin preset, changelog prerelease
suffix heading fix."""
import numpy as np

from amvfx import ae_plugins, looks
from amvfx.changelog import parse_changelog


def test_cobwebs_deterministic_seed_moves():
    flat = np.full((160, 200, 3), 0.35, dtype=np.float32)
    out = looks.apply_look(flat, looks.Look("T", cobwebs=1.0))
    assert not np.allclose(out, flat)
    again = looks.apply_look(flat, looks.Look("T", cobwebs=1.0))
    assert np.array_equal(out, again)
    moved = looks.apply_look(flat, looks.Look("T", cobwebs=1.0),
                             seed=7)
    assert not np.array_equal(out, moved)
    weak = looks.apply_look(flat, looks.Look("T", cobwebs=0.1))
    assert (np.abs(weak - 0.35).sum()
            < np.abs(out - 0.35).sum())
    odd = np.full((37, 53, 3), 0.1, dtype=np.float32)
    assert looks.apply_look(
        odd, looks.Look("T", cobwebs=0.7)).shape == odd.shape
    tiny = np.full((1, 1, 3), 0.1, dtype=np.float32)
    assert np.isfinite(looks.apply_look(
        tiny, looks.Look("T", cobwebs=1.0))).all()


def test_cobweb_corner_builtin_and_old_custom_look_loads():
    assert "Cobweb Corner" in looks.look_names()
    assert len(looks.BUILTIN_LOOKS) == 72
    look = looks.builtin_look("Cobweb Corner")
    assert look.cobwebs > 0 and looks.has_spatial(look)
    old = looks.Look.from_dict({"name": "Old", "dew": 0.3})
    assert old.cobwebs == 0.0 and old.dew == 0.3
    assert looks.Look("T", cobwebs=9).validated().cobwebs == 1.0


def test_cobwebs_stripped_from_cube_lut():
    lut = looks.make_lut(looks.Look("T", cobwebs=1.0), size=5)
    plain = looks.make_lut(looks.Look("T"), size=5)
    assert np.allclose(lut, plain)


def test_renoiser_unlocks_clean_plate():
    effects = [{"displayName": "Magic Bullet Renoiser",
                "matchName": "Red Giant Renoiser",
                "category": "Magic Bullet", "version": "3"},
               {"displayName": "Deep Glow",
                "matchName": "Deep Glow",
                "category": "Plugin Everything", "version": "2"}]
    det = ae_plugins.detect(effects)
    assert det["renoiser"]["detected"]
    avail = ae_plugins.preset_availability(
        det)["renoiser-clean-plate"]
    assert avail["available"]
    assert avail["via"] == ["renoiser"]
    assert [s["plugin"] for s in avail["steps"]] == [
        "renoiser", "deep-glow"]
    locked = ae_plugins.preset_availability(
        ae_plugins.detect([]))["renoiser-clean-plate"]
    assert not locked["available"]
    assert "Magic Bullet Renoiser" in locked["needs_message"]


def test_changelog_heading_prerelease_suffix():
    # A prerelease suffix was read as the date separator, so
    # the date showed "beta — 2026-12-11".
    for heading, version in (
            ("## v0.113.0-beta — 2026-12-11", "v0.113.0-beta"),
            ("## v0.113.0-rc.1 — 2026-12-11", "v0.113.0-rc.1"),
            ("## v0.113.0-alpha - 2026-12-11", "v0.113.0-alpha"),
            ("## [v0.113.0-preview] - 2026-12-11",
             "v0.113.0-preview")):
        entries = parse_changelog(
            heading + "\n\n- item one\n- item two\n")
        assert entries[0]["version"] == version, heading
        assert entries[0]["date"] == "2026-12-11", heading
        assert entries[0]["items"] == ["item one", "item two"]
    # Earlier heading shapes still parse as before.
    entries = parse_changelog(
        "## v0.113.0 — 2026-12-11\n\n- item\n")
    assert entries[0]["version"] == "v0.113.0"
    assert entries[0]["date"] == "2026-12-11"
    entries = parse_changelog("## v0.113.0 —\n\n- item\n")
    assert entries[0]["date"] == ""
