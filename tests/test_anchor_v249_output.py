"""Anchor v0.249 output/relight truth fixes.

Hardware encoding probe+quality mapping, keyframe/rate-control,
skip_existing honesty, validate_options numeric/context holes,
fingerprint scoping, relight post chain, alpha_bypass overrides,
transform/describe guards.
"""
import json
import math
import os

import numpy as np
import pytest

from amvfx import io_utils, output_module, pipeline, relight

om = output_module


# ---- validate_options numeric holes --------------------------------

@pytest.mark.parametrize("opts", [
    {"resize_width": math.inf}, {"resize_height": math.nan},
    {"starting_frame": math.inf}, {"keyframe_distance": math.nan},
    {"jpeg_quality": math.inf}, {"prores_profile": 2.5},
    {"resize_width": 16385}, {"resize_height": 20000},
    {"starting_frame": 1000000}, {"starting_frame": -1},
    {"keyframe_distance": 10001}, {"jpeg_quality": 0},
    {"jpeg_quality": 101}, {"png_compression": 10},
    {"png_compression": -1}, {"prores_profile": 6},
    {"depth": 12}, {"depth": True}, {"resize_percent": math.inf},
    {"bitrate_mbps": math.nan}, {"max_bitrate_mbps": math.inf},
    {"codec_profile": "ultra"}, {"codec_level": "9.9"},
    {"codec_profile": "high;rm"}, {"resize_percent": 50,
     "resize_width": 100},
    {"max_bitrate_mbps": 20},  # crf mode: max bitrate meaningless
    {"rate_control": "cbr", "max_bitrate_mbps": 20},
])
def test_validate_options_numeric_holes(opts):
    with pytest.raises(ValueError):
        om.validate_options(opts)


def test_validate_options_normalises_ints():
    o = om.validate_options({"jpeg_quality": 95.9,
                             "png_compression": 3.9, "depth": 16.0})
    assert o["jpeg_quality"] == 95 and isinstance(
        o["jpeg_quality"], int)
    assert o["png_compression"] == 3
    assert o["depth"] == 16 and isinstance(o["depth"], int)
    assert om.validate_options(
        {"rate_control": "vbr", "max_bitrate_mbps": 20})


def test_validate_options_context():
    with pytest.raises(ValueError, match="JPEG is 8-bit"):
        om.validate_options({"depth": 16}, mode="sequence",
                            image_format="jpeg")
    with pytest.raises(ValueError, match="alpha channel"):
        om.validate_options({"channels": "rgb_alpha"},
                            mode="sequence", image_format="jpeg",
                            passes=["source", "alpha"])
    with pytest.raises(ValueError, match="alpha pass"):
        om.validate_options({"channels": "alpha"}, mode="sequence",
                            image_format="png", passes=["source"])
    with pytest.raises(ValueError, match="hardware"):
        om.validate_options({"hardware_encoding": "nvenc"},
                            mode="video", codec="vp9")
    with pytest.raises(ValueError, match="hardware"):
        om.validate_options({"hardware_encoding": "qsv"},
                            mode="video", codec="prores")
    with pytest.raises(ValueError, match="channels"):
        om.validate_options({"channels": "alpha"}, mode="video",
                            codec="h264", passes=["alpha"])
    with pytest.raises(ValueError, match="depth=16"):
        om.validate_options({"depth": 16}, mode="video",
                            codec="h264")
    with pytest.raises(ValueError, match="EXR"):
        om.validate_options({"channels": "rgb_alpha"}, mode="exr",
                            passes=["alpha"])
    with pytest.raises(ValueError, match="skip_existing"):
        om.validate_options({"skip_existing": True}, mode="video",
                            codec="h264")
    with pytest.raises(ValueError, match="ProRes"):
        om.validate_options({"rate_control": "cbr"}, mode="video",
                            codec="prores")
    with pytest.raises(ValueError, match="codec_profile"):
        om.validate_options({"codec_profile": "high"},
                            mode="video", codec="vp9")
    with pytest.raises(ValueError, match="codec_profile"):
        om.validate_options({"codec_profile": "main10"},
                            mode="video", codec="h264")
    with pytest.raises(ValueError, match="codec_level"):
        om.validate_options({"codec_level": "4.1"}, mode="video",
                            codec="prores")
    # valid combos pass
    om.validate_options({"codec_profile": "high10",
                         "codec_level": "5.1"}, mode="video",
                        codec="h264")
    om.validate_options({"codec_profile": "main10"}, mode="video",
                        codec="h265")
    om.validate_options({"channels": "alpha"}, mode="sequence",
                        image_format="jpeg", passes=["alpha"])


