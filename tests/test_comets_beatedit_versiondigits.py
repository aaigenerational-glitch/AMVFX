"""v0.96.0: comets look field + Comet Shower built-in,
BeatEdit plugin preset, huge-digit version-parse fix."""
import numpy as np

from amvfx import ae_plugins, looks, updater


def test_comets_cool_deterministic_seed_moves():
    flat = np.full((160, 200, 3), 0.05, dtype=np.float32)
    out = looks.apply_look(flat, looks.Look("T", comets=1.0))
    # Cool white-blue streaks: blue gains more than red.
    assert (out[..., 2] - 0.05).sum() > (out[..., 0] - 0.05).sum()
    assert out.mean() > 0.055
    again = looks.apply_look(flat, looks.Look("T", comets=1.0))
    assert np.array_equal(out, again)
    moved = looks.apply_look(flat, looks.Look("T", comets=1.0), seed=7)
    assert not np.array_equal(out, moved)
    weak = looks.apply_look(flat, looks.Look("T", comets=0.1))
    assert (weak - 0.05).sum() < (out - 0.05).sum()
    odd = np.full((37, 53, 3), 0.1, dtype=np.float32)
    assert looks.apply_look(
        odd, looks.Look("T", comets=0.7)).shape == odd.shape
    tiny = np.full((1, 1, 3), 0.1, dtype=np.float32)
    assert np.isfinite(looks.apply_look(
        tiny, looks.Look("T", comets=1.0))).all()


def test_comet_shower_builtin_and_old_custom_look_loads():
    assert "Comet Shower" in looks.look_names()
    assert len(looks.BUILTIN_LOOKS) == 72
    look = looks.builtin_look("Comet Shower")
    assert look.comets > 0 and looks.has_spatial(look)
    old = looks.Look.from_dict({"name": "Old", "lanterns": 0.3})
    assert old.comets == 0.0 and old.lanterns == 0.3
    assert looks.Look("T", comets=9).validated().comets == 1.0


def test_comets_stripped_from_cube_lut():
    lut = looks.make_lut(looks.Look("T", comets=1.0), size=5)
    plain = looks.make_lut(looks.Look("T"), size=5)
    assert np.allclose(lut, plain)


def test_beatedit_unlocks_beat_sync_markers():
    effects = [{"displayName": "BeatEdit",
                "matchName": "BeatEdit",
                "category": "aescripts", "version": "2"},
               {"displayName": "Trapcode Sound Keys",
                "matchName": "Trapcode Sound Keys",
                "category": "RG Trapcode", "version": "18"}]
    det = ae_plugins.detect(effects)
    assert det["beatedit"]["detected"]
    avail = ae_plugins.preset_availability(det)["beat-sync-markers"]
    assert avail["available"] and avail["via"] == ["beatedit"]
    assert [s["plugin"] for s in avail["steps"]] == [
        "beatedit", "trapcode-sound-keys"]
    locked = ae_plugins.preset_availability(
        ae_plugins.detect([]))["beat-sync-markers"]
    assert not locked["available"]
    assert "BeatEdit" in locked["needs_message"]


def test_huge_digit_version_chunk_does_not_crash():
    # A chunk past Python's 4300-digit int limit used to crash
    # the update check with a raw ValueError.
    huge = "0." + "9" * 5000 + ".0"
    parsed = updater.parse_version(huge)
    assert parsed[0] == 0 and parsed[2] == 0
    assert updater.is_newer(huge, "0.96.0")
    # Leading digits survive the cap, so ordering still reads.
    other = "0." + "8" * 5000 + ".0"
    assert updater.is_newer(huge, other)
    assert not updater.is_newer(other, huge)
    assert not updater.is_newer(huge, huge)
    assert updater.parse_version("0.96.0") == (0, 96, 0)
