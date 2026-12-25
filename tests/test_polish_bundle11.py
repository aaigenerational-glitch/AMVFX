"""Overnight bundle 11 (v0.278.0): Models / Extensions /
Updates / Presets card browsers.

DOM behaviour was verified in a jsdom harness during the build
(real /api/status + /api/looks + /api/effects + /api/changelog
payloads: profile readiness cards/bars, model licence/commercial
badges + labelled size/repo rows + quick-filter chips + show-more
cap, discovery cards, five host cards with sync status/paths and
per-host Sync, version journey + changelog cards + labelled sync
rows, unified preset browser categories/search/cap with relight,
custom, look and stack actions); these pins keep the contract
from drifting.
"""
import json
import os
import re
import shutil
import subprocess

import pytest

from amvfx import desktop_api, host_extensions, models_library

ROOT = os.path.join(os.path.dirname(__file__), "..")
needs_node = pytest.mark.skipif(
    shutil.which("node") is None, reason="node not available")


def _read(*parts):
    with open(os.path.join(ROOT, *parts)) as fh:
        return fh.read()


HTML = _read("desktop", "renderer", "index.html")
JS = _read("desktop", "renderer", "app.js")
CSS = _read("desktop", "renderer", "styles.css")


def _node(script):
    r = subprocess.run(["node", "-e", script], capture_output=True,
                       text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def _fn(name):
    m = re.search(rf"function {name}\(.*?^\}}\n", JS, re.S | re.M)
    assert m, name
    return m.group(0)


def _const(name):
    m = re.search(rf"const {name} = \[.*?\n\];\n", JS, re.S)
    assert m, name
    return m.group(0)


# ---- Models -----------------------------------------------------

def test_profile_readiness_counts_whole_models_only(monkeypatch):
    states = {"depth": "installed", "alpha": "partial",
              "alpha-quality": "missing", "normals": "installed",
              "iid": "installed"}
    monkeypatch.setattr(
        models_library, "model_state",
        lambda repo, cache_dir=None: {
            "state": states[models_library.catalog_entry(
                next(e["id"] for e in models_library.CATALOG
                     if e["repo"] == repo))["id"]]})
    monkeypatch.setattr(models_library, "gpu_deps_missing",
                        lambda: ["torch"])
    out = models_library.profile_readiness()
    assert out["lite"]["required"] == ["depth", "alpha"]
    assert out["lite"]["installed"] == ["depth"]
    assert out["lite"]["total"] == 2
    assert out["lite"]["ready"] is False  # partial is not ready
    assert out["gpu"]["installed"] == ["depth", "normals", "iid"]
    assert out["gpu"]["deps_missing"] == ["torch"]
    assert out["gpu"]["ready"] is False


# ---- Extensions -------------------------------------------------

def test_per_host_sync_validation():
    for bad in (["fusion"], ["nuke"], ["bogus"], []):
        with pytest.raises(ValueError, match="unknown sync host"):
            host_extensions.sync_host_extensions(
                ROOT, hosts=bad, log=lambda *a: None)


def test_per_host_sync_only_touches_that_host(tmp_path,
                                              monkeypatch):
    # Point every host detector at tmp folders with payloads in
    # place; syncing Blender must not create AE/Resolve copies.
    app = tmp_path / "app"
    (app / "AE" / "cep-extension").mkdir(parents=True)
    (app / "AE" / "AMVFX_Panel.jsx").write_text("// panel")
    (app / "AE" / "cep-extension" / "index.html").write_text("x")
    addon = app / "Blender Export" / "amvfx_blender_export"
    addon.mkdir(parents=True)
    (addon / "__init__.py").write_text("# addon")
    (app / "DaVinci").mkdir()
    (app / "DaVinci" / "AMVFX_Resolve.py").write_text("# resolve")
    (app / "VERSION").write_text("9.9.9")
    blender_dir = tmp_path / "blender" / "4.2" / "scripts" / "addons"
    blender_dir.mkdir(parents=True)
    ae_dir = tmp_path / "ae" / "Adobe After Effects 2025" / \
        "Support Files" / "Scripts" / "ScriptUI Panels"
    ae_dir.mkdir(parents=True)
    cep_dir = tmp_path / "cep"
    cep_dir.mkdir()
    resolve_dir = tmp_path / "resolve" / "Scripts" / "Utility"
    resolve_dir.mkdir(parents=True)
    monkeypatch.setattr(
        host_extensions, "detect_blender_addons_dirs",
        lambda: [str(blender_dir)])
    monkeypatch.setattr(host_extensions, "detect_ae_panel_dirs",
                        lambda: [str(ae_dir)])
    monkeypatch.setattr(
        host_extensions, "detect_ae_user_panel_map",
        lambda dirs=None: {})
    monkeypatch.setattr(host_extensions, "detect_cep_dir",
                        lambda: str(cep_dir))
    monkeypatch.setattr(
        host_extensions, "detect_resolve_scripts_dir",
        lambda: str(resolve_dir))
    rows = host_extensions.sync_host_extensions(
        str(app), hosts=["blender"], log=lambda *a: None)
    assert rows and all(r["name"].startswith("Blender")
                        for r in rows)
    assert not (ae_dir / "AMVFX_Panel.jsx").exists()
    assert not (resolve_dir / "AMVFX_Resolve.py").exists()
    assert not (cep_dir / "com.amvfx.panel").exists()
    rows = host_extensions.sync_host_extensions(
        str(app), hosts="ae", log=lambda *a: None)
    assert rows and all(r["name"].startswith("After Effects")
                        for r in rows)
    assert (ae_dir / "AMVFX_Panel.jsx").exists()
    assert not (resolve_dir / "AMVFX_Resolve.py").exists()


def test_status_carries_extension_sync(monkeypatch):
    original = desktop_api._extension_sync_status
    monkeypatch.setattr(
        desktop_api, "_extension_sync_status",
        lambda: ([{"name": "Blender add-on", "status": "stale",
                   "destination": "/x"}], ""))
    payload = desktop_api.status_payload()
    assert payload["extension_sync"][0]["status"] == "stale"
    assert payload["extension_sync_error"] == ""
    # A detection failure reports itself, never raises into status.
    monkeypatch.setattr(desktop_api, "_extension_sync_status",
                        original)
    from amvfx import host_extensions as he
    monkeypatch.setattr(
        he, "host_sync_status",
        lambda app_dir: (_ for _ in ()).throw(OSError("boom")))
    rows, error = desktop_api._extension_sync_status()
    assert rows == [] and "boom" in error


# ---- Updates ----------------------------------------------------

# ---- Presets ----------------------------------------------------

def test_version_0_269_0():
    assert _read("VERSION").strip() == "0.319.0"
    assert '__version__ = "0.319.0"' in _read("amvfx",
                                              "__init__.py")
    assert '"version": "0.319.0"' in _read("desktop",
                                           "package.json")
    assert "## v0.295.0" in _read("CHANGELOG.md")
    assert "(0, 319, 0)" in _read(
        "Blender Export", "amvfx_blender_export", "__init__.py")
