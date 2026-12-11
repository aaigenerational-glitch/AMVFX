"""EXR-primary jobs must relight: passes live as layers in
exr/frame_####.exr, which the loader used to ignore entirely."""
import json
import os

import numpy as np
import pytest

from amvfx import io_utils, relight

pytestmark = pytest.mark.skipif(not io_utils.has_exr(),
                                reason="OpenEXR not available")


def _passes(v=0.5):
    h = w = 16
    return {
        "source": np.full((h, w, 3), v, np.float32),
        "alpha": np.ones((h, w), np.float32),
        "depth": np.full((h, w), 0.5, np.float32),
        "normal": np.dstack([np.full((h, w), 0.5),
                             np.full((h, w), 0.5),
                             np.ones((h, w))]).astype(np.float32),
        "basecolor": np.full((h, w, 3), 0.6, np.float32),
        "roughness": np.full((h, w), 0.4, np.float32),
        "ao": np.ones((h, w), np.float32),
    }


def _exr_job(tmp_path, frames=3, corrupt_at=None):
    job = tmp_path / "job"
    (job / "exr").mkdir(parents=True)
    for i in range(frames):
        path = job / "exr" / f"frame_{i:04d}.exr"
        if i == corrupt_at:
            path.write_bytes(b"not an exr")
        else:
            io_utils.write_multilayer_exr(str(path), _passes(0.4 + 0.1 * i))
    (job / "manifest.json").write_text(json.dumps(
        {"fps": 24, "frames": frames,
         "exports": {"output_mode": "exr", "multilayer_exr": True}}))
    return str(job)


def test_exr_only_job_counts_reads_and_relits(tmp_path):
    job = _exr_job(tmp_path)
    assert relight.job_input_format(job) == "exr"
    assert relight.pass_frame_count(job, "source") == 3
    assert relight.pass_frame_count(job, "depth") == 3
    # Layer absent from the EXR: honestly absent, not a phantom pass.
    assert relight.pass_frame_count(job, "metallic") == 0
    frame = relight.read_pass_frame(job, "source", 99)  # clamped
    assert frame.shape == (16, 16, 3)
    assert frame.mean() == pytest.approx(0.6, abs=0.01)
    gray = relight.read_pass_frame(job, "alpha", 0)
    assert gray.shape == (16, 16, 3) and gray.mean() == pytest.approx(1.0)
    record = relight.relight_job(job)
    assert record["frames"] == 3
    assert record["integrity"]["input_format"] == "exr"
    assert "depth" in record["used_passes"]
    assert os.path.isfile(os.path.join(job, "relit", "frame_0002.png"))


def test_sequence_wins_over_exr_companion(tmp_path):
    job = _exr_job(tmp_path, frames=2)
    src = os.path.join(job, "source")
    os.makedirs(src)
    for i in range(2):
        io_utils.save_png(os.path.join(src, f"frame_{i:04d}.png"),
                          np.full((16, 16, 3), 0.25, np.float32))
    assert relight.job_input_format(job) == "sequence"
    assert relight.read_pass_frame(job, "source", 0).mean() == \
        pytest.approx(0.25, abs=0.01)
    # A pass missing as sequence still falls back to its EXR layer.
    assert relight.pass_frame_count(job, "depth") == 2


def test_corrupt_exr_frame_held_in_slot(tmp_path):
    job = _exr_job(tmp_path, frames=3, corrupt_at=1)
    record = relight.relight_job(job)
    assert record["frames"] == 3
    corrupt = record["integrity"]["corrupt_frames"]
    assert any(c["pass"] == "source" and c["index"] == 1 for c in corrupt)
    assert any("held" in w for w in record["warnings"])


def test_exr_frame_decoded_once_for_all_passes(tmp_path, monkeypatch):
    job = _exr_job(tmp_path, frames=1)
    calls = []
    real = io_utils.read_exr_layers
    monkeypatch.setattr(io_utils, "read_exr_layers",
                        lambda p: (calls.append(p), real(p))[1])
    for name in relight.PASS_NAMES:
        relight.read_pass_frame(job, name, 0)
    assert len(calls) == 1


def test_nan_and_out_of_range_exr_values_sanitised(tmp_path):
    job = tmp_path / "job"
    (job / "exr").mkdir(parents=True)
    passes = _passes()
    passes["source"][0, 0] = [np.nan, 5.0, -2.0]
    io_utils.write_multilayer_exr(str(job / "exr" / "frame_0000.exr"),
                                  passes)
    frame = relight.read_pass_frame(str(job), "source", 0)
    assert np.isfinite(frame).all()
    assert frame[0, 0].tolist() == [0.0, 1.0, 0.0]
