"""Tests for amvfx.path_animation — camera-path Evaluation Time keys."""
import pytest

from amvfx import path_animation


def test_default_keyframes():
    keys = path_animation.path_keyframes()
    assert keys == [(1, 0.0), (48, 48.0)]


def test_custom_start_and_length():
    keys = path_animation.path_keyframes(start_frame=25, frames=24)
    assert keys == [(25, 0.0), (48, 24.0)]


def test_eval_time_mid_move_is_linear():
    # start 1, frames 48: frame 25 is 24/47 of the way through.
    assert path_animation.eval_time_at(25) == pytest.approx(48.0 * 24 / 47)
    assert path_animation.eval_time_at(1) == 0.0
    assert path_animation.eval_time_at(48) == 48.0


def test_eval_time_clamps_outside_the_move():
    assert path_animation.eval_time_at(0) == 0.0
    assert path_animation.eval_time_at(100) == 48.0


def test_keyframe_frames_are_ints():
    for frame, _ in path_animation.path_keyframes(start_frame=10,
                                                  frames=30):
        assert isinstance(frame, int)


def test_validation():
    with pytest.raises(ValueError):
        path_animation.path_keyframes(frames=1)
    with pytest.raises(ValueError):
        path_animation.path_keyframes(start_frame=0)
    with pytest.raises(ValueError):
        path_animation.eval_time_at(10, frames=0)
