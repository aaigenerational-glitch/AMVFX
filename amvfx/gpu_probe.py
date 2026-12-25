"""GPU detection truth (v0.315.3).

John's GTX 1660 Super Ti 6 GB with CUDA installed read as "needs
a CUDA/MPS GPU visible" because the old probe only asked torch
(and only ran nvidia-smi when torch already saw the card). This
module probes every layer independently and diagnoses the exact
blocker:

* nvidia-smi: card name, VRAM, driver, compute capability
  (sm_75 Turing for a 1660) -- the hardware truth.
* torch: version, CUDA build (None = CPU-only wheel),
  is_available, device name/VRAM/capability, arch list, and a
  tiny CUDA tensor op before claiming CUDA works.
* onnxruntime: providers present vs actually usable -- a tiny
  Identity model runs on the claimed provider before it is
  called ready (present-but-broken CUDA/cuDNN is named).
* DirectML / MPS as their own routes.

``diagnose(facts)`` is pure and matrix-tested; the headline is
"GTX 1660 Super Ti 6GB — CUDA ready" or the exact blocker + fix
step, never a generic "need GPU".
"""
import base64
import os
import re
import subprocess
import sys
import time

# Tiny Identity ONNX model (opset 13), generated with onnx helper;
# used only to prove a provider can create a session and run.
_TINY_ONNX = base64.b64decode(
    "CA46OgoQCgF4EgF5IghJZGVudGl0eRIEdGlueVoPCgF4EgoKCAgBEgQKAggB"
    "Yg8KAXkSCgoICAESBAoCCAFCBAoAEA0=")

_CACHE = {"at": 0.0, "facts": None}
CUDA_WHEEL_INDEX = "https://download.pytorch.org/whl/cu128"
# Minimum Windows driver per CUDA wheel family (generic NVIDIA, not
# one card): pick the newest family the installed driver can run.
_CUDA_FAMILIES = ((128, 570.86), (126, 560.76), (124, 551.61), (121, 531.14), (118, 522.06))
def cuda_wheel_index(driver=""):
    try: d=float(str(driver).strip())
    except Exception: return CUDA_WHEEL_INDEX
    for fam,minimum in _CUDA_FAMILIES:
        if d>=minimum: return f"https://download.pytorch.org/whl/cu{fam}"
    return "https://download.pytorch.org/whl/cu118"
def _driver_ok(driver,cuda_build):
    try: d=float(driver); fam=int(round(float(cuda_build)*10))
    except Exception: return None
    for f,minimum in _CUDA_FAMILIES:
        if fam>=f: return d>=minimum
    return True
def arch_compatible(sm,arch_list):
    if not sm or not arch_list: return None
    if sm in arch_list: return True
    m=re.fullmatch(r"sm_(\d)(\d)",sm)
    if not m: return False
    major,minor=int(m.group(1)),int(m.group(2))
    for a in arch_list:
        mm=re.fullmatch(r"(?:sm|compute)_(\d)(\d)",str(a))
        if mm and int(mm.group(1))==major and int(mm.group(2))<=minor: return True
    return False


def nvidia_smi_probe(runner=None):
    """Hardware truth from nvidia-smi, or {present: False, ...}."""
    out = {"present": False, "name": "", "vram_gb": None,
           "driver": "", "compute_cap": "", "error": "", "gpus": []}
    run = runner or (lambda cmd: subprocess.run(
        cmd, capture_output=True, text=True, timeout=10))
    try:
        proc = run(["nvidia-smi",
                    "--query-gpu=name,memory.total,driver_version,"
                    "compute_cap",
                    "--format=csv,noheader,nounits"])
    except Exception as exc:
        out["error"] = f"nvidia-smi not runnable: {exc}"
        return out
    if getattr(proc, "returncode", 1) != 0:
        tail = (getattr(proc, "stderr", "") or "").strip()
        out["error"] = ("nvidia-smi failed"
                        + (f": {tail.splitlines()[-1]}" if tail
                           else f" (exit {proc.returncode})"))
        return out
    line = (proc.stdout or "").strip().splitlines()
    if not line:
        out["error"] = "nvidia-smi reported no GPU"
        return out
    for row in line:
        parts=[p.strip() for p in row.split(",")]
        if len(parts)<4: continue
        gpu={"name":parts[0],"driver":parts[2],"compute_cap":parts[3],"vram_gb":None}
        try: gpu["vram_gb"]=round(float(parts[1])/1024,1)
        except ValueError: pass
        out["gpus"].append(gpu)
    if not out["gpus"]:
        out["error"]=f"unparsable nvidia-smi output: {line[0]!r}"; return out
    out.update(present=True,**out["gpus"][0]); return out


