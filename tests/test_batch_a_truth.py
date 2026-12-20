"""Batch A truth fixes.

1. Preflight: video mode with ffmpeg present but the chosen encoder
   missing blocks with encoder+fix; ffmpeg absent stays the
   auto-install warning.
2. Generate refuses an input inside the resolved output folder
   (overwrite could delete the input), before decode.
3. Resume fingerprint records only settings affecting the chosen
   mode/passes/profile; passes sorted.
4. GPU normal-only runs no Depth Anything stage (Marigold normals
   replace it); lite normal still derives from depth; preflight
   ONNX dep check likewise.
5. output_module: exr_companion is a strict bool ("false" must not
   enable it); sequence/EXR mode ignores a stored invalid video
   combo with a warning, video mode still validates.
6. Export phase reports per-frame progress (monotonic, after
   generate) and checks cancel per frame for sequence, video-temp
   and EXR export.
"""
import os
import sys
import threading

import numpy as np
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from amvfx import (ffmpeg_tools, io_utils, output_module as om,  # noqa: E402
                   pipeline, preflight)


def _video(path, frames=3):
    import cv2
    writer = cv2.VideoWriter(str(path),
                             cv2.VideoWriter_fourcc(*"mp4v"),
                             12.0, (20, 16))
    assert writer.isOpened()
    for i in range(frames):
        writer.write(np.full((16, 20, 3), 60 + i * 40, np.uint8))
    writer.release()
    return str(path)


def _still(path):
    io_utils.save_png(str(path), np.full((16, 20, 3), 0.5, np.float32))
    return str(path)


# ---- 1. preflight encoder truth --------------------------------------

def test_preflight_missing_encoder_blocks_naming_fix(tmp_path,
                                                      monkeypatch):
    src = _video(tmp_path / "clip.mp4", frames=1)
    monkeypatch.setattr(ffmpeg_tools, "find_ffmpeg",
                        lambda app_dir=None: "/fake/ffmpeg")
    monkeypatch.setattr(ffmpeg_tools, "encoder_available",
                        lambda encoder, app_dir=None: False)
    rep = preflight.check_generate(
        src, str(tmp_path / "out"), passes=["source"],
        export_video=True,
        output={"mode": "video", "exr_companion": False,
                "image_format": "png", "video_container": "mp4",
                "video_codec": "h264"})
    assert not rep["ok"]
    assert any("libx264" in e and "full ffmpeg" in e
               and "image sequence" in e for e in rep["errors"]), rep
    assert rep["info"]["ffmpeg_encoder"] == "libx264"
    assert rep["info"]["ffmpeg_encoder_available"] is False


def test_preflight_absent_ffmpeg_stays_auto_install_warning(
        tmp_path, monkeypatch):
    src = _video(tmp_path / "clip.mp4", frames=1)
    monkeypatch.setattr(ffmpeg_tools, "find_ffmpeg",
                        lambda app_dir=None: None)

    def boom(encoder, app_dir=None):
        raise AssertionError("no encoder probe without ffmpeg")
    monkeypatch.setattr(ffmpeg_tools, "encoder_available", boom)
    rep = preflight.check_generate(
        src, str(tmp_path / "out"), passes=["source"],
        export_video=True,
        output={"mode": "video", "exr_companion": False,
                "image_format": "png", "video_container": "mov",
                "video_codec": "prores"})
    assert rep["ok"], rep["errors"]
    assert any("installed automatically" in w for w in rep["warnings"])


def test_preflight_sequence_ignores_missing_encoder(tmp_path,
                                                    monkeypatch):
    src = _video(tmp_path / "clip.mp4", frames=1)
    monkeypatch.setattr(ffmpeg_tools, "find_ffmpeg",
                        lambda app_dir=None: "/fake/ffmpeg")
    monkeypatch.setattr(ffmpeg_tools, "encoder_available",
                        lambda encoder, app_dir=None: False)
    rep = preflight.check_generate(
        src, str(tmp_path / "out"), passes=["source"],
        export_video=False,
        output={"mode": "sequence", "exr_companion": False,
                "image_format": "png", "video_container": "mp4",
                "video_codec": "h264"})
    assert rep["ok"], rep["errors"]
    assert not any("libx264" in e for e in rep["errors"])


# ---- 2. input inside output ------------------------------------------

def test_run_refuses_input_inside_output_before_decode(tmp_path,
                                                       monkeypatch):
    out = tmp_path / "job"
    (out / "source").mkdir(parents=True)
    src = _still(out / "source" / "frame_0000.png")

    def boom(*a, **k):
        raise AssertionError("decode must not run")
    monkeypatch.setattr(pipeline.io_utils, "load_image", boom)
    monkeypatch.setattr(pipeline.io_utils, "extract_frames", boom)
    with pytest.raises(ValueError, match="inside the output folder"):
        pipeline.run(src, str(out), passes=["source"])
    assert os.path.isfile(src)  # input untouched
    rep = preflight.check_generate(src, str(out), passes=["source"])
    assert not rep["ok"]
    assert any("inside the output folder" in e
               and "choose an output folder" in e
               for e in rep["errors"])


