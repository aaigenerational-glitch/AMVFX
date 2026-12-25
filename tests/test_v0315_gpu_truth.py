"""v0.318.0 GPU detection truth: mock probe matrix.

John's GTX 1660 Super Ti 6GB + CUDA installed read as generic
"needs a CUDA/MPS GPU visible". Diagnosis must name the card,
the exact blocker (CPU torch build / driver / env / arch /
ONNX CPU build / provider present-but-broken) and the fix.
"""
import os
import types

from amvfx import gpu_probe as g
from amvfx import system_check

NV = {"present": True, "name": "GTX 1660 Super Ti", "vram_gb": 6.0,
      "driver": "560.94", "compute_cap": "7.5", "error": ""}
PY = "C:/AMVFX/.venv/Scripts/python.exe"


def facts(torch, onnx, nv=None, env=None):
    return {"nvidia": dict(nv or NV), "torch": torch,
            "onnx": onnx, "env": env or {}, "python": PY}


CUDA_TORCH = {"installed": True, "version": "2.5.0",
              "cuda_build": "12.4", "cuda_available": True,
              "mps_available": False, "verified": True,
              "device_name": "GTX 1660 Super Ti", "vram_gb": 6.0,
              "arch_list": ["sm_75", "sm_86"]}
CPU_TORCH = {"installed": True, "version": "2.5.0+cpu",
             "cuda_build": None, "cuda_available": False,
             "mps_available": False}
ONNX_CUDA = {"installed": True, "version": "1.20",
             "providers": ["CUDAExecutionProvider",
                           "CPUExecutionProvider"],
             "usable": {"CUDAExecutionProvider":
                        {"ok": True, "actual":
                         ["CUDAExecutionProvider"], "error": ""}}}
ONNX_CPU = {"installed": True, "version": "1.20",
            "providers": ["CPUExecutionProvider"], "usable": {}}


def test_cuda_ready_headline_and_6gb_defaults():
    d = g.diagnose(facts(CUDA_TORCH, ONNX_CUDA))
    assert d["headline"] == "GTX 1660 Super Ti 6GB — CUDA ready"
    assert d["blockers"] == [] and d["sm"] == "sm_75"
    assert d["defaults"]["small_vram"] is True
    assert d["defaults"]["onnx_fp16"] is True
    assert "slicing (tiling)" in d["defaults"]["note"]


def test_cpu_torch_build_is_the_named_blocker():
    d = g.diagnose(facts(CPU_TORCH, ONNX_CUDA))
    assert "blocked" in d["headline"]
    cause = d["blockers"][0]["cause"]
    assert "GTX 1660 Super Ti 6GB" in cause
    assert "CPU-only build" in cause and "sm_75" in cause
    assert "cu126" in d["blockers"][0]["fix"]
    assert d["blockers"][0]["action"] == "install-cuda-torch"


def test_onnx_cpu_build_named_separately():
    d = g.diagnose(facts(CUDA_TORCH, ONNX_CPU))
    assert "Marigold" in d["headline"]
    assert any("onnxruntime" in b["cause"] and
               "CPU build" in b["cause"] for b in d["blockers"])
    assert any("onnxruntime-gpu" in b["fix"]
               for b in d["blockers"])


def test_provider_present_but_broken():
    onnx = dict(ONNX_CUDA, usable={"CUDAExecutionProvider": {
        "ok": False, "actual": [],
        "error": "cudnn64_9.dll missing"}})
    d = g.diagnose(facts(CUDA_TORCH, onnx))
    assert d["onnx_cuda"] is False
    assert any("tiny" in b["cause"] and "cudnn" in b["cause"]
               for b in d["blockers"])


def test_directml_route():
    onnx = {"installed": True, "version": "1.20",
            "providers": ["DmlExecutionProvider",
                          "CPUExecutionProvider"],
            "usable": {"DmlExecutionProvider":
                       {"ok": True, "actual":
                        ["DmlExecutionProvider"], "error": ""}}}
    d = g.diagnose(facts(CPU_TORCH, onnx))
    assert d["onnx_directml"] is True
    assert "DirectML ready" in d["headline"]


def test_env_hidden_and_arch_mismatch():
    torch = dict(CUDA_TORCH, cuda_available=False, verified=None)
    d = g.diagnose(facts(torch, ONNX_CUDA,
                         env={"CUDA_VISIBLE_DEVICES": "-1"}))
    assert "CUDA_VISIBLE_DEVICES" in d["blockers"][0]["cause"]
    torch2 = dict(torch, arch_list=["sm_90"])
    d2 = g.diagnose(facts(torch2, ONNX_CUDA))
    assert "no sm_75 kernels" in d2["blockers"][0]["cause"]


def test_no_gpu_and_mps():
    d = g.diagnose(facts(
        CPU_TORCH, ONNX_CPU,
        nv={"present": False, "name": "", "vram_gb": None,
            "driver": "", "compute_cap": "",
            "error": "nvidia-smi not runnable: missing"}))
    assert d["headline"].startswith("No GPU detected")
    assert "nvidia-smi" in d["blockers"][0]["cause"]
    mps = dict(CPU_TORCH, mps_available=True)
    d2 = g.diagnose(facts(
        mps, ONNX_CPU,
        nv={"present": False, "name": "", "vram_gb": None,
            "driver": "", "compute_cap": "", "error": ""}))
    assert d2["headline"] == "Apple MPS — GPU ready"


def test_nvidia_smi_parse():
    def runner(cmd):
        return types.SimpleNamespace(
            returncode=0, stderr="",
            stdout="NVIDIA GeForce GTX 1660 SUPER, 6144, "
                   "560.94, 7.5\n")
    probe = g.nvidia_smi_probe(runner=runner)
    assert probe["present"] is True
    assert probe["vram_gb"] == 6.0
    assert probe["compute_cap"] == "7.5"


def test_system_check_headline_and_verdict_blocker():
    report = system_check.system_check(
        app_dir="/opt/AMVFX",
        providers=["CPUExecutionProvider"],
        torch_probe=dict(CPU_TORCH, device_name="", vram_gb=None,
                         driver="", error=""),
        gpu_facts=facts(CPU_TORCH, ONNX_CPU),
        model_states={mid: "installed" for mid, _l, _p
                      in system_check.PASS_MODELS},
        gpu_deps_missing=[], ram_gb=32.0, disk_free_gb=100.0,
        ffmpeg={"available": True, "path": "/usr/bin/ffmpeg"},
        include_workspace=False)
    gpu_row = next(r for r in report["rows"] if r["name"] == "GPU")
    assert "GTX 1660 Super Ti 6GB" in gpu_row["detail"]
    assert "cu126" in gpu_row["fix"]
    gpu_verdict = next(v for v in report["verdicts"]
                       if v["profile"] == "gpu"
                       and v["speed_profile"] == "balanced")
    assert any("CPU-only build" in n
               for n in gpu_verdict["needs"])
    assert report["gpu"]["headline"].startswith(
        "GTX 1660 Super Ti 6GB")


def test_renderer_gpu_surfaces():
    root = os.path.dirname(os.path.dirname(
        os.path.abspath(__file__)))
    app = open(os.path.join(
        root, "desktop", "renderer", "app.js")).read()
    for needle in ("install-cuda-torch", "Install CUDA runtime",
                   "S.gpu.headline", "check.gpu.headline"):
        assert needle in app, needle
