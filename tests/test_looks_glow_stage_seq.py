"""v0.51.0: glow/vignette looks, sequence staging, custom-look CLI."""
import json

import numpy as np
import pytest

from amvfx import cli, io_utils, looks, settings


def test_glow_blooms_around_bright_areas_only():
    img = np.zeros((120, 160, 3), np.float32)
    img[50:70, 70:90] = 1.0
    out = looks.apply_look(img, looks.builtin_look("Dream Glow"))
    assert out[45, 80, 0] > out[0, 0, 0] + 0.05  # halo near the bright box
    assert out[60, 80, 0] >= 0.99                 # centre stays bright
    plain = looks.apply_look(img, looks.Look("x", glow=0.0))
    assert plain[45, 80, 0] == pytest.approx(0.0, abs=1e-6)


def test_vignette_darkens_corners_not_centre():
    img = np.full((60, 80, 3), 0.8, np.float32)
    out = looks.apply_look(img, looks.Look("x", vignette=1.0))
    assert out[30, 40, 0] == pytest.approx(0.8, abs=0.02)
    assert out[0, 0, 0] < 0.45


def test_glow_vignette_validated_and_round_trip():
    look = looks.Look.from_dict({"name": "Mine", "glow": 5,
                                 "vignette": -1})
    assert (look.glow, look.vignette) == (1.0, 0.0)
    assert looks.Look.from_dict(look.to_dict()).glow == 1.0
    with pytest.raises(ValueError):
        looks.Look.from_dict({"glow": "lots"})


def test_lut_export_strips_spatial_effects():
    lut = looks.make_lut(looks.builtin_look("Dream Glow"), 9)
    colour_only = looks.Look("x", lift=0.03, gamma=0.96, gain=1.02,
                             contrast=0.98, saturation=1.15,
                             temperature=0.1)
    assert np.allclose(lut, looks.make_lut(colour_only, 9))
    assert looks.has_spatial(looks.builtin_look("Dream Glow"))
    assert not looks.has_spatial(looks.builtin_look("Anime Pop"))


def _write_rgba(path, rgb, alpha):
    import cv2
    bgra = np.dstack([rgb[:, :, ::-1], alpha])
    assert cv2.imwrite(str(path), (bgra * 255).astype(np.uint8))


def test_stage_sequence_folder_of_frames(tmp_path, capsys):
    char_dir = tmp_path / "char"
    char_dir.mkdir()
    for i in range(3):
        alpha = np.zeros((40, 60), np.float32)
        alpha[10:35, 20 + i * 5:30 + i * 5] = 1.0
        _write_rgba(char_dir / f"frame_{i + 1}.png",
                    np.full((40, 60, 3), 0.5, np.float32), alpha)
    plate = np.full((40, 60, 3), (0.2, 0.3, 0.6), np.float32)
    io_utils.save_png(str(tmp_path / "plate.png"), plate)
    out_dir = tmp_path / "staged"
    rc = cli.main(["stage", str(char_dir), str(tmp_path / "plate.png"),
                   "-o", str(out_dir), "--look", "Dream Glow"])
    assert rc == 0
    report = json.loads(capsys.readouterr().out)
    assert report["frames"] == 3
    frames = sorted(p.name for p in out_dir.iterdir())
    assert frames == ["frame_0001.png", "frame_0002.png",
                      "frame_0003.png"]
    assert io_utils.load_image(str(out_dir / frames[0])).shape == (40, 60, 3)


def test_stage_sequence_short_plate_folder_fails_loudly(tmp_path):
    char_dir, plate_dir = tmp_path / "char", tmp_path / "plate"
    char_dir.mkdir(); plate_dir.mkdir()
    for i in range(3):
        _write_rgba(char_dir / f"f{i}.png",
                    np.full((20, 20, 3), 0.5, np.float32),
                    np.ones((20, 20), np.float32))
    io_utils.save_png(str(plate_dir / "p0.png"),
                      np.full((20, 20, 3), 0.3, np.float32))
    with pytest.raises(SystemExit):
        cli.main(["stage", str(char_dir), str(plate_dir),
                  "-o", str(tmp_path / "out")])


def test_look_cli_applies_custom_look_and_lists_it(tmp_path, capsys,
                                                    monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    settings.save_custom_look({"name": "My Glow", "glow": 0.8,
                               "saturation": 1.2})
    img = np.zeros((40, 40, 3), np.float32)
    img[15:25, 15:25] = 1.0
    io_utils.save_png(str(tmp_path / "in.png"), img)
    rc = cli.main(["look", str(tmp_path / "in.png"), "-o",
                   str(tmp_path / "out.png"), "--look", "my glow",
                   "--export-cube", str(tmp_path / "my.cube")])
    assert rc == 0
    report = json.loads(capsys.readouterr().out)
    assert "glow/vignette" in report["cube_note"]
    assert io_utils.load_image(str(tmp_path / "out.png"))[12, 20, 0] > 0.02
    rc = cli.main(["look", "--list"])
    entries = json.loads(capsys.readouterr().out)
    mine = [e for e in entries if e["name"] == "My Glow"]
    assert mine and mine[0]["custom"] is True and mine[0]["glow"] == 0.8
