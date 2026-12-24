"""Evening bundle: CEP panel icons, Pages favicon, motion-off truth.

- The AE CEP manifest declared no <Icons>, so After Effects showed
  a generic panel-tab icon. Icons are generated (text-only update
  channel): make_icons writes them, the completeness check repairs
  missing/corrupt ones, the installer copies the generated target
  tree (not the text-only payload), and host-extension sync
  regenerates them before copying (the payload swap deletes them).
- The Pages site (docs/index.html) had no favicon at all.
- Animations-off in the CEP panel only stopped the tab fade;
  button/card/progress motion kept moving. Desktop animations-off
  killed transitions but hover lifts then jumped instantly.
"""
import importlib.util
import os
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


def _icons_module(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location(
        "make_icons_evening2",
        os.path.join(ROOT, "desktop", "make_icons.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "ASSETS", str(tmp_path / "assets"))
    monkeypatch.setattr(module, "RENDERER", str(tmp_path / "renderer"))
    return module


def test_cep_manifest_declares_panel_icons():
    manifest = _read("AE", "cep-extension", "CSXS", "manifest.xml")
    root = ET.fromstring(manifest)
    icons = {el.get("Type"): (el.text or "").strip()
             for el in root.iter("Icon")}
    assert icons == {
        "Normal": "./images/IconLight.png",
        "RollOver": "./images/IconLightRollOver.png",
        "DarkNormal": "./images/IconDark.png",
        "DarkRollOver": "./images/IconDarkRollOver.png",
    }


def test_cep_icons_generated_at_panel_sizes(tmp_path, monkeypatch):
    module = _icons_module(tmp_path, monkeypatch)
    paths = module.make_icons()
    from PIL import Image
    for name, size in module.CEP_ICONS:
        assert name in paths
        with Image.open(paths[name]) as img:
            assert img.size == (size, size)
        # Isolated under the redirected tree, not the real repo.
        assert str(tmp_path) in paths[name]
    assert module._icons_complete()
    # A deleted panel icon makes the set incomplete and repairs.
    os.remove(paths["IconDark@2X.png"])
    assert not module._icons_complete()
    assert module.ensure_icons()
    assert module._icons_complete()
    # A wrong-size panel icon likewise.
    Image.new("RGBA", (64, 64)).save(paths["IconLight.png"])
    assert not module._icons_complete()
    assert module.ensure_icons()
    assert module._icons_complete()


def test_cep_icons_reach_the_host_copy():
    installer = _read("installer", "install.py")
    # Installer prefers the target tree (icons generated there).
    assert 'os.path.join(target, "AE", "cep-extension")' in installer
    assert '"IconLight.png"' in installer
    host = _read("amvfx", "host_extensions.py")
    # Sync regenerates icons before copying the CEP tree.
    assert "_ensure_cep_icons(app_dir, log)" in host
    assert host.index("_ensure_cep_icons(app_dir, log)") < \
        host.index('_sync_tree("After Effects CEP extension"')
    # Generated PNGs stay out of git / the text-only push.
    assert "AE/cep-extension/images/*.png" in _read(".gitignore")


def test_ico_payload_corruption_repairs(tmp_path, monkeypatch):
    module = _icons_module(tmp_path, monkeypatch)
    assert module.ensure_icons()
    ico = tmp_path / "assets" / "icon.ico"
    data = bytearray(ico.read_bytes())
    # Corrupt frame payloads, keep header/directory/sizes intact:
    # sizes-only verification called this complete.
    for i in range(2000, min(4000, len(data))):
        data[i] ^= 0xFF
    ico.write_bytes(bytes(data))
    assert not module._icons_complete()
    assert module.ensure_icons()
    assert module._icons_complete()


def test_icon_gradient_reaches_brand_colours(tmp_path, monkeypatch):
    module = _icons_module(tmp_path, monkeypatch)
    img = module.draw_icon(512)
    # A feet in the 512 viewBox: left leg ~x120, right leg ~x392,
    # y ~410 (below the counter, above the baseline).
    left = img.getpixel((110, 410))[:3]
    right = img.getpixel((402, 410))[:3]
    assert left[0] > 220 and left[1] < 90   # near #ff2e63
    assert right[1] > 180 and right[2] > 180  # near #08d9d6


def test_update_restores_generated_icons(tmp_path):
    import sys
    sys.path.insert(0, ROOT)
    from amvfx import updater
    app = tmp_path / "app"
    backup = tmp_path / "backup"
    # New payload has no icons and no make_icons (generation
    # cannot run): previous icons come back from the backup.
    for rel in updater._GENERATED_ICONS:
        saved = backup / rel
        saved.parent.mkdir(parents=True, exist_ok=True)
        saved.write_bytes(b"icon-bytes")
    (app / "desktop").mkdir(parents=True)
    updater._restore_generated_icons(
        str(app), str(backup), lambda *a: None)
    for rel in updater._GENERATED_ICONS:
        assert (app / rel).read_bytes() == b"icon-bytes"
    # And apply_update calls it before dropping the backup.
    src = _read("amvfx", "updater.py")
    assert src.index("_restore_generated_icons(app_dir, backup, log)") \
        < src.index("shutil.rmtree(backup, ignore_errors=True)\n"
                    "        # App and host extensions")


def test_pages_site_has_favicon():
    html = _read("docs", "index.html")
    assert '<link rel="icon" type="image/svg+xml" ' \
           'href="favicon.svg">' in html
    svg = _read("docs", "favicon.svg")
    assert svg.startswith("<svg")
    # Same small mark as the desktop favicon source.
    assert svg == _read("desktop", "assets", "icon-small.svg")


def test_scriptui_relight_builds_on_the_comp_it_built():
    jsx = _read("AE", "AMVFX_Panel.jsx")
    # Import returns its comp; relight uses that return value.
    assert "function buildPassComp()" in jsx
    assert "var comp = buildPassComp();" in jsx
    assert "comp.openInViewer();" in jsx
    # The wrong-comp path is gone from the relight build.
    build = jsx.split("btnRelBuild.onClick")[1].split(
        "btnRelRender.onClick")[0]
    assert "activeItem" not in build
    assert "btnImp.onClick()" not in build


def test_scriptui_exr_import_joins_the_comp():
    jsx = _read("AE", "AMVFX_Panel.jsx")
    assert 'layers.push({item: exrItem, name: "exr"});' in jsx
    assert "if (!first) first = exrItem;" in jsx


def test_cep_light_drag_survives_its_first_move():
    js = _read("AE", "cep-extension", "client", "main.js")
    assert "function refreshStage(keepHandles)" in js
    assert "if (!keepHandles) renderHandles();" in js
    # The drag move handler keeps its handle element alive.
    assert "syncLightCard(i); refreshStage(true);" in js
    assert 'h.addEventListener("pointercancel", up);' in js


def test_animations_off_stops_all_motion():
    cep_css = _read("AE", "cep-extension", "client", "styles.css")
    assert "body.no-anim *{animation:none!important;" \
           "transition:none!important}" in cep_css
    assert "body.no-anim .libCard:hover{transform:none}" in cep_css
    # The old partial rule is gone.
    assert "body.no-anim .tab,body.no-anim #tabs button" \
        not in cep_css
    desktop_css = _read("desktop", "renderer", "styles.css")
    assert "body.no-anim .card:hover" in desktop_css
    assert "body.no-anim #nav-items button:hover" in desktop_css
