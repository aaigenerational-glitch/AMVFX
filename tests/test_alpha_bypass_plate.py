import json
import os

import numpy as np

from amvfx import character_plate, io_utils, relight


def _job(tmp_path):
    job = tmp_path / "job"
    rng = np.random.default_rng(5)
    for name in relight.PASS_NAMES:
        d = job / name
        d.mkdir(parents=True)
        shape = (40, 60, 3) if name in ("source", "normal",
                                        "basecolor") else (40, 60)
        arr = rng.random(shape, dtype=np.float32)
        if name == "alpha":
            arr[:, :30] = 1.0
            arr[:, 30:] = 0.0
        io_utils.save_png(str(d / "frame_0000.png"), arr)
    (job / "manifest.json").write_text(json.dumps(
        {"frames": 1, "fps": 24, "passes": list(relight.PASS_NAMES)}))
    return str(job)


def test_alpha_bypass_alias():
    s = relight.RelightSettings.from_dict({"alpha_bypass": True})
    assert s.composite_alpha is False
    s2 = relight.RelightSettings.from_dict(
        {"alpha_bypass": True, "composite_alpha": True})
    assert s2.composite_alpha is True  # explicit wins
    s3 = relight.RelightSettings.from_dict({"alpha_bypass": "yes"})
    assert s3.composite_alpha is True and s3.adjustments


def test_bypass_relights_background():
    src = np.full((20, 20, 3), 0.5, dtype=np.float32)
    alpha = np.zeros((20, 20), dtype=np.float32)
    passes = {"alpha": alpha,
              "depth": np.full((20, 20), 0.5, dtype=np.float32),
              "normal": np.dstack([np.full((20, 20), 0.5),
                                   np.full((20, 20), 0.5),
                                   np.ones((20, 20))]).astype(np.float32)}
    kept = relight.relight_frame(src, passes, {"composite_alpha": True})
    whole = relight.relight_frame(src, passes, {"alpha_bypass": True})
    assert np.allclose(kept, src, atol=0.02)  # background protected
    assert not np.allclose(whole, src, atol=0.02)


def test_character_plate_export(tmp_path):
    job = _job(tmp_path)
    r = character_plate.export_character_plate(job)
    assert r["frames"] == 1 and "alpha" in r["passes"]
    assert os.path.isfile(os.path.join(r["out_dir"], "plate.json"))
    assert os.path.isfile(r["first_frame"])
    import cv2
    rgba = cv2.imread(r["first_frame"], cv2.IMREAD_UNCHANGED)
    assert rgba.shape[2] == 4
    assert rgba[:, :30, 3].mean() > 200  # character opaque
    assert rgba[:, 30:, 3].mean() < 55   # background transparent


def test_plate_needs_alpha(tmp_path):
    job = tmp_path / "j"
    (job / "source").mkdir(parents=True)
    io_utils.save_png(str(job / "source" / "frame_0000.png"),
                      np.zeros((8, 8, 3), dtype=np.float32))
    (job / "manifest.json").write_text('{"frames":1,"fps":24}')
    try:
        character_plate.export_character_plate(str(job))
        raise AssertionError("should refuse")
    except ValueError as e:
        assert "alpha" in str(e)
