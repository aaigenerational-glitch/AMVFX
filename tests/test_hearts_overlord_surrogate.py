"""v0.86.0: hearts look field + Sweet Hearts built-in, Overlord
plugin preset, lone-surrogate look-name fix."""
import numpy as np

from amvfx import ae_plugins, looks


def test_hearts_pink_deterministic_seed_moves():
    flat = np.full((160, 200, 3), 0.05, dtype=np.float32)
    out = looks.apply_look(flat, looks.Look("T", hearts=1.0))
    # Pink/red hearts: red gains most, blue least.
    gain = out.reshape(-1, 3).max(axis=0) - 0.05
    assert gain[0] > 0.5 and gain[0] > gain[2]
    again = looks.apply_look(flat, looks.Look("T", hearts=1.0))
    assert np.array_equal(out, again)
    moved = looks.apply_look(flat, looks.Look("T", hearts=1.0),
                             seed=7)
    assert not np.array_equal(out, moved)
    weak = looks.apply_look(flat, looks.Look("T", hearts=0.1))
    assert (weak > 0.05).sum() < (out > 0.05).sum()
    odd = np.full((37, 53, 3), 0.1, dtype=np.float32)
    assert looks.apply_look(
        odd, looks.Look("T", hearts=0.7)).shape == odd.shape
    tiny = np.full((1, 1, 3), 0.1, dtype=np.float32)
    assert np.isfinite(looks.apply_look(
        tiny, looks.Look("T", hearts=1.0))).all()


def test_sweet_hearts_builtin_and_old_custom_look_loads():
    assert "Sweet Hearts" in looks.look_names()
    assert len(looks.BUILTIN_LOOKS) == 72
    look = looks.builtin_look("Sweet Hearts")
    assert look.hearts > 0 and looks.has_spatial(look)
    old = looks.Look.from_dict({"name": "Old", "confetti": 0.3})
    assert old.hearts == 0.0 and old.confetti == 0.3
    assert looks.Look("T", hearts=9).validated().hearts == 1.0


def test_hearts_stripped_from_cube_lut():
    lut = looks.make_lut(looks.Look("T", hearts=1.0), size=5)
    plain = looks.make_lut(looks.Look("T"), size=5)
    assert np.allclose(lut, plain)


def test_overlord_unlocks_vector_preset():
    effects = [{"displayName": "Overlord",
                "matchName": "Overlord",
                "category": "BattleAxe", "version": "1"},
               {"displayName": "Deep Glow",
                "matchName": "Deep Glow",
                "category": "Plugin Everything", "version": "1"}]
    det = ae_plugins.detect(effects)
    assert det["overlord"]["detected"]
    avail = ae_plugins.preset_availability(det)["overlord-vector"]
    assert avail["available"] and avail["via"] == ["overlord"]
    stack = ae_plugins.effect_stack("overlord-vector", det)
    assert stack["match_name"] == "Overlord"
    assert any(s["role"] == "glow finish" for s in stack["steps"])
    locked = ae_plugins.preset_availability({})["overlord-vector"]
    assert not locked["available"]
    assert "Overlord" in locked["needs_message"]


def test_lone_surrogate_in_look_name_collapsed():
    # A "\ud800" escape in an imported preset's JSON survived
    # validation and crashed every UTF-8 write (.cube TITLE,
    # preset save) with UnicodeEncodeError.
    look = looks.Look("Bad\ud800Name\udfff").validated()
    assert look.name == "Bad Name"
    look.name.encode("utf-8")  # must not raise
    assert looks.Look("\ud800").validated().name == "Look"
    # 80-char truncation must not leave a trailing space.
    assert looks.Look("a" * 79 + " bbbb").validated().name == \
        "a" * 79