# ---- transform / describe ------------------------------------------

def test_transform_guards():
    o = om.validate_options({"channels": "rgb_alpha"})
    with pytest.raises(ValueError, match="alpha shape"):
        om.transform_frame(np.ones((4, 6, 3), np.float32),
                           np.ones((4, 5), np.float32), o)
    bad = dict(om.OPTION_DEFAULTS, resize_percent=50,
               resize_width=10)
    with pytest.raises(ValueError, match="mutually exclusive"):
        om.transform_frame(np.ones((4, 6, 3), np.float32), None, bad)


def test_describe_starting_frame():
    r = om.resolve("clip.mp4", output_mode="sequence")
    assert "frame_0100" in om.describe(r, ["alpha"],
                                       starting_frame=100)[0]
    assert om.describe(r, ["alpha"])[0] == "alpha/frame_%04d.png"
    r2 = om.resolve("clip.mp4", output_mode="exr")
    assert "frame_0007" in om.describe(r2, ["alpha"],
                                       starting_frame=7)[0]


def test_output_dimensions_matches_transform():
    o = om.validate_options({"crop_top": 2, "resize_percent": 50})
    assert om.output_dimensions(60, 40, o) == (30, 19)
    out = om.transform_frame(np.ones((40, 60, 3), np.float32),
                             None, o)
    assert out.shape[:2] == (19, 30)


# ---- fingerprint scoping -------------------------------------------

def _fp(**over):
    kw = dict(profile="lite", passes=["source", "alpha"],
              alpha_quality=False, marigold_steps=4,
              normal_format="opengl", normal_backend="auto",
              alpha_backend="birefnet", key_color="green",
              key_similarity=0.25, key_smoothness=0.15,
              max_frames=0, max_width=0, start_frame=0, end_frame=0,
              output_mode="sequence", exr_companion=False,
              image_format="png", video_container="mp4",
              video_codec="h264", video_crf=18, export_fps=0,
              device="auto", speed_settings={})
    kw.update(over)
    return pipeline.request_fingerprint("clip.mp4", **kw)


def test_fingerprint_scopes_output_options():
    # JPEG quality decides nothing for a PNG job.
    assert _fp(output_options={"jpeg_quality": 10}) == \
        _fp(output_options={"jpeg_quality": 99})
    # ...but everything for a JPEG job, int-normalised.
    assert _fp(image_format="jpeg",
               output_options={"jpeg_quality": 95.1}) == \
        _fp(image_format="jpeg",
            output_options={"jpeg_quality": 95.9})
    assert _fp(image_format="jpeg",
               output_options={"jpeg_quality": 80}) != \
        _fp(image_format="jpeg",
            output_options={"jpeg_quality": 95})
    # ProRes profile decides nothing for H.264 video.
    assert _fp(output_mode="video",
               output_options={"prores_profile": 0}) == \
        _fp(output_mode="video",
            output_options={"prores_profile": 5})
    assert _fp(output_mode="video", video_container="mov",
               video_codec="prores",
               output_options={"prores_profile": 0}) != \
        _fp(output_mode="video", video_container="mov",
            video_codec="prores",
            output_options={"prores_profile": 5})


# ---- io_utils encode command shape ---------------------------------

def _capture_encode(monkeypatch, tmp_path, **kw):
    cmds = []

    def fake_run(cmd, out_path):
        cmds.append(list(cmd))
        return True
    monkeypatch.setattr(io_utils, "_run_ffmpeg", fake_run)
    ok = io_utils.encode_video(str(tmp_path), str(tmp_path / "v.out"),
                               24, **kw)
    assert ok
    return cmds[0]


def test_keyframe_distance_keeps_crf(monkeypatch, tmp_path):
    cmd = _capture_encode(
        monkeypatch, tmp_path, container="mp4", codec="h264",
        crf=18, options={"keyframe_distance": 12})
    assert cmd[cmd.index("-crf") + 1] == "18"
    assert cmd[cmd.index("-g") + 1] == "12"


def test_vp9_crf_keeps_b0_and_gop(monkeypatch, tmp_path):
    cmd = _capture_encode(
        monkeypatch, tmp_path, container="webm", codec="vp9",
        crf=30, options={"keyframe_distance": 48})
    assert cmd[cmd.index("-crf") + 1] == "30"
    assert cmd[cmd.index("-b:v") + 1] == "0"
    assert cmd[cmd.index("-g") + 1] == "48"


