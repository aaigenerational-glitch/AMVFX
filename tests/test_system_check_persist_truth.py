"""System Check truth + persist-after-validation (v0.229.0).

Verified bugs: any non-CPU ONNX provider read as "GPU ok" though
selection only ever picks CUDA/DirectML/CoreML; ok=True despite
warnings; no model/driver/per-profile verdict; the CLI measured
disk on the caller's cwd; desktop generate persisted settings
before validation/preflight (failed jobs rewrote the defaults, a
coerced lite->gpu became the standing profile) and never wrote
device/alpha_quality/collision/resume at all.
"""
import json
import os

import pytest

from amvfx import cli, desktop_api, settings as user_settings
from amvfx import system_check

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

ALL_MODELS = {mid: "installed"
              for mid, _label, _passes in system_check.PASS_MODELS}
CUDA_TORCH = {"installed": True, "version": "2.5.0",
              "cuda_build": "12.4", "cuda_available": True,
              "mps_available": False, "device_name": "RTX 4070",
              "vram_gb": 12.0, "driver": "551.86", "error": ""}
CPU_TORCH = {"installed": True, "version": "2.5.0+cpu",
             "cuda_build": None, "cuda_available": False,
             "mps_available": False, "device_name": "",
             "vram_gb": None, "driver": "", "error": ""}


_REAL_CHECK = system_check.system_check


def _check(**overrides):
    kwargs = dict(
        app_dir="/opt/AMVFX",
        providers=["CUDAExecutionProvider", "CPUExecutionProvider"],
        torch_probe=dict(CUDA_TORCH),
        model_states=dict(ALL_MODELS),
        gpu_deps_missing=[],
        ram_gb=32.0, disk_free_gb=100.0,
        ffmpeg={"available": True, "path": "/usr/bin/ffmpeg"},
        include_workspace=False)
    kwargs.update(overrides)
    return _REAL_CHECK(**kwargs)


def _row(report, name):
    return next(r for r in report["rows"] if r["name"] == name)


def _verdict(report, profile, speed):
    return next(v for v in report["verdicts"]
                if v["profile"] == profile
                and v["speed_profile"] == speed)


# ---- System Check: chosen provider, not any provider ----

def test_unselected_provider_is_not_gpu_ok():
    report = _check(providers=["OpenVINOExecutionProvider",
                               "TensorrtExecutionProvider",
                               "CPUExecutionProvider"],
                    torch_probe=dict(CPU_TORCH))
    row = _row(report, "ONNX provider (chosen)")
    assert row["status"] == "warn"
    assert "CPUExecutionProvider chosen" in row["detail"]
    assert "OpenVINOExecutionProvider" in row["detail"]
    assert "does not select" in row["detail"]
    assert report["chosen_provider"] == "CPUExecutionProvider"
    # Warnings mean not-ok, with the status named.
    assert report["ok"] is False and report["status"] == "warn"
    # Lite on CPU is ready by design; gpu is not.
    assert _verdict(report, "lite", "speed")["ready"] is True
    gpu = _verdict(report, "gpu", "balanced")
    assert gpu["ready"] is False
    assert any("ONNX GPU provider" in n for n in gpu["needs"])
    assert any("visible to torch" in n for n in gpu["needs"])


def test_chosen_cuda_provider_and_all_ready_is_ok():
    report = _check()
    row = _row(report, "ONNX provider (chosen)")
    assert row["status"] == "ok"
    assert "CUDAExecutionProvider chosen" in row["detail"]
    torch_row = _row(report, "GPU (torch/Marigold)")
    assert "RTX 4070" in torch_row["detail"]
    assert "driver 551.86" in torch_row["detail"]
    assert "CUDA build 12.4" in torch_row["detail"]
    assert report["ok"] is True and report["status"] == "ok"
    assert len(report["verdicts"]) == 8  # lite/gpu x 4 speeds
    assert all(v["ready"] for v in report["verdicts"])
    for speed in ("speed", "balanced", "quality"):
        assert _verdict(report, "lite", speed)["ready"]
        assert _verdict(report, "gpu", speed)["ready"]


