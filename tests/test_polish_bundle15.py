"""Overnight bundle 15 (v0.278.0): node-graph chain view,
gallery stills, scope layouts/clipping/skin-tone line.

DOM behaviour verified in a jsdom harness during the build
(real /api/effects payload); these pins keep the contract from
drifting. Gallery/clipping tests exercise the real engine and
library on disk, not string checks.
"""
import json
import os
import re
import shutil
import subprocess

import numpy as np
import pytest

ROOT = os.path.join(os.path.dirname(__file__), "..")
needs_node = pytest.mark.skipif(
    shutil.which("node") is None, reason="node not available")


def _read(*parts):
    with open(os.path.join(ROOT, *parts)) as fh:
        return fh.read()


HTML = _read("desktop", "renderer", "index.html")
JS = _read("desktop", "renderer", "app.js")
CSS = _read("desktop", "renderer", "styles.css")


def _node(script):
    r = subprocess.run(["node", "-e", script], capture_output=True,
                       text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def _fn(name):
    m = re.search(rf"function {name}\(.*?^\}}\n", JS, re.S | re.M)
    assert m, name
    return m.group(0)


# ---- Scopes: clipping engine ------------------------------------

def test_scopes_clipping_measured_per_channel():
    from amvfx import effects
    img = np.full((10, 10, 3), 0.5, np.float32)
    img[:5] = 0.0            # half crushed
    img[5:, :2] = 1.0        # 10% blown
    clip = effects.scopes(img)["clipping"]
    assert clip["shadow_pct"] == pytest.approx(50.0)
    assert clip["highlight_pct"] == pytest.approx(10.0)
    assert clip["sampled_pixels"] == 100
    assert all(c["shadow_pct"] == pytest.approx(50.0)
               for c in clip["per_channel"])
    # Merely dark/bright is not clipping (outer 1/255 step only).
    mid = np.full((4, 4, 3), 0.02, np.float32)
    mid[..., 0] = 0.98
    clip = effects.scopes(mid)["clipping"]
    assert clip["shadow_pct"] == 0.0
    assert clip["highlight_pct"] == 0.0
    # One channel blown counts any-channel, named per channel.
    red = np.full((4, 4, 3), 0.5, np.float32)
    red[..., 0] = 1.0
    clip = effects.scopes(red)["clipping"]
    assert clip["highlight_pct"] == pytest.approx(100.0)
    assert clip["per_channel"][0]["highlight_pct"] == 100.0
    assert clip["per_channel"][1]["highlight_pct"] == 0.0


@needs_node
def test_js_scope_helpers():
    script = (_fn("scopeVectorTarget") + _fn("scopePanels")
              + _fn("scopeSkinToneEnd") + _fn("clippingText")
              + """
const end = scopeSkinToneEnd(100, 75, 63);
console.log(JSON.stringify({
  single: scopePanels("single", "parade"),
  two: scopePanels("2up", "histogram"),
  four: scopePanels("4up", "histogram"),
  bogus: scopePanels("9up", ""),
  skinDx: end.x - 100, skinDy: end.y - 75,
  skinLen: Math.hypot(end.x - 100, end.y - 75),
  clipWarn: clippingText({shadow_pct: 2.34,
    highlight_pct: 0.04}),
  clipOk: clippingText({shadow_pct: 0, highlight_pct: 0}),
  clipNone: clippingText(null),
}));
""")
    out = _node(script)
    assert out["single"] == ["parade"]
    assert out["two"] == ["waveform", "vectorscope"]
    assert out["four"] == ["histogram", "waveform", "parade",
                           "vectorscope"]
    assert out["bogus"] == ["histogram"]
    # Skin line runs centre -> red-yellow quadrant (left/up in
    # this Cb/Cr plot) at full radius.
    assert out["skinDx"] < 0 and out["skinDy"] < 0
    assert out["skinLen"] == pytest.approx(63, abs=0.01)
    assert out["clipWarn"].startswith("⚠ Clipping: shadows 2.3%")
    assert "highlights 0.0%" in out["clipWarn"]
    assert out["clipOk"].startswith("Clipping: shadows 0.0%")
    assert out["clipNone"] == ""


def test_scope_layout_contract():
    for marker in ('id="cc-scope-layout"', 'value="2up"',
                   'value="4up"', 'id="cc-scope-skin"',
                   "Skin-tone line", 'id="cc-clipping"'):
        assert marker in HTML, marker
    for marker in ("scopePanels", "drawScopePanel",
                   "scopeSkinToneEnd", "clippingText",
                   "cc_scope_layout", "cc_scope_skin_tone",
                   "clip shadows"):
        assert marker in JS, marker
    assert ".cc-clipping-warn" in CSS
    assert "#cc-scopes.cc-scopes-4up" in CSS


# ---- Node graph ---------------------------------------------------

def test_node_graph_contract():
    for marker in ('id="cc-view-cards"', 'id="cc-view-nodes"',
                   "Node graph"):
        assert marker in HTML, marker
    for marker in ("ccRenderNodeGraph", "ccSetChainView",
                   "cc-chain-nodes", "cc-nodegraph",
                   "cc-node-bypass", "cc_chain_view",
                   "dimmed, not hidden",
                   '".cc-layer, .cc-node"'):
        assert marker in JS, marker
    for marker in (".cc-nodegraph", ".cc-node.selected",
                   ".cc-node-link", ".cc-view-toggle"):
        assert marker in CSS, marker
    # Drag reorder + tool drop ride the same handler as cards.
    assert JS.count("ccHandleDrop(e, idx)") >= 2


def test_view_prefs_validated_in_settings():
    from amvfx import settings
    out = settings.validate_settings({
        "cc_chain_view": "nodes", "cc_scope_layout": "4up",
        "cc_scope_skin_tone": True})
    assert out["cc_chain_view"] == "nodes"
    assert out["cc_scope_layout"] == "4up"
    assert out["cc_scope_skin_tone"] is True
    bad = settings.validate_settings({
        "cc_chain_view": "spaghetti", "cc_scope_layout": "9up",
        "cc_scope_skin_tone": "yes"})
    assert bad["cc_chain_view"] == "cards"
    assert bad["cc_scope_layout"] == "single"
    assert bad["cc_scope_skin_tone"] is False


# ---- Gallery stills ------------------------------------------------

@pytest.fixture()
def user_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("AMVFX_USER_DIR", str(tmp_path / "user"))
    return tmp_path


def _png(path, value=0.5):
    from amvfx import io_utils
    io_utils.save_png(str(path),
                      np.full((8, 12, 3), value, np.float32))
    return str(path)


def test_gallery_save_list_delete_roundtrip(user_dir):
    from amvfx import gallery
    src = _png(user_dir / "frame.png")
    still = gallery.save_still(src, source="cc",
                               job_dir="/jobs/a", frame=3,
                               layers=5)
    assert still["name"] == "Color Correction still 1"
    assert os.path.isfile(still["path"])
    assert still["path"] != src  # library owns its copy
    os.remove(src)               # preview overwritten/gone
    stills, warnings = gallery.list_stills()
    assert warnings == [] and len(stills) == 1
    assert stills[0]["frame"] == 3 and stills[0]["layers"] == 5
    rel = gallery.save_still(_png(user_dir / "rel.png"),
                             source="relight", name="Hero")
    stills, _ = gallery.list_stills()
    assert [s["name"] for s in stills] == [
        "Hero", "Color Correction still 1"]  # newest first
    assert gallery.delete_still(rel["id"]) is True
    assert not os.path.exists(rel["path"])
    assert gallery.delete_still(rel["id"]) is False
    with pytest.raises(ValueError, match="invalid"):
        gallery.delete_still("../etc/passwd")


def test_gallery_refuses_bad_sources_and_drops_corrupt(user_dir):
    from amvfx import gallery
    with pytest.raises(ValueError, match="no rendered frame"):
        gallery.save_still(str(user_dir / "nope.png"))
    txt = user_dir / "x.txt"
    txt.write_text("hi")
    with pytest.raises(ValueError, match="cannot grab"):
        gallery.save_still(str(txt))
    with pytest.raises(ValueError, match="cc, relight or reference"):
        gallery.save_still(_png(user_dir / "a.png"),
                           source="stage")
    good = gallery.save_still(_png(user_dir / "b.png"))
    # Corrupt the index: one junk entry + missing file entry.
    index = user_dir / "user" / "gallery.json"
    data = json.loads(index.read_text())
    data["stills"] += [{"id": "bad id!", "file": "x.png"},
                       {"id": "gone123", "name": "Gone",
                        "file": "still_gone.png"}]
    index.write_text(json.dumps(data))
    stills, warnings = gallery.list_stills()
    assert [s["id"] for s in stills] == [good["id"]]
    assert len(warnings) == 2
    index.write_text("{not json")
    stills, warnings = gallery.list_stills()
    assert stills == [] and "unreadable" in warnings[0]
    assert os.path.isfile(good["path"])  # pixels untouched


def test_gallery_api_grab_cc_and_relight(user_dir, tmp_path):
    from amvfx import desktop_api, io_utils
    job = tmp_path / "clip_amvfx"
    (job / "source").mkdir(parents=True)
    io_utils.save_png(str(job / "source" / "frame_0000.png"),
                      np.full((16, 24, 3), 0.4, np.float32))
    status, r = desktop_api.handle("POST", "/api/gallery/stills", {
        "action": "grab", "source": "cc", "job_dir": str(job),
        "frame": 0, "stack": [{"effect_id": "colour.exposure",
                               "params": {"exposure": 1.5}}]})
    assert status == 200, r
    assert r["still"]["layers"] == 1
    assert os.path.isfile(r["still"]["path"])
    # Grabbed pixels are the graded frame, not the source.
    graded = io_utils.load_image(r["still"]["path"])
    assert float(np.mean(graded)) > 0.45
    status, r = desktop_api.handle("GET", "/api/gallery/stills")
    assert status == 200 and len(r["stills"]) == 1
    status, r = desktop_api.handle("POST", "/api/gallery/stills",
                                   {"action": "grab",
                                    "source": "cc"})
    assert status == 400 and "job folder" in r["error"]
    status, r = desktop_api.handle("POST", "/api/gallery/stills",
                                   {"action": "explode"})
    assert status == 400 and "grab, list or delete" in r["error"]


def test_gallery_ui_contract():
    for marker in ('id="cc-grab-still"', 'id="rel-grab-still"',
                   'id="cc-gallery-list"', 'id="cc-still-wipe"',
                   'id="cc-still-overlay"', 'id="cc-still-clear"',
                   "Gallery stills", "Wipe"):
        assert marker in HTML, marker
    for marker in ("grabStill", "loadGalleryStills",
                   "renderGalleryStills", "setStillCompare",
                   "applyStillWipe", "deleteStill",
                   "/api/gallery/stills", "Wipe vs live",
                   '"cc-still-overlay"'):
        assert marker in JS, marker
    for marker in (".cc-gallery", ".cc-still-card",
                   ".cc-still-label", "#cc-still-overlay"):
        assert marker in CSS, marker
    # Forced-colors restates the new surfaces, final block.
    tail = CSS[CSS.rfind("@media (forced-colors: active)"):]
    for marker in (".cc-node", ".cc-still-card",
                   ".cc-still-label"):
        assert marker in tail, marker


def test_version_0_273_0_everywhere():
    assert _read("VERSION").strip() == "0.307.0"
    assert '__version__ = "0.307.0"' in _read("amvfx", "__init__.py")
    assert '"version": "0.307.0"' in _read("desktop",
                                           "package.json")
    assert "## v0.295.0" in _read("CHANGELOG.md")
    assert "(0, 307, 0)" in _read(
        "Blender Export", "amvfx_blender_export", "__init__.py")
