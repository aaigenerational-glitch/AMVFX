"""v0.140.0: Stage & Looks sequence exports publish atomically.

Before: `amvfx stage`/`amvfx look` sequence modes wrote frame_####.png
straight into the output folder, so a corrupt later frame left a
half-new/half-old sequence, a shorter re-run left stale frames from
the longer previous sequence mixed in, output == input folder
overwrote source frames mid-read, and extra plate/alpha/depth frames
were silently dropped. save_png likewise truncated the previous file
before knowing the write would succeed.
"""
import json
import os

import numpy as np
import pytest

from amvfx import cli, io_utils


def _write_rgba(path, value=0.5, shape=(20, 30)):
    import cv2
    rgb = np.full((*shape, 3), value, np.float32)
    alpha = np.ones(shape, np.float32)
    bgra = np.dstack([rgb[:, :, ::-1], alpha])
    assert cv2.imwrite(str(path), (bgra * 255).astype(np.uint8))


def _char_dir(tmp_path, count, name="char"):
    d = tmp_path / name
    d.mkdir()
    for i in range(count):
        _write_rgba(d / f"f{i + 1}.png", 0.2 + 0.1 * i)
    return d


def _plate(tmp_path):
    p = tmp_path / "plate.png"
    io_utils.save_png(str(p), np.full((20, 30, 3), 0.3, np.float32))
    return p


def _snapshot(folder):
    return {p.name: p.read_bytes() for p in sorted(folder.iterdir())
            if p.is_file()}


def _seed_previous(out, count=4):
    out.mkdir(parents=True, exist_ok=True)
    for i in range(count):
        io_utils.save_png(str(out / f"frame_{i + 1:04d}.png"),
                          np.full((20, 30, 3), 0.9, np.float32))
    (out / "notes.txt").write_text("keep me")
    return _snapshot(out)


def test_stage_sequence_failure_leaves_previous_byte_identical(tmp_path):
    char = _char_dir(tmp_path, 3)
    (char / "f2.png").write_bytes(b"not a png")
    out = tmp_path / "staged"
    before = _seed_previous(out)
    with pytest.raises(SystemExit):
        cli.main(["stage", str(char), str(_plate(tmp_path)),
                  "-o", str(out)])
    assert _snapshot(out) == before
    assert [p.name for p in out.iterdir() if p.is_dir()] == []


def test_stage_sequence_shorter_rerun_removes_stale_frames(
        tmp_path, capsys):
    char = _char_dir(tmp_path, 2)
    out = tmp_path / "staged"
    _seed_previous(out, count=4)
    shadow = tmp_path / "shadows"
    _seed_previous(shadow, count=3)
    rc = cli.main(["stage", str(char), str(_plate(tmp_path)),
                   "-o", str(out), "--shadow-out", str(shadow)])
    assert rc == 0
    report = json.loads(capsys.readouterr().out)
    assert report["output_published"] is True
    assert report["previous_sequence_replaced"] is True
    assert report["stale_frames_removed"] == 2
    assert sorted(p.name for p in out.iterdir()) == [
        "frame_0001.png", "frame_0002.png", "notes.txt"]
    assert sorted(p.name for p in shadow.iterdir()) == [
        "frame_0001.png", "frame_0002.png", "notes.txt"]


def test_stage_sequence_extra_plate_frames_refused(tmp_path):
    char = _char_dir(tmp_path, 2)
    plate_dir = tmp_path / "plates"
    plate_dir.mkdir()
    for i in range(3):
        io_utils.save_png(str(plate_dir / f"p{i}.png"),
                          np.full((20, 30, 3), 0.3, np.float32))
    out = tmp_path / "staged"
    with pytest.raises(SystemExit):
        cli.main(["stage", str(char), str(plate_dir), "-o", str(out)])
    assert not out.exists()


