"""Batch C truth fixes.

1. NormalCrafter: availability fail-fast (preflight + run), trimmed
   range honoured via a staged clip, output staged in temp (never
   the live job folder), exact frame-count match required for the
   full-replacement provenance claim.
2. Resume validity: first/last sequence frames decode-checked
   against the manifest resolution; extra stale managed frames
   beyond the manifest count are a resume miss naming them.
3. BiRefNet prep is aspect-preserving (letterbox pad + crop), not
   squash; upscale interpolation is linear; probability/logit
   handling documented and pinned.
4. ONNX session cache checked before hf_hub_download; cached entry
   carries actual providers/fallback; GPU-init failure remembered
   per process.
5. Preflight disk estimate from output resolution/mode/format/EXR
   companion/staging; RAM estimate warning.
6. extract_frames progress + cancel; decoded-count shortfall
   warned in decode info.
7. Input fidelity: embedded alpha / EXIF orientation (applied) /
   HDR-10bit / audio probed and warned.
8. Publish: stale Fusion/Nuke layouts managed/removed on
   overwrite; undeletable stale files surfaced as warnings.
9. Alpha temporal smoothing resets on scene cuts, recorded in
   provenance.
10. Manifest provenance: app version + fixed/recorded Marigold
    seed (seeded generator, guarded).
"""
import json
import os
import sys
import types

import numpy as np
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))

from amvfx import __version__, backends, io_utils, output_module
from amvfx import pipeline, preflight


# ---------------------------------------------------------- 1. NC

def test_normalcrafter_preflight_fails_fast(tmp_path, monkeypatch):
    src = tmp_path / "clip.mp4"
    src.write_bytes(b"not a video")
    monkeypatch.setenv("NORMALCRAFTER_HOME",
                       str(tmp_path / "no_clone_here"))
    report = preflight.check_generate(
        str(src), str(tmp_path / "out"), passes=["source", "normal"],
        normal_backend="normalcrafter")
    assert report["ok"] is False
    assert any("NormalCrafter clone not found" in e
               for e in report["errors"])
    assert report["info"]["normalcrafter_available"] is False


def test_normalcrafter_run_fails_before_decode(tmp_path, monkeypatch):
    monkeypatch.setenv("NORMALCRAFTER_HOME",
                       str(tmp_path / "no_clone_here"))

    def boom(*a, **k):
        raise AssertionError("decode/generate must not run")
    monkeypatch.setattr(pipeline.io_utils, "extract_frames", boom)
    monkeypatch.setattr(pipeline, "generate", boom)
    with pytest.raises(RuntimeError, match="NormalCrafter"):
        pipeline.run(str(tmp_path / "clip.mp4"),
                     str(tmp_path / "out"),
                     passes=["source", "normal"],
                     normal_backend="normalcrafter")


class _FakeNC:
    """Writes `count` normal PNGs into the work dir it is given."""

    def __init__(self, count):
        self.count = count
        self.seen_video = None
        self.seen_work = None

    def normals_for_video(self, video_path, work_dir, max_res=512):
        import cv2
        self.seen_video = video_path
        self.seen_work = work_dir
        self.video_existed = os.path.isfile(video_path)
        # Count frames in the staged clip NC was handed.
        cap = cv2.VideoCapture(video_path)
        n = 0
        while True:
            ok, _f = cap.read()
            if not ok:
                break
            n += 1
        cap.release()
        self.clip_frames = n
        out = os.path.join(work_dir, "nc_out")
        os.makedirs(out, exist_ok=True)
        pngs = []
        for i in range(self.count):
            path = os.path.join(out, f"frame_{i:04d}.png")
            cv2.imwrite(path, np.full((8, 8, 3), 200, np.uint8))
            pngs.append(path)
        return pngs


def _nc_job(n=3):
    frames = [np.full((8, 8, 3), 0.5, np.float32) for _ in range(n)]
    per_frame = [{"normal": np.zeros((8, 8, 3), np.float32)}
                 for _ in range(n)]
    return frames, per_frame


