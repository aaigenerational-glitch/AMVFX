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
                if hasattr(ort, "preload_dlls"):
                    try: ort.preload_dlls()
                    except Exception: pass
                opts = ort.SessionOptions()
                opts.log_severity_level = 3
                # DirectML requires sequential + no mem pattern.
                opts.enable_mem_pattern = False
                try:
                    opts.execution_mode = \
                        ort.ExecutionMode.ORT_SEQUENTIAL
                except Exception:
                    pass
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



# ---- CUDA runtime install (v0.321.0: streaming pip progress) ----
# Root cause of John's stuck-at-10%: the old _pip_install looped on
# proc.communicate(timeout=0.5) -- which re-reads NOTHING until exit
# (stdout/stderr pipes unread: output buffered, and a chatty pip can
# fill the pipe and deadlock) -- while reporting a fixed 0.1. A
# 2-3 GB torch wheel therefore sat at "10%" for the whole download.
#
# pip progress format (pip 24 source, _internal/cli/progress_bars.py
# + cmdoptions.py): --progress-bar takes only on|off (no "raw");
# "on" renders a rich bar: "<bar> 1.2/2.5 GB 45.2 MB/s eta 0:00:29".
# Rich only live-renders to a terminal; piped, it prints just the
# final line. FORCE_COLOR=1 makes rich's Console treat the pipe as a
# terminal (rich/console.py is_terminal), so updates stream as
# \r-separated ANSI lines we strip and parse. Older pip's classic
# bar ("45% |...| 1.1GB/2.5GB 12MB/s eta ...") is parsed too.
import collections as _collections
import queue as _queue
import threading as _threading

_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\][^\x07]*\x07")
_SIZE_RE = r"([\d,]+(?:\.\d+)?)\s*(kB|KB|MB|GB|B)"
_UNIT_BYTES = {"b": 1, "kb": 1000, "mb": 1000 ** 2, "gb": 1000 ** 3}
STALL_AFTER_S = 90.0
PIP_TIMEOUT_S = 45 * 60  # generous hard cap, named in the error


def _to_bytes(value, unit):
    try:
        return float(str(value).replace(",", "")) * \
            _UNIT_BYTES.get(str(unit).lower(), 1)
    except (TypeError, ValueError):
        return None


def _fmt_mb(nbytes):
    if nbytes is None:
        return "?"
    return f"{nbytes / 1000 ** 2:.0f} MB" if nbytes < 1000 ** 3 \
        else f"{nbytes / 1000 ** 3:.2f} GB"


def _emit(progress, message, fraction, detail=None):
    """Progress callback, backward compatible: old 2-arg callbacks
    (message, fraction) keep working; new ones also get detail."""
    if not progress:
        return
    try:
        import inspect
        params = [p for p in inspect.signature(progress).parameters
                  .values() if p.kind in (p.POSITIONAL_ONLY,
                                          p.POSITIONAL_OR_KEYWORD,
                                          p.VAR_POSITIONAL)]
        takes_detail = len(params) >= 3 or any(
            p.kind == p.VAR_POSITIONAL for p in params)
    except (TypeError, ValueError):
        takes_detail = False
    if takes_detail:
        progress(message, fraction, detail or {})
    else:
        progress(message, fraction)


