"""Desktop hero picker truth (v0.198.0 afternoon small fix).

The hero accepts AVIF (heroMediaKind, /file, the unsupported-type
note all say so) but the shared Browse... filter never offered it,
while offering avi/tif the hero cannot display. Generate/preview
have the opposite set (avi/tif yes, avif no), so the picker now
takes a kind and each filter matches its surface exactly.
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAIN = open(os.path.join(ROOT, "desktop/main.js")).read()
PRELOAD = open(os.path.join(ROOT, "desktop/preload.js")).read()
JS = open(os.path.join(ROOT, "desktop/renderer/app.js")).read()


def _filter_exts(name):
    m = re.search(r'\{ name: "' + re.escape(name) +
                  r'",\s*extensions: \[([^\]]+)\]', MAIN)
    assert m, f"picker filter {name!r} not found"
    return set(re.findall(r'"([a-z0-9]+)"', m.group(1)))


def _hero_kind_exts():
    body = re.search(r"function heroMediaKind\(path\) \{(.*?)\n\}",
                     JS, re.S).group(1)
    exts = set()
    for lst in re.findall(r"\[([^\]]+)\]\s*\.includes\(ext\)", body):
        exts |= set(re.findall(r'"([a-z0-9]+)"', lst))
    return exts


def test_hero_picker_matches_hero_media_kind():
    assert _filter_exts("Hero clips & images") == _hero_kind_exts()


def test_generate_picker_unchanged_no_avif():
    exts = _filter_exts("Clips & images")
    assert "avif" not in exts  # Generate/preview reject AVIF
    assert {"avi", "tif", "tiff", "bmp", "m4v"} <= exts


def test_hero_browse_asks_for_hero_kind():
    assert 'pickFile: (kind) => ipcRenderer.invoke("pick-file", kind)' \
        in PRELOAD
    assert 'window.amvfx.pickFile("hero")' in JS
    # Generate/Stage keep the default (no-kind) filter
    assert JS.count("window.amvfx.pickFile()") == 2
