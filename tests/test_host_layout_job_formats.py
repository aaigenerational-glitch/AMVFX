"""Fusion/Nuke layouts must read every Generate output mode.

Regression: host_layout only globbed frame_*.png/.exr, so a JPEG or
TIFF sequence job, a per-pass video job (MP4/MOV/MKV/WebM) and a
relit movie produced an empty layout (or silently dropped passes)
even though Generate/Relight had published them.
"""
import json
import os

from amvfx import host_layout, output_module


def _frames(job, name, ext, count=3, skip=()):
    d = job / name
    d.mkdir(parents=True, exist_ok=True)
    for i in range(count):
        if i not in skip:
            (d / f"frame_{i:04d}{ext}").write_bytes(b"x")


def _manifest(job, mode, passes, frames=3, **exports):
    job.mkdir(parents=True, exist_ok=True)
    base = {"output_mode": mode, "exr_companion": False,
            "multilayer_exr": False}
    base.update(exports)
    (job / "manifest.json").write_text(json.dumps(
        {"passes": passes, "frames": frames, "fps": 24,
         "exports": base}))


def test_jpeg_sequence_job_and_stale_png_ignored(tmp_path):
    job = tmp_path / "job"
    _manifest(job, "sequence", ["source", "alpha"],
              image_format="jpeg")
    _frames(job, "source", ".jpg")
    _frames(job, "alpha", ".jpg")
    _frames(job, "source", ".png", count=9)  # stale, not declared
    plan = host_layout.layout_plan(str(job))
    assert [p["name"] for p in plan["passes"]] == ["source", "alpha"]
    assert all(p["pattern"].endswith("frame_%04d.jpg")
               for p in plan["passes"])
    assert all(p["frames"] == 3 for p in plan["passes"])
    assert "frame_%04d.jpg" in host_layout.fusion_setting(str(job))
    assert host_layout.nuke_script(str(job)).count("Read {") == 2


def test_tiff_sequence_without_manifest(tmp_path):
    job = tmp_path / "job"
    _frames(job, "depth", ".tif", count=2)
    passes = host_layout.job_passes(str(job))
    assert passes[0][0] == "depth"
    assert passes[0][1].endswith("frame_%04d.tif")
    assert passes[0][2] == 2


def test_video_job_declared_files_only(tmp_path):
    job = tmp_path / "job"
    _manifest(job, "video", ["source", "alpha", "depth"],
              video_container="mov",
              video_files=["source.mov", "alpha.mov", "depth.mov",
                           "../escape.mov", "bogus.mov"])
    (job / "source.mov").write_bytes(b"x")
    (job / "alpha.mov").write_bytes(b"x")
    (job / "depth.mp4").write_bytes(b"x")  # stale container
    plan = host_layout.layout_plan(str(job))
    assert [p["name"] for p in plan["passes"]] == ["source", "alpha"]
    assert plan["missing"] == ["depth"]
    assert all(p["kind"] == "video" and p["frames"] == 3
               for p in plan["passes"])
    nuke = host_layout.nuke_script(str(job))
    assert "source.mov" in nuke and "depth" not in nuke
    assert "last 2" in nuke


def test_video_job_without_manifest_and_relit_movie(tmp_path):
    job = tmp_path / "job"
    job.mkdir()
    (job / "source.webm").write_bytes(b"x")
    (job / "relit.mkv").write_bytes(b"x")
    plan = host_layout.layout_plan(str(job))
    assert [p["name"] for p in plan["passes"]] == ["source", "relit"]
    # Frame count unknown without a manifest: Nuke must not invent it.
    assert "last " not in host_layout.nuke_script(str(job))


def test_exr_primary_and_companion(tmp_path):
    job = tmp_path / "job"
    _manifest(job, "exr", ["source", "alpha"], multilayer_exr=True)
    _frames(job, "exr", ".exr")
    plan = host_layout.layout_plan(str(job))
    assert [p["name"] for p in plan["passes"]] == ["exr"]
    assert plan["passes"][0]["pattern"].endswith("exr/frame_%04d.exr")


def test_relit_sequence_format_from_settings(tmp_path):
    job = tmp_path / "job"
    _manifest(job, "sequence", ["source"], image_format="png")
    _frames(job, "source", ".png")
    _frames(job, "relit", ".tif", count=2)
    _frames(job, "relit", ".png", count=7)  # stale relit format
    (job / "relight_settings.json").write_text(json.dumps(
        {"output_mode": "sequence", "image_format": "tiff",
         "frames": 2}))
    plan = host_layout.layout_plan(str(job))
    relit = [p for p in plan["passes"] if p["name"] == "relit"][0]
    assert relit["pattern"].endswith("frame_%04d.tif")
    assert relit["frames"] == 2


def test_sequence_gap_and_empty_frame_warned(tmp_path):
    job = tmp_path / "job"
    _manifest(job, "sequence", ["source"], frames=4,
              image_format="png")
    _frames(job, "source", ".png", count=4, skip=(2,))
    (job / "source" / "frame_0001.png").write_bytes(b"")
    plan = host_layout.layout_plan(str(job))
    assert plan["passes"][0]["first"] == 0
    assert plan["passes"][0]["last"] == 3
    assert any("gap" in w for w in plan["warnings"])
    assert any("empty" in w for w in plan["warnings"])
    nuke = host_layout.nuke_script(str(job))
    assert "first 0" in nuke and "last 3" in nuke


def test_corrupt_manifest_falls_back_to_disk(tmp_path):
    job = tmp_path / "job"
    _frames(job, "alpha", ".jpg", count=2)
    (job / "manifest.json").write_text("{not json")
    assert host_layout.job_passes(str(job))[0][0] == "alpha"


def test_format_tables_pinned_to_output_module():
    assert set(host_layout.SEQUENCE_EXTS) == {
        spec["ext"] for spec in output_module.IMAGE_SPECS.values()}
    assert set(host_layout.VIDEO_EXTS) == {
        "." + c for c in output_module.CONTAINER_CODECS}


def test_no_passes_error_names_missing_declared(tmp_path):
    job = tmp_path / "job"
    _manifest(job, "video", ["source"], video_container="mp4",
              video_files=["source.mp4"])
    try:
        host_layout.fusion_setting(str(job))
        raise AssertionError("must raise")
    except ValueError as exc:
        assert "source" in str(exc)
