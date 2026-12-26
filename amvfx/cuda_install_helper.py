"""Isolated CUDA runtime install helper (v0.321.0).

Run by the Electron main process with the AMVFX engine STOPPED:
the engine imports torch/onnxruntime, and Windows locks loaded
DLLs against pip replacement (John's onnxruntime-directml pip
exit 1). This helper never imports torch/onnxruntime itself --
gpu_probe probes them only in fresh subprocesses -- so pip can
uninstall/install variants freely. Progress/result/error are
JSON lines on stdout for the shell to forward to the renderer;
the shell restarts the engine afterwards either way.
"""
import argparse
import json
import os
import sys


def _emit(payload):
    sys.stdout.write(json.dumps(payload) + "\n")
    sys.stdout.flush()


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Install/verify AMVFX CUDA runtime (isolated)")
    parser.add_argument("--force", action="store_true",
                        help="force reinstall even if verified")
    args = parser.parse_args(argv)
    os.environ["AMVFX_CUDA_INSTALL_ISOLATED"] = "1"
    from . import gpu_probe

    def progress(message, fraction, detail=None):
        _emit({"type": "progress", "message": str(message),
               "fraction": fraction, "detail": detail or {}})

    try:
        result = gpu_probe.install_cuda_torch(
            progress=progress, force=args.force)
    except Exception as exc:
        detail = getattr(exc, "detail", None) or {}
        _emit({"type": "error", "error": str(exc),
               "detail": detail,
               "log_tail": getattr(exc, "log_tail", [])})
        return 1
    _emit({"type": "result", "result": result})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
