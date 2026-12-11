"""v0.79.0: sparkle look field + Shoujo Sparkle built-in,
Stardust plugin preset, detection-consistency fix."""
import numpy as np

from amvfx import ae_plugins, looks


def test_sparkle_plants_star_on_highlight_flat_unchanged():
    img = np.full((120, 120, 3), 0.2, dtype=np.float32)
    img[60, 60] = 1.0  # lone bright highlight
    out = looks.apply_look(img, looks.Look("T", sparkle=1.0))
    # Star arms reach horizontally/vertically from the highlight
    # and fade with distance; far corners untouched.
    assert out[60, 64].min() > 0.25
    assert out[64, 60].min() > 0.25
    assert out[60, 63].min() > out[60, 66].min()
    assert np.allclose(out[0, 0], 0.2)
    assert np.allclose(out[119, 119], 0.2)
    # Flat frames — mid-grey and flat white — gain no sparkles:
    # no highlight stands out from the frame mean.
    for v in (0.5, 1.0):
        flat = np.full((60, 60, 3), v, dtype=np.float32)
        assert np.allclose(
            looks.apply_look(flat, looks.Look("T", sparkle=1.0)), v)
    # Deterministic / seed-independent; odd shapes fine.
    again = looks.apply_look(img, looks.Look("T", sparkle=1.0),
                             seed=9)
    assert np.array_equal(out, again)
    odd = np.random.default_rng(0).random((37, 53, 3)).astype(
        np.float32)
    assert looks.apply_look(
        odd, looks.Look("T", sparkle=0.7)).shape == odd.shape


def test_shoujo_sparkle_builtin_and_old_custom_look_loads():
    assert "Shoujo Sparkle" in looks.look_names()
    assert len(looks.BUILTIN_LOOKS) == 72
    look = looks.builtin_look("Shoujo Sparkle")
    assert look.sparkle > 0 and looks.has_spatial(look)
    old = looks.Look.from_dict({"name": "Old", "reflect": 0.3})
    assert old.sparkle == 0.0 and old.reflect == 0.3
    assert looks.Look("T", sparkle=9).validated().sparkle == 1.0


def test_sparkle_stripped_from_cube_lut():
    lut = looks.make_lut(looks.Look("T", sparkle=1.0), size=5)
    plain = looks.make_lut(looks.Look("T"), size=5)
    assert np.allclose(lut, plain)


def test_stardust_unlocks_particles_preset():
    effects = [{"displayName": "Stardust",
                "matchName": "Superluminal Stardust",
                "category": "Superluminal", "version": "1"},
               {"displayName": "Deep Glow",
                "matchName": "Deep Glow",
                "category": "Plugin Everything", "version": "1"}]
    det = ae_plugins.detect(effects)
    assert det["stardust"]["detected"]
    avail = ae_plugins.preset_availability(det)[
        "stardust-particles"]
    assert avail["available"] and avail["via"] == ["stardust"]
    stack = ae_plugins.effect_stack("stardust-particles", det)
    assert stack["match_name"] == "Superluminal Stardust"
    assert any(s["role"] == "glow finish" for s in stack["steps"])
    locked = ae_plugins.preset_availability({})[
        "stardust-particles"]
    assert not locked["available"]
    assert "Stardust" in locked["needs_message"]


def test_detection_flag_derived_from_effects():
    # Stale "detected": false beside real effects: summary used
    # to list Saber missing while its preset was available.
    det = {"saber": {"detected": False, "effects": [
        {"displayName": "Saber", "matchName": "VC Saber",
         "category": "Video Copilot", "version": "1"}]}}
    s = ae_plugins.summary(det)
    assert "saber" in s["detected"]
    assert "saber" not in s["missing"]
    assert "character-aura" in s["presets_available"]
    # "detected": true with no effects claims nothing.
    det2 = {"saber": {"detected": True, "effects": []}}
    s2 = ae_plugins.summary(det2)
    assert "saber" in s2["missing"]
    assert "character-aura" in s2["presets_locked"]
    # Nameless effects are dropped, not applied as matchName "".
    det3 = {"saber": {"detected": True, "effects": [
        {"displayName": "", "matchName": "",
         "category": "", "version": ""}]}}
    s3 = ae_plugins.summary(det3)
    assert "saber" in s3["missing"]
    assert "character-aura" in s3["presets_locked"]
