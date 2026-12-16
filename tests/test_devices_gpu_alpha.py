"""v0.115.0: truthful GPU/CPU device selection + per-frame progress.

Bug: ONNX sessions forced CPUExecutionProvider, desktop generate never
passed alpha_quality (the gpu profile's 1024 model was installed but
unused), and progress was stage-level only, so GPU jobs looked stuck
on alpha. VM has no GPU: provider logic is tested with fakes; real GPU
execution still needs John's machine.
"""
import numpy as np
import pytest

from amvfx import devices


def test_onnx_prefers_cuda_then_directml_then_coreml():
    providers, info = devices.select_onnx_providers(
        "auto", available=["CPUExecutionProvider",
                           "DmlExecutionProvider",
                           "CUDAExecutionProvider"])
    assert providers == ["CUDAExecutionProvider", "CPUExecutionProvider"]
    assert info["is_gpu"] and info["device"] == "cuda"
    assert info["fallback_reason"] is None

    providers, info = devices.select_onnx_providers(
        "gpu", available=["DmlExecutionProvider", "CPUExecutionProvider"])
    assert providers[0] == "DmlExecutionProvider"
    assert info["device"] == "directml" and info["is_gpu"]

    providers, info = devices.select_onnx_providers(
        "auto", available=["CoreMLExecutionProvider",
                           "CPUExecutionProvider"])
    assert info["device"] == "coreml" and info["is_gpu"]


def test_onnx_gpu_request_without_provider_falls_back_loudly():
    providers, info = devices.select_onnx_providers(
        "gpu", available=["CPUExecutionProvider"])
    assert providers == ["CPUExecutionProvider"]
    assert not info["is_gpu"] and info["device"] == "cpu"
    assert "onnxruntime-gpu" in info["fallback_reason"]


def test_onnx_cpu_forced_even_when_gpu_available():
    providers, info = devices.select_onnx_providers(
        "cpu", available=["CUDAExecutionProvider", "CPUExecutionProvider"])
    assert providers == ["CPUExecutionProvider"] and not info["is_gpu"]


def test_bad_device_rejected():
    with pytest.raises(ValueError):
        devices.select_onnx_providers("tpu", available=[])
    with pytest.raises(ValueError):
        devices.select_torch_device("tpu", cuda_available=True,
                                    mps_available=False)


def test_torch_device_cuda_mps_cpu():
    assert devices.select_torch_device(
        "auto", cuda_available=True, mps_available=True)[0] == "cuda"
    dev, info = devices.select_torch_device(
        "auto", cuda_available=False, mps_available=True)
    assert dev == "mps" and info["is_gpu"]
    dev, info = devices.select_torch_device(
        "gpu", cuda_available=False, mps_available=False)
    assert dev == "cpu" and not info["is_gpu"]
    assert "no CUDA or MPS" in info["fallback_reason"]
    assert devices.select_torch_device(
        "cpu", cuda_available=True, mps_available=False)[0] == "cpu"


def test_onnx_session_gpu_failure_falls_back_to_cpu_with_reason(monkeypatch):
    """A present-but-broken GPU provider must not kill the job or be
    labelled GPU."""
    import sys
    import types

    from amvfx import backends

    class FakeOpts:
        pass

    class FakeSess:
        def __init__(self, path, sess_options=None, providers=None):
            if providers and providers[0] != "CPUExecutionProvider":
                raise RuntimeError("CUDA driver mismatch")
            self._providers = providers

        def get_providers(self):
            return self._providers

    fake_ort = types.SimpleNamespace(
        SessionOptions=FakeOpts,
        ExecutionMode=types.SimpleNamespace(ORT_SEQUENTIAL=1),
        InferenceSession=FakeSess,
        get_available_providers=lambda: ["CUDAExecutionProvider",
                                         "CPUExecutionProvider"])
    monkeypatch.setitem(sys.modules, "onnxruntime", fake_ort)
    fake_hf = types.SimpleNamespace(
        hf_hub_download=lambda repo, fn: "/tmp/fake.onnx")
    monkeypatch.setitem(sys.modules, "huggingface_hub", fake_hf)
    backends.clear_session_cache()
    try:
        sess, info = backends._onnx_session("repo/x", "onnx/model.onnx",
                                            device="gpu")
        assert sess.get_providers() == ["CPUExecutionProvider"]
        assert not info["is_gpu"] and info["device"] == "cpu"
        assert "fell back to CPU" in info["fallback_reason"]
    finally:
        backends.clear_session_cache()


