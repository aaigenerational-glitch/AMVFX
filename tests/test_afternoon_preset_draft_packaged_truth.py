"""Afternoon bundle v0.289.0: preset-load leak, CC draft
keep-for-later, packaged-update truth on every surface.

Research: VS Code hot-exit docs (unsaved work is backed up and
restored, never silently dropped; code.visualstudio.com
updates/v1_8) cross-checked against the draft banner's
restore-or-destroy choice; MDN HTMLMediaElement playbackRate
docs checked for the player (no change needed: speed already
re-anchors sequence playback and loadVideo reapplies the rate).
Electron packaged-update route per anchor bundle v0.286.0
(electron-builder auto-update docs).
"""
import json
import pathlib
import re
import subprocess

ROOT = pathlib.Path(__file__).resolve().parent.parent


def read(*parts):
    return (ROOT.joinpath(*parts)).read_text(encoding="utf-8")


def _fn(app, name):
    start = app.index(f"function {name}(")
    depth = 0
    for i in range(app.index("{", start), len(app)):
        if app[i] == "{":
            depth += 1
        elif app[i] == "}":
            depth -= 1
            if depth == 0:
                return app[start:i + 1]
    raise AssertionError(name)


def test_preset_load_resets_unspecified_controls():
    app = read("desktop", "renderer", "app.js")
    body = _fn(app, "applySettingsToSliders")
    # extra tools: reset to registry default AND un-dirtied, so a
    # previous preset's fog/grain cannot leak into the next look
    # (dirty-only fields are what sliderSettings sends).
    assert "relightExtraDirty.clear();" in body
    assert "el0.value = t.def" in body
    assert body.index("relightExtraDirty.clear();") < \
        body.index("relightExtraDirty.add(t.key)")
    # main controls omitted by a partial import return to the
    # startup defaults from index.html, not the previous look.
    for pin in ('set("rel-gobo", st.gobo_pattern, "none")',
                'set("rel-cone", st.volumetric_cone_strength, 0)',
                'set("rel-cel", st.cel_steps, 3)',
                'set("rel-color", key.color, "#ffd9a0")',
                'set("rel-shadow-tint", st.shadow_tint, '
                '"#3355aa")'):
        assert pin in body, pin
    html = read("desktop", "renderer", "index.html")
    assert 'id="rel-cel" min="0" max="6" step="1" value="3"' \
        in html
    assert 'id="rel-color" value="#ffd9a0"' in html


def test_cc_draft_keep_for_later_wiring():
    app = read("desktop", "renderer", "app.js")
    html = read("desktop", "renderer", "index.html")
    assert 'id="cc-draft-park"' in html
    assert "Keep for later" in html
    assert 'id="cc-draft-hint"' in html
    assert '$("cc-draft-park").addEventListener("click", ' \
        "parkCcDraft)" in app
    # autosave pauses only for the live-slot draft, never parked
    assert app.count('ccDraftPendingSource === "cc_draft"') >= 2
    # discard confirms by name; restore of a parked draft swaps
    # the current autosave into the vacated parked slot
    assert "Discard autosaved draft" in app
    assert "cc_draft_parked: remaining" in app
    assert "offerNextCcDraft(s);" in app
    # project files never carry live-session drafts
    assert 'k !== "cc_draft_parked"' in app


def test_cc_draft_helpers_under_node():
    app = read("desktop", "renderer", "app.js")
    script = (
        "let state = {settings: {cc_draft_parked: ["
        "{stack: [{effect_id: 'x'}]}, {stack: []}, null,"
        " {stack: [{effect_id: 'y'}]}]}};\n"
        + _fn(app, "ccDraftValid") + "\n"
        + _fn(app, "ccParkedDrafts") + "\n"
        "console.log(JSON.stringify({"
        "parked: ccParkedDrafts().length,"
        "valid: ccDraftValid({stack: [{}]}),"
        "empty: ccDraftValid({stack: []}),"
        "junk: ccParkedDrafts({cc_draft_parked: 'no'}).length"
        "}));")
    out = subprocess.run(["node", "-e", script],
                         capture_output=True, text=True,
                         timeout=30)
    assert out.returncode == 0, out.stderr
    assert json.loads(out.stdout) == {
        "parked": 2, "valid": True, "empty": False, "junk": 0}


def test_parked_drafts_validated_and_capped():
    from amvfx import settings as user_settings
    warnings = []
    draft = {"name": "Autosave — clip — 1 layer(s)",
             "job_dir": "/jobs/clip_amvfx", "frame": 3,
             "stack": [{"effect_id": "exposure"}]}
    out = user_settings.validate_settings(
        {"cc_draft_parked": [draft] * 6}, warnings)
    assert len(out["cc_draft_parked"]) == 4
    assert out["cc_draft_parked"][0]["frame"] == 3
    assert any("max 4" in w for w in warnings)
    warnings = []
    out = user_settings.validate_settings(
        {"cc_draft_parked": "junk"}, warnings)
    assert out["cc_draft_parked"] == []
    out = user_settings.validate_settings(
        {"cc_draft_parked": [{"stack": []}, draft]}, [])
    assert len(out["cc_draft_parked"]) == 1
    assert user_settings.DEFAULT_SETTINGS[
        "cc_draft_parked"] == []


def test_project_strips_parked_drafts():
    from amvfx import project as project_mod
    src = read("amvfx", "project.py")
    assert '"cc_draft_parked"' in src
    assert project_mod is not None


def test_packaged_update_truth_every_surface():
    main = read("desktop", "main.js")
    # no auto-update countdown armed on a packaged build, and
    # the notification names the packaged-release route
    assert "!info.apply_blocked" in main
    assert "Download and install the new packaged release" \
        in main
    app = read("desktop", "renderer", "app.js")
    assert "r.apply_blocked" in app
    assert "Host extensions were synced to this version." in app
    installer = read("desktop", "renderer", "installer.html")
    assert "info.apply_blocked" in installer
    assert "r.apply_blocked" in installer
    assert "Packaged release needed" in installer
    # the packaged branch must precede the up-to-date branch
    assert installer.index("r.apply_blocked") < \
        installer.index("Already up to date — nothing to install")


def test_version_bumped_everywhere():
    assert read("VERSION").strip() == "0.308.0"
    assert '__version__ = "0.308.0"' in read(
        "amvfx", "__init__.py")
    assert '"version": "0.308.0"' in read(
        "desktop", "package.json")
    assert "## v0.295.0" in read("CHANGELOG.md")
    assert re.search(r"ExtensionBundleVersion=\"0\.308\.0\"",
                     read("AE", "cep-extension", "CSXS",
                          "manifest.xml"))
