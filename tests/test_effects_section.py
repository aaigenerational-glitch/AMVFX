"""Effects & Colour section (John 2026-12-20)."""
import numpy as np
import pytest

from amvfx import effects


def _img():
    rng = np.random.default_rng(2)
    return rng.random((60, 80, 3)).astype(np.float32)


def test_registry_covers_153_plus_new():
    reg = effects.registry()
    ids = {e["id"] for e in reg}
    # v2: 164 single-slider entries merged into 62 compound
    # effects; every legacy id resolves through aliases.
    assert len(reg) == 62
    for eid in ("fx.blur", "colour.balance", "fx.vignette",
                "stage.matte", "colour.lift_gamma_gain",
                "colour.curves", "colour.hue_vs",
                "colour.qualifier", "fx.bloom", "fx.drop_shadow",
                "clean.deband", "clean.denoise",
                "clean.edge_clean"):
        assert eid in ids
    for legacy in ("pass.blur", "relight.saturation",
                   "relight.vignette_protect_subject",
                   "stage.feather", "colour.hue_vs_sat",
                   "clean.despeckle"):
        assert effects.resolve_effect_id(legacy) in ids
    assert {e["category"] for e in reg} == set(effects.CATEGORIES)
    # Legacy ids / UI element ids preserved (no orphans).
    by_id = effects.registry_by_id()
    assert by_id["colour.balance"]["ui_element_id"] == \
        "rel-x-saturation"
    assert by_id["stage.matte"]["ui_element_id"] == \
        "stage-x-feather"


def test_stack_bypass_mix_reorder_compile():
    stack = [
        {"uid": "a", "effect_id": "relight.saturation",
         "params": {"value": 1.5}},
        {"uid": "b", "effect_id": "stage.feather",
         "params": {"value": 4}},
        {"uid": "c", "effect_id": "pass.blur",
         "params": {"kernel": 9}},
        {"uid": "d", "effect_id": "pass.sepia", "enabled": False},
    ]
    moved = effects.stack_move(stack, "c", -1)
    assert [e["uid"] for e in moved] == ["a", "c", "b", "d"]
    compiled = effects.compile_stack(stack)
    assert compiled["relight"] == {"saturation": 1.5,
                                   "blur_amount": 1.0}
    assert compiled["stage_options"] == {"feather": 4}
    assert compiled["fx"][0]["effect_id"] == "fx.blur"
    assert compiled["fx"][0]["params"]["radius"] == 9
    with pytest.raises(ValueError):
        effects.validate_stack([{"effect_id": "nope.nope"}])


def test_colour_wheels_curves_qualifier():
    img = np.full((20, 20, 3), 0.5, np.float32)
    out, _ = effects.apply_stack(img, [
        {"effect_id": "colour.lift_gamma_gain",
         "params": {"gain_r": 1.4, "lift_b": 0.1}}])
    assert out[..., 0].mean() > 0.6
    assert out[..., 2].mean() > 0.5
    out, _ = effects.apply_stack(img, [
        {"effect_id": "colour.curves",
         "params": {"master": [[0, 0.2], [1, 0.8]]}}])
    assert 0.45 < out.mean() < 0.55
    red = np.zeros((20, 20, 3), np.float32)
    red[..., 0] = 0.8
    out, _ = effects.apply_stack(red, [
        {"effect_id": "colour.qualifier",
         "params": {"hue_center": 0, "hue_width": 60,
                    "brightness": 0.2}}])
    assert out[..., 0].mean() > 0.85
    blue = np.zeros((20, 20, 3), np.float32)
    blue[..., 2] = 0.8
    out, _ = effects.apply_stack(blue, [
        {"effect_id": "colour.qualifier",
         "params": {"hue_center": 0, "hue_width": 60,
                    "brightness": 0.2}}])
    assert out[..., 2].mean() == pytest.approx(0.8, abs=0.02)


def test_bloom_pass_aware_and_cleaning():
    img = np.full((40, 40, 3), 0.3, np.float32)
    spec = np.zeros((40, 40), np.float32)
    spec[18:22, 18:22] = 1.0
    with_spec, notes = effects.apply_stack(
        img, [{"effect_id": "fx.bloom", "params": {"strength": 1}}],
        passes={"specular": spec})
    without, notes2 = effects.apply_stack(
        img, [{"effect_id": "fx.bloom", "params": {"strength": 1}}])
    assert with_spec.max() > without.max()
    assert any("specular" in n for n in notes2)
    noisy = _img()
    cleaned, _ = effects.apply_stack(noisy, [
        {"effect_id": "clean.despeckle", "params": {}},
        {"effect_id": "clean.deband", "params": {}}])
    assert cleaned.shape == noisy.shape
    assert not np.allclose(cleaned, noisy)


def test_drop_shadow_and_edge_clean_use_alpha():
    img = np.full((60, 80, 3), 0.7, np.float32)
    alpha = np.zeros((60, 80), np.float32)
    alpha[10:50, 30:50] = 1.0
    out, _ = effects.apply_stack(
        img, [{"effect_id": "fx.drop_shadow", "params": {}}],
        passes={"alpha": alpha})
    assert out[55, 58].mean() < 0.7  # shadow offset down-right
    passes = {"alpha": alpha}
    effects.apply_stack(
        img, [{"effect_id": "clean.edge_clean", "params": {}}],
        passes=passes)


def test_scopes_shapes():
    s = effects.scopes(_img())
    assert len(s["histogram"]) == 3
    assert len(s["histogram"][0]) == 64
    assert len(s["waveform"]) == 64
    assert len(s["parade"]) == 3
    assert len(s["vectorscope"]) == 64
    assert sum(s["histogram"][0]) > 0


def test_stack_presets_roundtrip(tmp_path):
    presets = effects.load_stack_presets(str(tmp_path))
    assert "Clean Anime" in presets
    effects.save_stack_preset(str(tmp_path), "Mine", [
        {"effect_id": "fx.bloom", "params": {"strength": 0.9}}])
    again = effects.load_stack_presets(str(tmp_path))
    assert again["Mine"][0]["effect_id"] == "fx.bloom"


def test_effects_api(tmp_path):
    from amvfx import desktop_api, io_utils
    code, body = desktop_api.handle("GET", "/api/effects")
    assert code == 200 and len(body["effects"]) == 62
    img = tmp_path / "frame.png"
    io_utils.save_png(str(img), _img())
    code, body = desktop_api.handle("POST", "/api/effects/apply", {
        "image": str(img),
        "stack": [{"effect_id": "colour.lift_gamma_gain",
                   "params": {"gain_r": 1.3}}]})
    assert code == 200, body
    assert body["scopes"]["bins"] == 64
