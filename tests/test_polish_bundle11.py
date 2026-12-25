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


@needs_node
def test_commercial_badge_truth():
    out = _node(_fn("commercialBadge") + """
console.log(JSON.stringify(["yes", "restricted",
  "non-commercial", "unknown", "bogus", null]
  .map((c) => commercialBadge(c).label)));""")
    assert out == ["Commercial use OK", "Use restrictions",
                   "Non-commercial weights",
                   "Licence not stated",
                   "Licence: check terms",
                   "Licence: check terms"]


@needs_node
def test_model_chip_and_profile_card_helpers():
    out = _node(_fn("modelMatchesChip") + _fn(
        "profileReadinessCard") + """
const models = [
  {id: "depth", installed: true, state: "installed",
   profile: "lite", commercial: "yes", wired: true},
  {id: "alpha", installed: false, state: "partial",
   profile: "lite", commercial: "non-commercial", wired: true},
  {id: "x", installed: false, state: "missing",
   profile: "gpu", commercial: "unknown", wired: false}];
const card = profileReadinessCard("lite",
  {ready: false, required: ["depth", "alpha"],
   installed: ["depth"], missing: [], partial: ["alpha"],
   total: 2},
  {depth: {name: "Depth"}, alpha: {name: "Alpha"}}, []);
console.log(JSON.stringify({
  installed: models.filter((m) =>
    modelMatchesChip(m, "Installed")).map((m) => m.id),
  nc: models.filter((m) =>
    modelMatchesChip(m, "Non-commercial")).map((m) => m.id),
  pct: card.pct, states: card.models.map((m) => m.state),
  label: card.label}));""")
    assert out == {"installed": ["depth"], "nc": ["alpha"],
                   "pct": 50,
                   "states": ["installed", "partial"],
                   "label": "Lite profile"}


def test_models_tab_structure():
    for marker in ('id="model-profiles"', 'id="model-chips"',
                   'id="model-list"', 'id="discover-list"'):
        assert marker in HTML
    for marker in ("licenceBadgesHtml(m.license, m.commercial)",
                   "Size on disk", "renderModelProfiles()",
                   "renderModelChips()", "discoverCardHtml",
                   "data-profile-install"):
        assert marker in JS, marker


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


@needs_node
def test_extension_host_grouping():
    out = _node(_const("HOST_CARDS") + _fn("hostKeyForSyncRow")
                + _fn("syncSummary")
                + _fn("extensionHostGroups") + """
const exts = [
  {id: "ae-cep", host: "After Effects"},
  {id: "blender", host: "Blender"},
  {id: "davinci", host: "DaVinci Resolve"},
  {id: "fusion", host: "Fusion / Nuke"},
  {id: "mine", host: "My Host"}];
const rows = [
  {name: "After Effects CEP extension", status: "current"},
  {name: "After Effects panel (2025)", status: "stale"},
  {name: "DaVinci Resolve script", status: "current"}];
const groups = extensionHostGroups(exts, rows);
console.log(JSON.stringify(groups.map((g) => ({
  key: g.key, label: g.label, exts: g.extensions.length,
  rows: g.syncRows.length, state: g.summary.state,
  syncHost: g.syncHost}))));""")
    by_key = {g["key"]: g for g in out}
    assert [g["label"] for g in out[:5]] == [
        "After Effects", "Blender", "DaVinci Resolve",
        "Fusion", "Nuke"]
    assert by_key["ae"]["state"] == "behind"
    assert by_key["ae"]["rows"] == 2
    assert by_key["blender"]["state"] == "not-detected"
    assert by_key["resolve"]["state"] == "current"
    # Fusion and Nuke share the one generated-layouts entry and
    # have nothing to sync.
    assert by_key["fusion"]["exts"] == 1
    assert by_key["nuke"]["exts"] == 1
    assert by_key["fusion"]["syncHost"] is None
    assert by_key["custom:My Host"]["exts"] == 1


def test_extensions_tab_structure():
    assert 'id="extensions-status"' in HTML
    assert 'class="cards host-cards"' in HTML
    for marker in ("data-sync-host", "Sync not needed",
                   "generated per job", "Installs to",
                   "/api/extensions/sync"):
        assert marker in JS, marker


# ---- Updates ----------------------------------------------------

