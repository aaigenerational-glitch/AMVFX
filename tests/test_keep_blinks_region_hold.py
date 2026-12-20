"""Keep-blinks + character-region hold detection (research #5/#6).

The full-frame guards dilute blink-sized motion on a large frame:
Ultra's changed-pixel budget at ~1080p is ~83 pixels, so a 4x4 eye
closing in a wide shot reused the previous pass and froze the
blink. keep_blinks (default on) adds a grid-cell guard -- the
worst 32px cell (plus a half-offset grid) must stay quiet -- while
diffuse grain keeps every profile's tolerance. Explicitly off is
the legacy full-frame-only behaviour.
"""
import numpy as np
import pytest

from amvfx import settings, speed, suggest
from amvfx.pipeline import generate, make_hold_report, request_fingerprint

ULTRA = speed.PROFILES["ultra"]["hold_threshold"]


def _blink_frame(shape=(576, 1024), at=(100, 200), size=4):
    base = np.full(shape + (3,), 0.5, dtype=np.float32)
    blink = base.copy()
    y, x = at
    blink[y:y + size, x:x + size] = 0.0  # an eye closing
    return base, blink


def test_blink_not_held_with_keep_blinks_held_without():
    base, blink = _blink_frame()
    # Legacy full-frame guards dilute the blink under Ultra's
    # budget and call it a hold...
    assert speed.is_held(base, blink, ULTRA, keep_blinks=False)
    # ...the region guard (and the default) break the hold.
    assert not speed.is_held(base, blink, ULTRA, keep_blinks=True)
    assert not speed.is_held(base, blink, ULTRA)


def test_blink_straddling_cell_boundary_still_breaks_hold():
    # Centred on a 32px grid corner: each plain-grid cell sees
    # only 4 changed pixels; the half-offset grid sees all 16.
    base, blink = _blink_frame(at=(30, 30))
    assert speed.is_held(base, blink, ULTRA, keep_blinks=False)
    assert not speed.is_held(base, blink, ULTRA, keep_blinks=True)


def test_static_frame_still_held():
    base, _ = _blink_frame()
    for threshold in (ULTRA, 0.001, 0.0005, 0.0):
        assert speed.is_held(base, base.copy(), threshold)
        assert speed.is_held(base, base.copy(), threshold,
                             keep_blinks=False)


def test_grain_tolerance_preserved_per_profile():
    base, _ = _blink_frame()
    for name, profile in speed.PROFILES.items():
        threshold = profile["hold_threshold"]
        if threshold == 0:
            continue  # Quality is exact-only, grain included
        grainy = base + threshold * 0.8  # diffuse, under threshold
        assert speed.is_held(base, grainy, threshold), name
        assert speed.is_held(base, grainy, threshold,
                             keep_blinks=False), name


