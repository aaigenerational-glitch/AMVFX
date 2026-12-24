import os
import numpy as np
import pytest
from amvfx import io_utils, output_module, relight

def test_validate_options_refuses_junk():
    with pytest.raises(ValueError):
        output_module.validate_options({"channels": "cmyk"})
    with pytest.raises(ValueError):
        output_module.validate_options({"nope": 1})
    with pytest.raises(ValueError):
        output_module.validate_options({"hardware_encoding": "magic"})

def test_transform_crop_resize_channels():
    o = output_module.validate_options(
        {"channels": "rgb_alpha", "crop_top": 2,
         "resize_percent": 50, "premultiplied": True})
    out = output_module.transform_frame(
        np.ones((10, 20, 3), dtype=np.float32),
        np.full((10, 20), 0.5, dtype=np.float32), o)
    assert out.shape == (4, 10, 4)
    assert out[..., 0].mean() == pytest.approx(0.5, abs=0.01)
    o2 = output_module.validate_options({"channels": "alpha"})
    assert output_module.transform_frame(
        np.ones((4, 4, 3), dtype=np.float32),
        np.zeros((4, 4), dtype=np.float32), o2).shape == (4, 4)

def test_save_image_rgba_and_16bit(tmp_path):
    rgba = np.dstack([np.ones((6, 6, 3), dtype=np.float32),
                      np.full((6, 6), 0.5, dtype=np.float32)])
    p = str(tmp_path / "a.png")
    io_utils.save_image(p, rgba, "png", depth=16, png_compression=1)
    import cv2
    img = cv2.imread(p, cv2.IMREAD_UNCHANGED)
    assert img.shape[2] == 4 and img.dtype == np.uint16
    with pytest.raises(ValueError):
        io_utils.save_image(str(tmp_path / "a.jpg"), rgba, "jpeg")

def test_encode_video_bitrate_keyframe(tmp_path):
    seq = tmp_path / "seq"; seq.mkdir()
    for i in range(6):
        io_utils.save_png(str(seq / f"frame_{i:04d}.png"),
                          np.full((64, 64, 3), i / 6, dtype=np.float32))
    out = str(tmp_path / "v.mp4")
    ok = io_utils.encode_video(
        str(seq), out, 24, options={
            "rate_control": "cbr", "bitrate_mbps": 1.0,
            "keyframe_distance": 2, "codec_profile": "high",
            "codec_level": "4.1"})
    assert ok and os.path.getsize(out) > 0

def test_hardware_explicit_unavailable_refused():
    enc = io_utils.ffmpeg_encoders()
    if "h264_nvenc" not in enc:
        with pytest.raises(ValueError):
            io_utils.hardware_encoder("h264", "nvenc")
    name, note = io_utils.hardware_encoder("h264", "auto")
    assert name

def test_relight_also_exr_and_options(tmp_path):
    from tests.test_alpha_bypass_plate import _job
    job = _job(tmp_path)
    r = relight.relight_job(job, preset="sunset", also_exr=True,
                            output_options={"resize_percent": 50})
    assert r["also_exr"] is True
    if io_utils.has_exr():
        assert os.path.isfile(os.path.join(job, "relit_exr", "frame_0000.exr"))  # v0.290.0: own folder, not Generate exr/
    import cv2
    img = cv2.imread(r["first_frame"])
    assert img.shape[1] == 30  # 60px at 50%
