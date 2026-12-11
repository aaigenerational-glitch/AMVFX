"""Resume manifest-consistency truth (v0.177.0).

check_resume verified the request fingerprint and then trusted the
manifest's own claims about what it produced: a manifest listing only
a subset of the requested passes (or a different output mode, or
video files pointing outside the job folder) resumed as "identical
job already complete" while requested outputs were absent. A
requested EXR companion that was never written (OpenEXR missing at
generate time) also resumed forever, so installing OpenEXR and
re-running never produced it. Corrupt manifest shapes (exports as a
string, passes as a string) crashed instead of regenerating.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from amvfx import pipeline  # noqa: E402


def _fp(**over):
    fp = {"input": {"name": "c.mp4", "size": 1, "mtime_ns": 2},
          "passes": ["source", "alpha"], "output_mode": "sequence",
          "image_format": "png", "exr_companion": False,
          "video_container": "mp4", "max_frames": 0,
          "start_frame": 0, "end_frame": 0}
    fp.update(over)
    return fp


def _job(tmp_path, manifest, files=()):
    out = str(tmp_path / "job")
    os.makedirs(out, exist_ok=True)
    json.dump(manifest, open(os.path.join(out, "manifest.json"), "w"))
    for rel in files:
        full = os.path.join(out, rel)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        open(full, "wb").write(b"x")
    return out


def _seq_manifest(fp, **over):
    m = {"frames": 1, "passes": ["source", "alpha"], "request": fp,
         "exports": {"output_mode": "sequence", "image_format": "png",
                     "multilayer_exr": False, "video_files": []}}
    m.update(over)
    return m


def test_subset_of_requested_passes_does_not_resume(tmp_path):
    fp = _fp()
    m = _seq_manifest(fp, passes=["source"])
    out = _job(tmp_path, m, ["source/frame_0000.png"])
    hit, reason = pipeline.check_resume(out, fp)
    assert hit is None and "alpha" in reason


def test_output_mode_mismatch_does_not_resume(tmp_path):
    fp = _fp(output_mode="video")
    out = _job(tmp_path, _seq_manifest(fp),
               ["source/frame_0000.png", "alpha/frame_0000.png"])
    hit, reason = pipeline.check_resume(out, fp)
    assert hit is None and "output mode" in reason


def test_missing_exr_companion_does_not_resume(tmp_path):
    fp = _fp(exr_companion=True)
    out = _job(tmp_path, _seq_manifest(fp),
               ["source/frame_0000.png", "alpha/frame_0000.png"])
    hit, reason = pipeline.check_resume(out, fp)
    assert hit is None and "EXR companion" in reason
    # Once the companion exists and is claimed, resume hits again.
    m = _seq_manifest(fp)
    m["exports"]["multilayer_exr"] = True
    out = _job(tmp_path, m, ["source/frame_0000.png",
                             "alpha/frame_0000.png",
                             "exr/frame_0000.exr"])
    hit, _reason = pipeline.check_resume(out, fp)
    assert hit is not None


def test_video_files_outside_job_do_not_resume(tmp_path):
    fp = _fp(output_mode="video")
    outside = tmp_path / "elsewhere.mp4"
    outside.write_bytes(b"x")
    m = {"frames": 3, "passes": ["source", "alpha"], "request": fp,
         "exports": {"output_mode": "video", "multilayer_exr": False,
                     "video_files": ["../elsewhere.mp4", "alpha.mp4"]}}
    out = _job(tmp_path, m, ["alpha.mp4"])
    hit, reason = pipeline.check_resume(out, fp)
    assert hit is None and "source.mp4" in reason


def test_corrupt_manifest_shapes_regenerate_not_crash(tmp_path):
    fp = _fp()
    for manifest in (
            _seq_manifest(fp, passes="source"),
            _seq_manifest(fp, exports="sequence"),
            _seq_manifest(fp, passes=["source", "source", "alpha"]),
            _seq_manifest(fp, passes=["source", "../evil"]),
    ):
        out = _job(tmp_path, manifest, ["source/frame_0000.png"])
        hit, reason = pipeline.check_resume(out, fp)
        assert hit is None and reason


def test_all_missing_files_named_in_reason(tmp_path):
    fp = _fp()
    out = _job(tmp_path, _seq_manifest(fp), [])
    hit, reason = pipeline.check_resume(out, fp)
    assert hit is None
    assert "source/frame_0000.png" in reason
    assert "alpha/frame_0000.png" in reason
    assert "2 missing" in reason


def test_frames_past_requested_cap_do_not_resume(tmp_path):
    fp = _fp(max_frames=2)
    m = _seq_manifest(fp, frames=5)
    files = [f"{p}/frame_{i:04d}.png" for p in ("source", "alpha")
             for i in range(5)]
    out = _job(tmp_path, m, files)
    hit, reason = pipeline.check_resume(out, fp)
    assert hit is None and "frames" in reason