def test_generate_per_frame_progress_and_device_provenance(monkeypatch):
    """Alpha stage reports every frame with elapsed/ETA + fraction, and
    provenance names the actual provider (fake model, no download)."""
    from amvfx import backends, pipeline

    class FakeAlpha:
        def __init__(self, quality=False, device="auto", size=0):
            self.quality = quality
            self.device_info = {"provider": "CPUExecutionProvider",
                                "device": "cpu", "is_gpu": False,
                                "requested": device,
                                "fallback_reason": "fake"}

        def alpha(self, frame):
            return np.full(frame.shape[:2], 0.5, dtype=np.float32)

    monkeypatch.setattr(backends, "BiRefNetOnnx", FakeAlpha)
    # Distinct frames: identical ones are held frames and reuse
    # the previous pass (v0.205), emitting one progress line.
    frames = [np.full((8, 8, 3), 0.2 * i, dtype=np.float32)
              for i in range(3)]
    seen = []
    results, provenance = pipeline.generate(
        frames, profile="lite", passes=["alpha"], alpha_quality=True,
        device="gpu", progress=lambda m, f=None: seen.append((m, f)))
    assert len(results) == 3
    frame_msgs = [m for m, _ in seen if "frame " in m]
    assert len(frame_msgs) == 3
    assert "frame 1/3" in frame_msgs[0] and "elapsed" in frame_msgs[0]
    assert "1024 quality" in frame_msgs[0]
    assert "CPUExecutionProvider" in frame_msgs[0]
    fractions = [f for _, f in seen if f is not None]
    assert fractions == sorted(fractions) and fractions[-1] <= 0.95
    assert "1024 quality" in provenance["alpha"]
    assert provenance["devices"]["onnx_alpha"]["requested"] == "gpu"


def test_desktop_generate_wires_alpha_quality_and_device(monkeypatch, tmp_path):
    """GPU profile defaults alpha_quality on; explicit override wins."""
    from amvfx import desktop_api, pipeline, relight
    from amvfx import settings as user_settings

    calls = {}

    def fake_run(src, out, **kw):
        calls.update(kw)
        return {"passes": ["alpha"]}

    monkeypatch.setattr(pipeline, "run", fake_run)
    monkeypatch.setattr(relight, "preset_previews", lambda *a, **k: [])
    monkeypatch.setattr(user_settings, "load_settings", lambda: {})
    monkeypatch.setattr(user_settings, "save_settings", lambda s: None)
    from amvfx import models_library
    monkeypatch.setattr(models_library, "ensure_profile_ready",
                        lambda *a, **k: None)

    # v0.116.0 preflight probes the input before model installs, so
    # the fixture must be a real decodable file, not a fake path.
    import cv2
    import numpy as _np
    src = str(tmp_path / "clip.png")
    assert cv2.imwrite(src, _np.zeros((8, 8, 3), _np.uint8))
    desktop_api._run_job("generate",
                         {"input": src, "profile": "gpu",
                          "passes": ["alpha"], "device": "gpu"},
                         lambda m, f=None: None)
    assert calls["alpha_quality"] is None and calls["device"] == "gpu"  # balanced default, not forced 1024

    desktop_api._run_job("generate",
                         {"input": src, "profile": "gpu", "passes": ["alpha"],
                          "alpha_quality": False},
                         lambda m, f=None: None)
    assert calls["alpha_quality"] is False

    desktop_api._run_job("generate",
                         {"input": src, "profile": "lite", "passes": ["alpha"]},
                         lambda m, f=None: None)
    assert calls["alpha_quality"] is None
    assert calls["device"] == "auto"