def test_normalcrafter_trimmed_staged_exact_count():
    frames, per_frame = _nc_job(3)
    fake = _FakeNC(3)
    msgs = []
    prov = pipeline._apply_normalcrafter(
        per_frame, frames, "/original/full_clip.mp4", 24.0,
        trimmed=True, backend=fake,
        progress=lambda m, f=None: msgs.append(m),
        fallback_provenance="derived fallback")
    # Trim honoured: NC saw a staged clip of exactly the 3 job
    # frames, not the original file; work dir is a temp staging
    # folder, not a job folder.
    assert fake.seen_video != "/original/full_clip.mp4"
    assert fake.video_existed and fake.clip_frames == 3
    assert "amvfx_normalcrafter_" in fake.seen_work
    assert "temporally consistent" in prov
    assert all(d["normal"].mean() > 0.7 for d in per_frame)


@pytest.mark.parametrize("count", [2, 5])
def test_normalcrafter_count_mismatch_never_full_claim(count):
    frames, per_frame = _nc_job(3)
    fake = _FakeNC(count)
    msgs = []
    prov = pipeline._apply_normalcrafter(
        per_frame, frames, "/original/full_clip.mp4", 24.0,
        trimmed=True, backend=fake,
        progress=lambda m, f=None: msgs.append(m),
        fallback_provenance="derived fallback")
    assert "temporally consistent video normals" not in prov
    assert f"produced {count}" in prov
    assert any("frame-count mismatch" in m for m in msgs)


def test_normalcrafter_backend_fresh_staging_dir(tmp_path,
                                                 monkeypatch):
    backend = backends.NormalCrafterBackend(home=str(tmp_path))
    (tmp_path / "run.py").write_text("")
    monkeypatch.setattr(backend, "availability_reason",
                        lambda: None)
    work = tmp_path / "work"
    work.mkdir()
    stale = work / "normalcrafter_out"
    stale.mkdir()
    (stale / "frame_9999.png").write_bytes(b"stale")
    seen = {}

    def fake_run(cmd, cwd=None, capture_output=None, text=None):
        save = cmd[cmd.index("--save-path") + 1]
        seen["save"] = save
        import cv2
        cv2.imwrite(os.path.join(save, "frame_0000.png"),
                    np.zeros((4, 4, 3), np.uint8))
        return types.SimpleNamespace(returncode=0, stderr="")
    monkeypatch.setattr("subprocess.run", fake_run)
    pngs = backend.normals_for_video("clip.mp4", str(work))
    assert len(pngs) == 1 and "frame_9999" not in pngs[0]
    assert seen["save"] != str(stale)


# ------------------------------------------------------- 2. resume

def _resume_job(tmp_path, frames=2, resolution=(8, 6)):
    out = str(tmp_path / "job")
    fp = {"input": {"name": "c.mp4", "size": 1, "mtime_ns": 2},
          "passes": ["source", "alpha"], "output_mode": "sequence",
          "image_format": "png", "exr_companion": False,
          "video_container": "mp4", "max_frames": 0,
          "start_frame": 0, "end_frame": 0}
    manifest = {"frames": frames, "passes": ["source", "alpha"],
                "request": fp, "resolution": list(resolution),
                "exports": {"output_mode": "sequence",
                            "image_format": "png",
                            "multilayer_exr": False,
                            "video_files": []}}
    os.makedirs(out, exist_ok=True)
    json.dump(manifest, open(os.path.join(out, "manifest.json"), "w"))
    import cv2
    for p in ("source", "alpha"):
        os.makedirs(os.path.join(out, p), exist_ok=True)
        for i in range(frames):
            cv2.imwrite(os.path.join(out, p, f"frame_{i:04d}.png"),
                        np.zeros((resolution[1], resolution[0], 3),
                                 np.uint8))
    return out, fp


def test_resume_hit_with_valid_frames(tmp_path):
    out, fp = _resume_job(tmp_path)
    hit, _reason = pipeline.check_resume(out, fp)
    assert hit is not None


