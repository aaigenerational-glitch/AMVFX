"""Effects engine v2: compound params, layer schema v2, no
silent no-ops, aliases, validation, compile, persistence."""
import dataclasses

import numpy as np
import pytest

from amvfx import character_stage, effects, pass_tools, relight


def _img():
    rng = np.random.default_rng(2)
    h, w = 64, 88
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    img = np.zeros((h, w, 3), np.float32)
    img[..., 0] = 0.25 + 0.6 * xx / w
    img[..., 1] = 0.3 + 0.5 * yy / h
    img[..., 2] = 0.7 - 0.5 * xx / w
    img[8:24, 8:28] = [0.9, 0.45, 0.1]     # orange (qualifier)
    img[40:56, 55:80] = [0.1, 0.2, 0.85]
    img[30:32, :] = 0.05                   # dark line
    img[28:36, 40:48] = 0.98               # bright spot
    return np.clip(img + rng.normal(0, 0.02, img.shape),
                   0, 1).astype(np.float32)


def _passes(img):
    h, w = img.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    alpha = np.zeros((h, w), np.float32)
    alpha[12:52, 24:64] = 1.0
    spec = np.zeros((h, w), np.float32)
    spec[28:36, 40:48] = 1.0
    return {
        "alpha": alpha,
        "depth": (0.2 + 0.7 * xx / w).astype(np.float32),
        "specular": spec,
        "normal": np.dstack([np.full((h, w), 0.6, np.float32),
                             np.full((h, w), 0.4, np.float32),
                             np.full((h, w), 0.9, np.float32)]),
        "ao": np.clip(1 - alpha * 0.4 - 0.2 * yy / h,
                      0, 1).astype(np.float32),
        "roughness": np.full((h, w), 0.7, np.float32),
        "metallic": alpha * 0.8,
        "basecolor": np.clip(img[..., ::-1] * 0.8 + 0.1,
                             0, 1).astype(np.float32),
    }


def test_registry_compound_typed_grouped():
    reg = effects.registry()
    assert len(reg) == 62
    assert {e["category"] for e in reg} == set(effects.CATEGORIES)
    assert {e["stage"] for e in reg} <= set(effects.STAGES)
    assert all(e["stage"] in effects.STAGES for e in reg)
    for entry in reg:
        assert len(entry["params"]) >= 2, entry["id"]
        for name, spec in entry["params"].items():
            assert spec["type"] in ("float", "int", "color",
                                    "points", "enum", "bool",
                                    "text"), (entry["id"], name)
            assert "default" in spec and "neutral" in spec
            assert spec["group"]
            if spec["type"] in ("float", "int"):
                assert spec["min"] < spec["max"]
                assert spec["step"] > 0
                assert spec["min"] <= spec["default"] <= spec["max"]
                assert spec["min"] <= spec["neutral"] <= spec["max"]
            if spec["type"] == "enum":
                assert spec["default"] in spec["options"]
    types = {spec["type"] for e in reg
             for spec in e["params"].values()}
    assert types == {"float", "int", "color", "points", "enum",
                     "bool", "text"}


def test_legacy_ids_all_resolve():
    for name in pass_tools.OPS:
        assert effects.resolve_effect_id(f"pass.{name}"), name
    for name in character_stage.STAGE_OPTION_DEFAULTS:
        assert effects.resolve_effect_id(f"stage.{name}"), name
    for field in dataclasses.fields(relight.RelightSettings):
        if field.name in ("lights", "overlays", "animation",
                          "adjustments"):
            continue
        assert effects.resolve_effect_id(
            f"relight.{field.name}"), field.name
    # Missing-in-v1 fields are registered now.
    for legacy in ("relight.cel_steps", "relight.specular_strength",
                   "relight.shadow_strength", "relight.contrast",
                   "relight.glow_strength", "relight.gobo_pattern",
                   "relight.gobo_strength", "relight.god_rays_strength",
                   "relight.shadow_tint", "relight.composite_alpha",
                   "relight.style"):
        assert effects.resolve_effect_id(legacy), legacy