def torch_probe(torch_mod=None, verify=False):
    probe = {"installed": False, "version": "", "cuda_build": None,
             "cuda_available": False, "mps_available": False,
             "device_count": 0, "device_name": "", "vram_gb": None,
             "capability": "", "arch_list": [], "verified": None, "file": "",
             "error": ""}
    if torch_mod is None:
        try:
            import torch as torch_mod
        except Exception as exc:
            probe["error"] = str(exc)
            return probe
    torch = torch_mod
    probe["installed"] = True
    probe["file"] = str(getattr(torch,"__file__","") or "")
    probe["version"] = str(getattr(torch, "__version__", "") or "")
    probe["cuda_build"] = getattr(
        getattr(torch, "version", None), "cuda", None)
    try:
        probe["cuda_available"] = bool(torch.cuda.is_available())
    except Exception as exc:
        probe["error"] = f"torch.cuda.is_available() raised: {exc}"
    try:
        probe["device_count"] = int(torch.cuda.device_count())
    except Exception:
        pass
    try:
        probe["mps_available"] = bool(
            getattr(torch.backends, "mps", None)
            and torch.backends.mps.is_available())
    except Exception:
        pass
    try:
        probe["arch_list"] = list(torch.cuda.get_arch_list())
    except Exception:
        pass
    if probe["cuda_available"]:
        try:
            props = torch.cuda.get_device_properties(0)
            probe["device_name"] = str(props.name)
            probe["vram_gb"] = round(
                props.total_memory / 1073741824, 1)
            probe["capability"] = f"{props.major}.{props.minor}"
        except Exception as exc:
            probe["error"] = f"device properties failed: {exc}"
        if verify:
            try:
                x = torch.zeros(1, device="cuda") + 1
                torch.cuda.synchronize()
                probe["verified"] = bool(float(x.item()) == 1.0)
            except Exception as exc:
                probe["verified"] = False
                probe["error"] = (f"tiny CUDA tensor op failed: "
                                  f"{exc}")
    return probe


def onnx_probe(ort_mod=None, verify=False):
    probe = {"installed": False, "version": "", "file": "", "providers": [],
             "usable": {}, "error": ""}
    if ort_mod is None:
        try:
            import onnxruntime as ort_mod
        except Exception as exc:
            probe["error"] = str(exc)
            return probe
    ort = ort_mod
    probe["installed"] = True
    probe["file"] = str(getattr(ort,"__file__","") or "")
    probe["version"] = str(getattr(ort, "__version__", "") or "")
    try:
        probe["providers"] = list(ort.get_available_providers())
    except Exception as exc:
        probe["error"] = f"get_available_providers failed: {exc}"
        return probe
    if verify:
        import numpy as np
        for provider in ("CUDAExecutionProvider",
                         "DmlExecutionProvider",
                         "CoreMLExecutionProvider"):
            if provider not in probe["providers"]:
                continue
            try:
                opts = ort.SessionOptions()
                opts.log_severity_level = 3
                sess = ort.InferenceSession(
                    _TINY_ONNX, sess_options=opts,
                    providers=[provider])
                actual = sess.get_providers()
                out = sess.run(None, {"x": np.ones(
                    (1,), dtype=np.float32)})[0]
                probe["usable"][provider] = {
                    "ok": provider in actual
                    and float(out[0]) == 1.0,
                    "actual": actual,
                    "error": "" if provider in actual else
                    f"session fell back to {actual}"}
            except Exception as exc:
                probe["usable"][provider] = {
                    "ok": False, "actual": [], "error": str(exc)}
    return probe


def probe_all(verify=False, use_cache=False):
    if use_cache and _CACHE["facts"] is not None and \
            time.time() - _CACHE["at"] < 60:
        return _CACHE["facts"]
    facts = {"nvidia": nvidia_smi_probe(),
             "torch": torch_probe(verify=verify),
             "onnx": onnx_probe(verify=verify),
             "env": {k: os.environ.get(k) for k in
                     ("CUDA_VISIBLE_DEVICES", "CUDA_PATH")
                     if os.environ.get(k)},
             "python": sys.executable,
             "platform": sys.platform}
    _CACHE.update(at=time.time(), facts=facts)
    return facts


def _sm(cap):
    cap = str(cap or "").strip()
    if re.fullmatch(r"\d+\.\d+", cap):
        major, minor = cap.split(".")
        return f"sm_{major}{minor}"
    return ""


