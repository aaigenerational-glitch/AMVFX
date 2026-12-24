"""Anchor v249 desktop fixes: payloads, extra tools, MBL chain,
Format Options persistence, stage ranges, API validation."""
import json
import os
import re

import pytest

from amvfx import desktop_api, settings as user_settings

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HTML = open(os.path.join(ROOT, "desktop/renderer/index.html")).read()
JS = open(os.path.join(ROOT, "desktop/renderer/app.js")).read()
CSS = open(os.path.join(ROOT, "desktop/renderer/styles.css")).read()


@pytest.fixture()
def user_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("AMVFX_USER_DIR", str(tmp_path / "user"))
    return tmp_path / "user"


def test_generate_and_preflight_payloads_carry_output_options():
    # Both the Generate job payload and the preflight probe (which
    # must describe the same request) include Format Options.
    assert JS.count('output_options: collectOutputOptions("gen")') >= 2
    assert 'runJob("generate"' in JS
    assert '"/api/preflight"' in JS


def test_extra_tools_populate_existing_host_dirty_tracked():
    assert 'const host = $("rel-extra-tools");' in JS
    assert "host.children.length" in JS
    assert 'document.querySelector(".mbl-tools")' not in JS
    # Dirty tracking: untouched defaults are not sent, so the
    # back_intensity 0.8 default cannot enable the back light.
    assert "relightExtraDirty" in JS
    assert "if (!relightExtraDirty.has(t.key)) continue;" in JS
    assert "settings.back.enabled = relightBackEnabled;" in JS
    assert "relightBackEnabled = false" in JS
    # Applying a preset sets extra controls + marks them dirty.
    assert "relightExtraDirty.add(t.key);" in JS
    assert "lights.back.enabled === true" in JS


def test_custom_preset_settings_in_status_and_applied(user_dir):
    user_settings.save_custom_preset(
        "Mine", {"cel_steps": 4, "gobo_image": "/tmp/g.png",
                 "alpha_bypass": True,
                 "back": {"enabled": True, "intensity": 1.2}})
    payload = desktop_api.status_payload()
    assert payload["custom_presets"] == ["Mine"]
    assert payload["custom_preset_settings"]["Mine"]["cel_steps"] == 4
    # Renderer applies custom settings incl. gobo image,
    # alpha-bypass, animation, and syncs every readout.
    assert "state.custom_preset_settings" in JS
    assert 'set("rel-gobo-image", st.gobo_image || "", "");' in JS
    assert '$("rel-alpha-bypass").checked' in JS
    assert '$("rel-anim").checked' in JS
    assert "RELIGHT_SLIDERS.forEach((id) => syncSliderValue(id));" in JS


def test_mbl_chain_filtering_and_aria():
    # v0.253.0: the chain became real tabs -- tablist/tab/tabpanel
    # with arrow-key handling (the half-built pattern this test
    # used to forbid now exists in full).
    assert "[hidden]{display:none!important}" in CSS
    assert 'setAttribute("role", "tablist")' in JS
    assert 'setAttribute("role", "tab")' in JS
    assert 'setAttribute("role", "tabpanel")' in JS
    assert '"ArrowLeft", "ArrowRight", "Home", "End"' in JS
    assert 'setAttribute("aria-selected"' in JS
    assert "data-rel-stage" in JS
    assert "closest(\"label\")" in JS
    # Job label stays out of Tools; Live/Render in the centre
    # toolbar, Save preset in Export; Format Options in Export.
    assert 'getAttribute("for") === "rel-job"' in JS
    for keep in ("rel-live", "rel-render", "rel-save-custom"):
        assert f'"{keep}"' in JS.split("RELIGHT_ALWAYS")[1][:200]
    assert '"rel-format-details"' in JS
    assert 'id="rel-format-details"' in HTML
    assert 'id="rel-scopes" width="480" height="90" role="img"' in HTML


def test_gobo_rays_shadow_tint_live_and_readouts():
    for sid in ("rel-gobo", "rel-gobo-strength", "rel-gobo-angle",
                "rel-gobo-scale", "rel-gobo-softness",
                "rel-gobo-image", "rel-rays", "rel-rays-falloff",
                "rel-shadow-tint", "rel-shadow-tint-strength"):
        assert f'"{sid}"' in JS, sid
    sliders = JS.split("const RELIGHT_SLIDERS")[1].split("];")[0]
    for sid in ("rel-gobo-strength", "rel-gobo-angle", "rel-rays",
                "rel-shadow-tint-strength"):
        assert sid in sliders


def test_still_format_forcing_paths_and_exr_hint():
    # Browse, drag-drop and settings restore all re-force.
    assert JS.count("enforceFormatForInput();") >= 4
    assert "dropped still forces sequence/EXR" in JS
    # EXR is allowed for stills (backend resolve); hint agrees.
    assert "OpenEXR Sequence selected" in JS
    assert "forced to PNG" not in JS


def test_format_options_persistence_and_collect_rules():
    assert "restoreFormatOptions" in JS
    assert 'force("output_options")' in JS
    assert 'force("also_exr")' in JS
    assert "saveFormatOptions" in JS
    assert 'addEventListener("change", () => saveFormatOptions(prefix))' \
        in JS
    # Generated number inputs carry bounds; cleared -> default;
    # relevance filtering per selected format.
    assert 'min="${range[0]}" max="${range[1]}" step="${range[2]}"' in JS
    assert 'if (raw === "") { out[key] = def; continue; }' in JS
    assert "FORMAT_OPTION_RELEVANCE" in JS
    assert "if (!all && !relevant.has(key)) continue;" in JS
    assert "Format Options: ${label} must be" in JS


