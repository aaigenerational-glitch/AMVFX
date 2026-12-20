import os
ROOT = os.path.join(os.path.dirname(__file__), "..")
def read(*p): return open(os.path.join(ROOT, *p)).read()
def test_mbl_layout_present():
    js = read("desktop", "renderer", "app.js")
    css = read("desktop", "renderer", "styles.css")
    for token in ("buildMblLayout", "mbl-grid", "mbl-looks",
                  "mbl-tools", "mbl-chain", "RELIGHT_STAGES",
                  "drawRelightScopes", "rel-scopes"):
        assert token in js or token in css, token
    for stage in ("Subject", "Light", "Matte", "Lens", "Camera", "Post"):
        assert stage in js
def test_all_relight_controls_still_exist():
    html = read("desktop", "renderer", "index.html")
    for cid in ("rel-az", "rel-gobo", "rel-rays", "rel-alpha-bypass",
                "rel-output-mode", "rel-also-exr", "rel-render"):
        assert f'id="{cid}"' in html, cid
