"""v0.315.2 model download manager: progress+cancel, partial never
installed, verify hash/completeness, uninstall, disk usage."""
import hashlib
import os
import sys
import threading
import types

import pytest

from amvfx import models_library as ml

FILES = ["config.json", "onnx/model.onnx", "onnx/model.onnx_data"]
SIZES = {"config.json": 2, "onnx/model.onnx": 5,
         "onnx/model.onnx_data": 7}


def _setup(tmp_path, monkeypatch, cancel_after=None):
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path))
    snap = tmp_path / "models--x--y" / "snapshots" / "rev1"
    snap.mkdir(parents=True)
    calls = []

    def fake_hf_download(repo, name):
        calls.append(name)
        if cancel_after is not None and len(calls) > cancel_after:
            raise AssertionError("download continued after cancel")
        dest = snap / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"x" * SIZES[name])
        return str(dest)

    fake = types.ModuleType("huggingface_hub")
    fake.hf_hub_download = fake_hf_download
    monkeypatch.setitem(sys.modules, "huggingface_hub", fake)
    monkeypatch.setattr(ml, "verify_repo", lambda repo: {
        "files": list(FILES), "sizes": dict(SIZES),
        "total_bytes": sum(SIZES.values())})
    return snap, calls


def test_download_progress_and_installed(tmp_path, monkeypatch):
    snap, calls = _setup(tmp_path, monkeypatch)
    seen = []
    result = ml.install_model(
        "x/y", progress=lambda m, f: seen.append((m, f)))
    assert result["installed"] is True
    assert calls == FILES
    assert any("files" in m for m, _f in seen)
    assert seen[-1][1] == 1.0
    assert ml.model_state("x/y")["state"] == "installed"


def test_cancel_mid_download_partial_never_installed(
        tmp_path, monkeypatch):
    snap, calls = _setup(tmp_path, monkeypatch)
    cancel = threading.Event()
    orig = sys.modules["huggingface_hub"].hf_hub_download

    def cancelling(repo, name):
        out = orig(repo, name)
        cancel.set()
        return out
    sys.modules["huggingface_hub"].hf_hub_download = cancelling
    with pytest.raises(Exception) as exc:
        ml.install_model("x/y", cancel_event=cancel)
    assert "cancel" in str(exc.value).lower()
    state = ml.model_state("x/y")
    assert state["state"] == "partial"
    assert state["installed"] is False
    assert state["missing_files"]  # expected marker written first


def test_verify_hash_and_mismatch(tmp_path, monkeypatch):
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path))
    folder = tmp_path / "models--x--y"
    blobs = folder / "blobs"
    snap = folder / "snapshots" / "rev1"
    blobs.mkdir(parents=True)
    snap.mkdir(parents=True)
    payload = b"weights-payload"
    digest = hashlib.sha256(payload).hexdigest()
    (blobs / digest).write_bytes(payload)
    try:
        os.symlink(blobs / digest, snap / "model.onnx")
    except OSError:
        pytest.skip("symlinks unavailable")
    (snap / "config.json").write_text("{}")
    ml._write_expected(str(folder), "x/y",
                       ["config.json", "model.onnx"])
    result = ml.verify_model("x/y")
    assert result["ok"] is True
    assert result["hash_checked"] == 1
    # Corrupt the blob: hash must catch it.
    (blobs / digest).write_bytes(b"tampered!")
    result = ml.verify_model("x/y")
    assert result["ok"] is False
    assert result["hash_mismatches"] == ["model.onnx"]
    assert "SHA-256" in result["detail"]


def test_disk_usage_and_uninstall(tmp_path, monkeypatch):
    snap, _calls = _setup(tmp_path, monkeypatch)
    ml.install_model("x/y")
    usage = ml.disk_usage(cache_dir=str(tmp_path))
    assert usage["cache_dir"] == str(tmp_path)
    assert usage["disk_free_bytes"] > 0
    removed = ml.remove_model("x/y")
    assert removed["removed"] is True
    assert removed["freed_bytes"] > 0
    assert ml.model_state("x/y")["state"] == "missing"


def test_renderer_manager_rows():
    root = os.path.dirname(os.path.dirname(
        os.path.abspath(__file__)))
    app = open(os.path.join(
        root, "desktop", "renderer", "app.js")).read()
    for needle in ("Model cache:", "verify-model",
                   "uninstall-model", "prune-model", "Repair",
                   "partial download is never shown as installed",
                   "SHA-256 of hash-named blobs"):
        assert needle in app, needle