class _PipState:
    """Parsed pip output -> stage label + truthful fraction."""

    def __init__(self, label):
        self.label = label
        self.stage = "resolving"
        self.package = ""
        self.downloaded = 0.0       # cumulative bytes, all packages
        self.total = 0.0            # cumulative known bytes
        self._pkg_done = {}         # package -> bytes counted done
        self._pkg_total = {}
        self.speed = ""
        self.eta = ""
        self.pkg_index = 0        # rich install bar: 9/10 [torch]
        self.pkg_count = 0
        self.pkg_current = ""
        self.detail = f"Resolving {label}…"
        self.last_byte_move = None  # monotonic, set by caller clock

    def _recount(self):
        self.downloaded = sum(self._pkg_done.values())
        self.total = sum(self._pkg_total.values())

    def fraction(self):
        """Fraction of this pip run, or None when unknown (caller
        then uses stage floor + elapsed, never fake-complete)."""
        if self.stage == "resolving":
            return 0.02
        if self.stage == "downloading":
            if self.total > 0:
                return 0.05 + 0.78 * min(1.0,
                                         self.downloaded / self.total)
            return None
        if self.stage == "installing":
            # Bytes are already downloaded; the last slice is
            # unpacking/installing, paced by package count (9/10
            # [torch] = last, biggest wheel) -- never package
            # count alone for the whole run.
            if self.pkg_count > 0:
                return 0.83 + 0.12 * min(
                    1.0, self.pkg_index / self.pkg_count)
            return 0.88
        if self.stage == "done":
            return 1.0
        return None

    def message(self):
        if self.stage == "installing":
            msg = f"Installing {self.label} (unpacking wheels — " \
                "disk activity, no download)"
            if self.pkg_count > 0:
                msg += (f" — package {self.pkg_index}/"
                        f"{self.pkg_count}")
                if self.pkg_current:
                    msg += f" [{self.pkg_current}]"
                if self.pkg_index >= self.pkg_count:
                    msg += " (last package, usually the biggest)"
            if self.total > 0:
                msg += f" · {_fmt_mb(self.downloaded)} downloaded"
            return msg
        if self.stage == "downloading" and self.total > 0:
            msg = (f"Downloading {self.package or self.label} "
                   f"{_fmt_mb(self.downloaded)}/{_fmt_mb(self.total)}")
            if self.speed:
                msg += f" · {self.speed}"
            if self.eta:
                msg += f" · ETA {self.eta}"
            return msg
        return self.detail

    def feed(self, line):
        """Parse one pip line (ANSI already stripped). Returns True
        if bytes moved."""
        text = line.strip()
        if not text:
            return False
        low = text.lower()
        moved = False
        # Rich install bar redraw: "------ --- 9/10 [torch]".
        # pip redraws this many times/sec while unpacking the
        # current wheel; parse the count, never log the redraw.
        m = re.search(r"(\d+)\s*/\s*(\d+)\s*\[([^\]]+)\]", text)
        if m and not re.search(_SIZE_RE, text):
            self.pkg_index = int(m.group(1))
            self.pkg_count = int(m.group(2))
            self.pkg_current = m.group(3).strip()
            if self.stage != "done":
                self.stage = "installing"
            self.detail = self.message()
            return False
        m = re.match(r"Collecting\s+([A-Za-z0-9_.\-]+)", text)
        if m:
            self.stage, self.package = "resolving", m.group(1)
            self.detail = f"Resolving {self.package}…"
            return False
        m = re.match(r"(?:Downloading|Using cached)\s+(\S+)"
                     r"(?:\s+\(" + _SIZE_RE + r"\))?", text)
        if m:
            name = m.group(1).rstrip("/").split("/")[-1]
            pkg = re.split(r"[-_]\d", name)[0] or name
            self.stage, self.package = "downloading", pkg
            if m.group(2):
                total = _to_bytes(m.group(2), m.group(3))
                if total:
                    self._pkg_total[pkg] = max(
                        total, self._pkg_total.get(pkg, 0))
                    if low.startswith("using cached"):
                        self._pkg_done[pkg] = self._pkg_total[pkg]
                        moved = True
                    self._recount()
            self.detail = self.message()
            return moved
        # Rich bar: "... 1.2/2.5 GB 45.2 MB/s eta 0:00:29" (the
        # DownloadColumn prints done/total in ONE unit) or classic
        # pip: "45% |...| 1.1GB/2.5GB" / "|...| 2.5 GB 12 MB/s eta".
        m = re.search(_SIZE_RE + r"\s*/\s*" + _SIZE_RE, text)
        if m:
            done = _to_bytes(m.group(1), m.group(2))
            total = _to_bytes(m.group(3), m.group(4))
            # Rich "1.2/2.5 GB": first number has no unit of its own
            # in some renderings -- handled by the pattern below.
            if done is not None and total:
                pkg = self.package or self.label
                prev = self._pkg_done.get(pkg, 0)
                self._pkg_total[pkg] = max(
                    total, self._pkg_total.get(pkg, 0))
                self._pkg_done[pkg] = max(prev, min(done, total))
                moved = self._pkg_done[pkg] > prev
                self.stage = "downloading"
                self._recount()
        else:
            m = re.search(r"([\d,]+(?:\.\d+)?)\s*/\s*" + _SIZE_RE, text)
            if m:
                total = _to_bytes(m.group(2), m.group(3))
                done = _to_bytes(m.group(1), m.group(3))
                if done is not None and total:
                    pkg = self.package or self.label
                    prev = self._pkg_done.get(pkg, 0)
                    self._pkg_total[pkg] = max(
                        total, self._pkg_total.get(pkg, 0))
                    self._pkg_done[pkg] = max(prev, min(done, total))
                    moved = self._pkg_done[pkg] > prev
                    self.stage = "downloading"
                    self._recount()
            else:
                m = re.search(r"(\d+(?:\.\d+)?)\s*%", text)
                if m and self.total > 0 and \
                        self.stage == "downloading":
                    pkg = self.package or self.label
                    done = self._pkg_total.get(pkg, 0) * \
                        float(m.group(1)) / 100.0
                    prev = self._pkg_done.get(pkg, 0)
                    if done > prev:
                        self._pkg_done[pkg] = done
                        moved = True
                        self._recount()
        m = re.search(_SIZE_RE + r"/s\b", text)
        if m:
            self.speed = f"{m.group(1)} {m.group(2)}/s"
        m = re.search(r"eta\s+(\d+:\d{2}(?::\d{2})?)", low)
        if m:
            self.eta = m.group(1)
        if low.startswith(("installing collected packages",
                           "attempting uninstall", "uninstalling",
                           "building wheel", "preparing metadata",
                           "running setup.py")):
            self.stage = "installing"
            self.detail = f"Installing {self.label}…"
        elif low.startswith("successfully installed"):
            self.stage = "done"
            self.detail = f"Installed {self.label}: " + \
                text.split("installed", 1)[-1].strip()[:160]
        elif low.startswith("requirement already satisfied"):
            self.detail = text[:160]
        elif self.stage == "downloading":
            self.detail = self.message()
        return moved


# Lines worth showing John: real pip events only. Rich redraws
# (bar glyphs, "9/10 [torch]", byte bars) are progress, not log.
_LOG_PREFIXES = (
    "collecting", "downloading", "using cached",
    "installing collected packages", "successfully installed",
    "successfully built", "requirement already satisfied",
    "attempting uninstall", "uninstalling", "building wheel",
    "preparing metadata", "running setup.py", "looking in indexes",
    "obtaining", "installing build dependencies",
    "getting requirements", "checking if build",
    "created wheel", "stored in directory", "resolved",
    "error", "warning", "failed", "note:", "pip's dependency",
    "dependency conflicts", "no matching distribution",
    "could not find", "hash mismatch",
)
_BAR_GLYPHS = set("-━─═╸╹|/\\()[]{}<>#=+*·. \t")


