"""Output Module (v0.117.0): exclusive primary output + codec matrix.

Regressions: default job exported PNG sequences AND videos AND EXR;
JPEG/TIFF sequences left a duplicate PNG mirror; ProRes-in-MP4 /
H.264-in-WebM / VP9-in-MOV were accepted and failed late in ffmpeg;
video mode on a still silently produced no video; stored settings
could hold an un-encodable container/codec pair forever.
"""
import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from amvfx import io_utils, output_module as om, pipeline, settings  # noqa: E402


@pytest.mark.parametrize("container,codec", [
    ("mp4", "prores"), ("mp4", "vp9"), ("webm", "h264"),
    ("webm", "prores"), ("mov", "vp9"), ("mkv", "prores"),
])
def test_invalid_container_codec_pairs_rejected(container, codec):
    with pytest.raises(ValueError, match="cannot go in"):
        om.validate_video_combo(container, codec)
    with pytest.raises(ValueError, match="cannot go in"):
        io_utils.encode_video("/tmp", "/tmp/x." + container, 24,
                              container, codec)
    with pytest.raises(ValueError, match="cannot go in"):
        pipeline.run("clip.mp4", "/tmp/o", passes=["source"],
                     output_mode="video", video_container=container,
                     video_codec=codec)


@pytest.mark.parametrize("container,codec", [
    ("mp4", "h264"), ("mp4", "h265"), ("mov", "prores"),
    ("mov", "h265"), ("mkv", "vp9"), ("webm", "vp9"),
])
def test_valid_pairs_pass(container, codec):
    assert om.validate_video_combo(container, codec) == (container, codec)


def test_default_is_sequence_only_no_silent_extras():
    r = om.resolve("clip.mp4")
    assert r["mode"] == "sequence" and r["exr_companion"] is False
    assert om.describe(r, ["alpha"]) == ["alpha/frame_%04d.png",
                                         "manifest.json"]


def test_sequence_and_video_together_rejected():
    with pytest.raises(ValueError, match="exclusive"):
        om.resolve("clip.mp4", export_png=True, export_mp4=True)
    with pytest.raises(ValueError, match="exclusive"):
        om.resolve("clip.mp4", output_mode="video", export_png=True)


def test_still_forces_sequence_video_mode_rejected():
    assert om.resolve("still.png")["mode"] == "sequence"
    with pytest.raises(ValueError, match="still image forces"):
        om.resolve("still.png", output_mode="video")
    assert om.resolve("still.png", output_mode="exr")["mode"] == "exr"


def test_legacy_flags_map():
    assert om.resolve("clip.mp4", export_png=False)["mode"] == "video"
    assert om.resolve("clip.mp4", export_mp4=False)["mode"] == "sequence"
    r = om.resolve("clip.mp4", export_exr=True)
    assert r["mode"] == "sequence" and r["exr_companion"] is True
    r = om.resolve("clip.mp4", export_png=False, export_mp4=False,
                   export_exr=True)
    assert r["mode"] == "exr" and r["exr_companion"] is False
    with pytest.raises(ValueError, match="no output selected"):
        om.resolve("clip.mp4", export_png=False, export_mp4=False)


def test_jpeg_and_prores_warnings():
    r = om.resolve("clip.mp4", image_format="jpeg")
    assert any("unsuitable for data passes" in w for w in r["warnings"])
    r = om.resolve("clip.mp4", output_mode="video",
                   video_container="mov", video_codec="prores")
    assert any("CRF setting does not apply" in w for w in r["warnings"])
    assert any("no alpha channel" in w for w in r["warnings"])


def test_settings_migrate_invalid_pair():
    out = settings.validate_settings(
        {"video_container": "webm", "video_codec": "prores",
         "output_mode": "video", "exr_companion": True})
    assert (out["video_container"], out["video_codec"]) == ("webm", "vp9")
    assert out["output_mode"] == "video" and out["exr_companion"] is True
    out = settings.validate_settings({"output_mode": "both"})
    assert out["output_mode"] == "sequence"


def _still_job(tmp_path, **kw):
    import cv2
    src = str(tmp_path / "still.png")
    cv2.imwrite(src, np.full((8, 8, 3), 128, np.uint8))
    out = str(tmp_path / "out")
    return pipeline.run(src, out, passes=["source"], **kw), out


def test_jpeg_sequence_has_no_png_mirror(tmp_path):
    manifest, out = _still_job(tmp_path, image_format="jpeg")
    files = sorted(os.listdir(os.path.join(out, "source")))
    assert files == ["frame_0000.jpg"]
    assert manifest["exports"]["output_mode"] == "sequence"
    assert any("JPEG" in w for w in manifest["exports"]["warnings"])


def test_default_still_job_no_video_no_exr(tmp_path):
    manifest, out = _still_job(tmp_path)
    assert os.listdir(os.path.join(out, "source")) == ["frame_0000.png"]
    assert manifest["exports"]["video_files"] == []
    assert manifest["exports"]["multilayer_exr"] is False
    assert not os.path.isdir(os.path.join(out, "exr"))


def test_relight_reads_tiff_sequence_and_video_job(tmp_path):
    from amvfx import relight
    job = tmp_path / "job"
    (job / "source").mkdir(parents=True)
    io_utils.save_image(str(job / "source" / "frame_0000.tif"),
                        np.full((4, 4, 3), 0.5, np.float32), "tiff")
    frames = relight._read_pass_frames(str(job), "source")
    assert frames and abs(float(frames[0].mean()) - 0.5) < 0.01
    # video-mode job: per-pass movie, no sequence folder
    import cv2
    vjob = tmp_path / "vjob"
    vjob.mkdir()
    w = cv2.VideoWriter(str(vjob / "source.mp4"),
                        cv2.VideoWriter_fourcc(*"mp4v"), 24.0, (8, 8))
    assert w.isOpened()
    w.write(np.full((8, 8, 3), 200, np.uint8))
    w.release()
    frames = relight._read_pass_frames(str(vjob), "source")
    assert frames and frames[0].shape == (8, 8, 3)


def test_encode_video_tags_colour_and_hvc1(monkeypatch, tmp_path):
    cmds = []

    class R:
        returncode = 0
    monkeypatch.setattr(io_utils.subprocess, "run",
                        lambda cmd, **k: cmds.append(cmd) or R())
    out = str(tmp_path / "a.mp4")
    open(out, "wb").write(b"x")
    assert io_utils.encode_video(str(tmp_path), out, 24, "mp4", "h265")
    cmd = cmds[0]
    assert "hvc1" in cmd and "bt709" in cmd