def test_diffuse_sparse_noise_still_holds_but_concentrated_breaks():
    base, _ = _blink_frame()
    diffuse = base.copy()
    # 20 strongly-changed pixels, one per region: inside Ultra's
    # global budget at this size (~23px) and no cell concentrates
    # them.
    for i in range(20):
        diffuse[16 + (i // 10) * 64, 16 + (i % 10) * 96] = 0.0
    assert speed.is_held(base, diffuse, ULTRA)
    concentrated = base.copy()
    concentrated[100:106, 200:210] = 0.0  # same order, one region
    assert not speed.is_held(base, concentrated, ULTRA)


def test_keep_blinks_strict_bool_and_defaults():
    assert speed.resolve()["keep_blinks"] is True
    assert speed.resolve(keep_blinks=False)["keep_blinks"] is False
    assert speed.resolve(keep_blinks=None)["keep_blinks"] is True
    assert speed.effective_settings()["keep_blinks"] is True
    assert speed.effective_settings(
        keep_blinks=False)["keep_blinks"] is False
    with pytest.raises(ValueError):
        speed.resolve(keep_blinks="false")
    base, blink = _blink_frame()
    with pytest.raises(ValueError):
        speed.is_held(base, blink, ULTRA, keep_blinks="false")
    # Settings: default on, strict bool, bad value repaired to on.
    assert settings.DEFAULT_SETTINGS["keep_blinks"] is True
    assert settings.validate_settings(
        {"keep_blinks": False})["keep_blinks"] is False
    warnings = []
    out = settings.validate_settings({"keep_blinks": "false"},
                                     warnings)
    assert out["keep_blinks"] is True and warnings


def test_pipeline_generate_threads_keep_blinks():
    base, blink = _blink_frame()
    _, prov = generate([base, blink], profile="lite",
                       passes=["source"], speed_profile="ultra")
    assert "hold_frames" not in prov
    assert prov["hold_report"]["keep_blinks"] is True
    _, prov = generate([base, blink], profile="lite",
                       passes=["source"], speed_profile="ultra",
                       keep_blinks=False)
    assert prov["hold_frames"].startswith("1/2")
    assert "keep-blinks off" in prov["hold_frames"]
    assert prov["hold_report"]["keep_blinks"] is False
    assert make_hold_report(0, 2, ULTRA)["keep_blinks"] is True


def _fingerprint(tmp_path, keep_blinks, threshold=ULTRA):
    clip = tmp_path / "clip.mp4"
    if not clip.exists():  # mtime is part of the identity
        clip.write_bytes(b"fake")
    return request_fingerprint(
        str(clip), profile="lite", passes=["alpha"],
        alpha_quality=False, marigold_steps=0,
        normal_format="opengl", normal_backend="auto",
        alpha_backend="birefnet", key_color="green",
        key_similarity=0.25, key_smoothness=0.15, max_frames=0,
        max_width=0, start_frame=0, end_frame=0,
        output_mode="sequence", exr_companion=False,
        image_format="png", video_container="mp4",
        video_codec="h264", video_crf=18, export_fps=0,
        device="auto",
        speed_settings={"alpha_size": 512, "depth_size": 196,
                        "marigold_steps": 1,
                        "encode_preset": "ultrafast",
                        "hold_threshold": threshold,
                        "keep_blinks": keep_blinks,
                        "alpha_quality": False})


def test_fingerprint_distinguishes_keep_blinks(tmp_path):
    on = _fingerprint(tmp_path, True)
    off = _fingerprint(tmp_path, False)
    assert on["speed"]["keep_blinks"] is True
    assert off["speed"]["keep_blinks"] is False
    assert on != off  # a blink-safe job never resumes a legacy one
    # At Quality's exact-only threshold it decides nothing and
    # canonicalises away instead of busting the resume cache.
    exact_on = _fingerprint(tmp_path, True, threshold=0.0)
    exact_off = _fingerprint(tmp_path, False, threshold=0.0)
    assert exact_on["speed"]["keep_blinks"] is None
    assert exact_on == exact_off


def test_suggest_measures_and_recommends_keep_blinks():
    base, blink = _blink_frame(shape=(288, 512))
    # Balanced threshold on signatures this size: the blink pair
    # is not a hold with the guard, whatever the legacy count.
    stats_on = suggest.analyse_frames([base, blink, blink])
    stats_off = suggest.analyse_frames([base, blink, blink],
                                       keep_blinks=False)
    assert stats_on["hold_ratio"] == 0.5  # only the static pair
    assert stats_off["hold_ratio"] >= stats_on["hold_ratio"]
    assert suggest.suggest(240, 1920, 1080)["keep_blinks"] is True
    assert suggest.suggest(
        240, 1920, 1080, keep_blinks=False)["keep_blinks"] is False
    # Junk sanitises to the safe default, never silently off.
    assert suggest.suggest(
        240, 1920, 1080, keep_blinks="false")["keep_blinks"] is True


def test_desktop_and_cli_surfaces_carry_keep_blinks():
    import pathlib
    root = pathlib.Path(__file__).resolve().parent.parent
    app_js = (root / "desktop/renderer/app.js").read_text()
    index = (root / "desktop/renderer/index.html").read_text()
    assert 'id="gen-keep-blinks" checked' in index
    assert "gen-keep-blinks" in app_js
    assert "keep_blinks: $(\"gen-keep-blinks\").checked" in app_js
    api = (root / "amvfx/desktop_api.py").read_text()
    assert "_keep_blinks(body)" in api
    cli = (root / "amvfx/cli.py").read_text()
    assert "--no-keep-blinks" in cli
    assert "keep_blinks=args.keep_blinks" in cli
