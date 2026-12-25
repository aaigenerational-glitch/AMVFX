"""v0.238.0: DirectML/FP16 provider truth + Suggest trim sampling.

Provider preference (auto/cuda/directml/coreml/cpu) is honoured in
ONNX session creation with the fallback named; FP16 applies only
where the provider can do it (CoreML low-precision option,
CUDA/DirectML in-memory FP16 graph) and retries FP32 named; the
benchmark report carries provider + precision. Suggest samples
inside the trim range, checks every seek, and never double-counts
overlapping windows on short clips. All provider lists are fakes:
this VM has no GPU, real DirectML/CUDA/CoreML execution still needs
John's machine.
"""
import os
import sys
import types

import numpy as np
import pytest

from amvfx import backends, devices, suggest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ALL_GPU = ["CUDAExecutionProvider", "DmlExecutionProvider",
           "CoreMLExecutionProvider", "CPUExecutionProvider"]


def _read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


# ---------------------------------------------------------- selection

def test_preference_honoured_over_auto_order():
    providers, info = devices.select_onnx_providers(
        "auto", available=ALL_GPU, provider_preference="directml")
    assert providers == ["DmlExecutionProvider",
                         "CPUExecutionProvider"]
    assert info["device"] == "directml" and info["is_gpu"]
    assert info["fallback_reason"] is None
    providers, info = devices.select_onnx_providers(
        "gpu", available=ALL_GPU, provider_preference="coreml")
    assert providers[0] == "CoreMLExecutionProvider"
    assert info["fallback_reason"] is None


def test_preference_unavailable_falls_back_named():
    providers, info = devices.select_onnx_providers(
        "auto",
        available=["CUDAExecutionProvider", "CPUExecutionProvider"],
        provider_preference="directml")
    assert providers[0] == "CUDAExecutionProvider"
    assert "directml" in info["fallback_reason"]
    assert "DmlExecutionProvider" in info["fallback_reason"]
    assert "fell back to CUDAExecutionProvider" \
        in info["fallback_reason"]
    assert "onnxruntime-directml" in info["fallback_reason"]
    # No GPU at all: CPU, preference + fix named.
    providers, info = devices.select_onnx_providers(
        "auto", available=["CPUExecutionProvider"],
        provider_preference="cuda")
    assert providers == ["CPUExecutionProvider"]
    assert not info["is_gpu"]
    assert "cuda" in info["fallback_reason"]
    assert "onnxruntime-gpu" in info["fallback_reason"]


def test_preference_cpu_and_device_cpu_master_switch():
    providers, info = devices.select_onnx_providers(
        "gpu", available=ALL_GPU, provider_preference="cpu")
    assert providers == ["CPUExecutionProvider"]
    assert "preference cpu" in info["fallback_reason"]
    providers, info = devices.select_onnx_providers(
        "cpu", available=ALL_GPU, provider_preference="directml")
    assert providers == ["CPUExecutionProvider"]
    assert "overridden by device=cpu" in info["fallback_reason"]


def test_bad_preference_and_fp16_rejected():
    with pytest.raises(ValueError):
        devices.select_onnx_providers(
            "auto", available=ALL_GPU, provider_preference="tpu")
    with pytest.raises(ValueError):
        devices.select_onnx_providers(
            "auto", available=ALL_GPU, fp16="yes")
    assert devices.validate_provider_preference(" DirectML ") \
        == "directml"
    assert devices.validate_provider_preference(None) == "auto"


def test_fp16_plan_per_provider():
    plan = devices.fp16_plan("CoreMLExecutionProvider", True)
    assert plan["precision"] == "fp16" and plan["fp16_applied"]
    assert plan["fp16_mode"] == "provider-options"
    assert plan["provider_options"] == {
        "AllowLowPrecisionAccumulationOnGPU": "1"}
    for provider in ("CUDAExecutionProvider",
                     "DmlExecutionProvider"):
        plan = devices.fp16_plan(provider, True)
        assert plan["precision"] == "fp16"
        assert plan["fp16_mode"] == "graph-conversion"
        assert plan["provider_options"] == {}
    plan = devices.fp16_plan("CPUExecutionProvider", True)
    assert plan["precision"] == "fp32" and not plan["fp16_applied"]
    assert "no FP16 path" in plan["precision_fallback_reason"]
    plan = devices.fp16_plan("CUDAExecutionProvider", False)
    assert plan["precision"] == "fp32"
    assert plan["precision_requested"] == "fp32"
    assert plan["precision_fallback_reason"] is None


