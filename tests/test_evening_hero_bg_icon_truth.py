"""Evening bundle v0.199.0: hero/background load-failure truth,
CEP customize sanitising, Pages apple-touch-icon.

Regressions: a moved/deleted/undecodable desktop hero vanished
silently (element hidden on error, no note), and the next
applySettings -- which runs on every save -- re-showed the black
box and cleared the note. The CEP panel background stuffed any
file type into an <img> and hid load failures with no explanation.
CEP stored customization was trusted verbatim: an unknown
theme/density blanked the selects, a string accent made
c.accent[0] its first character. The Pages site pointed
apple-touch-icon at an SVG, which iOS ignores for home-screen
icons (PNG required).
"""
import base64
import io
import json
import os
import re
import shutil
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as fh:
        return fh.read()


APP_JS = _read("desktop", "renderer", "app.js")
CEP_JS = _read("AE", "cep-extension", "client", "main.js")
CEP_HTML = _read("AE", "cep-extension", "client", "index.html")
DOCS_HTML = _read("docs", "index.html")


def test_desktop_hero_failure_named_and_not_reshown():
    assert "heroFailedFor" in APP_JS
    assert "could not be loaded or decoded" in APP_JS
    # A retry stays hidden until a load actually succeeds.
    assert "vid.hidden = retrying" in APP_JS
    assert "img.hidden = retrying" in APP_JS
    assert "vid.oncanplay" in APP_JS
    # The note survives an unrelated apply while still failing,
    # and a freeze failure explains itself too.
    assert "else if (note && retrying) heroFailNote(path)" in APP_JS
    assert "could not be frozen to a still" in APP_JS


@pytest.mark.skipif(not shutil.which("node"), reason="node not available")
def test_cep_sanitize_and_bg_kind():
    start = CEP_JS.index("function sanitizeCustomize")
    end = CEP_JS.index("function loadCustomize", start)
    bg_start = CEP_JS.index("function bgMediaKind")
    bg_end = CEP_JS.index("function saveCustomize", bg_start)
    script = CEP_JS[start:end] + CEP_JS[bg_start:bg_end] + """
console.log(JSON.stringify({
  good: sanitizeCustomize({theme: "neon", density: "compact",
    animations: false, bg: "/x/clip.mp4",
    accent: ["#FF4D8D", "#37E0FF"]}),
  bad: sanitizeCustomize({theme: "bogus", density: "huge",
    animations: "yes", bg: 42, accent: "#ff4d8d"}),
  badAccent: sanitizeCustomize({accent: ["red", "#37e0ff"]}),
  notObject: sanitizeCustomize("neon"),
  nul: sanitizeCustomize(null),
  bgVideo: bgMediaKind("/x/a.MKV"), bgImg: bgMediaKind("/x/a.avif"),
  bgBad: bgMediaKind("/x/a.txt"), bgAvi: bgMediaKind("/x/a.avi"),
  bgEmpty: bgMediaKind(""),
}));"""
    res = subprocess.run(["node", "-e", script], capture_output=True,
                         text=True, timeout=30)
    assert res.returncode == 0, res.stderr
    out = json.loads(res.stdout)
    assert out["good"] == {"theme": "neon", "density": "compact",
                           "animations": False, "bg": "/x/clip.mp4",
                           "accent": ["#ff4d8d", "#37e0ff"]}
    assert out["bad"] == {} and out["badAccent"] == {}
    assert out["notObject"] == {} and out["nul"] == {}
    assert out["bgVideo"] == "video" and out["bgImg"] == "image"
    # v0.308.0: .avi accepted (AE Lossless on Windows
    # writes AVI; preview must not reject the extension).
    assert out["bgBad"] == "" and out["bgAvi"] == "video"
    assert out["bgEmpty"] == ""


def test_cep_bg_failure_named():
    assert 'id="bgNote"' in CEP_HTML
    assert "Panel background not shown" in CEP_JS
    assert "could not be loaded or decoded" in CEP_JS
    # loadCustomize actually sanitises what it reads back.
    assert "sanitizeCustomize(" in CEP_JS[
        CEP_JS.index("function loadCustomize"):]


def test_pages_apple_touch_icon_is_real_png():
    assert 'rel="apple-touch-icon" href="favicon.svg"' not in DOCS_HTML
    m = re.search(
        r'rel="apple-touch-icon" sizes="180x180" '
        r'href="data:image/png;base64,([A-Za-z0-9+/=]+)"', DOCS_HTML)
    assert m, "apple-touch-icon data-URI PNG missing"
    raw = base64.b64decode(m.group(1))
    assert raw[:8] == b"\x89PNG\r\n\x1a\n"
    from PIL import Image
    img = Image.open(io.BytesIO(raw))
    assert img.size == (180, 180)
    assert img.mode == "RGB"  # opaque: iOS composites alpha on black
    # Pixels are exactly make_icons' small mark flattened on the
    # brand background, so the embedded copy cannot drift.
    sys.path.insert(0, os.path.join(ROOT, "desktop"))
    import make_icons
    mark = make_icons.draw_icon_small(180)
    expect = Image.new("RGB", (180, 180), (43, 16, 85))
    expect.paste(mark, mask=mark.split()[3])
    assert img.tobytes() == expect.tobytes()
