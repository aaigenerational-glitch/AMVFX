"""Stage placement bounds: extreme-aspect characters must not allocate
the full placed size before clipping (9 GiB MemoryError), placement
reports what is actually visible, and mismatched job alpha/depth
passes resample with a warning instead of hard-failing staging."""
import os

import numpy as np
import pytest

from amvfx import character_stage as cs
from amvfx import desktop_api


def test_panoramic_character_does_not_allocate_full_placed_size():
    char = np.zeros((2, 200000, 3), np.float32)
    char[:, 100000:, 0] = 1.0
    alpha = np.ones((2, 200000), np.float32)
    placed = cs.place_character(char, alpha, (100, 100), scale=0.9)
    assert placed["rgb"].shape == (100, 100, 3)
    assert placed["placement"]["box"][2] == 9000000  # placed width
    assert placed["placement"]["visible_box"] == [0, 10, 100, 90]
    assert placed["placement"]["clipped"] is True
    assert placed["placement"]["visible_fraction"] < 0.001
    # Centre of the panorama lands at plate centre.
    assert placed["rgb"][50, 10, 0] == pytest.approx(0.0, abs=0.05)
    assert placed["rgb"][50, 90, 0] == pytest.approx(1.0, abs=0.05)


def test_tall_character_bounded_and_pixels_match_full_resize():
    rng = np.random.default_rng(7)
    char = rng.random((400, 30, 3), dtype=np.float32)
    alpha = rng.random((400, 30), dtype=np.float32)
    placed = cs.place_character(char, alpha, (50, 80), scale=2.0,
                                center_x=0.5, bottom_y=1.0)
    x0, y0, out_w, out_h = placed["placement"]["box"]
    # Reference is a full PREMULTIPLIED resize (v0.210.0: straight
    # RGB+alpha resize bled transparent-pixel RGB into edges);
    # the bounded visible-window resize must match it pixel for
    # pixel, which is the invariant this test guards.
    full_a = cs._resize_bilinear(alpha, out_h, out_w)
    full_premult = cs._resize_bilinear(
        char * alpha[..., None], out_h, out_w)
    safe_a = np.where(full_a > 1e-6, full_a, 1.0)
    full_rgb = np.clip(np.where(
        full_a[..., None] > 1e-6,
        full_premult / safe_a[..., None], 0.0), 0.0, 1.0)
    vx, vy, vw, vh = placed["placement"]["visible_box"]
    assert np.allclose(
        placed["rgb"][vy:vy + vh, vx:vx + vw],
        full_rgb[vy - y0:vy - y0 + vh, vx - x0:vx - x0 + vw])
    assert np.allclose(
        placed["alpha"][vy:vy + vh, vx:vx + vw],
        full_a[vy - y0:vy - y0 + vh, vx - x0:vx - x0 + vw])


def test_fully_visible_placement_reports_unclipped():
    char = np.ones((40, 20, 3), np.float32)
    alpha = np.ones((40, 20), np.float32)
    placed = cs.place_character(char, alpha, (100, 100), scale=0.5)
    assert placed["placement"]["visible_fraction"] == 1.0
    assert placed["placement"]["clipped"] is False
    assert placed["placement"]["visible_box"] == \
        placed["placement"]["box"]


def test_fully_off_plate_placement_is_empty_not_crash():
    char = np.ones((40, 20, 3), np.float32)
    alpha = np.ones((40, 20), np.float32)
    placed = cs.place_character(char, alpha, (100, 100), scale=0.5,
                                center_x=2.0, bottom_y=1.0)
    assert placed["placement"]["visible_box"] is None
    assert placed["placement"]["visible_fraction"] == 0.0
    assert not placed["alpha"].any()


@pytest.mark.parametrize("bad", [None, "ab", (10.5, 10), (True, 10),
                                 (0, 10), (10,), (10, 10, 10), ("a", 10)])
def test_plate_shape_validation_is_value_error(bad):
    char = np.zeros((4, 4, 3), np.float32)
    alpha = np.ones((4, 4), np.float32)
    with pytest.raises(ValueError, match="plate_shape"):
        cs.place_character(char, alpha, bad)


def _write_job(tmp_path, alpha_shape, depth_shape):
    import cv2
    job = tmp_path / "clip_amvfx"
    for name, shape, value in (("source", (40, 60), 200),
                               ("alpha", alpha_shape, 255),
                               ("depth", depth_shape, 128)):
        folder = job / name
        folder.mkdir(parents=True)
        img = np.full((*shape, 3), value, np.uint8)
        assert cv2.imwrite(str(folder / "frame_0000.png"), img)
    plate = tmp_path / "plate.png"
    assert cv2.imwrite(str(plate), np.full((50, 80, 3), 90, np.uint8))
    return str(job), str(plate)


def test_stage_resamples_mismatched_job_passes_with_warnings(tmp_path):
    job, plate = _write_job(tmp_path, (20, 30), (10, 15))
    status, payload = desktop_api.handle(
        "POST", "/api/stage",
        {"job_dir": job, "plate": plate,
         "out": str(tmp_path / "out.png")})
    assert status == 200, payload
    joined = " ".join(payload["warnings"])
    assert "alpha pass is 30x20" in joined
    assert "depth pass is 15x10" in joined
    assert os.path.isfile(payload["path"])


def test_stage_warns_when_character_entirely_off_plate(tmp_path):
    job, plate = _write_job(tmp_path, (40, 60), (40, 60))
    status, payload = desktop_api.handle(
        "POST", "/api/stage",
        {"job_dir": job, "plate": plate, "center_x": 2.0,
         "out": str(tmp_path / "out.png")})
    assert status == 200, payload
    assert any("entirely off the plate" in w
               for w in payload["warnings"])
    assert payload["placement"]["visible_fraction"] == 0.0
