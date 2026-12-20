"""Model licence manifest + opt-in diagnostics export (v0.231.0,
research #17/#16).

Licence manifest: generated from the catalog, shipped as
docs/MODEL_LICENCES.md + docs/models_licences.json; stale files
fail, and the wired gate fails on a wired non-commercial /
unknown-licence model, or a wired restricted model with no
explicit acknowledgement (the wired Marigold pair is RAIL --
restricted, acknowledged, never dressed as permissive).

Diagnostics: opt-in bundle (CLI / API / desktop Updates button)
with version, system check, sanitized settings, recent job
manifest summaries and the read-only host sync report -- and
explicitly no footage/frames, no paths beyond basenames, no
secrets, however the inputs try to smuggle them in.
"""
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


# ------------------------------------------------------------------
# licence manifest
# ------------------------------------------------------------------

def test_manifest_covers_every_catalog_model():
    from amvfx import model_licences, models_library
    manifest = model_licences.licence_manifest()
    assert [r["id"] for r in manifest["models"]] == \
        [e["id"] for e in models_library.CATALOG]
    for row, entry in zip(manifest["models"],
                          models_library.CATALOG):
        assert row["license"] == entry["license"]
        assert row["repo"] == entry["repo"]
        assert row["commercial_class"] == \
            models_library.commercial_use(entry)
        assert row["wired"] is bool(entry["wired"])
        assert row["wired_state"] == (
            "wired" if entry["wired"]
            else "discoverable (not wired)")
    assert manifest["summary"]["models"] == \
        len(models_library.CATALOG)
    assert manifest["summary"]["wired"] == sum(
        1 for e in models_library.CATALOG if e["wired"])


def test_shipped_manifest_files_are_not_stale():
    from amvfx import model_licences
    assert model_licences.stale_files(ROOT) == []
    assert _read("docs/MODEL_LICENCES.md") == \
        model_licences.render_markdown()
    shipped = json.loads(_read("docs/models_licences.json"))
    assert shipped == model_licences.licence_manifest()
    # Every model is named in the human-readable manifest too.
    md = _read("docs/MODEL_LICENCES.md")
    for row in shipped["models"]:
        assert f"(`{row['id']}`)" in md, row["id"]
        assert row["license"] in md, row["id"]
        assert row["commercial_class"] in md, row["id"]


def test_wired_gate_clean_and_marigold_acknowledged():
    from amvfx import model_licences, models_library
    assert model_licences.gate_violations() == []
    manifest = model_licences.licence_manifest()
    assert manifest["wired_gate"]["ok"] is True
    wired = {r["id"]: r for r in manifest["models"] if r["wired"]}
    # No wired model is non-commercial or unknown, ever.
    for row in wired.values():
        assert row["commercial_class"] in ("yes", "restricted"), \
            row["id"]
    # The wired Marigold pair is RAIL-restricted and the manifest
    # says so with an acknowledgement -- not permissive.
    for mid in ("normals", "iid"):
        assert wired[mid]["commercial_class"] == "restricted"
        assert "RAIL" in \
            wired[mid]["restricted_acknowledgement"]
        assert models_library.commercial_use(
            models_library.catalog_entry(mid)) == "restricted"


