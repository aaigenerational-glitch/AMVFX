"""Generate resume/cache (v0.122.0).

Regression: an identical re-run into the same "<clip>_amvfx" folder
re-burned the full model generate (and desktop re-checked model
installs) even when a complete job already sat there, and the
manifest recorded only the input basename, so two different clips
sharing a name were indistinguishable. Now the manifest stores a
request fingerprint (input size+mtime + every output-deciding
setting); a re-run reuses the job only if the fingerprint matches
exactly AND every claimed file exists non-empty. Partial jobs,
changed settings/input, and pre-fingerprint manifests regenerate
with the reason named.
"""
import json
import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from amvfx import io_utils, pipeline  # noqa: E402


def _still(tmp_path, name="clip.png", value=0.2):
    path = str(tmp_path / name)
    img = np.zeros((16, 16, 3), dtype=np.float32)
    img[:, :, 1] = 0.9  # green screen for the chroma backend
    img[4:12, 4:12] = value
    io_utils.save_png(path, img)
    return path


def _run(src, out, **kw):
    kw.setdefault("passes", ["source", "alpha"])
    kw.setdefault("alpha_backend", "chroma")
    return pipeline.run(src, out, **kw)


def test_identical_rerun_resumes_without_generate(tmp_path, monkeypatch):
    src = _still(tmp_path)
    out = str(tmp_path / "clip_amvfx")
    first = _run(src, out)
    assert first["resumed"] is False
    assert first["request"]["input"]["size"] == os.path.getsize(src)

    def boom(*a, **k):
        raise AssertionError("generate must not run on a resume hit")
    monkeypatch.setattr(pipeline, "generate", boom)
    msgs = []
    second = _run(src, out, progress=lambda m, f=None: msgs.append(m))
    assert second["resumed"] is True
    assert "already complete" in second["resume_reason"]
    assert any("skipping generate" in m for m in msgs)


def test_changed_setting_or_input_regenerates(tmp_path):
    src = _still(tmp_path)
    out = str(tmp_path / "clip_amvfx")
    _run(src, out)
    msgs = []
    changed = _run(src, out, key_similarity=0.4,
                   progress=lambda m, f=None: msgs.append(m))
    assert changed["resumed"] is False
    assert any("key_similarity" in m and "regenerating" in m
               for m in msgs)
    # Same basename, different file (size/mtime differ): no resume.
    other_dir = tmp_path / "elsewhere"
    other_dir.mkdir()
    other = _still(other_dir, value=0.8)
    assert _run(other, out, key_similarity=0.4)["resumed"] is False


def test_partial_job_regenerates_and_restores(tmp_path):
    src = _still(tmp_path)
    out = str(tmp_path / "clip_amvfx")
    _run(src, out)
    os.unlink(os.path.join(out, "alpha", "frame_0000.png"))
    msgs = []
    again = _run(src, out, progress=lambda m, f=None: msgs.append(m))
    assert again["resumed"] is False
    assert any("incomplete (missing alpha/frame_0000.png)" in m
               for m in msgs)
    assert os.path.getsize(
        os.path.join(out, "alpha", "frame_0000.png")) > 0
    # Zero-byte truncation is also incomplete, never resumed.
    open(os.path.join(out, "source", "frame_0000.png"), "wb").close()
    assert _run(src, out)["resumed"] is False


def test_no_resume_and_old_manifest_regenerate(tmp_path):
    src = _still(tmp_path)
    out = str(tmp_path / "clip_amvfx")
    _run(src, out)
    assert _run(src, out, resume=False)["resumed"] is False
    with pytest.raises(ValueError, match="resume must be"):
        _run(src, out, resume="yes")
    # Pre-fingerprint manifest: settings unverifiable -> regenerate.
    mpath = os.path.join(out, "manifest.json")
    manifest = json.load(open(mpath))
    del manifest["request"]
    json.dump(manifest, open(mpath, "w"))
    msgs = []
    _run(src, out, progress=lambda m, f=None: msgs.append(m))
    assert any("predates resume fingerprints" in m for m in msgs)


def test_check_resume_video_mode_completeness(tmp_path):
    out = str(tmp_path / "job")
    os.makedirs(out)
    fp = {"input": {"name": "c.mp4", "size": 1, "mtime_ns": 2}}
    manifest = {"frames": 3, "passes": ["source", "depth"],
                "request": fp,
                "exports": {"output_mode": "video",
                            "video_files": ["source.mp4"]}}
    # Real 3-frame movies: resume now decode-probes pass movies
    # (v0.218.0), so 1-byte placeholder files read as corrupt.
    import cv2
    def _movie(name):
        writer = cv2.VideoWriter(
            os.path.join(out, name),
            cv2.VideoWriter_fourcc(*"mp4v"), 24, (16, 16))
        assert writer.isOpened()
        for _ in range(3):
            writer.write(np.zeros((16, 16, 3), dtype=np.uint8))
        writer.release()
    json.dump(manifest, open(os.path.join(out, "manifest.json"), "w"))
    _movie("source.mp4")
    hit, reason = pipeline.check_resume(out, fp)
    assert hit is None and "1/2 pass movies" in reason
    manifest["exports"]["video_files"].append("depth.mp4")
    json.dump(manifest, open(os.path.join(out, "manifest.json"), "w"))
    _movie("depth.mp4")
    hit, reason = pipeline.check_resume(out, fp)
    assert hit is not None and "2 files verified" in reason