# ------------------------------------------------------- session fakes

class _FakeOpts:
    pass


def _fake_env(monkeypatch, available, fail=None):
    """Fake ORT + HF. fail(graph, spec) -> error string or None."""
    attempts = []

    class FakeSess:
        def __init__(self, graph, sess_options=None, providers=None):
            attempts.append((graph, list(providers or [])))
            reason = fail(graph, providers) if fail else None
            if reason:
                raise RuntimeError(reason)
            self._providers = [
                p[0] if isinstance(p, tuple) else p
                for p in (providers or [])]

        def get_providers(self):
            return list(self._providers)

    fake_ort = types.SimpleNamespace(
        SessionOptions=_FakeOpts,
        ExecutionMode=types.SimpleNamespace(ORT_SEQUENTIAL=1),
        GraphOptimizationLevel=types.SimpleNamespace(
            ORT_ENABLE_ALL=99),
        InferenceSession=FakeSess,
        get_available_providers=lambda: list(available))
    monkeypatch.setitem(sys.modules, "onnxruntime", fake_ort)
    monkeypatch.setitem(
        sys.modules, "huggingface_hub",
        types.SimpleNamespace(
            hf_hub_download=lambda repo, fn: "/tmp/fake.onnx"))
    backends.clear_session_cache()
    return attempts


def test_session_honours_directml_and_fp16_graph(monkeypatch):
    attempts = _fake_env(monkeypatch, ALL_GPU)
    monkeypatch.setattr(backends, "_convert_fp16_graph",
                        lambda path: b"fp16-graph")
    try:
        sess, info = backends._onnx_session(
            "repo/x", "onnx/model.onnx", device="auto",
            provider_preference="directml", fp16=True)
        assert sess.get_providers()[0] == "DmlExecutionProvider"
        assert info["provider"] == "DmlExecutionProvider"
        assert info["precision"] == "fp16" and info["fp16_applied"]
        assert info["graph_optimization"] == "ORT_ENABLE_ALL"
        assert attempts[0][0] == b"fp16-graph"
        # FP32 request must not reuse the FP16 session.
        sess2, info2 = backends._onnx_session(
            "repo/x", "onnx/model.onnx", device="auto",
            provider_preference="directml", fp16=False)
        assert sess2 is not sess
        assert info2["precision"] == "fp32"
        assert attempts[-1][0] == "/tmp/fake.onnx"
    finally:
        backends.clear_session_cache()


def test_session_coreml_fp16_provider_options(monkeypatch):
    attempts = _fake_env(monkeypatch, ALL_GPU)
    try:
        _sess, info = backends._onnx_session(
            "repo/x", "onnx/model.onnx",
            provider_preference="coreml", fp16=True)
        assert info["precision"] == "fp16"
        spec = attempts[0][1]
        assert spec[0] == ("CoreMLExecutionProvider",
                           {"AllowLowPrecisionAccumulationOnGPU":
                            "1"})
        assert spec[1] == "CPUExecutionProvider"
    finally:
        backends.clear_session_cache()