def _is_progress_redraw(clean):
    """True for rich/classic progress-bar redraw lines: byte bars,
    package-count bars ("------ --- 9/10 [torch]"), bare bar
    glyphs. These update the stage label; they must never flood
    the install log (John's v0.321.0 log was 40 copies of 9/10)."""
    text = clean.strip()
    if not text:
        return True
    if re.search(r"\d+\s*/\s*\d+\s*\[[^\]]+\]", text) and \
            not re.search(_SIZE_RE, text):
        return True
    if re.search(_SIZE_RE + r"\s*/\s*" + _SIZE_RE, text):
        return True
    if re.search(r"[\d,]+(?:\.\d+)?\s*/\s*" + _SIZE_RE, text):
        return True
    low = text.lower()
    if "eta" in low and "/s" in low:
        return True
    if re.search(r"^\s*\d+(?:\.\d+)?\s*%\s*[|\[]", text):
        return True
    # Mostly bar glyphs/dashes once digits and spaces are removed.
    residue = re.sub(r"[\d\s]", "", text)
    if residue and all(ch in _BAR_GLYPHS for ch in residue):
        return True
    return False


def _meaningful_log_line(clean):
    """Log tail = real events only, deduped by caller."""
    if _is_progress_redraw(clean):
        return False
    low = clean.strip().lower()
    return low.startswith(_LOG_PREFIXES)



class PipInstallError(RuntimeError):
    """A known pip failure with its tail attached. Callers/UI must
    show this plain cause -- never rewrap it as 'lost track'."""

    def __init__(self, message, *, label="", cmd=None,
                 returncode=None, log_tail=None, kind="pip"):
        super().__init__(message)
        self.label = label
        self.cmd = list(cmd or [])
        self.returncode = returncode
        self.log_tail = list(log_tail or [])
        self.kind = kind


def _classify_pip_failure(label, cmd, returncode, tail):
    """Plain cause + fix for a pip failure, from its own tail."""
    text = "\n".join(tail or [])
    low = text.lower()
    if any(s in low for s in (
            "winerror 5", "winerror 32", "access is denied",
            "permission denied", "being used by another process",
            "file is in use", "cannot uninstall", "could not install packages due to an oserror")):
        kind = "locked"
        cause = (f"{label} could not replace files that are "
                 "locked/in use (the running AMVFX engine had "
                 "onnxruntime/torch DLLs loaded, or antivirus/another "
                 "app is holding them)")
        fix = ("Retry: AMVFX now installs in an isolated helper "
               "with the engine stopped, then restarts it. Close "
               "other AMVFX/AE copies if it repeats")
    elif any(s in low for s in (
            "no matching distribution", "could not find a version",
            "requires python", "not a supported wheel",
            "no module named pip")):
        kind = "incompatible"
        cause = (f"no compatible {label} wheel for this Python/"
                 "platform was found by pip")
        fix = ("AMVFX will try the other ONNX GPU variant / restore "
               "CPU ONNX; check the Python version in System Check "
               "(3.11-3.13 is the supported intersection)")
    elif any(s in low for s in (
            "dependencyconflict", "dependency conflict",
            "incompatible", "resolutionimpossible",
            "cannot install")):
        kind = "conflict"
        cause = f"pip resolver conflict while installing {label}"
        fix = ("AMVFX uninstalls every onnxruntime variant first "
               "(they share one module and must never co-exist), "
               "then installs one pinned variant; Retry resumes "
               "from the pip cache")
    elif any(s in low for s in (
            "connection", "timed out", "timeout", "ssl",
            "temporary failure", "name resolution", "403", "429")):
        kind = "network"
        cause = f"network/download failure while installing {label}"
        fix = "check the connection, then Retry (pip cache resumes)"
    else:
        kind = "pip"
        cause = f"{label} install failed (pip exit {returncode})"
        fix = ("Retry resumes from the pip cache; the pip tail "
               "below is the exact failure")
    tail_text = "\n".join((tail or [])[-12:])
    message = (f"{cause}. Fix: {fix}. Retry resumes from the pip "
               f"cache; manual command: {' '.join(cmd or [])}"
               + (f"\npip tail:\n{tail_text}" if tail_text else ""))
    return kind, message


def _kill_tree(proc):
    """Terminate pip and its children; Windows taskkill /T first
    (pip spawns build/download children terminate() alone misses)."""
    if proc.poll() is not None:
        return
    if sys.platform.startswith("win"):
        try:
            subprocess.run(["taskkill", "/PID", str(proc.pid),
                            "/T", "/F"], capture_output=True,
                           timeout=10)
        except Exception:
            pass
    try:
        proc.terminate()
    except Exception:
        pass
    try:
        proc.wait(timeout=5)
        return
    except Exception:
        pass
    try:
        proc.kill()
    except Exception:
        pass
    try:
        proc.wait(timeout=5)
    except Exception:
        pass


