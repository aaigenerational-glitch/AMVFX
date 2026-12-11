"""v0.95.0: lanterns look field + Sky Lanterns built-in,
Dehancer plugin preset, prerelease version-parse fix."""
import numpy as np

from amvfx import ae_plugins, looks, updater


def test_lanterns_warm_deterministic_seed_moves():
    flat = np.full((160, 200, 3), 0.05, dtype=np.float32)
    out = looks.apply_look(flat, looks.Look("T", lanterns=1.0))
    # Warm lanterns: red gains far more than blue.
    assert (out[..., 0] - 0.05).sum() > 2 * (out[..., 2] - 0.05).sum()
    assert out.mean() > 0.07
    again = looks.apply_look(flat, looks.Look("T", lanterns=1.0))
    assert np.array_equal(out, again)
    moved = looks.apply_look(flat, looks.Look("T", lanterns=1.0), seed=7)
    assert not np.array_equal(out, moved)
    weak = looks.apply_look(flat, looks.Look("T", lanterns=0.1))
    assert (weak - 0.05).sum() < (out - 0.05).sum()
    odd = np.full((37, 53, 3), 0.1, dtype=np.float32)
    assert looks.apply_look(
        odd, looks.Look("T", lanterns=0.7)).shape == odd.shape
    tiny = np.full((1, 1, 3), 0.1, dtype=np.float32)
    assert np.isfinite(looks.apply_look(
        tiny, looks.Look("T", lanterns=1.0))).all()


def test_sky_lanterns_builtin_and_old_custom_look_loads():
    assert "Sky Lanterns" in looks.look_names()
    assert len(looks.BUILTIN_LOOKS) == 72
    look = looks.builtin_look("Sky Lanterns")
    assert look.lanterns > 0 and looks.has_spatial(look)
    old = looks.Look.from_dict({"name": "Old", "aurora": 0.3})
    assert old.lanterns == 0.0 and old.aurora == 0.3
    assert looks.Look("T", lanterns=9).validated().lanterns == 1.0


def test_lanterns_stripped_from_cube_lut():
    lut = looks.make_lut(looks.Look("T", lanterns=1.0), size=5)
    plain = looks.make_lut(looks.Look("T"), size=5)
    assert np.allclose(lut, plain)


def test_dehancer_unlocks_dehancer_film_grade():
    effects = [{"displayName": "Dehancer Pro",
                "matchName": "Dehancer Pro",
                "category": "Dehancer", "version": "7"},
               {"displayName": "Deep Glow",
                "matchName": "Deep Glow",
                "category": "Plugin Everything", "version": "1"}]
    det = ae_plugins.detect(effects)
    assert det["dehancer"]["detected"]
    avail = ae_plugins.preset_availability(det)["dehancer-film-grade"]
    assert avail["available"] and avail["via"] == ["dehancer"]
    assert [s["plugin"] for s in avail["steps"]] == [
        "dehancer", "deep-glow"]
    locked = ae_plugins.preset_availability(
        ae_plugins.detect([]))["dehancer-film-grade"]
    assert not locked["available"]
    assert "Dehancer" in locked["needs_message"]


def test_prerelease_suffix_not_a_phantom_update():
    # "0.94.0-rc1" used to parse as (0, 94, 1): newer than the
    # 0.94.0 release, so the updater offered it forever.
    assert updater.parse_version("0.94.0-rc1") == (0, 94, 0)
    assert not updater.is_newer("0.94.0-rc1", "0.94.0")
    assert updater.parse_version("0.94.0+build5") == (0, 94, 0)
    assert not updater.is_newer("0.94.0+build5", "0.94.0")
    assert updater.is_newer("0.95.0-rc1", "0.94.0")
    assert updater.is_newer("v0.95.0", "0.94.0")
    # Superscript digits pass str.isdigit() but crash int().
    assert updater.parse_version("0.94.0²") == (0, 94, 0)
    assert updater.parse_version("².0.0") == (0, 0, 0)