def test_fp16_failure_retries_fp32_same_provider(monkeypatch):
    def fail(graph, providers):
        if isinstance(graph, bytes):
            return "DML rejects fp16 op"
        return None
    attempts = _fake_env(monkeypatch, ALL_GPU, fail=fail)
    monkeypatch.setattr(backends, "_convert_fp16_graph",
                        lambda path: b"fp16-graph")
    try:
        sess, info = backends._onnx_session(
            "repo/x", "onnx/model.onnx",
            provider_preference="directml", fp16=True)
        # GPU kept, precision honestly FP32, reason named.
        assert sess.get_providers()[0] == "DmlExecutionProvider"
        assert info["precision"] == "fp32"
        assert not info["fp16_applied"]
        assert "FP16 session creation failed" \
            in info["precision_fallback_reason"]
        assert "retried FP32" in info["precision_fallback_reason"]
        assert len(attempts) == 2
        # Cached hit keeps the precision truth.
        _sess2, info2 = backends._onnx_session(
            "repo/x", "onnx/model.onnx",
            provider_preference="directml", fp16=True)
        assert info2["precision"] == "fp32"
        assert info2["precision_fallback_reason"]
    finally:
        backends.clear_session_cache()


def test_fp16_conversion_failure_named(monkeypatch):
    _fake_env(monkeypatch, ALL_GPU)

    def boom(path):
        raise ImportError("no onnx package")
    monkeypatch.setattr(backends, "_convert_fp16_graph", boom)
    try:
        sess, info = backends._onnx_session(
            "repo/x", "onnx/model.onnx",
            provider_preference="cuda", fp16=True)
        assert sess.get_providers()[0] == "CUDAExecutionProvider"
        assert info["precision"] == "fp32"
        assert "FP16 graph conversion failed" \
            in info["precision_fallback_reason"]
    finally:
        backends.clear_session_cache()


def test_gpu_failure_cpu_fallback_drops_fp16_named(monkeypatch):
    def fail(graph, providers):
        first = providers[0]
        name = first[0] if isinstance(first, tuple) else first
        return "driver mismatch" if name != "CPUExecutionProvider" \
            else None
    _fake_env(monkeypatch, ALL_GPU, fail=fail)
    monkeypatch.setattr(backends, "_convert_fp16_graph",
                        lambda path: b"fp16-graph")
    try:
        sess, info = backends._onnx_session(
            "repo/x", "onnx/model.onnx",
            provider_preference="directml", fp16=True)
        assert sess.get_providers() == ["CPUExecutionProvider"]
        assert "fell back to CPU" in info["fallback_reason"]
        assert info["precision"] == "fp32"
        assert "FP16 not applied" \
            in info["precision_fallback_reason"]
    finally:
        backends.clear_session_cache()


def test_preference_fallback_named_in_progress(monkeypatch):
    from amvfx import pipeline

    class FakeAlpha:
        def __init__(self, quality=False, device="auto", size=0,
                     provider_preference="auto", fp16=False):
            self.seen = (provider_preference, fp16)
            self.device_info = {
                "provider": "CUDAExecutionProvider",
                "precision": "fp32", "device": "cuda",
                "is_gpu": True, "requested": device,
                "provider_preference": provider_preference,
                "fallback_reason": "preference directml fell back",
                "precision_fallback_reason": None}

        def alpha(self, frame):
            return np.full(frame.shape[:2], 0.5, dtype=np.float32)

    monkeypatch.setattr(backends, "BiRefNetOnnx", FakeAlpha)
    frames = [np.full((8, 8, 3), 0.2 * i, dtype=np.float32)
              for i in range(2)]
    seen = []
    _results, provenance = pipeline.generate(
        frames, profile="lite", passes=["alpha"],
        onnx_provider="directml", onnx_fp16=True,
        progress=lambda m, f=None: seen.append(m))
    assert any("preference directml fell back" in m for m in seen)
    assert any("CUDAExecutionProvider, fp32" in m for m in seen)
    assert provenance["devices"]["provider_preference"] \
        == "directml"
    assert provenance["devices"]["precision_requested"] == "fp16"
    assert "CUDAExecutionProvider, fp32" in provenance["alpha"]