def _pip_install(cmd, progress=None, cancel_event=None,
                 label="CUDA runtime", base=0.05, span=0.80,
                 stall_after_s=STALL_AFTER_S, timeout_s=PIP_TIMEOUT_S,
                 heartbeat_s=1.0, clock=time.monotonic, popen=None):
    """Run pip streaming: merged stderr->stdout read chunk-wise in a
    reader thread (never blocks on a full pipe), parsed byte
    progress mapped into [base, base+span], heartbeat at least every
    heartbeat_s with elapsed + last-output age, stall flag after
    stall_after_s with no output AND no byte movement (warns, does
    not kill before timeout_s). Cancel kills the process tree;
    retry reuses the pip cache (cache kept)."""
    env = dict(os.environ)
    env.update(PYTHONUNBUFFERED="1",
               PIP_DISABLE_PIP_VERSION_CHECK="1",
               FORCE_COLOR="1", COLUMNS="160")
    env.pop("NO_COLOR", None)
    spawn = popen or subprocess.Popen
    proc = spawn(cmd, stdout=subprocess.PIPE,
                 stderr=subprocess.STDOUT, env=env)
    chunks = _queue.Queue()

    def reader():
        try:
            while True:
                data = proc.stdout.read1(8192) \
                    if hasattr(proc.stdout, "read1") \
                    else proc.stdout.read(8192)
                if not data:
                    break
                chunks.put(data)
        except Exception:
            pass
        finally:
            chunks.put(None)

    _threading.Thread(target=reader, daemon=True).start()
    state = _PipState(label)
    log_tail = _collections.deque(maxlen=40)
    raw_tail = _collections.deque(maxlen=80)
    started = clock()
    last_output = started
    last_move = started
    last_change = started
    last_change_key = None
    best = base
    buf = ""
    eof = False

    def emit(now, force_msg=None):
        nonlocal best
        frac = state.fraction()
        if frac is None:
            # Unknown size: stage floor + slow elapsed creep capped
            # well below the next stage -- never fake-complete.
            floor = 0.05 if state.stage == "downloading" else 0.02
            frac = floor + min(0.03, (now - started) / 600.0 * 0.03)
        overall = base + span * max(0.0, min(1.0, frac))
        best = max(best, overall)
        age = now - last_output
        # Stall = no output, OR progress frozen (same package
        # 9/10 redrawn forever / no byte movement) past the
        # threshold. Unpacking the last wheel legitimately takes
        # minutes on a slow disk, so guidance is wait-vs-cancel,
        # never an automatic kill.
        frozen = (now - last_change) >= stall_after_s and \
            state.stage in ("downloading", "installing")
        stall = frozen or (age >= stall_after_s and
                           (now - last_move) >= stall_after_s)
        msg = force_msg or state.message()
        if stall:
            msg = (f"{msg} — no progress / no output for "
                   f"{max(1, int(now - last_change))}s (last "
                   f"output {int(age)}s ago). Unpacking can be "
                   "slow; "
                   "give it a few minutes, or Cancel then Retry resumes "
                   "from pip cache, finished pieces stay "
                   "installed. Antivirus scanning the wheel is a "
                   "common cause.")
        detail = {"stage": state.stage, "phase": state.stage,
                  "detail": msg,
                  "package": state.package,
                  "pkg_index": state.pkg_index,
                  "pkg_count": state.pkg_count,
                  "pkg_current": state.pkg_current,
                  # Unpacking has no byte stream: bar shimmers
                  # (indeterminate) instead of freezing at e.g.
                  # 58% while the last wheel installs.
                  "indeterminate": state.stage == "installing",
                  "downloaded_mb": round(state.downloaded / 1e6, 1),
                  "total_mb": round(state.total / 1e6, 1),
                  "speed": state.speed, "eta": state.eta,
                  "elapsed_s": int(now - started),
                  "last_output_age_s": int(age), "stall": bool(stall),
                  "log_tail": list(log_tail),
                  "error_tail": list(raw_tail)[-20:]}
        _emit(progress, msg, best, detail)
        return detail

    emit(started)
    last_emit = started
    while True:
        now = clock()
        if cancel_event is not None and cancel_event.is_set():
            _kill_tree(proc)
            from .pipeline import CancelledError
            raise CancelledError(
                f"{label} install cancelled — pip was stopped; "
                "Retry resumes from the pip cache")
        if now - started > timeout_s:
            _kill_tree(proc)
            raise PipInstallError(
                f"{label} install timed out after "
                f"{int(timeout_s // 60)} min (hard cap) — last "
                f"output {int(now - last_output)}s ago. Retry "
                "resumes from the pip cache.\n"
                + "\n".join(list(raw_tail)[-12:]),
                label=label, cmd=cmd, log_tail=list(raw_tail),
                kind="timeout")
        try:
            data = chunks.get(timeout=0.1)
        except _queue.Empty:
            data = b""
        now = clock()
        if data is None:
            eof = True
        elif data:
            last_output = now
            buf += data.decode("utf-8", "replace") \
                if isinstance(data, (bytes, bytearray)) else data
            parts = re.split(r"[\r\n]+", buf)
            buf = parts.pop() if parts else ""
            for part in parts:
                clean = _ANSI_RE.sub("", part).strip()
                if not clean:
                    continue
                # Rich redraws ("------ --- 9/10 [torch]") are
                # progress, not log: parse them into the stage
                # label, keep only meaningful events, deduped.
                prev_stage = state.stage
                if state.feed(clean):
                    last_move = now
                key = (state.stage, state.pkg_index,
                       round(state.downloaded), state.package)
                if key != last_change_key:
                    last_change_key = key
                    last_change = now
                if not _is_progress_redraw(clean):
                    line = clean[:500]
                    if not raw_tail or raw_tail[-1] != line:
                        raw_tail.append(line)
                if _meaningful_log_line(clean):
                    line = clean[:300]
                    if not log_tail or log_tail[-1] != line:
                        log_tail.append(line)
                if state.stage != prev_stage:
                    # Stage transitions (installing/done) are never
                    # swallowed by the emit throttle, even when pip
                    # prints them in one chunk.
                    emit(now)
                    emit._stage = state.stage
                    last_emit = now
            if now - last_emit >= 0.15 or \
                    state.stage != getattr(emit, "_stage", None):
                emit(now)
                emit._stage = state.stage
                last_emit = now
        if eof and proc.poll() is not None:
            break
        if now - last_emit >= heartbeat_s:
            emit(now)
            last_emit = now
    if buf.strip():
        clean = _ANSI_RE.sub("", buf).strip()
        if clean:
            state.feed(clean)
            if not _is_progress_redraw(clean):
                raw_tail.append(clean[:500])
            if _meaningful_log_line(clean):
                line = clean[:300]
                if not log_tail or log_tail[-1] != line:
                    log_tail.append(line)
    if proc.returncode != 0:
        kind, message = _classify_pip_failure(
            label, cmd, proc.returncode, list(raw_tail))
        raise PipInstallError(
            message, label=label, cmd=cmd,
            returncode=proc.returncode,
            log_tail=list(raw_tail), kind=kind)
    state.stage = "done"
    emit(clock())
    return {"log_tail": list(log_tail),
                  "error_tail": list(raw_tail)[-20:]}