def test_run_input_in_prefix_sibling_is_not_inside(tmp_path):
    # job2 shares a name prefix with job but is not inside it.
    src = _still(_mkdir(tmp_path / "job2") / "in.png")
    manifest = pipeline.run(src, str(tmp_path / "job"),
                            passes=["source"])
    assert manifest["resumed"] is False
    assert (tmp_path / "job" / "source" / "frame_0000.png").is_file()


def _mkdir(path):
    path.mkdir(parents=True, exist_ok=True)
    return path


# ---- 3. resume fingerprint relevance ---------------------------------

def _fp(input_path="clip.mp4", **over):
    kw = dict(profile="lite", passes=["source", "alpha"],
              alpha_quality=False, marigold_steps=4,
              normal_format="opengl", normal_backend="auto",
              alpha_backend="birefnet", key_color="green",
              key_similarity=0.25, key_smoothness=0.15,
              max_frames=0, max_width=0, start_frame=0, end_frame=0,
              output_mode="sequence", exr_companion=False,
              image_format="png", video_container="mp4",
              video_codec="h264", video_crf=18, export_fps=0,
              device="auto",
              speed_settings={"alpha_size": 512, "depth_size": 384,
                              "marigold_steps": 4,
                              "encode_preset": "medium",
                              "speed_profile": "balanced",
                              "alpha_quality": False})
    kw.update(over)
    return pipeline.request_fingerprint(input_path, **kw)


def test_fingerprint_passes_sorted():
    fp = _fp(passes=["normal", "alpha", "depth"])
    assert fp["passes"] == ["alpha", "depth", "normal"]
    assert fp == _fp(passes=["depth", "normal", "alpha"])


def test_fingerprint_ignores_irrelevant_settings():
    base = _fp()  # sequence, lite, source+alpha (birefnet)
    # Video settings decide nothing in sequence mode.
    assert _fp(video_crf=40, video_container="webm",
               video_codec="vp9") == base
    # key_* decide nothing without chroma.
    assert _fp(key_color="blue", key_similarity=0.9,
               key_smoothness=0.9) == base
    # marigold_steps decide nothing on lite.
    assert _fp(marigold_steps=99) == base
    # Normal settings decide nothing without a normal pass.
    assert _fp(normal_format="directx",
               normal_backend="normalcrafter") == base
    # Speed-profile name decides nothing when effective sizes match.
    speed = dict(base_speed(), speed_profile="quality")
    assert _fp(speed_settings=speed) == base


def base_speed():
    return {"alpha_size": 512, "depth_size": 384, "marigold_steps": 4,
            "encode_preset": "medium", "speed_profile": "balanced",
            "alpha_quality": False}


def test_fingerprint_alpha_settings_ignored_without_birefnet_alpha():
    no_alpha = _fp(passes=["source"])
    assert _fp(passes=["source"], alpha_quality=True,
               speed_settings=dict(base_speed(), alpha_size=1024,
                                   alpha_quality=True)) == no_alpha
    assert _fp(passes=["source"], alpha_backend="chroma",
               key_similarity=0.9) == no_alpha
    chroma = _fp(alpha_backend="chroma")
    assert _fp(alpha_backend="chroma", alpha_quality=True,
               speed_settings=dict(base_speed(), alpha_size=1024)
               ) == chroma
    # ...but they are relevant for a BiRefNet alpha / chroma key.
    assert _fp(alpha_quality=True) != _fp()
    assert _fp(alpha_backend="chroma", key_similarity=0.9) != chroma


def test_fingerprint_relevant_settings_still_differ():
    assert _fp(image_format="tiff") != _fp()          # sequence format
    assert _fp(output_mode="video", video_crf=40) != \
        _fp(output_mode="video")                      # video crf
    assert _fp(output_mode="video", image_format="tiff") == \
        _fp(output_mode="video")                      # ignored in video
    # ProRes quality is profile-fixed: crf/preset decide nothing.
    prores = dict(output_mode="video", video_container="mov",
                  video_codec="prores")
    assert _fp(video_crf=40, **prores) == _fp(**prores)
    # Marigold steps matter on gpu intrinsics/normal, not lite.
    assert _fp(profile="gpu", passes=["normal"], marigold_steps=9) != \
        _fp(profile="gpu", passes=["normal"])
    # Trim matters for video, is ignored for a still.
    assert _fp(start_frame=5) != _fp()
    assert _fp("still.png", start_frame=5, max_frames=2) == \
        _fp("still.png")
    # depth_size: ignored for gpu normal-only, relevant lite normal.
    gpu_normal = _fp(profile="gpu", passes=["normal"])
    assert _fp(profile="gpu", passes=["normal"],
               speed_settings=dict(base_speed(), depth_size=518)
               ) == gpu_normal
    assert _fp(passes=["normal"],
               speed_settings=dict(base_speed(), depth_size=518)
               ) != _fp(passes=["normal"])