def test_fingerprint_records_provider_and_fp16(tmp_path):
    from amvfx import pipeline
    src = tmp_path / "clip.mp4"
    src.write_bytes(b"x")
    base = dict(profile="lite", passes=["alpha"],
                alpha_quality=False, marigold_steps=4,
                normal_format="opengl", normal_backend="auto",
                alpha_backend="birefnet", key_color="green",
                key_similarity=0.25, key_smoothness=0.15,
                max_frames=0, max_width=0, start_frame=0,
                end_frame=0, output_mode="sequence",
                exr_companion=False, image_format="png",
                video_container="mp4", video_codec="h264",
                video_crf=18, export_fps=0, device="auto")
    fp = pipeline.request_fingerprint(
        str(src), onnx_provider="directml", onnx_fp16=True, **base)
    assert fp["onnx_provider"] == "directml"
    assert fp["onnx_fp16"] is True
    # No ONNX stage: canonicalised away, no resume bust.
    fp2 = pipeline.request_fingerprint(
        str(src), onnx_provider="directml", onnx_fp16=True,
        **{**base, "passes": ["source"]})
    assert fp2["onnx_provider"] is None
    assert fp2["onnx_fp16"] is None


def test_settings_roundtrip_provider_fp16():
    from amvfx import settings
    out = settings.validate_settings(
        {"onnx_provider": "DirectML", "onnx_fp16": True})
    assert out["onnx_provider"] == "directml"
    assert out["onnx_fp16"] is True
    warnings = []
    out = settings.validate_settings(
        {"onnx_provider": "tpu", "onnx_fp16": "yes"}, warnings)
    assert out["onnx_provider"] == "auto"
    assert out["onnx_fp16"] is False
    assert len(warnings) == 2


def test_system_check_names_preference_fallback_and_precision():
    from amvfx.system_check import system_check
    report = system_check(
        providers=["CUDAExecutionProvider", "CPUExecutionProvider"],
        provider_preference="directml", fp16=True,
        include_workspace=False,
        torch_probe={"installed": False}, model_states={},
        gpu_deps_missing=[], ram_gb=16, disk_free_gb=100,
        ffmpeg={"available": True, "path": "ffmpeg"})
    row = [r for r in report["rows"]
           if r["name"] == "ONNX provider (chosen)"][0]
    assert row["status"] == "warn"
    assert "preference: directml" in row["detail"]
    assert "fell back to CUDAExecutionProvider" in row["detail"]
    assert "precision fp16" in row["detail"]
    assert report["chosen_provider"] == "CUDAExecutionProvider"
    assert report["precision"] == "fp16"
    assert report["provider_preference"] == "directml"


def test_benchmark_report_provider_and_precision(tmp_path):
    from amvfx import benchmark

    class FakeDepth:
        device_info = {"provider": "DmlExecutionProvider",
                       "precision": "fp16"}

        def raw_depth(self, frame):
            return np.full(frame.shape[:2], 0.5, dtype=np.float32)

    class FakeAlpha:
        device_info = {"provider": "DmlExecutionProvider",
                       "precision": "fp16"}

        def alpha(self, frame):
            return np.full(frame.shape[:2], 0.5, dtype=np.float32)

    report = benchmark.run_benchmark(
        frames=4, width=64, height=64,
        onnx_provider="directml", onnx_fp16=True,
        cache_dir=str(tmp_path),
        _model_factories={"depth": FakeDepth, "alpha": FakeAlpha})
    assert report["onnx_provider"] == "directml"
    assert report["precision_requested"] == "fp16"
    stages = {s["name"]: s for s in report["stages"]}
    assert stages["depth"]["provider"] == "DmlExecutionProvider"
    assert stages["depth"]["precision"] == "fp16"
    assert stages["alpha"]["precision"] == "fp16"
    md = benchmark.format_markdown(report)
    assert "precision:" in md and "| Precision |" in md
    assert "DmlExecutionProvider | fp16" in md
    assert "speedup" not in md.lower()


def test_desktop_api_strict_provider_fp16():
    from amvfx import desktop_api
    assert desktop_api._onnx_provider({}) == "auto"
    assert desktop_api._onnx_provider(
        {"onnx_provider": "coreml"}) == "coreml"
    assert desktop_api._onnx_fp16({}) is False
    with pytest.raises(ValueError):
        desktop_api._onnx_provider({"onnx_provider": "tpu"})
    with pytest.raises(ValueError):
        desktop_api._onnx_fp16({"onnx_fp16": "false"})


