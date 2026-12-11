"""Truthful device/provider selection for Generate Passes.

Before v0.115.0 every ONNX session forced CPUExecutionProvider, so a
"GPU" job still ran depth + alpha on CPU with stage-level progress
only — it looked stuck on alpha. This module is the single place that
decides where work runs:

- ONNX (depth, alpha): prefer CUDA > DirectML > CoreML > CPU among the
  providers the installed onnxruntime actually reports, always keeping
  CPU as the last fallback. ``device="cpu"`` forces CPU;
  ``device="gpu"`` asks for a GPU provider and reports an explicit
  fallback reason when none is available (never labels CPU as GPU).
- Torch (Marigold, MoGe): CUDA > MPS > CPU.

All selection functions accept injected availability so they are unit
testable on a GPU-less machine with fakes.
"""

# ONNX GPU providers in preference order, with the device label each
# one honestly represents.
ONNX_GPU_PROVIDERS = (
    ("CUDAExecutionProvider", "cuda"),
    ("DmlExecutionProvider", "directml"),
    ("CoreMLExecutionProvider", "coreml"),
)
CPU_PROVIDER = "CPUExecutionProvider"

DEVICES = ("auto", "cpu", "gpu")


def validate_device(device):
    device = str(device or "auto").lower()
    if device not in DEVICES:
        raise ValueError(f"device must be one of {DEVICES}, got {device!r}")
    return device


def onnx_available_providers():
    """Providers the installed onnxruntime reports ([] if not installed)."""
    try:
        import onnxruntime as ort
        return list(ort.get_available_providers())
    except Exception:
        return []


def select_onnx_providers(device="auto", available=None):
    """Return (providers, info) for an ONNX session.

    providers is the ordered list to hand InferenceSession; info is a
    JSON-safe dict: requested device, chosen provider, device label
    ("cuda"/"directml"/"coreml"/"cpu"), is_gpu, and fallback_reason
    (None when the request was honoured exactly).
    """
    device = validate_device(device)
    if available is None:
        available = onnx_available_providers()
    available = list(available)
    info = {"requested": device, "available_providers": available,
            "fallback_reason": None}
    if device == "cpu":
        info.update(provider=CPU_PROVIDER, device="cpu", is_gpu=False)
        return [CPU_PROVIDER], info
    for provider, label in ONNX_GPU_PROVIDERS:
        if provider in available:
            info.update(provider=provider, device=label, is_gpu=True)
            return [provider, CPU_PROVIDER], info
    # No GPU provider in this onnxruntime build: CPU, said plainly.
    info.update(provider=CPU_PROVIDER, device="cpu", is_gpu=False)
    if device == "gpu":
        info["fallback_reason"] = (
            "GPU requested but this onnxruntime install reports no "
            "CUDA/DirectML/CoreML provider (available: "
            + (", ".join(available) or "none")
            + ") — running on CPU. Install onnxruntime-gpu (CUDA), "
              "onnxruntime-directml (Windows) or a CoreML build "
              "(macOS) for GPU alpha/depth.")
    else:
        info["fallback_reason"] = (
            "no CUDA/DirectML/CoreML ONNX provider in this "
            "onnxruntime install — depth/alpha run on CPU")
    return [CPU_PROVIDER], info


def select_torch_device(device="auto", cuda_available=None,
                        mps_available=None):
    """Return (torch_device, info) for Marigold/MoGe-style backends."""
    device = validate_device(device)
    if cuda_available is None or mps_available is None:
        try:
            import torch
            if cuda_available is None:
                cuda_available = bool(torch.cuda.is_available())
            if mps_available is None:
                mps_available = bool(
                    getattr(torch.backends, "mps", None)
                    and torch.backends.mps.is_available())
        except Exception:
            cuda_available = bool(cuda_available)
            mps_available = bool(mps_available)
    info = {"requested": device, "cuda_available": bool(cuda_available),
            "mps_available": bool(mps_available),
            "fallback_reason": None}
    if device == "cpu":
        info.update(device="cpu", is_gpu=False)
        return "cpu", info
    if cuda_available:
        info.update(device="cuda", is_gpu=True)
        return "cuda", info
    if mps_available:
        info.update(device="mps", is_gpu=True)
        return "mps", info
    info.update(device="cpu", is_gpu=False)
    if device == "gpu":
        info["fallback_reason"] = (
            "GPU requested but torch reports no CUDA or MPS device — "
            "running on CPU (slow). Check the torch build/driver.")
    else:
        info["fallback_reason"] = (
            "torch reports no CUDA/MPS device — Marigold runs on CPU")
    return "cpu", info


def device_report(device="auto"):
    """JSON-safe snapshot for /api/status and job manifests."""
    device = validate_device(device)
    _providers, onnx = select_onnx_providers(device)
    _torch_dev, torch_info = select_torch_device(device)
    return {"requested": device, "onnx": onnx, "torch": torch_info}
