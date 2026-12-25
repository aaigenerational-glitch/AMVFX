"""v0.313.0 preview-cache truth (production-ready audit queue).

Two caches keyed on less than what decides their output:

1. ``desktop_api._preview_passes`` keyed on pass-file mtime/size
   only, but the cached depth is flipped by the manifest's
   ``depth_polarity``. A polarity-only manifest change (depth file
   untouched) previewed the stale, wrongly-oriented depth forever.
2. ``desktop_api._stage_alpha_1024`` keyed its on-disk cache on
   job folder + frame + shape only, so regenerating a job in the
   same folder with a different character (same dimensions) staged
   the PREVIOUS clip's 1024 alpha.
"""
import json
import os

import numpy as np

from amvfx import desktop_api, io_utils


def _job(tmp_path, polarity="near-white"):
    job = tmp_path / "job"
    for name, value in (("source", 0.4), ("depth", 0.25)):
        folder = job / name
        folder.mkdir(parents=True)
        io_utils.save_png(str(folder / "frame_0001.png"),
                          np.full((16, 16, 3), value, np.float32))
    (job / "manifest.json").write_text(json.dumps(
        {"depth_polarity": polarity, "request": {"alpha_size": 512}}))
    return job


def test_preview_cache_follows_manifest_polarity_only_change(tmp_path):
    job = _job(tmp_path)
    desktop_api._PREVIEW_CACHE.clear()
    _src, passes, _scale = desktop_api._preview_passes(
        str(job), 0, 720)
    assert abs(float(passes["depth"].mean()) - 0.25) < 0.02
    # Polarity-only change: depth file untouched (same mtime/size).
    (job / "manifest.json").write_text(json.dumps(
        {"depth_polarity": "near-black",
         "request": {"alpha_size": 512}}))
    _src, passes, _scale = desktop_api._preview_passes(
        str(job), 0, 720)
    # Near-black export flips back to internal 1=near on read.
    assert abs(float(passes["depth"].mean()) - 0.75) < 0.02


def test_stage_alpha_cache_is_content_keyed(tmp_path, monkeypatch):
    job = _job(tmp_path)
    monkeypatch.setattr(desktop_api, "_preview_dir",
                        lambda: str(tmp_path / "previews"))
    os.makedirs(tmp_path / "previews", exist_ok=True)
    calls = []

    class _FakeBiRefNet:
        def __init__(self, quality=True):
            pass

        def alpha(self, char):
            calls.append(float(char.mean()))
            return np.full(char.shape[:2], float(char.mean()),
                           np.float32)

    import amvfx.backends as backends
    monkeypatch.setattr(backends, "BiRefNetOnnx", _FakeBiRefNet)

    char_a = np.full((16, 16, 3), 0.2, np.float32)
    alpha_a, info_a = desktop_api._stage_alpha_1024(
        str(job), 0, char_a, [])
    assert info_a["upgraded"] and not info_a["cached"]
    assert abs(float(alpha_a.mean()) - 0.2) < 0.02

    # Same job folder, same frame, same shape, DIFFERENT character:
    # must not reuse character A's cached alpha.
    char_b = np.full((16, 16, 3), 0.8, np.float32)
    alpha_b, info_b = desktop_api._stage_alpha_1024(
        str(job), 0, char_b, [])
    assert not info_b["cached"]
    assert abs(float(alpha_b.mean()) - 0.8) < 0.02
    assert calls == [0.2, 0.8] or len(calls) == 2

    # Identical character again: cache hit is correct and free.
    alpha_a2, info_a2 = desktop_api._stage_alpha_1024(
        str(job), 0, char_a.copy(), [])
    assert info_a2["cached"]
    assert abs(float(alpha_a2.mean()) - 0.2) < 0.02
    assert len(calls) == 2