def test_wired_gate_fails_on_nc_unknown_and_unacked_restricted():
    from amvfx import model_licences

    def entry(mid, licence, wired=True):
        return {"id": mid, "name": mid, "pass": "depth",
                "repo": f"x/{mid}", "profile": "gpu",
                "license": licence, "wired": wired}

    # Wired non-commercial: always a violation, ack or not.
    v = model_licences.gate_violations(
        [entry("nc", "CC-BY-NC-4.0")],
        acknowledgements={"nc": "we reviewed it"})
    assert any("nc" in x and "non-commercial" in x for x in v), v
    # Wired unknown licence: silence is not permission.
    v = model_licences.gate_violations(
        [entry("mystery", "")], acknowledgements={})
    assert any("mystery" in x and "unknown" in x for x in v), v
    v = model_licences.gate_violations(
        [entry("house", "Proprietary")], acknowledgements={})
    assert any("house" in x for x in v), v
    # Wired restricted without acknowledgement fails; with one it
    # passes; a stale acknowledgement (unwired now) fails.
    rail = entry("rail", "CreativeML Open RAIL++-M")
    v = model_licences.gate_violations([rail], acknowledgements={})
    assert any("rail" in x and "restricted" in x for x in v), v
    assert model_licences.gate_violations(
        [rail], acknowledgements={"rail": "RAIL terms noted"}) == []
    v = model_licences.gate_violations(
        [dict(rail, wired=False)],
        acknowledgements={"rail": "RAIL terms noted"})
    assert any("stale" in x and "rail" in x for x in v), v
    # Unwired NC/unknown catalog entries are discoverable, not a
    # gate violation -- the licence is listed so it is seen.
    assert model_licences.gate_violations(
        [entry("nc", "CC-BY-NC-4.0", wired=False)],
        acknowledgements={}) == []
    # Permissive wired needs no acknowledgement.
    assert model_licences.gate_violations(
        [entry("ok", "Apache-2.0")], acknowledgements={}) == []


def test_model_licences_cli_check_and_json(capsys):
    from amvfx import cli
    assert cli.main(["model-licences", "--check"]) == 0
    assert cli.main(["model-licences", "--json"]) == 0
    manifest = json.loads(capsys.readouterr().out)
    assert manifest["wired_gate"]["ok"] is True
    assert manifest["summary"]["models"] > 0


# ------------------------------------------------------------------
# diagnostics sanitizer
# ------------------------------------------------------------------

SECRET = "sk-live-SECRETVALUE123"
FRAME_BLOB = "iVBORw0KGgo" + "A" * 400


def _evil_bundle_inputs(tmp_path):
    """History + manifest + settings + reports carrying every
    leak shape: absolute/Windows/UNC paths, secrets under
    secret-named and unknown keys, frame data, data URIs, URL
    tokens."""
    job = tmp_path / "private" / "myjob"
    job.mkdir(parents=True)
    (job / "manifest.json").write_text(json.dumps({
        "app_version": "0.231.0",
        "input": "/home/someone/secret-clips/wedding.mp4",
        "kind": "video", "frames": 42, "fps": 24,
        "resolution": [1920, 1080], "profile": "lite",
        "passes": ["source", "alpha", "depth"],
        "scene_cuts": [10, 20],
        "warnings": ["one", "two"],
        "exports": {"output_mode": "sequence",
                    "image_format": "png",
                    "requested_output_dir":
                        "/home/someone/secret-clips/out"},
        "contact_sheet": {"path": str(job / "contact_sheet.png"),
                          "file": "contact_sheet.png"},
        "thumbnail": "data:image/png;base64," + FRAME_BLOB,
        "frame_data": FRAME_BLOB,
        "api_key": SECRET,
        "provenance": {"alpha": "model at /home/someone/models/x"},
    }))
    # A real frame file beside the manifest: never read.
    (job / "frame_00001.png").write_bytes(b"\x89PNG" + b"x" * 64)
    settings = {
        "theme": "midnight", "profile": "gpu",
        "hero_media": "/home/someone/secret-clips/hero.gif",
        "last_job_dir": r"C:\Users\someone\secret-clips\myjob",
        "api_key": SECRET, "unknown_future_key": SECRET,
        "extensions_enabled": {"ext1": True},
    }
    history = [{
        "time": "2026-12-19T10:00:00", "input": "wedding.mp4",
        "profile": "lite", "passes": ["source", "alpha"],
        "frames": 42, "resolution": "1920x1080",
        "output": str(job), "zip": str(job) + ".zip",
        "output_mode": "sequence", "resumed": False,
        "status": "available",
        "contact_sheet": str(job / "contact_sheet.png"),
    }]
    system_report = {
        "ok": False, "status": "warn",
        "rows": [{"name": "FFmpeg", "status": "warn",
                  "detail": "found at /home/someone/bin/ffmpeg "
                            "via https://example.test/dl"
                            "?token=" + SECRET,
                  "fix": r"copy C:\Users\someone\tools\ffmpeg.exe"
                         r" into place"}],
        "verdicts": [],
    }
    host_sync = [{
        "name": "After Effects panel (2026)",
        "destination": "/home/someone/Adobe/After Effects 2026/"
                       "Scripts/AMVFX_Panel.jsx",
        "status": "stale", "detail": "differs",
    }]
    return settings, history, system_report, host_sync