def test_alias_migration_values():
    layer = effects.validate_stack([
        {"effect_id": "relight.fill_intensity",
         "params": {"value": 1.4}}])[0]
    assert layer["effect_id"] == "relight.fill_light"
    assert layer["params"]["intensity"] == 1.4
    # Other params neutral, not descriptor defaults.
    assert layer["params"]["color"] == "#a8c8ff"
    layer = effects.validate_stack([
        {"effect_id": "relight.key_wrap",
         "params": {"value": 0.9}}])[0]
    assert layer["effect_id"] == "relight.key_light"
    assert layer["params"]["wrap"] == 0.9
    assert layer["params"]["intensity"] == 2.2  # neutral
    layer = effects.validate_stack([
        {"effect_id": "stage.feather", "params": {"value": 4}}])[0]
    assert layer["effect_id"] == "stage.matte"
    assert layer["params"]["feather"] == 4
    layer = effects.validate_stack([
        {"effect_id": "pass.blur", "params": {"kernel": 9}}])[0]
    assert layer["effect_id"] == "fx.blur"
    assert layer["params"]["radius"] == 9
    assert layer["params"]["amount"] == 1.0
    layer = effects.validate_stack([
        {"effect_id": "relight.saturation",
         "params": {"value": 1.5}, "mix": 0.5}])[0]
    assert layer["effect_id"] == "colour.balance"
    assert layer["opacity"] == 0.5 and layer["mix"] == 0.5
    assert layer["params"]["temperature"] == 0.0  # neutral fill


def test_no_noop_entries_and_neutral_identity():
    img = _img()
    passes = _passes(img)
    excluded = []
    for entry in effects.registry():
        if not entry["previewable"]:
            excluded.append(entry["id"])
            assert entry["preview_note"]
            with pytest.raises(ValueError):
                effects.apply_stack(
                    img, [{"effect_id": entry["id"],
                           "params": effects.default_params(
                               entry["id"])}], passes=dict(passes))
            continue
        out, notes = effects.apply_stack(
            img, [{"effect_id": entry["id"],
                   "params": effects.default_params(entry["id"])}],
            passes=dict(passes))
        if entry["id"] == "colour.lut":
            # The one honest exception (bundle 14): a LUT layer
            # with no .cube table yet renders identity, but
            # never silently -- the note names the import step,
            # and with a table it grades (bundle-14 tests).
            assert np.array_equal(out, img)
            assert any("no .cube table" in n for n in notes)
        else:
            assert np.abs(out - img).max() > 1e-3, (
                f"{entry['id']} is a no-op at its defaults")
        if entry["neutral_identity"]:
            out, _ = effects.apply_stack(
                img, [{"effect_id": entry["id"],
                       "params": effects.neutral_params(
                           entry["id"])}], passes=dict(passes))
            assert np.array_equal(out, img), (
                f"{entry['id']} neutral params are not identity")
    assert excluded == ["pass.matte_from_luma", "pass.geometry"]


