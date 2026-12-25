"""v0.313.0: MBL Input/Output colour blocks.

The chain grades in sRGB-encoded values; fixed Input/Output
blocks declare the frame-value transfer (sRGB / Linear /
Rec.709). Default sRGB->sRGB is byte-identical to the old
behaviour; non-default declarations really transform, persist
through stack documents/presets/projects/drafts, and a
conversion-only chain (no layers) can render and bake.
"""
import json
import os

import numpy as np
import pytest

from amvfx import effects


def _img():
    rng = np.random.default_rng(7)
    return rng.random((8, 10, 3), dtype=np.float32)


def test_default_is_identity_and_silent():
    img = _img()
    out, notes = effects.apply_stack(img, [])
    assert np.array_equal(out, img)
    assert notes == []
    out2, _ = effects.apply_stack(
        img, [], colour_mgmt={"input": "srgb", "output": "srgb"})
    assert np.array_equal(out2, img)


def test_linear_input_brightens_and_output_inverts():
    img = np.full((4, 4, 3), 0.25, np.float32)
    out, notes = effects.apply_stack(
        img, [], colour_mgmt={"input": "linear",
                              "output": "srgb"})
    # linear 0.25 -> sRGB ~0.537
    assert out[0, 0, 0] == pytest.approx(0.537, abs=0.01)
    assert any("colour management" in n for n in notes)
    # linear in + linear out, empty chain: round-trip identity
    back, _ = effects.apply_stack(
        img, [], colour_mgmt={"input": "linear",
                              "output": "linear"})
    assert np.allclose(back, img, atol=1e-5)
    # sRGB in, linear out darkens midtones
    lin, _ = effects.apply_stack(
        np.full((4, 4, 3), 0.5, np.float32), [],
        colour_mgmt={"input": "srgb", "output": "linear"})
    assert lin[0, 0, 0] == pytest.approx(0.214, abs=0.01)


def test_rec709_transfer_differs_from_srgb():
    img = np.full((4, 4, 3), 0.5, np.float32)
    out, _ = effects.apply_stack(
        img, [], colour_mgmt={"input": "rec709",
                              "output": "srgb"})
    # Rec.709 decode(0.5)=~0.259 linear -> sRGB ~0.545
    assert out[0, 0, 0] == pytest.approx(0.545, abs=0.01)
    back, _ = effects.apply_stack(
        img, [], colour_mgmt={"input": "rec709",
                              "output": "rec709"})
    assert np.allclose(back, img, atol=1e-5)


def test_grade_happens_between_blocks():
    # Exposure in sRGB working space, then linear output:
    # not the same as exposing the linear values directly.
    img = np.full((4, 4, 3), 0.25, np.float32)
    stack = [{"effect_id": "colour.exposure",
              "params": {"exposure": 1.2}}]
    out, _ = effects.apply_stack(
        img, stack, colour_mgmt={"input": "linear",
                                 "output": "linear"})
    plain, _ = effects.apply_stack(img, stack)
    assert not np.allclose(out, plain, atol=1e-3)


def test_validate_refuses_typos():
    for bad in ({"input": "aces"}, {"output": "srgb2"},
                {"in": "srgb"}, "linear", 3,
                {"input": None}):
        with pytest.raises(ValueError):
            effects.validate_colour_mgmt(bad)
    assert effects.validate_colour_mgmt(None) == {
        "input": "srgb", "output": "srgb"}
    assert effects.validate_colour_mgmt(
        {"input": "Linear"})["input"] == "linear"


def test_stack_document_and_job_round_trip(tmp_path):
    mgmt = {"input": "rec709", "output": "linear"}
    doc = effects.stack_document([], colour_mgmt=mgmt)
    assert doc["colour_mgmt"] == mgmt
    assert effects.stack_colour_mgmt(doc) == mgmt
    # apply_stack reads the document declaration itself
    img = np.full((2, 2, 3), 0.5, np.float32)
    via_doc, _ = effects.apply_stack(img, doc)
    via_arg, _ = effects.apply_stack(img, [], colour_mgmt=mgmt)
    assert np.array_equal(via_doc, via_arg)
    saved = effects.save_stack_to_job(str(tmp_path), [],
                                      colour_mgmt=mgmt)
    assert saved["colour_mgmt"] == mgmt
    loaded = effects.load_stack_from_job(str(tmp_path))
    assert loaded["colour_mgmt"] == mgmt
    on_disk = json.load(open(os.path.join(
        str(tmp_path), "effects_stack.json")))
    assert on_disk["colour_mgmt"] == mgmt
    # legacy document without the key loads as sRGB identity
    legacy = {"kind": "amvfx-effects-stack", "schema": 2,
              "name": None, "layers": []}
    with open(os.path.join(str(tmp_path),
                           "effects_stack.json"), "w") as fh:
        json.dump(legacy, fh)
    assert effects.load_stack_from_job(
        str(tmp_path))["colour_mgmt"] == {
            "input": "srgb", "output": "srgb"}


def test_preset_round_trip_and_legacy_shape(tmp_path):
    mgmt = {"input": "linear", "output": "srgb"}
    effects.save_stack_preset(str(tmp_path), "Lin", [],
                              colour_mgmt=mgmt)
    assert effects.load_stack_preset_colour_mgmt(
        str(tmp_path)) == {"Lin": mgmt}
    assert effects.load_stack_presets(str(tmp_path))["Lin"] == []
    # default mgmt keeps the legacy bare-list preset shape
    effects.save_stack_preset(str(tmp_path), "Plain", [])
    raw = json.load(open(os.path.join(
        str(tmp_path), "effect_stacks.json")))
    assert raw["presets"]["Plain"] == []
    assert raw["presets"]["Lin"]["colour_mgmt"] == mgmt


def test_conversion_only_lut_bake():
    result = effects.stack_to_cube(
        [], size=9, colour_mgmt={"input": "linear",
                                 "output": "srgb"})
    assert result["colour_mgmt"] == {"input": "linear",
                                     "output": "srgb"}
    assert "LUT_3D_SIZE 9" in result["cube"]
    with pytest.raises(ValueError):
        effects.stack_to_cube([], size=9)


def test_project_and_draft_carry_colour_mgmt():
    from amvfx import project, settings
    cleaned = project.validate_project({
        "kind": "amvfx-project", "schema": 1, "name": "T",
        "workspace": {"color": {
            "stack": [],
            "colour_mgmt": {"input": "linear",
                            "output": "rec709"}}}})
    assert cleaned["project"]["workspace"]["color"][
        "colour_mgmt"] == {"input": "linear",
                           "output": "rec709"}
    with pytest.raises(ValueError):
        project.validate_project({
            "kind": "amvfx-project", "schema": 1, "name": "T",
            "workspace": {"color": {
                "stack": [],
                "colour_mgmt": {"input": "aces"}}}})
    warnings = []
    draft = settings._validate_cc_draft(
        {"stack": [{"effect_id": "colour.exposure"}],
         "colour_mgmt": {"input": "linear", "output": "srgb"}},
        warnings.append)
    assert draft["colour_mgmt"] == {"input": "linear",
                                    "output": "srgb"}
    draft = settings._validate_cc_draft(
        {"stack": [{"effect_id": "colour.exposure"}],
         "colour_mgmt": {"input": "aces"}}, warnings.append)
    assert draft["colour_mgmt"] == {"input": "srgb",
                                    "output": "srgb"}
    assert warnings