def test_diagnostics_bundle_has_no_footage_paths_or_secrets(tmp_path):
    from amvfx import diagnostics
    settings, history, system_report, host_sync = \
        _evil_bundle_inputs(tmp_path)
    bundle = diagnostics.diagnostics_bundle(
        app_dir=str(tmp_path), settings=settings,
        history_entries=history, system_report=system_report,
        host_sync_report=host_sync)
    text = json.dumps(bundle)
    # No secrets, no frame data, no data URIs.
    assert SECRET not in text
    assert FRAME_BLOB not in text
    assert "data:image" not in text
    assert "frame_data" not in text
    assert "thumbnail" not in text
    assert "contact_sheet" not in text
    # No paths beyond basenames.
    assert "/home/someone" not in text
    assert "secret-clips" not in text
    assert "C:\\Users" not in text
    assert str(tmp_path) not in text
    assert "token=" not in text
    # ...while the useful facts survive.
    assert bundle["privacy"]["contains_footage"] is False
    assert bundle["privacy"]["contains_frames"] is False
    assert bundle["opt_in"] is True
    assert bundle["settings"]["hero_media"] == "hero.gif"
    assert bundle["settings"]["last_job_dir"] == "myjob"
    assert "api_key" not in bundle["settings"]
    assert "unknown_future_key" not in bundle["settings"]
    job = bundle["recent_jobs"][0]
    assert job["input"] == "wedding.mp4"
    assert job["output_folder"] == "myjob"
    assert job["manifest"]["frames"] == 42
    assert job["manifest"]["passes"] == ["source", "alpha",
                                         "depth"]
    assert job["manifest"]["scene_cut_count"] == 2
    assert job["manifest"]["warning_count"] == 2
    assert job["manifest"]["input"] == "wedding.mp4"
    assert bundle["host_sync_report"][0]["destination"] == \
        "AMVFX_Panel.jsx"
    assert bundle["host_sync_report"][0]["status"] == "stale"
    assert "ffmpeg" in bundle["system_check"]["rows"][0]["detail"]
    assert bundle["model_licences"]["wired_gate"]["ok"] is True


def test_sanitize_string_path_and_url_shapes():
    from amvfx.diagnostics import sanitize, sanitize_string
    cases = {
        r"C:\Users\john\clips\clip.mp4": "clip.mp4",
        "/home/john/clips/clip.mp4": "clip.mp4",
        "failed at /home/john/clips/clip.mp4 badly":
            "failed at clip.mp4 badly",
        r"\\server\share\clip.mp4": "clip.mp4",
        "~/clips/clip.mp4": "clip.mp4",
        "copy AE/AMVFX_Panel.jsx manually":
            "copy AMVFX_Panel.jsx manually",
        # Not paths: pass/profile/provider slashes survive.
        "alpha/depth": "alpha/depth",
        "basecolor/roughness/metallic":
            "basecolor/roughness/metallic",
        "CUDA/DirectML/CoreML": "CUDA/DirectML/CoreML",
    }
    for raw, expected in cases.items():
        assert sanitize_string(raw) == expected, raw
    assert sanitize_string(
        "https://example.test/a/b?token=" + SECRET) == \
        "https://example.test"
    assert sanitize({"token": SECRET, "nested": {
        "password": SECRET, "ok": "/a/b/c.png"}}) == \
        {"nested": {"ok": "c.png"}}


