"""Generate decode truth: variable-resolution video, aspect-true
max-width scaling, implausible container fps.

Before: extract_frames passed mid-stream size changes through, so
generate() rejected the whole job after a full decode; max-width
scaling truncated height (1000x15 @100 -> 100x1, ideal 1.5); a
container reporting its timescale as fps (90000) put that in the
manifest and the ffmpeg encode rate.
"""
import numpy as np
import pytest

from amvfx import io_utils, pipeline, preflight


def test_scaled_dimensions_rounds_not_truncates():
    assert io_utils.scaled_dimensions(1000, 15, 100) == (100, 2)
    assert io_utils.scaled_dimensions(1920, 1080, 1280) == (1280, 720)
    assert io_utils.scaled_dimensions(853, 479, 640) == (640, 359)
    assert io_utils.scaled_dimensions(640, 480, 0) == (640, 480)
    assert io_utils.scaled_dimensions(320, 240, 640) == (320, 240)
    assert io_utils.scaled_dimensions(10000, 1, 10) == (10, 1)


@pytest.mark.parametrize("reported", [90000, 1000, 0, -30, float("nan"),
                                      float("inf"), None, "x"])
def test_implausible_fps_falls_back(reported):
    fps, fell_back = io_utils.sane_fps(reported)
    assert fps == 24.0 and fell_back


@pytest.mark.parametrize("reported", [23.976, 24, 30, 60, 120, 240])
def test_plausible_fps_kept(reported):
    fps, fell_back = io_utils.sane_fps(reported)
    assert fps == reported and not fell_back


class _FakeCap:
    """cv2.VideoCapture stand-in with a mid-stream size change."""

    def __init__(self, frames, fps):
        self._frames = list(frames)
        self._fps = fps

    def isOpened(self):
        return True

    def get(self, prop):
        import cv2
        return self._fps if prop == cv2.CAP_PROP_FPS else 0

    def read(self):
        if not self._frames:
            return False, None
        return True, self._frames.pop(0)

    def release(self):
        pass


def _fake_video(monkeypatch, frames, fps=30.0):
    import cv2
    monkeypatch.setattr(cv2, "VideoCapture",
                        lambda path: _FakeCap(frames, fps))


def test_variable_resolution_frames_normalised(monkeypatch):
    frames = [np.zeros((48, 64, 3), np.uint8),
              np.zeros((24, 32, 3), np.uint8),   # shrank mid-stream
              np.zeros((96, 128, 3), np.uint8)]  # grew mid-stream
    _fake_video(monkeypatch, frames)
    info = {}
    out, fps = io_utils.extract_frames("clip.mp4", info=info)
    assert fps == 30.0
    assert [f.shape for f in out] == [(48, 64, 3)] * 3
    assert info["variable_resolution"] is True
    assert info["source_resolutions"] == [[64, 48], [32, 24], [128, 96]]
    assert info["output_resolution"] == [64, 48]
    assert info["frames_resized"] == 2
    # generate() shape gate now passes for such a clip (source-only
    # needs no models).
    per_frame, _ = pipeline.generate(out, passes=["source"])
    assert len(per_frame) == 3


def test_variable_resolution_with_max_width_and_trim(monkeypatch):
    frames = [np.zeros((48, 64, 3), np.uint8),
              np.zeros((100, 200, 3), np.uint8),
              np.zeros((48, 64, 3), np.uint8)]
    _fake_video(monkeypatch, frames, fps=90000)
    info = {}
    out, fps = io_utils.extract_frames(
        "clip.mp4", max_width=32, start_frame=1, info=info)
    # First kept frame (200x100) sets the target: 32x16.
    assert [f.shape for f in out] == [(16, 32, 3)] * 2
    assert fps == 24.0 and info["fps_fallback"] is True
    assert info["reported_fps"] == 90000.0


def test_uniform_video_reports_no_variable_resolution(monkeypatch):
    _fake_video(monkeypatch, [np.zeros((48, 64, 3), np.uint8)] * 2)
    info = {}
    out, _ = io_utils.extract_frames("clip.mp4", info=info)
    assert len(out) == 2
    assert info["variable_resolution"] is False
    assert info["frames_resized"] == 0
    assert info["fps_fallback"] is False


def test_load_image_max_width_aspect_true(tmp_path):
    import cv2
    path = str(tmp_path / "strip.png")
    cv2.imwrite(path, np.zeros((15, 1000, 3), np.uint8))
    img = io_utils.load_image(path, max_width=100)
    assert img.shape == (2, 100, 3)


def test_preflight_output_resolution_matches_decode(tmp_path):
    import cv2
    path = str(tmp_path / "strip.png")
    cv2.imwrite(path, np.zeros((15, 1000, 3), np.uint8))
    report = preflight.check_generate(
        path, str(tmp_path / "out"), passes=["source"], max_width=100)
    assert report["info"]["output_resolution"] == [100, 2]