def diagnose(facts, torch_preference="auto"):
    """Pure diagnosis: headline, blockers+fixes, 6GB defaults."""
    nv = facts.get("nvidia") or {}
    th = facts.get("torch") or {}
    ox = facts.get("onnx") or {}
    env = facts.get("env") or {}
    python = facts.get("python") or sys.executable
    blockers = []
    name = nv.get("name") or th.get("device_name") or ""
    vram = nv.get("vram_gb") or th.get("vram_gb")
    cap = nv.get("compute_cap") or th.get("capability") or ""
    sm = _sm(cap)
    card = (f"{name} {vram:g}GB" if name and vram else name)
    cuda_ready = bool(th.get("cuda_available")
                      and th.get("verified") is not False)
    providers = ox.get("providers") or []
    usable = ox.get("usable") or {}

    def provider_ok(p):
        if p not in providers:
            return False
        info = usable.get(p)
        return True if info is None else bool(info.get("ok"))

    onnx_cuda = provider_ok("CUDAExecutionProvider")
    onnx_dml = provider_ok("DmlExecutionProvider")
    onnx_coreml = provider_ok("CoreMLExecutionProvider")

    wheel = cuda_wheel_index(nv.get("driver"))
    if nv.get("present"):
        if torch_preference == "cpu":
            pass
        elif not th.get("installed"):
            blockers.append({
                "cause": f"{card} found by nvidia-smi (driver "
                         f"{nv.get('driver')}), but torch is not "
                         "installed in this environment "
                         f"({python})",
                "fix": "Generate with the gpu profile installs "
                       "GPU deps, or Library > Models > Install "
                       "GPU profile"})
        elif not th.get("cuda_build"):
            blockers.append({
                "cause": f"{card} found by nvidia-smi (driver "
                         f"{nv.get('driver')}, {sm or cap}), but "
                         f"torch {th.get('version')} is a "
                         "CPU-only build (torch.version.cuda is "
                         "None) -- that is why CUDA is invisible",
                "fix": f"install the CUDA torch build into this "
                       f"venv: {python} -m pip install --upgrade "
                       f"torch --force-reinstall --index-url {wheel} "
                       "(System Check offers this as one click: "
                       "Install CUDA torch)",
                "action": "install-cuda-torch"})
        elif not th.get("cuda_available"):
            hidden = env.get("CUDA_VISIBLE_DEVICES")
            if hidden is not None and str(hidden).strip() in ("", "-1", "NoDevFiles") or (hidden is not None and str(hidden).strip().isdigit() and int(str(hidden).strip()) >= max(1,len(nv.get("gpus") or [1]))):
                cause = (f"CUDA_VISIBLE_DEVICES={hidden!r} hides "
                         f"the {card} from torch")
                fix = ("unset CUDA_VISIBLE_DEVICES (or set it "
                       "to 0) and relaunch AMVFX")
            elif sm and th.get("arch_list") and arch_compatible(sm, th["arch_list"]) is False:
                cause = (f"torch CUDA {th.get('cuda_build')} "
                         f"build has no {sm} kernels (arch list: "
                         f"{', '.join(th['arch_list'])}) for the "
                         f"{card}")
                fix = (f"install a torch CUDA build with {sm} "
                       f"support: {python} -m pip install "
                       f"--force-reinstall torch --index-url {wheel} "
                       "(one click: Install CUDA runtime)")
                blockers.append({"cause": cause, "fix": fix, "action": "install-cuda-torch"}); cause=None
            else:
                cause = (f"{card} found by nvidia-smi (driver "
                         f"{nv.get('driver')}), torch is a CUDA "
                         f"{th.get('cuda_build')} build, but "
                         "torch.cuda.is_available() is False -- "
                         "driver too old for this CUDA build, or "
                         "CUDA DLLs not on PATH")
                fix = ("update the NVIDIA driver to the latest "
                       "for this card, relaunch, and re-check; "
                       "if it persists reinstall torch from "
                       f"{wheel} (one click: Install CUDA runtime)")
            if cause: blockers.append({"cause": cause, "fix": fix, **({"action":"install-cuda-torch"} if "reinstall torch" in fix else {})})
        elif th.get("verified") is False:
            blockers.append({
                "cause": f"torch sees the {card} but a tiny CUDA "
                         f"op failed: {th.get('error')}",
                "fix": "update the NVIDIA driver / reinstall "
                       "the CUDA torch build, then re-check"})
        # ONNX side, independently.
        if ox.get("installed") and not onnx_cuda:
            if "CUDAExecutionProvider" in providers:
                err = (usable.get("CUDAExecutionProvider")
                       or {}).get("error", "")
                blockers.append({
                    "cause": "onnxruntime lists "
                             "CUDAExecutionProvider but a tiny "
                             "inference on it failed"
                             + (f": {err}" if err else "")
                             + " -- CUDA/cuDNN DLL mismatch, so "
                               "alpha/depth fall back to CPU",
                    "fix": "reinstall onnxruntime-gpu matching "
                           "your CUDA, or use DirectML: "
                           f"{python} -m pip install "
                           "onnxruntime-directml (Windows)", "action": "install-cuda-torch"})
            elif not onnx_dml:
                blockers.append({
                    "cause": f"onnxruntime {ox.get('version')} "
                             "is a CPU build (providers: "
                             f"{', '.join(providers) or 'none'}) "
                             f"-- alpha/depth cannot use the "
                             f"{card}",
                    "fix": f"{python} -m pip install "
                           "onnxruntime-gpu (CUDA) or "
                           "onnxruntime-directml (Windows "
                           "DirectML) (one click: Install CUDA runtime)",
                    "action": "install-cuda-torch"})
    elif th.get("mps_available"):
        pass
    elif not th.get("cuda_available"):
        blockers.append({
            "cause": "no NVIDIA GPU found by nvidia-smi"
                     + (f" ({nv.get('error')})"
                        if nv.get("error") else "")
                     + " and torch reports no CUDA/MPS device",
            "fix": "if this machine has an NVIDIA card, install/"
                   "repair its driver so nvidia-smi runs, then "
                   "re-check; otherwise the lite profile is the "
                   "CPU route"})

    if torch_preference == "cpu" and (onnx_cuda or onnx_dml):
        headline = f"{card} — ONNX GPU ready; torch pinned to CPU by Settings switch"
    elif cuda_ready and (onnx_cuda or onnx_dml):
        headline = f"{card} — CUDA ready"
    elif cuda_ready:
        headline = (f"{card} — CUDA ready for Marigold; "
                    "alpha/depth ONNX still on CPU (see fix)")
    elif onnx_dml and card:
        headline = (f"{card} — DirectML ready for alpha/depth; "
                    "Marigold CUDA blocked (see fix)")
    elif th.get("mps_available"):
        headline = "Apple MPS — GPU ready"
    elif card:
        headline = f"{card} — GPU present but blocked (see fix)"
    else:
        headline = "No GPU detected — CPU (lite profile)"

    small_vram = bool(vram and vram <= 6.5)
    defaults = {
        "vram_gb": vram,
        "small_vram": small_vram,
        "onnx_fp16": small_vram and (onnx_cuda or onnx_dml),
        "marigold_slicing": True,
        "note": (f"{vram:g}GB VRAM class: FP16 ONNX on, "
                 "Marigold attention/VAE slicing (tiling) on, "
                 "alpha 512 unless Quality is picked"
                 if small_vram else
                 "attention/VAE slicing on for Marigold"),
    }
    return {"headline": headline, "card": card, "name": name,
            "vram_gb": vram, "compute_cap": cap, "sm": sm,
            "driver": nv.get("driver", ""),
            "cuda_ready": cuda_ready, "gpu_ready": bool(cuda_ready or th.get("mps_available") or onnx_dml or onnx_coreml), "torch_preference": torch_preference, "python": python, "wheel_index": wheel if nv.get("present") else CUDA_WHEEL_INDEX, "gpus": nv.get("gpus") or [], "onnx_cuda": onnx_cuda,
            "onnx_directml": onnx_dml, "onnx_coreml": onnx_coreml,
            "mps": bool(th.get("mps_available")),
            "blockers": blockers, "defaults": defaults,
            "facts": facts}


