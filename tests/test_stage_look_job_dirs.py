"""CLI Stage & Looks must accept a generated AMVFX job folder.

The desktop Stage tab already stages a job (source + alpha + depth
passes picked up automatically, sequence or video mode), but the CLI
treated any folder as a plain frame sequence and scanned its top
level — a job folder has no top-level frames, so `amvfx stage JOB
plate.png` and `amvfx look JOB` failed with "has no image frames"
even though every pass was right there (and EXR-primary jobs, whose
passes are layers, were unreachable entirely).
"""
import json
import os

import numpy as np
import pytest

from amvfx import cli, io_utils


def _seq_job(tmp_path, frames=3, passes=("source", "alpha", "depth"),
             name="job"):
    job = tmp_path / name
    values = {"source": 0.8, "alpha": 1.0, "depth": 0.5}
    for p in passes:
        (job / p).mkdir(parents=True)
        for i in range(frames):
            io_utils.save_png(
                str(job / p / f"frame_{i:04d}.png"),
                np.full((16, 16, 3), values[p], np.float32))
    (job / "manifest.json").write_text(json.dumps({"fps": 24,
                                                    "frames": frames}))
    return str(job)


def _plate(tmp_path, name="plate.png"):
    path = tmp_path / name
    io_utils.save_png(str(path), np.full((16, 16, 3), 0.2, np.float32))
    return str(path)


def test_stage_cli_accepts_job_dir_with_auto_alpha_depth(tmp_path, capsys):
    job = _seq_job(tmp_path)
    out = tmp_path / "staged"
    assert cli.stage_main([job, _plate(tmp_path), "-o", str(out)]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["frames"] == 3
    assert report["character_job"]["input_format"] == "sequence"
    assert report["character_job"]["alpha_from"] == "alpha pass"
    assert report["character_job"]["depth_from"] == "depth pass"
    assert sorted(os.listdir(out)) == [f"frame_{i:04d}.png"
                                        for i in range(1, 4)]


def test_stage_cli_job_without_alpha_warns_opaque(tmp_path, capsys):
    job = _seq_job(tmp_path, passes=("source",))
    out = tmp_path / "staged"
    assert cli.stage_main([job, _plate(tmp_path), "-o", str(out)]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["character_job"]["alpha_from"] is None
    assert any("no alpha pass" in w for w in report["warnings"])


def test_stage_cli_plate_job_and_count_mismatch_refused(tmp_path, capsys):
    job = _seq_job(tmp_path, frames=3)
    plate_job = _seq_job(tmp_path, frames=2, passes=("source",),
                         name="platejob")
    with pytest.raises(SystemExit):
        cli.stage_main([job, plate_job, "-o", str(tmp_path / "staged")])
    assert "plate" in capsys.readouterr().err
    plate_job = _seq_job(tmp_path, frames=3, passes=("source",),
                         name="platejob3")
    out = tmp_path / "staged"
    assert cli.stage_main([job, plate_job, "-o", str(out)]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["plate_job"]["input_format"] == "sequence"
    assert report["frames"] == 3


def test_stage_cli_single_frame_job_writes_single_png(tmp_path, capsys):
    job = _seq_job(tmp_path, frames=1)
    out = tmp_path / "one.png"
    assert cli.stage_main([job, _plate(tmp_path), "-o", str(out)]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["frames"] == 1 and out.exists()


def test_stage_cli_corrupt_job_frame_fails_without_publishing(
        tmp_path, capsys):
    job = _seq_job(tmp_path)
    (tmp_path / "job" / "source" / "frame_0001.png").write_bytes(b"junk")
    out = tmp_path / "staged"
    out.mkdir()
    io_utils.save_png(str(out / "frame_0001.png"),
                      np.full((16, 16, 3), 0.1, np.float32))
    before = (out / "frame_0001.png").read_bytes()
    with pytest.raises(SystemExit):
        cli.stage_main([job, _plate(tmp_path), "-o", str(out)])
    assert "frame 2" in capsys.readouterr().err
    assert (out / "frame_0001.png").read_bytes() == before
    assert sorted(os.listdir(out)) == ["frame_0001.png"]


def test_look_cli_accepts_job_dir(tmp_path, capsys):
    job = _seq_job(tmp_path)
    out = tmp_path / "graded"
    assert cli.look_main([job, "-o", str(out), "--look", "Neutral"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["frames"] == 3
    assert report["input_job"]["input_format"] == "sequence"
    assert sorted(os.listdir(out)) == [f"frame_{i:04d}.png"
                                        for i in range(1, 4)]


@pytest.mark.skipif(not io_utils.has_exr(), reason="OpenEXR not available")
def test_stage_and_look_cli_accept_exr_job(tmp_path, capsys):
    job = tmp_path / "exrjob"
    (job / "exr").mkdir(parents=True)
    passes = {
        "source": np.full((16, 16, 3), 0.8, np.float32),
        "alpha": np.ones((16, 16), np.float32),
        "depth": np.full((16, 16), 0.5, np.float32),
    }
    for i in range(2):
        io_utils.write_multilayer_exr(
            str(job / "exr" / f"frame_{i:04d}.exr"), passes)
    (job / "manifest.json").write_text(json.dumps({"frames": 2}))
    out = tmp_path / "staged"
    assert cli.stage_main([str(job), _plate(tmp_path),
                           "-o", str(out)]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["character_job"]["input_format"] == "exr"
    assert report["character_job"]["alpha_from"] == "alpha pass"
    graded = tmp_path / "graded"
    assert cli.look_main([str(job), "-o", str(graded),
                          "--look", "Neutral"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["input_job"]["input_format"] == "exr"
    assert report["frames"] == 2


def test_stage_cli_accepts_video_mode_job(tmp_path, capsys):
    import cv2
    job = tmp_path / "vjob"
    job.mkdir()
    for name, value in (("source", 0.8), ("alpha", 1.0)):
        writer = cv2.VideoWriter(str(job / f"{name}.mp4"),
                                 cv2.VideoWriter_fourcc(*"mp4v"),
                                 24, (16, 16))
        assert writer.isOpened()
        for _ in range(2):
            writer.write(np.full((16, 16, 3), int(value * 255),
                                 np.uint8))
        writer.release()
    (job / "manifest.json").write_text(json.dumps({"frames": 2}))
    out = tmp_path / "staged"
    assert cli.stage_main([str(job), _plate(tmp_path),
                           "-o", str(out)]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["character_job"]["input_format"] == "video"
    assert report["character_job"]["alpha_from"] == "alpha pass"
    assert report["frames"] == 2
