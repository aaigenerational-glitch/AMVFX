"""Models library honesty: partial installs, junk payloads, bad ids."""
import json
import os

import pytest

from amvfx import changelog, desktop_api
from amvfx import models_library as ml


def _snapshot(tmp_path, monkeypatch, repo="x/y"):
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path))
    snap = tmp_path / ("models--" + repo.replace("/", "--")) \
        / "snapshots" / "abc"
    snap.mkdir(parents=True)
    return snap


def test_partial_or_broken_download_is_not_installed(tmp_path, monkeypatch):
    snap = _snapshot(tmp_path, monkeypatch)
    (snap / "model.onnx.incomplete").write_bytes(b"partial")
    assert ml.is_installed("x/y") is False
    (snap / "model.onnx.incomplete").unlink()
    (snap / "empty.bin").write_bytes(b"")
    assert ml.is_installed("x/y") is False
    os.symlink("/nonexistent/blob", snap / "model.onnx")
    assert ml.is_installed("x/y") is False  # broken snapshot link
    (snap / "real.bin").write_bytes(b"weights")
    # A broken weight link beside a good file is still partial:
    # the pipeline may load exactly that broken file.
    assert ml.is_installed("x/y") is False
    (snap / "model.onnx").unlink()
    (snap / "empty.bin").unlink()
    assert ml.is_installed("x/y") is True


def test_bad_repo_ids_rejected_before_path_or_url():
    for bad in ["", "../etc", "a/b/c", "a b/c", "https://x/y", "a/.."]:
        with pytest.raises(ValueError):
            ml.validate_repo_id(bad)
        assert ml.is_installed(bad) is False
    assert ml.validate_repo_id(" owner/model-1.0 ") == "owner/model-1.0"


def test_unknown_profile_fails_loudly():
    with pytest.raises(ValueError, match="unknown profile"):
        ml.missing_for_profile("bogus")


def _fake_hf(monkeypatch, payload):
    class Resp:
        def read(self):
            return json.dumps(payload).encode()

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False
    monkeypatch.setattr(ml.urllib.request, "urlopen",
                        lambda req, timeout=20: Resp())


def test_discover_survives_junk_payload(monkeypatch):
    _fake_hf(monkeypatch, [
        {"id": "a/b", "downloads": "many", "likes": -3,
         "tags": [123, "license:mit"], "pipeline_tag": 7},
        "junk",
        {"id": "../evil", "downloads": 999},
        {"id": "c/d", "downloads": 50, "tags": "license:apache-2.0"},
    ])
    results = ml.discover("depth", limit=10000)  # clamped, not sent raw
    assert [r["repo"] for r in results] == ["c/d", "a/b"]
    assert results[1]["downloads"] is None
    assert results[1]["likes"] is None
    assert results[1]["license"] == "mit"
    assert results[1]["pipeline_tag"] is None
    assert results[0]["license"] is None  # tags must be a list
    with pytest.raises(ValueError):
        ml.discover("depth", limit="lots")


def test_verify_repo_survives_junk_payload(monkeypatch):
    _fake_hf(monkeypatch, {"siblings": [{"rfilename": "a.bin"}, "junk",
                                        {"rfilename": 3}],
                           "downloads": "many", "cardData": "junk"})
    info = ml.verify_repo("a/b")
    assert info["files"] == ["a.bin"]
    assert info["downloads"] is None and info["license"] is None
    _fake_hf(monkeypatch, ["not", "a", "dict"])
    with pytest.raises(RuntimeError, match="unexpected"):
        ml.verify_repo("a/b")


def test_changelog_hyphen_heading_and_wrapped_items():
    entries = changelog.parse_changelog(
        "## v1.2.3 - 2026-01-01\n- first item\n  wrapped here\n"
        "## v1.2.2\n- older\n")
    assert [e["version"] for e in entries] == ["v1.2.3", "v1.2.2"]
    assert entries[0]["items"] == ["first item wrapped here"]
    assert entries[1]["date"] == ""


def test_job_frames_fps_sanity(tmp_path):
    (tmp_path / "source").mkdir()
    for raw, expected in [('{"fps": NaN}', 24.0), ('{"fps": -30}', 24.0),
                          ('{"fps": 9999}', 240.0), ('{"fps": 12}', 12.0)]:
        (tmp_path / "manifest.json").write_text(raw)
        assert desktop_api.job_frames(str(tmp_path))["fps"] == expected


def test_discover_bad_limit_is_400_not_500():
    code, payload = desktop_api.handle(
        "GET", "/api/models/discover?q=depth&limit=lots")
    assert code == 400 and "bad limit" in payload["error"]
