"""Stage & Looks preview-file truth: distinct custom looks whose
names sanitize to the same filename must not overwrite each other's
film-strip preview, and previews of deleted/renamed looks must not
linger in the previews folder."""
import os

import numpy as np
import pytest

from amvfx import desktop_api, io_utils


@pytest.fixture()
def preview_env(tmp_path, monkeypatch):
    img = tmp_path / "still.png"
    io_utils.save_png(str(img), np.full((16, 16, 3), 0.5, np.float32))
    out_dir = tmp_path / "previews"
    out_dir.mkdir()
    monkeypatch.setattr(desktop_api, "_preview_dir", lambda: str(out_dir))
    return img, out_dir


def _looks(monkeypatch, entries):
    monkeypatch.setattr(desktop_api, "_all_look_dicts", lambda: entries)


def test_punctuation_twins_get_distinct_previews(preview_env, monkeypatch):
    img, _ = preview_env
    _looks(monkeypatch, [
        {"name": "Warm!", "custom": True, "gain": 0.2},
        {"name": "Warm?", "custom": True, "gain": 2.5},
        {"name": "Warm", "custom": False, "gain": 1.0},
    ])
    r = desktop_api.looks_previews({"image": str(img)})
    paths = [p["path"] for p in r["previews"]]
    assert len(set(paths)) == 3
    assert all(os.path.isfile(p) for p in paths)
    # Each file holds its own look, not the last writer's.
    means = [io_utils.load_image(p).mean() for p in paths]
    assert means[0] < means[2] < means[1]


def test_emoji_only_names_get_distinct_previews(preview_env, monkeypatch):
    img, _ = preview_env
    _looks(monkeypatch, [
        {"name": "\U0001f525\U0001f525", "custom": True, "gain": 0.2},
        {"name": "\u2744\ufe0f\u2744\ufe0f", "custom": True, "gain": 2.5},
    ])
    r = desktop_api.looks_previews({"image": str(img)})
    paths = [p["path"] for p in r["previews"]]
    assert len(set(paths)) == 2
    assert all(os.path.isfile(p) for p in paths)


def test_stale_look_previews_pruned_others_kept(preview_env, monkeypatch):
    img, out_dir = preview_env
    stale = out_dir / "look_Deleted_Old.png"
    stale.write_bytes(b"stale")
    keep = out_dir / "stage_preview.png"
    keep.write_bytes(b"keep")
    _looks(monkeypatch, [{"name": "Warm", "custom": True, "gain": 1.0}])
    r = desktop_api.looks_previews({"image": str(img)})
    assert not stale.exists()
    assert keep.exists()
    assert r["pruned_previews"] == 1
    assert r["preview_count"] == 1
    assert r["custom_count"] == 1