def test_resume_corrupt_last_frame_is_miss_naming_it(tmp_path):
    out, fp = _resume_job(tmp_path)
    with open(os.path.join(out, "alpha", "frame_0001.png"),
              "wb") as f:
        f.write(b"not a png at all, but non-empty")
    hit, reason = pipeline.check_resume(out, fp)
    assert hit is None
    assert "alpha/frame_0001.png" in reason
    assert "corrupt" in reason


def test_resume_wrong_dimension_first_frame_is_miss(tmp_path):
    out, fp = _resume_job(tmp_path)
    import cv2
    cv2.imwrite(os.path.join(out, "source", "frame_0000.png"),
                np.zeros((4, 4, 3), np.uint8))
    hit, reason = pipeline.check_resume(out, fp)
    assert hit is None
    assert "source/frame_0000.png" in reason and "4x4" in reason


def test_resume_extra_stale_frames_beyond_count_is_miss(tmp_path):
    out, fp = _resume_job(tmp_path, frames=2)
    import cv2
    cv2.imwrite(os.path.join(out, "alpha", "frame_0002.png"),
                np.zeros((6, 8, 3), np.uint8))
    hit, reason = pipeline.check_resume(out, fp)
    assert hit is None
    assert "stale" in reason and "frame_0002" in reason


# ----------------------------------------------------- 3. BiRefNet

class _CaptureSess:
    def __init__(self, out_value=0.25):
        self.out_value = out_value
        self.seen = None

    def run(self, _outputs, inputs):
        self.seen = list(inputs.values())[0]
        _n, _c, h, w = self.seen.shape
        return [np.full((1, 1, h, w), self.out_value, np.float32)]


def _birefnet(sess, size=(8, 8)):
    obj = backends.BiRefNetOnnx.__new__(backends.BiRefNetOnnx)
    obj.sess = sess
    obj.in_name = "input"
    obj.size = size
    return obj


def test_birefnet_letterbox_not_squash():
    sess = _CaptureSess()
    frame = np.full((4, 8, 3), 0.5, np.float32)  # h=4, w=8
    alpha = _birefnet(sess).alpha(frame)
    assert alpha.shape == (4, 8)
    x = sess.seen[0]  # (3, 8, 8)
    # Picture occupies rows 2..5; pad rows are ImageNet-mean -> 0
    # after normalisation. A squash would fill every row.
    assert np.allclose(x[:, :2, :], 0.0, atol=1e-6)
    assert np.allclose(x[:, 6:, :], 0.0, atol=1e-6)
    assert not np.allclose(x[:, 2:6, :], 0.0, atol=1e-3)


def test_birefnet_crop_maps_output_to_picture():
    class GradientSess:
        def run(self, _o, inputs):
            h = list(inputs.values())[0].shape[2]
            grad = np.linspace(0, 1, h, dtype=np.float32)
            return [np.broadcast_to(
                grad[None, None, :, None], (1, 1, h, h)).copy()]
    frame = np.zeros((4, 8, 3), np.float32)
    alpha = _birefnet(GradientSess()).alpha(frame)
    # Cropped rows are model rows 2..5 of 0..1 gradient, not the
    # full 0..1 range a squash/crop-less resize would produce.
    assert alpha.min() > 0.2 and alpha.max() < 0.8


def test_birefnet_probability_vs_logits():
    frame = np.zeros((8, 8, 3), np.float32)
    prob = _birefnet(_CaptureSess(0.25)).alpha(frame)
    assert np.allclose(prob, 0.25, atol=1e-6)  # no sigmoid squash
    logits = _birefnet(_CaptureSess(2.0)).alpha(frame)
    assert np.allclose(logits, 1 / (1 + np.exp(-2.0)), atol=1e-5)


def test_upscale_interpolation_is_linear():
    import cv2
    assert backends._resize_interp((4, 4), (8, 8)) == cv2.INTER_LINEAR
    assert backends._resize_interp((8, 8), (4, 4)) == cv2.INTER_AREA


# ---------------------------------------------------- 4. ONNX cache

class _FakeOpts:
    pass


