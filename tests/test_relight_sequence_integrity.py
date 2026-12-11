"""v0.127.0: Relight/player sequence integrity.

Corrupt sequence frames were silently skipped (source/pass
misalignment + renumbered output, no warning), pass-length
mismatches were silent, frame_10000 sorted before frame_9999, a
corrupt manifest 500'd the player, and frame=inf raised
OverflowError past the API's clean-400 handler."""
import json
import os

import cv2
import numpy as np
import pytest

from amvfx import desktop_api, relight


def _job(tmp_path, spec, corrupt=()):
    job = tmp_path / "job"
    for name, n in spec.items():
        folder = job / name
        folder.mkdir(parents=True)
        for i in range(n):
            path = folder / f"frame_{i:04d}.png"
            if (name, i) in corrupt:
                path.write_bytes(b"not a png")
            else:
                cv2.imwrite(str(path),
                            np.full((8, 8, 3), 40 + i * 40, np.uint8))
    return str(job)


def test_natural_sort_past_9999(tmp_path):
    job = tmp_path / "job"
    (job / "source").mkdir(parents=True)
    for i in (9998, 9999, 10000, 10001):
        cv2.imwrite(str(job / "source" / f"frame_{i:04d}.png"),
                    np.zeros((4, 4, 3), np.uint8))
    names = [os.path.basename(p)
             for p in relight._seq_files(str(job), "source")]
    assert names == ["frame_9998.png", "frame_9999.png",
                     "frame_10000.png", "frame_10001.png"]
    frames = desktop_api.job_frames(str(job))["frames"]
    assert [os.path.basename(f) for f in frames] == names


def test_corrupt_source_frame_held_not_skipped(tmp_path):
    job = _job(tmp_path, {"source": 3, "alpha": 3},
               corrupt={("source", 1)})
    rec = relight.relight_job(job)
    assert rec["frames"] == 3  # slot preserved, not renumbered to 2
    assert sorted(os.listdir(os.path.join(job, "relit"))) == [
        "frame_0000.png", "frame_0001.png", "frame_0002.png"]
    assert any("source frame 1 unreadable" in w
               for w in rec["warnings"])
    assert rec["integrity"]["corrupt_frames"][0]["pass"] == "source"
    assert rec["integrity"]["corrupt_frames"][0]["index"] == 1


def test_corrupt_first_source_frame_fails_naming_file(tmp_path):
    job = _job(tmp_path, {"source": 2}, corrupt={("source", 0)})
    with pytest.raises(RuntimeError, match="frame_0000"):
        relight.relight_job(job)


def test_corrupt_pass_frame_held_and_warned(tmp_path):
    job = _job(tmp_path, {"source": 3, "alpha": 3},
               corrupt={("alpha", 2)})
    rec = relight.relight_job(job)
    assert rec["frames"] == 3
    assert any("alpha frame 2 unreadable" in w and "held" in w
               for w in rec["warnings"])


def test_pass_length_mismatch_warned_both_ways(tmp_path):
    job = _job(tmp_path, {"source": 4, "alpha": 2, "depth": 6})
    rec = relight.relight_job(job)
    assert rec["frames"] == 4
    assert any("alpha pass has 2" in w and "held" in w
               for w in rec["warnings"])
    assert any("depth pass has 6" in w and "ignored" in w
               for w in rec["warnings"])
    assert rec["integrity"]["pass_frame_counts"]["alpha"] == 2


def test_clean_job_has_no_integrity_warnings(tmp_path):
    job = _job(tmp_path, {"source": 2, "alpha": 2})
    rec = relight.relight_job(job)
    assert rec["warnings"] == []
    assert rec["integrity"]["corrupt_frames"] == []


@pytest.mark.parametrize("payload", [
    "[1, 2]", '"png"', '{"exports": "png", "fps": true,'
    ' "frames": -5}', '{"exports": {"image_format": 3}}'])
def test_job_frames_survives_corrupt_manifest(tmp_path, payload):
    (tmp_path / "manifest.json").write_text(payload)
    (tmp_path / "source.mp4").write_bytes(b"x")
    info = desktop_api.job_frames(str(tmp_path))
    assert info["fps"] == 24.0
    assert info["count"] >= 0


@pytest.mark.parametrize("bad", [float("inf"), float("-inf"),
                                 float("nan"), 3.5, True, "3.5", [3]])
def test_frame_index_rejects_nonsense_cleanly(bad):
    with pytest.raises(ValueError, match="bad frame index"):
        desktop_api._frame_index({"frame": bad})
    code, payload = desktop_api.handle(
        "POST", "/api/relight-frame",
        {"job_dir": "/nonexistent", "frame": bad})
    assert code == 400 and "bad frame index" in payload["error"]


def test_frame_index_accepts_text_and_missing():
    assert desktop_api._frame_index({"frame": "3"}) == 3
    assert desktop_api._frame_index({}) == 0
    assert desktop_api._frame_index({"frame": -2}) == -2  # clamped later
