"""Evening bundle v0.187.0: hero/motion + customize + CEP + icon truth.

Regressions: the desktop hero video autoplayed regardless of
animations-off / reduced motion (the CEP background video already
paused), kept decoding on other sections, and a picker-offered .mkv
hero was sent to <img>; unsaved Customize edits were discarded by
any immediate save (theme/nav/density) because applySettings rewrote
every control from saved settings; nav/density toggles showed no
active state; customize save failures were silent unhandled
rejections; the hero particle loop ran at display-refresh speed
(2x on 120 Hz), ignored the chosen accents, and drew while Home was
hidden. CEP: Sunset/Forest themes never reached the panel, OS
reduced-motion was ignored, every customize save rebuilt (restarted)
the background loop and clobbered a typed bg path, accent swatches
were mouse-only divs. Icons: a half-written PNG kept its magic bytes
and size floor, so _icons_complete called it intact and repair never
ran; generation wrote files in place.
"""
import importlib.util
import json
import os
import shutil
import subprocess

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as fh:
        return fh.read()


JS = _read("desktop", "renderer", "app.js")
HTML = _read("desktop", "renderer", "index.html")
CEP_JS = _read("AE", "cep-extension", "client", "main.js")
CEP_HTML = _read("AE", "cep-extension", "client", "index.html")
CEP_CSS = _read("AE", "cep-extension", "client", "styles.css")


def _helpers_js():
    start = JS.index("function heroMediaKind")
    end = JS.index("const reducedMotionQuery")
    return JS[start:end]


def test_cep_theme_parity_and_reduced_motion():
    for theme in ("sunset", "forest"):
        assert f'value="{theme}"' in CEP_HTML
        assert f'body[data-theme="{theme}"]' in CEP_CSS
    assert "prefers-reduced-motion: reduce" in CEP_JS
    assert "function motionOff" in CEP_JS
    assert 'motionOff(loadCustomize()) ? "" : " autoplay"' in CEP_JS
    assert "reducedMotionQuery.addEventListener" in CEP_JS


def test_cep_background_not_restarted_by_unrelated_saves():
    assert "if (p === currentBgPath)" in CEP_JS
    # Typed-but-unapplied bg path survives unrelated customize saves.
    assert "appliedBgPath" in CEP_JS
    # Broken bg media hides instead of floating a broken glyph.
    assert 'media.style.display = "none"' in CEP_JS
    # Swatches are real buttons with pressed state.
    assert 'document.createElement("button")' in CEP_JS
    assert 's.setAttribute("aria-pressed", "false")' in CEP_JS


def _icons_module(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location(
        "make_icons_evening",
        os.path.join(ROOT, "desktop", "make_icons.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "ASSETS", str(tmp_path / "assets"))
    monkeypatch.setattr(module, "RENDERER", str(tmp_path / "renderer"))
    return module


def test_icon_integrity_decode_verified(tmp_path, monkeypatch):
    module = _icons_module(tmp_path, monkeypatch)
    assert module.ensure_icons()
    assert module._icons_complete()
    # No temp litter from atomic writes.
    assert not list(tmp_path.rglob("*.tmp"))

    # Half-written PNG: magic bytes + >200 bytes used to pass.
    icon = tmp_path / "assets" / "icon.png"
    data = icon.read_bytes()
    icon.write_bytes(data[:400])
    assert not module._icons_complete()
    assert module.ensure_icons()
    assert module._icons_complete()

    # Wrong-size (but valid) PNG is not a complete set either.
    from PIL import Image
    Image.new("RGBA", (64, 64)).save(
        tmp_path / "assets" / "icon-512.png")
    assert not module._icons_complete()
    assert module.ensure_icons()
    assert module._icons_complete()

    # Truncated ICO with intact magic likewise repairs.
    ico = tmp_path / "assets" / "icon.ico"
    ico.write_bytes(ico.read_bytes()[:300])
    assert not module._icons_complete()
    assert module.ensure_icons()
    assert module._icons_complete()
