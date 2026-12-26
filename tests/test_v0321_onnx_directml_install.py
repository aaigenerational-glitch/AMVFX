"""v0.321.0 onnxruntime-directml install failure fix.

John 2026-12-25: torch installed, then onnxruntime-directml pip
exit 1 and the UI said "Lost track". Fake-pip matrix: variant
conflict uninstall, locked DLL, DirectML->CUDA fallback (pip and
verify failures), CPU restore + named partial, Retry skips
verified torch, helper JSON, renderer job-error handling.
"""
import json
import pathlib
import sys

import pytest

from amvfx import cuda_install_helper, errors, gpu_probe

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _nvidia():
    return {"present": True,
            "name": "NVIDIA GeForce GTX 1660 SUPER",
            "vram_gb": 6.0, "driver": "560.94",
            "compute_cap": "7.5", "gpus": []}


def _info(onnx="cpu"):
    providers = {"cpu": ["CPUExecutionProvider"],
                 "dml": ["DmlExecutionProvider",
                         "CPUExecutionProvider"],
                 "cuda": ["CUDAExecutionProvider",
                          "CPUExecutionProvider"]}[onnx]
    usable = {} if onnx == "cpu" else {providers[0]: True}
    dist = {"cpu": {"torch": "2.9.0", "onnxruntime": "1.23.0"},
            "dml": {"torch": "2.9.0",
                    "onnxruntime-directml": "1.24.4"},
            "cuda": {"torch": "2.9.0",
                     "onnxruntime-gpu": "1.26.0"}}[onnx]
    return {"torch_version": "2.9.0+cu126", "cuda_build": "12.6",
            "available": True, "verified": True,
            "name": "GTX 1660 SUPER", "arch_list": ["sm_75"],
            "providers": providers, "onnx_version": "1.23.0",
            "onnx_usable": usable, "python": sys.executable,
            "python_version": "3.12.0", "distributions": dist,
            "error": ""}


def _setup(monkeypatch, probes, pip):
    monkeypatch.setenv("AMVFX_CUDA_INSTALL_ISOLATED", "1")
    monkeypatch.setattr(gpu_probe.sys, "platform", "win32")
    monkeypatch.setattr(gpu_probe, "nvidia_smi_probe", _nvidia)
    it = iter(probes)
    monkeypatch.setattr(gpu_probe, "_fresh_cuda_probe",
                        lambda: next(it))
    calls = []

    def fake_pip(cmd, *a, **k):
        calls.append(list(cmd))
        return pip(cmd)

    monkeypatch.setattr(gpu_probe, "_pip_install", fake_pip)
    return calls


def test_variant_plan_pins():
    win = gpu_probe._onnx_variant_plan(_info(), "win32")
    assert [c["package"] for c in win] == [
        "onnxruntime-directml", "onnxruntime-gpu"]
    assert win[0]["spec"] == "onnxruntime-directml==1.24.4"
    # CUDA 12 torch -> last PyPI CUDA-12 ORT, never unpinned
    # (unpinned onnxruntime-gpu is CUDA 13 since 1.27).
    assert win[1]["spec"] == "onnxruntime-gpu[cuda,cudnn]==1.26.0"
    linux = gpu_probe._onnx_variant_plan(_info(), "linux")
    assert [c["package"] for c in linux] == ["onnxruntime-gpu"]
    cu13 = dict(_info(), cuda_build="13.0")
    assert "==1.32.0" in gpu_probe._onnx_variant_plan(
        cu13, "win32")[1]["spec"]


@pytest.mark.parametrize("tail,kind", [
    (["ERROR: Could not install packages due to an OSError: "
      "[WinError 32] The process cannot access the file because "
      "it is being used by another process"], "locked"),
    (["ERROR: Cannot uninstall onnxruntime 1.23.0"], "locked"),
    (["ERROR: No matching distribution found for "
      "onnxruntime-directml"], "incompatible"),
    (["ERROR: ResolutionImpossible: dependency conflict"],
     "conflict"),
    (["WARNING: Retrying after connection broken"], "network"),
])
def test_pip_failure_classification(tail, kind):
    got, msg = gpu_probe._classify_pip_failure(
        "onnxruntime-directml", ["pip", "install", "x"], 1, tail)
    assert got == kind
    assert "Fix:" in msg and tail[0] in msg
    assert "resumes from the pip cache" in msg


