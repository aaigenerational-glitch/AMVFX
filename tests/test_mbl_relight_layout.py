"""Relight layout contract. v0.253.0 deliberately re-tagged the
old bottom tool chain (Subject/Light/Matte/Lens/Camera/Post +
All tools) into tabbed Tools at the top of the tools column:
Lights/Colour/Effects/Matte/Lens/Post/Export, default Lights."""
import os
ROOT = os.path.join(os.path.dirname(__file__), "..")
def read(*p): return open(os.path.join(ROOT, *p)).read()
def test_mbl_layout_present():
    js = read("desktop", "renderer", "app.js")
    css = read("desktop", "renderer", "styles.css")
    for token in ("buildMblLayout", "mbl-grid", "mbl-looks",
                  "mbl-tools", "rel-tool-tabs", "RELIGHT_STAGES",
                  "drawRelightScopes", "rel-scopes"):
        assert token in js or token in css, token
    for stage in ("Lights", "Colour", "Effects", "Matte",
                  "Lens", "Post", "Export"):
        assert stage in js
    # The bottom chain is gone; tabs default to Lights.
    assert "mbl-chain" not in js and "mbl-chain" not in css
    assert 'let currentRelightStage = "lights"' in js
    assert 'selectRelightStage("lights")' in js
def test_all_relight_controls_still_exist():
    html = read("desktop", "renderer", "index.html")
    for cid in ("rel-az", "rel-gobo", "rel-rays", "rel-alpha-bypass",
                "rel-output-mode", "rel-also-exr", "rel-render"):
        assert f'id="{cid}"' in html, cid