def test_compound_params_change_output():
    img = _img()
    passes = _passes(img)

    def render(eid, **params):
        base = effects.neutral_params(eid)
        base.update(params)
        out, _ = effects.apply_stack(
            img, [{"effect_id": eid, "params": base}],
            passes=dict(passes))
        return out

    bloom = render("fx.bloom", strength=0.8)
    for variant in ({"strength": 0.8, "threshold": 0.2},
                    {"strength": 0.8, "radius": 3},
                    {"strength": 0.8, "knee": 0.9},
                    {"strength": 0.8, "tint": "#ff0000"},
                    {"strength": 0.8, "anamorphic": 1.0},
                    {"strength": 0.8, "spec_mix": 0.0}):
        assert not np.allclose(render("fx.bloom", **variant), bloom)
    vig = render("fx.vignette", strength=0.7)
    for variant in ({"strength": 0.7, "feather": 0.05},
                    {"strength": 0.7, "roundness": 0.0},
                    {"strength": 0.7, "centre_x": 0.1},
                    {"strength": 0.7, "colour": "#220044"},
                    {"strength": 0.7, "size": 0.3}):
        assert not np.allclose(render("fx.vignette", **variant), vig)
    grain_mono = render("fx.grain", amount=0.6)
    assert not np.allclose(
        render("fx.grain", amount=0.6, mono=False), grain_mono)
    assert not np.allclose(
        render("fx.grain", amount=0.6, size=4.0), grain_mono)
    ca = render("fx.chromatic_aberration", amount=0.8)
    assert not np.allclose(
        render("fx.chromatic_aberration", amount=0.8,
               mode="linear", angle=90), ca)
    split = render("colour.split_toning", shadow_strength=0.8)
    assert not np.allclose(
        render("colour.split_toning", shadow_strength=0.8,
               shadow_color="#ff0000"), split)
    qual = render("colour.qualifier", saturation=2.0)
    assert not np.allclose(
        render("colour.qualifier", saturation=2.0,
               show_mask=True), qual)
    assert not np.allclose(
        render("colour.qualifier", saturation=2.0,
               sat_min=0.9), qual)
    curves = render("colour.curves",
                    master=[[0, 0.2], [1, 0.8]])
    assert not np.allclose(img, curves)
    for method in ("median", "bilateral", "despeckle", "nlm"):
        out = render("clean.denoise", method=method, strength=1.0)
        assert not np.allclose(img, out), method
    clahe = render("pass.contrast_stretch", amount=1.0)
    assert not np.allclose(
        render("pass.contrast_stretch", amount=1.0,
               clip_limit=8.0, tiles_x=2, tiles_y=2), clahe)
    # Pass-tool engine carries the same params.
    out = pass_tools.apply_op(
        img, "clahe", {"clip_limit": 4.0, "tiles_x": 4,
                       "tiles_y": 4})
    assert out.shape == img.shape[:2]
    with pytest.raises(ValueError):
        pass_tools.apply_op(img, "clahe", {"clip_limit": 99})


def test_blend_opacity_duplicates_bypass_target():
    img = _img()
    passes = _passes(img)
    one = [{"effect_id": "colour.exposure",
            "params": {"exposure": 1.4}}]
    out_one, _ = effects.apply_stack(img, one, passes=dict(passes))
    out_two, _ = effects.apply_stack(
        img, one + [dict(one[0], uid="second")],
        passes=dict(passes))
    assert out_two.mean() > out_one.mean() > img.mean()
    half, _ = effects.apply_stack(
        img, [dict(one[0], opacity=0.5)], passes=dict(passes))
    assert img.mean() < half.mean() < out_one.mean()
    bypassed, _ = effects.apply_stack(
        img, [dict(one[0], enabled=False)], passes=dict(passes))
    assert np.array_equal(bypassed, img)
    for mode in effects.BLEND_MODES:
        out, _ = effects.apply_stack(
            img, [{"effect_id": "colour.look",
                   "params": {"sepia": 0.8}, "blend": mode,
                   "opacity": 0.7}], passes=dict(passes))
        assert out.shape == img.shape, mode
    multiply, _ = effects.apply_stack(
        img, [{"effect_id": "pass.invert",
               "params": {"amount": 1.0}, "blend": "multiply"}],
        passes=dict(passes))
    normal, _ = effects.apply_stack(
        img, [{"effect_id": "pass.invert",
               "params": {"amount": 1.0}}], passes=dict(passes))
    assert not np.allclose(multiply, normal)
    subject, _ = effects.apply_stack(
        img, [dict(one[0], target="subject")], passes=dict(passes))
    # Outside the alpha subject the frame is untouched.
    assert np.allclose(subject[0, 0], img[0, 0])
    assert not np.allclose(subject[30, 40], img[30, 40])
    background, _ = effects.apply_stack(
        img, [dict(one[0], target="background")],
        passes=dict(passes))
    assert np.allclose(background[30, 40], img[30, 40])
    assert not np.allclose(background[0, 0], img[0, 0])


