"""Anchor bundle v0.197.0: AE preset/frame-range/stale-output +
desktop hero/motion truth (the v0.191.0 audited-but-deferred list).

Regressions: the CEP relight preset dropdown was decorative --
render/preview always sent slider settings, thumbnail click claimed
"Preset applied" and changed nothing. Selected-clip frame ranges
were counted at the COMP frame rate, so a 24 fps clip trimmed in a
30 fps comp generated the wrong span; reversed layers silently
widened to the whole file. ScriptUI relight/preset-previews
imported the previous run's output as success when the engine
failed (callSystem has no exit code). Desktop: /file 404'd .bmp
heroes the picker offers, animated GIF/WebP heroes kept animating
under reduced motion (CSS cannot pause them), and explicit Full
motion still lost to the OS CSS media query.
"""
import os
import shutil
import subprocess

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as fh:
        return fh.read()


CEP_JS = _read("AE", "cep-extension", "client", "main.js")
CEP_HTML = _read("AE", "cep-extension", "client", "index.html")
CEP_HOST = _read("AE", "cep-extension", "host", "AMVFX_Host.jsx")
PANEL = _read("AE", "AMVFX_Panel.jsx")
APP_JS = _read("desktop", "renderer", "app.js")
CSS = _read("desktop", "renderer", "styles.css")
API = _read("amvfx", "desktop_api.py")


def _range_fn(src, end_marker):
    start = src.index("function layerFrameRange")
    return src[start:src.index(end_marker, start)]


@pytest.mark.skipif(not shutil.which("node"), reason="node not available")
@pytest.mark.parametrize("src,end", [
    (CEP_HOST, "function amvfxSelectedSourceJson"),
    (PANEL, "// Resolve the layer selected"),
])
def test_layer_frame_range_uses_source_fps(src, end):
    script = """
function FootageItem() {}
""" + _range_fn(src, end) + """
function footage(fps, dur) {
  var f = new FootageItem(); f.frameRate = fps; f.duration = dur;
  return f;
}
var comp = {frameRate: 30};
function layer(inP, outP, start, stretch) {
  return {inPoint: inP, outPoint: outP, startTime: start,
          stretch: stretch};
}
var out = {
  // 24 fps clip, 1s..3s in a 30 fps comp: source frames 24..72,
  // NOT the comp-rate 30..90 the old code produced.
  trim24: layerFrameRange(layer(1, 3, 0, 100), comp, footage(24, 10)),
  // Half-speed (stretch 200): 1s..3s comp = 0.5s..1.5s source.
  slow: layerFrameRange(layer(1, 3, 0, 200), comp, footage(24, 10)),
  // Clamped to the source duration (2s at 24fps = 48 frames).
  clamp: layerFrameRange(layer(0, 9, 0, 100), comp, footage(24, 2)),
  still: layerFrameRange(layer(0, 3, 0, 100), comp, footage(30, 0)),
  reversed: layerFrameRange(layer(3, 1, 0, 100), comp, footage(24, 10)),
  negStretch: layerFrameRange(layer(1, 3, 0, -100), comp,
                               footage(24, 10)),
  // Rendered precomp (not footage): comp rate is correct there.
  precomp: layerFrameRange(layer(1, 2, 0, 100), comp, {frameRate: 24}),
};
console.log(JSON.stringify(out));
"""
    res = subprocess.run(["node", "-e", script], capture_output=True,
                         text=True, timeout=30)
    assert res.returncode == 0, res.stderr
    import json
    out = json.loads(res.stdout)
    assert (out["trim24"]["start"], out["trim24"]["end"]) == (24, 72)
    assert (out["slow"]["start"], out["slow"]["end"]) == (12, 36)
    assert out["clamp"]["end"] == 48
    assert out["still"]["start"] == -1
    assert out["reversed"]["start"] == -1
    assert "time-reversed" in out["reversed"]["note"]
    assert "time-reversed" in out["negStretch"]["note"]
    assert (out["precomp"]["start"], out["precomp"]["end"]) == (30, 60)


def test_cep_preset_actually_applies():
    # Custom is the default; a chosen preset drives preview+render.
    assert '<option value="">Custom (sliders below)</option>' in CEP_HTML
    assert "preset: activePreset()" in CEP_JS
    assert '"--preset", preset' in CEP_JS
    # Never both: CLI --settings overrides --preset entirely.
    render = CEP_JS[CEP_JS.index('$("relRender")'):]
    assert "if (preset)" in render and "--settings" in render
    assert "will apply on render" not in CEP_JS
    # Manual edits clear the preset; thumbnail click applies.
    assert CEP_JS.count("markCustom()") >= 8
    assert '$("relPreset").value = name; applyPresetChoice();' in CEP_JS
    # Controls null reads the engine record, not stale sliders.
    assert 'jobDir + "/relight_settings.json"' in CEP_JS


def test_scriptui_no_stale_relight_or_previews():
    assert "freshPreviews" in PANEL and "priorPreviewStamp" in PANEL
    assert "freshRelight" in PANEL and "priorRelightStamp" in PANEL
    assert "old ones not imported" in PANEL
    assert "previous relit output not" in PANEL


@pytest.mark.skipif(not shutil.which("node"), reason="node not available")
def test_hero_helpers():
    start = APP_JS.index("function heroMediaKind")
    end = APP_JS.index("function hexToRgbTriplet")
    script = APP_JS[start:end] + """
console.log(JSON.stringify({
  bmp: heroMediaKind("/x/hero.bmp"), avif: heroMediaKind("/x/h.avif"),
  avi: heroMediaKind("/x/h.avi"), tif: heroMediaKind("/x/h.tif"),
  gifAnim: heroAnimatedImage("/x/h.GIF"),
  webpAnim: heroAnimatedImage("/x/h.webp"),
  pngAnim: heroAnimatedImage("/x/h.png"),
}));"""
    res = subprocess.run(["node", "-e", script], capture_output=True,
                         text=True, timeout=30)
    assert res.returncode == 0, res.stderr
    import json
    out = json.loads(res.stdout)
    assert out == {"bmp": "image", "avif": "image", "avi": "",
                   "tif": "", "gifAnim": True, "webpAnim": True,
                   "pngAnim": False}


def test_file_route_serves_bmp_avif_with_cors_for_freeze():
    assert '".bmp", ".avif"' in API
    assert '"Access-Control-Allow-Origin", "null"' in API
    # Freeze machinery + unsupported-hero note + full-motion class.
    assert "frozenFor" in APP_JS and "toDataURL" in APP_JS
    assert "Hero media not shown" in APP_JS
    assert 'classList.toggle("motion-full"' in APP_JS
    assert "body:not(.motion-full)" in CSS
    # CEP animated background hides under motion-off too.
    assert "bgAnimated" in CEP_JS