_FRESH_PROBE_SRC = (
    "import base64, json, sys\n"
    "from importlib import metadata as _md\n"
    "info={'torch_version':'','cuda_build':None,'available':False,"
    "'verified':False,'name':'','arch_list':[],'providers':[],"
    "'onnx_version':'','onnx_usable':{},'python':sys.executable,"
    "'torch_file':'','error':'','distributions':{},"
    "'python_version':'.'.join(map(str,sys.version_info[:3]))}\n"
    "for _n in ('torch','onnxruntime','onnxruntime-gpu',"
    "'onnxruntime-directml'):\n"
    " try: info['distributions'][_n]=_md.version(_n)\n"
    " except Exception: pass\n"
    "try:\n import torch\n"
    " info.update(torch_version=torch.__version__,"
    "cuda_build=torch.version.cuda,available=torch.cuda.is_available(),"
    "arch_list=list(torch.cuda.get_arch_list()),"
    "torch_file=torch.__file__)\n"
    " if info['available']:\n"
    "  x=torch.zeros(1,device='cuda')+1; torch.cuda.synchronize()\n"
    "  info['verified']=float(x.item())==1.0\n"
    "  info['name']=torch.cuda.get_device_name(0)\n"
    "except Exception as e: info['error']=str(e)\n"
    "try:\n import onnxruntime as ort, numpy as np\n"
    " try:\n  ort.preload_dlls()\n except Exception: pass\n"
    " info['onnx_version']=ort.__version__\n"
    " info['providers']=ort.get_available_providers()\n"
    " model=base64.b64decode(%r)\n"
    " for p in ('CUDAExecutionProvider','DmlExecutionProvider'):\n"
    "  if p in info['providers']:\n"
    "   try:\n"
    "    o=ort.SessionOptions(); o.log_severity_level=3\n"
    "    o.enable_mem_pattern=False\n"
    "    try: o.execution_mode=ort.ExecutionMode.ORT_SEQUENTIAL\n"
    "    except Exception: pass\n"
    "    s=ort.InferenceSession(model,sess_options=o,providers=[p])\n"
    "    out=s.run(None,{'x':np.ones((1,),dtype=np.float32)})[0]\n"
    "    info['onnx_usable'][p]=bool(p in s.get_providers() "
    "and float(out[0])==1.0)\n"
    "   except Exception: info['onnx_usable'][p]=False\n"
    "except Exception as e: info['error']=(info['error']+' '+str(e)).strip()\n"
    "print(json.dumps(info))\n")


def _fresh_cuda_probe():
    """Installed-on-disk truth from a FRESH interpreter (the running
    engine may still hold a CPU torch imported before an install):
    CUDA build + device op verified + ONNX GPU provider usable."""
    import json
    src = _FRESH_PROBE_SRC % base64.b64encode(_TINY_ONNX).decode()
    try:
        check = subprocess.run([sys.executable, "-c", src],
                               capture_output=True, text=True,
                               timeout=180)
        return json.loads((check.stdout or "").strip()
                          .splitlines()[-1])
    except Exception:
        return None


ONNX_VARIANTS = ("onnxruntime", "onnxruntime-gpu",
                 "onnxruntime-directml")


class CudaInstallError(RuntimeError):
    """Known partial/failed CUDA install with structured detail."""

    def __init__(self, message, detail=None):
        super().__init__(message)
        self.detail = dict(detail or {})


def _version_tuple(value):
    parts = []
    for part in re.split(r"[.+!_-]", str(value or "")):
        if part.isdigit():
            parts.append(int(part))
        elif parts:
            break
    return tuple(parts)


def _onnx_variant_plan(info=None, platform=None):
    """Pinned ONNX GPU variants in attempt order.

    The three distributions install the SAME ``onnxruntime``
    module and must never co-exist. Windows defaults to DirectML
    (no CUDA/cuDNN DLL matching; pinned 1.24.4, its current
    sustained-engineering release), falling back to CUDA ORT
    pinned to the torch CUDA major (1.26.0 is the last PyPI
    CUDA-12 build; >=1.27 is CUDA 13)."""
    info = info or {}
    platform = platform or sys.platform
    py = _version_tuple(info.get("python_version")) or \
        sys.version_info[:3]
    cuda_major = _version_tuple(info.get("cuda_build"))[:1]
    cuda_major = cuda_major[0] if cuda_major else 12
    if cuda_major >= 13:
        gpu_spec = "onnxruntime-gpu[cuda,cudnn]==1.32.0"
    elif cuda_major == 12:
        gpu_spec = "onnxruntime-gpu[cuda,cudnn]==1.26.0"
    else:
        gpu_spec = "onnxruntime-gpu==1.17.3"
    gpu = {"package": "onnxruntime-gpu", "spec": gpu_spec,
           "provider": "CUDAExecutionProvider",
           "reason": f"CUDA ORT pinned to torch CUDA {cuda_major}"}
    if not str(platform).startswith("win"):
        return [gpu]
    directml_spec = ("onnxruntime-directml==1.24.4"
                     if py >= (3, 11) else
                     "onnxruntime-directml>=1.17,<1.24")
    return [{"package": "onnxruntime-directml",
             "spec": directml_spec,
             "provider": "DmlExecutionProvider",
             "reason": "DirectML: no CUDA/cuDNN DLL matching"},
            gpu]


