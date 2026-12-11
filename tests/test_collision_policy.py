"""Output-folder collision policy + player formats (v0.118.0).

Regressions: desktop re-runs default to the same "<clip>_amvfx"
folder, and a shorter / fewer-pass / video-mode re-run left the old
job's extra frames, dropped pass folders and per-pass movies beside
the new manifest (relight/player/AE read a chimera of two jobs; a
video-mode job kept its old sequence -- the forbidden second
export). The desktop player also globbed only frame_*.png, so
JPEG/TIFF/video jobs loaded as an empty player.
"""
import json
import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from amvfx import desktop_api, output_module as om, pipeline  # noqa: E402

PASSES = pipeline.ALL_PASSES


def _seed_old_job(out):
    """A previous job: 3 source frames, a depth pass, a movie, relit,
    plus unrelated user files that must survive every policy."""
    for sub, names in (("source", ["frame_0000.png", "frame_0001.png",
                                   "frame_0002.png", "notes.txt"]),
                       ("depth", ["frame_0000.png"]),
                       ("exr", ["frame_0000.exr"]),
                       ("relit", ["frame_0000.png"]),
                       ("preset_previews", ["look.png"])):
        folder = os.path.join(out, sub)
        os.makedirs(folder, exist_ok=True)
        for name in names:
            with open(os.path.join(folder, name), "wb") as f:
                f.write(b"old")
    for name in ("manifest.json", "source.mp4", "relit.mp4",
                 "keepme.txt"):
        with open(os.path.join(out, name), "wb") as f:
            f.write(b"old")


def test_clean_removes_only_managed_outputs(tmp_path):
    out = str(tmp_path / "job")
    _seed_old_job(out)
    removed = om.clean_managed_outputs(out, PASSES)
    assert "source/frame_0002.png" in removed
    assert "depth/frame_0000.png" in removed
    assert "source.mp4" in removed and "manifest.json" in removed
    # Unrelated user files survive, even inside a pass folder.
    assert os.path.isfile(os.path.join(out, "keepme.txt"))
    assert os.path.isfile(os.path.join(out, "source", "notes.txt"))
    # Dropped-pass / derived folders leave no empty husk.
    assert not os.path.isdir(os.path.join(out, "depth"))
    assert not os.path.isdir(os.path.join(out, "relit"))


def test_fail_policy_refuses_existing_job(tmp_path):
    out = str(tmp_path / "job")
    _seed_old_job(out)
    with pytest.raises(ValueError, match="collision_policy='fail'"):
        om.resolve_output_dir(out, "fail", PASSES)
    empty = str(tmp_path / "empty")
    assert om.resolve_output_dir(empty, "fail", PASSES) == empty
    with pytest.raises(ValueError, match="collision_policy must be"):
        om.validate_collision_policy("merge")


def test_version_policy_picks_free_sibling(tmp_path):
    out = str(tmp_path / "clip_amvfx")
    _seed_old_job(out)
    os.makedirs(str(tmp_path / "clip_amvfx_2"))
    with open(str(tmp_path / "clip_amvfx_2" / "x.txt"), "w") as f:
        f.write("taken")
    assert om.resolve_output_dir(out, "version", PASSES) == \
        str(tmp_path / "clip_amvfx_3")
    fresh = str(tmp_path / "fresh")
    assert om.resolve_output_dir(fresh, "version", PASSES) == fresh


def _still(tmp_path):
    import cv2
    src = str(tmp_path / "still.png")
    cv2.imwrite(src, np.full((8, 8, 3), 128, np.uint8))
    return src


def test_overwrite_rerun_leaves_no_stale_job(tmp_path):
    src = _still(tmp_path)
    out = str(tmp_path / "out")
    _seed_old_job(out)
    manifest = pipeline.run(src, out, passes=["source"])
    assert os.listdir(os.path.join(out, "source")) == \
        ["frame_0000.png", "notes.txt"] or \
        sorted(os.listdir(os.path.join(out, "source"))) == \
        ["frame_0000.png", "notes.txt"]
    assert not os.path.exists(os.path.join(out, "source.mp4"))
    assert not os.path.isdir(os.path.join(out, "depth"))
    assert os.path.isfile(os.path.join(out, "keepme.txt"))
    assert manifest["exports"]["collision_policy"] == "overwrite"
    assert manifest["exports"]["stale_files_removed"] >= 8
    assert manifest["output_dir"] == out


def test_version_rerun_keeps_old_job_intact(tmp_path):
    src = _still(tmp_path)
    out = str(tmp_path / "out")
    _seed_old_job(out)
    manifest = pipeline.run(src, out, passes=["source"],
                            collision_policy="version")
    assert manifest["output_dir"] == out + "_2"
    assert os.path.isfile(os.path.join(out, "source.mp4"))  # untouched
    assert os.path.isfile(os.path.join(
        out + "_2", "source", "frame_0000.png"))


def test_fail_rerun_errors_before_writing(tmp_path):
    src = _still(tmp_path)
    out = str(tmp_path / "out")
    _seed_old_job(out)
    with pytest.raises(ValueError, match="already holds an AMVFX job"):
        pipeline.run(src, out, passes=["source"],
                     collision_policy="fail")
    with open(os.path.join(out, "manifest.json"), "rb") as f:
        assert f.read() == b"old"


def test_player_reads_jpeg_tiff_and_video_jobs(tmp_path):
    for fmt, ext in (("jpeg", ".jpg"), ("tiff", ".tif")):
        job = tmp_path / fmt
        (job / "source").mkdir(parents=True)
        (job / "source" / f"frame_0000{ext}").write_bytes(b"x")
        (job / "source" / "frame_0009.png").write_bytes(b"stale")
        (job / "manifest.json").write_text(json.dumps(
            {"fps": 12, "frames": 1,
             "exports": {"output_mode": "sequence",
                         "image_format": fmt}}))
        r = desktop_api.job_frames(str(job))
        # Declared format wins; stale PNG of another job never mixes.
        assert [os.path.basename(f) for f in r["frames"]] == \
            [f"frame_0000{ext}"]
        assert r["video"] is None and r["fps"] == 12
    vjob = tmp_path / "vjob"
    vjob.mkdir()
    (vjob / "source.mp4").write_bytes(b"x")
    (vjob / "manifest.json").write_text(json.dumps(
        {"fps": 30, "frames": 42,
         "exports": {"output_mode": "video"}}))
    r = desktop_api.job_frames(str(vjob))
    assert r["frames"] == [] and r["video"].endswith("source.mp4")
    assert r["count"] == 42 and r["output_mode"] == "video"
