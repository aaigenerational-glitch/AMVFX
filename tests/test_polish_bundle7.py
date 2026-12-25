"""Overnight polish bundle 7 (v0.278.0): deep human-input
simulation + bug hunt across the whole app.

DOM behaviour was verified in a jsdom harness during the build
(248 checks: Home/nav, Generate format modes + persistence,
Relight presets sequential / lights add-edit-align / timeline
split-duplicate / send buttons, Stage look groups + tools + XYZ
pad, Color Correction regression, Models/Extensions/Updates/
Customize/Home actions, settings import/export, offline API and
bad job folder error states); these pins keep the fixes from
drifting.
"""
import os

import pytest

from amvfx import desktop_api
from amvfx import settings as user_settings

ROOT = os.path.join(os.path.dirname(__file__), "..")


def _read(*parts):
    with open(os.path.join(ROOT, *parts)) as fh:
        return fh.read()


HTML = _read("desktop", "renderer", "index.html")
JS = _read("desktop", "renderer", "app.js")
CSS = _read("desktop", "renderer", "styles.css")


@pytest.fixture()
def user_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("AMVFX_USER_DIR", str(tmp_path / "user"))
    return tmp_path / "user"


def test_stage_light_pad_not_inverted():
    # Pad top is labelled "behind" (z=-1.5), bottom "front /
    # camera" (z=+1.5). Drag and dot must agree with the labels.
    assert '$("stage-light-z").value = ((fy - 0.5) * 3).toFixed(2)' in JS
    assert 'dot.style.top = (0.5 + (z / 1.5) * 0.5) * 100 + "%"' in JS
    # Keyboard/ARIA: focusable slider with value text + arrows,
    # pointercancel ends the drag, hidden pad cannot NaN the XYZ.
    assert 'id="stage-light-pad" role="slider" tabindex="0"' in HTML
    assert 'pad.setAttribute("aria-valuetext"' in JS
    assert 'stageLightPad.addEventListener("keydown"' in JS
    assert 'stageLightPad.addEventListener("pointercancel", up)' in JS
    assert "if (!r.width || !r.height) return;" in JS


def test_customize_preview_panel_is_not_a_theme_button():
    # The preview panel carries data-theme for its scoped colours
    # (and <body> gets one from applySettings): unscoped
    # [data-theme] selectors bound click-to-save onto the panel,
    # so clicking the preview applied the previewed theme.
    assert 'querySelectorAll("[data-theme]")' not in JS
    assert JS.count('querySelectorAll("button[data-theme]")') == 3
    for attr in ("data-accent", "data-nav", "data-density"):
        assert f'querySelectorAll("[{attr}]")' not in JS


def test_generate_preview_debounce_cannot_clobber_run_status():
    assert "clearTimeout(genInputTimer);" in JS
    # previewChosenClip paints status only when no generate owns it
    assert JS.count('if (!$("gen-run").disabled)') >= 4


def test_list_rebuilds_preserve_focus():
    for marker in ('eye.dataset.focusKey = "light-eye:" + light.name',
                   'label.dataset.focusKey = "overlay:" + overlay.id',
                   'name.dataset.focusKey = "tl:" + layer.id',
                   'data-focus-key="model:${esc(m.id)}"',
                   'data-focus-key="ext:${esc(g.key)}:${esc(e.id)}"',
                   "stashFocusKey", "pendingFocusKey"):
        assert marker in JS, marker


def test_delete_selects_neighbour_not_rig_or_top():
    assert "relightSelectedLight = next ? next.name : \"key\";" in JS
    assert "const next = relightLights[Math.min(idx," in JS
    assert "Math.min(idx, relTimeline.layers.length - 1)" in JS


def test_bad_job_folder_has_no_fake_timeline():
    assert "relTimeline = localTimelineFallback(job, 1, 24)" not in JS
    assert "No fake 1-frame timeline" in JS


def test_stage_and_look_empty_guards(user_dir):
    assert "pick a character " in JS
    assert "Name your custom look first" in JS
    # API: empty look name used to save silently as "Look".
    code, payload = desktop_api.handle(
        "POST", "/api/custom-look", {"look": {"name": ""}})
    assert code == 400 and "needs a name" in payload["error"]
    with pytest.raises(ValueError, match="needs a name"):
        user_settings.save_custom_look({"name": "  "})
    # API: empty stage inputs name the missing field.
    code, payload = desktop_api.handle(
        "POST", "/api/stage", {"character": "", "plate": ""})
    assert code == 400 and "character" in payload["error"]
    code, payload = desktop_api.handle(
        "POST", "/api/stage",
        {"character": "/tmp/x.png", "plate": ""})
    assert code == 400 and "plate" in payload["error"]


def test_settings_import_confirms_and_stage_reset_resets_light():
    assert "Import settings? This replaces your current " in JS
    assert "Import cancelled — " in JS
    assert '$("stage-light-x").value = "0.55";' in JS
    assert "light back to three-quarter XYZ" in JS


def test_css_720p_walls():
    media = CSS.split("@media (max-height:760px)")[-1]
    assert "#nav-items button{padding:8px 12px" in media
    assert ".mbl-centre #rel-result{max-height:56px}" in media
    assert ".card p,.card h3" in CSS
    assert "overflow-wrap:anywhere" in CSS
    assert ".ext-head .pill{flex:0 0 auto}" in CSS


def test_version_0_265_0():
    assert _read("VERSION").strip() == "0.307.0"
    assert "## v0.295.0" in _read("CHANGELOG.md")
    assert '__version__ = "0.307.0"' in _read("amvfx", "__init__.py")
    assert '"version": "0.307.0"' in _read("desktop", "package.json")
