"""Models tab truth: partial installs, repair, safe remove, readiness."""
import os
import sys
import types

import pytest

from amvfx import desktop_api
from amvfx import models_library as ml


def _snap(tmp_path, monkeypatch, repo="x/y"):
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path))
    snap = tmp_path / ("models--" + repo.replace("/", "--")) \
        / "snapshots" / "abc"
    snap.mkdir(parents=True)
    return snap


def test_readme_only_snapshot_is_partial_not_installed(tmp_path,
                                                        monkeypatch):
    snap = _snap(tmp_path, monkeypatch)
    (snap / "README.md").write_text("hi")
    (snap / "config.json").write_text("{}")
    state = ml.model_state("x/y")
    assert state["state"] == "partial" and not state["installed"]
    assert "no weight files" in state["detail"]
    assert ml.is_installed("x/y") is False


def test_incomplete_or_broken_weight_is_partial(tmp_path, monkeypatch):
    snap = _snap(tmp_path, monkeypatch)
    (snap / "model.onnx").write_bytes(b"weights")
    assert ml.model_state("x/y")["state"] == "installed"
    (snap / "other.safetensors.incomplete").write_bytes(b"half")
    state = ml.model_state("x/y")
    assert state["state"] == "partial"
    assert "incomplete" in state["detail"]
    (snap / "other.safetensors.incomplete").unlink()
    os.symlink("/nonexistent/blob", snap / "extra.bin")
    assert ml.model_state("x/y")["state"] == "partial"
    (snap / "extra.bin").unlink()
    (snap / "empty.pth").write_bytes(b"")
    assert ml.model_state("x/y")["state"] == "partial"


def test_missing_and_size_dedupes_shared_blobs(tmp_path, monkeypatch):
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path))
    assert ml.model_state("x/y")["state"] == "missing"
    snap = _snap(tmp_path, monkeypatch)
    blob = tmp_path / "blob"
    blob.write_bytes(b"w" * 100)
    os.symlink(blob, snap / "model.onnx")
    snap2 = snap.parent / "def"
    snap2.mkdir()
    os.symlink(blob, snap2 / "model.onnx")
    state = ml.model_state("x/y")
    assert state["installed"] and state["size_bytes"] == 100


def test_partial_install_repairs_instead_of_short_circuit(
        tmp_path, monkeypatch):
    snap = _snap(tmp_path, monkeypatch)
    (snap / "README.md").write_text("hi")  # partial: no weights
    monkeypatch.setattr(ml, "verify_repo",
                        lambda repo: {"files": ["model.onnx"]})
    calls = []

    def fake_download(repo):
        calls.append(repo)
        (snap / "model.onnx").write_bytes(b"weights")
        return str(snap)
    fake_hub = types.ModuleType("huggingface_hub")
    fake_hub.snapshot_download = fake_download
    monkeypatch.setitem(sys.modules, "huggingface_hub", fake_hub)
    result = ml.install_model("x/y")
    assert calls == ["x/y"] and result["repaired"] is True
    # Whole install short-circuits; force re-verifies via download.
    assert ml.install_model("x/y").get("already") is True
    assert len(calls) == 1
    ml.install_model("x/y", force=True)
    assert len(calls) == 2


def test_remove_model_only_its_own_folder(tmp_path, monkeypatch):
    snap = _snap(tmp_path, monkeypatch)
    (snap / "model.onnx").write_bytes(b"weights")
    other = _snap(tmp_path, monkeypatch, repo="a/b")
    (other / "model.onnx").write_bytes(b"keepme")
    result = ml.remove_model("x/y")
    assert result["removed"] and result["freed_bytes"] >= 7
    assert ml.model_state("x/y")["state"] == "missing"
    assert ml.model_state("a/b")["installed"]  # neighbour untouched
    assert ml.remove_model("x/y")["removed"] is False
    with pytest.raises(ValueError):
        ml.remove_model("../etc")


def test_profile_readiness_names_missing_and_partial(tmp_path,
                                                      monkeypatch):
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path))
    depth = ml.catalog_entry("depth")["repo"]
    snap = _snap(tmp_path, monkeypatch, repo=depth)
    (snap / "README.md").write_text("partial")
    ready = ml.profile_readiness()
    assert ready["lite"]["ready"] is False
    assert ready["lite"]["partial"] == ["depth"]
    assert ready["lite"]["missing"] == ["alpha"]
    # Partial counts as missing for generate auto-repair.
    assert [e["id"] for e in ml.missing_for_profile("lite")] == \
        ["depth", "alpha"]
    code, payload = desktop_api.handle("GET", "/api/models")
    assert code == 200
    assert payload["model_profiles"]["lite"]["partial"] == ["depth"]
    entry = next(m for m in payload["models"] if m["id"] == "depth")
    assert entry["state"] == "partial" and entry["installed"] is False
