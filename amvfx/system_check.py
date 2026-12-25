"""System Check: GPU, memory, disk, ffmpeg, models -- one report.

Benchmarked against EZFrames' panel System Check (2026-12-15):
before a long generate, show what the machine can actually do and
name the fix for anything missing. Read-only; never installs.

Truth rules (v0.229.0): the ONNX row names the provider AMVFX will
actually choose (devices.select_onnx_providers: CUDA > DirectML >
CoreML > CPU, or the user's provider preference tried first with
the fallback named -- v0.238.0, with the FP16 precision that would
actually run) -- any other non-CPU provider the runtime reports
(OpenVINO, TensorRT, ...) is named as present-but-not-selected, not
read as "GPU ok". Models are reported per pass, and lite/gpu x
ultra/speed/balanced/quality each get a ready / needs-X verdict.
``ok`` is True only when every row is ok; ``status`` is the worst
row status ("ok"/"warn"/"error") and the UIs honour it -- a check
full of warnings no longer reports ok=True. The disk row measures
the app/install folder, never the caller's cwd.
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


def default_app_dir():
    """The install folder (parent of the amvfx package).

    The CLI used to measure disk on os.getcwd(), so running
    ``python -m amvfx system-check`` from another drive reported
    that drive's free space as "the app drive"."""
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


# Wired model id -> (row label, passes it serves). Pass-aware: a
# missing IID model blocks basecolor/roughness/metallic/specular
# only, a missing alpha-quality model blocks Quality alpha only --
# "models: 3/5 installed" never said which passes would stall.
PASS_MODELS = (
    ("alpha", "alpha 512", "alpha (Ultra/Speed/Balanced)"),
    ("alpha-quality", "alpha 1024",
     "alpha (Quality / alpha-quality)"),
    ("depth", "depth", "depth, ao, lite normal"),
    ("normals", "Marigold normals", "normal (gpu profile)"),
    ("iid", "Marigold IID",
     "basecolor, roughness, metallic, specular (gpu profile)"),
)

SPEED_PROFILES = ("ultra", "speed", "balanced", "quality")


def _torch_probe():
    """What torch/Marigold can actually use, driver/build included."""
    probe = {"installed": False, "version": "", "cuda_build": None,
             "cuda_available": False, "mps_available": False,
             "device_name": "", "vram_gb": None, "driver": "",
             "error": ""}
    try:
        import torch
    except Exception as exc:
        probe["error"] = str(exc)
        return probe
    probe["installed"] = True
    probe["version"] = str(getattr(torch, "__version__", "") or "")
    probe["cuda_build"] = getattr(
        getattr(torch, "version", None), "cuda", None)
    try:
        probe["cuda_available"] = bool(torch.cuda.is_available())
    except Exception:
        probe["cuda_available"] = False
    try:
        probe["mps_available"] = bool(
            getattr(torch.backends, "mps", None)
            and torch.backends.mps.is_available())
    except Exception:
        probe["mps_available"] = False
    if probe["cuda_available"]:
        try:
            props = torch.cuda.get_device_properties(0)
            probe["device_name"] = str(props.name)
            probe["vram_gb"] = round(
                props.total_memory / 1073741824, 1)
        except Exception:
            pass
        # Driver version is the missing half of "GPU not working"
        # reports; nvidia-smi is the documented source. Best
        # effort: absence never sinks the check.
        try:
            import subprocess
            out = subprocess.run(
                ["nvidia-smi", "--query-gpu=driver_version",
                 "--format=csv,noheader"],
                capture_output=True, text=True, timeout=5)
            if out.returncode == 0 and out.stdout.strip():
                probe["driver"] = out.stdout.strip().splitlines()[0]
        except Exception:
            pass
    return probe