def test_validation():
    # Clamp numeric params and opacity.
    layer = effects.validate_stack([
        {"effect_id": "fx.bloom", "params": {"strength": 99},
         "opacity": 2}])[0]
    assert layer["params"]["strength"] == 2.0
    assert layer["opacity"] == 1.0
    with pytest.raises(ValueError):
        effects.validate_stack([
            {"effect_id": "fx.bloom", "params": {"strength": "x"}}])
    with pytest.raises(ValueError):
        effects.validate_stack([
            {"effect_id": "fx.bloom", "params": {"nope": 1}}])
    with pytest.raises(ValueError):
        effects.validate_stack([
            {"effect_id": "colour.channels",
             "params": {"mode": "bogus"}}])
    with pytest.raises(ValueError):
        effects.validate_stack([
            {"effect_id": "fx.bloom", "params": {"tint": "red"}}])
    with pytest.raises(ValueError):
        effects.validate_stack([
            {"effect_id": "colour.curves",
             "params": {"master": [[0, "x"]]}}])
    with pytest.raises(ValueError):
        effects.validate_stack([
            {"uid": "a", "effect_id": "fx.bloom"},
            {"uid": "a", "effect_id": "fx.grain"}])
    with pytest.raises(ValueError):
        effects.validate_stack([
            {"effect_id": "fx.bloom", "blend": "vivid"}])
    with pytest.raises(ValueError):
        effects.validate_stack([
            {"effect_id": "fx.bloom", "target": "plate"}])
    with pytest.raises(ValueError):
        effects.validate_stack([
            {"effect_id": "fx.bloom", "opacity": 0.5, "mix": 0.2}])
    with pytest.raises(ValueError):
        effects.validate_stack(
            [{"effect_id": "pass.flip_horizontal"}],
            refuse_geometry=True)
    # Geometry compiles but is refused in preview.
    compiled = effects.compile_stack(
        [{"effect_id": "pass.flip_horizontal"}])
    assert compiled["pass_chain"][0]["op"] == "flip_horizontal"
    with pytest.raises(ValueError):
        effects.apply_stack(
            _img(), [{"effect_id": "pass.flip_horizontal"}])
    # Locked layers refuse to move.
    stack = [{"uid": "a", "effect_id": "fx.bloom", "locked": True},
             {"uid": "b", "effect_id": "fx.grain"}]
    with pytest.raises(ValueError):
        effects.stack_move(stack, "a", 1)
    with pytest.raises(ValueError):
        effects.stack_move(stack, "b", -1)


