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


def test_quality_to_balanced_unchecks_alpha_box():
    out = _renderer_speed_logic()
    assert out["quality_checked"] is True
    assert out["balanced_checked"] is False
    assert out["balanced"]["alpha_size"] == 512
    assert out["ultra_checked"] is False
    assert out["speed_checked"] is False
    # What the synced UI then sends resolves to the labelled 512.
    eff = speed.effective_settings("balanced", alpha_quality=False)
    assert eff["alpha_size"] == 512 and eff["ignored_overrides"] == []
    # Both profile and alpha-size changes sync the box.
    assert '$("gen-speed-profile").addEventListener("change"' in JS
    assert '$("gen-alpha-size").addEventListener("change"' in JS
    assert JS.count("syncAlphaQualityCheckbox();") >= 2


def test_ultra_explicit_1024_wins_and_stale_box_is_named_ignored():
    out = _renderer_speed_logic()
    assert out["ultra1024_checked"] is True
    assert out["ultra1024"]["alpha_size"] == 1024
    assert out["ultra1024"]["ignored_overrides"] == []
    assert out["ultra_stale_box"]["alpha_size"] == 512
    assert out["ultra_stale_box"]["ignored_overrides"] == ["alpha_quality"]
    assert out["quality512_checked"] is False
    # Engine agrees, and effective_settings is complete.
    eff = speed.effective_settings("ultra", alpha_quality=True,
                                   alpha_size=1024)
    assert eff["alpha_size"] == 1024 and eff["ignored_overrides"] == []
    for key in ("speed_profile", "alpha_size", "depth_size",
                "marigold_steps", "encode_preset", "hold_threshold",
                "max_width_cap", "ignored_overrides"):
        assert key in eff, key
    stale = speed.effective_settings("ultra", alpha_quality=True)
    assert stale["alpha_size"] == 512
    assert stale["ignored_overrides"] == ["alpha_quality"]
    # Disagreeing checkbox vs explicit size is ignored, either way.
    assert speed.effective_settings(
        "balanced", alpha_quality=True,
        alpha_size=512)["ignored_overrides"] == ["alpha_quality"]
    assert speed.effective_settings(
        "balanced", alpha_quality=False,
        alpha_size=1024)["alpha_size"] == 1024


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


def test_probe_payload_matches_generate_speed_fields(tmp_path):
    probe = JS.split("async function probeGenerateInput", 1)[1]
    probe = probe.split("\n}\n", 1)[0]
    # Bundle 16: Generate + batch queue share generatePayload().
    generate = JS.split("function generatePayload(input)", 1)[1]
    generate = generate.split("\n}\n", 1)[0]
    for field in SPEED_FIELDS:
        pat = re.compile(rf"^\s*{field}: (.+?),?$", re.M)
        probe_expr = pat.search(probe)
        gen_expr = pat.search(generate)
        assert probe_expr, f"probe payload omits {field}"
        assert gen_expr, f"generate payload omits {field}"
        assert probe_expr.group(1).rstrip(",") == \
            gen_expr.group(1).rstrip(","), field
    # Speed control changes re-probe.
    reprobe = JS.split("function scheduleGenerateReprobe", 1)[1]
    for control in ("gen-alpha-quality", "gen-speed-profile",
                    "gen-alpha-size", "gen-depth-size",
                    "gen-marigold-steps", "gen-encode-preset"):
        assert f'"{control}"' in reprobe, control
    # Will run line exists and is fed by probe effective_settings.
    assert 'id="gen-effective-settings"' in HTML
    assert "Will run: alpha" in JS
    assert "effective_settings" in probe
    # Desktop preflight returns effective settings (top + info),
    # honouring the speed fields, and rejects a non-bool checkbox
    # exactly as generate does.
    img = _still(tmp_path)
    code, r = desktop_api.handle("POST", "/api/preflight", {
        "input": img, "passes": ["alpha"], "speed_profile": "ultra",
        "alpha_quality": True, "alpha_size": 1024,
        "depth_size": 384, "marigold_steps": 3,
        "encode_preset": "fast"})
    assert code == 200, r
    assert r["effective_settings"] == r["info"]["effective_settings"]
    eff = r["effective_settings"]
    assert (eff["alpha_size"], eff["depth_size"],
            eff["marigold_steps"], eff["encode_preset"]) == \
        (1024, 384, 3, "fast")
    code, r = desktop_api.handle("POST", "/api/preflight", {
        "input": img, "alpha_quality": "false"})
    assert code == 400 and "alpha_quality" in r["error"], r