def profile_verdicts(facts):
    """lite/gpu x speed-profile ready / needs-X verdicts (pure).

    facts: onnx_ok, onnx_gpu, chosen_provider, torch (probe dict),
    models {model_id: state}, gpu_deps_missing [names],
    disk_free_gb (float or None). A verdict is ready only when a
    full-pass generate at that profile/speed would run without a
    download, a repair, or a silent CPU fallback for a GPU stage.
    Lite on CPU is ready (that is its design); gpu on CPU is not.
    """
    models = facts.get("models") or {}
    torch_probe = facts.get("torch") or {}
    verdicts = []

    def model_need(model_id, label):
        state = models.get(model_id, "missing")
        if state == "installed":
            return None
        if state == "partial":
            return f"{label} model repaired (partial download)"
        return f"{label} model installed"

    for profile in ("lite", "gpu"):
        for speed in SPEED_PROFILES:
            needs = []
            if not facts.get("onnx_ok"):
                needs.append("onnxruntime installed "
                             "(installer Repair)")
            alpha_id = ("alpha-quality" if speed == "quality"
                        else "alpha")
            alpha_label = ("alpha 1024" if speed == "quality"
                           else "alpha 512")
            wanted = [(alpha_id, alpha_label), ("depth", "depth")]
            if profile == "gpu":
                wanted += [("normals", "Marigold normals"),
                           ("iid", "Marigold IID")]
            model_needs = [n for n in (model_need(m, lbl)
                                       for m, lbl in wanted) if n]
            needs += model_needs
            if model_needs:
                free = facts.get("disk_free_gb")
                if free is not None and free < 10:
                    needs.append(
                        f"disk space on the app drive to install "
                        f"models ({free:.1f} GB free)")
            if profile == "gpu":
                deps = facts.get("gpu_deps_missing") or []
                if deps:
                    needs.append("GPU Python deps installed ("
                                 + ", ".join(deps) + ")")
                elif not (torch_probe.get("cuda_available")
                          or torch_probe.get("mps_available")):
                    # Exact blocker, never generic "need GPU"
                    # (v0.315.3): card + cause + fix step.
                    diag = facts.get("gpu_diagnosis") or {}
                    blockers = diag.get("blockers") or []
                    if blockers:
                        needs.append(
                            "GPU visible to torch: "
                            + blockers[0]["cause"]
                            + " -- fix: " + blockers[0]["fix"])
                    else:
                        needs.append(
                            "a CUDA/MPS GPU visible to torch "
                            "(check the GPU driver / torch "
                            "build) -- Marigold would run on CPU")
                vram = torch_probe.get("vram_gb")
                if vram is not None and vram < 6:
                    needs.append(
                        f"6 GB+ VRAM for Marigold (have {vram} GB) "
                        "or the lite profile / Speed settings")
                if facts.get("onnx_ok") and not facts.get("onnx_gpu"):
                    needs.append(
                        "an ONNX GPU provider (CUDA/DirectML/"
                        "CoreML) -- alpha/depth would run on CPU")
            onnx_dev = facts.get("chosen_provider") or "CPU"
            if profile == "gpu":
                if torch_probe.get("cuda_available"):
                    torch_dev = (torch_probe.get("device_name")
                                 or "CUDA")
                elif torch_probe.get("mps_available"):
                    torch_dev = "Apple MPS"
                else:
                    torch_dev = "CPU"
                device = (f"alpha/depth on {onnx_dev}, "
                          f"Marigold on {torch_dev}")
            else:
                device = f"alpha/depth on {onnx_dev}"
            # VRAM-mode label (reel reference: light 2-4 GB /
            # full 6-8 GB classes). Estimated class from the
            # profile's model sizes, NOT a measurement on this
            # machine -- labelled as such wherever shown.
            if profile == "lite" or speed in ("ultra", "speed"):
                vram_mode = "light (~2-4 GB VRAM class, est.)"
            else:
                vram_mode = "full (~6-8 GB VRAM class, est.)"
            verdicts.append({
                "vram_mode": vram_mode,
                "profile": profile,
                "speed_profile": speed,
                "ready": not needs,
                "status": "ready" if not needs else "needs",
                "needs": needs,
                "detail": (("ready -- " + device if not needs
                            else "needs " + "; ".join(needs))
                           + f" [{vram_mode}]"),
                "device": device,
            })
    return verdicts