def _onnx_distributions(info):
    dists = (info or {}).get("distributions") or {}
    return {str(k).lower().replace("_", "-"): v
            for k, v in dists.items()
            if str(k).lower().replace("_", "-") in ONNX_VARIANTS}


def _onnx_gpu_verified(info):
    usable = (info or {}).get("onnx_usable") or {}
    return any(usable.get(p) for p in
               ("CUDAExecutionProvider", "DmlExecutionProvider"))


def _install_onnx_gpu(progress, cancel_event, info, base, span,
                      pip):
    """Swap ONNX variant safely: uninstall ALL variants first,
    install one pinned GPU variant, verify provider runs; on
    failure try the other variant, then restore CPU ONNX so
    alpha/depth keep working. Returns (package, fresh_info,
    attempts). Raises CudaInstallError with partial detail."""
    attempts = []
    plan = _onnx_variant_plan(info)
    restore_version = (_onnx_distributions(info).get("onnxruntime")
                       or info.get("onnx_version") or "")
    restore_spec = (f"onnxruntime=={restore_version}"
                    if re.fullmatch(r"[\w.+!-]+",
                                    str(restore_version))
                    else "onnxruntime")
    # Each attempt: uninstall slice + install slice.
    attempt_span = span / max(1, len(plan))
    for index, candidate in enumerate(plan):
        pkg = candidate["package"]
        a_base = base + index * attempt_span
        present = [v for v in ONNX_VARIANTS
                   if v in _onnx_distributions(info)]
        # Always name all three on the first swap when any variant
        # metadata is known to be present; pip -y ignores absent
        # only if listed? (It warns and continues.) Listing all
        # three guarantees stale dist-info from a previous
        # co-install is removed too.
        uninstall = list(ONNX_VARIANTS)
        try:
            _emit(progress,
                  "Removing conflicting ONNX variants "
                  f"({', '.join(uninstall)}) — they share one "
                  "onnxruntime module and must never co-exist…",
                  a_base, {"stage": "installing", "log_tail": [],
                           "stall": False, "last_output_age_s": 0})
            _pip_install(
                [sys.executable, "-u", "-m", "pip", "uninstall",
                 "-y", "--no-input"] + uninstall,
                progress, cancel_event,
                "remove conflicting ONNX variants",
                base=a_base, span=attempt_span * 0.15)
            _emit(progress,
                  f"Installing {candidate['spec']} "
                  f"({candidate['reason']})…",
                  a_base + attempt_span * 0.15,
                  {"stage": "resolving", "log_tail": [],
                   "stall": False, "last_output_age_s": 0})
            _pip_install(pip + [candidate["spec"]],
                         progress, cancel_event, pkg,
                         base=a_base + attempt_span * 0.15,
                         span=attempt_span * 0.85)
        except Exception as exc:
            from .pipeline import CancelledError
            if isinstance(exc, CancelledError):
                raise
            attempts.append({"package": pkg,
                             "spec": candidate["spec"],
                             "error": str(exc),
                             "kind": getattr(exc, "kind", "pip"),
                             "log_tail": getattr(exc, "log_tail", [])})
            if index + 1 < len(plan):
                _emit(progress,
                      f"{pkg} failed ({getattr(exc, 'kind', 'pip')})"
                      f" — trying {plan[index + 1]['package']} "
                      "instead; torch piece is kept…",
                      a_base + attempt_span,
                      {"stage": "installing", "log_tail": [],
                       "stall": False, "last_output_age_s": 0})
            continue
        fresh = _fresh_cuda_probe() or {}
        dists = _onnx_distributions(fresh)
        if _onnx_gpu_verified(fresh) and len(dists) <= 1:
            attempts.append({"package": pkg,
                             "spec": candidate["spec"],
                             "verified": True})
            return pkg, fresh, attempts
        attempts.append({
            "package": pkg, "spec": candidate["spec"],
            "kind": "verify",
            "error": (f"{pkg} installed but "
                      f"{candidate['provider']} did not run a tiny "
                      f"model (providers={fresh.get('providers')}, "
                      f"distributions={dists}, "
                      f"error={fresh.get('error') or ''})")})
        info = fresh
        if index + 1 < len(plan):
            _emit(progress,
                  f"{pkg} did not verify — trying "
                  f"{plan[index + 1]['package']} instead…",
                  a_base + attempt_span,
                  {"stage": "installing", "log_tail": [],
                   "stall": False, "last_output_age_s": 0})
    # Every GPU variant failed: restore CPU ONNX (exact previous
    # version when known) so the app is not left without ORT.
    restored = False
    restore_error = ""
    try:
        _emit(progress,
              "ONNX GPU variants failed — restoring CPU "
              f"{restore_spec} so alpha/depth keep working…",
              base + span, {"stage": "installing", "log_tail": [],
                            "stall": False,
                            "last_output_age_s": 0})
        _pip_install(
            [sys.executable, "-u", "-m", "pip", "uninstall", "-y",
             "--no-input"] + list(ONNX_VARIANTS),
            progress, cancel_event,
            "remove failed ONNX variants",
            base=base + span, span=0.01)
        _pip_install(pip + [restore_spec],
                     progress, cancel_event, "onnxruntime (CPU restore)",
                     base=base + span, span=0.01)
        fresh = _fresh_cuda_probe() or {}
        restored = "CPUExecutionProvider" in (
            fresh.get("providers") or [])
    except Exception as exc:
        from .pipeline import CancelledError
        if isinstance(exc, CancelledError):
            raise
        restore_error = str(exc)
        fresh = _fresh_cuda_probe() or {}
    summary = "; ".join(
        f"{a['package']}: {a.get('error', 'failed')[:300]}"
        for a in attempts)
    raise CudaInstallError(
        "ONNX GPU install failed after trying "
        + ", ".join(a["package"] for a in attempts)
        + f". {summary}. "
        + (f"CPU {restore_spec} restored, so alpha/depth still "
           "run on CPU. " if restored else
           "CPU ONNX restore also failed"
           + (f" ({restore_error[:300]})" if restore_error else "")
           + " — Retry Install CUDA runtime. ")
        + "Retry resumes: verified torch is skipped and pip "
          "cache is reused.",
        detail={"attempts": attempts, "onnx_restored_cpu": restored,
                "onnx_restore_spec": restore_spec,
                "fresh": fresh})