class _FakeOrtSess:
    attempts = []

    def __init__(self, path, sess_options=None, providers=None):
        _FakeOrtSess.attempts.append(list(providers or []))
        if providers and providers[0] != "CPUExecutionProvider":
            raise RuntimeError("CUDA driver mismatch")
        self._providers = providers

    def get_providers(self):
        return self._providers


def _fake_onnx_env(monkeypatch, downloads):
    fake_ort = types.SimpleNamespace(
        SessionOptions=_FakeOpts,
        ExecutionMode=types.SimpleNamespace(ORT_SEQUENTIAL=1),
        InferenceSession=_FakeOrtSess,
        get_available_providers=lambda: ["CUDAExecutionProvider",
                                         "CPUExecutionProvider"])

    def fake_download(repo, fn):
        downloads.append((repo, fn))
        return "/tmp/fake.onnx"
    monkeypatch.setitem(sys.modules, "onnxruntime", fake_ort)
    monkeypatch.setitem(
        sys.modules, "huggingface_hub",
        types.SimpleNamespace(hf_hub_download=fake_download))
    _FakeOrtSess.attempts = []
    backends.clear_session_cache()


def test_onnx_cache_before_download_and_gpu_failure_remembered(
        monkeypatch):
    downloads = []
    _fake_onnx_env(monkeypatch, downloads)
    try:
        sess1, info1 = backends._onnx_session(
            "repo/x", "onnx/model.onnx", device="gpu")
        assert not info1["is_gpu"]
        assert "fell back to CPU" in info1["fallback_reason"]
        assert info1["session_providers"] == ["CPUExecutionProvider"]
        n_downloads = len(downloads)
        n_attempts = len(_FakeOrtSess.attempts)
        # Second job: no download, no GPU retry, cached info still
        # truthfully reports CPU + the fallback reason.
        sess2, info2 = backends._onnx_session(
            "repo/x", "onnx/model.onnx", device="gpu")
        assert sess2 is sess1
        assert len(downloads) == n_downloads
        assert len(_FakeOrtSess.attempts) == n_attempts
        assert info2["provider"] == "CPUExecutionProvider"
        assert "fell back to CPU" in info2["fallback_reason"]
        # Filename-unknown call also hits the cache pre-download.
        sess3, _ = backends._onnx_session("repo/x", device="gpu")
        assert sess3 is sess1
        assert len(downloads) == n_downloads
    finally:
        backends.clear_session_cache()


# ---------------------------------------------------- 5. estimates

def test_disk_estimate_mode_format_exr_staging():
    passes = ["source", "alpha", "depth", "normal"]
    seq_png = preflight.estimate_output_bytes(
        100, 1920, 1080, passes,
        output={"mode": "sequence", "image_format": "png"})
    seq_jpeg = preflight.estimate_output_bytes(
        100, 1920, 1080, passes,
        output={"mode": "sequence", "image_format": "jpeg"})
    seq_tiff = preflight.estimate_output_bytes(
        100, 1920, 1080, passes,
        output={"mode": "sequence", "image_format": "tiff"})
    assert seq_jpeg["final_bytes"] < seq_png["final_bytes"] \
        < seq_tiff["final_bytes"]
    with_exr = preflight.estimate_output_bytes(
        100, 1920, 1080, passes,
        output={"mode": "sequence", "image_format": "png",
                "exr_companion": True})
    assert with_exr["final_bytes"] > seq_png["final_bytes"]
    assert with_exr["exr"] is True
    video = preflight.estimate_output_bytes(
        100, 1920, 1080, passes,
        output={"mode": "video", "video_codec": "h264"})
    assert video["staging_bytes"] > 0  # temp PNG sequences
    assert video["peak_bytes"] > video["final_bytes"]
    overwrite = preflight.estimate_output_bytes(
        100, 1920, 1080, passes,
        output={"mode": "sequence", "image_format": "png"},
        previous_job=True)
    assert overwrite["peak_bytes"] >= 2 * seq_png["final_bytes"] - 2
    # Output resolution drives it (max_width downscale shrinks).
    small = preflight.estimate_output_bytes(
        100, 640, 360, passes,
        output={"mode": "sequence", "image_format": "png"})
    assert small["final_bytes"] < seq_png["final_bytes"] / 4


