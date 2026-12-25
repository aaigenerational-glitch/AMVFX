"""Overnight bundle 16 (v0.278.0): shot matching estimate,
multi-light animation + light solo, Generate batch queue.

DOM behaviour verified in a jsdom harness during the build
(33/33, real /api/effects payload); these pins keep the
contract from drifting. Shot-match/solo/animation tests
exercise the real engine, not string checks.
"""
import json
import os
import re
import shutil
import subprocess

import numpy as np
import pytest

ROOT = os.path.join(os.path.dirname(__file__), "..")
needs_node = pytest.mark.skipif(
    shutil.which("node") is None, reason="node not available")


def _read(*parts):
    with open(os.path.join(ROOT, *parts)) as fh:
        return fh.read()


HTML = _read("desktop", "renderer", "index.html")
JS = _read("desktop", "renderer", "app.js")
CSS = _read("desktop", "renderer", "styles.css")


def _frame(rgb, noise=0.04, seed=1):
    rng = np.random.default_rng(seed)
    img = np.tile(np.array(rgb, float), (48, 48, 1))
    return np.clip(img + rng.normal(0, noise, img.shape), 0, 1)


# ---- Shot matching estimate -------------------------------------

def test_shot_match_identity_is_neutral():
    from amvfx.shot_match import estimate_match
    img = _frame((0.4, 0.45, 0.5))
    out = estimate_match(img, img)
    assert out["estimate"] is True
    assert out["params"] == {"exposure": 1.0, "temperature": 0.0,
                             "tint": 0.0, "saturation": 1.0}
    assert [l["name"] for l in out["layers"]] == [
        "Shot match (estimate) · exposure",
        "Shot match (estimate) · balance"]


def test_shot_match_direction_and_strength():
    from amvfx.shot_match import estimate_match
    cool_dark = _frame((0.25, 0.3, 0.42))
    warm_bright = _frame((0.58, 0.48, 0.34), seed=2)
    full = estimate_match(cool_dark, warm_bright, 1.0)["params"]
    half = estimate_match(cool_dark, warm_bright, 0.5)["params"]
    zero = estimate_match(cool_dark, warm_bright, 0.0)["params"]
    assert full["exposure"] > 1.2
    assert full["temperature"] > 0  # warm the cool source
    assert 1.0 < half["exposure"] < full["exposure"]
    assert 0 < half["temperature"] < full["temperature"] \
        or full["temperature"] == 1.0
    assert zero == {"exposure": 1.0, "temperature": 0.0,
                    "tint": 0.0, "saturation": 1.0}
    # Applying the estimate really moves the stats toward the
    # still (through the real CC layer engine).
    from amvfx import effects
    stack = [{"effect_id": l["effect_id"], "name": l["name"],
              "params": l["params"]}
             for l in estimate_match(cool_dark, warm_bright)
             ["layers"]]
    graded, _notes = effects.apply_stack(
        cool_dark.astype(np.float32), stack)
    before = np.abs(cool_dark.mean(axis=(0, 1))
                    - warm_bright.mean(axis=(0, 1))).sum()
    after = np.abs(np.asarray(graded).mean(axis=(0, 1))
                   - warm_bright.mean(axis=(0, 1))).sum()
    assert after < before * 0.6


def test_shot_match_honest_warnings_and_clamps():
    from amvfx.shot_match import estimate_match
    black = np.zeros((32, 32, 3))
    bright = _frame((0.9, 0.85, 0.8))
    out = estimate_match(black, bright, 7)  # strength clamped
    assert out["strength"] == 1.0
    joined = " ".join(out["warnings"])
    assert "outside 0..1" in joined
    assert "near black" in joined or "clipped" in joined
    assert out["params"]["exposure"] <= 3.0
    grey = _frame((0.5, 0.5, 0.5), noise=0.0)
    out = estimate_match(grey, bright)
    assert out["params"]["saturation"] == 1.0
    assert any("near grey" in w for w in out["warnings"])
    with pytest.raises(ValueError):
        estimate_match(black, bright, "lots")
    with pytest.raises(ValueError):
        estimate_match(np.zeros((0, 0, 3)), bright)


def test_shot_match_endpoint(tmp_path, monkeypatch):
    from amvfx import desktop_api, gallery, io_utils
    monkeypatch.setenv("AMVFX_USER_DIR", str(tmp_path / "user"))
    # Gallery still on disk.
    still_img = _frame((0.58, 0.48, 0.34), seed=3)
    src = tmp_path / "still.png"
    io_utils.save_png(str(src), still_img.astype(np.float32))
    still = gallery.save_still(str(src), name="Warm")
    # Job with one source frame.
    job = tmp_path / "job"
    io_utils.save_png(str(job / "source" / "frame_0000.png"),
                      _frame((0.25, 0.3, 0.42)).astype(np.float32))
    status, result = desktop_api.handle(
        "POST", "/api/gallery/shot-match",
        {"still_id": still["id"], "job_dir": str(job),
         "frame": 0, "stack": [], "strength": 0.8})
    assert status == 200, result
    assert result["estimate"] is True
    assert result["still"]["name"] == "Warm"
    assert result["params"]["exposure"] > 1.0
    assert len(result["layers"]) == 2
    status, result = desktop_api.handle(
        "POST", "/api/gallery/shot-match",
        {"still_id": "nope123", "job_dir": str(job)})
    assert status == 400 and "not in the library" in result["error"]