def test_prores_keyframe_noted_and_rate_refused(monkeypatch,
                                                tmp_path):
    cmd = _capture_encode(
        monkeypatch, tmp_path, container="mov", codec="prores",
        options={"keyframe_distance": 24, "prores_profile": 2})
    assert cmd[cmd.index("-g") + 1] == "24"
    assert "intra-only" in io_utils.last_encode_note()
    with pytest.raises(ValueError, match="ProRes"):
        io_utils.encode_video(str(tmp_path), str(tmp_path / "x.mov"),
                              24, container="mov", codec="prores",
                              options={"rate_control": "vbr"})


@pytest.mark.parametrize("hw,encoder,quality_flag", [
    ("nvenc", "h264_nvenc", "-cq"),
    ("qsv", "h264_qsv", "-global_quality"),
    ("vaapi", "h264_vaapi", "-qp"),
    ("amf", "h264_amf", "-qp_i"),
    ("videotoolbox", "h264_videotoolbox", "-q:v"),
])
def test_hardware_quality_mapping(monkeypatch, tmp_path, hw,
                                  encoder, quality_flag):
    monkeypatch.setattr(
        io_utils, "_resolve_encoder",
        lambda codec, pref: (encoder, hw,
                             f"hardware encoding via {encoder}"))
    cmd = _capture_encode(
        monkeypatch, tmp_path, container="mp4", codec="h264",
        crf=20, options={"hardware_encoding": hw,
                         "keyframe_distance": 12})
    assert "-crf" not in cmd
    assert quality_flag in cmd
    assert cmd[cmd.index("-g") + 1] == "12"
    if hw == "vaapi":
        assert "-vaapi_device" in cmd
        assert any("format=nv12,hwupload" in a for a in cmd)
    if hw == "qsv":
        assert "-init_hw_device" in cmd
        assert any("hwupload" in a for a in cmd)
    if hw == "nvenc":
        assert cmd[cmd.index("-preset") + 1].startswith("p")


def test_hardware_probe_gates_explicit_and_auto(monkeypatch):
    monkeypatch.setattr(io_utils, "ffmpeg_encoders",
                        lambda: "h264_nvenc h264_qsv")
    monkeypatch.setattr(
        io_utils, "_probe_hardware_encoder",
        lambda hw, name: (False, "no GPU"))
    with pytest.raises(ValueError, match="h264_nvenc"):
        io_utils.hardware_encoder("h264", "nvenc")
    name, note = io_utils.hardware_encoder("h264", "auto")
    assert name == "libx264"
    assert "fell" in note or "used software" in note
    assert "h264_nvenc" in note
    # probe passes -> hardware chosen
    monkeypatch.setattr(io_utils, "_probe_hardware_encoder",
                        lambda hw, name: (True, ""))
    name, note = io_utils.hardware_encoder("h264", "nvenc")
    assert name == "h264_nvenc" and "hardware" in note


def test_probe_is_cached(monkeypatch):
    calls = []

    class R:
        returncode = 1
        stderr = "Cannot load libcuda.so.1\nmuxer complaint"
    monkeypatch.setattr(io_utils.subprocess, "run",
                        lambda *a, **k: calls.append(a) or R())
    io_utils._probe_cache.pop((io_utils._ffmpeg_exe(),
                               "h264_nvenc"), None)
    ok, detail = io_utils._probe_hardware_encoder("nvenc",
                                                  "h264_nvenc")
    ok2, detail2 = io_utils._probe_hardware_encoder("nvenc",
                                                    "h264_nvenc")
    assert not ok and "libcuda" in detail
    assert (ok, detail) == (ok2, detail2)
    assert len(calls) == 1
    io_utils._probe_cache.pop((io_utils._ffmpeg_exe(),
                               "h264_nvenc"), None)


def test_auto_falls_back_when_encode_fails(monkeypatch, tmp_path):
    monkeypatch.setattr(
        io_utils, "_resolve_encoder",
        lambda codec, pref: ("h264_nvenc", "nvenc",
                             "hardware encoding via h264_nvenc"))
    cmds = []

    def fake_run(cmd, out_path):
        cmds.append(list(cmd))
        if len(cmds) == 1:
            io_utils._last_encode_error = "driver reset"
            return False
        return True
    monkeypatch.setattr(io_utils, "_run_ffmpeg", fake_run)
    ok = io_utils.encode_video(
        str(tmp_path), str(tmp_path / "v.mp4"), 24,
        options={"hardware_encoding": "auto"})
    assert ok and len(cmds) == 2
    assert "libx264" in cmds[1]
    assert "fell back to software" in io_utils.last_encode_note()