def test_directml_chosen_over_ignored_providers():
    report = _check(providers=["OpenVINOExecutionProvider",
                               "DmlExecutionProvider",
                               "CPUExecutionProvider"])
    assert report["chosen_provider"] == "DmlExecutionProvider"
    assert _row(report, "ONNX provider (chosen)")["status"] == "ok"


def test_driver_vs_build_blocker_named():
    cuda_build_no_device = dict(CUDA_TORCH, cuda_available=False,
                                device_name="", vram_gb=None,
                                driver="")
    report = _check(torch_probe=cuda_build_no_device)
    row = _row(report, "GPU (torch/Marigold)")
    assert row["status"] == "warn"
    assert "CUDA 12.4 build" in row["detail"]
    assert "driver" in row["fix"]
    report = _check(torch_probe=dict(CPU_TORCH))
    row = _row(report, "GPU (torch/Marigold)")
    assert "CPU build" in row["detail"]
    assert "CUDA torch build" in row["fix"]


def test_models_pass_aware_and_verdict_needs():
    models = dict(ALL_MODELS, alpha="missing",
                  **{"alpha-quality": "missing", "iid": "partial"})
    report = _check(model_states=models)
    alpha = _row(report, "Model alpha 512")
    assert alpha["status"] == "warn"
    assert "not installed" in alpha["detail"]
    iid = _row(report, "Model Marigold IID")
    assert "partial" in iid["detail"]
    assert "basecolor" in iid["detail"]  # passes it serves
    # Speed/Balanced need alpha 512; Quality needs alpha 1024.
    assert any("alpha 512" in n for n in
               _verdict(report, "lite", "speed")["needs"])
    assert any("alpha 1024" in n for n in
               _verdict(report, "lite", "quality")["needs"])
    assert any("Marigold IID model repaired" in n for n in
               _verdict(report, "gpu", "balanced")["needs"])
    # A missing gpu-only model never blocks lite.
    report = _check(model_states=dict(ALL_MODELS, iid="missing",
                                      normals="missing"))
    assert _verdict(report, "lite", "quality")["ready"] is True
    assert _verdict(report, "gpu", "quality")["ready"] is False
    assert report["ok"] is False  # warn rows exist


def test_gpu_deps_and_vram_and_disk_in_verdicts():
    report = _check(gpu_deps_missing=["torch", "diffusers"],
                    torch_probe={"installed": False, "version": "",
                                 "cuda_build": None,
                                 "cuda_available": False,
                                 "mps_available": False,
                                 "device_name": "", "vram_gb": None,
                                 "driver": "", "error": "no torch"})
    assert _row(report, "GPU Python deps")["status"] == "warn"
    gpu = _verdict(report, "gpu", "speed")
    assert any("GPU Python deps" in n and "torch" in n
               for n in gpu["needs"])
    assert _verdict(report, "lite", "speed")["ready"] is True

    low_vram = dict(CUDA_TORCH, vram_gb=4.0)
    report = _check(torch_probe=low_vram)
    assert _row(report, "VRAM")["status"] == "warn"
    assert any("VRAM" in n for n in
               _verdict(report, "gpu", "quality")["needs"])

    report = _check(model_states=dict(ALL_MODELS, alpha="missing"),
                    disk_free_gb=3.0)
    assert _row(report, "Disk free")["status"] == "warn"
    assert any("disk space" in n for n in
               _verdict(report, "lite", "speed")["needs"])


