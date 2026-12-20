"""DaVinci Resolve importer job-format parity (v0.146.0).

The Resolve script only ever looked for frame_*.png sequences, so a
job the Output Module wrote as JPEG/TIFF sequences or per-pass
MP4/MOV/MKV/WebM movies imported nothing ("no pass sequences"), a
relit movie was invisible, and frame_10000 sorted before frame_9999.
It is now manifest-driven like the AE panels / Blender add-on, with
filesystem fallback, stale-format rejection, named missing passes,
sequence gap/empty-first-frame warnings, and a guarded Resolve API
path (no project, existing bin reuse, partial-import reporting).

The script ships standalone (no amvfx import inside Resolve), so its
format tables are duplicated there and pinned to the engine's here.
Real Resolve execution still needs John's machine.
"""
import importlib.util
import json
import os
import sys
import types

import pytest

from amvfx import io_utils

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load():
    spec = importlib.util.spec_from_file_location(
        "amvfx_resolve_formats",
        os.path.join(ROOT, "DaVinci", "AMVFX_Resolve.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def davinci():
    return load()


def write(path, data=b"x"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


def manifest(job, mode, passes, **exports):
    exports["output_mode"] = mode
    write(os.path.join(job, "manifest.json"),
          json.dumps({"passes": passes, "exports": exports}).encode())


def test_format_tables_pinned_to_engine(davinci):
    assert davinci.IMAGE_FORMATS == io_utils.IMAGE_FORMATS
    assert davinci.VIDEO_CONTAINERS == io_utils.VIDEO_CONTAINERS


def test_jpeg_sequence_job_imports(davinci, tmp_path):
    job = str(tmp_path / "job")
    for name in ("source", "alpha"):
        for i in range(3):
            write(f"{job}/{name}/frame_{i:04d}.jpg")
    manifest(job, "sequence", ["source", "alpha"], image_format="jpeg")
    plan = davinci.job_import_plan(job)
    assert [(n, k, c) for n, _p, k, c in plan["items"]] == [
        ("source", "sequence", 3), ("alpha", "sequence", 3)]
    assert plan["problems"] == []


def test_tiff_and_stale_png_cannot_substitute(davinci, tmp_path):
    job = str(tmp_path / "job")
    write(f"{job}/source/frame_0000.tif")
    write(f"{job}/alpha/frame_0000.png")  # stale, wrong format
    manifest(job, "sequence", ["source", "alpha"], image_format="tiff")
    plan = davinci.job_import_plan(job)
    assert [n for n, _p, _k, _c in plan["items"]] == ["source"]
    assert any(p.startswith("alpha:") for p in plan["problems"])


def test_video_job_exact_files_and_traversal_rejected(davinci, tmp_path):
    job = str(tmp_path / "job")
    write(f"{job}/source.mov")
    write(f"{job}/alpha.mov")
    write(f"{job}/depth.mp4")  # stale container, not declared
    manifest(job, "video", ["source", "alpha", "depth"],
             video_container="mov",
             video_files=["source.mov", "alpha.mov", "../evil.mov"])
    plan = davinci.job_import_plan(job)
    assert [(n, k) for n, _p, k, _c in plan["items"]] == [
        ("source", "video"), ("alpha", "video")]
    assert any("evil" in p for p in plan["problems"])
    assert any(p.startswith("depth:") for p in plan["problems"])


def test_video_job_without_file_list_uses_container(davinci, tmp_path):
    job = str(tmp_path / "job")
    write(f"{job}/source.webm")
    write(f"{job}/source.mp4")  # stale
    manifest(job, "video", ["source"], video_container="webm")
    items = davinci.job_sequences(job)
    assert items == [("source", os.path.join(job, "source.webm"))]


def test_exr_primary_and_companion(davinci, tmp_path):
    job = str(tmp_path / "job")
    write(f"{job}/exr/frame_0000.exr")
    write(f"{job}/exr/frame_0001.exr")
    manifest(job, "exr", ["source", "alpha"], multilayer_exr=True)
    plan = davinci.job_import_plan(job)
    assert [(n, k, c) for n, _p, k, c in plan["items"]] == [
        ("exr", "exr", 2)]

    write(f"{job}/source/frame_0000.png")
    manifest(job, "sequence", ["source"], image_format="png",
             multilayer_exr=True)
    names = [n for n, _p, _k, _c in davinci.job_import_plan(job)["items"]]
    assert names == ["source", "exr"]


def test_exr_declared_but_missing_is_named(davinci, tmp_path):
    job = str(tmp_path / "job")
    os.makedirs(job)
    manifest(job, "exr", ["source"], multilayer_exr=True)
    plan = davinci.job_import_plan(job)
    assert plan["items"] == []
    assert any(p.startswith("exr:") for p in plan["problems"])


def test_relit_movie_and_sequence_from_record(davinci, tmp_path):
    job = str(tmp_path / "job")
    write(f"{job}/source/frame_0000.png")
    write(f"{job}/relit.mov")
    write(f"{job}/relit/frame_0000.png")  # stale sequence
    manifest(job, "sequence", ["source"], image_format="png")
    write(f"{job}/relight_settings.json", json.dumps(
        {"output_mode": "video", "video_container": "mov"}).encode())
    items = davinci.job_sequences(job)
    assert ("relit", os.path.join(job, "relit.mov")) in items

    os.remove(f"{job}/relit.mov")
    write(f"{job}/relight_settings.json", json.dumps(
        {"output_mode": "video", "video_container": "mov"}).encode())
    plan = davinci.job_import_plan(job)
    assert "relit" not in [n for n, _p, _k, _c in plan["items"]]
    assert any(p.startswith("relit:") for p in plan["problems"])


def test_legacy_job_filesystem_fallback(davinci, tmp_path):
    job = str(tmp_path / "job")
    write(f"{job}/source/frame_0000.jpg")
    write(f"{job}/source/frame_0001.jpg")
    write(f"{job}/source/frame_0000.png")  # fewer frames: jpg wins
    write(f"{job}/depth.mkv")
    write(f"{job}/relit.mp4")
    items = dict(davinci.job_sequences(job))
    assert items["source"].endswith("frame_0000.jpg")
    assert items["depth"].endswith("depth.mkv")
    assert items["relit"].endswith("relit.mp4")


def test_corrupt_manifest_degrades(davinci, tmp_path):
    job = str(tmp_path / "job")
    write(f"{job}/alpha/frame_0000.tif")
    write(f"{job}/manifest.json", b"{not json")
    assert [n for n, _p in davinci.job_sequences(job)] == ["alpha"]


def test_natural_order_gaps_and_empty_first_frame(davinci, tmp_path):
    job = str(tmp_path / "job")
    for i in (9998, 9999, 10000, 10002):
        write(f"{job}/source/frame_{i:04d}.png")
    write(f"{job}/alpha/frame_0000.png", b"")
    write(f"{job}/alpha/frame_0001.png")
    plan = davinci.job_import_plan(job)
    source = [it for it in plan["items"] if it[0] == "source"][0]
    assert source[1].endswith("frame_9998.png") and source[3] == 4
    assert "alpha" not in [n for n, _p, _k, _c in plan["items"]]
    assert any("10001" in p for p in plan["problems"])
    assert any("alpha" in p and "empty" in p for p in plan["problems"])


def test_main_dry_run_and_missing_folder(davinci, tmp_path, capsys):
    job = str(tmp_path / "my job")
    write(f"{job}/depth.mov")
    assert davinci.main(job + "/") == 0
    out = capsys.readouterr().out
    assert "AMVFX_my job" in out and "depth (video)" in out
    assert davinci.main(str(tmp_path / "nope")) == 1
    assert "not found" in capsys.readouterr().out


class _Folder:
    def __init__(self, name):
        self._name = name
        self.subfolders = []

    def GetName(self):
        return self._name

    def GetSubFolderList(self):
        return self.subfolders


class _Pool:
    def __init__(self, existing=(), import_count=None):
        self.root = _Folder("root")
        self.existing = [_Folder(n) for n in existing]
        self.root.subfolders = self.existing
        self.import_count = import_count
        self.current = None
        self.added = []

    def GetRootFolder(self):
        return self.root

    def AddSubFolder(self, _root, name):
        self.added.append(name)
        folder = _Folder(name)
        self.existing.append(folder)
        return folder

    def SetCurrentFolder(self, folder):
        self.current = folder

    def ImportMedia(self, paths):
        n = len(paths) if self.import_count is None else self.import_count
        return [object()] * n


def fake_resolve(monkeypatch, pool, project=True):
    proj = types.SimpleNamespace(GetMediaPool=lambda: pool) \
        if project else None
    resolve = types.SimpleNamespace(
        GetProjectManager=lambda: types.SimpleNamespace(
            GetCurrentProject=lambda: proj))
    module = types.ModuleType("DaVinciResolveScript")
    module.scriptapp = lambda _name: resolve
    monkeypatch.setitem(sys.modules, "DaVinciResolveScript", module)


def test_resolve_reuses_existing_bin(davinci, tmp_path, monkeypatch, capsys):
    job = str(tmp_path / "job")
    write(f"{job}/source.mov")
    pool = _Pool(existing=[davinci.bin_name(job)])
    fake_resolve(monkeypatch, pool)
    assert davinci.main(job) == 0
    assert pool.added == []  # reused, not duplicated
    assert pool.current.GetName() == davinci.bin_name(job)
    assert "imported 1/1" in capsys.readouterr().out


def test_resolve_no_project_and_partial_import(davinci, tmp_path,
                                                 monkeypatch, capsys):
    job = str(tmp_path / "job")
    write(f"{job}/source.mov")
    write(f"{job}/alpha.mov")
    fake_resolve(monkeypatch, _Pool(), project=False)
    assert davinci.main(job) == 1
    assert "no project is open" in capsys.readouterr().out

    fake_resolve(monkeypatch, _Pool(import_count=1))
    assert davinci.main(job) == 1
    out = capsys.readouterr().out
    assert "imported 1/2" in out and "fewer clips" in out