def test_shot_match_ui_contract():
    for marker in ('id="cc-match-strength"', "Match strength",
                   "Match to still", "estimate"):
        assert marker in HTML, marker
    for marker in ("matchToStill", "ccIsShotMatchLayer",
                   "/api/gallery/shot-match",
                   "queueShotMatchStrength",
                   "shotMatchSummary"):
        assert marker in JS, marker
    assert ".cc-match-strength-label" in CSS


# ---- Multi-light animation + solo -------------------------------

def test_animation_every_light_keyframes():
    from amvfx import relight
    s = relight.RelightSettings()
    s.lights.append(relight.Light(
        "neon", True, 10, 20, 2.0, 2.0, "#ff00ff", 1.0, 0.3))
    s.animation = {
        "easing": "linear",
        "end": {"key": {"intensity": 3.0},
                "fill": {"azimuth": 200.0},
                "neon": {"intensity": 0.0, "color": "#00ffff"},
                "ghost": {"intensity": 2.0}},
        "mid": {"rim": {"elevation": 80.0}}, "mid_at": 0.5}
    cleaned = relight.clean_animation(s.animation)
    assert set(cleaned["end"]) == {"key", "fill", "neon", "ghost"}
    mid = relight.interpolated_settings(s, 0.5)
    assert mid.light("key").intensity == pytest.approx(
        (s.light("key").intensity + 3.0) / 2)
    assert mid.light("fill").azimuth == pytest.approx(
        (s.light("fill").azimuth + 200.0) / 2)
    assert mid.light("neon").intensity == pytest.approx(0.5)
    assert mid.light("rim").elevation == pytest.approx(80.0)
    end = relight.interpolated_settings(s, 1.0)
    assert end.light("neon").color == "#00ffff"
    # Junk targets are still named, not silently animated.
    notes = []
    relight.clean_animation({"end": {"nope": 1}}, notes)
    assert any("unknown animation target" in n for n in notes)


def test_light_solo_preview_only():
    from amvfx import relight
    s = relight.RelightSettings()
    solo = relight.solo_settings(s, "fill")
    assert [(l.name, l.enabled) for l in solo.lights] == [
        ("key", False), ("fill", True), ("rim", False),
        ("back", False)]
    assert solo.ambient_intensity == 0.0
    # Original untouched: renders/presets keep the full rig.
    assert s.light("key").enabled is True
    assert s.ambient_intensity != 0.0
    assert relight.solo_settings(s, "nope") is s
    assert relight.solo_settings(s, "") is s


def test_relight_ui_contract():
    for marker in ('id="rel-anim-light"',
                   'id="rel-anim-light-on"',
                   'id="rel-anim-summary"',
                   'id="rel-solo-clear"',
                   "Animate lights over the clip"):
        assert marker in HTML, marker
    for marker in ("relAnimEntry", "relightAnimationSettings",
                   "seedRelAnimFromSettings", "setRelightSolo",
                   "solo_light", "light-solo:"):
        assert marker in JS, marker
    assert ".solo-btn" in CSS and ".light-row.soloed" in CSS


# ---- Generate batch queue ---------------------------------------

@needs_node
def test_js_queue_summary_helper():
    m = re.search(r"function queueClipSummary\(.*?^\}\n", JS,
                  re.S | re.M)
    assert m
    script = m.group(0) + """
console.log(JSON.stringify({
  a: queueClipSummary({input: "/x/clipA.mp4", profile: "lite",
    speed_profile: "ultra", output_mode: "sequence",
    passes: ["alpha", "depth"], start_frame: 10,
    end_frame: 90, max_width: 1280}),
  b: queueClipSummary({input: "C:\\\\clips\\\\b.mov",
    profile: "gpu", speed_profile: "quality",
    output_mode: "video", video_container: "mov",
    video_codec: "prores", passes: null}),
}));"""
    r = subprocess.run(["node", "-e", script],
                       capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    assert out["a"]["name"] == "clipA.mp4"
    assert "alpha+depth" in out["a"]["summary"]
    assert "frames 10–90" in out["a"]["summary"]
    assert out["b"]["name"] == "b.mov"
    assert "mov/prores" in out["b"]["summary"]
    assert "profile passes" in out["b"]["summary"]


def test_queue_ui_contract():
    for marker in ('id="gen-queue-add"', 'id="gen-queue-run"',
                   'id="gen-queue-list"',
                   'id="gen-queue-progress"', "Batch queue"):
        assert marker in HTML, marker
    for marker in ("generatePayload", "addQueuedClip",
                   "editQueuedClip", "runGenQueue",
                   "applyPayloadToGenerateForm",
                   "Already queued with identical settings"):
        assert marker in JS, marker
    assert ".gen-queue-row" in CSS
    # Walls: queue rows wrap, forced-colors restates them in the
    # final stylesheet block.
    assert "flex-wrap:wrap" in CSS
    tail = CSS[CSS.rindex("@media (forced-colors: active)"):]
    for marker in (".gen-queue-row", ".gen-queue-fill",
                   ".solo-btn", ".light-row.soloed"):
        assert marker in tail, marker


def test_version_bundle16():
    assert _read("VERSION").strip() == "0.307.0"
    assert '__version__ = "0.307.0"' in _read(
        "amvfx", "__init__.py")
    assert '"version": "0.307.0"' in _read(
        "desktop", "package.json")
    assert "v0.295.0" in _read("CHANGELOG.md")