def test_disk_measures_app_dir_not_cwd(tmp_path, monkeypatch):
    seen = {}

    class _Usage:
        free = 50 * 1073741824

    def fake_disk_usage(path):
        seen["path"] = path
        return _Usage()

    monkeypatch.setattr(system_check.shutil, "disk_usage",
                        fake_disk_usage)
    monkeypatch.chdir(tmp_path)  # caller cwd is elsewhere
    report = _check(app_dir=None, disk_free_gb=None)
    assert seen["path"] == ROOT  # the install folder
    assert report["app_dir"] == ROOT
    assert ROOT in _row(report, "Disk free")["detail"]


def test_cli_system_check_app_dir_and_exit_code(monkeypatch, capsys):
    seen = {}

    def fake_check(app_dir=None, **kw):
        seen["app_dir"] = app_dir
        seen.update(kw)
        return _check(providers=["CPUExecutionProvider"],
                      torch_probe=dict(CPU_TORCH))

    monkeypatch.setattr(system_check, "system_check", fake_check)
    # Warnings: JSON still printed, exit nonzero.
    assert cli.main(["system-check", "--json",
                     "--app-dir", "/opt/AMVFX"]) == 1
    assert seen["app_dir"] == "/opt/AMVFX"
    assert seen["provider_preference"] == "auto"
    assert seen["fp16"] is False
    data = json.loads(capsys.readouterr().out)
    assert data["ok"] is False and data["status"] == "warn"
    assert data["verdicts"] and data["rows"]
    assert cli.main(["system-check"]) == 1
    out = capsys.readouterr().out
    assert "Overall: warn" in out
    assert "Verdict lite/speed" in out


def test_cep_and_desktop_honour_status():
    cep = open(os.path.join(
        ROOT, "AE/cep-extension/client/main.js")).read()
    cep_index = open(os.path.join(
        ROOT, "AE/cep-extension/client/index.html")).read()
    assert 'id="systemCheck"' in cep_index
    assert 'id="systemCheckResults"' in cep_index
    # Generate tab hosts the button (before the Timeline tab).
    assert cep_index.index('id="systemCheck"') < \
        cep_index.index('id="tab-timeline"')
    assert '"system-check", "--json"' in cep
    assert '"--app-dir", dir' in cep
    assert "acceptCodes: [1]" in cep  # warnings still parse
    assert "renderSystemCheck" in cep
    assert "report.status" in cep and "report.verdicts" in cep
    app_js = open(os.path.join(
        ROOT, "desktop/renderer/app.js")).read()
    assert "System Check: WARNINGS" in app_js
    assert "r.verdicts" in app_js and "r.status" in app_js


# ---- Persist only after validation + preflight ----

@pytest.fixture()
def user_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("AMVFX_USER_DIR", str(tmp_path / "user"))
    return tmp_path / "user"


def _seed_settings(**overrides):
    base = {"profile": "gpu", "device": "cpu",
            "alpha_quality": True, "collision_policy": "fail",
            "resume": False, "output_mode": "video",
            "video_crf": 30}
    base.update(overrides)
    return user_settings.update_settings(base)


def _still(tmp_path):
    from PIL import Image
    src = tmp_path / "clip.png"
    Image.new("RGB", (16, 16), (200, 30, 30)).save(src)
    return str(src)


def _generate_body(src, tmp_path, **overrides):
    body = {"input": src, "out": str(tmp_path / "job_amvfx"),
            "profile": "lite", "passes": ["alpha"],
            "device": "gpu", "alpha_quality": False,
            "collision_policy": "version", "resume": True,
            "output_mode": "sequence", "video_crf": 12}
    body.update(overrides)
    return body


@pytest.mark.parametrize("overrides", [
    {"collision_policy": "explode"},
    {"resume": "false"},
    {"alpha_quality": "false"},
    {"exr_companion": "false"},
    {"device": "tpu"},
    {"speed_profile": "ludicrous"},
    {"video_crf": 99},
])
def test_refused_generate_never_rewrites_defaults(
        user_dir, tmp_path, overrides):
    seeded = _seed_settings()
    body = _generate_body(_still(tmp_path), tmp_path, **overrides)
    with pytest.raises((ValueError, RuntimeError)):
        desktop_api._run_job("generate", body, lambda *a: None)
    assert user_settings.load_settings() == seeded


