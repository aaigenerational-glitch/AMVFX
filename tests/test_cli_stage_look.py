import json

import numpy as np
import pytest

from amvfx import cli, io_utils, looks


def _write_rgba(path, rgb, alpha):
    import cv2
    bgra = np.dstack([rgb[:, :, ::-1], alpha])
    assert cv2.imwrite(str(path), (bgra * 255).astype(np.uint8))


def _fixtures(tmp_path):
    h, w = 40, 60
    plate = np.zeros((h, w, 3), np.float32)
    plate[:, :] = (0.2, 0.3, 0.6)
    plate[:, w // 2:] = (0.9, 0.8, 0.6)  # bright right side
    char = np.full((h, w, 3), 0.5, np.float32)
    alpha = np.zeros((h, w), np.float32)
    alpha[10:35, 25:35] = 1.0
    _write_rgba(tmp_path / "char.png", char, alpha)
    io_utils.save_png(str(tmp_path / "plate.png"), plate)
    return plate, alpha


def test_stage_cli_composites_and_reports_plate(tmp_path, capsys):
    _fixtures(tmp_path)
    out = tmp_path / "out.png"
    shadow = tmp_path / "shadow.png"
    rc = cli.main(["stage", str(tmp_path / "char.png"),
                   str(tmp_path / "plate.png"), "-o", str(out),
                   "--shadow-out", str(shadow), "--look", "Anime Pop"])
    assert rc == 0
    report = json.loads(capsys.readouterr().out)
    assert report["plate_sample"]["azimuth_deg"] > 0  # light from right
    img = io_utils.load_image(str(out))
    assert img.shape == (40, 60, 3)
    assert io_utils.load_image(str(shadow)).max() > 0


def test_stage_cli_resizes_character_to_plate(tmp_path, capsys):
    _fixtures(tmp_path)
    small = np.full((10, 10, 3), 0.5, np.float32)
    _write_rgba(tmp_path / "small.png", small, np.ones((10, 10), np.float32))
    rc = cli.main(["stage", str(tmp_path / "small.png"),
                   str(tmp_path / "plate.png"),
                   "-o", str(tmp_path / "out.png")])
    assert rc == 0
    assert json.loads(capsys.readouterr().out)[
        "character_resized_to_plate"] is True


def test_stage_cli_bad_look_is_clean_error(tmp_path):
    _fixtures(tmp_path)
    with pytest.raises(SystemExit):
        cli.main(["stage", str(tmp_path / "char.png"),
                  str(tmp_path / "plate.png"),
                  "-o", str(tmp_path / "out.png"), "--look", "Nope"])


def test_look_cli_list_apply_and_export(tmp_path, capsys):
    _fixtures(tmp_path)
    assert cli.main(["look", "--list"]) == 0
    names = [look["name"] for look in json.loads(capsys.readouterr().out)]
    assert "Anime Pop" in names

    cube = tmp_path / "pop.cube"
    out = tmp_path / "graded.png"
    rc = cli.main(["look", str(tmp_path / "plate.png"), "-o", str(out),
                   "--look", "Mono Ink", "--export-cube", str(cube),
                   "--lut-size", "17"])
    assert rc == 0
    capsys.readouterr()
    lut = looks.read_cube(str(cube))
    assert lut.shape == (17, 17, 17, 3)
    graded = io_utils.load_image(str(out))
    # Mono Ink: channels (nearly) equal.
    assert np.abs(graded[:, :, 0] - graded[:, :, 2]).max() < 0.02

    # The exported .cube applies back through the CLI.
    out2 = tmp_path / "graded2.png"
    assert cli.main(["look", str(tmp_path / "plate.png"), "-o", str(out2),
                     "--cube", str(cube)]) == 0


def test_look_cli_requires_a_look(tmp_path):
    with pytest.raises(SystemExit):
        cli.main(["look", str(tmp_path / "x.png"), "-o", "y.png"])


def test_plugins_cli(tmp_path, capsys):
    effects = tmp_path / "effects.json"
    effects.write_text(json.dumps(
        [{"displayName": "Saber", "matchName": "VIDEOCOPILOT Saber"}]))
    assert cli.main(["plugins", str(effects)]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["summary"]["detected"] == ["saber"]
    assert "character-aura" in report["summary"]["presets_available"]


def test_relight_bad_settings_file_is_clean_error(tmp_path):
    bad = tmp_path / "settings.json"
    bad.write_text("[1, 2]")
    with pytest.raises(SystemExit):
        cli.main(["relight", str(tmp_path), "--settings", str(bad)])
    with pytest.raises(SystemExit):
        cli.main(["relight", str(tmp_path), "--settings",
                  str(tmp_path / "missing.json")])
