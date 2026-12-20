"""Gobo shadows, god rays, shadow tint, Anime Window, Z-Stack
(clean-room Volumetric Relight reel reference, 2026-12-20)."""
import json
import os

import numpy as np
import pytest

from amvfx import relight, suggest, system_check, zstack


def frame(h=64, w=96):
    src = np.full((h, w, 3), 0.6, np.float32)
    depth = np.linspace(0, 1, w)[None, :].repeat(h, 0).astype(np.float32)
    return src, {"depth": depth}


def test_gobo_patterns_block_light_and_differ():
    src, passes = frame()
    base = relight.relight_frame(src, passes)
    for pattern in ("blinds", "foliage", "caustics"):
        s = relight.RelightSettings(
            gobo_pattern=pattern, gobo_strength=0.9)
        out, comp = relight.relight_frame(src, passes, s,
                                          return_components=True)
        assert comp["gobo"] is not None
        assert comp["gobo"].min() < 0.5 < comp["gobo"].max()
        assert out.mean() < base.mean(), pattern
    # blinds stripes: row profile varies strongly
    s = relight.RelightSettings(gobo_pattern="blinds",
                                gobo_strength=0.9, gobo_angle=0)
    _, comp = relight.relight_frame(src, passes, s,
                                    return_components=True)
    assert comp["gobo"].mean(axis=1).std() > 0.05


def test_gobo_moves_with_key_light_and_angle():
    src, passes = frame()
    def gobo(az, angle=0):
        s = relight.RelightSettings(gobo_pattern="blinds",
                                    gobo_strength=0.9,
                                    gobo_angle=angle)
        s.light("key").azimuth = az
        _, comp = relight.relight_frame(src, passes, s,
                                        return_components=True)
        return comp["gobo"]
    assert not np.allclose(gobo(270), gobo(90))
    assert not np.allclose(gobo(315, 0), gobo(315, 45))


def test_gobo_custom_image_and_missing_image(tmp_path):
    from amvfx import io_utils
    pattern = np.zeros((32, 32), np.float32)
    pattern[:, :16] = 1.0
    path = str(tmp_path / "gobo.png")
    io_utils.save_png(path, pattern)
    src, passes = frame()
    s = relight.RelightSettings(gobo_pattern="custom",
                                gobo_strength=0.9, gobo_image=path)
    _, comp = relight.relight_frame(src, passes, s,
                                    return_components=True)
    assert comp["gobo"] is not None and comp["gobo"].std() > 0.1
    s2 = relight.RelightSettings(
        gobo_pattern="custom", gobo_strength=0.9,
        gobo_image=str(tmp_path / "nope.png"))
    out, comp2 = relight.relight_frame(src, passes, s2,
                                       return_components=True)
    assert comp2["gobo"] is None
    assert any("gobo=custom" in d for d in comp2["derived"])
    assert np.isfinite(out).all()


def test_god_rays_depth_aware_and_gobo_streaked():
    src, passes = frame()
    s = relight.RelightSettings(god_rays_strength=1.0)
    out, comp = relight.relight_frame(src, passes, s,
                                      return_components=True)
    rays = comp["god_rays"]
    assert rays is not None and rays.max() > 0.05
    # depth 1=near on the right: rays weaker over near subject
    assert rays[:, :12].mean() > rays[:, -12:].mean()
    base = relight.relight_frame(src, passes)
    assert out.mean() > base.mean()
    s2 = relight.RelightSettings(god_rays_strength=1.0,
                                 gobo_pattern="blinds",
                                 gobo_strength=0.9)
    _, comp2 = relight.relight_frame(src, passes, s2,
                                     return_components=True)
    assert not np.allclose(comp2["god_rays"], rays)


def test_shadow_tint_colours_shadow():
    src, passes = frame()
    kw = dict(gobo_pattern="blinds", gobo_strength=1.0)
    plain = relight.relight_frame(
        src, passes, relight.RelightSettings(**kw))
    tinted = relight.relight_frame(
        src, passes, relight.RelightSettings(
            shadow_tint="#2244ff", shadow_tint_strength=1.0, **kw))
    # blue channel gains relative to red in tinted shadows
    assert (tinted[..., 2] - tinted[..., 0]).mean() > \
        (plain[..., 2] - plain[..., 0]).mean() + 0.02