def test_preflight_failure_never_rewrites_defaults(
        user_dir, tmp_path):
    seeded = _seed_settings()
    body = _generate_body(str(tmp_path / "missing.png"), tmp_path)
    with pytest.raises((ValueError, RuntimeError)):
        desktop_api._run_job("generate", body, lambda *a: None)
    assert user_settings.load_settings() == seeded


def test_accepted_generate_persists_all_choices(
        user_dir, tmp_path, monkeypatch):
    _seed_settings()
    from amvfx import models_library, pipeline, preflight
    monkeypatch.setattr(
        preflight, "check_generate",
        lambda *a, **k: {"ok": True, "errors": [], "warnings": []})
    monkeypatch.setattr(preflight, "summary_line",
                        lambda report: "preflight ok")
    monkeypatch.setattr(models_library, "ensure_profile_ready",
                        lambda *a, **k: {"installed_now": []})
    monkeypatch.setattr(
        pipeline, "run",
        lambda src, out, **k: {"output_dir": out,
                               "passes": ["basecolor"],
                               "frames": 1, "resolution": [16, 16]})
    monkeypatch.setattr(desktop_api, "_preset_previews_best_effort",
                        lambda out, progress, cancel_event=None:
                        ([], None))
    # lite + GPU-only pass: the job coheres to gpu, but the
    # standing profile stays the requested lite.
    body = _generate_body(_still(tmp_path), tmp_path,
                          passes=["basecolor"])
    result = desktop_api._run_job("generate", body, lambda *a: None)
    saved = user_settings.load_settings()
    assert saved["profile"] == "lite"          # not coerced gpu
    assert saved["device"] == "gpu"
    assert saved["alpha_quality"] is False
    assert saved["collision_policy"] == "version"
    assert saved["resume"] is True
    assert saved["output_mode"] == "sequence"
    assert saved["video_crf"] == 12
    assert result["settings"]["device"] == "gpu"
    assert result["settings"]["collision_policy"] == "version"


def test_persist_helper_validates_new_fields(user_dir):
    om = {"exr_companion": False, "image_format": "png",
          "video_container": "mp4", "video_codec": "h264"}
    nums = desktop_api._generate_numbers({})
    saved = desktop_api._persist_generate_settings(
        "lite", "sequence", om, nums, {},
        device="GPU", alpha_quality=True,
        collision_policy="fail", resume=False)
    assert saved["device"] == "gpu"  # normalised
    assert saved["alpha_quality"] is True
    assert saved["collision_policy"] == "fail"
    assert saved["resume"] is False
    # None leaves the standing value alone.
    saved = desktop_api._persist_generate_settings(
        "lite", "sequence", om, nums, {})
    assert saved["device"] == "gpu"
    assert saved["collision_policy"] == "fail"
    with pytest.raises(ValueError):
        desktop_api._persist_generate_settings(
            "lite", "sequence", om, nums, {}, resume="yes")


def test_version_0_239_0_everywhere():
    assert open(os.path.join(ROOT, "VERSION")).read().strip() == \
        "0.305.0"
    from amvfx import __version__
    assert __version__ == "0.305.0"
    for rel in ("desktop/package.json",
                "AE/cep-extension/CSXS/manifest.xml",
                "DaVinci/AMVFX_Resolve.py",
                "Blender Export/amvfx_blender_export/"
                "blender_manifest.toml"):
        assert "0.305.0" in open(os.path.join(ROOT, rel)).read(), rel
    assert "(0, 305, 0)" in open(os.path.join(
        ROOT, "Blender Export/amvfx_blender_export/"
              "__init__.py")).read()
    assert "## v0.238.0" in open(
        os.path.join(ROOT, "CHANGELOG.md")).read()
