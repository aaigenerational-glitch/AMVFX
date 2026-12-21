"""Effects & Colour UI + stage light controls (2026-12-20)."""
import os

ROOT = os.path.join(os.path.dirname(__file__), "..")


def _read(*parts):
    with open(os.path.join(ROOT, *parts)) as fh:
        return fh.read()


def test_effects_panel_in_three_sections():
    html = _read("desktop", "renderer", "index.html")
    for host in ("fx-generate", "fx-relight", "fx-stage"):
        assert f'id="{host}"' in html
    assert html.count("Effects &amp; Colour") == 3
    js = _read("desktop", "renderer", "app.js")
    for token in ("loadFxRegistry", "buildFxPanel", "drawScopes",
                  "waveform", "parade", "vectorscope",
                  "/api/effects/apply", "/api/effects/preset",
                  "fx-up", "fx-down", "fx-mix"):
        assert token in js


def test_stage_light_xyz_controls():
    html = _read("desktop", "renderer", "index.html")
    for eid in ("stage-light-pad", "stage-light-x",
                "stage-light-y", "stage-light-z",
                "stage-light-align", "stage-alpha-quality"):
        assert f'id="{eid}"' in html
    assert 'value="1024" selected' in html
    js = _read("desktop", "renderer", "app.js")
    assert "syncStageLightPad" in js
    assert "light_position" in js
    assert "alpha_quality" in js
    assert "behind character" in js.lower()