def system_check(app_dir=None, providers=None, torch_probe=None,
                 model_states=None, gpu_deps_missing=None,
                 ram_gb=None, disk_free_gb=None, ffmpeg=None,
                 include_workspace=True, device="auto",
                 provider_preference="auto", fp16=False,
                 gpu_facts=None, torch_preference="auto"):
    """One readiness report. Probe arguments are injectable for
    tests (None = probe the real machine); include_workspace=False
    skips the workspace scan."""
    from . import devices
    app_dir = app_dir or default_app_dir()
    rows = []

    def row(name, status, detail, fix=""):
        rows.append({"name": name, "status": status,
                     "detail": detail, "fix": fix})

    row("Python", "ok", sys.version.split()[0])

    # ---- ONNX: the provider AMVFX will actually choose ----
    onnx_ok = True
    onnx_version = ""
    if providers is None:
        try:
            import onnxruntime as ort
            providers = list(ort.get_available_providers())
            onnx_version = str(getattr(ort, "__version__", "") or "")
        except Exception as exc:
            onnx_ok = False
            providers = []
            row("ONNX Runtime", "error",
                f"not importable ({exc}) -- alpha/depth cannot run",
                "run the installer Repair")
    providers = list(providers)
    device = devices.validate_device(device)
    provider_preference = devices.validate_provider_preference(
        provider_preference)
    fp16 = devices.validate_fp16(fp16)
    _chosen_list, onnx_info = devices.select_onnx_providers(
        device, available=providers,
        provider_preference=provider_preference, fp16=fp16)
    chosen_provider = onnx_info["provider"]
    selectable = {p for p, _label in devices.ONNX_GPU_PROVIDERS}
    ignored = [p for p in providers
               if p not in selectable
               and p != devices.CPU_PROVIDER]
    if onnx_ok:
        available_text = ", ".join(providers) or "none reported"
        pref_text = (f"; provider preference: {provider_preference}"
                     if provider_preference != "auto" else "")
        precision_text = (
            f"; precision {onnx_info['precision']}"
            + (f" (FP16 requested, mode "
               f"{onnx_info['fp16_mode']})"
               if fp16 and onnx_info["fp16_applied"] else ""))
        fallback = onnx_info.get("fallback_reason")
        precision_fb = onnx_info.get("precision_fallback_reason")
        # A preference/precision fallback is a warning even when a
        # GPU provider still runs: the user asked for DirectML/FP16
        # and is getting something else, named here.
        fell_back = bool(
            (fallback and provider_preference != "auto")
            or precision_fb)
        if onnx_info["is_gpu"] and not fell_back:
            row("ONNX provider (chosen)", "ok",
                f"{chosen_provider} chosen for alpha/depth"
                + (f" (onnxruntime {onnx_version})"
                   if onnx_version else "")
                + pref_text + precision_text
                + f"; available: {available_text}")
        elif onnx_info["is_gpu"]:
            detail = (f"{chosen_provider} chosen for alpha/depth"
                      + pref_text + precision_text
                      + f"; available: {available_text}")
            for reason in (fallback, precision_fb):
                if reason:
                    detail += f" -- {reason}"
            row("ONNX provider (chosen)", "warn", detail,
                "install the preferred provider's onnxruntime "
                "build, or set the ONNX provider preference to "
                "auto")
        else:
            if fallback and provider_preference != "auto":
                detail = (f"{chosen_provider} chosen for "
                          f"alpha/depth{pref_text}{precision_text}"
                          f" -- {fallback}")
            else:
                detail = (f"{chosen_provider} chosen for alpha/depth "
                          "-- no CUDA/DirectML/CoreML provider in "
                          "this onnxruntime install (available: "
                          f"{available_text}){pref_text}"
                          f"{precision_text}")
            if precision_fb:
                detail += f" -- {precision_fb}"
            if ignored:
                detail += ("; " + ", ".join(ignored)
                           + " present but AMVFX does not select "
                             "it, so alpha/depth still run on CPU")
            row("ONNX provider (chosen)", "warn", detail,
                "install onnxruntime-gpu (CUDA), "
                "onnxruntime-directml (Windows) or a CoreML build "
                "(macOS) for GPU alpha/depth, or use Ultra Fast")

    # ---- torch / Marigold, driver and build named ----
    probe = torch_probe if torch_probe is not None else _torch_probe()
    # GPU diagnosis (v0.315.3): nvidia-smi hardware truth + torch
    # build + ONNX provider usable, exact blocker + fix.
    from . import gpu_probe as _gpu
    if gpu_facts is None and torch_probe is None:
        gpu_facts = _gpu.probe_all(verify=True)
    if gpu_facts is None:
        gpu_facts = {
            "nvidia": {"present": bool(probe.get("device_name")),
                       "name": probe.get("device_name", ""),
                       "vram_gb": probe.get("vram_gb"),
                       "driver": probe.get("driver", ""),
                       "compute_cap": probe.get(
                           "capability", ""), "error": ""},
            "torch": probe,
            "onnx": {"installed": onnx_ok, "version": onnx_version,
                     "providers": providers, "usable": {},
                     "error": ""},
            "env": {}, "python": sys.executable}
    gpu_diag = _gpu.diagnose(gpu_facts, torch_preference=torch_preference); gpu_diag["builds"]=_gpu.builds(gpu_facts)
    row("GPU", "ok" if not gpu_diag["blockers"] else "warn",
        gpu_diag["headline"]
        + (f" (driver {gpu_diag['driver']}, {gpu_diag['sm']})"
           if gpu_diag["driver"] and gpu_diag["sm"] else "")
        + f"; {gpu_diag['defaults']['note']}",
        "; ".join(b["fix"] for b in gpu_diag["blockers"]))
    if not probe.get("installed"):
        row("GPU (torch/Marigold)", "warn",
            "torch not installed -- the gpu profile installs it "
            "on first use; Marigold passes cannot run yet",
            "Generate with the gpu profile (one-time install), "
            "or use the lite profile to skip it")
    elif probe.get("cuda_available"):
        detail = (f"{probe.get('device_name') or 'CUDA device'}"
                  + (f", {probe['vram_gb']} GB VRAM"
                     if probe.get("vram_gb") is not None else "")
                  + (f", driver {probe['driver']}"
                     if probe.get("driver") else "")
                  + (f" (torch {probe['version']}, CUDA build "
                     f"{probe['cuda_build']})"
                     if probe.get("version") else ""))
        row("GPU (torch/Marigold)", "ok", detail)
        vram = probe.get("vram_gb")
        if vram is not None and vram < 6:
            row("VRAM", "warn",
                f"{vram} GB -- Marigold may run out of memory",
                "use lite profile or Speed/Ultra settings")
    elif probe.get("mps_available"):
        row("GPU (torch/Marigold)", "ok",
            "Apple MPS"
            + (f" (torch {probe['version']})"
               if probe.get("version") else ""))
    else:
        if probe.get("cuda_build"):
            detail = (f"torch {probe.get('version') or ''} is a "
                      f"CUDA {probe['cuda_build']} build but "
                      "reports no CUDA device -- the GPU/driver "
                      "is not visible to it, so Marigold runs on "
                      "CPU (slow)")
            fix = ("update/repair the NVIDIA driver, then "
                   "re-check; or use the lite profile")
        else:
            detail = (f"torch {probe.get('version') or ''} is a "
                      "CPU build (no CUDA) and no MPS device -- "
                      "Marigold runs on CPU (slow)")
            fix = ("install a CUDA torch build for your card, "
                   "or use the lite profile")
        row("GPU (torch/Marigold)", "warn", detail.strip(), fix)

    # ---- GPU Python deps (find_spec only, never imports) ----
    from . import models_library
    deps_missing = (list(gpu_deps_missing)
                    if gpu_deps_missing is not None
                    else models_library.gpu_deps_missing())
    if deps_missing:
        row("GPU Python deps", "warn",
            "missing: " + ", ".join(deps_missing)
            + " -- gpu-profile passes cannot run yet",
            "Generate with the gpu profile installs them "
            "(one-time), or Models tab > Install GPU profile")
    else:
        row("GPU Python deps", "ok",
            ", ".join(models_library.GPU_DEPS) + " present")

    # ---- models, pass-aware ----
    if model_states is None:
        model_states = {}
        for model_id, _label, _passes in PASS_MODELS:
            entry = models_library.catalog_entry(model_id)
            try:
                model_states[model_id] = models_library.model_state(
                    entry["repo"])["state"]
            except Exception:
                model_states[model_id] = "missing"
    for model_id, label, passes in PASS_MODELS:
        state = model_states.get(model_id, "missing")
        entry = models_library.catalog_entry(model_id) or {}
        repo = entry.get("repo", model_id)
        if state == "installed":
            row(f"Model {label}", "ok",
                f"installed ({repo}) -- serves {passes}")
        elif state == "partial":
            row(f"Model {label}", "warn",
                f"partial download ({repo}) -- {passes} cannot "
                "run until it is whole",
                "Models tab > reinstall/repair this model "
                "(Generate also repairs it on first use)")
        else:
            row(f"Model {label}", "warn",
                f"not installed ({repo}) -- {passes} will "
                "download it on first use",
                "Models tab > install, or just Generate "
                "(auto-installs)")

    ram = _ram_gb() if ram_gb is None else ram_gb
    if ram:
        row("RAM", "ok" if ram >= 8 else "warn", f"{ram} GB",
            "" if ram >= 8 else "close other apps during "
            "generation")
    else:
        row("RAM", "warn", "could not read installed memory",
            "check your OS system info; 8 GB+ recommended")

    # Disk: the app/install drive, never the caller's cwd.
    free = disk_free_gb
    if free is None:
        try:
            free = shutil.disk_usage(app_dir).free / 1073741824
        except OSError as exc:
            row("Disk free", "error",
                f"could not read free space on the app drive "
                f"({app_dir}): {exc}",
                "check the install folder exists and is "
                "readable, or reinstall AMVFX")
    if free is not None:
        row("Disk free", "ok" if free >= 10 else "warn",
            f"{free:.1f} GB free on the app drive ({app_dir})",
            "" if free >= 10 else "models install beside the app "
            "and passes need room; free space on this drive or "
            "point the output folder at another one")

    if ffmpeg is None:
        from . import ffmpeg_tools
        ffmpeg = ffmpeg_tools.ffmpeg_status(app_dir)
    if ffmpeg.get("available"):
        row("FFmpeg", "ok", str(ffmpeg.get("path") or "found"))
    else:
        row("FFmpeg", "warn",
            "not found -- sequence/EXR still work; video output "
            "auto-installs it",
            "Generate > Install / repair FFmpeg")

    # ---- per-profile verdicts ----
    verdicts = profile_verdicts({
        "onnx_ok": onnx_ok,
        "onnx_gpu": bool(onnx_info["is_gpu"]),
        "chosen_provider": chosen_provider,
        "torch": probe,
        "gpu_diagnosis": gpu_diag,
        "models": model_states,
        "gpu_deps_missing": deps_missing,
        "disk_free_gb": free,
    })
    for verdict in verdicts:
        row(f"Verdict {verdict['profile']}/"
            f"{verdict['speed_profile']}",
            "ok" if verdict["ready"] else "warn",
            verdict["detail"],
            "" if verdict["ready"] else
            "needs: " + "; ".join(verdict["needs"]))

    # Workspace truth (research queue #15): cache size, incomplete
    # downloads, staging orphans, missing history jobs. Read-only
    # -- System Check names the reclaimable bytes and the confirmed
    # cleanup command; it does not delete anything itself. A workspace scan failure must not sink the
    # whole check, so it degrades to a warning row.
    workspace = None
    if include_workspace:
        try:
            from . import workspace_report
            workspace = workspace_report.workspace_report(
                app_dir=app_dir)
            cache = workspace["model_cache"]
            stale = cache["stale_incomplete_count"]
            row("Model cache",
                "warn" if stale else "ok",
                f"{cache['total_human']} in {cache['dir']}"
                + (f"; {stale} stale incomplete download(s) "
                   f"({workspace_report._fmt_bytes(cache['stale_incomplete_bytes'])})"
                   if stale else "")
                + (f"; {cache['active_incomplete_count']} active "
                   "partial download(s)"
                   if cache["active_incomplete_count"] else ""),
                "Models tab Clean up, or python -m amvfx "
                "workspace-cleanup (dry run first, --confirm "
                "deletes stale incomplete files older than 7 "
                "days)" if stale else "")
            orphans = workspace["staging_orphan_count"]
            missing = len(workspace["history"]["missing"])
            row("Workspace",
                "warn" if (orphans or missing) else "ok",
                f"{orphans} staging orphan(s) "
                f"({workspace_report._fmt_bytes(workspace['staging_orphan_bytes'])}), "
                f"{missing} history job(s) missing on disk",
                "run: python -m amvfx workspace-report for paths "
                "and ages; python -m amvfx workspace-cleanup "
                "dry-runs deleting old staging orphans "
                "(--confirm deletes, nothing auto-deleted)"
                if (orphans or missing) else "")
        except Exception as exc:
            row("Workspace", "warn",
                f"workspace report failed ({exc})",
                "run: python -m amvfx workspace-report to see "
                "the error")

    # ok means ok: any warn/error row makes the check not-ok, and
    # status names the worst row so UIs cannot paint warnings as
    # success.
    if any(r["status"] == "error" for r in rows):
        status = "error"
    elif any(r["status"] == "warn" for r in rows):
        status = "warn"
    else:
        status = "ok"
    return {"ok": status == "ok", "status": status, "rows": rows,
            "verdicts": verdicts, "app_dir": app_dir,
            "chosen_provider": chosen_provider,
            "available_providers": providers,
            "provider_preference": provider_preference, "torch_device": torch_preference, "builds": gpu_diag.get("builds") or [],
            "precision": onnx_info.get("precision", "fp32"),
            "precision_requested":
                onnx_info.get("precision_requested", "fp32"),
            "onnx_info": onnx_info,
            "gpu": {k: v for k, v in gpu_diag.items()
                    if k != "facts"},
            "workspace": workspace}
