"""Evening bundle: on-accent contrast, CEP focus, Resolve version,
apple-touch icon.

Primary buttons / active nav hardcoded white text on the accent
gradient: mono theme accent #f4f1ff gave 1.11:1 (invisible label),
neon 1.54:1, sakura/forest/sunset under 2.7:1. The label colour is
now picked by WCAG luminance against the worse gradient stop, in
desktop + installer. CEP keyboard focus was visible only on accent
swatches. The Resolve script (copied into Resolve's Scripts folder)
carried no version stamp. apple-touch-icon pointed at the 64px
favicon instead of a 180px icon.
"""
import importlib.util
import json
import os
import re
import subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


def _lum(hexcolor):
    n = int(hexcolor[1:], 16)
    ch = []
    for v in ((n >> 16) & 255, (n >> 8) & 255, n & 255):
        c = v / 255
        ch.append(c / 12.92 if c <= 0.03928
                  else ((c + 0.055) / 1.055) ** 2.4)
    return 0.2126 * ch[0] + 0.7152 * ch[1] + 0.0722 * ch[2]


def _contrast(a, b):
    la, lb = _lum(a), _lum(b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


THEMES = {
    "midnight": ("#ff2e63", "#08d9d6"), "sakura": ("#ff7eb6", "#ffd166"),
    "neon": ("#00e5ff", "#ff2e63"), "mono": ("#f4f1ff", "#8a8a8a"),
    "sunset": ("#ff7b00", "#ff2e63"), "forest": ("#2ee66b", "#08d9d6"),
}


def test_cep_focus_visible_beyond_swatches():
    css = read("AE", "cep-extension", "client", "styles.css")
    for sel in ("button:focus-visible", "input:focus-visible",
                "select:focus-visible", ".chip:focus-visible"):
        assert sel in css, sel


def test_resolve_script_version_matches_repo():
    src = read("DaVinci", "AMVFX_Resolve.py")
    m = re.search(r'__version__ = "([^"]+)"', src)
    assert m and m.group(1) == read("VERSION").strip()
    assert "AMVFX Resolve v{__version__}" in src