def test_ram_estimate_and_warning():
    est = preflight.estimate_output_bytes(
        1000, 3840, 2160, ["source", "alpha", "depth", "normal"],
        output={"mode": "sequence", "image_format": "png"})
    assert est["ram_bytes"] > 1000 * 3840 * 2160 * 12
    warn = preflight._ram_warning(est["ram_bytes"],
                                  total=16 * 10**9,
                                  available=8 * 10**9)
    assert warn and "memory" in warn and "trim frames" in warn
    assert preflight._ram_warning(10**6, total=16 * 10**9,
                                  available=8 * 10**9) is None


def test_preflight_reports_estimates(tmp_path):
    import cv2
    src = str(tmp_path / "still.png")
    cv2.imwrite(src, np.zeros((48, 64, 3), np.uint8))
    report = preflight.check_generate(
        src, str(tmp_path / "out"), passes=["source", "alpha"],
        alpha_backend="chroma",
        output={"mode": "sequence", "image_format": "tiff",
                "exr_companion": True})
    info = report["info"]
    assert info["output_estimate"]["exr"] is True
    assert info["output_estimate_bytes"] == \
        info["output_estimate"]["peak_bytes"]
    assert info["ram_estimate_bytes"] > 0


# ------------------------------------------- 6. extract_frames

class _FakeCap:
    def __init__(self, frames, fps=30.0, count=0):
        self._frames = list(frames)
        self._fps = fps
        self._count = count

    def isOpened(self):
        return True

    def get(self, prop):
        import cv2
        if prop == cv2.CAP_PROP_FPS:
            return self._fps
        if prop == cv2.CAP_PROP_FRAME_COUNT:
            return self._count
        return 0

    def read(self):
        if not self._frames:
            return False, None
        return True, self._frames.pop(0)

    def release(self):
        pass


def _fake_video(monkeypatch, frames, count=0):
    import cv2
    monkeypatch.setattr(
        cv2, "VideoCapture",
        lambda path: _FakeCap(frames, count=count))


def test_extract_frames_progress_and_shortfall(monkeypatch):
    frames = [np.zeros((8, 8, 3), np.uint8) for _ in range(3)]
    _fake_video(monkeypatch, frames, count=10)
    info, seen = {}, []
    out, _fps = io_utils.extract_frames(
        "clip.mp4", info=info,
        progress=lambda m, f=None: seen.append((m, f)))
    assert len(out) == 3
    assert seen and "Decoding" in seen[-1][0]
    assert info["frames_expected"] == 10
    assert info["frames_decoded"] == 3
    assert info["frame_shortfall"] == 7
    assert any("7 short" in w for w in info["warnings"])


def test_extract_frames_cancel(monkeypatch):
    frames = [np.zeros((8, 8, 3), np.uint8) for _ in range(5)]
    _fake_video(monkeypatch, frames, count=5)
    calls = {"n": 0}

    def cancel():
        calls["n"] += 1
        return calls["n"] > 2
    with pytest.raises(io_utils.DecodeCancelled):
        io_utils.extract_frames("clip.mp4", cancel_event=cancel)


def test_extract_frames_no_shortfall_when_trimmed(monkeypatch):
    frames = [np.zeros((8, 8, 3), np.uint8) for _ in range(10)]
    _fake_video(monkeypatch, frames, count=10)
    info = {}
    out, _ = io_utils.extract_frames(
        "clip.mp4", start_frame=2, end_frame=5, info=info)
    assert len(out) == 3
    assert info["frame_shortfall"] == 0
    assert info["warnings"] == []


# ---------------------------------------------------- 7. fidelity

