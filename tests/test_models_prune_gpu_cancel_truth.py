"""Models prune / GPU-deps truth.

prune_stale_incomplete counted every stale file as removed even when
os.remove failed (locked/read-only on Windows), so the job reported
"Cleaned N" while the files -- and the Clean up button -- stayed.
ensure_gpu_deps ran pip via subprocess.run with no cancel check for
the whole (potentially very long) install, even though the
install-profile job advertises Cancel; the progress bar also sat
frozen with no heartbeat, looking exactly like the alpha hang.
"""
import os
import subprocess
import threading

import pytest

from amvfx import models_library as ml
from amvfx.pipeline import CancelledError


def _stale_repo(tmp_path, monkeypatch, names=("aa", "bb")):
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path))
    folder = tmp_path / "models--x--y"
    (folder / "snapshots" / "abc").mkdir(parents=True)
    (folder / "blobs").mkdir()
    for name in names:
        (folder / "blobs" / name).write_bytes(b"finished")
        (folder / "blobs" / f"{name}.etag.incomplete").write_bytes(
            b"s" * 100)
    return folder


def test_prune_counts_only_files_actually_removed(tmp_path, monkeypatch):
    folder = _stale_repo(tmp_path, monkeypatch)
    real_remove = os.remove

    def flaky(path):
        if "bb" in os.path.basename(path):
            raise PermissionError("locked")
        return real_remove(path)

    monkeypatch.setattr(ml.os, "remove", flaky)
    messages = []
    result = ml.prune_stale_incomplete(
        "x/y", progress=lambda m, f: messages.append(m))
    assert result["removed_files"] == 1
    assert result["failed_files"] == 1
    assert result["freed_bytes"] == 100
    assert (folder / "blobs" / "bb.etag.incomplete").exists()
    assert not (folder / "blobs" / "aa.etag.incomplete").exists()
    assert any("1" in m and "could not" in m for m in messages)


def test_prune_all_failures_raise_instead_of_claiming_clean(
        tmp_path, monkeypatch):
    _stale_repo(tmp_path, monkeypatch, names=("aa",))

    def locked(path):
        raise PermissionError("locked")

    monkeypatch.setattr(ml.os, "remove", locked)
    with pytest.raises(RuntimeError, match="could not remove"):
        ml.prune_stale_incomplete("x/y")


class _FakePip:
    """pip that runs until terminated; first wait raises timeout and
    (optionally) sets the cancel event, like a user clicking Cancel
    mid-install."""

    def __init__(self, cancel_event=None, returncode=0, stderr=""):
        self.cancel_event = cancel_event
        self.returncode = returncode
        self.stderr = stderr
        self.terminated = False
        self.killed = False
        self._waits = 0

    def communicate(self, timeout=None):
        self._waits += 1
        if self.terminated or self.killed:
            return "", self.stderr
        if self._waits == 1 and self.cancel_event is not None:
            self.cancel_event.set()
            raise subprocess.TimeoutExpired("pip", timeout)
        if self._waits == 1:
            raise subprocess.TimeoutExpired("pip", timeout)
        return "", self.stderr

    def terminate(self):
        self.terminated = True
        self.returncode = -15

    def kill(self):
        self.killed = True
        self.returncode = -9


def _gpu_env(monkeypatch, fake):
    monkeypatch.setattr(ml, "gpu_deps_missing", lambda: ["torch"])
    monkeypatch.setattr(ml.subprocess, "Popen",
                        lambda *a, **k: fake)


def test_gpu_deps_install_is_cancellable_mid_pip(monkeypatch):
    cancel = threading.Event()
    fake = _FakePip(cancel_event=cancel)
    _gpu_env(monkeypatch, fake)
    with pytest.raises(CancelledError, match="GPU dependency"):
        ml.ensure_gpu_deps(cancel_event=cancel)
    assert fake.terminated or fake.killed


def test_gpu_deps_install_heartbeats_while_pip_runs(monkeypatch):
    fake = _FakePip()
    _gpu_env(monkeypatch, fake)
    messages = []
    result = ml.ensure_gpu_deps(
        progress=lambda m, f: messages.append(m))
    assert result == {"installed": ["torch"]}
    assert any("elapsed" in m for m in messages)


def test_gpu_deps_pip_failure_still_reports_stderr(monkeypatch):
    fake = _FakePip(returncode=1, stderr="boom: no wheel")
    fake._waits = 1  # finish on first communicate
    _gpu_env(monkeypatch, fake)
    with pytest.raises(RuntimeError, match="no wheel"):
        ml.ensure_gpu_deps()


def test_desktop_prune_reports_result_after_refresh():
    app = open(os.path.join(
        os.path.dirname(__file__), "..", "desktop", "renderer",
        "app.js")).read()
    # runModelJob must hand the job result to onDone, after the
    # status refresh that would otherwise overwrite the note.
    assert "onDone(result)" in app
    assert "failed_files" in app
    assert "removed_files" in app
