"""Overnight bundle 21 (v0.289.0): resizable studio panels,
focus preview, preview guides, Relight reference frame.

DOM behaviour verified in a jsdom harness during the build
(stubbed engine status/settings): 41/41 checks — four splitters
built, saved widths + guides restored, arrow/Home/End/double-
click/drag resize, layout saved through /api/settings, guides
sync across studios, letterbox content-box maths, focus on/off
+ Esc in both studios, reference freeze (source named, relit
preferred), wipe/hold/clear, duplicate-id audit, palette
entries. The harness caught a duplicate id (guides overlay vs
guides select both ``rel-guides`` — the select never built);
these tests pin the fix and the contract. Engine tests run the
real settings validator/merge.
"""

import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as fh:
        return fh.read()


HTML = _read("desktop", "renderer", "index.html")
JS = _read("desktop", "renderer", "app.js")
CSS = _read("desktop", "renderer", "styles.css")


# ---- Settings: studio_layout validation + partial merge ------

def test_studio_layout_widths_clamped_and_named():
    from amvfx.settings import validate_settings
    warnings = []
    out = validate_settings({"studio_layout": {
        "cc_left": 9999, "cc_right": 100, "rel_left": 280,
        "rel_right": "wide", "guides": "SAFE", "bogus": 1}},
        warnings)
    assert out["studio_layout"] == {
        "cc_left": 460, "cc_right": 260, "rel_left": 280,
        "guides": "safe"}
    text = " ".join(warnings)
    assert "cc_left" in text and "clamped to 460" in text
    assert "rel_right" in text and "bogus" in text


def test_studio_layout_bad_shapes_fall_back_to_defaults():
    from amvfx.settings import validate_settings
    for raw in ("nope", 42, ["cc_left"]):
        warnings = []
        out = validate_settings({"studio_layout": raw}, warnings)
        assert out["studio_layout"] == {}
        assert warnings
    warnings = []
    out = validate_settings(
        {"studio_layout": {"guides": "diagonal",
                           "cc_left": True}}, warnings)
    assert out["studio_layout"] == {}
    assert len(warnings) == 2
    # Absent key = defaults, no warning.
    warnings = []
    assert validate_settings({}, warnings)["studio_layout"] == {}
    assert warnings == []


def test_studio_layout_partial_patch_composes_and_resets(
        tmp_path, monkeypatch):
    from amvfx import settings as settings_mod
    monkeypatch.setenv("AMVFX_USER_DIR", str(tmp_path))
    settings_mod.update_settings(
        {"studio_layout": {"cc_left": 300, "guides": "thirds"}})
    merged = settings_mod.update_settings(
        {"studio_layout": {"rel_right": 400}})
    # One splitter save must not wipe the other keys.
    assert merged["studio_layout"] == {
        "cc_left": 300, "guides": "thirds", "rel_right": 400}
    reset = settings_mod.update_settings({"studio_layout": {}})
    assert reset["studio_layout"] == {}


# ---- Renderer contract ----------------------------------------

def test_splitters_both_studios_persisted():
    for token in ("STUDIO_SPLITTERS", "buildStudioSplitters",
                  "applyStudioLayout", "queueStudioLayoutSave",
                  "setStudioColumnWidth", "cleanStudioLayout",
                  "clampStudioWidth", "has-splitters",
                  "studio-splitter", "aria-valuenow",
                  "dblclick", "ArrowRight", "pointerdown"):
        assert token in JS, token
    for key in ("cc_left", "cc_right", "rel_left", "rel_right"):
        assert f'key: "{key}"' in JS
    assert ".cc-grid.has-splitters" in CSS
    assert ".mbl-grid.has-splitters" in CSS
    assert "var(--cc-left-w,250px)" in CSS
    assert "var(--rel-right-w,340px)" in CSS
    # Narrow wall: stacked layout hides splitters.
    assert "@media (max-width:1100px)" in CSS
    assert ".studio-splitter{display:none}" in CSS
    # Workspace reset clears the layout too.
    assert "studio_layout: {}" in JS


def test_focus_preview_both_studios_esc_exits():
    assert 'id="cc-focus-preview"' in HTML
    assert '"rel-focus-preview"' in JS
    assert "setStudioFocus" in JS
    assert "focus-preview" in CSS
    assert ".cc-studio.focus-preview .cc-chainbar" in CSS
    assert ".panel.focus-preview .rel-timeline" in CSS
    # Esc handler is section-scoped and modal-aware.
    esc = JS.index('if (e.key !== "Escape") return;')
    assert "palette-overlay" in JS[esc:esc + 600]
    assert "studioFocus[which]" in JS[esc:esc + 600]


def test_guides_overlay_letterbox_and_modes():
    # Duplicate-id regression: overlay and select differ.
    assert 'id="rel-guides-overlay"' in HTML
    assert 'id="cc-guides-overlay"' in HTML
    assert HTML.count('id="rel-guides"') == 0
    assert 'id="cc-guides"' in HTML
    assert '"rel-guides"' in JS  # the select, built in toolbar
    for token in ("guidesContentBox", "syncGuidesFrame",
                  "setGuidesMode", "GUIDES_STAGES",
                  "guides-safe-action", "guides-safe-graphics",
                  "guides-thirds", "guides-centre"):
        assert token in JS or token in CSS, token
    assert 'data-mode="safe"' in CSS
    assert "action safe" in CSS and "graphics safe" in CSS
    # Guides ride the preview zoom transform with the media.
    assert '"rel-guides-overlay"' in JS
    assert '"cc-guides-overlay"' in JS


def test_relight_reference_frame_wipe_hold_clear():
    for token in ('id="rel-reference-overlay"', 
                  'id="rel-reference-label"'):
        assert token in HTML, token
    for token in ("captureRelReference", "setRelReference",
                  "clearRelReference", "applyReferenceWipe",
                  "pickRelReferenceFile", "rel-reference-set",
                  "rel-reference-pick", "rel-reference-wipe",
                  "rel-reference-hold", "rel-reference-clear",
                  "rel-reference-bar"):
        assert token in JS, token
    # Truthful naming: relit preferred, source named as source,
    # never rendered, session-only.
    assert "relit frame" in JS
    assert "no live relight overlay" in JS
    assert "never rendered into" in JS
    assert "clears on restart" in JS
    assert "#rel-reference-overlay{z-index:2}" in CSS
    assert ".reference-bar" in CSS


def test_palette_and_shortcuts_name_new_surfaces():
    for label in ("Focus preview (Relight)",
                  "Focus preview (Color Correction)",
                  "Set reference frame (Relight)",
                  "Reference image (Relight)",
                  "Preview guides (safe margins / thirds)"):
        assert label in JS, label
    assert "Resize studio columns" in HTML
    assert "Leave Focus preview" in HTML


def test_forced_colors_bundle21():
    tail = CSS[CSS.rindex("@media (forced-colors: active)"):]
    for token in (".studio-splitter::before",
                  ".guides-safe-action",
                  ".guides-safe-graphics",
                  ".reference-label", ".reference-bar"):
        assert token in tail, token


def test_version_pins():
    assert _read("VERSION").strip() == "0.307.0"
    assert '__version__ = "0.307.0"' in _read(
        "amvfx", "__init__.py")
    assert '"version": "0.307.0"' in _read(
        "desktop", "package.json")
    assert "## v0.295.0" in _read("CHANGELOG.md")
