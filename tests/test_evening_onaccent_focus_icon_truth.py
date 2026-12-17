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


def test_on_accent_pick_readable_on_every_theme():
    app = read("desktop", "renderer", "app.js")
    start = app.index("function _relLuminance")
    end = app.index("\nconst THEME_ACCENTS")
    pairs = list(THEMES.values()) + [("#000000", "#111111"),
                                     ("#ffffff", "#eeeeee"),
                                     ("not-a-color", "")]
    script = app[start:end] + "\nconsole.log(JSON.stringify(%s.map(" \
        "p => onAccentColor(p[0], p[1]))));" % json.dumps(pairs)
    out = subprocess.run(["node", "-e", script], capture_output=True,
                         text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    picks = json.loads(out.stdout)
    for (a, a2), fg in zip(pairs, picks):
        assert fg in ("#0b0b12", "#ffffff")
        for stop in (a, a2):
            if re.fullmatch(r"#[0-9a-f]{6}", stop):
                # Worst stop still clears WCAG AA for large/bold text
                # on every shipped theme (was 1.11:1 on mono).
                assert _contrast(fg, stop) >= 3.0, (a, a2, fg, stop)
    assert picks[-1] == "#ffffff"  # garbage input: safe default


def test_on_accent_wired_desktop_installer_css():
    app = read("desktop", "renderer", "app.js")
    assert 'setProperty("--on-accent"' in app
    assert 'setProperty("--on-accent2"' in app
    css = read("desktop", "renderer", "styles.css")
    assert "#nav-items button.active{color:var(--on-accent,#fff)" in css
    assert "color:var(--on-accent,#fff);font-weight:700" in css
    assert ".pill.on{background:var(--accent2);" \
           "color:var(--on-accent2,#04222a)" in css
    assert "color:#fff" not in css.split("button.primary")[1][:200]
    installer = read("desktop", "renderer", "installer.html")
    assert 'setProperty("--on-accent"' in installer
    assert "onAccent(s.accent" in installer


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


def test_apple_touch_icon_180_generated_and_linked(tmp_path,
                                                   monkeypatch):
    spec = importlib.util.spec_from_file_location(
        "make_icons_evening3",
        os.path.join(ROOT, "desktop", "make_icons.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "ASSETS", str(tmp_path / "assets"))
    monkeypatch.setattr(module, "RENDERER", str(tmp_path / "renderer"))
    paths = module.make_icons()
    from PIL import Image
    with Image.open(paths["apple-touch-icon.png"]) as img:
        assert img.size == (180, 180)
    assert module._icons_complete()
    os.remove(paths["apple-touch-icon.png"])
    assert not module._icons_complete()  # missing -> regenerate
    for page in (("desktop", "renderer", "index.html"),
                 ("desktop", "renderer", "installer.html")):
        html = read(*page)
        assert 'rel="apple-touch-icon" sizes="180x180" ' \
               'href="apple-touch-icon.png"' in html
        assert 'name="theme-color"' in html
    assert 'name="theme-color"' in read("docs", "index.html")