def test_exif_orientation_applied_and_probed(tmp_path):
    from PIL import Image
    img = Image.new("RGB", (40, 20), (255, 0, 0))
    exif = Image.Exif()
    exif[274] = 6  # displayed rotated: 20 wide, 40 tall
    path = str(tmp_path / "phone.jpg")
    img.save(path, exif=exif)
    probe = io_utils.probe_image(path)
    assert probe["exif_orientation"] == 6
    assert (probe["width"], probe["height"]) == (20, 40)
    assert io_utils.load_image(path).shape == (40, 20, 3)
    report = preflight.check_generate(
        path, str(tmp_path / "out"), passes=["source"],
        alpha_backend="chroma")
    assert any("EXIF orientation 6 applied" in w
               for w in report["warnings"])


def test_embedded_alpha_probed_and_warned(tmp_path):
    import cv2
    rgba = np.zeros((10, 12, 4), np.uint8)
    rgba[..., :3] = 200
    rgba[..., 3] = 128
    path = str(tmp_path / "cutout.png")
    cv2.imwrite(path, rgba)
    probe = io_utils.probe_image(path)
    assert probe["has_alpha"] and probe["alpha_nonopaque"]
    report = preflight.check_generate(
        path, str(tmp_path / "out"), passes=["source", "alpha"],
        alpha_backend="chroma")
    assert any("embedded alpha" in w for w in report["warnings"])
    # Fully opaque alpha channel: present but nothing is lost.
    rgba[..., 3] = 255
    cv2.imwrite(path, rgba)
    assert io_utils.probe_image(path)["alpha_nonopaque"] is False


def test_video_fidelity_audio_hdr_alpha(tmp_path):
    import shutil
    import subprocess
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("ffmpeg/ffprobe not available")
    clip = str(tmp_path / "hdr_audio.mp4")
    subprocess.run(
        ["ffmpeg", "-y", "-f", "lavfi", "-i",
         "testsrc=size=64x48:rate=10:duration=0.3",
         "-f", "lavfi", "-i", "sine=frequency=440:duration=0.3",
         "-c:v", "libx265", "-pix_fmt", "yuv420p10le",
         "-color_primaries", "bt2020", "-color_trc", "smpte2084",
         "-colorspace", "bt2020nc",
         "-x265-params",
         "hdr-opt=1:repeat-headers=1:colorprim=bt2020:"
         "transfer=smpte2084:colormatrix=bt2020nc",
         "-c:a", "aac", "-shortest",
         clip], capture_output=True, check=True)
    fidelity = io_utils.probe_video_fidelity(clip)
    assert fidelity["probed"] is True
    assert fidelity["has_audio"] is True
    assert fidelity["bit_depth"] == 10
    assert fidelity["hdr_transfer"] == "smpte2084"
    assert any("audio track" in w for w in fidelity["warnings"])
    assert any("8-bit SDR" in w for w in fidelity["warnings"])
    report = preflight.check_generate(
        clip, str(tmp_path / "out"), passes=["source"],
        alpha_backend="chroma")
    assert any("audio track" in w for w in report["warnings"])


# ----------------------------------------------------- 8. publish

def test_stale_layout_files_managed_and_removed(tmp_path):
    out = str(tmp_path / "job")
    os.makedirs(out)
    for name in ("AMVFX_Fusion.setting", "AMVFX_Nuke.nk",
                 "manifest.json", "keepme.txt"):
        with open(os.path.join(out, name), "w") as f:
            f.write("old")
    existing = output_module.existing_managed_outputs(
        out, pipeline.ALL_PASSES)
    assert "AMVFX_Fusion.setting" in existing
    assert "AMVFX_Nuke.nk" in existing
    removed = output_module.clean_managed_outputs(
        out, pipeline.ALL_PASSES)
    assert "AMVFX_Fusion.setting" in removed
    assert not os.path.exists(os.path.join(out, "AMVFX_Nuke.nk"))
    assert os.path.isfile(os.path.join(out, "keepme.txt"))


def test_undeletable_stale_file_surfaced_as_warning(tmp_path,
                                                    monkeypatch):
    out = str(tmp_path / "job")
    os.makedirs(out)
    for name in ("AMVFX_Nuke.nk", "manifest.json"):
        with open(os.path.join(out, name), "w") as f:
            f.write("old")
    real_unlink = os.unlink

    def locked(path):
        if str(path).endswith("AMVFX_Nuke.nk"):
            raise PermissionError("file in use by Nuke")
        return real_unlink(path)
    monkeypatch.setattr(output_module.os, "unlink", locked)
    warnings = []
    removed = output_module.clean_managed_outputs(
        out, pipeline.ALL_PASSES, warnings=warnings)
    assert "manifest.json" in removed
    assert any("AMVFX_Nuke.nk" in w and "could not remove" in w
               for w in warnings)


