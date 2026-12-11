import json

import pytest

from amvfx import ae_plugins


def test_probe_script_reads_app_effects_es3():
    script = ae_plugins.probe_script()
    assert "app.effects" in script
    assert "displayName" in script and "matchName" in script
    # ExtendScript is ES3: no JSON object, no arrow/let/const.
    assert "JSON" not in script
    assert "=>" not in script and "const " not in script


def test_detect_matches_display_and_match_names():
    effects = [
        {"displayName": "Optical Flares", "matchName": "VC Optical Flares",
         "category": "Video Copilot", "version": "1.3"},
        {"displayName": "Saber", "matchName": "VIDEOCOPILOT Saber",
         "category": "Video Copilot", "version": "1.0"},
        {"displayName": "Gaussian Blur", "matchName": "ADBE Gaussian Blur 2",
         "category": "Blur & Sharpen", "version": "1"},
        "junk", 42, {"displayName": "", "matchName": ""},
    ]
    det = ae_plugins.detect(effects)
    assert det["optical-flares"]["detected"]
    assert det["saber"]["detected"]
    assert not det["deep-glow"]["detected"]
    # The real AE-reported matchName is kept for applying the effect.
    assert det["saber"]["effects"][0]["matchName"] == "VIDEOCOPILOT Saber"


def test_detect_rejects_non_list():
    with pytest.raises(ValueError):
        ae_plugins.detect({"displayName": "Saber"})


def test_preset_availability_names_missing_plugin():
    det = ae_plugins.detect([])
    avail = ae_plugins.preset_availability(det)
    assert not avail["character-aura"]["available"]
    assert "Saber" in avail["character-aura"]["needs_message"]
    assert "Deep Glow" in avail["character-aura"]["needs_message"]

    det = ae_plugins.detect([{"displayName": "Deep Glow",
                              "matchName": "PEDG Deep Glow"}])
    avail = ae_plugins.preset_availability(det)
    assert avail["character-aura"]["available"]
    assert avail["character-aura"]["via"] == ["deep-glow"]
    assert avail["dark-glow"]["available"]
    assert not avail["energy-outline"]["available"]


def test_summary_is_json_serialisable():
    det = ae_plugins.detect([{"displayName": "S_Glow",
                              "matchName": "S_Glow"}])
    s = ae_plugins.summary(det)
    json.dumps(s)
    assert "sapphire" in s["detected"]
    # S_Glow is a glow, not a flare: it unlocks dark-glow only
    # (v0.53.0 — suite detection alone no longer unlocks everything).
    assert "dark-glow" in s["presets_available"]
    assert "light-flare" in s["presets_locked"]
    assert "energy-outline" in s["presets_locked"]


def test_desktop_api_looks_and_plugin_endpoints():
    from amvfx import desktop_api
    code, payload = desktop_api.handle("GET", "/api/looks")
    assert code == 200 and any(
        look["name"] == "Anime Pop" for look in payload["looks"])
    code, payload = desktop_api.handle("GET", "/api/ae-plugins/probe")
    assert code == 200 and "app.effects" in payload["probe_script"]
    code, payload = desktop_api.handle(
        "POST", "/api/ae-plugins/detect",
        {"effects": [{"displayName": "Saber", "matchName": "Saber"}]})
    assert code == 200
    assert payload["summary"]["detected"] == ["saber"]
    code, payload = desktop_api.handle(
        "POST", "/api/ae-plugins/detect", {"effects": "nope"})
    assert code == 400


def test_effect_stack_plan_and_locked_error():
    det = ae_plugins.detect([{"displayName": "Saber",
                              "matchName": "VIDEOCOPILOT Saber"}])
    plan = ae_plugins.effect_stack("character-aura", det)
    assert plan["plugin"] == "saber"
    assert plan["match_name"] == "VIDEOCOPILOT Saber"
    with pytest.raises(ValueError, match="Optical Flares"):
        ae_plugins.effect_stack("light-flare", det)
    with pytest.raises(ValueError, match="unknown plugin preset"):
        ae_plugins.effect_stack("nope", det)


def test_plugins_cli_out_and_stack(tmp_path, capsys):
    from amvfx.cli import plugins_main
    effects = tmp_path / "effects.json"
    effects.write_text(json.dumps(
        [{"displayName": "Deep Glow", "matchName": "PEDG Deep Glow"}]))
    out = tmp_path / "report.json"
    assert plugins_main([str(effects), "--out", str(out)]) == 0
    report = json.loads(out.read_text())
    assert report["summary"]["detected"] == ["deep-glow"]
    capsys.readouterr()
    assert plugins_main([str(effects), "--stack", "dark-glow"]) == 0
    plan = json.loads(capsys.readouterr().out)
    assert plan["match_name"] == "PEDG Deep Glow"
    with pytest.raises(SystemExit):
        plugins_main([str(effects), "--stack", "energy-outline"])


def test_cep_panel_wires_plugin_detection():
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent / "AE" / "cep-extension"
    host = (root / "host" / "AMVFX_Host.jsx").read_text()
    client = (root / "client" / "main.js").read_text()
    html = (root / "client" / "index.html").read_text()
    assert "amvfxProbeEffectsJson" in host and "app.effects" in host
    assert "amvfxApplyEffectJson" in host
    assert "ADBE Effect Parade" in host
    assert 'id="detectPlugins"' in html and 'id="pluginResults"' in html
    assert "amvfxProbeEffectsJson" in client
    assert '"plugins"' in client and "--out" in client
    # runEngine settles once: Node fires error AND close on spawn fail.
    assert "finished" in client
