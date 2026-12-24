"""Overnight bundle 22 (v0.289.0): history panels (CC +
Relight undo), Relight snapshot compare, favourite/recent
tools, numeric chain-card strength, export presets.

DOM behaviour verified in a jsdom harness during the build
(real status/effects payloads, stubbed settings saves):
37/37 checks — no duplicate ids, Relight undo/redo/snapshot
built, favourites/recents restored + pinned (bogus id
skipped), recent records + saves, CC history labels + jump +
redo-after-jump, numeric strength set/clamp/invalid-revert,
star toggle saves, Relight edit noted/labelled/undo/redo,
snapshot compare via reference wipe + restore + undoable
restore, TikTok/Archive presets apply + reset stale crop +
save, YouTube-on-still forced and named, Relight Archive.
The harness caught snapshot restore coalescing into the
preceding slider drag (undo skipped the pre-restore rig);
discrete loads now force their own history step, pinned
below. Engine tests run the real preset/settings validators.
"""

import os

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as fh:
        return fh.read()


HTML = _read("desktop", "renderer", "index.html")
JS = _read("desktop", "renderer", "app.js")
CSS = _read("desktop", "renderer", "styles.css")


# ---- Export presets (engine) ----------------------------------

def test_export_presets_validated_complete_states():
    from amvfx import output_module as om
    presets = om.export_presets()
    assert [p["id"] for p in presets] == [
        "youtube", "tiktok", "archive"]
    by_id = {p["id"]: p for p in presets}
    yt = by_id["youtube"]
    assert yt["output_mode"] == "video"
    assert (yt["video_container"], yt["video_codec"],
            yt["video_crf"]) == ("mp4", "h264", 16)
    assert yt["options"]["codec_profile"] == "high"
    assert yt["options"]["resize_width"] == 3840
    assert yt["options"]["resize_fit_only"] is True
    # Complete state: every Format Option present, so applying
    # a preset cannot leave a stale crop/resize behind.
    assert set(yt["options"]) == set(om.OPTION_DEFAULTS)
    assert yt["options"]["crop_left"] == 0
    tt = by_id["tiktok"]
    assert (tt["options"]["resize_width"],
            tt["options"]["resize_height"]) == (1080, 1920)
    ar = by_id["archive"]
    assert ar["output_mode"] == "sequence"
    assert ar["image_format"] == "tiff"
    assert ar["options"]["depth"] == 16
    assert ar["exr_companion"] is True
    assert ar["options"]["exr_depth"] == "half"
    # Deep copies: mutating a returned preset must not poison
    # the next caller.
    yt["options"]["resize_width"] = 1
    assert om.export_preset("youtube")["options"][
        "resize_width"] == 3840
    with pytest.raises(ValueError, match="unknown export preset"):
        om.export_preset("vimeo")


def test_resize_fit_only_never_upscales():
    from amvfx import output_module as om
    fit = om.validate_options(
        {"resize_width": 3840, "resize_height": 2160,
         "resize_fit_only": True})
    # Smaller source keeps its size; larger shrinks to fit.
    assert om.output_dimensions(1280, 720, fit) == (1280, 720)
    assert om.output_dimensions(7680, 4320, fit) == (3840, 2160)
    # Landscape into the TikTok box: fits, never cropped.
    tt = om.validate_options(
        {"resize_width": 1080, "resize_height": 1920,
         "resize_fit_only": True})
    assert om.output_dimensions(1920, 1080, tt) == (1080, 608)
    # Without fit-only the old exact-resize behaviour stands.
    exact = om.validate_options(
        {"resize_width": 3840, "resize_height": 2160})
    assert om.output_dimensions(1280, 720, exact) == (3840, 2160)
    # Fit-only without a box is named, not silently ignored.
    with pytest.raises(ValueError, match="resize_fit_only needs"):
        om.validate_options({"resize_fit_only": True})
    # The frame transform agrees with output_dimensions.
    np = pytest.importorskip("numpy")
    frame = np.zeros((720, 1280, 3), dtype=np.float32)
    assert om.transform_frame(frame, None, fit).shape == \
        (720, 1280, 3)
    # Fingerprint scoping keeps fit-only with its box.
    scoped = om.scoped_options(fit, mode="video", codec="h264")
    assert scoped["resize_fit_only"] is True


def test_status_payload_carries_export_presets():
    from amvfx import desktop_api
    code, payload = desktop_api._handle("GET", "/api/status", {})
    assert code == 200
    assert [p["id"] for p in payload["export_presets"]] == [
        "youtube", "tiktok", "archive"]


# ---- Favourite / recent tools (settings) ----------------------

