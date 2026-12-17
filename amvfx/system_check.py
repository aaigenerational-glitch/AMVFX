"""System Check: GPU, memory, disk, ffmpeg, models -- one report.

Benchmarked against EZFrames' panel System Check (2026-12-15):
before a long generate, show what the machine can actually do and
name the fix for anything missing. Read-only; never installs.
"""
import os
import shutil
import sys


def _ram_gb():
    try:
        with open("/proc/meminfo") as fh:
            for line in fh:
                if line.startswith("MemTotal:"):
                    return round(int(line.split()[1]) / 1048576, 1)
    except OSError:
        pass
    try:
        import ctypes
        class _MS(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong),
                        ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong),
                        ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong),
                        ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong),
                        ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("ullAvailExtendedVirtual",
                         ctypes.c_ulonglong)]
        ms = _MS()
        ms.dwLength = ctypes.sizeof(_MS)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(
                ctypes.byref(ms)):
            return round(ms.ullTotalPhys / 1073741824, 1)
    except Exception:
        pass
    # macOS has neither /proc nor windll -- the RAM row used to
    # vanish silently there. sysctl is the documented source.
    try:
        import subprocess
        out = subprocess.run(
            ["sysctl", "-n", "hw.memsize"], capture_output=True,
            text=True, timeout=5)
        if out.returncode == 0 and out.stdout.strip().isdigit():
            return round(int(out.stdout.strip()) / 1073741824, 1)
    except Exception:
        pass
    return None


def system_check(app_dir=None):
    rows = []

    def row(name, status, detail, fix=""):
        rows.append({"name": name, "status": status,
                     "detail": detail, "fix": fix})

    row("Python", "ok", sys.version.split()[0])

    providers = []
    try:
        import onnxruntime as ort
        providers = ort.get_available_providers()
    except Exception as exc:
        row("ONNX Runtime", "error", f"not importable ({exc})",
            "run the installer Repair")
    gpu_providers = [p for p in providers
                     if p not in ("CPUExecutionProvider",
                                  "AzureExecutionProvider")]
    if providers:
        if gpu_providers:
            row("GPU (ONNX)", "ok", ", ".join(gpu_providers))
        else:
            row("GPU (ONNX)", "warn",
                "CPU only -- alpha/depth run on CPU",
                "install onnxruntime-gpu / DirectML build for "
                "your card, or use Ultra Fast")

    try:
        import torch
        if torch.cuda.is_available():
            props = torch.cuda.get_device_properties(0)
            vram = round(props.total_memory / 1073741824, 1)
            row("GPU (torch/Marigold)", "ok",
                f"{props.name}, {vram} GB VRAM")
            if vram < 6:
                row("VRAM", "warn",
                    f"{vram} GB -- Marigold may run out of memory",
                    "use lite profile or Speed/Ultra settings")
        elif getattr(torch.backends, "mps", None) and \
                torch.backends.mps.is_available():
            row("GPU (torch/Marigold)", "ok", "Apple MPS")
        else:
            row("GPU (torch/Marigold)", "warn",
                "no CUDA/MPS -- Marigold runs on CPU (slow)",
                "install a CUDA torch build, or use lite profile")
    except Exception:
        row("GPU (torch/Marigold)", "warn",
            "torch not installed -- gpu profile will install it "
            "on first use",
            "nothing to do, or use lite profile to skip it")

    ram = _ram_gb()
    if ram:
        row("RAM", "ok" if ram >= 8 else "warn", f"{ram} GB",
            "" if ram >= 8 else "close other apps during "
            "generation")
    else:
        row("RAM", "warn", "could not read installed memory",
            "check your OS system info; 8 GB+ recommended")

    target = app_dir or os.getcwd()
    try:
        free = shutil.disk_usage(target).free / 1073741824
        row("Disk free", "ok" if free >= 10 else "warn",
            f"{free:.1f} GB free on the app drive ({target})",
            "" if free >= 10 else "models install beside the app "
            "and passes need room; free space on this drive or "
            "point the output folder at another one")
    except OSError as exc:
        row("Disk free", "error", str(exc))

    from . import ffmpeg_tools
    status = ffmpeg_tools.ffmpeg_status(app_dir)
    if status.get("available"):
        row("FFmpeg", "ok", str(status.get("path") or "found"))
    else:
        row("FFmpeg", "warn",
            "not found -- sequence/EXR still work; video output "
            "auto-installs it",
            "Generate > Install / repair FFmpeg")

    return {"ok": all(r["status"] != "error" for r in rows),
            "rows": rows}