def test_explicit_hardware_failure_names_encoder(monkeypatch,
                                                 tmp_path):
    monkeypatch.setattr(
        io_utils, "_resolve_encoder",
        lambda codec, pref: ("h264_nvenc", "nvenc",
                             "hardware encoding via h264_nvenc"))

    def fake_run(cmd, out_path):
        io_utils._last_encode_error = "driver reset"
        return False
    monkeypatch.setattr(io_utils, "_run_ffmpeg", fake_run)
    ok = io_utils.encode_video(
        str(tmp_path), str(tmp_path / "v.mp4"), 24,
        options={"hardware_encoding": "nvenc"})
    assert not ok
    assert "h264_nvenc" in io_utils.last_encode_error()


# ---- skip_existing ---------------------------------------------------

def _still(path, w=60, h=40, value=0.5):
    io_utils.save_png(str(path),
                      np.full((h, w, 3), value, np.float32))
    return str(path)


def test_pipeline_skip_existing_dims_and_resume(tmp_path):
    src = _still(tmp_path / "in.png")
    out = tmp_path / "job"
    # matching dims, different content: reused + counted + warned,
    # and the job must not resume as verified-complete.
    (out / "source").mkdir(parents=True)
    _still(out / "source" / "frame_0000.png", value=1.0)
    manifest = pipeline.run(
        src, str(out), passes=["source"],
        output_options={"skip_existing": True})
    assert manifest["skipped_frames"] == 1
    assert any("skip_existing reused" in w
               for w in manifest["warnings"])
    import cv2
    img = cv2.imread(str(out / "source" / "frame_0000.png"))
    assert img.mean() > 250  # the pre-existing white frame
    hit, reason = pipeline.check_resume(str(out),
                                        manifest["request"])
    assert hit is None and "skip_existing" in reason


def test_pipeline_skip_existing_rejects_wrong_dims(tmp_path):
    src = _still(tmp_path / "in.png")
    out = tmp_path / "job"
    (out / "source").mkdir(parents=True)
    _still(out / "source" / "frame_0000.png", w=10, h=10, value=1.0)
    manifest = pipeline.run(
        src, str(out), passes=["source"],
        output_options={"skip_existing": True})
    assert manifest["skipped_frames"] == 0
    assert manifest["exports"]["skipped_rejected"] == 1
    import cv2
    img = cv2.imread(str(out / "source" / "frame_0000.png"))
    assert img.shape[:2] == (40, 60)
    assert img.mean() < 200  # regenerated grey, not copied white


def _relight_job(tmp_path, with_alpha=True):
    job = tmp_path / "job"
    rng = np.random.default_rng(3)
    passes = ["source", "depth", "normal"] + (
        ["alpha"] if with_alpha else [])
    for name in passes:
        d = job / name
        d.mkdir(parents=True)
        shape = (40, 60, 3) if name in ("source", "normal") \
            else (40, 60)
        io_utils.save_png(str(d / "frame_0000.png"),
                          rng.random(shape, dtype=np.float32))
    (job / "manifest.json").write_text(json.dumps(
        {"frames": 1, "fps": 24, "passes": passes}))
    return str(job)


def test_relight_skip_existing(tmp_path):
    job = _relight_job(tmp_path)
    relit = tmp_path / "job" / "relit"
    relit.mkdir()
    _still(relit / "frame_0000.png", value=1.0)
    record = relight.relight_job(
        job, output_options={"skip_existing": True})
    assert record["skipped_frames"] == 1
    assert any("skip_existing reused" in w
               for w in record["warnings"])
    # wrong dims -> re-rendered
    _still(relit / "frame_0000.png", w=8, h=8, value=1.0)
    record = relight.relight_job(
        job, output_options={"skip_existing": True})
    assert record["skipped_frames"] == 0
    assert record["skipped_rejected"] == 1


def test_relight_context_validation_before_render(tmp_path):
    job = _relight_job(tmp_path, with_alpha=False)
    with pytest.raises(ValueError, match="alpha pass"):
        relight.relight_job(job,
                            output_options={"channels": "alpha"})
    with pytest.raises(ValueError, match="JPEG is 8-bit"):
        relight.relight_job(job, image_format="jpeg",
                            output_options={"depth": 16})