# ---- 4. gpu normal-only: no Depth Anything ---------------------------

class _BoomDepth:
    def __init__(self, *a, **k):
        raise AssertionError("Depth Anything must not run")


class _StubMarigold:
    def __init__(self, device=None):
        self.device = "cpu"
        self.device_info = {"requested": device, "device": "cpu"}

    def normals(self, frame, steps=4):
        return np.full(frame.shape, 0.5, np.float32)

    def free_iid(self):
        pass

    def free_normals(self):
        pass


def test_gpu_normal_only_skips_depth_anything(monkeypatch):
    import amvfx.backends as backends
    monkeypatch.setattr(backends, "DepthAnythingOnnx", _BoomDepth)
    monkeypatch.setattr(backends, "MarigoldBackend", _StubMarigold)
    frames = [np.zeros((8, 8, 3), np.float32)]
    results, provenance = pipeline.generate(
        frames, profile="gpu", passes=["normal"])
    assert results[0]["normal"].shape == (8, 8, 3)
    assert "marigold-normals" in provenance["normal"]


def test_lite_normal_still_derives_from_depth(monkeypatch):
    import amvfx.backends as backends

    class StubDepth:
        def __init__(self, device="auto", size=0):
            self.device_info = {"provider": "CPUExecutionProvider"}

        def raw_depth(self, frame):
            return np.linspace(0, 1, frame.shape[1],
                               dtype=np.float32)[None, :].repeat(
                                   frame.shape[0], axis=0)
    monkeypatch.setattr(backends, "DepthAnythingOnnx", StubDepth)
    frames = [np.zeros((8, 8, 3), np.float32)]
    results, provenance = pipeline.generate(
        frames, profile="lite", passes=["normal"])
    assert results[0]["normal"].shape == (8, 8, 3)
    assert "derived" in provenance["normal"]


def test_preflight_onnx_check_matches_depth_stage(tmp_path,
                                                   monkeypatch):
    src = _still(tmp_path / "in.png")
    monkeypatch.setattr(
        preflight, "_dep_missing",
        lambda name: name in ("onnxruntime", "huggingface_hub"))
    gpu = preflight.check_generate(src, str(tmp_path / "o1"),
                                   profile="gpu", passes=["normal"])
    assert not any("onnxruntime" in e for e in gpu["errors"]), gpu
    lite = preflight.check_generate(src, str(tmp_path / "o2"),
                                    profile="lite", passes=["normal"])
    assert any("onnxruntime is not installed" in e
               for e in lite["errors"])
    gpu_depth = preflight.check_generate(
        src, str(tmp_path / "o3"), profile="gpu",
        passes=["normal", "depth"])
    assert any("onnxruntime is not installed" in e
               for e in gpu_depth["errors"])


# ---- 5. output_module strict bool + stored invalid combo -------------

@pytest.mark.parametrize("bad", ["false", "true", 0, 1, "yes"])
def test_exr_companion_strict_bool(bad):
    with pytest.raises(ValueError, match="exr_companion must be"):
        om.resolve("clip.mp4", exr_companion=bad)
    with pytest.raises(ValueError, match="export_exr must be"):
        om.resolve("clip.mp4", export_exr=bad)
    assert om.resolve("clip.mp4",
                      exr_companion=False)["exr_companion"] is False
    assert om.resolve("clip.mp4",
                      exr_companion=True)["exr_companion"] is True


def test_sequence_ignores_stored_invalid_video_combo():
    r = om.resolve("clip.mp4", output_mode="sequence",
                   video_container="mp4", video_codec="prores")
    assert r["mode"] == "sequence"
    assert any("ignored for sequence output" in w
               for w in r["warnings"]), r
    # Repaired to a valid pair for whenever video is chosen.
    assert om.validate_video_combo(r["video_container"],
                                   r["video_codec"]) == \
        (r["video_container"], r["video_codec"])
    r_exr = om.resolve("clip.mp4", output_mode="exr",
                       video_container="webm", video_codec="h264")
    assert r_exr["mode"] == "exr"
    assert any("ignored for exr output" in w for w in r_exr["warnings"])
    # A valid stored pair is preserved without a warning.
    ok = om.resolve("clip.mp4", output_mode="sequence",
                    video_container="mov", video_codec="prores")
    assert (ok["video_container"], ok["video_codec"]) == \
        ("mov", "prores")
    assert not any("ignored" in w for w in ok["warnings"])