def test_stage_sequence_output_overlapping_input_refused(tmp_path):
    char = _char_dir(tmp_path, 2)
    before = _snapshot(char)
    with pytest.raises(SystemExit):
        cli.main(["stage", str(char), str(_plate(tmp_path)),
                  "-o", str(char)])
    assert _snapshot(char) == before
    with pytest.raises(SystemExit):
        cli.main(["stage", str(char), str(_plate(tmp_path)),
                  "-o", str(char / "nested")])
    assert _snapshot(char) == before


def test_stage_single_output_must_not_overwrite_inputs(tmp_path):
    char = tmp_path / "char.png"
    _write_rgba(char)
    plate = _plate(tmp_path)
    before = char.read_bytes()
    with pytest.raises(SystemExit):
        cli.main(["stage", str(char), str(plate), "-o", str(char)])
    assert char.read_bytes() == before


def _frames_dir(tmp_path, count, name="frames"):
    d = tmp_path / name
    d.mkdir()
    for i in range(count):
        io_utils.save_png(str(d / f"f{i + 1}.png"),
                          np.full((8, 8, 3), 0.2 + 0.1 * i, np.float32))
    return d


def test_look_sequence_failure_and_stale_frames(tmp_path, capsys):
    src = _frames_dir(tmp_path, 3)
    (src / "f2.png").write_bytes(b"junk")
    out = tmp_path / "graded"
    before = _seed_previous(out)
    with pytest.raises(SystemExit):
        cli.look_main([str(src), "-o", str(out), "--look", "Anime Pop"])
    assert _snapshot(out) == before

    (src / "f2.png").unlink()
    (src / "f3.png").unlink()
    assert cli.look_main([str(src), "-o", str(out),
                          "--look", "Anime Pop"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["output_published"] is True
    assert report["previous_sequence_replaced"] is True
    assert report["stale_frames_removed"] == 3
    assert sorted(p.name for p in out.iterdir()) == [
        "frame_0001.png", "notes.txt"]


def test_look_output_must_not_overwrite_input(tmp_path):
    src = _frames_dir(tmp_path, 2)
    before = _snapshot(src)
    with pytest.raises(SystemExit):
        cli.look_main([str(src), "-o", str(src), "--look", "Anime Pop"])
    assert _snapshot(src) == before
    img = src / "f1.png"
    before_img = img.read_bytes()
    with pytest.raises(SystemExit):
        cli.look_main([str(img), "-o", str(img), "--look", "Anime Pop"])
    assert img.read_bytes() == before_img


def test_desktop_stage_and_look_refuse_overwriting_inputs(tmp_path):
    from amvfx import desktop_api
    char = tmp_path / "char.png"
    _write_rgba(char)
    plate = _plate(tmp_path)
    before = char.read_bytes()
    status, payload = desktop_api.handle(
        "POST", "/api/stage",
        {"character": str(char), "plate": str(plate),
         "out": str(char)})
    assert status == 400 and "overwrite the source" in payload["error"]
    assert char.read_bytes() == before
    status, payload = desktop_api.handle(
        "POST", "/api/looks/apply",
        {"image": str(plate), "look": "Anime Pop", "out": str(plate)})
    assert status == 400 and "overwrite the source" in payload["error"]


def test_save_png_failed_write_leaves_previous_intact(
        tmp_path, monkeypatch):
    import cv2
    target = tmp_path / "out.png"
    io_utils.save_png(str(target), np.full((4, 4, 3), 0.5, np.float32))
    before = target.read_bytes()

    def broken_write(path, img, params=None):
        with open(path, "wb") as f:
            f.write(b"partial")
        return False

    monkeypatch.setattr(cv2, "imwrite", broken_write)
    with pytest.raises(OSError):
        io_utils.save_png(str(target),
                          np.full((4, 4, 3), 0.9, np.float32))
    assert target.read_bytes() == before
    assert [p.name for p in tmp_path.iterdir()] == ["out.png"]
    assert os.path.exists(target)
