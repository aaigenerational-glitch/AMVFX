"""v0.94.0: aurora look field + Northern Lights built-in,
FilmConvert plugin preset, control-character effect-name fix."""
import numpy as np

from amvfx import ae_plugins, looks


def test_aurora_curtains_top_deterministic_seed_moves():
    flat = np.full((160, 200, 3), 0.05, dtype=np.float32)
    out = looks.apply_look(flat, looks.Look("T", aurora=1.0))
    # Curtains live high in frame: top rows gain far more.
    assert out[:40].mean() > out[-20:].mean() + 0.05
    # Green-dominant aurora: green gains more than red.
    assert (out[..., 1] - 0.05).sum() > (out[..., 0] - 0.05).sum()
    again = looks.apply_look(flat, looks.Look("T", aurora=1.0))
    assert np.array_equal(out, again)
    moved = looks.apply_look(flat, looks.Look("T", aurora=1.0), seed=7)
    assert not np.array_equal(out, moved)
    weak = looks.apply_look(flat, looks.Look("T", aurora=0.1))
    assert (weak - 0.05).sum() < (out - 0.05).sum()
    odd = np.full((37, 53, 3), 0.1, dtype=np.float32)
    assert looks.apply_look(
        odd, looks.Look("T", aurora=0.7)).shape == odd.shape
    tiny = np.full((1, 1, 3), 0.1, dtype=np.float32)
    assert np.isfinite(looks.apply_look(
        tiny, looks.Look("T", aurora=1.0))).all()


def test_northern_lights_builtin_and_old_custom_look_loads():
    assert "Northern Lights" in looks.look_names()
    assert len(looks.BUILTIN_LOOKS) == 72
    look = looks.builtin_look("Northern Lights")
    assert look.aurora > 0 and looks.has_spatial(look)
    old = looks.Look.from_dict({"name": "Old", "mist": 0.3})
    assert old.aurora == 0.0 and old.mist == 0.3
    assert looks.Look("T", aurora=9).validated().aurora == 1.0


def test_aurora_stripped_from_cube_lut():
    lut = looks.make_lut(looks.Look("T", aurora=1.0), size=5)
    plain = looks.make_lut(looks.Look("T"), size=5)
    assert np.allclose(lut, plain)


def test_filmconvert_unlocks_film_stock_grade():
    effects = [{"displayName": "FilmConvert Nitrate",
                "matchName": "FilmConvert Nitrate",
                "category": "FilmConvert", "version": "3"},
               {"displayName": "Deep Glow",
                "matchName": "Deep Glow",
                "category": "Plugin Everything", "version": "1"}]
    det = ae_plugins.detect(effects)
    assert det["filmconvert"]["detected"]
    avail = ae_plugins.preset_availability(det)["film-stock-grade"]
    assert avail["available"] and avail["via"] == ["filmconvert"]
    assert [s["plugin"] for s in avail["steps"]] == [
        "filmconvert", "deep-glow"]
    locked = ae_plugins.preset_availability(
        ae_plugins.detect([]))["film-stock-grade"]
    assert not locked["available"]
    assert "FilmConvert" in locked["needs_message"]


def test_control_character_effect_name_not_applied():
    # "Deep\nGlow" used to normalise to a match and reach the CEP
    # host as that literal matchName — a dead Apply.
    for bad in ("Deep\nGlow", "Deep\tGlow", "Deep\x00Glow",
                "Deep\ud800Glow", "Deep\x7fGlow"):
        effects = [{"displayName": bad, "matchName": bad,
                    "category": "x", "version": "1"}]
        det = ae_plugins.detect(effects)
        assert not det["deep-glow"]["detected"], repr(bad)
        avail = ae_plugins.preset_availability(det)["dark-glow"]
        assert not avail["available"]
    # A real name beside a junk category still detects and applies
    # with the exact matchName AE reported.
    effects = [{"displayName": "Deep Glow",
                "matchName": "Deep Glow",
                "category": "Plug\nin", "version": "1"}]
    det = ae_plugins.detect(effects)
    stack = ae_plugins.effect_stack("dark-glow", det)
    assert stack["match_name"] == "Deep Glow"
