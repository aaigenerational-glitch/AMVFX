"""Desktop Anime Relight job-load truth.

Regressions: switching the Relight job left the previous job's relit
overlay on screen (loadSequence never hid it, and a failed/empty/EXR
job load silently kept the old clip playing while the job path pointed
elsewhere); a live-relight response for the old job/frame could land
after a switch; and job_frames fell back to stale other-format frames
when the manifest-declared sequence was gone, so the player previewed
frames the relighter would not use.
"""
import json
import os

from amvfx import desktop_api

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JS = open(os.path.join(ROOT, "desktop/renderer/app.js")).read()


def _job(tmp_path, exports, files):
    (tmp_path / "manifest.json").write_text(json.dumps(
        {"fps": 24, "frames": 2, "exports": exports}))
    for rel in files:
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"x")
    return str(tmp_path)


def test_declared_sequence_missing_stale_format_never_substitutes(tmp_path):
    job = _job(tmp_path,
               {"output_mode": "sequence", "image_format": "png"},
               ["source/frame_0000.jpg", "source/frame_0001.jpg"])
    r = desktop_api.job_frames(job)
    assert r["frames"] == [] and r["video"] is None
    assert r["kind"] == "none"
    assert "PNG" in r["warning"] and "stale" in r["warning"]


def test_declared_sequence_reports_kind_and_format(tmp_path):
    job = _job(tmp_path,
               {"output_mode": "sequence", "image_format": "jpeg"},
               ["source/frame_0000.jpg", "source/frame_0001.jpg",
                "source/frame_0000.png"])
    r = desktop_api.job_frames(job)
    assert r["kind"] == "sequence" and r["format"] == "jpeg"
    assert len(r["frames"]) == 2
    assert all(f.endswith(".jpg") for f in r["frames"])
    assert r["warning"] is None


def test_video_job_reports_kind_and_container(tmp_path):
    job = _job(tmp_path,
               {"output_mode": "video", "video_container": "mov"},
               ["source.mov", "source.mp4"])
    r = desktop_api.job_frames(job)
    assert r["kind"] == "video" and r["format"] == "mov"
    assert r["video"].endswith("source.mov") and r["count"] == 2


def test_exr_primary_job_is_named_not_empty(tmp_path):
    job = _job(tmp_path, {"output_mode": "exr"},
               ["exr/frame_0000.exr", "exr/frame_0001.exr"])
    r = desktop_api.job_frames(job)
    assert r["kind"] == "exr" and r["format"] == "exr"
    assert r["count"] == 2 and r["frames"] == [] and r["video"] is None
    assert "EXR" in r["warning"]


def test_missing_job_dir_is_none_with_warning(tmp_path):
    r = desktop_api.job_frames(str(tmp_path / "nope"))
    assert r["kind"] == "none" and r["warning"]


def test_legacy_job_without_manifest_still_loads(tmp_path):
    (tmp_path / "source").mkdir()
    (tmp_path / "source" / "frame_0000.png").write_bytes(b"x")
    r = desktop_api.job_frames(str(tmp_path))
    assert r["kind"] == "sequence" and len(r["frames"]) == 1


