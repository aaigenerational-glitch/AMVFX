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
    with pytest.raises(ValueError):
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


def test_keyframed_light_animation():
    s = relight.RelightSettings()
    s.light("key").azimuth = 350
    s.light("key").intensity = 1.0
    s.light("key").color = "#000000"
    s.animation = {"easing": "linear", "end": {
        "key": {"azimuth": 10, "intensity": 2.0, "color": "#ffffff"},
        "exposure": 0.5}}
    start = relight.interpolated_settings(s, 0)
    mid = relight.interpolated_settings(s, 0.5)
    end = relight.interpolated_settings(s, 1)
    assert start.light("key").azimuth == 350
    assert mid.light("key").azimuth == 0  # shortest arc across 360/0
    assert mid.light("key").intensity == 1.5
    assert mid.light("key").color == "#808080"
    assert end.light("key").azimuth == 10 and end.exposure == 0.5
    assert s.light("key").azimuth == 350  # original untouched
    # smooth easing is slower than linear in the first quarter
    s.animation["easing"] = "smooth"
    assert relight.interpolated_settings(s, 0.25).light("key").intensity < 1.25
    # junk animation from imported settings is dropped, never crashes
    bad = relight.RelightSettings.from_dict(
        {"animation": {"end": {"key": {"azimuth": "x"}, "nope": {}}},
         "lights": ["junk", {"name": "key", "azimuth": 100}]})
    assert bad.animation == {} and bad.light("key").azimuth == 100
    assert relight.interpolated_settings(bad, 0.5) is bad


def test_animated_relight_job_and_cli(tmp_path, capsys):
    from amvfx import cli, io_utils
    src, passes = sphere_passes(48)
    job = tmp_path / "job"
    for i in range(3):
        io_utils.save_png(str(job / "source" / f"frame_{i:04d}.png"), src)
        for name, arr in passes.items():
            io_utils.save_png(str(job / name / f"frame_{i:04d}.png"), arr)
    # CLI path also covers the progress-callback arity bug fix
    rc = cli.relight_main([str(job), "--end-set", "key.azimuth=90",
                           "--end-set", "key.intensity=2.5",
                           "--easing", "smooth"])
    assert rc == 0
    saved = json.loads((job / "relight_settings.json").read_text())
    assert saved["animated"] is True
    assert saved["settings"]["animation"]["end"]["key"]["azimuth"] == 90
    import cv2
    first = cv2.imread(str(job / "relit" / "frame_0000.png")).astype(float)
    last = cv2.imread(str(job / "relit" / "frame_0002.png")).astype(float)
    assert abs(first.mean() - last.mean()) > 0.5  # light actually moved


def test_mid_keyframe_animation():
    s = relight.RelightSettings()
    s.light("key").azimuth = 350
    s.light("key").intensity = 1.0
    s.animation = {"easing": "linear", "mid_at": 0.5,
                   "mid": {"key": {"azimuth": 10, "intensity": 3.0}},
                   "end": {"key": {"azimuth": 90, "intensity": 2.0},
                           "exposure": 0.5}}
    at = lambda t: relight.interpolated_settings(s, t)
    assert at(0).light("key").azimuth == 350
    assert at(0.25).light("key").azimuth == 0  # shortest arc, segment 1
    assert at(0.5).light("key").azimuth == 10
    assert at(0.5).light("key").intensity == 3.0  # mid peak reached
    assert at(0.75).light("key").azimuth == 50
    assert at(0.75).light("key").intensity == 2.5
    assert at(1).light("key").azimuth == 90
    # exposure set only at end animates the whole clip, not just segment 2
    assert at(0.5).exposure == 0.75
    # mid with no end: values hold after mid_at
    s.animation = {"mid_at": 0.25, "mid": {"key": {"intensity": 3.0}}}
    assert at(0.125).light("key").intensity == 2.0
    assert at(0.25).light("key").intensity == 3.0
    assert at(1).light("key").intensity == 3.0
    # mid_at is clamped into the clip; junk/non-finite values dropped
    cleaned = relight.clean_animation(
        {"mid_at": 7, "mid": {"key": {"azimuth": float("inf"),
                                      "intensity": 2}},
         "end": {"exposure": float("nan")}})
    assert cleaned["mid_at"] == 0.95
    assert cleaned["mid"] == {"key": {"intensity": 2.0}}
    assert cleaned["end"] == {}


