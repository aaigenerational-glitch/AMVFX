"""Evening bundle v0.203.0: packaged-payload / host-extension /
icon / customization truth (bundle #4 today EST).

Regressions: the electron-builder packaged app (APP_DIR =
process.resourcesPath) shipped only amvfx/AE/DaVinci/VERSION/
models.json as extraResources, so host sync found no
"Blender Export" payload (Blender copy silently never synced),
Latest Update had no CHANGELOG.md, and icon regeneration had no
desktop/make_icons.py to load. Sync rows with status "skipped"
(payload missing) counted as success in desktop + installer, so
"Host extensions are at the app version" printed while a host was
never synced. _ensure_cep_icons gated on only two of the four CEP
icons, syncing a partial/corrupt set to AE. The Extensions tab
showed registry-literal v1.0 and "enabled" even when the payload
was absent. CEP theme changes kept a once-picked accent forever
(desktop resets to the theme pair); the installer window ignored
saved theme/accent/animations-off entirely. CHANGELOG also had no
v0.202.0 entry, so Latest Update showed v0.201.0 as newest.
"""
import json
import os
import re
import shutil
import subprocess

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as fh:
        return fh.read()


APP_JS = _read("desktop", "renderer", "app.js")
INSTALLER = _read("desktop", "renderer", "installer.html")
CEP_JS = _read("AE", "cep-extension", "client", "main.js")
CEP_CSS = _read("AE", "cep-extension", "client", "styles.css")


def test_packaged_extra_resources_cover_runtime_payload():
    pkg = json.loads(_read("desktop", "package.json"))
    res = {r["to"]: r for r in pkg["build"]["extraResources"]}
    # Everything the sidecar reads from APP_DIR at runtime.
    for needed in ("amvfx", "AE", "DaVinci", "Blender Export",
                   "blender", "VERSION", "models.json",
                   "CHANGELOG.md", "desktop"):
        assert needed in res, needed
    # desktop/ must carry make_icons.py as a real file (the Python
    # sidecar executes it; the asar copy cannot be loaded) without
    # dragging node_modules into the package.
    assert "make_icons.py" in res["desktop"]["filter"]
    assert not any("node_modules" in f
                   for f in res["desktop"]["filter"])


def test_sync_skipped_is_not_success():
    assert 'e.status === "error" || e.status === "skipped"' in APP_JS
    assert APP_JS.count('"skipped"') >= 2  # sync button + update apply
    # v0.289.0: + packaged-blocked branch in installer install
    assert INSTALLER.count('e.status === "skipped"') == 3


def test_cep_icons_regenerate_when_any_of_four_missing(tmp_path):
    from amvfx import host_extensions
    app = tmp_path / "app"
    (app / "desktop").mkdir(parents=True)
    shutil.copy(os.path.join(ROOT, "desktop", "make_icons.py"),
                app / "desktop" / "make_icons.py")
    images = app / "AE" / "cep-extension" / "images"
    images.mkdir(parents=True)
    # The old gate pair present (valid), the other two absent:
    # the gate returned early and AE got a partial icon set.
    src = os.path.join(ROOT, "AE", "cep-extension", "images")
    for name in ("IconLight.png", "IconDark@2X.png"):
        shutil.copy(os.path.join(src, name), images / name)
    logs = []
    host_extensions._ensure_cep_icons(str(app), logs.append)
    from PIL import Image
    for name, size in (("IconLight.png", 23), ("IconLight@2X.png", 46),
                       ("IconDark.png", 23), ("IconDark@2X.png", 46)):
        with Image.open(images / name) as img:
            assert img.size == (size, size), name


def test_extensions_tab_version_and_present_truth(tmp_path, monkeypatch):
    from amvfx import settings as user_settings
    monkeypatch.setenv("HOME", str(tmp_path))
    (tmp_path / "VERSION").write_text("9.9.9\n")
    exts = {e["id"]: e
            for e in user_settings.list_extensions(str(tmp_path))}
    # Built-ins ship/sync at the app version, not registry "1.0".
    assert exts["blender"]["version"] == "9.9.9"
    assert exts["ae-cep"]["version"] == "9.9.9"
    # No payload in this app dir: present is False, and the card
    # must say so instead of "enabled".
    assert exts["blender"]["present"] is False
    assert "payload missing" in APP_JS
    assert "e.present === false" in APP_JS


def test_cep_theme_resets_accent_to_theme_pair():
    # THEME_ACCENTS pairs match the CEP stylesheet theme rules.
    block = CEP_JS[CEP_JS.index("var THEME_ACCENTS"):
                   CEP_JS.index("};", CEP_JS.index("var THEME_ACCENTS"))]
    pairs = {m[0]: (m[1], m[2]) for m in re.findall(
        r'(\w+): \["(#[0-9a-f]{6})", "(#[0-9a-f]{6})"\]', block)}
    assert set(pairs) == {"midnight", "sakura", "neon", "mono",
                          "sunset", "forest"}
    for theme, accent, accent2 in (
            (m.group(1), m.group(2), m.group(3)) for m in re.finditer(
                r'body\[data-theme="(\w+)"\]\{[^}]*--accent:(#[0-9a-f]{6});'
                r'--accent2:(#[0-9a-f]{6})', CEP_CSS)):
        assert pairs[theme] == (accent, accent2), theme
    assert "accent: THEME_ACCENTS[theme] || null" in CEP_JS
    # Cleared accent drops the inline pair (theme colours return).
    assert 'removeProperty("--accent")' in CEP_JS


def test_installer_applies_saved_customization():
    assert "applyCustomization(s.settings)" in INSTALLER
    assert 'classList.toggle("no-anim", reduced)' in INSTALLER
    assert 'classList.toggle("motion-full"' in INSTALLER
    assert "dataset.theme = s.theme" in INSTALLER


def test_changelog_latest_matches_version():
    version = _read("VERSION").strip()
    changelog = _read("CHANGELOG.md")
    latest = re.search(r"^## v(\d+\.\d+\.\d+)", changelog, re.M)
    assert latest and latest.group(1) == version
    # The v0.202.0 entry the afternoon bundle skipped is present.
    assert "## v0.202.0" in changelog


@pytest.mark.skipif(not shutil.which("node"),
                    reason="node not available")
def test_cep_save_customize_null_deletes_accent():
    start = CEP_JS.index("function sanitizeCustomize")
    end = CEP_JS.index("function loadCustomize", start)
    save_start = CEP_JS.index("function saveCustomize")
    save_end = CEP_JS.index("ACCENTS.forEach", save_start)
    script = CEP_JS[start:end] + """
var store = {amvfxCustomize: JSON.stringify(
  {theme: "neon", accent: ["#ffb84d", "#ff4d8d"]})};
var localStorage = {getItem: function (k) { return store[k]; },
                    setItem: function (k, v) { store[k] = v; }};
function loadCustomize() {
  try { return sanitizeCustomize(
    JSON.parse(localStorage.getItem("amvfxCustomize") || "{}")); }
  catch (e) { return {}; } }
function applyCustomize(c) { globalThis.__applied = c; }
""" + CEP_JS[save_start:save_end] + """
saveCustomize({theme: "sakura", accent: null});
console.log(JSON.stringify(
  {stored: JSON.parse(store.amvfxCustomize),
   applied: globalThis.__applied}));
"""
    out = subprocess.run(["node", "-e", script], capture_output=True,
                         text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    data = json.loads(out.stdout.strip())
    assert data["stored"] == {"theme": "sakura"}
    assert "accent" not in data["applied"]
