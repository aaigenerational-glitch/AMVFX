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
- Provider preference (v0.238.0): ``provider_preference`` is one of
  auto/cuda/directml/coreml/cpu. A specific GPU preference is tried
  first; when that provider is not in this onnxruntime build the
  fallback chain (the remaining GPU providers in auto order, then
  CPU) is used and ``fallback_reason`` names the preferred provider,
  what was available, and what actually runs. ``device="cpu"`` is
  the master switch and overrides a GPU preference (named, not
  silent); preference ``cpu`` pins ONNX to CPU even when
  ``device="gpu"`` (Marigold/torch still follows ``device``).
- FP16 (v0.238.0, opt-in): ``fp16=True`` requests half precision
  where the chosen provider can actually do it. CoreML exposes a
  real low-precision provider option
  (``AllowLowPrecisionAccumulationOnGPU=1``); CUDA and DirectML have
  no runtime FP16 switch for an FP32 graph, so AMVFX converts the
  graph to FP16 in memory (IO kept FP32) guarded -- conversion or
  session failure retries FP32 on the same provider and names why.
  CPU has no FP16 path here and stays FP32, said plainly. FP16 is
  never claimed as a speedup: whether it helps depends on the card
  and graph, and the benchmark report records provider + precision
  so the user can measure it on their machine.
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
PROVIDER_PREFERENCES = ("auto", "cuda", "directml", "coreml", "cpu")
TORCH_PREFERENCES = ("auto", "cuda", "cpu")

_PROVIDER_FOR_PREFERENCE = {
    label: provider for provider, label in ONNX_GPU_PROVIDERS}
_PROVIDER_FOR_PREFERENCE["cpu"] = CPU_PROVIDER
_LABEL_FOR_PROVIDER = {provider: label
                       for provider, label in ONNX_GPU_PROVIDERS}
_LABEL_FOR_PROVIDER[CPU_PROVIDER] = "cpu"

# Install hint per preferred provider, for fallback reasons that
# name the fix instead of just the failure.
_INSTALL_HINT = {
    "cuda": "install onnxruntime-gpu (CUDA)",
    "directml": "install onnxruntime-directml (Windows)",
    "coreml": "install a CoreML onnxruntime build (macOS)",
}


def validate_device(device):
    device = str(device or "auto").lower()
    if device not in DEVICES:
        raise ValueError(f"device must be one of {DEVICES}, got {device!r}")
    return device


def validate_provider_preference(preference):
    """Normalise an ONNX provider preference (None = auto)."""
    if preference is None:
        return "auto"
    if not isinstance(preference, str):
        raise ValueError(
            "onnx provider preference must be one of "
            f"{PROVIDER_PREFERENCES}, got {preference!r}")
    pref = preference.strip().lower()
    if pref not in PROVIDER_PREFERENCES:
        raise ValueError(
            "onnx provider preference must be one of "
            f"{PROVIDER_PREFERENCES}, got {preference!r}")
    return pref


def validate_torch_preference(preference):
    if preference is None: return "auto"
    if not isinstance(preference,str): raise ValueError(f"torch_device must be one of {TORCH_PREFERENCES}, got {preference!r}")
    pref=preference.strip().lower()
    if pref not in TORCH_PREFERENCES: raise ValueError(f"torch_device must be one of {TORCH_PREFERENCES}, got {preference!r}")
    return pref

def validate_fp16(fp16):
    """Strict FP16 flag: a truthy string must never switch precision."""
    if not isinstance(fp16, bool):
        raise ValueError(
            f"onnx_fp16 must be true or false, got {fp16!r}")
    return fp16


def onnx_available_providers():
    """Providers the installed onnxruntime reports ([] if not installed)."""
    try:
        import onnxruntime as ort
        return list(ort.get_available_providers())
    except Exception:
        return []


def fp16_plan(provider, fp16=False):
    """How FP16 would be honoured on ``provider`` (pure, testable).

    Returns a JSON-safe dict: precision_requested, precision (the
    planned actual precision -- backends downgrade it to fp32 with a
    named reason if conversion/session creation fails),
    fp16_applied (planned), fp16_mode ("none" / "provider-options" /
    "graph-conversion" / "unavailable"), provider_options to hand
    InferenceSession for that provider, and
    precision_fallback_reason (None when the request is honoured).
    """
    fp16 = validate_fp16(fp16)
    plan = {"precision_requested": "fp16" if fp16 else "fp32",
            "precision": "fp32", "fp16_applied": False,
            "fp16_mode": "none", "provider_options": {},
            "precision_fallback_reason": None}
    if not fp16:
        return plan
    if provider == "CoreMLExecutionProvider":
        # The one documented runtime low-precision switch among the
        # providers AMVFX selects: float16 accumulation on GPU.
        plan.update(precision="fp16", fp16_applied=True,
                    fp16_mode="provider-options",
                    provider_options={
                        "AllowLowPrecisionAccumulationOnGPU": "1"})
    elif provider in ("CUDAExecutionProvider",
                      "DmlExecutionProvider"):
        # No provider option flips an FP32 graph to FP16 on CUDA or
        # DirectML; the graph itself must be FP16. Backends convert
        # in memory (IO kept FP32) guarded, FP32 retry on failure.
        plan.update(precision="fp16", fp16_applied=True,
                    fp16_mode="graph-conversion")
    else:
        plan.update(
            fp16_mode="unavailable",
            precision_fallback_reason=(
                f"FP16 requested but {provider} has no FP16 path "
                "in AMVFX -- running FP32 (pick a CUDA/DirectML/"
                "CoreML provider preference for FP16)"))
    return plan


