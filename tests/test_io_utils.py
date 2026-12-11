"""io_utils robustness (v0.40.0): bare filenames, silent-write
failures, NaN/inf pixels, mismatched EXR passes, bad fps."""
import os

import numpy as np
import pytest

from amvfx import io_utils


def test_to_uint8_nan_inf():
    out = io_utils.to_uint8(np.array([np.nan, np.inf, -np.inf, 0.5]))
    assert list(out) == [0, 255, 0, 128]


def test_save_png_bare_filename(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    io_utils.save_png("bare.png", np.zeros((4, 4), dtype=np.float32))
    assert os.path.exists(tmp_path / "bare.png")


def test_save_image_unwritable_extension_fails_loudly(tmp_path):
    with pytest.raises(OSError):
        io_utils.save_image(str(tmp_path / "x.nope"),
                            np.zeros((4, 4), dtype=np.float32), "png")


def test_save_image_jpeg_quality_clamped(tmp_path):
    path = str(tmp_path / "q.jpg")
    io_utils.save_image(path, np.full((8, 8, 3), 0.5, np.float32),
                        "jpeg", quality=9999)
    assert os.path.getsize(path) > 0


def test_exr_validation_before_writing(tmp_path):
    if not io_utils.has_exr():
        pytest.skip("OpenEXR not available")
    with pytest.raises(ValueError):
        io_utils.write_multilayer_exr(str(tmp_path / "a.exr"), {})
    with pytest.raises(ValueError):
        io_utils.write_multilayer_exr(
            str(tmp_path / "a.exr"),
            {"alpha": np.zeros((4, 4), np.float32),
             "depth": np.zeros((8, 8), np.float32)})
    with pytest.raises(ValueError):
        io_utils.write_multilayer_exr(
            str(tmp_path / "a.exr"),
            {"alpha": np.zeros((4, 4, 4), np.float32)})


def test_encode_bad_fps_rejected(tmp_path):
    with pytest.raises(ValueError):
        io_utils.encode_video(str(tmp_path), str(tmp_path / "v.mp4"), 0)
    with pytest.raises(ValueError):
        io_utils.encode_mp4(str(tmp_path), str(tmp_path / "v.mp4"),
                            float("nan"))