@needs_node
def test_version_journey_states():
    out = _node(_fn("versionJourney") + _fn("updateNotesRows")
                + _fn("changelogCards") + """
console.log(JSON.stringify({
  unchecked: versionJourney(null, "0.278.0"),
  current: versionJourney({current: "0.278.0",
    latest: "0.278.0", update_available: false}, null),
  available: versionJourney({current: "0.278.0",
    latest: "0.278.0", update_available: true,
    model_changes: [{change: "replaced", model: "depth",
      detail: "new"}], recent_commits: [{sha: "abc",
      message: "x"}]}, null),
  error: versionJourney({current: "0.278.0",
    error: "offline"}, null),
  notes: updateNotesRows({model_changes: [
      {change: "retired", model: "old", detail: "gone"}],
    recent_commits: [{sha: "def", message: "y"}]}),
  cards: changelogCards([
    {version: "v2", date: "d2", items: ["a","b","c","d","e",
      "f","g"]},
    {version: "v1", date: "d1", items: ["a","b"]}], 6),
}));""")
    assert out["unchecked"]["state"] == "unchecked"
    assert out["current"]["nodes"][1]["note"].startswith(
        "up to date")
    assert out["available"]["state"] == "available"
    assert "1 model change(s)" in \
        out["available"]["nodes"][1]["note"]
    assert out["error"]["state"] == "error"
    assert out["notes"][0]["badge"] == "Model retired"
    assert out["notes"][1]["badge"] == "def"
    assert out["cards"][0]["latest"] is True
    assert len(out["cards"][0]["shownItems"]) == 6
    assert out["cards"][0]["more"] == 1
    assert out["cards"][1]["more"] == 1


def test_updates_tab_structure():
    for marker in ('id="update-journey"', 'id="update-sync"',
                   'id="update-changelog"', 'id="update-notes"'):
        assert marker in HTML
    # Notes are labelled rows now, not a bare <ul>.
    assert '<ul id="update-notes">' not in HTML
    for marker in ("renderUpdateJourney()", "renderUpdateSync()",
                   "renderUpdateChangelog(r.archive",
                   "labelledRowsHtml("):
        assert marker in JS, marker


# ---- Presets ----------------------------------------------------

@needs_node
def test_unified_preset_entries():
    out = _node(_fn("buildPresetEntries")
                + _fn("presetBrowserCategories")
                + _fn("presetEntryMatchesBrowser") + """
const entries = buildPresetEntries({
  presets: [{id: "clean", label: "Clean", category: "Clean",
    description: "neutral", settings: {}}],
  customPresets: ["Mine"],
  looks: [{name: "Ink", custom: false},
          {name: "My Look", custom: true}],
  stackPresets: {"Neon Night": [{}, {}], "Mine Stack": [{}]},
  stackCategories: {"Neon Night": "Night"}});
console.log(JSON.stringify({
  kinds: entries.map((e) => e.kind),
  cats: presetBrowserCategories(entries),
  neon: entries.find((e) => e.name === "Neon Night"),
  search: entries.filter((e) =>
    presetEntryMatchesBrowser(e, "All", "neon"))
    .map((e) => e.name),
  catFilter: entries.filter((e) =>
    presetEntryMatchesBrowser(e, "Custom looks", ""))
    .map((e) => e.name),
  relightCat: entries.filter((e) =>
    presetEntryMatchesBrowser(e, "Clean", ""))
    .map((e) => e.name)}));""")
    assert out["kinds"] == ["relight", "custom-preset", "look",
                            "custom-look", "stack", "stack"]
    for cat in ("All", "Relight presets", "Custom presets",
                "AMV looks", "Custom looks", "Stack presets",
                "Clean"):
        assert cat in out["cats"]
    assert out["neon"]["category"] == "Starter look · Night"
    assert out["neon"]["layers"] == 2
    assert out["search"] == ["Neon Night"]
    assert out["catFilter"] == ["My Look"]
    assert out["relightCat"] == ["Clean"]


def test_presets_tab_structure():
    for marker in ('id="preset-browser"', 'id="preset-search"',
                   'id="preset-cats"', 'id="preset-count"',
                   'data-cc-from="presets"'):
        assert marker in HTML
    for marker in ("data-look-stage", "data-look-cc",
                   "data-stack-apply", "openCcBrowserFor",
                   "presetBrowserLimit"):
        assert marker in JS, marker


def test_bundle11_css_walls():
    for marker in (".badge-row", ".labelled-row",
                   ".readiness-bar", ".host-cards",
                   ".update-journey", ".changelog-card",
                   ".show-more", "forced-colors"):
        assert marker in CSS, marker


def test_version_0_269_0():
    assert _read("VERSION").strip() == "0.308.0"
    assert '__version__ = "0.308.0"' in _read("amvfx",
                                              "__init__.py")
    assert '"version": "0.308.0"' in _read("desktop",
                                           "package.json")
    assert "## v0.295.0" in _read("CHANGELOG.md")
    assert "(0, 308, 0)" in _read(
        "Blender Export", "amvfx_blender_export", "__init__.py")
