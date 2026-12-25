"""v0.319.0 AE Quality RAM/traceback fix.

John: AE panel generate -> unable allocate 1.000 MB + traceback
popups, wants Quality renders completable.
"""
import os
import sys

import numpy as np
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


def test_plain_error_oom_cause_fix_log(tmp_path, monkeypatch):
    monkeypatch.setenv("AMVFX_HOME", str(tmp_path))
    from amvfx.errors import report_error
    try:
        raise MemoryError(
            "Unable to allocate 1.00 MiB for an array with shape "
            "(512, 512) and data type float32")
    except MemoryError as exc:
        info = report_error(exc, "generate")
    assert info["code"] == "out_of_memory"
    assert "out of memory" in info["cause"]
    assert "Balanced" in info["fix"] and "resume" in info["fix"]
    assert info["log_path"] and os.path.isfile(info["log_path"])
    log = open(info["log_path"]).read()
    assert "Traceback" in log and "1.00 MiB" in log
    assert info["log_path"] in info["message"]


def test_cli_memory_error_plain_no_traceback(monkeypatch, capsys,
                                           tmp_path):
    monkeypatch.setenv("AMVFX_HOME", str(tmp_path))
    import amvfx.cli as cli

    def boom(*a, **k):
        raise MemoryError("Unable to allocate 1.00 MiB")
    monkeypatch.setattr(cli, "run", boom)
    src = tmp_path / "clip.mp4"
    src.write_bytes(b"x")
    rc = cli.main([str(src), "--out", str(tmp_path / "job")])
    err = capsys.readouterr().err
    assert rc == 1
    assert "out of memory" in err and "Fix:" in err
    assert "Traceback" not in err
    assert "amvfx-error.log" in err


def test_windows_ram_probe_and_warning():
    from amvfx import preflight
    # Windows probe present in source (ctypes GlobalMemoryStatusEx)
    src = _read("amvfx", "preflight.py")
    assert "GlobalMemoryStatusEx" in src
    assert "ullAvailPhys" in src
    warn = preflight._ram_warning(30 * 10**9, total=32 * 10**9,
                                  available=8 * 10**9)
    assert warn and "Balanced" in warn
    assert "never applied silently" in warn
    # Quality activation allowance > Balanced
    q = preflight.estimate_output_bytes(
        10, 1920, 1080, ["alpha"], alpha_size=1024, depth_size=518,
        profile="gpu")
    b = preflight.estimate_output_bytes(
        10, 1920, 1080, ["alpha"], alpha_size=512, depth_size=384,
        profile="lite")
    assert q["ram_bytes"] > b["ram_bytes"]


def _frames(n=6, h=48, w=64):
    rng = np.random.default_rng(7)
    return [rng.random((h, w, 3), dtype=np.float32)
            for _ in range(n)]


def test_checkpoint_resume_skips_completed_stage(tmp_path,
                                                 monkeypatch):
    """Depth completes, alpha OOMs; retry resumes depth."""
    import amvfx.backends as backends
    import amvfx.pipeline as pipeline

    calls = {"depth": 0, "alpha": 0}

    class FakeDepth:
        device_info = {"provider": "CPUExecutionProvider",
                       "precision": "fp32"}

        def __init__(self, **k):
            pass

        def raw_depth(self, frame):
            calls["depth"] += 1
            return np.full(frame.shape[:2], 0.5, np.float32)

    class FakeAlpha:
        device_info = {"provider": "CPUExecutionProvider",
                       "precision": "fp32"}
        fail = True

        def __init__(self, **k):
            pass

        def alpha(self, frame):
            calls["alpha"] += 1
            if FakeAlpha.fail:
                raise MemoryError("Unable to allocate 1.00 MiB")
            return np.full(frame.shape[:2], 0.8, np.float32)

    monkeypatch.setattr(backends, "DepthAnythingOnnx", FakeDepth)
    monkeypatch.setattr(backends, "BiRefNetOnnx", FakeAlpha)
    ckpt = str(tmp_path / "ckpt")
    kw = dict(profile="lite", passes=["source", "alpha", "depth"],
              speed_profile="quality", checkpoint_dir=ckpt,
              checkpoint_key="job1")
    with pytest.raises(MemoryError):
        pipeline.generate(_frames(), **kw)
    assert calls["depth"] == 6
    assert os.listdir(ckpt)  # depth checkpoint saved
    FakeAlpha.fail = False
    per_frame, prov = pipeline.generate(_frames(), **kw)
    assert calls["depth"] == 6, "depth re-ran despite checkpoint"
    assert prov["resumed_stages"] == ["depth"]
    assert len(per_frame) == 6
    assert per_frame[0]["alpha"].dtype == np.float32
    assert per_frame[0]["depth"].dtype == np.float32


def test_stage_storage_float16_and_session_free():
    src = _read("amvfx", "pipeline.py")
    assert "_f16_list(raw_depths)" in src
    assert "_f16_list(alphas)" in src
    assert src.count("_free_onnx()") >= 3
    assert "prev_out.copy()" not in src


def test_cep_env_caps_and_error_cause_kept():
    js = _read("AE", "cep-extension", "client", "main.js")
    assert "OMP_NUM_THREADS" in js
    assert "PYTHONUNBUFFERED" in js
    assert "retry resumes completed stages" in js
    assert "Will run:" in js
    assert "alpha 1024, depth 518" in js


def test_desktop_job_error_structured():
    src = _read("amvfx", "desktop_api.py")
    assert "error_detail" in src and "report_error" in src


def test_version_bumped():
    assert _read("VERSION").strip() == "0.319.0"
