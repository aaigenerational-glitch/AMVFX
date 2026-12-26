"""Plain-language error surfacing (v0.314.0).

John, AE panel quality generate: "unable to allocate 1.000 mb of
memory" plus traceback popups. The allocation that fails is tiny;
the heap was already exhausted by whole-clip float32 retention.
Users need cause + fix + where the full traceback went -- never a
raw traceback as the primary UX, and never a swallowed error.
"""
import os
import time
import traceback


def _is_oom(exc):
    if isinstance(exc, MemoryError):
        return True
    text = f"{type(exc).__name__}: {exc}".lower()
    return any(s in text for s in (
        "out of memory", "unable to allocate", "failed to allocate",
        "can't allocate memory", "cannot allocate memory",
        "allocation failed", "bfcarena"))


def plain_error(exc, context="generate"):
    """Structured {code, cause, fix, message} for any failure."""
    raw = " ".join(str(exc).split()) or type(exc).__name__
    if _is_oom(exc):
        cause = (f"out of memory during {context}: the machine ran "
                 f"out of RAM/VRAM ({raw}). The failed allocation "
                 "is small -- memory was already full from the "
                 "clip, passes and models held at once, with After "
                 "Effects competing for the same RAM")
        fix = ("retry the same Quality job first (completed stages "
               "now resume from checkpoint and sessions are freed "
               "between stages); if it still fails, purge AE's RAM "
               "cache / close other apps, trim the clip range, set "
               "a max width, drop passes you don't need, or use "
               "Balanced (alpha 512) instead of Quality (alpha "
               "1024) -- AMVFX never downgrades silently")
        code = "out_of_memory"
    elif context == "install-cuda-torch" or "pip" in raw.lower() \
            or "onnxruntime" in raw.lower():
        # gpu_probe already classified the pip failure (locked
        # DLL / conflict / incompatible / network) with cause+fix
        # and the pip tail; do not bury it under a generic retry.
        cause = raw
        fix = ("use Retry in System Check — verified torch is "
               "skipped, pip cache resumes, and the isolated "
               "helper installs with the engine stopped")
        code = getattr(exc, "kind", None) or \
            (getattr(exc, "detail", {}) or {}).get("kind") or \
            "cuda_install_failed"
    elif isinstance(exc, (ImportError, ModuleNotFoundError)):
        cause = f"a required Python package is missing ({raw})"
        fix = ("install/repair the profile deps from the desktop "
               "Models tab or re-run the installer, then retry")
        code = "missing_dependency"
    elif isinstance(exc, OSError):
        cause = f"file access failed during {context} ({raw})"
        fix = ("check the output folder exists, is writable and "
               "has free disk space, then retry")
        code = "io_error"
    else:
        cause = raw
        fix = ("retry; if it repeats, send the log file named "
               "below (it holds the full traceback)")
        code = type(exc).__name__
    return {"code": code, "cause": cause, "fix": fix,
            "message": f"{cause}. Fix: {fix}"}


def error_log_path():
    home = os.environ.get("AMVFX_HOME") or os.path.join(
        os.path.expanduser("~"), ".amvfx")
    return os.path.join(home, "logs", "amvfx-error.log")


def write_error_log(exc, context="generate"):
    """Append full traceback to the log; return path or None."""
    path = error_log_path()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        # Cap growth: keep the tail when the log passes ~1 MB.
        try:
            if os.path.getsize(path) > 1_000_000:
                with open(path, "rb") as f:
                    tail = f.read()[-500_000:]
                with open(path, "wb") as f:
                    f.write(tail)
        except OSError:
            pass
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"\n=== {time.strftime('%Y-%m-%d %H:%M:%S')} "
                    f"{context}: {type(exc).__name__}: {exc}\n")
            f.write("".join(traceback.format_exception(
                type(exc), exc, exc.__traceback__)))
        return path
    except OSError:
        return None


def report_error(exc, context="generate"):
    """plain_error + log write; message names the log path."""
    info = plain_error(exc, context)
    path = write_error_log(exc, context)
    info["log_path"] = path
    if path:
        info["message"] += f". Full traceback saved to {path}"
    return info
