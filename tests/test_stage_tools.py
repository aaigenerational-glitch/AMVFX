import numpy as np
from amvfx import character_stage as cs
def _scene():
    rng = np.random.default_rng(3)
    char = rng.random((40, 60, 3), dtype=np.float32)
    alpha = np.zeros((40, 60), dtype=np.float32); alpha[10:35, 20:40] = 1
    plate = rng.random((40, 60, 3), dtype=np.float32)
    return char, alpha, plate
def test_49_stage_options():
    assert len(cs.STAGE_OPTION_DEFAULTS) == 49
    char, alpha, plate = _scene()
    base = cs.composite(char, alpha, plate)["image"]
    combos = {"outline_width": {"outline_width": 3, "outline_strength": 1},
              "reflection_blur": {"reflection_opacity": 0.8, "reflection_blur": 1},
              "reflection_offset": {"reflection_opacity": 0.8, "reflection_offset": 5},
              "rim_width": {"rim_width": 3, "rim_color_mix": 1}}
    for k, default in cs.STAGE_OPTION_DEFAULTS.items():
        opts = combos.get(k, {k: 0.5 if k == "opacity" else
                              0.7 if default in (0.0, 1.0) else default + 0.5})
        out = cs.composite(char, alpha, plate, options=opts)["image"]
        assert not np.allclose(base, out), k
def test_unknown_stage_option_refused():
    char, alpha, plate = _scene()
    try:
        cs.composite(char, alpha, plate, options={"nope": 1})
        raise AssertionError("should refuse")
    except ValueError:
        pass
