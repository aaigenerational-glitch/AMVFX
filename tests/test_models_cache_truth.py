"""Models cache truth: hub cache-dir resolution, blobs/ incompletes.

huggingface_hub writes interrupted downloads to
``blobs/<sha>.<etag>.incomplete`` (never snapshots/) and resolves its
cache via HF_HUB_CACHE / HF_HOME / XDG_CACHE_HOME with ``~`` expanded.
AMVFX must look in the same place and read the same files, or
installed models read as missing and partials read as installed.
"""
import os

import pytest

from amvfx import models_library as ml


def _repo(tmp_path, monkeypatch, repo="x/y"):
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path))
    folder = tmp_path / ("models--" + repo.replace("/", "--"))
    (folder / "snapshots" / "abc").mkdir(parents=True)
    (folder / "blobs").mkdir()
    return folder


def test_cache_dir_matches_hub_resolution(tmp_path, monkeypatch):
    monkeypatch.delenv("HF_HUB_CACHE", raising=False)
    monkeypatch.delenv("HF_HOME", raising=False)
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "xdg"))
    assert ml.hf_cache_dir() == str(
        tmp_path / "xdg" / "huggingface" / "hub")
    monkeypatch.setenv("HF_HOME", "~/hfhome")
    assert ml.hf_cache_dir() == os.path.join(
        os.path.expanduser("~/hfhome"), "hub")
    monkeypatch.setenv("HF_HUB_CACHE", "~/hubcache")
    assert ml.hf_cache_dir() == os.path.expanduser("~/hubcache")


def test_blob_incomplete_without_snapshot_is_partial(tmp_path,
                                                      monkeypatch):
    folder = _repo(tmp_path, monkeypatch)
    (folder / "blobs" / "abc123.etag.incomplete").write_bytes(
        b"h" * 2048)
    state = ml.model_state("x/y")
    assert state["state"] == "partial" and not state["installed"]
    assert state["incomplete_files"] == 1
    assert state["incomplete_bytes"] == 2048
    assert "incomplete" in state["detail"]


def test_stale_incomplete_keeps_installed_and_is_prunable(
        tmp_path, monkeypatch):
    folder = _repo(tmp_path, monkeypatch)
    snap = folder / "snapshots" / "abc"
    (snap / "model.onnx").write_bytes(b"weights")
    (folder / "blobs" / "deadbeef").write_bytes(b"finished")
    (folder / "blobs" / "deadbeef.etag.incomplete").write_bytes(
        b"s" * 4096)
    (folder / "blobs" / "cafe.etag.incomplete").write_bytes(b"active")
    state = ml.model_state("x/y")
    # Active incomplete (no finished blob) still means partial.
    assert state["state"] == "partial"
    assert state["stale_incomplete_files"] == 1
    assert state["stale_incomplete_bytes"] == 4096
    result = ml.prune_stale_incomplete("x/y")
    assert result["removed_files"] == 1
    assert result["freed_bytes"] == 4096
    assert not (folder / "blobs"
                / "deadbeef.etag.incomplete").exists()
    # Active partial and finished blob untouched: Repair can resume.
    assert (folder / "blobs" / "cafe.etag.incomplete").exists()
    assert (folder / "blobs" / "deadbeef").exists()
    (folder / "blobs" / "cafe.etag.incomplete").unlink()
    state = ml.model_state("x/y")
    assert state["state"] == "installed"
    assert state["stale_incomplete_bytes"] == 0
    with pytest.raises(ValueError):
        ml.prune_stale_incomplete("../etc")


def test_remove_freed_bytes_ignores_external_symlink_targets(
        tmp_path, monkeypatch):
    folder = _repo(tmp_path, monkeypatch)
    snap = folder / "snapshots" / "abc"
    shared = tmp_path / "shared-cas-blob"
    shared.write_bytes(b"g" * 100000)
    os.symlink(shared, snap / "model.onnx")
    (folder / "blobs" / "local").write_bytes(b"l" * 500)
    result = ml.remove_model("x/y")
    assert result["removed"]
    # Only the in-folder blob is freed; the shared store survives.
    assert result["freed_bytes"] == 500
    assert shared.exists() and shared.stat().st_size == 100000