def test_renderer_controls_wired():
    html = _read("desktop/renderer/index.html")
    js = _read("desktop/renderer/app.js")
    for token in ("gen-onnx-provider", "gen-onnx-fp16",
                  'value="directml"', 'value="coreml"'):
        assert token in html, token
    for token in ("onnx_provider", "onnx_fp16",
                  "gen-onnx-provider", "gen-onnx-fp16"):
        assert js.count(token) >= 3, token


# ------------------------------------------------------------- Suggest

def test_sample_windows_never_overlap():
    for start, end in [(0, 10), (0, 32), (0, 33), (0, 40),
                       (100, 140), (0, 1000), (7, 9), (0, 100)]:
        windows = suggest.sample_windows(start, end, sample=32)
        assert sum(n for _s, n in windows) <= 32
        prev_end = start
        for win_start, length in windows:
            assert start <= win_start
            assert win_start >= prev_end  # disjoint, in order
            assert win_start + length <= end
            prev_end = win_start + length
    # Short range: one window, whole trimmed clip, no double count.
    assert suggest.sample_windows(5, 15) == [(5, 10)]
    assert suggest.sample_windows(0, 33)[-1] == (25, 8)


class _FakeCap:
    """cv2.VideoCapture stand-in with checked-seek behaviour."""

    def __init__(self, frames, fail_seeks=(), land_offset=0):
        self.frames = frames
        self.pos = 0
        self.fail_seeks = set(fail_seeks)
        self.land_offset = land_offset
        self.reads = []

    def isOpened(self):
        return True

    def get(self, prop):
        import cv2
        if prop == cv2.CAP_PROP_FRAME_COUNT:
            return float(len(self.frames))
        if prop == cv2.CAP_PROP_POS_FRAMES:
            return float(self.pos)
        return 0.0

    def set(self, prop, value):
        if int(value) in self.fail_seeks:
            return False
        self.pos = int(value) + self.land_offset
        return True

    def read(self):
        if self.pos >= len(self.frames):
            return False, None
        frame = self.frames[self.pos]
        self.reads.append(self.pos)
        self.pos += 1
        return True, frame

    def release(self):
        pass


def _frames(n, held_from=None):
    out = []
    for i in range(n):
        value = 40 if (held_from is not None and i >= held_from) \
            else (i * 37) % 200 + 10
        out.append(np.full((16, 16, 3), value, dtype=np.uint8))
    return out


def _run_suggest(monkeypatch, cap, **kw):
    import cv2
    monkeypatch.setattr(cv2, "VideoCapture", lambda path: cap)
    return suggest.suggest_for_clip("clip.mp4", 100, 320, 180, **kw)


def test_suggest_samples_inside_trim_only(monkeypatch):
    # Frames 0-49 held (identical), 50-99 all different. Trimmed to
    # the moving half, the hold ratio must be ~0, not the whole
    # clip's ~0.5.
    frames = [np.full((16, 16, 3), 40, dtype=np.uint8)] * 50
    frames += [np.full((16, 16, 3), (i * 37) % 200 + 10,
                       dtype=np.uint8) for i in range(50)]
    cap = _FakeCap(frames)
    out = _run_suggest(monkeypatch, cap, start_frame=50,
                       end_frame=100)
    assert out["sample_range"] == [50, 100]
    assert all(50 <= r < 100 for r in cap.reads)
    assert out["hold_ratio"] == 0.0
    assert out["seek_failures"] == 0


def test_suggest_max_frames_caps_range(monkeypatch):
    cap = _FakeCap(_frames(200))
    out = _run_suggest(monkeypatch, cap, start_frame=10,
                       max_frames=20)
    assert out["sample_range"] == [10, 30]
    assert all(10 <= r < 30 for r in cap.reads)
    assert out["sampled"] == 20


