"""Anchor bundle v0.295.0 (2026-12-24, bundle 2 today EST):
three-way core audit -- codec profiles silently 8-bit, EXR
companion manifest lying, stale relit_exr/timeline frames, CC
depth polarity inverted, timeline dropping keyframed lights,
Nuke timeline placement, crop/resize validated after generate,
installer auto-update not rescheduled. Research: Academy
Software Foundation encoding guidelines + x264 profile docs
(profile restricts tools; pix_fmt carries depth/chroma, profile
must match pix_fmt), Foundry Nuke Read frame_mode expression
(already the work-area mechanism), Electron/CEP unchanged.
"""
import json
import os
import shutil
import subprocess

import numpy as np
import pytest

from amvfx import (effects, host_layout, io_utils, output_module,
                   pipeline, relight, timeline)

ROOT = os.path.join(os.path.dirname(__file__), "..")


def _read(*parts):
    with open(os.path.join(ROOT, *parts)) as fh:
        return fh.read()


def _job(tmp_path, frames=6, polarity="near-white", depth=None):
    job = tmp_path / ("job_" + polarity)
    for name in relight.PASS_NAMES:
        d = job / name
        d.mkdir(parents=True)
        shape = (24, 32, 3) if name in (
            "source", "normal", "basecolor") else (24, 32)
        for i in range(frames):
            arr = np.full(shape, 0.4, np.float32)
            if name == "normal":
                arr[..., 2] = 1.0
            if name == "depth" and depth is not None:
                arr = depth.copy()
            io_utils.save_png(str(d / f"frame_{i:04d}.png"), arr)
    (job / "manifest.json").write_text(json.dumps(
        {"frames": frames, "fps": 24,
         "passes": list(relight.PASS_NAMES),
         "depth_polarity": polarity,
         "resolution": [32, 24]}))
    return job


# --- 1. codec profile pixel format ---------------------------------

@pytest.mark.skipif(not shutil.which("ffmpeg")
                    or not shutil.which("ffprobe"),
                    reason="ffmpeg/ffprobe not available")
@pytest.mark.parametrize("codec,profile,pix", [
    ("h264", "high10", "yuv420p10le"),
    ("h264", "high422", "yuv422p10le"),
    ("h264", "high444", "yuv444p10le"),
    ("h265", "main10", "yuv420p10le"),
    ("h265", "main12", "yuv420p12le"),
])
def test_deep_codec_profile_encodes_matching_pix_fmt(
        tmp_path, codec, profile, pix):
    seq = tmp_path / "seq"
    seq.mkdir()
    for i in range(3):
        io_utils.save_png(
            str(seq / f"frame_{i:04d}.png"),
            np.full((32, 48, 3), 0.3 + 0.1 * i, np.float32))
    out = tmp_path / f"out_{profile}.mp4"
    assert io_utils.encode_video(
        str(seq), str(out), 24, "mp4", codec, 18,
        options={"codec_profile": profile})
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0",
         "-show_entries", "stream=profile,pix_fmt",
         "-of", "csv=p=0", str(out)],
        capture_output=True, text=True, check=True).stdout.strip()
    assert probe.endswith("," + pix), probe


def test_deep_profile_refuses_explicit_hardware():
    with pytest.raises(ValueError, match="hardware_encoding"):
        output_module.validate_options(
            {"codec_profile": "high10",
             "hardware_encoding": "nvenc"},
            mode="video", codec="h264")
    # auto/software stay valid (auto falls back with a note).
    output_module.validate_options(
        {"codec_profile": "main10", "hardware_encoding": "auto"},
        mode="video", codec="h265")


# --- 2. EXR companion manifest truth --------------------------------

def test_exr_companion_unavailable_manifest_honest(
        tmp_path, monkeypatch):
    src = tmp_path / "still.png"
    io_utils.save_png(str(src),
                      np.full((16, 16, 3), 0.5, np.float32))
    monkeypatch.setattr(io_utils, "has_exr", lambda: False)
    out = tmp_path / "job"
    manifest = pipeline.run(
        str(src), str(out), profile="lite", passes=["source"],
        output_mode="sequence", exr_companion=True)
    files = manifest["exports"]["files"]
    assert not any("exr/" in f for f in files), files
    assert manifest["exports"]["multilayer_exr"] is False
    assert any("EXR companion was not written" in w
               for w in manifest["exports"]["warnings"])
    assert not (out / "exr").exists()
    # Planned describe (preflight) still names the companion.
    planned = output_module.describe(
        {"mode": "sequence", "image_format": "png",
         "exr_companion": True}, ["source"])
    assert any("exr/" in f for f in planned)


# --- 3. stale outputs: relit_exr + timeline --------------------------

def test_relit_exr_is_managed_output(tmp_path):
    job = tmp_path / "job"
    (job / "relit").mkdir(parents=True)
    (job / "relit" / "frame_0000.png").write_bytes(b"x")
    (job / "relit_exr").mkdir()
    (job / "relit_exr" / "frame_0000.exr").write_bytes(b"x")
    (job / "relit_exr" / "keep.txt").write_text("user file")
    found = output_module.existing_managed_outputs(
        str(job), list(relight.PASS_NAMES))
    assert os.path.join("relit_exr", "frame_0000.exr") in found
    output_module.clean_managed_outputs(
        str(job), list(relight.PASS_NAMES))
    assert not (job / "relit_exr" / "frame_0000.exr").exists()
    assert (job / "relit_exr" / "keep.txt").exists()  # user file


