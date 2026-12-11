"""v0.54.0: film-grain look field + Vintage Grain built-in (seeded,
per-frame in sequences, stripped from .cube), and multi-effect
plugin preset stacks (primary + detected companions, no duplicates)
applied by the CEP panel in one undo group."""
import json
import pathlib

import numpy as np
import pytest

from amvfx import ae_plugins, cli, looks

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _img(v=0.5):
    return np.full((40, 40, 3), v, dtype=np.float32)


def test_grain_deterministic_per_seed_and_varies_by_frame():
    look = looks.Look("G", grain=0.8)
    a = looks.apply_look(_img(), look, seed=3)
    b = looks.apply_look(_img(), look, seed=3)
    c = looks.apply_look(_img(), look, seed=4)
    assert np.array_equal(a, b)
    assert not np.array_equal(a, c)
    assert a.std() > 0.02  # grain actually present on flat grey
    # mono grain: channels move together
    assert np.allclose(a[..., 0], a[..., 1])


def test_grain_weakest_at_clipped_black_white():
    look = looks.Look("G", grain=1.0)
    mid = looks.apply_look(_img(0.5), look).std()
    black = looks.apply_look(_img(0.0), look).std()
    assert black < mid


def test_grain_validation_and_bad_seed():
    assert looks.Look("G", grain=5).validated().grain == 1.0
    with pytest.raises(ValueError):
        looks.Look.from_dict({"name": "G", "grain": "lots"})
    with pytest.raises(ValueError):
        looks.apply_look(_img(), looks.Look("G", grain=0.5), seed=-1)
    with pytest.raises(ValueError):
        looks.apply_look(_img(), looks.Look("G", grain=0.5), seed=True)


def test_vintage_grain_builtin_and_lut_strips_grain(tmp_path):
    look = looks.builtin_look("Vintage Grain")
    assert look.grain > 0 and looks.has_spatial(look)
    lut = looks.make_lut(look, 9)
    plain = looks.make_lut(
        looks.Look(**{**look.to_dict(), "grain": 0.0,
                      "vignette": 0.0}), 9)
    assert np.allclose(lut, plain)


def test_sequence_grading_grain_changes_per_frame(tmp_path, capsys):
    from amvfx import io_utils
    src = tmp_path / "frames"
    src.mkdir()
    for i in range(2):
        io_utils.save_png(str(src / f"f{i}.png"), _img())
    out = tmp_path / "graded"
    assert cli.look_main([str(src), "-o", str(out),
                          "--look", "Vintage Grain"]) == 0
    f1 = io_utils.load_image(str(out / "frame_0001.png"))
    f2 = io_utils.load_image(str(out / "frame_0002.png"))
    assert not np.array_equal(f1, f2)  # grain dances, never frozen


def test_cube_note_names_grain(tmp_path, capsys):
    cube = tmp_path / "v.cube"
    assert cli.look_main(["--look", "Vintage Grain",
                          "--export-cube", str(cube)]) == 0
    report = json.loads(capsys.readouterr().out)
    assert "grain" in report["cube_note"]


def _det(*pairs):
    return ae_plugins.detect(
        [{"displayName": d, "matchName": m} for d, m in pairs])


def test_stack_primary_plus_companion():
    det = _det(("Saber", "VC Saber"), ("Deep Glow", "AE Deep Glow"))
    plan = ae_plugins.effect_stack("character-aura", det)
    assert [s["match_name"] for s in plan["steps"]] == [
        "VC Saber", "AE Deep Glow"]
    assert plan["steps"][1]["optional"] is True
    avail = ae_plugins.preset_availability(det)["character-aura"]
    assert avail["steps"] == plan["steps"]
    assert avail["apply"]["match_name"] == "VC Saber"  # back-compat


def test_stack_never_duplicates_the_primary_effect():
    det = _det(("Deep Glow", "AE Deep Glow"))
    steps = ae_plugins.effect_stack("character-aura", det)["steps"]
    assert len(steps) == 1


def test_stack_companion_only_when_detected_and_fitting():
    det = _det(("Optical Flares", "VC Optical Flares"))
    assert len(ae_plugins.effect_stack(
        "light-flare", det)["steps"]) == 1
    det = _det(("Optical Flares", "VC Optical Flares"),
               ("S_Glow", "Sapphire S_Glow"))
    steps = ae_plugins.effect_stack("light-flare", det)["steps"]
    assert [s["role"] for s in steps] == ["primary", "glow finish"]
    # Sapphire detected via an unfit effect adds no companion.
    det = _det(("Optical Flares", "VC Optical Flares"),
               ("S_Blur", "Sapphire S_Blur"))
    assert len(ae_plugins.effect_stack(
        "light-flare", det)["steps"]) == 1


def test_cep_applies_whole_stack_and_look_list_current():
    client = (ROOT / "AE/cep-extension/client/main.js").read_text()
    host = (ROOT / "AE/cep-extension/host/AMVFX_Host.jsx").read_text()
    assert "pr.steps" in client and "arg.steps" in host
    assert "Nothing was applied" in host  # verify-all before adding
    html = (ROOT / "AE/cep-extension/client/index.html").read_text()
    for name in looks.look_names():
        assert f"<option>{name}</option>" in html, name
    app = (ROOT / "desktop/renderer/app.js").read_text()
    assert '["grain", 0, 1, 0]' in app