def test_suggest_seek_failure_skips_window(monkeypatch):
    # Windows for 200 frames start at 0/64/128/192; fail the 64 seek.
    cap = _FakeCap(_frames(200), fail_seeks={64})
    out = _run_suggest(monkeypatch, cap)
    assert out["seek_failures"] >= 1
    # The failed window was never read from the wrong place.
    assert not any(64 <= r < 72 for r in cap.reads)
    assert [64, 8] not in out["sample_windows"]
    # Seek that lands on the wrong frame is also refused.
    cap2 = _FakeCap(_frames(200), land_offset=3)
    out2 = _run_suggest(monkeypatch, cap2, start_frame=50,
                        end_frame=90)
    assert out2 is None or out2["seek_failures"] >= 1
    assert cap2.reads == []


def test_suggest_short_clip_no_double_count(monkeypatch):
    # 33-frame clip, sample 32: old windows overlapped and counted
    # pairs twice. Reads must be unique frames, pairs = sampled -
    # windows.
    cap = _FakeCap(_frames(33))
    out = _run_suggest(monkeypatch, cap)
    assert len(cap.reads) == len(set(cap.reads))
    assert out["sampled"] == 32
    assert out["pairs"] == out["sampled"] \
        - len(out["sample_windows"])


def test_suggest_trim_validation():
    with pytest.raises(ValueError):
        suggest.suggest_for_clip("x.mp4", start_frame=-1)
    with pytest.raises(ValueError):
        suggest.suggest_for_clip("x.mp4", start_frame=10,
                                 end_frame=10)
    with pytest.raises(ValueError):
        suggest.suggest_for_clip("x.mp4", max_frames="20")


def test_suggest_real_video_trim_seek(tmp_path):
    import cv2
    path = str(tmp_path / "clip.mp4")
    writer = cv2.VideoWriter(
        path, cv2.VideoWriter_fourcc(*"mp4v"), 24, (64, 64))
    assert writer.isOpened()
    for i in range(60):
        value = 40 if i < 30 else (i * 37) % 200 + 10
        writer.write(np.full((64, 64, 3), value, dtype=np.uint8))
    writer.release()
    out = suggest.suggest_for_clip(
        path, 30, 64, 64, start_frame=30, end_frame=60)
    assert out is not None
    assert out["sample_range"] == [30, 60]
    assert out["seek_failures"] == 0
    assert out["hold_ratio"] < 0.2


def test_preflight_suggest_uses_trim(tmp_path):
    import cv2
    from amvfx import preflight
    path = str(tmp_path / "clip.mp4")
    writer = cv2.VideoWriter(
        path, cv2.VideoWriter_fourcc(*"mp4v"), 24, (64, 64))
    for i in range(60):
        writer.write(np.full((64, 64, 3), 40 if i < 30
                             else (i * 37) % 200 + 10,
                             dtype=np.uint8))
    writer.release()
    report = preflight.check_generate(
        path, str(tmp_path / "job"), start_frame=30, end_frame=60,
        onnx_provider="directml", onnx_fp16=True)
    suggestion = report["info"]["suggestion"]
    assert suggestion is not None
    assert suggestion["sample_range"] == [30, 60]
    assert report["info"]["onnx_provider"] == "directml"
    assert report["info"]["onnx_fp16"] is True
    # Preference fallback named as a preflight warning on this
    # DirectML-less machine.
    assert any("directml" in w for w in report["warnings"])


def test_version_0_239_0_everywhere():
    assert _read("VERSION").strip() == "0.307.0"
    from amvfx import __version__
    assert __version__ == "0.307.0"
    for rel in ("desktop/package.json",
                "AE/cep-extension/CSXS/manifest.xml",
                "DaVinci/AMVFX_Resolve.py",
                "Blender Export/amvfx_blender_export/"
                "blender_manifest.toml"):
        assert "0.307.0" in _read(rel), rel
    assert "(0, 307, 0)" in _read(
        "Blender Export/amvfx_blender_export/__init__.py")
    assert "## v0.238.0" in _read("CHANGELOG.md")
