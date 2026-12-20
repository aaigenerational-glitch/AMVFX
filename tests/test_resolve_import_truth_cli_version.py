"""Resolve import truth + CLI --version (v0.226.0, host audit #12).

Resolve: plan problems (declared passes missing/broken) printed as
warnings but main() returned 0 — dry-run included — so a caller
could chain on a hollow import. FPS was zipped onto ImportMedia's
returned clips by position, so a reordered return set the sequence
rate on a movie and left the sequence at Resolve's default. Bin
dedupe lowercased paths (different-case paths merged) and keyed on
bare stems (source.mov deduped source.mp4); the gap check
materialised range(first, last), hanging on a sparse
frame_100000000; and the bin was the bare job basename, merging
same-named jobs from different parents into one bin.

CLI: python -m amvfx --version exited 2 demanding input/-o,
because cli.main checked the argv parameter (None from __main__)
before resolving sys.argv.

Real Resolve execution still needs John's machine; the Resolve API
is stubbed to its documented shape.
"""
import importlib.util
import json
import os
import subprocess
import sys
import types

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load():
    spec = importlib.util.spec_from_file_location(
        "amvfx_resolve_truth226",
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


def seq_job(tmp_path, passes=("source", "alpha"), present=("source",),
            fps=24):
    job = str(tmp_path / "job")
    for name in present:
        for i in range(3):
            write(f"{job}/{name}/frame_{i:04d}.png")
    write(f"{job}/manifest.json", json.dumps({
        "passes": list(passes),
        "exports": {"output_mode": "sequence",
                    "image_format": "png", "fps": fps}}).encode())
    return job


class _Clip:
    def __init__(self, path, fps_ok=True):
        self.path = path
        self.props = {}
        self.fps_ok = fps_ok

    def GetClipProperty(self, name):
        return self.path if name == "File Path" else None

    def SetClipProperty(self, name, value):
        if name == "FPS" and not self.fps_ok:
            return False
        self.props[name] = value
        return True


class _Folder:
    def __init__(self, name, clips=()):
        self._name, self.clips = name, list(clips)
        self.subfolders = []

    def GetName(self):
        return self._name

    def GetClipList(self):
        return self.clips

    def GetSubFolderList(self):
        return self.subfolders


class _Pool:
    """import_transform(paths) -> clips, to model Resolve
    returning clips reordered / unmatched / refusing FPS."""

    def __init__(self, existing=(), import_transform=None):
        self.root = _Folder("root")
        self.root.subfolders = list(existing)
        self.import_transform = import_transform
        self.added = []
        self.current = None
        self.imported_paths = None

    def GetRootFolder(self):
        return self.root

    def AddSubFolder(self, _root, name):
        self.added.append(name)
        folder = _Folder(name)
        self.root.subfolders.append(folder)
        return folder

    def SetCurrentFolder(self, folder):
        self.current = folder

    def ImportMedia(self, paths):
        self.imported_paths = list(paths)
        if self.import_transform is not None:
            clips = self.import_transform(list(paths))
        else:
            clips = [_Clip(p) for p in paths]
        self.current.clips.extend(clips)
        return clips


def fake_resolve(monkeypatch, pool):
    proj = types.SimpleNamespace(GetMediaPool=lambda: pool)
    resolve = types.SimpleNamespace(
        GetProjectManager=lambda: types.SimpleNamespace(
            GetCurrentProject=lambda: proj))
    module = types.ModuleType("DaVinciResolveScript")
    module.scriptapp = lambda _name: resolve
    monkeypatch.setitem(sys.modules, "DaVinciResolveScript", module)


def no_resolve(monkeypatch):
    module = types.ModuleType("DaVinciResolveScript")

    def _boom(_name):
        raise RuntimeError("no Resolve here")
    module.scriptapp = _boom
    monkeypatch.setitem(sys.modules, "DaVinciResolveScript", module)


# ---- declared-missing exit truth -----------------------------------

def test_declared_missing_dry_run_exits_nonzero(davinci, tmp_path,
                                               monkeypatch, capsys):
    job = seq_job(tmp_path)  # alpha declared, absent
    no_resolve(monkeypatch)
    assert davinci.main(job) == 1
    out = capsys.readouterr().out
    assert "alpha:" in out and "dry-run found 1 problem" in out
    assert davinci.bin_name(job) in out


def test_declared_missing_real_import_exits_nonzero(davinci, tmp_path,
                                                   monkeypatch, capsys):
    job = seq_job(tmp_path)
    pool = _Pool()
    fake_resolve(monkeypatch, pool)
    assert davinci.main(job) == 1
    out = capsys.readouterr().out
    assert "imported 1/1" in out  # what exists still imports
    assert "import incomplete" in out
    assert pool.imported_paths == [
        os.path.join(job, "source", "frame_0000.png")]


def test_clean_job_exits_zero(davinci, tmp_path, monkeypatch, capsys):
    job = seq_job(tmp_path, present=("source", "alpha"))
    no_resolve(monkeypatch)
    assert davinci.main(job) == 0
    assert "problem" not in capsys.readouterr().out


# ---- bounded gap math ------------------------------------------------

def test_sparse_sequence_gap_is_bounded(davinci, tmp_path):
    job = str(tmp_path / "job")
    write(f"{job}/source/frame_0000.png")
    write(f"{job}/source/frame_100000000.png")
    plan = davinci.job_import_plan(job)
    assert [n for n, _p, _k, _c in plan["items"]] == ["source"]
    gap = [p for p in plan["problems"] if "missing" in p]
    assert len(gap) == 1
    assert "99999999 frame(s) missing" in gap[0]
    assert "(1, 2, 3, 4, 5, 6...)" in gap[0]


# ---- bin name disambiguation -----------------------------------------

def test_bin_name_disambiguates_same_named_jobs(davinci, tmp_path):
    a = str(tmp_path / "a" / "job")
    b = str(tmp_path / "b" / "job")
    assert davinci.bin_name(a) != davinci.bin_name(b)
    assert davinci.bin_name(a).startswith("AMVFX_job_")
    assert davinci.bin_name(a) == davinci.bin_name(a + "/")
    assert davinci.bin_name("/") .startswith("AMVFX_job_")


def test_other_jobs_bin_is_not_reused(davinci, tmp_path, monkeypatch):
    job = seq_job(tmp_path, present=("source", "alpha"))
    other = str(tmp_path / "elsewhere" / "job")
    pool = _Pool(existing=[_Folder(davinci.bin_name(other))])
    fake_resolve(monkeypatch, pool)
    assert davinci.main(job) == 0
    assert pool.added == [davinci.bin_name(job)]
    assert pool.current.GetName() == davinci.bin_name(job)


# ---- dedupe identity ---------------------------------------------------

def test_clip_keys_case_sensitive_pattern_stem(davinci):
    keys = davinci._clip_keys("/jobs/alpha/frame_0000.png")
    # Resolve pattern forms identify the same sequence clip.
    for form in ("/jobs/alpha/frame_[0000-0099].png",
                 "/jobs/alpha/frame_%04d.png",
                 "/jobs/alpha/frame_####.png",
                 "/jobs/alpha/frame_0042.png"):
        assert keys & davinci._clip_keys(form), form
    # Case differs -> different path, no merge.
    assert not keys & davinci._clip_keys("/Jobs/Alpha/frame_0000.png")
    # Extension kept: stale jpg sequence never dedupes declared png.
    assert not keys & davinci._clip_keys(
        "/jobs/alpha/frame_[0000-0099].jpg")
    # Movies key on exact path only.
    assert not davinci._clip_keys("/jobs/source.mov") \
        & davinci._clip_keys("/jobs/source.mp4")


def test_dedupe_does_not_lowercase(davinci, tmp_path, monkeypatch):
    job = seq_job(tmp_path, passes=("source",), present=("source",))
    folder = _Folder(davinci.bin_name(job), clips=[
        _Clip(os.path.join(job, "SOURCE", "frame_0000.png"))])
    pool = _Pool(existing=[folder])
    fake_resolve(monkeypatch, pool)
    assert davinci.main(job) == 0
    # Different-case path is not "already there": import attempted.
    assert pool.imported_paths == [
        os.path.join(job, "source", "frame_0000.png")]


def test_pattern_clip_dedupes_and_rerun_repairs_fps(
        davinci, tmp_path, monkeypatch, capsys):
    job = seq_job(tmp_path, passes=("source",), present=("source",))
    clip = _Clip(os.path.join(job, "source",
                              "frame_[0000-0002].png"))
    folder = _Folder(davinci.bin_name(job), clips=[clip])
    pool = _Pool(existing=[folder])
    fake_resolve(monkeypatch, pool)
    assert davinci.main(job) == 0
    assert pool.imported_paths is None  # deduped, not re-imported
    assert clip.props.get("FPS") == "24"  # rate repaired on re-run
    assert "already in bin" in capsys.readouterr().out


# ---- fps by returned clip path ----------------------------------------

def _mixed_job(tmp_path):
    job = seq_job(tmp_path, present=("source", "alpha"))
    write(f"{job}/relit.mov")
    write(f"{job}/relight_settings.json", json.dumps(
        {"output_mode": "video", "video_container": "mov"}).encode())
    return job


def test_fps_matched_by_path_not_position(davinci, tmp_path,
                                          monkeypatch):
    job = _mixed_job(tmp_path)
    made = {}

    def reversed_clips(paths):
        clips = [_Clip(p) for p in reversed(paths)]
        made.update({c.path: c for c in clips})
        return clips

    pool = _Pool(import_transform=reversed_clips)
    fake_resolve(monkeypatch, pool)
    assert davinci.main(job) == 0
    by_name = {os.path.basename(os.path.dirname(p)) or p: c
               for p, c in made.items()}
    assert made[os.path.join(job, "source",
                             "frame_0000.png")].props["FPS"] == "24"
    assert made[os.path.join(job, "alpha",
                             "frame_0000.png")].props["FPS"] == "24"
    # The movie landed in a sequence's zip slot; it gets no rate.
    assert made[os.path.join(job, "relit.mov")].props == {}
    assert by_name  # sanity


def test_fps_unmatched_returned_clip_fails(davinci, tmp_path,
                                           monkeypatch, capsys):
    job = _mixed_job(tmp_path)

    def bogus_first(paths):
        return [_Clip("/elsewhere/mystery.mov")] + \
            [_Clip(p) for p in paths[1:]]

    pool = _Pool(import_transform=bogus_first)
    fake_resolve(monkeypatch, pool)
    assert davinci.main(job) == 1
    out = capsys.readouterr().out
    assert "matches no planned pass" in out
    assert "no returned clip matched source" in out


def test_fps_refused_set_fails(davinci, tmp_path, monkeypatch, capsys):
    job = seq_job(tmp_path, passes=("source",), present=("source",))
    pool = _Pool(import_transform=lambda paths: [
        _Clip(p, fps_ok=False) for p in paths])
    fake_resolve(monkeypatch, pool)
    assert davinci.main(job) == 1
    assert "could not set source to 24 fps" in capsys.readouterr().out


# ---- CLI --version ------------------------------------------------------

def test_cli_version_via_module_entrypoint():
    version = open(os.path.join(ROOT, "VERSION")).read().strip()
    for flag in ("--version", "-V"):
        proc = subprocess.run(
            [sys.executable, "-m", "amvfx", flag],
            cwd=ROOT, capture_output=True, text=True, timeout=120)
        assert proc.returncode == 0, proc.stderr
        assert proc.stdout.strip() == f"amvfx {version}"


def test_cli_version_argv_none_and_explicit(monkeypatch, capsys):
    from amvfx import __version__
    from amvfx.cli import main
    monkeypatch.setattr(sys, "argv", ["amvfx", "--version"])
    assert main() == 0  # argv=None: the __main__ path
    assert capsys.readouterr().out.strip() == f"amvfx {__version__}"
    assert main(["-V"]) == 0
    assert capsys.readouterr().out.strip() == f"amvfx {__version__}"
    with pytest.raises(SystemExit) as exc:  # argparse action too
        main(["clip.mp4", "--version"])
    assert exc.value.code == 0
    assert capsys.readouterr().out.strip() == f"amvfx {__version__}"
