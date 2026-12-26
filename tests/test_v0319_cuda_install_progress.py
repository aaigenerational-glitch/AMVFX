"""v0.321.0 CUDA install progress + already-installed check.

Fake pip streams (slow progress, stall, fail, complete, cancel),
already-installed skip (no pip spawned), partial installs.
"""
import pathlib, sys, threading, time
import pytest
from amvfx import desktop_api, gpu_probe
ROOT = pathlib.Path(__file__).resolve().parents[1]

FAKE = r'''
import sys, time
mode = sys.argv[1]
if mode == "slow":
    print("Collecting torch", flush=True)
    print("Downloading torch-2.9.0+cu126-cp312-win_amd64.whl (100.0 MB)", flush=True)
    for done in (10, 50, 100):
        sys.stdout.write(f"\r\x1b[32m{done}.0/100.0 MB\x1b[0m 10.0 MB/s eta 0:00:05")
        sys.stdout.flush(); time.sleep(0.25)
    print("\nInstalling collected packages: torch", flush=True)
    print("Successfully installed torch-2.9.0", flush=True)
elif mode == "stall":
    print("Collecting torch", flush=True)
    print("Downloading torch-2.9.whl (100.0 MB)", flush=True)
    sys.stdout.write("\r10.0/100.0 MB 1.0 MB/s eta 0:01:30"); sys.stdout.flush()
    time.sleep(3)
    print("\nSuccessfully installed torch-2.9.0", flush=True)
elif mode == "fail":
    print("Collecting torch", flush=True)
    print("ERROR: No matching distribution found", flush=True)
    sys.exit(3)
elif mode == "hang":
    print("Collecting torch", flush=True)
    time.sleep(30)
'''


def _run(tmp_path, mode, **kw):
    script = tmp_path / "fakepip.py"
    script.write_text(FAKE)
    events = []
    gpu_probe._pip_install(
        [sys.executable, "-u", str(script), mode],
        progress=lambda m, f, d=None: events.append((m, f, d or {})),
        label="CUDA torch", base=0.05, span=0.60, **kw)
    return events


def test_slow_stream_monotonic_parsed(tmp_path):
    events = _run(tmp_path, "slow", heartbeat_s=0.4)
    fracs = [f for _m, f, _d in events]
    assert fracs == sorted(fracs)  # monotonic
    assert fracs[0] < 0.1 < fracs[-1] == pytest.approx(0.65)
    msgs = " | ".join(m for m, _f, _d in events)
    assert "Downloading torch 50 MB/100 MB" in msgs
    assert "10.0 MB/s" in msgs and "ETA 0:00:05" in msgs
    assert "Installing CUDA torch" in msgs
    assert any(d.get("log_tail") and
               any("Collecting torch" in x for x in d["log_tail"])
               for _m, _f, d in events)
    assert all(not d.get("stall") for _m, _f, d in events)


def test_stall_flagged_not_killed(tmp_path):
    events = _run(tmp_path, "stall", heartbeat_s=0.3,
                  stall_after_s=0.8)
    stalled = [(m, d) for m, _f, d in events if d.get("stall")]
    assert stalled, events
    assert "no output for" in stalled[0][0]
    assert "Cancel then Retry resumes from pip cache" in stalled[0][0]
    assert stalled[0][1]["last_output_age_s"] >= 0
    assert events[-1][1] == pytest.approx(0.65)  # completed anyway


def test_fail_names_exit_and_log_tail(tmp_path):
    script = tmp_path / "fakepip.py"; script.write_text(FAKE)
    with pytest.raises(RuntimeError, match="no compatible") as exc:
        gpu_probe._pip_install(
            [sys.executable, "-u", str(script), "fail"],
            label="CUDA torch")
    assert "No matching distribution" in str(exc.value)
    assert "resumes from the pip cache" in str(exc.value)


def test_cancel_kills(tmp_path):
    script = tmp_path / "fakepip.py"; script.write_text(FAKE)
    cancel = threading.Event()
    threading.Timer(0.6, cancel.set).start()
    started = time.monotonic()
    from amvfx.pipeline import CancelledError
    with pytest.raises(CancelledError, match="Retry resumes"):
        gpu_probe._pip_install(
            [sys.executable, "-u", str(script), "hang"],
            label="CUDA torch", cancel_event=cancel,
            heartbeat_s=0.3)
    assert time.monotonic() - started < 10


def test_parser_formats():
    s = gpu_probe._PipState("CUDA torch")
    s.feed("Collecting torch==2.9.0")
    assert s.stage == "resolving"
    s.feed("Downloading https://x/torch-2.9.whl (2,501.2 MB)")
    assert s.total == pytest.approx(2501.2e6)
    # rich bar, common unit
    assert s.feed("━━━ 1.2/2.5 GB 45.2 MB/s eta 0:00:29")
    assert "1.20 GB/2.50 GB" in s.message()
    assert "45.2 MB/s" in s.message() and "ETA 0:00:29" in s.message()
    # classic pip bar
    s2 = gpu_probe._PipState("x")
    s2.feed("Downloading torch-2.9.whl (100.0 MB)")
    assert s2.feed(" 50% |████| 50.0MB/100.0MB 10MB/s eta 0:00:05")
    assert s2.downloaded == pytest.approx(50e6)