def test_settings_output_options_and_also_exr(user_dir):
    assert user_settings.DEFAULT_SETTINGS["output_options"] == \
        {"gen": {}, "rel": {}}
    assert user_settings.DEFAULT_SETTINGS["also_exr"] is False
    saved = user_settings.update_settings({
        "output_options": {"gen": {"jpeg_quality": 80,
                                   "bogus": 1,
                                   "png_compression": 99}},
        "also_exr": True})
    assert saved["output_options"]["gen"] == {"jpeg_quality": 80}
    assert saved["also_exr"] is True
    # Patching one side keeps the other.
    saved = user_settings.update_settings(
        {"output_options": {"rel": {"exr_depth": "float"}}})
    assert saved["output_options"]["gen"] == {"jpeg_quality": 80}
    assert saved["output_options"]["rel"] == {"exr_depth": "float"}
    # Non-bool also_exr and junk sides repair to defaults.
    warnings = []
    cleaned = user_settings.validate_settings(
        {"also_exr": "false",
         "output_options": {"gen": "junk", "rel": {"depth": 16}}},
        warnings)
    assert cleaned["also_exr"] is False
    assert cleaned["output_options"] == {"gen": {}, "rel": {"depth": 16}}
    assert warnings
    # Defaults are not shared/mutated between loads.
    a = user_settings.load_settings()
    a["output_options"]["gen"]["jpeg_quality"] = 1
    assert user_settings.DEFAULT_SETTINGS["output_options"] == \
        {"gen": {}, "rel": {}}


def test_stage_tools_backend_ranges_readouts_reset():
    m = re.search(r"const STAGE_TOOLS = (\[.*?\]);", JS)
    tools = {t["key"]: t for t in json.loads(m.group(1))}
    assert len(tools) == 45

    def rng(key):
        t = tools[key]
        return t["min"], t["max"], t["step"]

    assert rng("opacity") == (0, 1, 0.01)
    assert rng("scale_x") == (0.1, 4, 0.01)
    assert rng("scale_y") == (0.1, 4, 0.01)
    assert rng("rotation_deg")[:2] == (-180, 180)
    assert rng("flip_horizontal") == (0, 1, 1)
    for key in ("feather", "erode_alpha", "dilate_alpha",
                "outline_width", "contact_radius", "reflection_blur",
                "reflection_offset", "depth_blur", "rim_width",
                "backdrop_blur", "shadow_blur_extra"):
        assert rng(key) == (0, 64, 1), key
    assert rng("shadow_offset_x") == (-128, 128, 1)
    assert rng("shadow_offset_y") == (-128, 128, 1)
    for key in ("outline_strength", "glow_strength",
                "shadow_color_mix", "reflection_opacity",
                "color_match", "fog_strength", "rim_color_mix",
                "light_wrap", "ambient_occlusion", "ground_darkening",
                "backdrop_dim", "blend_screen", "blend_multiply",
                "blend_overlay", "character_blur", "grain_match",
                "vignette"):
        assert rng(key)[:2] == (0, 1), key
    for key in ("temperature_match", "brightness_match",
                "contrast_match", "saturation_match",
                "character_brightness", "character_temperature"):
        assert rng(key)[:2] == (-1, 1), key
    for key in ("backdrop_saturation", "character_saturation",
                "character_contrast", "character_sharpen"):
        assert rng(key)[:2] == (0, 2), key
    assert "stage-x-${t.key}-value" in JS
    assert "invalidateStageResult(true);" in JS
    assert "stage tools at defaults" in JS


def test_preview_cache_signature_includes_exr():
    src = open(os.path.join(ROOT, "amvfx/desktop_api.py")).read()
    block = src.split("def _preview_passes")[1].split(
        "def relight_frame_preview")[0]
    assert "_exr_files(job_dir)" in block
    assert 'sig.append(("exr", os.path.abspath(exr_path),' in block
    assert "st.st_mtime_ns, st.st_size" in block


def test_pass_tool_and_plate_validation():
    for path, body in (
            ("/api/pass-tool", {"job_dir": 42, "op": "invert"}),
            ("/api/pass-tool", {"job_dir": ["/x"], "op": "invert"}),
            ("/api/pass-tool", {"job_dir": "/x", "op": "invert",
                                "params": "nope"}),
            ("/api/character-plate", {"job_dir": 42}),
            ("/api/character-plate", {"job_dir": "/x",
                                      "decontaminate": "false"}),
            ("/api/character-plate", {"job_dir": "/x",
                                      "premultiplied": "true"})):
        code, payload = desktop_api.handle("POST", path, body)
        assert code == 400, (path, body, payload)
        assert "error" in payload


def test_pass_tool_plate_buttons_busy_and_picker():
    assert "loadPassTools" in JS
    assert "pass tools unavailable" in JS
    # Status refresh repopulates the picker.
    assert "if (typeof loadPassTools" in JS
    # Apply validates op, busy-disables, names the exact job folder.
    assert "Pick a pass tool first" in JS
    assert "btn.disabled = true;" in JS
    assert "in ${job}" in JS
    # Plate busy-disables and reports during the request.
    assert "Exporting character plate from ${job}" in JS
    assert "finally { btn.disabled = false; }" in JS
