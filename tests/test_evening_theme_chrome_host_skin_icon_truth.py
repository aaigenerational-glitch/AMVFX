"""Evening bundle v0.295.0: theme-following window chrome,
CEP match-host panel colour, icon titles + color-scheme.

- <meta theme-color> and the Electron window background were
  hardcoded midnight: every other theme kept a midnight chrome
  tint and a midnight first-paint flash. Neither desktop nor CEP
  declared color-scheme, so native scrollbars/controls rendered
  light around dark themes (the Pages site already declared it).
- The AE panel ignored After Effects' own brightness entirely:
  a light AE got a near-black panel with no opt-in to match.
  New Customize toggle follows appSkinInfo live via CEP's
  ThemeColorChanged event; off (default) keeps AMVFX themes.
- Icon SVGs had no accessible name standalone.
"""
import os
import re
import subprocess

ROOT = os.path.join(os.path.dirname(__file__), "..")


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


APP = read("desktop", "renderer", "app.js")
MAIN = read("desktop", "main.js")
CSS = read("desktop", "renderer", "styles.css")
CEP = read("AE", "cep-extension", "client", "main.js")
CEP_CSS = read("AE", "cep-extension", "client", "styles.css")


def _css_theme_bgs():
    bgs = {"midnight": re.search(r":root\{[^}]*--bg:(#[0-9a-f]{6})",
                                 CSS).group(1)}
    for theme, bg in re.findall(
            r'body\[data-theme="(\w+)"\][^{]*\{--bg:(#[0-9a-f]{6})',
            CSS):
        bgs[theme] = bg
    return bgs


def _js_theme_bgs(src):
    block = src.split("const THEME_BG = {")[1].split("};")[0]
    return dict(re.findall(r'(\w+):\s*"(#[0-9a-f]{6})"', block))


def test_theme_bg_maps_match_css():
    css = _css_theme_bgs()
    assert len(css) == 6
    assert _js_theme_bgs(APP) == css
    assert _js_theme_bgs(MAIN) == css


def test_chrome_follows_theme():
    # Renderer re-tints the UA chrome on every settings apply.
    assert "themeMeta.setAttribute(\"content\", themeBgColor(s.theme))" \
        in APP
    # Electron first paint reads the saved theme, both windows.
    assert MAIN.count("backgroundColor: savedThemeBg()") == 2
    assert '".amvfx", "settings.json"' in MAIN
    assert 'backgroundColor: "#0b0b14"' not in MAIN


def test_color_scheme_dark_declared():
    assert "color-scheme:dark" in CSS
    assert "color-scheme:dark" in CEP_CSS
    for page in ("index.html", "installer.html"):
        html = read("desktop", "renderer", page)
        assert '<meta name="color-scheme" content="dark">' in html


def _node(script):
    r = subprocess.run(["node", "-e", script],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def test_host_skin_colors_pure():
    fn = CEP.split("function hostSkinColors(skin) {")[1]
    fn = "function hostSkinColors(skin) {" + \
        fn.split("\nfunction hostSkin()")[0]
    out = _node(fn + """
const dark = hostSkinColors({panelBackgroundColorSRGB:
  {color: {red: 35, green: 35, blue: 35}}});
const light = hostSkinColors({panelBackgroundColor:
  {color: {red: 210, green: 210, blue: 210}}});
console.log(JSON.stringify({
  darkBg: dark["--bg"], darkInk: dark["--ink"],
  panelLighter: dark["--panel"] > dark["--bg"],
  lightBg: light["--bg"], lightInk: light["--ink"],
  panelDarker: light["--panel"] < light["--bg"],
  srgbPreferred: hostSkinColors({
    panelBackgroundColorSRGB: {color: {red: 1, green: 2, blue: 3}},
    panelBackgroundColor: {color: {red: 9, green: 9, blue: 9}},
  })["--bg"],
  junk: hostSkinColors({panelBackgroundColorSRGB:
    {color: {red: "x", green: 0, blue: 0}}}),
  none: hostSkinColors(null),
  clamped: hostSkinColors({panelBackgroundColor:
    {color: {red: 999, green: -5, blue: 0}}})["--bg"],
}));""")
    import json
    got = json.loads(out)
    assert got == {
        "darkBg": "#232323", "darkInk": "#f2f2fa",
        "panelLighter": True,
        "lightBg": "#d2d2d2", "lightInk": "#17171f",
        "panelDarker": True,
        "srgbPreferred": "#010203",
        "junk": None, "none": None, "clamped": "#ff0000",
    }


def test_match_host_wiring():
    html = read("AE", "cep-extension", "client", "index.html")
    assert 'id="matchHost"' in html
    assert "Match After Effects panel colour" in html
    # Persisted + sanitised like every other customize key.
    assert "out.matchHost = c.matchHost" in CEP
    assert 'saveCustomize({matchHost: $("matchHost").checked})' in CEP
    assert '$("matchHost").checked = c.matchHost !== false' in CEP
    # Live AE brightness changes re-apply (Adobe CEP event), and
    # turning it off removes the inline vars (theme returns).
    assert "CSInterface.THEME_COLOR_CHANGED_EVENT" in CEP
    assert "document.body.style.removeProperty(name)" in CEP
    assert "applyHostSkin(c);" in CEP


def test_icon_svgs_named():
    for parts in (("desktop", "assets", "icon.svg"),
                  ("desktop", "assets", "icon-small.svg"),
                  ("docs", "favicon.svg")):
        svg = read(*parts)
        assert '<title id="amvfx-title">AMVFX</title>' in svg
        assert 'role="img"' in svg
    # Small mark and Pages favicon stay byte-identical.
    assert read("desktop", "assets", "icon-small.svg") == \
        read("docs", "favicon.svg")


def test_version_bumped_everywhere():
    assert read("VERSION").strip() == "0.307.0"
    assert '__version__ = "0.307.0"' in read("amvfx", "__init__.py")
    assert '"version": "0.307.0"' in read(
        "desktop", "package.json")
    assert "## v0.295.0" in read("CHANGELOG.md")
