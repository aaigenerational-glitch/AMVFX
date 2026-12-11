"""v0.77.0: reflect look field + Mirror Floor built-in,
Heat Distortion plugin preset, malformed-detection fix."""
import numpy as np
import pytest

from amvfx import ae_plugins, looks


def test_reflect_mirrors_bottom_band_top_untouched():
    img = np.zeros((100, 40, 3), dtype=np.float32)
    img[60:72] = 1.0  # bright band just above the horizon (72)
    out = looks.apply_look(img, looks.Look("T", reflect=1.0))
    # Top of frame untouched.
    assert np.array_equal(out[:72], img[:72])
    # Reflection strongest at the horizon, fading with depth:
    # row 72 mirrors row 71 (bright), the bottom row mirrors a
    # dark row far above the horizon band.
    assert out[72].min() > 0.4
    assert out[80].min() > out[99].min()
    assert out[99].max() < 0.05
    # Flat frame unchanged; seed-independent.
    flat = np.full((50, 30, 3), 0.6, dtype=np.float32)
    assert np.allclose(
        looks.apply_look(flat, looks.Look("T", reflect=1.0)), 0.6)
    again = looks.apply_look(img, looks.Look("T", reflect=1.0),
                             seed=9)
    assert np.array_equal(out, again)
    odd = np.random.default_rng(0).random((37, 53, 3)).astype(
        np.float32)
    assert looks.apply_look(
        odd, looks.Look("T", reflect=0.7)).shape == odd.shape


def test_mirror_floor_builtin_and_old_custom_look_loads():
    assert "Mirror Floor" in looks.look_names()
    assert len(looks.BUILTIN_LOOKS) == 72
    look = looks.builtin_look("Mirror Floor")
    assert look.reflect > 0 and looks.has_spatial(look)
    old = looks.Look.from_dict({"name": "Old", "letterbox": 0.3})
    assert old.reflect == 0.0 and old.letterbox == 0.3
    assert looks.Look("T", reflect=9).validated().reflect == 1.0


def test_reflect_stripped_from_cube_lut():
    lut = looks.make_lut(looks.Look("T", reflect=1.0), size=5)
    plain = looks.make_lut(looks.Look("T"), size=5)
    assert np.allclose(lut, plain)


def test_heat_distortion_unlocks_shimmer_preset():
    effects = [{"displayName": "Heat Distortion",
                "matchName": "VC Heat Distortion",
                "category": "Video Copilot", "version": "1"},
               {"displayName": "Deep Glow",
                "matchName": "Deep Glow",
                "category": "Plugin Everything", "version": "1"}]
    det = ae_plugins.detect(effects)
    assert det["heat-distortion"]["detected"]
    avail = ae_plugins.preset_availability(det)["heat-shimmer"]
    assert avail["available"] and avail["via"] == ["heat-distortion"]
    stack = ae_plugins.effect_stack("heat-shimmer", det)
    assert stack["match_name"] == "VC Heat Distortion"
    # Deep Glow companion rides along as the glow finish.
    assert [s["role"] for s in stack["steps"]] == [
        "primary", "glow finish"]


def test_heat_distortion_locked_names_plugin():
    det = ae_plugins.detect([])
    avail = ae_plugins.preset_availability(det)["heat-shimmer"]
    assert not avail["available"]
    assert "Heat Distortion" in avail["needs_message"]
    with pytest.raises(ValueError, match="Heat Distortion"):
        ae_plugins.effect_stack("heat-shimmer", det)


def test_partial_or_junk_detection_no_longer_crashes_raw():
    # A partial detection (older panel / hand-edited JSON) used to
    # crash summary() with AttributeError/KeyError, and summary({})
    # reported nothing missing at all.
    s = ae_plugins.summary({})
    assert s["detected"] == []
    assert set(s["missing"]) == set(ae_plugins.PLUGINS)
    # Unknown ids (newer registry) are not reported as detected.
    s = ae_plugins.summary(
        {"future-plugin": {"detected": True, "effects": []}})
    assert s["detected"] == []
    # Missing "detected"/"effects" keys read as not detected.
    avail = ae_plugins.preset_availability({"saber": {}})
    assert not avail["character-aura"]["available"]
    # Junk shapes refuse plainly with ValueError.
    for junk in (None, [], "saber", {"saber": "yes"},
                 {"saber": {"effects": "Saber"}},
                 {"saber": {"effects": ["Saber"]}}):
        with pytest.raises(ValueError, match="detection"):
            ae_plugins.summary(junk)
    with pytest.raises(ValueError, match="detection"):
        ae_plugins.effect_stack("character-aura", None)
    # A real detection still summarises exactly as before.
    det = ae_plugins.detect([{"displayName": "Saber",
                              "matchName": "Saber",
                              "category": "Video Copilot",
                              "version": "1"}])
    s = ae_plugins.summary(det)
    assert s["detected"] == ["saber"]
    assert "saber" not in s["missing"]
    assert "character-aura" in s["presets_available"]