def test_timeline_rerender_removes_stale_frames(tmp_path):
    job = _job(tmp_path)
    tl = timeline.build_timeline(str(job))
    out = tmp_path / "tl_out"
    timeline.render_timeline(tl, str(out), job_dir=str(job))
    assert len(os.listdir(out)) == 6
    report = timeline.render_timeline(
        tl, str(out), start_frame=1, end_frame=3, job_dir=str(job))
    assert sorted(os.listdir(out)) == [
        "frame_0002.png", "frame_0003.png"]
    assert report["stale_frames_removed"] == 4
    assert any("stale frame" in w for w in report["warnings"])


# --- 4. CC depth polarity --------------------------------------------

def test_cc_fog_same_on_near_black_job(tmp_path):
    depth = np.zeros((24, 32), np.float32)
    depth[:, :16] = 1.0  # left near, right far (internal)
    stack = [{"effect_id": "relight.fog",
              "params": {"fog_strength": 0.9,
                         "fog_color": "#ffffff"}}]
    frames = []
    for polarity, arr in (("near-white", depth),
                          ("near-black", 1.0 - depth)):
        job = _job(tmp_path, polarity=polarity, depth=arr)
        effects.render_stack_job(str(job), stack)
        frames.append(io_utils.load_image(
            str(job / "color" / "frame_0000.png")))
    assert np.allclose(frames[0], frames[1], atol=2 / 255)
    # Fog lands on the far (right) side, not the subject.
    assert frames[0][:, 24].mean() > frames[0][:, 8].mean() + 0.1


# --- 5. timeline keyframed light animation ---------------------------

def test_timeline_relight_layer_animates(tmp_path):
    job = _job(tmp_path)
    settings = relight.RelightSettings().to_dict()
    settings["animation"] = {"easing": "linear",
                             "end": {"exposure": 0.2}}
    tl = timeline.build_timeline(str(job),
                                 relight_settings=settings)
    first = timeline.render_timeline_frame(tl, 0, job_dir=str(job))
    last = timeline.render_timeline_frame(tl, 5, job_dir=str(job))
    assert last.mean() < first.mean() - 0.02
    # Frame 0 is the un-animated look.
    plain = timeline.build_timeline(str(job))
    base = timeline.render_timeline_frame(plain, 0,
                                          job_dir=str(job))
    assert np.allclose(first, base, atol=1e-5)


# --- 6. Nuke timeline placement ---------------------------------------

def test_nuke_timeline_layer_trim_and_offset(tmp_path):
    job = tmp_path / "shot"
    for name in ("source", "relit"):
        (job / name).mkdir(parents=True)
        for i in range(60):
            (job / name / f"frame_{i:04d}.png").write_bytes(b"x")
    tl = {
        "kind": "amvfx-timeline", "schema": 1, "name": "shot",
        "job_dir": str(job), "fps": 24.0, "frames": 60,
        "width": 640, "height": 360, "scene_cuts": [],
        "layers": [
            {"id": "source", "name": "Source", "kind": "source",
             "media": "source", "pass": "source",
             "start_frame": 0, "in_frame": 0,
             "duration_frames": 60, "enabled": True,
             "guide": False, "blend": "normal", "opacity": 100,
             "effects": [], "keyframes": []},
            {"id": "relit", "name": "Relit", "kind": "relight",
             "media": "relit", "pass": "relit",
             "start_frame": 48, "in_frame": 0,
             "duration_frames": 12, "enabled": True,
             "guide": False, "blend": "normal", "opacity": 100,
             "effects": [], "keyframes": []},
        ],
        "lights": [], "ambient": {}, "relight_settings": {},
        "warnings": [], "missing": [],
    }
    (job / "manifest.json").write_text(json.dumps(
        {"frames": 60, "fps": 24, "passes": ["source"]}))
    (job / "amvfx_timeline.json").write_text(json.dumps(tl))
    nuke = host_layout.nuke_script(str(job))
    # Trimmed source window 0-11 placed at 48: frame-48.
    assert " first 0\n last 11" in nuke
    assert ' frame "frame-48"' in nuke
    fusion = host_layout.fusion_setting(str(job))
    assert "GlobalIn = Input { Value = 48 }" in fusion
    assert "TrimOut = Input { Value = 11 }" in fusion


# --- 7. crop/resize geometry before generate --------------------------

def test_output_geometry_validated_against_source():
    opts = output_module.validate_options(
        {"crop_left": 5000}, mode="sequence",
        image_format="png")
    with pytest.raises(ValueError, match="leaves nothing"):
        output_module.validate_output_geometry(1920, 1080, opts)
    opts = output_module.validate_options(
        {"resize_width": 16384}, mode="sequence",
        image_format="png")
    with pytest.raises(ValueError, match="MP budget"):
        output_module.validate_output_geometry(1920, 1080, opts)
    opts = output_module.validate_options(
        {"crop_left": 100, "resize_width": 960},
        mode="sequence", image_format="png")
    assert output_module.validate_output_geometry(
        1920, 1080, opts) == (960, 570)  # 1820x1080 after crop


def test_pipeline_refuses_impossible_crop_early(tmp_path):
    src = tmp_path / "still.png"
    io_utils.save_png(str(src),
                      np.full((16, 16, 3), 0.5, np.float32))
    with pytest.raises(ValueError, match="leaves nothing"):
        pipeline.run(str(src), str(tmp_path / "job"),
                     profile="lite", passes=["source"],
                     output_options={"crop_left": 100})


# --- 8. installer auto-update reschedule + version ---------------------

def test_installer_reschedules_auto_update():
    html = _read("desktop", "renderer", "installer.html")
    assert "rescheduleAutoUpdate" in html


def test_version_pins():
    assert _read("VERSION").strip() == "0.300.0"
    assert '__version__ = "0.300.0"' in _read(
        "amvfx", "__init__.py")
    assert '"version": "0.300.0"' in _read(
        "desktop", "package.json")
    assert "## v0.295.0" in _read("CHANGELOG.md")
