"""v0.313.0: host-defaults + CLI-parity audit fixes.

Audit of the slices named uncovered in v0.311.0 (Blender/Resolve
defaults, CLI parity) found silent-default defects, each
reproduced before fixing:

- Blender compositor timing was written to ``node.image_user``
  (the ShaderNodeTexImage API); CompositorNodeImage/MovieClip
  carry frame timing on the node, so trimmed/offset layers
  played from host defaults in real Blender.
- Base-layer opacity/blend was recorded in both host plans
  then dropped by the Blender compositor and Resolve Fusion
  builders (bottom layer always opaque normal).
- Resolve timeline resolution was parsed into the plan, never
  applied; solid/gradient overlays vanished with no warning.
- The untouched default Cube was hidden in the viewport only
  (still rendered); light-arrow gizmos rendered too.
- VSE sequence strips that could not be extended held frame 1
  silently; movie strips dropped audio silently.
- CLI ``relight --settings <record>`` recovered only
  frame_range and silently re-rendered an exported video
  render as a PNG sequence; CLI generate hard-errored on
  lite + GPU-only passes where desktop/AE auto-switch.

Mock/static only -- real AE/Blender/Resolve is John's gate
(WIP - experimental, may not work yet for host builders).
"""
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


BLENDER = _read("Blender Export", "amvfx_blender_export",
                "__init__.py")
RESOLVE = _read("DaVinci", "AMVFX_Resolve.py")
CLI = _read("amvfx", "cli.py")


def test_blender_compositor_timing_on_node():
    assert "for target in (node, getattr(node, \"image_user\"" \
        in BLENDER
    assert "silent no-op in real Blender" in BLENDER


def test_blender_base_blend_over_transparent():
    assert "AMVFX_TL_BaseTransparent" in BLENDER
    assert "(0.0, 0.0, 0.0, 0.0)" in BLENDER


def test_blender_cube_and_arrows_hide_render():
    assert "other.hide_render = True" in BLENDER
    assert BLENDER.count("arrow.hide_render = True") == 5


def test_blender_vse_extend_failure_and_audio_named():
    assert "would \"\n                            \"not extend" \
        in BLENDER or "not extend the image strip" in BLENDER
    assert "video-only (no sound strip added)" in BLENDER
    assert "extra_warnings = list(extra_warnings)" in BLENDER


def test_resolve_timeline_resolution_applied():
    assert '"timelineResolutionWidth"' in RESOLVE
    assert '"timelineResolutionHeight"' in RESOLVE


def test_resolve_color_overlay_named_not_vanished():
    assert "solid/gradient overlay" in RESOLVE
    assert "not placed on the timeline" in RESOLVE


def test_resolve_fusion_base_blend_over_transparent():
    assert 'merge.get("merge") == "base"' in RESOLVE
    assert 'setattr(bg, attr, 0.0)' in RESOLVE


def test_cli_relight_record_output_recovered(tmp_path,
                                              monkeypatch):
    from amvfx import cli, relight
    record = {
        "settings": {}, "frame_range": None,
        "output_mode": "video", "image_format": "tiff",
        "video_container": "mov", "video_codec": "prores",
        "video_crf": 5, "also_exr": True,
        "output_options": {"depth": 16},
    }
    settings_file = tmp_path / "relight_settings.json"
    settings_file.write_text(json.dumps(record))
    captured = {}

    def fake_relight_job(job_dir, **kwargs):
        captured.update(kwargs)
        return {"ok": True}

    monkeypatch.setattr(relight, "relight_job", fake_relight_job)
    assert cli.relight_main(
        [str(tmp_path), "--settings", str(settings_file)]) == 0
    assert captured["output_mode"] == "video"
    assert captured["video_container"] == "mov"
    assert captured["video_codec"] == "prores"
    assert captured["video_crf"] == 5
    assert captured["also_exr"] is True
    assert captured["output_options"] == {"depth": 16}
    # Explicit flag wins over the record.
    assert cli.relight_main(
        [str(tmp_path), "--settings", str(settings_file),
         "--output-mode", "sequence"]) == 0
    assert captured["output_mode"] == "sequence"
    assert captured["image_format"] == "tiff"


def test_cli_relight_defaults_unchanged_without_record(
        tmp_path, monkeypatch):
    from amvfx import cli, relight
    captured = {}
    monkeypatch.setattr(
        relight, "relight_job",
        lambda job_dir, **kw: captured.update(kw) or {"ok": 1})
    assert cli.relight_main([str(tmp_path)]) == 0
    assert captured["output_mode"] == "sequence"
    assert captured["image_format"] == "png"
    assert captured["video_container"] == "mp4"
    assert captured["video_codec"] == "h264"
    assert captured["video_crf"] == 18
    assert captured["also_exr"] is False


def test_cli_generate_lite_gpu_passes_autoswitch():
    assert "profile switched lite -> gpu" in CLI
    assert "profile=profile, passes=passes" in CLI