def test_compile_preserves_everything():
    stack = [
        {"uid": "a", "effect_id": "colour.balance",
         "params": {"saturation": 1.5}, "opacity": 0.8,
         "blend": "screen"},
        {"uid": "b", "effect_id": "colour.balance",
         "params": {"saturation": 0.5}},
        {"uid": "c", "effect_id": "fx.bloom",
         "params": {"strength": 0.9, "tint": "#ff0000"}},
        {"uid": "d", "effect_id": "clean.deband",
         "params": {"strength": 0.4}},
        {"uid": "e", "effect_id": "relight.fill_intensity",
         "params": {"value": 1.4}},
        {"uid": "f", "effect_id": "stage.feather",
         "params": {"value": 4}},
        {"uid": "g", "effect_id": "pass.levels",
         "params": {"black": 0.1, "white": 0.9}},
    ]
    compiled = effects.compile_stack(stack)
    assert compiled["schema"] == 2
    assert len(compiled["layers"]) == 7
    assert len(compiled["colour"]) == 2  # duplicates preserved
    assert compiled["colour"][0]["opacity"] == 0.8
    assert compiled["colour"][0]["blend"] == "screen"
    assert len(compiled["fx"]) == 1 and len(compiled["clean"]) == 1
    assert compiled["pass_chain"][0]["op"] == "levels"
    # Flat dicts: last duplicate wins, noted; lights nested.
    assert compiled["relight"]["saturation"] == 0.5
    assert compiled["relight"]["glow_strength"] == 0.9
    assert compiled["relight"]["fill"] == {"intensity": 1.4}
    assert compiled["stage_options"] == {"feather": 4.0}
    assert any("saturation" in n for n in compiled["notes"])
    assert any("tint" in n for n in compiled["notes"])
    # Nested lights are consumable by the relight engine.
    settings = relight.RelightSettings.from_dict(
        compiled["relight"])
    assert settings.light("fill").intensity == 1.4
    assert settings.saturation == 0.5


def test_persistence_job_and_presets(tmp_path):
    stack = [{"effect_id": "relight.saturation",
              "params": {"value": 1.5}, "mix": 0.5},
             {"effect_id": "fx.bloom", "params": {"strength": 0.9},
              "blend": "screen", "name": "Glow"}]
    saved = effects.save_stack_to_job(str(tmp_path), stack,
                                      name="Mine")
    assert saved["stack"][0]["effect_id"] == "colour.balance"
    loaded = effects.load_stack_from_job(str(tmp_path))
    assert loaded["name"] == "Mine"
    assert loaded["stack"][1]["blend"] == "screen"
    assert loaded["stack"][0]["opacity"] == 0.5
    with pytest.raises(ValueError):
        effects.load_stack_from_job(str(tmp_path / "nope"))
    effects.save_stack_preset(str(tmp_path), "Temp", stack)
    assert "Temp" in effects.load_stack_presets(str(tmp_path))
    effects.delete_stack_preset(str(tmp_path), "Temp")
    assert "Temp" not in effects.load_stack_presets(str(tmp_path))
    with pytest.raises(ValueError):
        effects.delete_stack_preset(str(tmp_path), "Clean Anime")
    with pytest.raises(ValueError):
        effects.delete_stack_preset(str(tmp_path), "Temp")


def test_effects_api_v2(tmp_path):
    from amvfx import desktop_api, io_utils
    code, body = desktop_api.handle("GET", "/api/effects")
    assert code == 200
    assert body["schema"] == 2
    assert len(body["effects"]) == 62
    assert body["stages"] == effects.STAGES
    assert len(body["blend_modes"]) == 15
    assert body["aliases"]["relight.fill_intensity"] == \
        "relight.fill_light"
    img = tmp_path / "frame.png"
    io_utils.save_png(str(img), _img())
    paths = set()
    for _ in range(2):
        code, body = desktop_api.handle(
            "POST", "/api/effects/apply", {
                "image": str(img),
                "stack": [{"effect_id": "colour.lift_gamma_gain",
                           "params": {"gain_r": 1.3}}]})
        assert code == 200, body
        assert body["before_scopes"]["bins"] == 64
        assert body["scopes"]["bins"] == 64
        assert body["before_path"] != body["path"]
        paths.add(body["path"])
    assert len(paths) == 2  # unique preview paths
    # Job stack save/load through the API.
    code, body = desktop_api.handle(
        "POST", "/api/effects/stack", {
            "job_dir": str(tmp_path),
            "stack": [{"effect_id": "fx.grain",
                       "params": {"amount": 0.4}}]})
    assert code == 200, body
    code, body = desktop_api.handle(
        "POST", "/api/effects/stack", {
            "action": "load", "job_dir": str(tmp_path)})
    assert code == 200, body
    assert body["stack"][0]["effect_id"] == "fx.grain"
