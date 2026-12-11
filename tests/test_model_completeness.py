"""Models completeness truth: one weight file is not a whole model.

An interrupted snapshot_download can leave a snapshot holding the
first weight file(s) with no ``.incomplete`` blob for the files that
never started (ONNX graph without its external data, Marigold with
1 of many safetensors). That used to read "installed" and Generate
failed later inside the model loader.
"""
import json
import sys
import types

import pytest

from amvfx import models_library as ml

FILES = ["config.json", "onnx/model.onnx", "onnx/model.onnx_data"]


def _snap(tmp_path, monkeypatch, repo="x/y"):
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path))
    snap = tmp_path / ("models--" + repo.replace("/", "--")) \
        / "snapshots" / "abc"
    snap.mkdir(parents=True)
    return snap


def _hub(monkeypatch, snap, write):
    def fake_download(repo):
        write(snap)
        return str(snap)
    fake = types.ModuleType("huggingface_hub")
    fake.snapshot_download = fake_download
    monkeypatch.setitem(sys.modules, "huggingface_hub", fake)
    monkeypatch.setattr(ml, "verify_repo",
                        lambda repo: {"files": list(FILES)})


def _write_all(snap):
    (snap / "config.json").write_text("{}")
    (snap / "onnx").mkdir(exist_ok=True)
    (snap / "onnx" / "model.onnx").write_bytes(b"graph")
    (snap / "onnx" / "model.onnx_data").write_bytes(b"weights")


def test_install_records_expected_and_state_verifies(tmp_path,
                                                      monkeypatch):
    snap = _snap(tmp_path, monkeypatch)
    _hub(monkeypatch, snap, _write_all)
    result = ml.install_model("x/y")
    assert result["installed"] and result["completeness_verified"]
    state = ml.model_state("x/y")
    assert state["state"] == "installed"
    assert state["completeness_verified"] is True
    assert state["expected_files"] == len(FILES)
    assert state["missing_files"] == []


def test_missing_expected_file_is_partial_not_installed(tmp_path,
                                                         monkeypatch):
    snap = _snap(tmp_path, monkeypatch)
    _hub(monkeypatch, snap, _write_all)
    ml.install_model("x/y")
    # External data deleted / never arrived: graph alone remains.
    (snap / "onnx" / "model.onnx_data").unlink()
    state = ml.model_state("x/y")
    assert state["state"] == "partial" and not state["installed"]
    assert state["missing_files"] == ["onnx/model.onnx_data"]
    assert "model.onnx_data" in state["detail"]
    assert ml.is_installed("x/y") is False


def test_files_split_across_snapshots_do_not_combine(tmp_path,
                                                      monkeypatch):
    snap = _snap(tmp_path, monkeypatch)
    _hub(monkeypatch, snap, _write_all)
    ml.install_model("x/y")
    # Move the data file into a different revision snapshot: no single
    # snapshot is whole, so the model is not installed.
    other = snap.parent / "def" / "onnx"
    other.mkdir(parents=True)
    (snap / "onnx" / "model.onnx_data").rename(
        other / "model.onnx_data")
    assert ml.model_state("x/y")["state"] == "partial"


def test_legacy_install_without_marker_is_unverified(tmp_path,
                                                      monkeypatch):
    snap = _snap(tmp_path, monkeypatch)
    (snap / "model.onnx").write_bytes(b"weights")
    state = ml.model_state("x/y")
    assert state["state"] == "installed"  # not punished retroactively
    assert state["completeness_verified"] is False
    assert "not verified" in state["detail"]


def test_install_repairs_when_repo_files_missing(tmp_path, monkeypatch):
    snap = _snap(tmp_path, monkeypatch)
    # Legacy partial: graph only, no marker, no incomplete blob.
    (snap / "onnx").mkdir()
    (snap / "onnx" / "model.onnx").write_bytes(b"graph")
    calls = []

    def write(s):
        calls.append(1)
        _write_all(s)
    _hub(monkeypatch, snap, write)
    result = ml.install_model("x/y")  # must NOT short-circuit
    assert calls and result.get("already") is not True
    assert ml.model_state("x/y")["completeness_verified"] is True
    # Now whole: short-circuits again.
    assert ml.install_model("x/y").get("already") is True
    assert len(calls) == 1


def test_install_fails_when_download_still_incomplete(tmp_path,
                                                       monkeypatch):
    snap = _snap(tmp_path, monkeypatch)

    def write_partial(s):
        (s / "onnx").mkdir(exist_ok=True)
        (s / "onnx" / "model.onnx").write_bytes(b"graph")
    _hub(monkeypatch, snap, write_partial)
    with pytest.raises(RuntimeError, match="model.onnx_data"):
        ml.install_model("x/y")


def test_corrupt_marker_is_ignored_not_trusted(tmp_path, monkeypatch):
    snap = _snap(tmp_path, monkeypatch)
    _write_all(snap)
    marker = snap.parent.parent / ".amvfx-expected.json"
    marker.write_text(json.dumps(
        {"repo": "x/y", "files": ["../escape", "/abs", 7, ""]}))
    state = ml.model_state("x/y")
    # Unsafe entries dropped; nothing valid remains -> unverified,
    # never a crash and never partial on a crafted marker.
    assert state["completeness_verified"] is False
    marker.write_text("{not json")
    assert ml.model_state("x/y")["state"] == "installed"
