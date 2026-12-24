"""Phase 5 (John 2026-12-24): Poisson clean plate + background
depth on a synthetic wide-shot fixture — character removed,
background gradient continuity, depth hole filled, background
light responds to rig direction, no alpha-edge halo."""
import json
import os

import numpy as np
import pytest

from amvfx import clean_plate, io_utils, relight

H, W = 120, 200


def _wide_shot():
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float64)
    # Room: smooth gradient walls + floor band (harmonic-ish so
    # the true background is recoverable and measurable).
    bg = np.dstack([0.2 + 0.5 * xx / W,
                    0.3 + 0.3 * yy / H,
                    np.full((H, W), 0.45)])
    floor = np.clip((yy - 85) / 10.0, 0, 1)  # smooth floor band
    bg *= (1.0 - 0.3 * floor)[..., None]
    alpha = np.zeros((H, W))
    alpha[25:95, 82:122] = 1.0  # character block
    # Semi-transparent fringe ring (halo risk).
    alpha[23:25, 80:124] = 0.04
    alpha[95:97, 80:124] = 0.04
    alpha[25:95, 80:82] = 0.04
    alpha[25:95, 122:124] = 0.04
    source = bg.copy()
    source[alpha > 0.5] = [0.95, 0.1, 0.1]
    source[(alpha > 0) & (alpha <= 0.5)] = [0.9, 0.3, 0.3]
    depth = np.clip(0.25 + 0.45 * xx / W, 0, 1)
    depth_src = depth.copy()
    depth_src[alpha > 0.5] = 0.95  # character nearer than room
    return bg, source, alpha, depth, depth_src


def test_character_removed_and_gradient_continuous():
    bg, source, alpha, _, _ = _wide_shot()
    plate, hole, info = clean_plate.clean_plate_frame(source, alpha)
    assert info["converged"] and info["fallback"] is None
    # Character colour gone from the hole.
    assert plate[hole][:, 0].max() < 0.85
    # Fill tracks the true background (gradient continuity);
    # the floor step inside the hole is smoothed by design, so
    # the mean is the honest metric, not the max.
    err = np.abs(plate.astype(np.float64) - bg)[hole]
    assert err.mean() < 0.02
    # Boundary gradient at the hole's left/right edges: no step
    # beyond the background's own gradient scale.
    p = plate.astype(np.float64)
    for col in (79, 123):
        step = np.abs(p[30:85, col] - p[30:85, col + 1]).max()
        assert step < 0.05


def test_no_halo_at_alpha_edge():
    bg, source, alpha, _, _ = _wide_shot()
    plate, hole, _ = clean_plate.clean_plate_frame(
        source, alpha, dilate_px=0)
    fringe = (alpha > 0) & (alpha <= 0.5) & ~hole
    assert fringe.any()
    # Fringe pixels pulled toward background, away from the
    # character-coloured spill they started with.
    assert np.abs(plate[fringe].astype(np.float64)
                  - bg[fringe]).mean() < 0.05


def test_background_depth_hole_filled():
    _, _, alpha, depth, depth_src = _wide_shot()
    bgd, info = clean_plate.background_depth(depth_src, alpha)
    assert info["converged"]
    hole = clean_plate.dilate_mask(alpha > 0.05, 2)
    assert np.abs(bgd.astype(np.float64) - depth)[hole].max() < 0.02
    assert bgd[hole].max() < 0.9  # character depth spike gone


def test_background_light_responds_to_direction():
    # Depth ramp rising to the right: slope faces left, so a
    # left light (azimuth 270) brightens it vs a right light.
    plate = np.full((60, 120, 3), 0.5)
    ramp = np.tile(np.linspace(0.2, 0.8, 120), (60, 1))
    left = clean_plate.relight_background(
        plate, ramp, azimuth=270, elevation=20, amount=1.0)
    right = clean_plate.relight_background(
        plate, ramp, azimuth=90, elevation=20, amount=1.0)
    assert left.mean() > right.mean() + 0.01
    flat = clean_plate.relight_background(
        plate, np.full((60, 120), 0.5), azimuth=270,
        elevation=20, amount=1.0)
    assert np.abs(flat - 0.5).max() < 1e-6  # flat wall neutral
    assert np.abs(clean_plate.relight_background(
        plate, ramp, amount=0.0) - 0.5).max() < 1e-6


