"""v0.236.0: relight rig auto-build + read AE comp lights (#13).

Engine conversion in amvfx/relight.py is pure and round-trips:
relight settings -> AE rig lights -> relight settings keeps
name/kind/azimuth/elevation/distance/colour/intensity/cone/
radius/wrap/ambient. The JSX hosts (CEP + ScriptUI) mirror the
formulas; their pure conversion block is exercised under Node
against the same expectations, and the host/panel wiring is
checked statically (no real AE here -- syntax-checked only).
"""
import json
import math
import os
import shutil
import subprocess

import pytest

from amvfx import relight

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOST = os.path.join(ROOT, "AE", "cep-extension", "host",
                    "AMVFX_Host.jsx")
PANEL = os.path.join(ROOT, "AE", "AMVFX_Panel.jsx")
MAIN = os.path.join(ROOT, "AE", "cep-extension", "client",
                    "main.js")
HTML = os.path.join(ROOT, "AE", "cep-extension", "client",
                    "index.html")
W, H = 1920, 1080


def _read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def _settings():
    s = relight.RelightSettings()
    s.light("key").kind = "spot"
    s.light("key").cone_angle = 30.0
    s.light("key").cone_softness = 0.25
    s.light("rim").kind = "rim"
    return s


# ---- engine conversion: round trip ------------------------------

def test_settings_to_ae_to_settings_round_trip():
    original = _settings()
    ae = relight.relight_settings_to_ae_lights(original, W, H)
    assert [a["name"] for a in ae] == [
        "AMVFX key", "AMVFX fill", "AMVFX rim", "AMVFX back",
        "AMVFX ambient"]
    assert ae[0]["type"] == "spot"
    assert ae[0]["cone_angle"] == 60.0        # full = 2x half
    assert ae[0]["cone_feather"] == 25.0
    assert ae[0]["intensity"] == pytest.approx(160.0)
    assert ae[2]["type"] == "point"           # rim has no AE type
    assert "kind=rim" in ae[2]["comment"]
    back, notes = relight.ae_lights_to_relight_settings(ae, W, H)
    assert notes == []
    for want, got in zip(original.lights, back["lights"]):
        assert got["name"] == want.name
        assert got["enabled"] == want.enabled
        assert got["kind"] == want.kind
        assert got["color"] == want.color
        assert got["azimuth"] == pytest.approx(want.azimuth, abs=1e-4)
        assert got["elevation"] == pytest.approx(
            want.elevation, abs=1e-4)
        assert got["distance"] == pytest.approx(
            want.distance, abs=1e-5)
        assert got["radius"] == pytest.approx(want.radius)
        assert got["intensity"] == pytest.approx(want.intensity)
        assert got["wrap"] == pytest.approx(want.wrap)
        assert got["cone_angle"] == pytest.approx(want.cone_angle)
        assert got["cone_softness"] == pytest.approx(
            want.cone_softness)
    assert back["ambient_color"] == original.ambient_color
    assert back["ambient_intensity"] == pytest.approx(
        original.ambient_intensity)


def test_ae_position_mapping_cardinal_directions():
    # Front (camera side): centre x/y, negative AE z (toward
    # camera) -> azimuth 0. Right -> 90, behind (positive z)
    # -> 180, above centre (smaller AE y) -> positive elevation.
    def one(pos):
        out, notes = relight.ae_light_to_amvfx(
            {"name": "L", "type": "point", "position": pos,
             "color": [1, 1, 1], "intensity": 100}, W, H)
        assert notes == []
        return out
    front = one([W / 2, H / 2, -H / 2])
    assert front["azimuth"] == pytest.approx(0)
    assert front["elevation"] == pytest.approx(0)
    assert front["distance"] == pytest.approx(1)
    right = one([W / 2 + H / 2, H / 2, 0])
    assert right["azimuth"] == pytest.approx(90)
    behind = one([W / 2, H / 2, H / 2])
    assert behind["azimuth"] == pytest.approx(180)
    above = one([W / 2, 0, -H / 2])
    assert above["elevation"] == pytest.approx(45)
    below = one([W / 2, H, -H / 2])
    assert below["elevation"] == pytest.approx(-45)
    # Inverse: azimuth 315/elevation 45 lands left + above centre
    # and in front (negative AE z).
    ae = relight.amvfx_light_to_ae(
        {"name": "key", "azimuth": 315, "elevation": 45,
         "distance": 2.2, "intensity": 1.6, "color": "#ffd9a8"},
        W, H)
    assert ae["position"][0] < W / 2
    assert ae["position"][1] < H / 2
    assert ae["position"][2] < 0
    assert ae["point_of_interest"] == [W / 2, H / 2, 0.0]


