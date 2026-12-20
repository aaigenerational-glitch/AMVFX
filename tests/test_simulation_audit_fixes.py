"""Human-input simulation audit fixes (2026-12-19)."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from amvfx import cli, desktop_api, relight, settings  # noqa: E402


def test_preset_plus_settings_merges_not_replaces():
    s = relight.merged_settings("sunset", {"exposure": 2.0})
    key = [l for l in s.lights if l.name == "key"][0]
    assert key.azimuth == 290  # Sunset, not Studio 315
    assert s.exposure == 2.0


def test_unknown_preset_is_value_error():
    try:
        relight.preset_settings("nope")
        raise AssertionError("should raise")
    except ValueError as exc:
        assert "unknown relight preset" in str(exc)


def test_preflight_rejects_what_generate_rejects(tmp_path):
    clip = tmp_path / "c.mp4"
    clip.write_bytes(b"x")
    for body in ({"speed_profile": "turbo"}, {"alpha_size": 777},
                 {"encode_preset": "ludicrous"}):
        code, resp = desktop_api.handle(
            "POST", "/api/preflight", {"input": str(clip), **body})
        assert code == 400, (body, resp)
        assert "must be" in resp["error"] or \
            "one of" in resp["error"], resp


def test_settings_alpha_size_enum_snapped():
    warnings = []
    out = settings.validate_settings({"alpha_size": 777}, warnings)
    assert out["alpha_size"] == 0 and warnings


def test_system_check_help_and_version(capsys):
    try:
        cli.main(["system-check", "--help"])
    except SystemExit as exc:
        assert exc.code == 0
    assert cli.main(["--version"]) == 0
    assert "amvfx" in capsys.readouterr().out


def test_job_kind_and_extension_id_validated():
    code, body = desktop_api.handle(
        "POST", "/api/job/start", {"kind": "explode"})
    assert code == 400 and "unknown job kind" in body["error"]
    code, body = desktop_api.handle(
        "POST", "/api/extension/toggle",
        {"id": "nope", "enabled": False})
    assert code == 400 and "unknown extension" in body["error"]


def test_scriptui_presets_match_engine():
    jsx = open(os.path.join(ROOT, "AE", "AMVFX_Panel.jsx")).read()
    assert "fillAz:340,fillEl:-35" in jsx  # Horror Red fill
    assert 'backInt:1.0,backCol:"#7a00ff"' in jsx  # Neon back
    assert "relExtra.backInt" in jsx
    assert "expandHome(srcPath.text)" in jsx
    cep = open(os.path.join(
        ROOT, "AE", "cep-extension", "client", "main.js")).read()
    assert 'expandHome($("src").value.trim())' in cep
