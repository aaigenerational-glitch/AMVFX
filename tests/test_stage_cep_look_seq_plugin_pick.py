"""v0.53.0: AE CEP Character Stage surface, look grading for frame
sequences, and plugin presets applying the effect that fits (not a
suite's first reported effect)."""
import json
import os

import numpy as np
import pytest

from amvfx import ae_plugins, cli, io_utils, looks

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(*parts):
    with open(os.path.join(ROOT, *parts)) as f:
        return f.read()


# --- plugin effect picking -------------------------------------------

def _det(effects):
    return ae_plugins.detect(effects)


def test_trapcode_alone_does_not_unlock_looks_handoff():
    det = _det([{"displayName": "Trapcode Particular",
                 "matchName": "tc Particular", "category": "Red Giant"}])
    avail = ae_plugins.preset_availability(det)
    assert det["red-giant"]["detected"] is True
    assert avail["looks-handoff"]["available"] is False
    assert avail["looks-handoff"]["apply"] is None
    assert "no effect that fits" in avail["looks-handoff"]["needs_message"]
    with pytest.raises(ValueError, match="Magic Bullet Looks"):
        ae_plugins.effect_stack("looks-handoff", det)


def test_best_effect_picked_out_of_suite():
    det = _det([
        {"displayName": "Trapcode Particular", "matchName": "tc Particular"},
        {"displayName": "Magic Bullet Looks", "matchName": "RGMB Looks"},
        {"displayName": "S_Glow", "matchName": "Sapphire S_Glow"},
        {"displayName": "S_LensFlare", "matchName": "Sapphire S_LensFlare"},
    ])
    avail = ae_plugins.preset_availability(det)
    assert avail["looks-handoff"]["apply"]["match_name"] == "RGMB Looks"
    assert avail["dark-glow"]["apply"]["match_name"] == "Sapphire S_Glow"
    assert avail["light-flare"]["apply"]["match_name"] == \
        "Sapphire S_LensFlare"
    plan = ae_plugins.effect_stack("light-flare", det)
    assert plan["match_name"] == "Sapphire S_LensFlare"


def test_cep_apply_uses_engine_chosen_effect():
    main = _read("AE", "cep-extension", "client", "main.js")
    assert "pr.apply.match_name" in main
    assert "via.effects[0]" not in main


# --- look sequence grading -------------------------------------------

def test_look_grades_frame_folder(tmp_path, capsys):
    src = tmp_path / "frames"
    src.mkdir()
    for i in (1, 2, 10):  # natural order, not lexicographic
        io_utils.save_png(str(src / f"f{i}.png"),
                          np.full((8, 8, 3), 0.5, np.float32))
    out = tmp_path / "graded"
    assert cli.look_main([str(src), "-o", str(out),
                          "--look", "Anime Pop"]) == 0
    assert sorted(os.listdir(out)) == ["frame_0001.png", "frame_0002.png",
                                       "frame_0003.png"]
    report = json.loads(capsys.readouterr().out)
    assert report["frames"] == 3


def test_look_sequence_rejects_image_out_and_empty_folder(tmp_path):
    src = tmp_path / "frames"
    src.mkdir()
    io_utils.save_png(str(src / "f1.png"),
                      np.full((4, 4, 3), 0.5, np.float32))
    with pytest.raises(SystemExit):
        cli.look_main([str(src), "-o", str(tmp_path / "x.png"),
                       "--look", "Neutral"])
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(SystemExit):
        cli.look_main([str(empty), "-o", str(tmp_path / "y"),
                       "--look", "Neutral"])


def test_cube_note_names_rays(tmp_path, capsys):
    cube = tmp_path / "god.cube"
    assert cli.look_main(["--look", "God Rays",
                          "--export-cube", str(cube)]) == 0
    report = json.loads(capsys.readouterr().out)
    assert "glow/vignette/rays" in report["cube_note"]


# --- CEP Character Stage surface -------------------------------------

def test_cep_character_stage_surface():
    html = _read("AE", "cep-extension", "client", "index.html")
    for el in ("stageChar", "stagePlate", "stageScale", "stageCenter",
               "stageBottom", "stageLook", "stageRun", "stagePreview"):
        assert f'id="{el}"' in html
    assert "Character Stage" in html and "WIP" in html
    # Finishing-look options stay in sync with the engine built-ins.
    for name in looks.look_names():
        assert f"<option>{name}</option>" in html
    main = _read("AE", "cep-extension", "client", "main.js")
    assert '"-m", "amvfx", "stage"' in main
    assert "amvfxImportStagedJson" in main
    host = _read("AE", "cep-extension", "host", "AMVFX_Host.jsx")
    assert "function amvfxImportStagedJson" in host
    assert "AMVFX Staged Character" in host