def test_read_hand_made_ae_lights():
    lights = [
        {"name": "Spot 1", "type": "spot",
         "position": [W / 2 + 270, H / 2 - 270, -540],
         "point_of_interest": [100, 100, 0],
         "color": [1.0, 0.5, 0.0], "intensity": 250,
         "cone_angle": 90, "cone_feather": 50, "radius": 1080,
         "enabled": True},
        {"name": "Sun", "type": "parallel",
         "position": [W / 2, 0, 0], "color": "#ffffff",
         "intensity": -50, "enabled": False},
        {"name": "Env", "type": "environment",
         "position": [0, 0, 0], "color": [1, 1, 1],
         "intensity": 100},
        {"name": "Amb", "type": "ambient", "color": [0.2, 0.3, 0.4],
         "intensity": 30},
        {"name": "Amb 2", "type": "ambient",
         "color": [1, 1, 1], "intensity": 90},
    ]
    settings, notes = relight.ae_lights_to_relight_settings(
        lights, W, H, base={"cel_steps": 4, "exposure": 1.2})
    names = [l["name"] for l in settings["lights"]]
    assert names == ["Spot 1", "Sun"]      # environment skipped
    spot = settings["lights"][0]
    assert spot["kind"] == "spot"
    assert spot["intensity"] == pytest.approx(2.5)
    assert spot["color"] == "#ff8000"
    assert spot["cone_angle"] == pytest.approx(45)
    assert spot["cone_softness"] == pytest.approx(0.5)
    assert spot["radius"] == pytest.approx(2.0)
    sun = settings["lights"][1]
    assert sun["kind"] == "sun" and sun["enabled"] is False  # AE parallel -> sun (v0.316.1)
    assert sun["intensity"] == 0.0         # nonlight clamped
    assert sun["elevation"] == pytest.approx(90)
    assert settings["ambient_intensity"] == pytest.approx(0.3)
    assert settings["ambient_color"] == "#334c66"
    # Base look survives; only lights/ambient are replaced.
    assert settings["cel_steps"] == 4
    assert settings["exposure"] == pytest.approx(1.2)
    joined = " ".join(notes)
    assert "re-aimed" in joined
    assert "parallel" in joined
    assert "nonlight" in joined
    assert "environment" in joined
    assert "extra AE ambient" in joined


def test_read_guards_and_junk():
    with pytest.raises(ValueError, match="no usable light"):
        relight.ae_lights_to_relight_settings([], W, H)
    with pytest.raises(ValueError, match="no usable light"):
        relight.ae_lights_to_relight_settings(
            [{"name": "Env", "type": "environment"}], W, H)
    with pytest.raises(ValueError, match="comp_width"):
        relight.ae_lights_to_relight_settings([], 0, H)
    with pytest.raises(ValueError, match="lights must be a list"):
        relight.ae_lights_to_relight_settings("nope", W, H)
    # Centre light, duplicate names, junk fields: noted, not fatal.
    settings, notes = relight.ae_lights_to_relight_settings([
        {"name": "AMVFX key", "type": "point",
         "position": [W / 2, H / 2, 0], "color": "red",
         "intensity": "bright"},
        {"name": "key", "type": "point",
         "position": [W / 2, H / 2, -540], "color": [1, 0, 0],
         "intensity": 100, "parented": True},
    ], W, H)
    assert [l["name"] for l in settings["lights"]] == ["key", "key-2"]
    assert settings["lights"][0]["azimuth"] == 0
    assert settings["lights"][0]["color"] == "#ffffff"
    assert settings["lights"][0]["intensity"] == pytest.approx(1.0)
    joined = " ".join(notes)
    assert "comp centre" in joined
    assert "duplicate" in joined
    assert "parented" in joined
    # Cap: 13 point lights read as 12 with a note.
    many = [{"name": f"L{i}", "type": "point",
             "position": [W / 2, H / 2, -540],
             "color": [1, 1, 1], "intensity": 100}
            for i in range(13)]
    settings, notes = relight.ae_lights_to_relight_settings(
        many, W, H)
    assert len(settings["lights"]) == 12
    assert any("more than 12" in n for n in notes)
    # Ambient-only comp still converts (ambient look, base lights).
    settings, _notes = relight.ae_lights_to_relight_settings(
        [{"name": "Amb", "type": "ambient",
          "color": "#112233", "intensity": 50}], W, H)
    assert settings["ambient_color"] == "#112233"
    assert settings["ambient_intensity"] == pytest.approx(0.5)
    assert len(settings["lights"]) == 4