def test_full_frame_alpha_named_fallback():
    with pytest.raises(ValueError, match="no known background"):
        clean_plate.poisson_inpaint(
            np.zeros((10, 10, 3)), np.ones((10, 10), bool))


def _write_job(tmp_path, frames=3):
    bg, source, alpha, depth, depth_src = _wide_shot()
    job = tmp_path / "job"
    for name, arr in (("source", source),
                      ("alpha", np.dstack([alpha] * 3)),
                      ("depth", np.dstack([depth_src] * 3))):
        folder = job / name
        folder.mkdir(parents=True)
        for i in range(frames):
            io_utils.save_png(str(folder / f"frame_{i:04d}.png"),
                              arr.astype(np.float32))
    (job / "manifest.json").write_text(json.dumps(
        {"frames": frames, "fps": 24,
         "passes": ["source", "alpha", "depth"]}))
    return job


def test_export_hero_plate_depth_and_provenance(tmp_path):
    job = _write_job(tmp_path)
    result = clean_plate.export_clean_plate(
        str(job), mode="hero", hero_frame=1, bg_light_amount=0.6)
    out = result["out_dir"]
    assert result["frames"] == 3 and result["bg_depth"]
    assert result["bg_light"]["amount"] == 0.6
    assert any("hero-frame plate" in w for w in result["warnings"])
    assert any("not recovered" in w for w in result["warnings"])
    for folder in ("clean_plate", "bg_depth", "clean_plate_lit"):
        assert len(os.listdir(os.path.join(out, folder))) == 3
    saved = json.loads(open(os.path.join(
        out, "clean_plate.json")).read())
    assert saved["method"].startswith("poisson-harmonic")
    assert saved["solver"][0]["converged"]
    assert os.path.isfile(result["first_frame"])
    assert os.path.isfile(result["before_frame"])


def test_export_per_frame_and_missing_alpha_refused(tmp_path):
    job = _write_job(tmp_path, frames=2)
    result = clean_plate.export_clean_plate(str(job),
                                            mode="per-frame")
    assert len(result["solver"]) == 2
    bare = tmp_path / "bare"
    (bare / "source").mkdir(parents=True)
    io_utils.save_png(str(bare / "source" / "frame_0000.png"),
                      np.zeros((8, 8, 3), np.float32))
    with pytest.raises(ValueError, match="alpha pass"):
        clean_plate.export_clean_plate(str(bare))


def test_cli_and_api_and_presets(tmp_path):
    from amvfx import cli, desktop_api
    job = _write_job(tmp_path, frames=1)
    assert cli.main(["clean-plate", str(job)]) == 0
    status, body = desktop_api.handle(
        "POST", "/api/clean-plate", {"job_dir": str(job)})
    assert status == 200 and body["kind"] == "amvfx-clean-plate"
    status, body = desktop_api.handle(
        "POST", "/api/clean-plate", {"job_dir": 3})
    assert status == 400
    for name in ("crimson_key", "stage_spot", "night_rim",
                 "dual_rim", "neon_stage", "anime_window"):
        assert name in relight.preset_names()
        assert relight.preset_category(name)
        assert relight.preset_description(name)
        settings = relight.PRESETS[name][1]()
        assert settings.lights  # builds a real rig


def test_ui_doorway_controls_present():
    root = os.path.join(os.path.dirname(__file__), "..")
    html = open(os.path.join(
        root, "desktop/renderer/index.html")).read()
    js = open(os.path.join(root, "desktop/renderer/app.js")).read()
    for token in ("rel-clean-plate-group", "rel-clean-mode",
                  "rel-clean-hero", "rel-clean-dilate",
                  "rel-clean-bglight", "rel-clean-plate-btn",
                  "rel-clean-before", "rel-clean-after",
                  "stage-clean-plate"):
        assert token in html, token
    assert "/api/clean-plate" in js
    assert "clean_plate_export/clean_plate" in js
