"""Odd-dimension video encode (v0.126.0).

libx264/libx265 yuv420p reject odd width/height, so an 853x479 clip
(or a max_width scale landing on an odd height) generated every pass
and then produced no movie, with a misleading "(is ffmpeg
installed?)" warning. H.264/H.265 now pad one black row/column;
ProRes/VP9 keep exact dimensions; preflight warns before generate.
"""
import os
import shutil

import numpy as np
import pytest

from amvfx import io_utils, preflight

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None,
                                reason="ffmpeg not installed")


def _seq(tmp_path, h, w, n=3):
    d = tmp_path / "seq"
    d.mkdir()
    rng = np.random.default_rng(7)
    for i in range(n):
        io_utils.save_png(str(d / f"frame_{i:04d}.png"),
                          rng.random((h, w, 3)).astype(np.float32))
    return str(d)


def _dims(path):
    import cv2
    cap = cv2.VideoCapture(path)
    try:
        return (int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)),
                int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)))
    finally:
        cap.release()


@pytest.mark.parametrize("h,w", [(479, 853), (480, 853), (479, 854),
                                 (3, 5), (1, 1)])
@pytest.mark.parametrize("codec", ["h264", "h265"])
def test_h26x_odd_dimensions_pad_to_even(tmp_path, h, w, codec):
    out = str(tmp_path / "o.mp4")
    assert io_utils.encode_video(_seq(tmp_path, h, w), out, 24,
                                 codec=codec)
    assert _dims(out) == tuple(io_utils.video_resolution(w, h, codec))
    assert io_utils.last_encode_error() == ""


@pytest.mark.parametrize("container,codec",
                         [("mov", "prores"), ("webm", "vp9")])
def test_prores_vp9_keep_exact_odd_dimensions(tmp_path, container, codec):
    out = str(tmp_path / f"o.{container}")
    assert io_utils.encode_video(_seq(tmp_path, 479, 853), out, 24,
                                 container=container, codec=codec)
    assert _dims(out) == (853, 479)


def test_even_dimensions_unchanged(tmp_path):
    out = str(tmp_path / "o.mp4")
    assert io_utils.encode_video(_seq(tmp_path, 480, 854), out, 24)
    assert _dims(out) == (854, 480)


def test_encode_mp4_odd_dimensions(tmp_path):
    out = str(tmp_path / "o.mp4")
    assert io_utils.encode_mp4(_seq(tmp_path, 479, 853), out, 24)
    assert _dims(out) == (854, 480)


def test_video_resolution_helper():
    assert io_utils.video_resolution(853, 479, "h264") == [854, 480]
    assert io_utils.video_resolution(854, 480, "h265") == [854, 480]
    assert io_utils.video_resolution(5, 3, "h265") == [16, 16]
    assert io_utils.video_resolution(5, 3, "h264") == [6, 4]
    assert io_utils.video_resolution(853, 479, "prores") == [853, 479]
    assert io_utils.video_resolution(853, 479, "vp9") == [853, 479]


def test_encode_failure_reports_real_reason(tmp_path):
    out = str(tmp_path / "o.mp4")
    assert not io_utils.encode_video(str(tmp_path / "nope"), out, 24)
    err = io_utils.last_encode_error()
    assert err and "ffmpeg installed" not in err


def _preflight(tmp_path, codec):
    src = tmp_path / "clip.png"
    io_utils.save_png(str(src),
                      np.zeros((479, 853, 3), np.float32))
    return preflight.check_generate(
        str(src), str(tmp_path / "out"), passes=["source"],
        output={"mode": "video", "exr_companion": False,
                "image_format": "png", "video_container": "mp4",
                "video_codec": codec, "video_crf": 18,
                "is_video_input": True, "warnings": []})


def test_preflight_warns_about_h264_padding(tmp_path):
    report = _preflight(tmp_path, "h264")
    assert report["info"]["video_resolution"] == [854, 480]
    assert any("853x479" in w and "854x480" in w
               for w in report["warnings"])


def test_preflight_no_padding_warning_for_prores(tmp_path):
    report = _preflight(tmp_path, "prores")
    assert report["info"]["video_resolution"] == [853, 479]
    assert not any("even dimensions" in w for w in report["warnings"])