def test_anime_window_preset_and_settings_cleaning():
    assert "anime_window" in relight.preset_names()
    s = relight.preset_settings("anime_window")
    assert s.gobo_pattern == "blinds" and s.god_rays_strength > 0
    assert s.shadow_tint_strength > 0
    src, passes = frame()
    out = relight.relight_frame(src, passes, s)
    assert np.isfinite(out).all()
    bad = relight.RelightSettings.from_dict(
        {"gobo_pattern": "disco", "gobo_strength": 5,
         "shadow_tint": "junk", "god_rays_strength": "x"})
    assert bad.gobo_pattern == "none" and bad.gobo_strength == 1.0
    assert bad.adjustments
    round_trip = relight.RelightSettings.from_dict(s.to_dict())
    assert round_trip.gobo_pattern == "blinds"


def test_band_masks_partition():
    depth = np.linspace(0, 1, 50)[None, :].repeat(10, 0)
    masks = zstack.band_masks(depth, 6)
    assert len(masks) == 6
    assert np.allclose(np.sum(masks, axis=0), 1.0, atol=1e-5)
    # band 0 nearest = right side (depth 1)
    assert masks[0][:, -1].mean() > masks[0][:, 0].mean()
    assert masks[-1][:, 0].mean() > masks[-1][:, -1].mean()
    with pytest.raises(ValueError):
        zstack.band_masks(depth, 1)


def test_zstack_job_export(tmp_path):
    from amvfx import io_utils
    job = tmp_path / "clip_amvfx"
    for name in ("source", "depth", "alpha"):
        (job / name).mkdir(parents=True)
    src, passes = frame(32, 48)
    for i in range(2):
        io_utils.save_png(str(job / "source" / f"frame_{i:04d}.png"),
                          src)
        io_utils.save_png(str(job / "depth" / f"frame_{i:04d}.png"),
                          passes["depth"])
        io_utils.save_png(str(job / "alpha" / f"frame_{i:04d}.png"),
                          np.ones((32, 48), np.float32))
    (job / "manifest.json").write_text(json.dumps(
        {"app": "AMVFX", "frames": 2, "fps": 24}))
    manifest = zstack.zstack_job(str(job), layers=4)
    assert manifest["layers"] == 4 and manifest["frames"] == 2
    assert manifest["bands"][0]["ae_z"] == 0
    assert manifest["bands"][-1]["ae_z"] > 0
    for band in manifest["bands"]:
        f = job / "zstack" / band["folder"] / "frame_0000.png"
        assert f.exists()
        rgb, alpha = io_utils.load_image_rgba(str(f))
        assert rgb.shape[2] == 3 and alpha.shape == rgb.shape[:2]
        assert alpha.max() > 0.5  # band alpha preserved, not opaque
    assert (job / "zstack" / "zstack.json").exists()
    with pytest.raises(RuntimeError):
        zstack.zstack_job(str(tmp_path / "empty"))


def test_vram_mode_labels():
    verdicts = system_check.profile_verdicts(
        {"onnx_ok": True, "onnx_gpu": True, "models": {},
         "torch": {"cuda_available": True, "vram_gb": 8}})
    modes = {(v["profile"], v["speed_profile"]): v["vram_mode"]
             for v in verdicts}
    assert "light" in modes[("lite", "quality")]
    assert "light" in modes[("gpu", "ultra")]
    assert "full" in modes[("gpu", "quality")]
    assert all("est." in v["detail"] for v in verdicts)
    assert "vram_mode" in suggest.suggest()


def test_surfaces_carry_gobo_rays_zstack():
    root = os.path.join(os.path.dirname(__file__), "..")
    def read(*parts):
        with open(os.path.join(root, *parts), encoding="utf-8") as f:
            return f.read()
    assert "rel-gobo" in read("desktop", "renderer", "index.html")
    assert "gobo_pattern" in read("desktop", "renderer", "app.js")
    cep = read("AE", "cep-extension", "client", "main.js")
    assert "anime_window" in cep and "god_rays_strength" in cep
    assert "amvfxBuildZStackJson" in read(
        "AE", "cep-extension", "host", "AMVFX_Host.jsx")
    panel = read("AE", "AMVFX_Panel.jsx")
    assert "Anime Window" in panel and "btnZStack" in panel
    assert "Z-Stack" in read("Blender Export",
                             "amvfx_blender_export", "__init__.py")
