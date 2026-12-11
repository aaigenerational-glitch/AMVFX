"""Recent-jobs availability truth (v0.180.0).

annotate_history only checked that manifest.json existed, so a
corrupt/truncated manifest, an empty manifest, or a job whose pass
files were deleted still read "available" and offered Open in
Relight / Stage & Looks, which then failed confusingly. A job with
some (non-source) passes deleted opened with no warning at all.
Run: python -m pytest tests/test_history_availability_truth.py
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from amvfx import history  # noqa: E402


def _job(tmp_path, name, manifest, files=()):
    job = tmp_path / name
    job.mkdir()
    if manifest is not None:
        text = manifest if isinstance(manifest, str) else json.dumps(manifest)
        (job / "manifest.json").write_text(text)
    for rel in files:
        path = job / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x")
    return str(job)


def _row(job):
    return history.annotate_history([{"output": job}])[0]


def test_corrupt_or_empty_manifest_not_available(tmp_path):
    for name, manifest in [("corrupt", "{not json"), ("empty", "{}"),
                           ("list", "[]"), ("nopasses", {"frames": 3})]:
        row = _row(_job(tmp_path, name, manifest,
                        ["source/frame_0000.png"]))
        assert row["available"] is False, name
        assert row["manifest_valid"] is False, name
        assert row["status"] == "manifest_corrupt", name


def test_deleted_pass_files_not_available(tmp_path):
    row = _row(_job(tmp_path, "gone",
                    {"passes": ["source", "alpha"], "frames": 3}))
    assert row["available"] is False
    assert row["status"] == "passes_missing"
    assert row["missing_passes"] == ["source", "alpha"]
    assert row["source_present"] is False


def test_partial_job_available_but_names_missing(tmp_path):
    row = _row(_job(tmp_path, "partial",
                    {"passes": ["source", "alpha", "depth"], "frames": 1},
                    ["source/frame_0000.png"]))
    assert row["available"] is True
    assert row["status"] == "partial"
    assert row["missing_passes"] == ["alpha", "depth"]
    assert row["source_present"] is True


def test_complete_sequence_video_and_exr_jobs_available(tmp_path):
    seq = _row(_job(tmp_path, "seq",
                    {"passes": ["source", "alpha"], "frames": 1},
                    ["source/frame_0000.png", "alpha/frame_0000.png"]))
    assert seq["available"] is True and seq["status"] == "available"
    assert seq["missing_passes"] == []
    vid = _row(_job(tmp_path, "vid",
                    {"passes": ["source", "alpha"], "frames": 9,
                     "exports": {"output_mode": "video"}},
                    ["source.mp4", "alpha.mp4"]))
    assert vid["available"] is True and vid["missing_passes"] == []
    exr = _row(_job(tmp_path, "exrjob",
                    {"passes": ["source", "alpha"], "frames": 2,
                     "exports": {"output_mode": "exr"}},
                    ["exr/frame_0000.exr", "exr/frame_0001.exr"]))
    assert exr["available"] is True and exr["missing_passes"] == []


def test_zero_byte_and_traversal_passes_do_not_count(tmp_path):
    job = _job(tmp_path, "zero",
               {"passes": ["source", "../outside"], "frames": 1})
    folder = tmp_path / "zero" / "source"
    folder.mkdir()
    (folder / "frame_0000.png").write_bytes(b"")
    (tmp_path / "outside").mkdir()
    (tmp_path / "outside" / "frame_0000.png").write_bytes(b"x")
    row = _row(job)
    assert row["available"] is False
    assert row["missing_passes"] == ["source", "../outside"]


def test_folder_and_manifest_missing_statuses(tmp_path):
    gone = _row(str(tmp_path / "gone"))
    assert gone["status"] == "folder_missing"
    assert gone["available"] is False and gone["missing_passes"] == []
    bare = _row(_job(tmp_path, "bare", None, ["source/frame_0000.png"]))
    assert bare["status"] == "manifest_missing"
    assert bare["available"] is False


def test_desktop_pill_names_the_state():
    app_js = open(os.path.join(ROOT, "desktop/renderer/app.js")).read()
    for text in ("manifest corrupt", "pass files missing",
                 "missing: ", "e.missing_passes", "e.status"):
        assert text in app_js, text
