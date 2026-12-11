"""v0.87.0: stars look field + Golden Stars built-in, Limber
plugin preset, lone-surrogate .cube TITLE fix."""
import numpy as np

from amvfx import ae_plugins, looks


def test_stars_gold_deterministic_seed_moves():
    flat = np.full((160, 200, 3), 0.05, dtype=np.float32)
    out = looks.apply_look(flat, looks.Look("T", stars=1.0))
    # Gold stars: red gains most, blue least.
    gain = out.reshape(-1, 3).max(axis=0) - 0.05
    assert gain[0] > 0.5 and gain[0] > gain[1] > gain[2]
    again = looks.apply_look(flat, looks.Look("T", stars=1.0))
    assert np.array_equal(out, again)
    moved = looks.apply_look(flat, looks.Look("T", stars=1.0),
                             seed=7)
    assert not np.array_equal(out, moved)
    weak = looks.apply_look(flat, looks.Look("T", stars=0.1))
    assert (weak > 0.05).sum() < (out > 0.05).sum()
    odd = np.full((37, 53, 3), 0.1, dtype=np.float32)
    assert looks.apply_look(
        odd, looks.Look("T", stars=0.7)).shape == odd.shape
    tiny = np.full((1, 1, 3), 0.1, dtype=np.float32)
    assert np.isfinite(looks.apply_look(
        tiny, looks.Look("T", stars=1.0))).all()


def test_golden_stars_builtin_and_old_custom_look_loads():
    assert "Golden Stars" in looks.look_names()
    assert len(looks.BUILTIN_LOOKS) == 72
    look = looks.builtin_look("Golden Stars")
    assert look.stars > 0 and looks.has_spatial(look)
    old = looks.Look.from_dict({"name": "Old", "hearts": 0.3})
    assert old.stars == 0.0 and old.hearts == 0.3
    assert looks.Look("T", stars=9).validated().stars == 1.0


def test_stars_stripped_from_cube_lut():
    lut = looks.make_lut(looks.Look("T", stars=1.0), size=5)
    plain = looks.make_lut(looks.Look("T"), size=5)
    assert np.allclose(lut, plain)


def test_limber_unlocks_limbs_preset():
    effects = [{"displayName": "Limber",
                "matchName": "Limber",
                "category": "BattleAxe", "version": "1"},
               {"displayName": "Deep Glow",
                "matchName": "Deep Glow",
                "category": "Plugin Everything", "version": "1"}]
    det = ae_plugins.detect(effects)
    assert det["limber"]["detected"]
    avail = ae_plugins.preset_availability(det)["limber-limbs"]
    assert avail["available"] and avail["via"] == ["limber"]
    stack = ae_plugins.effect_stack("limber-limbs", det)
    assert stack["match_name"] == "Limber"
    assert any(s["role"] == "glow finish" for s in stack["steps"])
    locked = ae_plugins.preset_availability({})["limber-limbs"]
    assert not locked["available"]
    assert "Limber" in locked["needs_message"]


def test_lone_surrogate_in_cube_title_collapsed(tmp_path):
    # A "\ud800" escape handed over as the .cube title passed the
    # control-char strip and crashed the UTF-8 write with
    # UnicodeEncodeError; DEL passed too.
    lut = looks.make_lut(looks.Look("T"), size=2)
    path = tmp_path / "t.cube"
    looks.write_cube(str(path), lut,
                     title="Bad\ud800Name\x7fEnd")
    first = path.read_text(encoding="utf-8").splitlines()[0]
    assert first == 'TITLE "Bad Name End"'
    assert looks.read_cube(str(path)).shape == (2, 2, 2, 3)
    # 120-char truncation must not leave a trailing space.
    looks.write_cube(str(path), lut, title="x" * 119 + " y")
    first = path.read_text(encoding="utf-8").splitlines()[0]
    assert first == 'TITLE "' + "x" * 119 + '"'
