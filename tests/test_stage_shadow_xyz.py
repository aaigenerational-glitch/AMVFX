"""Stage shadow visibility + XYZ light (John 2026-12-20)."""
import json
import os

import numpy as np
import pytest

from amvfx import character_stage as cs


def _scene(feet=680):
    a = np.zeros((720, 1280), np.float32)
    a[80:feet, 540:740] = 1.0
    plate = np.full((720, 1280, 3), 0.6, np.float32)
    char = np.full_like(plate, 0.2)
    return char, a, plate


def _visible(result, a):
    vis = result["shadow"] * (1 - a)
    ys, xs = np.where(vis > 0.05)
    return vis, ys, xs


def test_shadow_clearly_visible_by_default():
    char, a, plate = _scene()
    result = cs.composite(char, a, plate)
    vis, ys, xs = _visible(result, a)
    # Regression: was a faint fringe (max ~0.22, ~6k px at 720p
    # with feet at frame bottom, mostly covered by character).
    assert vis.max() > 0.3
    assert (vis > 0.05).sum() > 4000
    # Plate actually darkens around the feet.
    assert result["image"][668, 520].mean() < 0.55


def test_shadow_visible_with_feet_at_frame_bottom():
    char, a, plate = _scene(feet=720)
    result = cs.composite(char, a, plate)
    vis, _, _ = _visible(result, a)
    assert vis.max() > 0.25
    assert (vis > 0.05).sum() > 2000


def test_light_behind_shadow_toward_camera_front_away():
    char, a, plate = _scene()
    behind = cs.composite(char, a, plate,
                          light_position=(0, 1.3, -1))
    front = cs.composite(char, a, plate,
                         light_position=(0, 1.3, 1))
    _, by, _ = _visible(behind, a)
    _, fy, _ = _visible(front, a)
    assert by.mean() > 680 > fy.mean()  # feet line = 680
    assert behind["light"]["toward_camera"]
    assert front["light"]["behind_character"]


def test_side_light_shadow_opposite_side():
    char, a, plate = _scene()
    left = cs.composite(char, a, plate,
                        light_position=(-1, 1.2, 0.15))
    right = cs.composite(char, a, plate,
                         light_position=(1, 1.2, 0.15))
    _, _, lx = _visible(left, a)
    _, _, rx = _visible(right, a)
    assert lx.mean() > 640 > rx.mean()
    # Floor shadow, not a vertical wall beside the character.
    _, ly, _ = _visible(left, a)
    assert ly.mean() > 600


def test_low_light_longer_shadow_than_high():
    low = cs.light_shadow_geometry((0, 0.35, -1))
    high = cs.light_shadow_geometry((0, 2.0, -1))
    assert low["length"] > high["length"]
    assert low["softness_mult"] > high["softness_mult"]


def test_align_presets_and_validation():
    assert cs.validate_light_position("behind") == (0.0, 1.3, -1.0)
    assert cs.light_shadow_geometry("right")["azimuth_deg"] == \
        pytest.approx(81.47, abs=0.1)
    # Azimuth convention matches relight: front 0, right 90,
    # behind 180, left 270.
    assert cs.light_shadow_geometry((0, 1, 1))["azimuth_deg"] == 0
    assert cs.light_shadow_geometry((1, 1, 0))["azimuth_deg"] == 90
    assert cs.light_shadow_geometry((0, 1, -1))["azimuth_deg"] == 180
    with pytest.raises(ValueError):
        cs.validate_light_position("diagonal-ish")
    with pytest.raises(ValueError):
        cs.validate_light_position((0, 1))


def test_stage_api_light_and_alpha1024_upgrade(tmp_path, monkeypatch):
    from amvfx import backends, desktop_api, io_utils
    job = tmp_path / "job"
    (job / "source").mkdir(parents=True)
    (job / "alpha").mkdir()
    char = np.full((120, 160, 3), 0.3, np.float32)
    char[20:110, 60:100] = 0.8
    alpha = np.zeros((120, 160), np.float32)
    alpha[20:110, 60:100] = 1.0
    io_utils.save_png(str(job / "source" / "frame_0000.png"), char)
    io_utils.save_png(str(job / "alpha" / "frame_0000.png"), alpha)
    (job / "manifest.json").write_text(json.dumps(
        {"request": {"alpha_size": 512}}))
    plate = tmp_path / "plate.png"
    io_utils.save_png(str(plate),
                      np.full((120, 160, 3), 0.6, np.float32))

    class FakeBiRefNet:
        def __init__(self, quality=False, **kw):
            assert quality is True

        def alpha(self, frame):
            out = np.zeros(frame.shape[:2], np.float32)
            out[18:112, 58:102] = 1.0  # sharper/wider 1024 matte
            return out

    monkeypatch.setattr(backends, "BiRefNetOnnx", FakeBiRefNet)
    code, body = desktop_api.handle("POST", "/api/stage", {
        "job_dir": str(job), "plate": str(plate),
        "light_position": [0, 1.3, -1], "bottom_y": 0.95})
    assert code == 200, body
    assert body["frame_info"]["alpha_quality"]["upgraded"] is True
    assert body["frame_info"]["alpha_quality"]["used"] == 1024
    assert body["light"]["toward_camera"] is True
    assert any("1024" in w for w in body["warnings"])


def test_stage_api_alpha1024_fallback_honest(tmp_path, monkeypatch):
    from amvfx import backends, desktop_api, io_utils
    job = tmp_path / "job"
    (job / "source").mkdir(parents=True)
    (job / "alpha").mkdir()
    io_utils.save_png(str(job / "source" / "frame_0000.png"),
                      np.full((60, 80, 3), 0.3, np.float32))
    alpha = np.zeros((60, 80), np.float32)
    alpha[10:55, 30:50] = 1.0
    io_utils.save_png(str(job / "alpha" / "frame_0000.png"), alpha)
    (job / "manifest.json").write_text(json.dumps(
        {"request": {"alpha_size": 512}}))
    plate = tmp_path / "plate.png"
    io_utils.save_png(str(plate),
                      np.full((60, 80, 3), 0.6, np.float32))

    def boom(**kw):
        raise RuntimeError("model not downloaded")

    monkeypatch.setattr(backends, "BiRefNetOnnx", boom)
    code, body = desktop_api.handle("POST", "/api/stage", {
        "job_dir": str(job), "plate": str(plate)})
    assert code == 200, body
    assert body["frame_info"]["alpha_quality"]["used"] == 512
    assert any("unavailable" in w for w in body["warnings"])
