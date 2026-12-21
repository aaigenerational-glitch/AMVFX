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


@pytest.mark.skipif(not shutil.which("node"), reason="node not available")
def test_hero_media_kind_and_particle_motion():
    script = _helpers_js() + """
const out = {
  mkv: heroMediaKind("C:/edits/hero.MKV"),
  m4v: heroMediaKind("/x/loop.m4v"),
  gif: heroMediaKind("/x/loop.gif"),
  junk: heroMediaKind("/x/notes.txt"),
  empty: heroMediaKind(""),
  accent: hexToRgbTriplet("#ff7b00", "0,0,0"),
  badAccent: hexToRgbTriplet("orange", "1,2,3"),
};
// Same wall-clock second at 60 Hz and 120 Hz must travel equally.
function travel(steps) {
  const p = {x: 100, y: 300, s: 60};
  for (let i = 0; i < steps; i++)
    particleAdvance(p, 1 / steps, 800, 360);
  return p.y;
}
out.y60 = travel(60);
out.y120 = travel(120);
const wrap = {x: 10, y: 0, s: 600};
particleAdvance(wrap, 0.05, 800, 360);
out.wrapped = wrap.wrapped === true && wrap.y === 364;
console.log(JSON.stringify(out));
"""
    r = subprocess.run(["node", "-e", script], capture_output=True,
                       text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    assert out["mkv"] == "video" and out["m4v"] == "video"
    assert out["gif"] == "image"
    assert out["junk"] == "" and out["empty"] == ""
    assert out["accent"] == "255,123,0"
    assert out["badAccent"] == "1,2,3"
    assert abs(out["y60"] - out["y120"]) < 0.01
    assert abs(out["y60"] - 240) < 0.01  # 60 px/s for 1 s
    assert out["wrapped"] is True


def test_desktop_hero_video_honours_motion_and_visibility():
    # No unconditional autoplay: JS decides after settings load.
    assert 'id="hero-video" autoplay' not in HTML
    assert "function syncHeroVideo" in JS
    assert 'classList.contains("no-anim")' in JS
    assert "vid.pause()" in JS
    assert 'addEventListener("visibilitychange", syncHeroVideo)' in JS
    # Broken/moved hero media hides instead of showing a broken icon.
    assert "img.onerror = vid.onerror = onError" in JS
    # Stale async hero loads cannot overwrite a newer apply.
    assert "heroMediaSeq" in JS


def test_customize_unsaved_edits_survive_immediate_saves():
    # Only patch keys are force-written back into customize controls.
    assert "new Set(Object.keys(patch))" in JS
    assert 'if (force("hero_media"))' in JS
    assert 'if (force("accent"))' in JS
    # Import still replaces everything.
    assert "applySettings(state.settings, null)" in JS
    # Save failures surface in the status line, not silence.
    assert '"Save failed: " + e.message' in JS
    assert "function customizeSave" in JS


def test_nav_density_toggle_state_marked():
    assert 'querySelectorAll("button[data-nav]")' in JS
    assert 'querySelectorAll("button[data-density]")' in JS
    css = _read("desktop", "renderer", "styles.css")
    assert "[data-nav].on" in css and "[data-density].on" in css


def test_hero_particles_accent_aware_and_pause_off_home():
    assert "hexToRgbTriplet(cs.getPropertyValue" in JS
    assert "particleAdvance(p, dt" in JS
    # Old frame-rate-dependent step and hard-coded hues are gone.
    assert "p.y -= p.s;" not in JS
    assert '"255,46,99" : "8,217,214"' not in JS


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