def test_exr_crop_resize_applied(tmp_path):
    if not io_utils.has_exr():
        pytest.skip("OpenEXR unavailable")
    src = _still(tmp_path / "in.png")
    out = tmp_path / "job"
    manifest = pipeline.run(
        src, str(out), passes=["source", "alpha"],
        output_mode="exr", output_options={"resize_percent": 50})
    _names, layers = io_utils.read_exr_layers(
        str(out / "exr" / "frame_0000.exr"))
    assert next(iter(layers.values())).shape == (20, 30)
    assert manifest["resolution"] == [30, 20]


# ---- relight post chain ----------------------------------------------

def _settings(**kw):
    return relight.RelightSettings.from_dict(kw)


def test_grain_seeded_per_frame():
    src = np.full((16, 16, 3), 0.5, np.float32)
    s = _settings(grain_amount=0.8)
    a = relight.apply_post_chain(src, s, frame_index=0)
    a2 = relight.apply_post_chain(src, s, frame_index=0)
    b = relight.apply_post_chain(src, s, frame_index=1)
    assert np.allclose(a, a2)
    assert not np.allclose(a, b)


def test_outline_tiny_frame_noop():
    src = np.random.default_rng(1).random((1, 8, 3),
                                         dtype=np.float32)
    out = relight.apply_post_chain(
        src, _settings(outline_strength=1.0))
    assert out.shape == (1, 8, 3)


def test_hue_shift_float_precision():
    src = np.full((4, 4, 3), [0.123456, 0.456789, 0.789123],
                  np.float32)
    grey = np.full((4, 4, 3), 0.4, np.float32)
    small = relight.apply_post_chain(src, _settings(hue_shift=0.5))
    assert not np.allclose(small, src)  # sub-degree shift applies
    assert not np.allclose(small * 255, np.round(small * 255),
                           atol=1e-3)  # not uint8-quantised
    assert np.allclose(relight.apply_post_chain(
        grey, _settings(hue_shift=90)), grey, atol=1e-5)
    assert np.allclose(relight.apply_post_chain(
        src, _settings(hue_shift=360 - 360)), src, atol=1e-6)


def test_neutral_post_chain_preserves_highlights():
    src = np.full((4, 4, 3), 1.8, np.float32)
    out = relight.apply_post_chain(src, _settings())
    assert out.max() == pytest.approx(1.8)


def test_post_tools_without_passes_noted():
    src = np.full((8, 8, 3), 0.5, np.float32)
    notes = []
    relight.apply_post_chain(
        src, _settings(depth_blur=0.5, light_wrap=0.5,
                       edge_glow=0.5), notes=notes)
    joined = " ".join(notes)
    assert "depth_blur" in joined and "light_wrap" in joined
    assert "edge_glow" in joined
    # through relight_frame: derived notes carry the warnings
    _img, comp = relight.relight_frame(
        src, {}, {"light_wrap": 0.5, "depth_blur": 0.5},
        return_components=True)
    joined = " ".join(comp["derived"])
    assert "light_wrap" in joined and "depth_blur" in joined


# ---- alpha_bypass ------------------------------------------------------

def test_alpha_bypass_overrides():
    s = relight.RelightSettings()
    relight.apply_overrides(s, ["alpha_bypass=true"])
    assert s.composite_alpha is False
    s = relight.RelightSettings()
    relight.apply_overrides(
        s, ["alpha_bypass=true", "composite_alpha=true"])
    assert s.composite_alpha is True
    assert any("alpha_bypass ignored" in a for a in s.adjustments)
    s = relight.RelightSettings()
    relight.apply_overrides(
        s, ["composite_alpha=true", "alpha_bypass=true"])
    assert s.composite_alpha is True
    s = relight.RelightSettings()
    relight.apply_overrides(s, ["alpha_bypass=yes"])
    assert s.composite_alpha is True and s.adjustments


def test_alpha_bypass_round_trip_consistency():
    s = relight.RelightSettings.from_dict({"alpha_bypass": True})
    assert s.composite_alpha is False
    s2 = relight.RelightSettings.from_dict(s.to_dict())
    assert s2.composite_alpha is False
    relight.apply_overrides(s2, ["alpha_bypass=false"])
    assert s2.composite_alpha is True
    s3 = relight.RelightSettings.from_dict(
        {"alpha_bypass": True, "composite_alpha": True})
    assert s3.composite_alpha is True
    assert any("alpha_bypass ignored" in a for a in s3.adjustments)
