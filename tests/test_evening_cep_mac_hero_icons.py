"""Evening bundle (v0.289.0): CEP theme/rollover icons, macOS icon
inset, hero particle respawn/resize truth.

- CEP IconLight/IconDark were byte-identical dark squares and
  RollOver reused Normal, so the light AE UI got a dark tile and
  hovering the panel tab changed nothing. Eight distinct marks now
  (light/dark x normal/rollover x 23/46px), transparent ground.
- macOS pointed electron-builder at the full-bleed master icon;
  native Dock icons sit in an ~824/1024 body, so AMVFX rendered
  oversized. icon-mac.png carries the inset artwork.
- Hero particles respawned at Math.random()*canvas.width (device
  pixels, up to 2x the CSS width), so half wrapped off-canvas on
  scaled displays; resize reseeded the whole field every event.
"""
import hashlib
import importlib.util
import json
import os
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as fh:
        return fh.read()


def _icons_module(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location(
        "amvfx_make_icons_evening",
        os.path.join(ROOT, "desktop", "make_icons.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "ASSETS", str(tmp_path / "assets"))
    monkeypatch.setattr(module, "RENDERER", str(tmp_path / "renderer"))
    return module


def test_cep_icons_distinct_per_theme_and_rollover(tmp_path,
                                                    monkeypatch):
    module = _icons_module(tmp_path, monkeypatch)
    paths = module.make_icons()
    from PIL import Image
    digests = {}
    for name, size in module.CEP_ICONS:
        with Image.open(paths[name]) as img:
            assert img.size == (size, size), name
            # Transparent ground: host tab colour shows through.
            assert img.getpixel((0, 0))[3] == 0, name
        with open(paths[name], "rb") as fh:
            digests[name] = hashlib.md5(fh.read()).hexdigest()
    # No two variants share artwork (the old Light==Dark bug).
    assert len(set(digests.values())) == len(digests)
    assert module._icons_complete()
    # A deleted rollover icon is incompleteness, not a silent
    # generic-icon fallback on hover.
    os.remove(paths["IconDarkRollOver@2X.png"])
    assert not module._icons_complete()
    assert module.ensure_icons()
    assert module._icons_complete()


def test_cep_manifest_and_packaging_name_rollover_icons():
    manifest = read("AE", "cep-extension", "CSXS", "manifest.xml")
    icons = {el.get("Type"): (el.text or "").strip()
             for el in ET.fromstring(manifest).iter("Icon")}
    assert icons == {
        "Normal": "./images/IconLight.png",
        "RollOver": "./images/IconLightRollOver.png",
        "DarkNormal": "./images/IconDark.png",
        "DarkRollOver": "./images/IconDarkRollOver.png",
    }
    build = read("AE", "build_cep.py")
    for name in ("IconLightRollOver.png", "IconLightRollOver@2X.png",
                 "IconDarkRollOver.png", "IconDarkRollOver@2X.png"):
        assert name in build, name
    from amvfx import updater
    names = {os.path.basename(p) for p in updater._GENERATED_ICONS}
    assert {"IconLightRollOver.png", "IconLightRollOver@2X.png",
            "IconDarkRollOver.png", "IconDarkRollOver@2X.png",
            "icon-mac.png"} <= names


def test_mac_icon_inset_and_wired(tmp_path, monkeypatch):
    module = _icons_module(tmp_path, monkeypatch)
    paths = module.make_icons()
    from PIL import Image
    with Image.open(paths["icon-mac.png"]) as img:
        assert img.size == (1024, 1024)
        # Transparent margin around the ~824px body.
        assert img.getpixel((0, 0))[3] == 0
        assert img.getpixel((512, 10))[3] == 0
        assert img.getpixel((512, 512))[3] == 255
    pkg = json.loads(read("desktop", "package.json"))
    assert pkg["build"]["mac"]["icon"] == "assets/icon-mac.png"
    # Windows/Linux keep their full-bleed sources.
    assert pkg["build"]["win"]["icon"] == "assets/icon.ico"
    assert pkg["build"]["linux"]["icon"] == "assets/icon.png"
    os.remove(paths["icon-mac.png"])
    assert not module._icons_complete()


def test_hero_particles_respawn_in_css_pixels_and_survive_resize():
    js = read("desktop", "renderer", "app.js")
    assert "p.x = Math.random() * cssW" in js
    assert "Math.random() * canvas.width" not in js
    # Resize scales existing particles instead of reseeding.
    assert "p.x *= cssW / prevW" in js
    assert "prevW = cssW; prevH = cssH;" in js


def test_version_bumped_everywhere():
    assert read("VERSION").strip() == "0.307.0"
    assert '__version__ = "0.307.0"' in read("amvfx", "__init__.py")
    assert '"version": "0.307.0"' in read("desktop", "package.json")
    assert "## v0.295.0" in read("CHANGELOG.md")
