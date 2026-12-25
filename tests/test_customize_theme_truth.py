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


def test_cep_accent_and_background_video_motion():
    js = _read("AE", "cep-extension", "client", "main.js")
    assert 'document.body.style.setProperty("--accent"' in js
    assert 'document.documentElement.style.setProperty("--accent"' not in js
    assert "bgVideo.pause()" in js
    # No unconditional autoplay when animations are off.
    assert "'<video autoplay" not in js
    assert 'motionOff(loadCustomize()) ? "" : " autoplay"' in js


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