def test_retry_skips_torch_directml_fail_gpu_fallback(monkeypatch):
    def pip(cmd):
        joined = " ".join(cmd)
        if "onnxruntime-directml==1.24.4" in joined:
            raise gpu_probe.PipInstallError(
                "locked", label="onnxruntime-directml", cmd=cmd,
                returncode=1, kind="locked",
                log_tail=["[WinError 32] file in use"])
        return {}

    calls = _setup(monkeypatch,
                   [_info("cpu"), _info("cuda"), _info("cuda")],
                   pip)
    out = gpu_probe.install_cuda_torch()
    assert out["verified"] and out["headline"].endswith("CUDA ready")
    assert out["installed_pieces"] == ["onnxruntime-gpu"]
    assert not any(c[-2:] == ["torch", "--index-url"] or
                   "torch" in c[-3:] for c in calls)
    # uninstall ALL variants before each install attempt
    assert calls[0][-3:] == list(gpu_probe.ONNX_VARIANTS)
    assert "uninstall" in calls[0]
    assert "onnxruntime-directml==1.24.4" in calls[1]
    assert "uninstall" in calls[2]
    assert any("onnxruntime-gpu[cuda,cudnn]==1.26.0" in c
               for c in calls[3])
    assert all("--force-reinstall" not in c for c in calls)
    assert out["attempts"][0]["kind"] == "locked"
    assert out["attempts"][1]["verified"]


def test_directml_verify_fail_falls_back(monkeypatch):
    calls = _setup(
        monkeypatch,
        [_info("cpu"), _info("cpu"), _info("cuda"), _info("cuda")],
        lambda cmd: {})
    out = gpu_probe.install_cuda_torch()
    assert out["installed_pieces"] == ["onnxruntime-gpu"]
    assert out["attempts"][0]["kind"] == "verify"
    assert "did not run a tiny model" in out["attempts"][0]["error"]
    assert len(calls) == 4


def test_both_fail_restores_cpu_named_partial(monkeypatch):
    def pip(cmd):
        joined = " ".join(cmd)
        if "install" in cmd and ("directml" in joined or "onnxruntime-gpu" in joined):
            raise gpu_probe.PipInstallError(
                f"{joined} failed", cmd=cmd, returncode=1,
                kind="incompatible", log_tail=["no wheel"])
        return {}

    calls = _setup(monkeypatch,
                   [_info("cpu"), _info("cpu")], pip)
    with pytest.raises(gpu_probe.CudaInstallError) as exc:
        gpu_probe.install_cuda_torch()
    msg = str(exc.value)
    assert "Torch CUDA is verified and kept" in msg
    assert "CPU onnxruntime==1.23.0 restored" in msg
    assert "alpha/depth still run on CPU" in msg
    detail = exc.value.detail
    assert detail["torch_verified"] and detail["partial"]
    assert detail["onnx_restored_cpu"]
    assert "ONNX still on CPU" in detail["headline"]
    assert "CUDA ready for Marigold" in detail["headline"]
    assert any("onnxruntime==1.23.0" in c for c in calls)


def test_helper_json_result_and_error(monkeypatch, capsys):
    monkeypatch.setattr(
        gpu_probe, "install_cuda_torch",
        lambda progress=None, force=False: (
            progress("half", 0.5, {"stage": "installing"}),
            {"verified": True, "headline": "CUDA ready"})[1])
    assert cuda_install_helper.main([]) == 0
    lines = [json.loads(x) for x in
             capsys.readouterr().out.splitlines()]
    assert lines[0]["type"] == "progress"
    assert lines[1]["result"]["headline"] == "CUDA ready"

    def boom(progress=None, force=False):
        raise gpu_probe.CudaInstallError(
            "partial", detail={"partial": True})

    monkeypatch.setattr(gpu_probe, "install_cuda_torch", boom)
    assert cuda_install_helper.main(["--force"]) == 1
    line = json.loads(capsys.readouterr().out.splitlines()[-1])
    assert line["type"] == "error" and line["detail"]["partial"]


def test_plain_error_preserves_pip_cause():
    exc = gpu_probe.PipInstallError(
        "locked DLLs. Fix: isolated helper. pip tail:\nWinError 32",
        kind="locked")
    plain = errors.plain_error(exc, "install-cuda-torch")
    assert plain["code"] == "locked"
    assert "WinError 32" in plain["cause"]
    assert "isolated" in plain["fix"]


def test_ui_and_shell_pins():
    app = (ROOT / "desktop/renderer/app.js").read_text()
    # known job failure is a successful poll, never "lost track"
    assert "allowErrorField: true" in app
    assert "job.pollFailures" in app
    assert "installCudaRuntime" in app
    assert "engine stopped, restarts after" in app
    main = (ROOT / "desktop/main.js").read_text()
    for needle in ('"install-cuda-runtime"', "stopEngine",
                   "amvfx.cuda_install_helper",
                   "AMVFX_CUDA_INSTALL_ISOLATED",
                   '"cancel-cuda-install"', "taskkill",
                   "cuda-install-progress"):
        assert needle in main, needle
    preload = (ROOT / "desktop/preload.js").read_text()
    assert "installCudaRuntime" in preload
    assert "onCudaInstallProgress" in preload
    src = (ROOT / "amvfx/gpu_probe.py").read_text()
    assert "distributions" in src and "preload_dlls" in src
    assert "ORT_SEQUENTIAL" in src
    req = (ROOT / "requirements.txt").read_text()
    assert "onnxruntime-directml==1.24.4" in req
    assert "must never co-exist" in req