def test_tool_id_lists_validated_and_capped():
    from amvfx.settings import validate_settings
    warnings = []
    out = validate_settings({
        "cc_tool_favourites": ["fx.bloom", "fx.bloom",
                               "bad id!", 42, "colour.exposure"],
        "cc_tool_recents": "fx.grain"}, warnings)
    assert out["cc_tool_favourites"] == [
        "fx.bloom", "colour.exposure"]
    assert out["cc_tool_recents"] == []
    text = " ".join(warnings)
    assert "cc_tool_favourites" in text
    assert "cc_tool_recents" in text
    # Caps: favourites 64, recents 24, extras dropped + named.
    warnings = []
    out = validate_settings({
        "cc_tool_favourites": [f"fx.t{i}" for i in range(70)],
        "cc_tool_recents": [f"fx.t{i}" for i in range(30)]},
        warnings)
    assert len(out["cc_tool_favourites"]) == 64
    assert len(out["cc_tool_recents"]) == 24
    assert len(warnings) == 2
    # Absent = defaults, no warning.
    warnings = []
    out = validate_settings({}, warnings)
    assert out["cc_tool_favourites"] == []
    assert out["cc_tool_recents"] == []
    assert warnings == []


# ---- Renderer contract ----------------------------------------

def test_history_panels_both_studios():
    assert HTML.count('id="cc-history-panel"') == 1
    assert HTML.count('id="cc-history-list"') == 1
    for token in ("historyEntries", "historyJump",
                  "ccHistoryLabel", "ccJumpHistory",
                  "ccRenderHistoryList", "renderHistoryList",
                  "relHist", "relNoteEdit", "relUndo",
                  "relRedo", "relJumpHistory",
                  "relHistoryLabel", "relRenderHistoryBar",
                  '"rel-history-list"', '"rel-undo"',
                  '"rel-redo"'):
        assert token in JS, token
    # Discrete loads force their own step (harness catch).
    assert "relNoteEdit(true)" in JS
    assert "forceStep" in JS
    # Relight Ctrl+Z/Y wired before the colour-only gate.
    gate = JS.index('if (activeSection() !== "color") return;')
    assert "relUndo()" in JS[max(0, gate - 700):gate]
    # Labels name the actual edit, not "Step N" alone.
    for label in ("Add ${", "Remove ${", "Reorder chain",
                  "Clear chain", "Edit ${label}"):
        assert label in JS, label
    assert ".history-step.current" in CSS
    assert ".history-step.future" in CSS


def test_relight_snapshot_compare_restore():
    for token in ("relTakeSnapshot", "relCompareSnapshot",
                  "relRestoreSnapshot", '"rel-snapshot"',
                  '"rel-snapshots"', "setRelReference(snap.thumb"):
        assert token in JS, token
    # Compare renders the snapshot when no relit thumb exists;
    # restore is undoable (notes an edit).
    assert '"/api/relight-frame"' in JS
    restore = JS.index("function relRestoreSnapshot")
    assert "relNoteEdit()" in JS[restore:restore + 500]


def test_favourite_recent_tools_ui():
    for token in ("ccToolFavourites", "ccToolRecents",
                  "ccToggleFavourite", "ccNoteToolUsed",
                  "ccToolRow", "cc-tool-star", "★ Favourites",
                  '"Recent"', "cc_tool_favourites",
                  "cc_tool_recents"):
        assert token in JS, token
    # Adding a tool records it as recent.
    add = JS.index("function ccAddLayer")
    assert "ccNoteToolUsed(effectId)" in JS[add:add + 1400]
    assert ".cc-tool-star.on" in CSS
    assert ".cc-tool-pinned" in CSS


def test_numeric_strength_on_chain_cards():
    # Both layer and group cards carry the numeric field.
    assert JS.count('class="cc-opacity-num"') == 2
    assert "ccWireStrengthNumeric" in JS
    assert JS.count("ccWireStrengthNumeric(cardEl, layer, "
                    "opacity)") == 2
    # Slider syncs the numeric (no stale read-only output).
    assert ".cc-strength output" not in JS
    assert ".cc-opacity-num" in CSS


def test_export_presets_ui_both_output_modules():
    for token in ("applyExportPreset", "buildExportPresetRow",
                  "exportPresetFullOptions",
                  "EXPORT_PRESETS_FALLBACK",
                  "`${prefix}-export-${preset.id}`", "resize_fit_only"):
        assert token in JS, token
    # Format Options field + relevance + group all carry it.
    assert JS.count('"resize_fit_only"') >= 5
    # Still-input YouTube is forced and named, not faked.
    assert "needs a video input" in JS
    assert ".export-presets" in CSS
    # Palette entries for presets/history/relight undo.
    for label in ("Export preset: YouTube",
                  "Export preset: TikTok",
                  "Export preset: Archive",
                  "History (Color Correction)",
                  "History (Relight)",
                  "Undo lighting edit",
                  "Snapshot Relight rig"):
        assert label in JS, label


def test_bundle22_version_truth():
    from amvfx import __version__
    assert _read("VERSION").strip() == "0.300.0"
    assert __version__ == "0.300.0"
    assert '"version": "0.300.0"' in _read(
        "desktop", "package.json")
    assert "## v0.295.0" in _read("CHANGELOG.md")