def builds(facts=None):
    facts=facts or probe_all(use_cache=True); th=facts.get("torch") or {}; ox=facts.get("onnx") or {}
    rows=[{"name":"python","installed":True,"version":".".join(map(str,sys.version_info[:3])),"build":facts.get("python") or sys.executable,"detail":facts.get("platform","")},
          {"name":"torch","installed":bool(th.get("installed")),"version":th.get("version",""),"build":(f"cuda {th.get('cuda_build')}" if th.get("cuda_build") else "cpu" if th.get("installed") else "not installed"),"detail":th.get("device_name") or th.get("file") or th.get("error","")},
          {"name":"onnxruntime","installed":bool(ox.get("installed")),"version":ox.get("version",""),"build":", ".join(ox.get("providers") or []) or "not installed","detail":ox.get("file") or ox.get("error","")}]
    try:
        from importlib import metadata
        for name in ("diffusers","transformers","accelerate","safetensors"):
            try: v=metadata.version(name)
            except Exception: v=""
            rows.append({"name":name,"installed":bool(v),"version":v,"build":"installed" if v else "not installed","detail":""})
    except Exception: pass
    return rows

def gpu_summary(verify=False, use_cache=True, torch_preference="auto"):
    facts=probe_all(verify=verify, use_cache=use_cache)
    diag=diagnose(facts, torch_preference=torch_preference); diag["builds"]=builds(facts); return diag