def test_video_mode_still_validates_combo():
    with pytest.raises(ValueError, match="cannot go in"):
        om.resolve("clip.mp4", output_mode="video",
                   video_container="mp4", video_codec="prores")


# ---- 6. export progress + cancel -------------------------------------

def _export_events(events):
    return [(m, f) for m, f in events
            if m.startswith("Exporting") or m.startswith("Encoding")
            or m.startswith("Encoded")]


def test_sequence_export_progress_per_frame_monotonic(tmp_path):
    src = _video(tmp_path / "clip.mp4", frames=3)
    events = []
    pipeline.run(src, str(tmp_path / "out"), passes=["source"],
                 progress=lambda m, f=None: events.append((m, f)))
    export = _export_events(events)
    frames = [m for m, _ in export if "source sequence — frame" in m]
    assert frames == [f"Exporting source sequence — frame {i}/3"
                      for i in (1, 2, 3)]
    fracs = [f for _, f in export if f is not None]
    assert fracs == sorted(fracs)
    assert fracs[0] >= 0.95 and fracs[-1] <= 0.97
    assert fracs[-1] > fracs[0]


def test_sequence_export_cancel_checked_per_frame(tmp_path):
    src = _video(tmp_path / "clip.mp4", frames=3)
    out = tmp_path / "out"
    event = threading.Event()

    def progress(msg, fraction=None):
        if "source sequence — frame 1/3" in msg:
            event.set()
    with pytest.raises(pipeline.CancelledError, match="exporting"):
        pipeline.run(src, str(out), passes=["source"],
                     progress=progress, cancel_event=event)
    assert not (out / "manifest.json").exists()


def test_video_temp_export_progress_and_cancel(tmp_path, monkeypatch):
    src = _video(tmp_path / "clip.mp4", frames=2)
    encoded = []

    def fake_encode(seq_dir, out_path, fps, container, codec, crf,
                    preset="medium", **kwargs):
        encoded.append(sorted(os.listdir(seq_dir)))
        with open(out_path, "wb") as f:
            f.write(b"movie")
        return True
    monkeypatch.setattr(pipeline.io_utils, "encode_video", fake_encode)
    events = []
    pipeline.run(src, str(tmp_path / "out"), passes=["source"],
                 output_mode="video",
                 progress=lambda m, f=None: events.append((m, f)))
    export = _export_events(events)
    frames = [m for m, _ in export if "video frames — frame" in m]
    assert frames == [f"Exporting source video frames — frame {i}/2"
                      for i in (1, 2)]
    fracs = [f for _, f in export if f is not None]
    assert fracs == sorted(fracs) and fracs[0] >= 0.95
    assert encoded == [["frame_0000.png", "frame_0001.png"]]

    # Cancel during temp-frame export stops before the next frame
    # and before any encode.
    encoded.clear()
    event = threading.Event()

    def progress(msg, fraction=None):
        if "video frames — frame 1/2" in msg:
            event.set()
    with pytest.raises(pipeline.CancelledError, match="exporting"):
        pipeline.run(src, str(tmp_path / "out2"), passes=["source"],
                     output_mode="video", progress=progress,
                     cancel_event=event)
    assert encoded == []
    assert not (tmp_path / "out2" / "manifest.json").exists()


def test_exr_export_progress_and_cancel(tmp_path, monkeypatch):
    src = _video(tmp_path / "clip.mp4", frames=2)
    written = []

    def fake_exr(path, passes, **kwargs):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(b"exr")
        written.append(os.path.basename(path))
    monkeypatch.setattr(pipeline.io_utils, "has_exr", lambda: True)
    monkeypatch.setattr(pipeline.io_utils, "write_multilayer_exr",
                        fake_exr)
    events = []
    pipeline.run(src, str(tmp_path / "out"), passes=["source"],
                 output_mode="exr",
                 progress=lambda m, f=None: events.append((m, f)))
    export = _export_events(events)
    frames = [m for m, _ in export if m.startswith("Exporting EXR")]
    assert frames == [f"Exporting EXR — frame {i}/2" for i in (1, 2)]
    fracs = [f for _, f in export if f is not None]
    assert fracs == sorted(fracs) and fracs[0] >= 0.95
    assert written == ["frame_0000.exr", "frame_0001.exr"]

    written.clear()
    event = threading.Event()

    def progress(msg, fraction=None):
        if "Exporting EXR — frame 1/2" in msg:
            event.set()
    with pytest.raises(pipeline.CancelledError, match="exporting EXR"):
        pipeline.run(src, str(tmp_path / "out2"), passes=["source"],
                     output_mode="exr", progress=progress,
                     cancel_event=event)
    assert written == ["frame_0000.exr"]
    assert not (tmp_path / "out2" / "manifest.json").exists()
