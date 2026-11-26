"""Tests for amvfx.subject_animation — subject-path Evaluation Time keys."""
import pytest

from amvfx import path_animation, subject_animation


def test_subject_marker_is_the_first_marker():
    assert subject_animation.SUBJECT_MARKER_NAME == "AMVFX_Subject_00"


def test_default_keyframes():
    keys = subject_animation.subject_keyframes()
    assert keys == [(1, 0.0), (48, 48.0)]


def test_custom_start_and_length():
    keys = subject_animation.subject_keyframes(start_frame=25, frames=24)
    assert keys == [(25, 0.0), (48, 24.0)]


def test_same_ramp_as_the_camera_move():
    # A subject move and a camera move with the same frame count stay
    # in step — the subject ramp must equal the camera ramp.
    for start, frames in [(1, 48), (10, 30), (25, 24)]:
        assert subject_animation.subject_keyframes(start, frames) == \
            path_animation.path_keyframes(start, frames)
        for frame in (start, start + frames // 2, start + frames - 1):
            assert subject_animation.subject_eval_time_at(
                frame, start, frames) == pytest.approx(
                    path_animation.eval_time_at(frame, start, frames))


def test_eval_time_mid_move_is_linear():
    # start 1, frames 48: frame 25 is 24/47 of the way through.
    assert subject_animation.subject_eval_time_at(25) == \
        pytest.approx(48.0 * 24 / 47)
    assert subject_animation.subject_eval_time_at(1) == 0.0
    assert subject_animation.subject_eval_time_at(48) == 48.0


def test_eval_time_clamps_outside_the_move():
    assert subject_animation.subject_eval_time_at(0) == 0.0
    assert subject_animation.subject_eval_time_at(100) == 48.0


def test_keyframe_frames_are_ints():
    for frame, _ in subject_animation.subject_keyframes(start_frame=10,
                                                        frames=30):
        assert isinstance(frame, int)


def test_validation():
    with pytest.raises(ValueError):
        subject_animation.subject_keyframes(frames=1)
    with pytest.raises(ValueError):
        subject_animation.subject_keyframes(start_frame=0)
    with pytest.raises(ValueError):
        subject_animation.subject_eval_time_at(10, frames=0)