def test_diagnostics_cli_and_api(tmp_path, capsys, monkeypatch):
    from amvfx import cli, desktop_api, diagnostics
    settings, history, system_report, host_sync = \
        _evil_bundle_inputs(tmp_path)
    bundle = diagnostics.diagnostics_bundle(
        app_dir=str(tmp_path), settings=settings,
        history_entries=history, system_report=system_report,
        host_sync_report=host_sync)
    monkeypatch.setattr(diagnostics, "diagnostics_bundle",
                        lambda app_dir=None: bundle)
    # CLI prints the bundle JSON.
    assert cli.main(["diagnostics"]) == 0
    printed = json.loads(capsys.readouterr().out)
    assert printed["amvfx_diagnostics"] == 1
    assert SECRET not in json.dumps(printed)
    # CLI --out writes the file.
    out = tmp_path / "diag.json"
    assert cli.main(["diagnostics", "--out", str(out)]) == 0
    assert json.loads(out.read_text())["version"] == \
        bundle["version"]
    # API route (the desktop button's POST).
    code, payload = desktop_api.handle("POST", "/api/diagnostics",
                                       {})
    assert code == 200
    assert payload["privacy"]["contains_frames"] is False


def test_host_sync_status_is_read_only(tmp_path, monkeypatch):
    from amvfx import host_extensions
    # Payload: a Resolve script + AE panel in a fake app folder.
    app = tmp_path / "app"
    (app / "DaVinci").mkdir(parents=True)
    (app / "DaVinci" / "AMVFX_Resolve.py").write_text("# v1\n")
    (app / "AE").mkdir()
    (app / "AE" / "AMVFX_Panel.jsx").write_text("// panel\n")
    (app / "VERSION").write_text("0.231.0\n")
    resolve_dir = tmp_path / "resolve"
    resolve_dir.mkdir()
    (resolve_dir / "AMVFX_Resolve.py").write_text("# old\n")
    monkeypatch.setenv("AMVFX_RESOLVE_SCRIPTS_DIR",
                       str(resolve_dir))
    monkeypatch.setenv("AMVFX_BLENDER_ADDONS_DIRS",
                       str(tmp_path / "no-blender"))
    monkeypatch.setenv("AMVFX_AE_PANEL_DIRS", "")
    monkeypatch.setenv("AMVFX_CEP_DIR", str(tmp_path / "no-cep"))
    report = host_extensions.host_sync_status(str(app))
    rows = {r["name"]: r for r in report}
    assert rows["DaVinci Resolve script"]["status"] == "stale"
    # Read-only: the stale copy is untouched, nothing created.
    assert (resolve_dir / "AMVFX_Resolve.py").read_text() == \
        "# old\n"
    assert not (tmp_path / "no-cep").exists()
    # Current once the copy matches -- still without writing.
    (resolve_dir / "AMVFX_Resolve.py").write_text("# v1\n")
    report = host_extensions.host_sync_status(str(app))
    rows = {r["name"]: r for r in report}
    assert rows["DaVinci Resolve script"]["status"] == "current"


def test_desktop_updates_diagnostics_button():
    html = _read("desktop/renderer/index.html")
    assert 'id="diagnostics-export"' in html
    assert "no footage or frames" in html
    assert "opt-in" in html
    js = _read("desktop/renderer/app.js")
    assert '$("diagnostics-export")' in js
    assert '"/api/diagnostics"' in js
    assert "downloadJson(r," in js
    assert "amvfx-diagnostics-" in js


def test_version_0_239_0_everywhere():
    assert _read("VERSION").strip() == "0.240.1"
    from amvfx import __version__
    assert __version__ == "0.240.1"
    for rel in ("desktop/package.json",
                "AE/cep-extension/CSXS/manifest.xml",
                "DaVinci/AMVFX_Resolve.py",
                "Blender Export/amvfx_blender_export/"
                "blender_manifest.toml"):
        assert "0.240.1" in _read(rel), rel
    assert "(0, 240, 1)" in _read(
        "Blender Export/amvfx_blender_export/__init__.py")
    assert "## v0.238.0" in _read("CHANGELOG.md")


if __name__ == "__main__":
    test_manifest_covers_every_catalog_model()
    test_shipped_manifest_files_are_not_stale()
    test_wired_gate_clean_and_marigold_acknowledged()
    test_wired_gate_fails_on_nc_unknown_and_unacked_restricted()
    test_sanitize_string_path_and_url_shapes()
    test_desktop_updates_diagnostics_button()
    test_version_0_239_0_everywhere()
    print("licence manifest + diagnostics: checks passed")