def test_mid_keyframe_cli(tmp_path, capsys):
    from amvfx import cli, io_utils
    src, passes = sphere_passes(32)
    job = tmp_path / "job"
    for i in range(3):
        io_utils.save_png(str(job / "source" / f"frame_{i:04d}.png"), src)
        for name, arr in passes.items():
            io_utils.save_png(str(job / name / f"frame_{i:04d}.png"), arr)
    rc = cli.relight_main([str(job), "--mid-set", "key.intensity=3",
                           "--mid-at", "0.5",
                           "--end-set", "key.intensity=0.5"])
    assert rc == 0
    saved = json.loads((job / "relight_settings.json").read_text())
    anim = saved["settings"]["animation"]
    assert anim["mid"]["key"]["intensity"] == 3
    assert anim["mid_at"] == 0.5 and anim["end"]["key"]["intensity"] == 0.5
    with pytest.raises(SystemExit):
        cli.relight_main([str(job), "--mid-set", "key.intensity=3",
                          "--mid-at", "1.5"])


def test_imported_settings_are_sanitised():
    s = relight.RelightSettings.from_dict({
        "exposure": "abc", "ambient_intensity": float("nan"),
        "cel_steps": 99, "style": "watercolour",
        "ambient_color": "not-a-colour", "composite_alpha": "yes",
        "lights": [{"name": "key", "azimuth": "x", "kind": "laser",
                    "color": "#zzz", "enabled": "maybe"}],
        "fill": {"intensity": float("inf")}})
    d = relight.RelightSettings()
    assert s.exposure == d.exposure
    assert s.ambient_intensity == d.ambient_intensity
    assert s.cel_steps == 6 and s.style == "anime"
    assert s.ambient_color == d.ambient_color
    assert s.composite_alpha is True
    key = s.light("key")
    assert key.azimuth == relight.Light().azimuth
    assert key.kind == "point" and key.enabled is True
    # canonical lights restored even when the import lists only one,
    # so an animation naming another light cannot KeyError
    assert {l.name for l in s.lights} >= {"key", "fill", "rim", "back"}
    assert s.light("fill").intensity == d.light("fill").intensity
    src, passes = sphere_passes(32)
    out = relight.relight_frame(src, passes, s)
    assert np.isfinite(out).all()


def test_pass_shape_mismatch_is_a_clear_error():
    src, passes = sphere_passes(32)
    bad = dict(passes, depth=np.zeros((16, 16), np.float32))
    with pytest.raises(ValueError, match="depth pass shape"):
        relight.relight_frame(src, bad)
    bad = dict(passes, normal=np.zeros((32, 32, 2), np.float32))
    with pytest.raises(ValueError, match="normal pass needs"):
        relight.relight_frame(src, bad)
    with pytest.raises(ValueError, match="finite"):
        relight.hex_to_rgb((float("nan"), 0, 0))
    with pytest.raises(ValueError, match="finite"):
        relight.rgb_to_hex((float("inf"), 0, 0))


def test_pingpong_loop_returns_to_start():
    s = relight.RelightSettings()
    start_az = s.light("key").azimuth
    s.animation = {"easing": "linear", "loop": "pingpong",
                   "end": {"key": {"azimuth": start_az + 90.0,
                                   "intensity": 3.0},
                           "exposure": 2.0}}
    at = lambda t: relight.interpolated_settings(s, t)
    assert at(0.0).light("key").azimuth == pytest.approx(start_az)
    # end values at the midpoint, back to start on the last frame
    assert at(0.5).light("key").intensity == pytest.approx(3.0)
    assert at(0.5).exposure == pytest.approx(2.0)
    assert at(1.0).light("key").azimuth == pytest.approx(start_az)
    assert at(1.0).exposure == pytest.approx(s.exposure)
    # symmetric around the midpoint
    assert at(0.25).light("key").intensity == pytest.approx(
        at(0.75).light("key").intensity)
    # junk loop values are dropped, plain animation unchanged
    cleaned = relight.clean_animation(
        {"loop": "sideways", "end": {"exposure": 2.0}})
    assert "loop" not in cleaned
    assert relight.clean_animation(
        {"loop": "pingpong", "end": {"exposure": 2.0}})["loop"] == "pingpong"


def test_pingpong_and_global_keyframe_cli(tmp_path, capsys):
    from amvfx import cli, io_utils
    src, passes = sphere_passes(32)
    job = tmp_path / "job"
    for i in range(3):
        io_utils.save_png(str(job / "source" / f"frame_{i:04d}.png"), src)
        for name, arr in passes.items():
            io_utils.save_png(str(job / name / f"frame_{i:04d}.png"), arr)
    rc = cli.relight_main([str(job), "--loop", "pingpong",
                           "--end-set", "key.intensity=3",
                           "--end-set", "exposure=1.8"])
    assert rc == 0
    saved = json.loads((job / "relight_settings.json").read_text())
    anim = saved["settings"]["animation"]
    assert anim["loop"] == "pingpong"
    assert anim["end"]["exposure"] == 1.8
    with pytest.raises(SystemExit):
        cli.relight_main([str(job), "--loop", "pingpong"])