def test_build_from_dict_settings_and_no_ambient():
    ae = relight.relight_settings_to_ae_lights(
        {"lights": [{"name": "key", "azimuth": 90,
                     "elevation": 0, "distance": 1.0,
                     "intensity": 2.0, "color": "#00ff00",
                     "kind": "spot", "cone_angle": 100}],
         "ambient_intensity": 0}, W, H)
    assert len(ae) == 1                    # no ambient layer
    assert ae[0]["position"][0] == pytest.approx(W / 2 + H / 2)
    assert ae[0]["cone_angle"] == 180.0    # AE full-cone cap
    with pytest.raises(ValueError, match="comp_height"):
        relight.amvfx_light_to_ae({"name": "key"}, W, -1)


# ---- JSX conversion mirror (node) -------------------------------

def _rig_block(src):
    start = src.index("function amvfxRigNum")
    end = src.index("function amvfxRigPropValue")
    return src[start:end]


@pytest.mark.skipif(not shutil.which("node"),
                    reason="node not available")
def test_jsx_conversion_round_trip_both_hosts():
    for path in (HOST, PANEL):
        script = _rig_block(_read(path)) + """
var settings = {lights: [
  {name: "key", enabled: true, azimuth: 315, elevation: 45,
   distance: 2.2, radius: 2.5, color: "#ffd9a8", intensity: 1.6,
   wrap: 0.35, kind: "spot", x: 0, y: 0, cone_angle: 30,
   cone_softness: 0.25},
  {name: "rim", enabled: true, azimuth: 180, elevation: 35,
   distance: 2.0, radius: 2.2, color: "#ffffff", intensity: 1.1,
   wrap: 0.15, kind: "rim", x: 0, y: 0, cone_angle: 45,
   cone_softness: 0.4}],
  ambient_color: "#8899bb", ambient_intensity: 0.22,
  cel_steps: 3};
var ae = amvfxRelightSettingsToAeLights(settings, 1920, 1080);
var back = amvfxAeLightsToSettings(ae, 1920, 1080,
                                   {cel_steps: 3});
var empty = amvfxAeLightsToSettings([], 1920, 1080, {});
console.log(JSON.stringify({ae: ae, back: back, empty: empty}));
"""
        r = subprocess.run(["node", "-e", script],
                           capture_output=True, text=True,
                           timeout=30)
        assert r.returncode == 0, (path, r.stderr)
        out = json.loads(r.stdout.strip().splitlines()[-1])
        assert [a["name"] for a in out["ae"]] == [
            "AMVFX key", "AMVFX rim", "AMVFX ambient"]
        assert out["ae"][0]["type"] == "spot"
        assert out["ae"][0]["cone_angle"] == 60
        lights = out["back"]["settings"]["lights"]
        assert out["back"]["notes"] == []
        assert lights[0]["name"] == "key"
        assert lights[0]["kind"] == "spot"
        assert lights[0]["azimuth"] == pytest.approx(315, abs=1e-6)
        assert lights[0]["elevation"] == pytest.approx(45, abs=1e-6)
        assert lights[0]["distance"] == pytest.approx(2.2, abs=1e-9)
        assert lights[0]["intensity"] == pytest.approx(1.6)
        assert lights[0]["cone_angle"] == pytest.approx(30)
        assert lights[1]["kind"] == "rim"
        assert lights[1]["wrap"] == pytest.approx(0.15)
        assert out["back"]["settings"]["ambient_color"] == "#8899bb"
        assert out["back"]["settings"]["ambient_intensity"] == \
            pytest.approx(0.22)
        assert "No usable light" in out["empty"]["error"]
        # JSX position matches the engine's for the same light.
        engine = relight.amvfx_light_to_ae(
            _settings().light("key"), W, H)
        for got, want in zip(out["ae"][0]["position"],
                             engine["position"]):
            assert got == pytest.approx(want, abs=1e-4)