# ---------------------------------------------- 9. scene-cut alpha

def test_alpha_smoothing_resets_on_scene_cut():
    alphas = [np.full((4, 4), v, np.float32)
              for v in (1.0, 1.0, 0.0, 0.0)]
    frames = [np.zeros((4, 4, 3), np.float32),
              np.zeros((4, 4, 3), np.float32),
              np.ones((4, 4, 3), np.float32),   # hard cut
              np.ones((4, 4, 3), np.float32)]
    info = {}
    out = pipeline._smooth_alpha(alphas, frames=frames, info=info)
    assert info["scene_cuts"] == [2]
    # First frame of the new shot is NOT blended with the old
    # shot's matte (would be 0.35 without the reset).
    assert float(out[2].mean()) == pytest.approx(0.0)
    # Within-shot smoothing still applies.
    assert float(out[1].mean()) == pytest.approx(1.0)


def test_alpha_temporal_provenance_recorded():
    frames = [np.zeros((8, 8, 3), np.float32),
              np.ones((8, 8, 3), np.float32)]
    for f in frames:
        f[:, :, 1] = 0.9  # green screen both shots
    frames[1][:, :, 0] = 1.0
    frames[1][:, :, 2] = 1.0
    _per, prov = pipeline.generate(
        frames, passes=["source", "alpha"],
        alpha_backend="chroma")
    assert "scene cuts" in prov["alpha"]
    assert "alpha_temporal" in prov
    assert prov["alpha_temporal"]["scene_cut_threshold"] == \
        pipeline.ALPHA_SCENE_CUT_THRESHOLD


# ------------------------------------------- 10. version + seed

def test_manifest_app_version_and_marigold_seed(tmp_path):
    import cv2
    src = str(tmp_path / "still.png")
    img = np.zeros((16, 16, 3), np.uint8)
    img[:, :, 1] = 230
    cv2.imwrite(src, img)
    manifest = pipeline.run(
        src, str(tmp_path / "out"), passes=["source", "alpha"],
        alpha_backend="chroma")
    assert manifest["app_version"] == __version__
    assert manifest["marigold_seed"] is None  # lite: no Marigold
    on_disk = json.load(open(os.path.join(
        str(tmp_path / "out"), "manifest.json")))
    assert on_disk["app_version"] == __version__


def test_marigold_seed_fixed_and_generator_seeded():
    backend = backends.MarigoldBackend.__new__(
        backends.MarigoldBackend)
    backend.device = "cpu"
    backend.seed = backends.MARIGOLD_SEED
    import torch
    backend.torch = torch
    gen1 = backend._generator()
    gen2 = backend._generator()
    assert gen1 is not None and gen2 is not None
    assert torch.rand(4, generator=gen1).tolist() == \
        torch.rand(4, generator=gen2).tolist()
    # Guarded: a broken torch/device yields None, never a crash.
    backend.torch = types.SimpleNamespace(
        Generator=lambda device=None: (_ for _ in ()).throw(
            RuntimeError("no generator")))
    assert backend._generator() is None


def test_marigold_pipe_receives_seeded_generator():
    backend = backends.MarigoldBackend.__new__(
        backends.MarigoldBackend)
    backend.device = "cpu"
    backend.seed = backends.MARIGOLD_SEED
    import torch
    backend.torch = torch
    seen = {}

    def pipe(img, num_inference_steps=None, ensemble_size=None,
             processing_resolution=None, generator=None):
        seen["generator"] = generator
        return "out"
    assert backend._call_pipe(pipe, "img", 4, 512) == "out"
    assert seen["generator"] is not None
    assert seen["generator"].initial_seed() == backends.MARIGOLD_SEED