def _pip_install(cmd, progress=None, cancel_event=None, label="CUDA runtime"):
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    started = time.monotonic()
    while True:
        try:
            _out, stderr = proc.communicate(timeout=0.5); break
        except subprocess.TimeoutExpired:
            if cancel_event is not None and cancel_event.is_set():
                proc.terminate()
                try: proc.communicate(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill(); proc.communicate()
                from .pipeline import CancelledError
                raise CancelledError(f"{label} install cancelled - pip was stopped; run it again to resume")
            if progress: progress(f"Installing {label}… {int(time.monotonic()-started)}s elapsed", 0.1)
    if proc.returncode != 0:
        raise RuntimeError(f"{label} install failed. Run manually: {' '.join(cmd)}\n{(stderr or '')[-800:]}")

def install_cuda_torch(progress=None, cancel_event=None):
    """Install CUDA torch + GPU ONNX into THIS interpreter (the exact
    one the engine runs), driver-matched wheel family, force-reinstall
    so a newer CPU wheel cannot no-op, verify in a FRESH interpreter
    with a tiny CUDA tensor op; fail loudly if not verified."""
    facts = probe_all(); diag = diagnose(facts)
    if not facts["nvidia"].get("present"):
        raise RuntimeError("no NVIDIA GPU found by nvidia-smi -- installing CUDA torch would not help; " + diag["headline"])
    wheel = cuda_wheel_index(facts["nvidia"].get("driver"))
    torch_ok = bool(facts["torch"].get("cuda_build") and facts["torch"].get("cuda_available"))
    providers = facts["onnx"].get("providers") or []
    onnx_ok = any(p in providers for p in ("CUDAExecutionProvider", "DmlExecutionProvider"))
    if torch_ok and onnx_ok:
        return {"installed": False, "already": True, "verified": True, "headline": diag["headline"], "python": sys.executable}
    if not torch_ok:
        if progress: progress(f"Installing CUDA torch from {wheel} into {sys.executable} (large download)…", 0.1)
        _pip_install([sys.executable, "-m", "pip", "install", "--force-reinstall", "torch", "--index-url", wheel], progress, cancel_event, "CUDA torch")
    if not onnx_ok:
        pkg = "onnxruntime-directml" if sys.platform.startswith("win") else "onnxruntime-gpu"
        if progress: progress(f"Installing {pkg} so alpha/depth use the GPU too…", 0.6)
        _pip_install([sys.executable, "-m", "pip", "install", "--force-reinstall", pkg], progress, cancel_event, pkg)
    if progress: progress("Verifying CUDA in a fresh interpreter…", 0.9)
    check = subprocess.run([sys.executable, "-c",
        "import torch, json, sys\n"
        "ok=False; name=''\n"
        "try:\n x=torch.zeros(1,device='cuda')+1; torch.cuda.synchronize(); ok=float(x.item())==1.0; name=torch.cuda.get_device_name(0)\n"
        "except Exception as e: name=str(e)\n"
        "try:\n import onnxruntime as ort; prov=ort.get_available_providers()\n"
        "except Exception: prov=[]\n"
        "print(json.dumps({'cuda_build':torch.version.cuda,'available':torch.cuda.is_available(),'verified':ok,'name':name,'providers':prov,'python':sys.executable,'torch_file':torch.__file__}))"],
        capture_output=True, text=True, timeout=180)
    import json
    try: info = json.loads((check.stdout or "").strip().splitlines()[-1])
    except Exception: info = {}
    _CACHE.update(at=0.0, facts=None)
    verified = bool(info.get("available") and info.get("verified"))
    detail = (f"{info.get('name')} CUDA build {info.get('cuda_build')} available={info.get('available')} "
              f"providers={info.get('providers')} python={info.get('python') or sys.executable}")
    if not verified:
        raise RuntimeError("CUDA runtime installed into " + sys.executable + " but fresh-interpreter verification failed: " + detail + " " + (check.stderr or "")[-400:] + " Check driver vs wheel family " + wheel + " and CUDA_VISIBLE_DEVICES, then re-run Install CUDA runtime.")
    if progress: progress(f"CUDA runtime verified: {detail}", 1.0)
    return {"installed": True, "verified": True, "detail": detail, "python": sys.executable, "wheel_index": wheel,
            "note": "restart the engine (button in System) so AMVFX imports the new CUDA torch"}