@pytest.mark.skipif(not shutil.which("node"),
                    reason="node not available")
def test_jsx_copies_parse_with_node(tmp_path):
    for name, path in (("host", HOST), ("panel", PANEL)):
        copy = tmp_path / f"{name}.js"
        copy.write_text(_read(path), encoding="utf-8")
        r = subprocess.run(["node", "--check", str(copy)],
                           capture_output=True, text=True,
                           timeout=30)
        assert r.returncode == 0, (path, r.stderr)
    r = subprocess.run(["node", "--check", MAIN],
                       capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr


# ---- host / panel wiring (static) -------------------------------

def test_rig_host_wiring_static():
    for path in (HOST, PANEL):
        src = _read(path)
        for token in ("amvfxAeLightsToSettings",
                      "amvfxRelightSettingsToAeLights",
                      "amvfxScanCompLights",
                      "amvfxBuildRelightRig",
                      "layers.addLight", "LightType.SPOT",
                      "LightType.AMBIENT", "LightType.POINT",
                      "ADBE Light Intensity", "ADBE Light Color",
                      "ADBE Light Cone Angle",
                      "ADBE Light Cone Feather 2",
                      "ADBE Light Falloff Start",
                      "AMVFX relight rig", "valueAtTime",
                      "Read comp lights", "Build rig"):
            assert token in src, (path, token)
    host = _read(HOST)
    assert "function amvfxReadCompLightsJson" in host
    assert "function amvfxBuildRelightRigJson" in host
    # Build replaces the old rig and adds the controls null.
    build = host[host.index("function amvfxBuildRelightRigJson"):]
    assert "amvfxRelightControls" in build
    assert "beginUndoGroup" in build
    panel = _read(PANEL)
    assert "btnReadLights.onClick" in panel
    assert "btnBuildRig.onClick" in panel
    assert "addRelightControls" in panel[
        panel.index("btnBuildRig.onClick"):]


def test_rig_cep_client_wiring_static():
    html = _read(HTML)
    assert 'id="readCompLights"' in html
    assert 'id="buildRig"' in html
    assert 'id="ambientColor"' in html
    js = _read(MAIN)
    assert '"amvfxReadCompLightsJson"' in js
    assert '"amvfxBuildRelightRigJson"' in js
    assert "applyCompLights" in js
    assert "rigAction" in js
    # Busy guard covers the rig buttons like the import buttons,
    # and read lights keep distance/radius/wrap/cone through the
    # sanitizer into relightSettings.
    assert '"readCompLights"' in js and '"buildRig"' in js
    for field in ("distance", "radius", "wrap", "cone_angle",
                  "cone_softness", "ambient_color"):
        assert field in js, field


def test_version_0_239_0_everywhere():
    assert _read(os.path.join(ROOT, "VERSION")).strip() == "0.318.0"
    from amvfx import __version__
    assert __version__ == "0.318.0"
    for rel in ("desktop/package.json",
                "AE/cep-extension/CSXS/manifest.xml",
                "DaVinci/AMVFX_Resolve.py",
                "Blender Export/amvfx_blender_export/"
                "blender_manifest.toml"):
        assert "0.318.0" in _read(os.path.join(ROOT, rel)), rel
    assert "(0, 318, 0)" in _read(os.path.join(
        ROOT, "Blender Export/amvfx_blender_export/__init__.py"))
    assert "## v0.238.0" in _read(os.path.join(ROOT, "CHANGELOG.md"))
