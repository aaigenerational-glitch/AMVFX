"""Tests for amvfx/relight.py — anime relighting from ALL passes."""
import json

import numpy as np
import pytest

from amvfx import relight


def sphere_passes(size=64):
    """Synthetic anime-ish subject: sphere with full PBR pass set."""
    y, x = np.mgrid[0:size, 0:size].astype(np.float32)
    cx = cy = (size - 1) / 2
    r = size * 0.36
    d2 = ((x - cx) / r) ** 2 + ((y - cy) / r) ** 2
    inside = d2 < 1.0
    nz = np.sqrt(np.clip(1 - d2, 0, 1))
    nx, ny = (x - cx) / r, (cy - y) / r
    normal = np.stack([nx, ny, nz], axis=2) * 0.5 + 0.5
    normal[~inside] = [0.5, 0.5, 1.0]
    depth = np.where(inside, 0.55 + 0.4 * nz, 0.15).astype(np.float32)
    base = np.zeros((size, size, 3), np.float32)
    base[..., 0], base[..., 1], base[..., 2] = 0.95, 0.75, 0.65
    base[~inside] = [0.15, 0.2, 0.45]
    source = base.copy()
    # dark line-art ring
    ring = inside & (d2 > 0.92)
    source[ring] = 0.02
    rough = np.full((size, size), 0.35, np.float32)
    rough[:, size // 2:] = 0.9  # right half matte
    return source, {
        "alpha": inside.astype(np.float32), "depth": depth,
        "normal": normal.astype(np.float32), "basecolor": base,
        "roughness": rough,
        "metallic": np.zeros((size, size), np.float32),
        "specular": np.full((size, size, 3), 0.04, np.float32),
        "ao": np.where(inside, 0.85, 1.0).astype(np.float32),
    }


def test_all_passes_used_and_output_valid():
    src, passes = sphere_passes()
    out, comp = relight.relight_frame(src, passes, return_components=True)
    assert out.shape == src.shape
    assert np.isfinite(out).all() and out.min() >= 0 and out.max() <= 1
    for name in ("alpha", "depth", "normal", "basecolor", "roughness",
                 "metallic", "specular", "ao"):
        assert name in comp["used_passes"], name
    assert comp["derived"] == []


def test_key_light_side_is_brighter_and_moves():
    src, passes = sphere_passes()
    left = relight.RelightSettings()
    left.light("fill").enabled = left.light("rim").enabled = False
    left.light("key").azimuth = 270  # from camera-left
    out_l = relight.relight_frame(src, passes, left)
    right = relight.RelightSettings()
    right.light("fill").enabled = right.light("rim").enabled = False
    right.light("key").azimuth = 90
    out_r = relight.relight_frame(src, passes, right)
    h, w = src.shape[:2]
    assert out_l[h // 2, w // 4].mean() > out_l[h // 2, 3 * w // 4].mean()
    assert out_r[h // 2, 3 * w // 4].mean() > out_r[h // 2, w // 4].mean()


def test_missing_passes_degrade_with_provenance():
    src, passes = sphere_passes()
    lite = {k: passes[k] for k in ("alpha", "depth", "normal", "ao")}
    out, comp = relight.relight_frame(src, lite, return_components=True)
    assert np.isfinite(out).all()
    assert any("basecolor" in d for d in comp["derived"])
    out2, comp2 = relight.relight_frame(src, {}, return_components=True)
    assert np.isfinite(out2).all() and len(comp2["derived"]) >= 4


def test_cel_steps_band_the_diffuse():
    src, passes = sphere_passes()
    smooth = relight.RelightSettings(cel_steps=0)
    cel = relight.RelightSettings(cel_steps=3, cel_softness=0.05)
    _, cs = relight.relight_frame(src, passes, smooth,
                                  return_components=True)
    _, cc = relight.relight_frame(src, passes, cel,
                                  return_components=True)
    uniq_s = len(np.unique(np.round(cs["diffuse_light"][..., 0], 3)))
    uniq_c = len(np.unique(np.round(cc["diffuse_light"][..., 0], 3)))
    assert uniq_c < uniq_s


def test_roughness_and_metallic_change_specular():
    src, passes = sphere_passes()
    shiny = dict(passes, roughness=np.full_like(passes["roughness"], 0.05))
    matte = dict(passes, roughness=np.full_like(passes["roughness"], 1.0))
    _, a = relight.relight_frame(src, shiny, return_components=True)
    _, b = relight.relight_frame(src, matte, return_components=True)
    assert a["specular"].max() > b["specular"].max()
    metal = dict(passes, metallic=np.ones_like(passes["metallic"]))
    out_m = relight.relight_frame(src, metal)
    out_d = relight.relight_frame(src, passes)
    assert not np.allclose(out_m, out_d)


def test_alpha_composites_background_and_lineart_stays_dark():
    src, passes = sphere_passes()
    out = relight.relight_frame(src, passes)
    assert np.allclose(out[2, 2], src[2, 2], atol=0.02)  # background kept
    h = src.shape[0]
    ring_px = out[h // 2, int(h * 0.5 + h * 0.35)]
    assert ring_px.mean() < 0.35  # line art not blown out


def test_presets_roundtrip_and_overrides():
    for name in relight.preset_names():
        s = relight.preset_settings(name)
        again = relight.RelightSettings.from_dict(
            json.loads(json.dumps(s.to_dict())))
        assert again.to_dict() == s.to_dict(), name
    s = relight.preset_settings("sunset")
    relight.apply_overrides(s, ["key.intensity=2.5", "cel_steps=4"])
    assert s.light("key").intensity == 2.5 and s.cel_steps == 4
    with pytest.raises(ValueError):
        relight.apply_overrides(s, ["nope=1"])
    with pytest.raises(KeyError):
        relight.preset_settings("nope")


def test_relight_job_folder(tmp_path):
    from amvfx import io_utils
    src, passes = sphere_passes(48)
    job = tmp_path / "job"
    io_utils.save_png(str(job / "source" / "frame_0000.png"), src)
    for name, arr in passes.items():
        io_utils.save_png(str(job / name / "frame_0000.png"), arr)
    record = relight.relight_job(str(job), preset="neon_night")
    assert (job / "relit" / "frame_0000.png").exists()
    saved = json.loads((job / "relight_settings.json").read_text())
    assert saved["preset"] == "neon_night"
    assert "normal" in record["used_passes"]


def test_video_features_spot_style_look_depth_levels():
    # From the full AvoidAEP tutorial: point/spot/rim light types,
    # drag position + depth, Shadows/Look tabs (contrast/glow),
    # Realistic vs Anime style, depth Levels cleanup.
    src, passes = sphere_passes()
    spot = relight.RelightSettings()
    spot.light("key").kind = "spot"
    spot.light("key").cone_angle = 18
    point = relight.RelightSettings()
    assert not np.allclose(relight.relight_frame(src, passes, spot),
                           relight.relight_frame(src, passes, point))
    moved = relight.RelightSettings()
    moved.light("key").x = -1.2
    assert not np.allclose(relight.relight_frame(src, passes, moved),
                           relight.relight_frame(src, passes, point))
    realistic = relight.RelightSettings(style="realistic", cel_steps=4)
    anime = relight.RelightSettings(style="anime", cel_steps=0)
    assert not np.allclose(relight.relight_frame(src, passes, realistic),
                           relight.relight_frame(src, passes, anime))
    look = relight.RelightSettings(contrast=1.5, glow_strength=1.2,
                                   glow_threshold=0.3)
    out = relight.relight_frame(src, passes, look)
    assert np.isfinite(out).all() and out.max() <= 1
    levels = relight.RelightSettings(depth_black=0.2, depth_white=0.8,
                                     depth_gamma=1.4)
    assert not np.allclose(relight.relight_frame(src, passes, levels),
                           relight.relight_frame(src, passes, point))


def test_preset_previews_render_on_users_clip(tmp_path):
    from amvfx import io_utils
    src, passes = sphere_passes(48)
    job = tmp_path / "job"
    io_utils.save_png(str(job / "source" / "frame_0000.png"), src)
    for name, arr in passes.items():
        io_utils.save_png(str(job / name / "frame_0000.png"), arr)
    previews = relight.preset_previews(str(job))
    assert [p["preset"] for p in previews] == relight.preset_names()
    for item in previews:
        assert item["label"]
        import os
        assert os.path.exists(item["path"])
    # previews actually differ per preset (not stock images)
    import cv2
    imgs = [cv2.imread(p["path"]).astype(float) for p in previews]
    assert abs(imgs[0].mean() - imgs[2].mean()) > 1.0
