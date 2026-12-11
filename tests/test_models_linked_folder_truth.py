"""Models linked/blocked folder truth.

Moving a model cache folder to another drive and linking it back
(symlink/junction) is a common space-saving setup. Remove used
shutil.rmtree on the link itself and died with "Cannot call rmtree
on a symbolic link"; a broken link or a stray file at the model's
folder path read as plain "missing" (so the desktop showed no
Remove button) while blocking every Install/Repair.
"""
import os
import sys
import types

import pytest

from amvfx import models_library as ml


def _cache(tmp_path, monkeypatch):
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path / "hub"))
    (tmp_path / "hub").mkdir()
    return tmp_path / "hub"


def _linked_model(tmp_path, monkeypatch, hf_shaped=True):
    cache = _cache(tmp_path, monkeypatch)
    target = tmp_path / "big-drive" / "models--x--y"
    if hf_shaped:
        (target / "blobs").mkdir(parents=True)
        (target / "snapshots" / "r1").mkdir(parents=True)
        (target / "blobs" / "abc").write_bytes(b"w" * 100)
        os.symlink(target / "blobs" / "abc",
                   target / "snapshots" / "r1" / "model.onnx")
    else:
        target.mkdir(parents=True)
        (target / "family-photo.jpg").write_bytes(b"keep me")
    os.symlink(target, cache / "models--x--y")
    return cache, target


def test_linked_model_state_names_target(tmp_path, monkeypatch):
    _cache_dir, target = _linked_model(tmp_path, monkeypatch)
    state = ml.model_state("x/y")
    assert state["state"] == "installed"
    assert state["linked_target"] == str(target)
    assert "link" in state["detail"] and str(target) in state["detail"]


def test_remove_linked_model_deletes_target_and_link(
        tmp_path, monkeypatch):
    cache, target = _linked_model(tmp_path, monkeypatch)
    result = ml.remove_model("x/y")
    assert result["removed"] is True
    assert result["freed_bytes"] == 100
    assert not target.exists()
    assert not os.path.lexists(cache / "models--x--y")
    assert str(target) in result["detail"]


def test_remove_refuses_link_to_non_model_folder(tmp_path, monkeypatch):
    cache, target = _linked_model(tmp_path, monkeypatch,
                                   hf_shaped=False)
    with pytest.raises(ValueError, match="not a model cache folder"):
        ml.remove_model("x/y")
    # Nothing deleted: neither the target's files nor the link.
    assert (target / "family-photo.jpg").read_bytes() == b"keep me"
    assert os.path.lexists(cache / "models--x--y")


def test_broken_link_is_partial_and_removable(tmp_path, monkeypatch):
    cache = _cache(tmp_path, monkeypatch)
    os.symlink(tmp_path / "gone", cache / "models--x--y")
    state = ml.model_state("x/y")
    assert state["state"] == "partial" and not state["installed"]
    assert "broken link" in state["detail"]
    result = ml.remove_model("x/y")
    assert result["removed"] is True
    assert not os.path.lexists(cache / "models--x--y")


def test_blocking_file_is_partial_and_removable(tmp_path, monkeypatch):
    cache = _cache(tmp_path, monkeypatch)
    (cache / "models--x--y").write_bytes(b"stray")
    state = ml.model_state("x/y")
    assert state["state"] == "partial" and not state["installed"]
    assert "file" in state["detail"]
    result = ml.remove_model("x/y")
    assert result["removed"] is True
    assert result["freed_bytes"] == 5
    assert not os.path.lexists(cache / "models--x--y")


def test_install_clears_blocking_entry_then_downloads(
        tmp_path, monkeypatch):
    cache = _cache(tmp_path, monkeypatch)
    os.symlink(tmp_path / "gone", cache / "models--x--y")
    monkeypatch.setattr(
        ml, "verify_repo",
        lambda repo, timeout=20: {"repo": repo,
                                  "files": ["model.onnx"]})
    fake = types.ModuleType("huggingface_hub")

    def fake_download(repo):
        folder = cache / "models--x--y" / "snapshots" / "r1"
        folder.mkdir(parents=True)
        (folder / "model.onnx").write_bytes(b"weights")
        return str(folder)

    fake.snapshot_download = fake_download
    monkeypatch.setitem(sys.modules, "huggingface_hub", fake)
    result = ml.install_model("x/y")
    assert result["installed"] is True
    assert ml.model_state("x/y")["state"] == "installed"


def test_desktop_remove_names_link_and_reports_result():
    js = open(os.path.join(os.path.dirname(__file__), "..", "desktop",
                           "renderer", "app.js"),
              encoding="utf-8").read()
    assert "data-linked" in js
    assert "linked_target" in js
    # Remove completion reports freed bytes/detail like Clean up does.
    assert "Removed ${" in js or "Removed " in js
