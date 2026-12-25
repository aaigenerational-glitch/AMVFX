"""Effective-settings truth (research queue #1/#2, v0.220.0).

Audit: Quality -> Balanced left the legacy alpha checkbox checked,
so Balanced ran alpha 1024 under a label promising 512; the
renderer preflight probe omitted every speed field (and re-probe
listeners omitted the speed controls), so Suggested/preflight
described a different job; the time estimate ignored alpha_quality
(~4x under) and applied the user's overrides to every profile,
flattening the comparison.
"""
import json
import os
import re
import shutil
import subprocess

import numpy as np
import pytest

from amvfx import desktop_api, io_utils, preflight, speed

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JS = open(os.path.join(ROOT, "desktop/renderer/app.js")).read()
HTML = open(os.path.join(ROOT, "desktop/renderer/index.html")).read()
SPEED_FIELDS = ("alpha_quality", "speed_profile", "alpha_size",
                "depth_size", "marigold_steps", "encode_preset")


def _still(tmp_path):
    img = tmp_path / "still.png"
    io_utils.save_png(str(img), np.full((32, 64, 3), 0.5, np.float32))
    return str(img)


def _renderer_speed_logic():
    """Run the renderer's pure speed logic + checkbox sync in node
    against a stub DOM, simulating the profile switches."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node not available")
    compute = JS.split("const SPEED_PROFILES", 1)[1]
    compute = "const SPEED_PROFILES" + compute.split(
        "function renderEffectiveSettings", 1)[0]
    sync = JS.split("function syncAlphaQualityCheckbox", 1)[1]
    sync = "function syncAlphaQualityCheckbox" + sync.split("\n}\n", 1)[0] + "\n}\n"
    harness = """
const els = { "gen-speed-profile": { value: "quality" },
  "gen-alpha-size": { value: "0" },
  "gen-alpha-quality": { checked: false } };
const $ = (id) => els[id];
""" + compute + sync + """
const out = {};
syncAlphaQualityCheckbox();
out.quality_checked = els["gen-alpha-quality"].checked;
// Quality -> Balanced: the regression. Box must clear, alpha 512.
els["gen-speed-profile"].value = "balanced";
syncAlphaQualityCheckbox();
out.balanced_checked = els["gen-alpha-quality"].checked;
out.balanced = computeEffectiveSettings("balanced",
  els["gen-alpha-quality"].checked, 0, 0, 0, "");
// Balanced -> Ultra/Speed also clear; -> Quality sets.
for (const p of ["ultra", "speed", "quality", "balanced"]) {
  els["gen-speed-profile"].value = p;
  els["gen-alpha-quality"].checked = p !== "quality";
  syncAlphaQualityCheckbox();
  out[p + "_checked"] = els["gen-alpha-quality"].checked;
}
// Ultra + explicit 1024: box on, effective 1024, nothing ignored.
els["gen-speed-profile"].value = "ultra";
els["gen-alpha-size"].value = "1024";
syncAlphaQualityCheckbox();
out.ultra1024_checked = els["gen-alpha-quality"].checked;
out.ultra1024 = computeEffectiveSettings("ultra", true, 1024, 0, 0, "");
// Ultra + checked box, no explicit size: ignored, runs 512.
out.ultra_stale_box = computeEffectiveSettings("ultra", true, 0, 0, 0, "");
// Explicit 512 under Quality: box off, runs 512.
els["gen-speed-profile"].value = "quality";
els["gen-alpha-size"].value = "512";
syncAlphaQualityCheckbox();
out.quality512_checked = els["gen-alpha-quality"].checked;
console.log(JSON.stringify(out));
"""
    r = subprocess.run([node, "-e", harness], capture_output=True,
                       text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_estimate_uses_effective_alpha_quality():
    forced = speed.estimate_seconds(
        100, 1920, 1080, ["alpha"], speed_profile="balanced",
        alpha_quality=True, gpu=True)
    plain = speed.estimate_seconds(
        100, 1920, 1080, ["alpha"], speed_profile="balanced",
        alpha_quality=False, gpu=True)
    assert forced > 3.5 * plain, (forced, plain)
    # Ultra ignores the stale box in the estimate too.
    assert speed.estimate_seconds(
        100, 1920, 1080, ["alpha"], speed_profile="ultra",
        alpha_quality=True, gpu=True) == speed.estimate_seconds(
        100, 1920, 1080, ["alpha"], speed_profile="ultra", gpu=True)


def test_preflight_effective_settings_and_pure_profile_estimates(tmp_path):
    img = _still(tmp_path)
    r = preflight.check_generate(
        img, str(tmp_path / "out"), passes=["alpha"],
        speed_profile="ultra", alpha_quality=True, alpha_size=1024,
        encode_preset="slow")
    eff = r["info"]["effective_settings"]
    assert eff["speed_profile"] == "ultra" and eff["alpha_size"] == 1024
    assert eff["depth_size"] == 196 and eff["marigold_steps"] == 1
    assert eff["encode_preset"] == "slow"
    assert eff["max_width_cap"] == 1280 and eff["ignored_overrides"] == []
    assert "will run alpha 1024" in preflight.summary_line(r)
    # Chosen profile estimated at effective settings; the others
    # pure -- explicit 1024 must not flatten Balanced/Quality.
    gpu = bool(((r["info"].get("devices") or {}).get("onnx") or {})
               .get("is_gpu"))
    est = r["info"]["time_estimates"]
    for name in ("speed", "balanced", "quality"):
        assert est[name] == speed.estimate_seconds(
            1, 64, 32, ["alpha"], speed_profile=name, gpu=gpu), name
    assert est["ultra"] == speed.estimate_seconds(
        1, 64, 32, ["alpha"], speed_profile="ultra",
        alpha_quality=True, alpha_size=1024, gpu=gpu)
    assert est["ultra"] > est["balanced"]
    # Ignored override is a named warning, not silence.
    r2 = preflight.check_generate(
        img, str(tmp_path / "out2"), passes=["alpha"],
        speed_profile="balanced", alpha_quality=True)
    assert r2["info"]["effective_settings"]["alpha_size"] == 1024
    r3 = preflight.check_generate(
        img, str(tmp_path / "out3"), passes=["alpha"],
        speed_profile="ultra", alpha_quality=True)
    assert r3["info"]["effective_settings"]["alpha_size"] == 512
    assert any("ignored override" in w for w in r3["warnings"]), \
        r3["warnings"]


