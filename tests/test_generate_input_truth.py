"""v0.134.0: Generate input truth.

generate() accepted any frames: uint8 255 became a 255.0 source
pass, NaN frames saved NaN passes silently, bool/string frames
passed through. Settings had the same traps: alpha_quality="false"
counted as true (1024 alpha model + a lying resume fingerprint),
key_similarity/export_fps=10**400 crashed with a raw OverflowError
past the desktop clean-400 handler, export_fps=10000 was accepted
by pipeline/CLI (desktop caps 240), marigold_steps was unbounded.
"""
import numpy as np
import pytest

from amvfx import desktop_api, pipeline


def _src(frames, **kw):
    results, _ = pipeline.generate(frames, passes=["source"], **kw)
    return results[0]["source"]


def test_uint8_and_uint16_frames_are_scaled():
    assert _src([np.full((2, 2, 3), 255, np.uint8)]).max() == 1.0
    assert _src([np.full((2, 2, 3), 32768, np.uint16)]).max() == \
        pytest.approx(0.5, abs=0.001)
    assert _src([np.zeros((2, 2, 3), np.uint8)]).max() == 0.0


def test_single_array_is_one_frame_and_floats_clip():
    out = _src(np.full((2, 2, 3), 2.0))
    assert out.shape == (2, 2, 3) and out.max() == 1.0
    assert _src([np.full((2, 2, 3), -1.0)]).min() == 0.0


@pytest.mark.parametrize("frame", [
    np.full((2, 2, 3), np.nan),
    np.full((2, 2, 3), np.inf),
    np.ones((2, 2, 3), bool),
    np.full((2, 2, 3), "x"),
    np.ones((2, 2, 3), np.int16),
    np.ones((2, 2, 3), complex),
])
def test_corrupt_frames_refused_naming_the_frame(frame):
    good = np.zeros((2, 2, 3), np.float32)
    with pytest.raises(ValueError, match="frame 1"):
        pipeline.generate([good, frame], passes=["source"])


def test_shape_mismatch_and_empty_still_refused():
    with pytest.raises(ValueError, match="frame 1 shape"):
        pipeline.generate([np.zeros((2, 2, 3)), np.zeros((3, 2, 3))],
                          passes=["source"])
    with pytest.raises(ValueError, match="no frames"):
        pipeline.generate([], passes=["source"])
    with pytest.raises(ValueError, match="frames must be"):
        pipeline.generate("clip.mp4", passes=["source"])


def test_alpha_quality_string_is_not_true():
    for bad in ("false", "true", 1, 0):
        with pytest.raises(ValueError, match="alpha_quality"):
            pipeline.validate_request(alpha_quality=bad)
    assert pipeline.validate_request(alpha_quality=True)
    assert desktop_api._alpha_quality({}, "gpu") is None  # speed profile decides (v0.193.0)
    assert desktop_api._alpha_quality({}, "lite") is None
    assert desktop_api._alpha_quality({"alpha_quality": False},
                                      "gpu") is False
    with pytest.raises(ValueError, match="alpha_quality"):
        desktop_api._alpha_quality({"alpha_quality": "false"}, "gpu")


def test_huge_ints_fail_cleanly_not_overflow():
    with pytest.raises(ValueError, match="key_similarity"):
        pipeline.validate_request(key_similarity=10 ** 400)
    with pytest.raises(ValueError, match="export_fps"):
        pipeline.run("nope.png", "/tmp/x_amvfx",
                     export_fps=10 ** 400)
    with pytest.raises(ValueError, match="max_width"):
        desktop_api._generate_numbers({"max_width": 10 ** 400})
    with pytest.raises(ValueError, match="export_fps"):
        desktop_api._generate_numbers({"export_fps": 10 ** 400})


def test_export_fps_and_marigold_steps_capped():
    with pytest.raises(ValueError, match="export_fps"):
        pipeline.run("nope.png", "/tmp/x_amvfx", export_fps=10000)
    with pytest.raises(ValueError, match="marigold_steps"):
        pipeline.validate_request(profile="gpu",
                                  passes=["basecolor"],
                                  marigold_steps=10 ** 9)
    assert pipeline.validate_request(profile="gpu",
                                     passes=["basecolor"],
                                     marigold_steps=100)
