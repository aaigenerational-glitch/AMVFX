"""Customize truth (v0.182.0): Sunset/Forest themes persisted, custom
accents actually applied in every theme (desktop + CEP), CEP
background video honours animations-off, icon repair completeness."""
import importlib.util
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as fh:
        return fh.read()


def test_every_ui_theme_survives_settings_validation():
    from amvfx import settings
    html = _read("desktop", "renderer", "index.html")
    ui_themes = set(re.findall(r'data-theme="([a-z]+)"', html))
    assert {"sunset", "forest"} <= ui_themes
    for theme in ui_themes:
        warnings = []
        out = settings.validate_settings({"theme": theme}, warnings)
        assert out["theme"] == theme, (theme, warnings)
    css = _read("desktop", "renderer", "styles.css")
    for theme in ui_themes - {"midnight"}:
        assert f'body[data-theme="{theme}"]' in css


def test_desktop_accents_set_on_body_not_root():
    js = _read("desktop", "renderer", "app.js")
    # body[data-theme] declares --accent on body; a value set on
    # documentElement is only inherited and loses to that rule.
    assert 'document.body.style.setProperty("--accent"' in js
    assert 'document.documentElement.style.setProperty("--accent"' not in js
    # Active theme/accent state is marked for the user + AT.
    assert 'b.setAttribute("aria-pressed"' in js
    css = _read("desktop", "renderer", "styles.css")
    assert "#theme-row button.on" in css and ".swatch.on" in css


def test_cep_accent_and_background_video_motion():
    js = _read("AE", "cep-extension", "client", "main.js")
    assert 'document.body.style.setProperty("--accent"' in js
    assert 'document.documentElement.style.setProperty("--accent"' not in js
    assert "bgVideo.pause()" in js
    # No unconditional autoplay when animations are off.
    assert "'<video autoplay" not in js
    assert 'loadCustomize().animations === false ? "" : " autoplay"' in js


def test_ensure_icons_repairs_missing_or_corrupt(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location(
        "make_icons_truth",
        os.path.join(ROOT, "desktop", "make_icons.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "ASSETS", str(tmp_path / "assets"))
    monkeypatch.setattr(module, "RENDERER", str(tmp_path / "renderer"))

    ico = module.ensure_icons()
    assert ico and os.path.getsize(ico) > 1000
    assert module._icons_complete()

    # Deleted favicon used to stay deleted (only icon.ico was checked).
    os.remove(tmp_path / "renderer" / "favicon.png")
    assert not module._icons_complete()
    assert module.ensure_icons()
    assert (tmp_path / "renderer" / "favicon.png").is_file()

    # Corrupt/truncated icon.png likewise regenerates.
    (tmp_path / "assets" / "icon.png").write_bytes(b"not a png")
    assert not module._icons_complete()
    assert module.ensure_icons()
    assert module._icons_complete()