def install_cuda_torch(progress=None, cancel_event=None, force=False):
    """Check first, install only what's missing/broken (John
    2026-12-25: "check if it's already installed as well").

    Fresh-interpreter probe: torch CUDA build + tiny device op,
    ONNX GPU provider actually usable, driver/arch match. Already
    installed+verified -> report and skip download entirely (caller
    restarts the engine / refreshes the headline). Partial -> only
    the missing piece. force=True is the explicit separate
    Force-reinstall option, never the default."""
    # Never import torch/onnxruntime in THIS process before pip:
    # on Windows their loaded DLLs cannot be replaced (pip exit 1,
    # WinError 5/32). Hardware truth + fresh-interpreter probe only.
    # The desktop runs this in an isolated helper with the engine
    # stopped (AMVFX_CUDA_INSTALL_ISOLATED=1), then restarts it.
    if sys.platform.startswith("win") and not os.environ.get(
            "AMVFX_CUDA_INSTALL_ISOLATED") and (
            "onnxruntime" in sys.modules or "torch" in sys.modules):
        raise CudaInstallError(
            "CUDA runtime install must run isolated: this engine "
            "process already loaded torch/onnxruntime DLLs, which "
            "Windows locks against pip replacement. Fix: use "
            "System Check > Install CUDA runtime (AMVFX stops the "
            "engine, installs in a helper, restarts it), or close "
            "AMVFX and run: "
            f"{sys.executable} -m amvfx.cuda_install_helper",
            detail={"kind": "locked", "isolated_required": True})
    nvidia = nvidia_smi_probe()
    facts = {"nvidia": nvidia, "torch": {}, "onnx": {},
             "env": {k: os.environ.get(k) for k in
                     ("CUDA_VISIBLE_DEVICES", "CUDA_PATH")
                     if os.environ.get(k)},
             "python": sys.executable, "platform": sys.platform}
    diag = diagnose(facts)
    if not nvidia.get("present"):
        raise RuntimeError("no NVIDIA GPU found by nvidia-smi -- installing CUDA torch would not help; " + diag["headline"])
    wheel = cuda_wheel_index(nvidia.get("driver"))
    _emit(progress, "Checking what's already installed (fresh "
          "interpreter: torch CUDA + device op, ONNX GPU provider)…",
          0.02, {"stage": "checking", "log_tail": [], "stall": False,
                 "last_output_age_s": 0})
    info = _fresh_cuda_probe()
    if info is None:
        raise CudaInstallError(
            "could not probe the installed torch/ONNX in a fresh "
            f"interpreter ({sys.executable}); nothing was "
            "installed. Fix: check that Python runs, then Retry.",
            detail={"kind": "probe"})
    driver = nvidia.get("driver")
    sm = _sm(nvidia.get("compute_cap"))
    torch_ok = bool(info.get("cuda_build") and info.get("available")
                    and info.get("verified")
                    and _driver_ok(driver, info.get("cuda_build"))
                    is not False
                    and arch_compatible(sm, info.get("arch_list"))
                    is not False)
    usable = info.get("onnx_usable") or {}
    onnx_ok = any(usable.get(p) for p in
                  ("CUDAExecutionProvider", "DmlExecutionProvider"))
    versions = (f"torch {info.get('torch_version') or '?'} "
                f"(CUDA {info.get('cuda_build')}), "
                f"onnxruntime {info.get('onnx_version') or '?'} "
                f"providers={info.get('providers')}, "
                f"driver {driver}, {info.get('name') or diag['card']}")
    if torch_ok and onnx_ok and not force:
        _emit(progress, f"Already installed — CUDA ready: {versions}",
              1.0, {"stage": "already", "log_tail": [],
                    "stall": False, "last_output_age_s": 0})
        _CACHE.update(at=0.0, facts=None)
        return {"installed": False, "already": True, "verified": True,
                "headline": f"{diag['card']} — CUDA ready",
                "detail": versions,
                "python": sys.executable,
                "note": "nothing downloaded; restart the engine / "
                        "refresh so AMVFX uses the installed CUDA "
                        "runtime"}
    need_torch = force or not torch_ok
    need_onnx = force or not onnx_ok
    pkg = _onnx_variant_plan(info)[0]["package"]
    # Truthful overall mapping: torch 0.05-0.65, ONNX 0.65-0.85,
    # verify 0.90-1.0; a single missing piece gets 0.05-0.85.
    if need_torch and need_onnx:
        spans = {"torch": (0.05, 0.60), "onnx": (0.65, 0.20)}
    elif need_torch:
        spans = {"torch": (0.05, 0.80)}
    else:
        spans = {"onnx": (0.05, 0.80)}
    pip = [sys.executable, "-u", "-m", "pip", "install",
           "--progress-bar", "on", "--no-input"]
    if need_torch:
        base, span = spans["torch"]
        why = "force reinstall" if force else \
            ("torch CUDA verified, skipping" if torch_ok else
             "torch missing/CPU/broken")
        _emit(progress, f"Installing CUDA torch from {wheel} into "
              f"{sys.executable} ({why}; large download, live "
              "MB/speed/ETA below)…", base,
              {"stage": "resolving", "log_tail": [], "stall": False,
               "last_output_age_s": 0})
        cmd = pip + (["--force-reinstall"] if force or
                     info.get("torch_version") or
                     (info.get("distributions") or {}).get("torch")
                     else []) + ["torch", "--index-url", wheel]
        _pip_install(cmd, progress, cancel_event, "CUDA torch",
                     base=base, span=span)
        info = _fresh_cuda_probe() or {}
        torch_ok = bool(info.get("cuda_build")
                        and info.get("available")
                        and info.get("verified"))
        if not torch_ok:
            raise CudaInstallError(
                "CUDA torch installed but fresh-interpreter "
                "verification failed (available="
                f"{info.get('available')}, verified="
                f"{info.get('verified')}, CUDA build="
                f"{info.get('cuda_build')}, "
                f"error={str(info.get('error') or '')[-300:]}). "
                "ONNX was not touched. Fix: check driver vs wheel "
                f"family {wheel} and CUDA_VISIBLE_DEVICES, then "
                "Retry (pip cache resumes).",
                detail={"kind": "verify", "torch_verified": False,
                        "fresh": info})
        if need_onnx:
            _emit(progress, "CUDA torch installed and kept — now "
                  f"the ONNX GPU piece ({pkg})…", spans["onnx"][0],
                  {"stage": "installing", "log_tail": [],
                   "stall": False, "last_output_age_s": 0})
    elif torch_ok:
        _emit(progress, f"torch CUDA already verified "
              f"({versions}) — installing ONNX GPU only", 0.05,
              {"stage": "checking", "log_tail": [], "stall": False,
               "last_output_age_s": 0})
    attempts = []
    if need_onnx:
        base, span = spans["onnx"]
        try:
            pkg, info, attempts = _install_onnx_gpu(
                progress, cancel_event, info, base, span, pip)
        except CudaInstallError as exc:
            # Partial truth: torch may already be verified/kept.
            exc.detail.update({
                "torch_verified": bool(torch_ok),
                "partial": bool(torch_ok),
                "headline": (f"{diag['card']} — CUDA ready for "
                             "Marigold; alpha/depth ONNX still on "
                             "CPU (see fix)" if torch_ok else
                             diag["headline"])})
            if torch_ok:
                raise CudaInstallError(
                    "Torch CUDA is verified and kept; " + str(exc),
                    detail=exc.detail) from exc
            raise
    _emit(progress, "Verifying CUDA in a fresh interpreter "
          "(tiny CUDA tensor op + ONNX GPU session)…", 0.90,
          {"stage": "verifying", "log_tail": [], "stall": False,
           "last_output_age_s": 0})
    info = _fresh_cuda_probe() or {}
    _CACHE.update(at=0.0, facts=None)
    usable = info.get("onnx_usable") or {}
    onnx_verified = any(usable.get(p) for p in
                        ("CUDAExecutionProvider",
                         "DmlExecutionProvider"))
    detail = (f"{info.get('name')} torch "
              f"{info.get('torch_version')} CUDA build "
              f"{info.get('cuda_build')} available="
              f"{info.get('available')} verified="
              f"{info.get('verified')} onnxruntime "
              f"{info.get('onnx_version')} providers="
              f"{info.get('providers')} python="
              f"{info.get('python') or sys.executable}")
    if not (info.get("available") and info.get("verified")) \
            or (need_onnx and not onnx_verified):
        raise RuntimeError("CUDA runtime installed into " + sys.executable + " but fresh-interpreter verification failed: " + detail + " " + str(info.get("error") or "")[-400:] + " Check driver vs wheel family " + wheel + " and CUDA_VISIBLE_DEVICES, then Retry Install CUDA runtime (resumes from pip cache).")
    _emit(progress, f"CUDA runtime verified: {detail}", 0.98,
          {"stage": "restarting", "log_tail": [], "stall": False,
           "last_output_age_s": 0})
    return {"installed": True, "verified": True, "detail": detail,
            "headline": f"{diag['card']} — CUDA ready",
            "attempts": attempts,
            "distributions": info.get("distributions") or {},
            "python": sys.executable, "wheel_index": wheel,
            "installed_pieces": [p for p, need in
                                 (("torch", need_torch),
                                  (pkg, need_onnx)) if need],
            "note": "restarting the engine so AMVFX imports the "
                    "new CUDA torch"}