def _facts():
    return {"nvidia": {"present": True, "name": "GTX 1660 SUPER",
                       "vram_gb": 6.0, "driver": "560.94",
                       "compute_cap": "7.5", "gpus": []},
            "torch": {"installed": True, "version": "2.9+cpu",
                      "cuda_build": None, "cuda_available": False,
                      "arch_list": [], "verified": None},
            "onnx": {"installed": True, "version": "1.23",
                     "providers": ["CPUExecutionProvider"],
                     "usable": {}},
            "env": {}, "python": sys.executable, "platform": "win32"}


def _info(torch_ok=True, onnx_ok=True):
    return {"torch_version": "2.9.0+cu126" if torch_ok else "2.9+cpu",
            "cuda_build": "12.6" if torch_ok else None,
            "available": torch_ok, "verified": torch_ok,
            "name": "GTX 1660 SUPER", "arch_list": ["sm_75"],
            "providers": ["CUDAExecutionProvider"] if onnx_ok
            else ["CPUExecutionProvider"],
            "onnx_version": "1.23",
            "onnx_usable": {"CUDAExecutionProvider": True}
            if onnx_ok else {},
            "python": sys.executable, "python_version": "3.12.0",
            "distributions": {"torch": "2.9.0",
                              "onnxruntime-gpu": "1.26.0"}
            if onnx_ok else {"torch": "2.9.0",
                             "onnxruntime": "1.23.0"},
            "error": ""}


def test_already_installed_skips_pip(monkeypatch):
    monkeypatch.setattr(gpu_probe, "nvidia_smi_probe",
                        lambda: _facts()["nvidia"])
    monkeypatch.setattr(gpu_probe, "_fresh_cuda_probe",
                        lambda: _info())
    def boom(*a, **k):
        raise AssertionError("pip spawned for already-installed")
    monkeypatch.setattr(gpu_probe, "_pip_install", boom)
    msgs = []
    out = gpu_probe.install_cuda_torch(
        progress=lambda m, f: msgs.append((m, f)))  # old 2-arg cb
    assert out["already"] and out["verified"]
    assert "Already installed — CUDA ready" in msgs[-1][0]
    assert "2.9.0+cu126" in msgs[-1][0]


def test_partial_installs_only_missing(monkeypatch):
    monkeypatch.setattr(gpu_probe, "nvidia_smi_probe",
                        lambda: _facts()["nvidia"])
    probes = iter([_info(torch_ok=True, onnx_ok=False), _info(), _info()])
    monkeypatch.setattr(gpu_probe, "_fresh_cuda_probe",
                        lambda: next(probes))
    calls = []
    monkeypatch.setattr(gpu_probe, "_pip_install",
                        lambda cmd, *a, **k: calls.append(cmd))
    out = gpu_probe.install_cuda_torch()
    assert out["verified"] and len(calls) == 2
    assert "uninstall" in calls[0]
    assert any("onnxruntime" in c for c in calls[1])
    assert not any(c == "torch" for c in calls[1])
    assert "--progress-bar" in calls[1] and "-u" in calls[1]
    assert "--no-cache-dir" not in calls[1]


def test_partial_torch_only_and_force(monkeypatch):
    monkeypatch.setattr(gpu_probe, "nvidia_smi_probe",
                        lambda: _facts()["nvidia"])
    probes = iter([_info(torch_ok=False, onnx_ok=True), _info(), _info()])
    monkeypatch.setattr(gpu_probe, "_fresh_cuda_probe",
                        lambda: next(probes))
    calls = []
    monkeypatch.setattr(gpu_probe, "_pip_install",
                        lambda cmd, *a, **k: calls.append(cmd))
    gpu_probe.install_cuda_torch()
    assert len(calls) == 1 and "torch" in calls[0]
    # force reinstalls both even when verified
    probes = iter([_info(), _info(), _info(), _info()])
    monkeypatch.setattr(gpu_probe, "_fresh_cuda_probe",
                        lambda: next(probes))
    calls.clear()
    gpu_probe.install_cuda_torch(force=True)
    assert len(calls) == 3  # torch, uninstall variants, ONNX
    assert "--force-reinstall" in calls[0]
    assert "uninstall" in calls[1]
    assert "--force-reinstall" not in calls[2]


def test_job_record_and_ui_pins():
    job, _ev = desktop_api._register_job("install-cuda-torch", {})
    try:
        assert job["log_tail"] == [] and job["stall"] is False
        assert "last_output_age_s" in job and "detail" in job
    finally:
        desktop_api.JOBS.pop(job["id"], None)
    app = (ROOT / "desktop/renderer/app.js").read_text()
    for needle in ("cudaJobHtml", "install-cuda-retry",
                   "install-cuda-force", "Force reinstall",
                   "Already installed — CUDA ready",
                   "data-cuda-logtail", "resumes from pip cache",
                   "Math.max(job.percent"):
        assert needle in app, needle
    src = (ROOT / "amvfx/gpu_probe.py").read_text()
    for needle in ("FORCE_COLOR", "PYTHONUNBUFFERED",
                   "stderr=subprocess.STDOUT", "taskkill"):
        assert needle in src, needle
    assert "--no-cache-dir" not in src
