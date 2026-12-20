"""Pipeline request validation + export honesty (v0.45.0).

Regression targets: empty/unknown passes and GPU-only passes on lite
were silently dropped; video export without PNG sequences silently
produced nothing while the manifest claimed per-pass video; a failed
ffmpeg encode was recorded as success; the manifest lost the legacy
mp4_per_pass key the Gradio app reads.
"""
import json
import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from amvfx import io_utils, pipeline  # noqa: E402


def _frame(h=8, w=8):
    return np.full((h, w, 3), 0.5, dtype=np.float32)


@pytest.mark.parametrize("kwargs,match", [
    ({"passes": []}, "empty"),
    ({"passes": ["depth", "bogus"]}, "unknown pass"),
    ({"passes": "depth"}, "list of pass names"),
    ({"passes": ["basecolor"]}, "gpu profile"),
    ({"profile": "turbo"}, "profile must be"),
    ({"marigold_steps": -1}, "marigold_steps"),  # 0 = speed profile
    ({"marigold_steps": True}, "marigold_steps"),
    ({"normal_format": "vulkan"}, "normal_format"),
    ({"alpha_backend": "magic"}, "alpha_backend"),
    ({"key_color": "red"}, "key_color"),
    ({"key_similarity": 1.5}, "key_similarity"),
    ({"key_smoothness": float("nan")}, "key_smoothness"),
])
def test_generate_rejects_bad_requests_before_models(kwargs, match):
    with pytest.raises(ValueError, match=match):
        pipeline.generate([_frame()], **kwargs)


def test_generate_source_only_and_dedupes():
    results, provenance = pipeline.generate(
        [_frame()], passes=["source", "source"])
    assert list(results[0]) == ["source"]
    assert provenance["source"] == "input frame"


def test_generate_rejects_empty_and_mismatched_frames():
    with pytest.raises(ValueError, match="no frames"):
        pipeline.generate([], passes=["source"])
    with pytest.raises(ValueError, match="does not match"):
        pipeline.generate([_frame(), _frame(4, 8)], passes=["source"])
    with pytest.raises(ValueError, match="HxWx3"):
        pipeline.generate([np.zeros((8, 8), np.float32)],
                          passes=["source"])


def _fake_video_job(monkeypatch, tmp_path, encode_ok=True, **run_kwargs):
    frames = [_frame(), _frame()]
    monkeypatch.setattr(io_utils, "extract_frames",
                        lambda *a, **kw: (frames, 24.0))
    monkeypatch.setattr(io_utils, "has_exr", lambda: False)
    encoded = []

    def fake_encode(seq_dir, out_path, fps, container, codec, crf, preset='medium', **kwargs):
        # The sequence handed to ffmpeg must really exist on disk.
        assert os.path.exists(os.path.join(seq_dir, "frame_0000.png"))
        assert os.path.exists(os.path.join(seq_dir, "frame_0001.png"))
        encoded.append(out_path)
        if encode_ok:
            with open(out_path, "wb") as f:
                f.write(b"video")
        return encode_ok

    monkeypatch.setattr(io_utils, "encode_video", fake_encode)
    out = str(tmp_path / "out")
    # v0.116.0 preflight probes the input file, so it must really
    # exist and decode even though frame extraction is mocked.
    import cv2
    clip = str(tmp_path / "clip.mp4")
    writer = cv2.VideoWriter(clip, cv2.VideoWriter_fourcc(*"mp4v"),
                             24.0, (8, 8))
    assert writer.isOpened()
    writer.write(np.zeros((8, 8, 3), np.uint8))
    writer.release()
    manifest = pipeline.run(clip, out, passes=["source"],
                            **run_kwargs)
    return manifest, out, encoded


def test_video_export_without_png_sequences_still_encodes(
        monkeypatch, tmp_path):
    manifest, out, encoded = _fake_video_job(
        monkeypatch, tmp_path, export_png=False)
    assert encoded and os.path.exists(os.path.join(out, "source.mp4"))
    assert not os.path.isdir(os.path.join(out, "source"))
    exports = manifest["exports"]
    assert exports["png_sequences"] is False
    assert exports["video_per_pass"] is True
    assert exports["mp4_per_pass"] is True  # legacy alias stays truthful
    assert exports["video_files"] == ["source.mp4"]
    on_disk = json.load(open(os.path.join(out, "manifest.json")))
    assert on_disk["exports"] == exports
    assert not [f for f in os.listdir(out) if f.startswith(".manifest")]


def test_failed_encode_is_not_recorded_as_success(monkeypatch, tmp_path):
    # v0.139.0: a failed primary encode is an error, not a manifest
    # claiming a finished job with zero video files.
    warnings = []
    with pytest.raises(RuntimeError, match="video encode failed"):
        _fake_video_job(
            monkeypatch, tmp_path, encode_ok=False,
            progress=warnings.append, output_mode="video")
    assert any("could not encode" in w for w in warnings)
    assert not os.path.exists(
        os.path.join(str(tmp_path / "out"), "manifest.json"))


@pytest.mark.parametrize("kwargs,match", [
    ({"normal_backend": "normalcrafter"}, "video input only"),
    ({"image_format": "bmp"}, "image_format"),
    ({"video_container": "avi", "output_mode": "video"}, "video_container"),
    ({"video_codec": "vp8", "output_mode": "video"}, "video_codec"),
    ({"video_crf": 99}, "video_crf"),
    ({"max_frames": -1}, "max_frames"),
    ({"start_frame": 5, "end_frame": 5}, "end_frame"),
    ({"export_fps": -24}, "export_fps"),
    ({"normal_backend": "magic"}, "normal_backend"),
])
def test_run_validates_before_decoding(tmp_path, kwargs, match):
    # Input does not exist: validation must fire before any decode.
    with pytest.raises(ValueError, match=match):
        pipeline.run(str(tmp_path / "missing.png"), str(tmp_path / "o"),
                     passes=["source"], **kwargs)


def test_normalcrafter_requires_normal_pass(tmp_path):
    with pytest.raises(ValueError, match="include 'normal'"):
        pipeline.run("clip.mp4", str(tmp_path / "o"), passes=["source"],
                     normal_backend="normalcrafter")