def select_onnx_providers(device="auto", available=None,
                          provider_preference="auto", fp16=False):
    """Return (providers, info) for an ONNX session.

    providers is the ordered provider-name list to hand
    InferenceSession (backends attach info["provider_options"] to the
    chosen provider); info is a JSON-safe dict: requested device,
    provider preference, chosen provider, device label
    ("cuda"/"directml"/"coreml"/"cpu"), is_gpu, fallback_reason
    (None when the request was honoured exactly), and the FP16 plan
    fields from fp16_plan().
    """
    device = validate_device(device)
    pref = validate_provider_preference(provider_preference)
    fp16 = validate_fp16(fp16)
    if available is None:
        available = onnx_available_providers()
    available = list(available)
    info = {"requested": device, "provider_preference": pref,
            "available_providers": available,
            "fallback_reason": None}

    def finish(providers, provider, fallback_reason=None):
        info.update(provider=provider,
                    device=_LABEL_FOR_PROVIDER.get(provider, "cpu"),
                    is_gpu=provider != CPU_PROVIDER,
                    fallback_reason=fallback_reason)
        info.update(fp16_plan(provider, fp16))
        return providers, info

    if device == "cpu":
        reason = None
        if pref in _INSTALL_HINT:
            reason = (f"ONNX provider preference {pref} overridden "
                      "by device=cpu -- alpha/depth run on CPU")
        return finish([CPU_PROVIDER], CPU_PROVIDER, reason)
    if pref == "cpu":
        return finish(
            [CPU_PROVIDER], CPU_PROVIDER,
            "ONNX provider preference cpu -- alpha/depth run on "
            "CPU (Marigold/torch still follows the device setting)")
    if pref in _INSTALL_HINT:
        wanted = _PROVIDER_FOR_PREFERENCE[pref]
        if wanted in available:
            return finish([wanted, CPU_PROVIDER], wanted)
        # Preferred provider absent from this build: fall back down
        # the auto chain, naming the preference, the available set
        # and what actually runs -- never silently substitute.
        for provider, _label in ONNX_GPU_PROVIDERS:
            if provider in available:
                return finish(
                    [provider, CPU_PROVIDER], provider,
                    f"ONNX provider preference {pref} "
                    f"({wanted}) is not in this onnxruntime "
                    f"install (available: "
                    f"{', '.join(available) or 'none'}) -- fell "
                    f"back to {provider}; {_INSTALL_HINT[pref]} "
                    f"to use {pref}")
        return finish(
            [CPU_PROVIDER], CPU_PROVIDER,
            f"ONNX provider preference {pref} ({wanted}) is not "
            f"in this onnxruntime install (available: "
            f"{', '.join(available) or 'none'}) and no other "
            f"CUDA/DirectML/CoreML provider is either -- running "
            f"on CPU; {_INSTALL_HINT[pref]} to use {pref}")
    for provider, _label in ONNX_GPU_PROVIDERS:
        if provider in available:
            return finish([provider, CPU_PROVIDER], provider)
    # No GPU provider in this onnxruntime build: CPU, said plainly.
    if device == "gpu":
        reason = (
            "GPU requested but this onnxruntime install reports no "
            "CUDA/DirectML/CoreML provider (available: "
            + (", ".join(available) or "none")
            + ") — running on CPU. Install onnxruntime-gpu (CUDA), "
              "onnxruntime-directml (Windows) or a CoreML build "
              "(macOS) for GPU alpha/depth.")
    else:
        reason = (
            "no CUDA/DirectML/CoreML ONNX provider in this "
            "onnxruntime install — depth/alpha run on CPU")
    return finish([CPU_PROVIDER], CPU_PROVIDER, reason)


def select_torch_device(device="auto", cuda_available=None,
                        mps_available=None, torch_preference="auto"):
    """Return (torch_device, info) for Marigold/MoGe-style backends."""
    device = validate_device(device)
    pref = validate_torch_preference(torch_preference)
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
    info = {"requested": device, "preference": pref, "cuda_available": bool(cuda_available),
            "mps_available": bool(mps_available),
            "fallback_reason": None}
    if device == "cpu":
        info.update(device="cpu", is_gpu=False)
        if pref == "cuda": info["fallback_reason"]="Torch switch CUDA overridden by device=cpu -- Marigold runs on CPU"
        return "cpu", info
    if pref == "cpu":
        info.update(device="cpu", is_gpu=False, fallback_reason="Torch switch pinned to CPU -- Marigold runs on CPU (ONNX leg unchanged)")
        return "cpu", info
    if cuda_available:
        info.update(device="cuda", is_gpu=True)
        return "cuda", info
    if mps_available:
        info.update(device="mps", is_gpu=True)
        return "mps", info
    info.update(device="cpu", is_gpu=False)
    if device == "gpu" or pref == "cuda":
        info["fallback_reason"] = (
            "CUDA requested but torch reports no CUDA or MPS device — "
            "running on CPU (slow). Check the torch build/driver.")
    else:
        info["fallback_reason"] = (
            "torch reports no CUDA/MPS device — Marigold runs on CPU")
    return "cpu", info


def device_report(device="auto", provider_preference="auto",
                  fp16=False, torch_preference="auto"):
    """JSON-safe snapshot for /api/status and job manifests."""
    device = validate_device(device)
    pref = validate_provider_preference(provider_preference)
    fp16 = validate_fp16(fp16)
    _providers, onnx = select_onnx_providers(
        device, provider_preference=pref, fp16=fp16)
    _torch_dev, torch_info = select_torch_device(device, torch_preference=torch_preference)
    return {"requested": device, "provider_preference": pref, "torch_preference": validate_torch_preference(torch_preference),
            "onnx_fp16": fp16, "onnx": onnx, "torch": torch_info}
