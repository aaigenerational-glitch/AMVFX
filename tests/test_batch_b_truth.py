"""Batch B truth fixes: backend output validation, Marigold VRAM
release + cuda:N devices, atomic save_image / TIFF rounding / EXR
close+duplicates, CLI generate (--export-fps, stderr progress,
clean errors, --no-mp4 conflict), settings (strict extension
bools, unknown-key preservation, corrupt backup, enum casing).
"""
import gc
import json
import os
from types import SimpleNamespace

import numpy as np
import pytest

import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from amvfx import backends, cli, io_utils
from amvfx import settings as user_settings

FRAME = np.full((4, 6, 3), 0.5, np.float32)


# ---------------------------------------------------------- backends

class _FakeSess:
    def __init__(self, out):
        self.out = out

    def run(self, _outputs, _inputs):
        return [self.out]


def _onnx_backend(cls, out):
    obj = cls.__new__(cls)
    obj.sess = _FakeSess(out)
    obj.in_name = "input"
    obj.size = (4, 6)
    return obj


@pytest.mark.parametrize("shape", [(4, 6), (1, 4, 6), (1, 1, 4, 6)])
def test_alpha_depth_accept_real_layouts(shape):
    alpha = _onnx_backend(backends.BiRefNetOnnx,
                          np.full(shape, 0.25, np.float32))
    assert alpha.alpha(FRAME).shape == (4, 6)
    depth = _onnx_backend(backends.DepthAnythingOnnx,
                          np.full(shape, 2.0, np.float32))
    assert depth.raw_depth(FRAME).shape == (4, 6)


@pytest.mark.parametrize("bad", [np.nan, np.inf, -np.inf])
def test_alpha_nonfinite_fails_naming_pass(bad):
    out = np.full((1, 1, 4, 6), 0.5, np.float32)
    out[0, 0, 0, 0] = bad
    with pytest.raises(RuntimeError, match="alpha.*non-finite"):
        _onnx_backend(backends.BiRefNetOnnx, out).alpha(FRAME)


@pytest.mark.parametrize("bad", [np.nan, np.inf, -np.inf])
def test_depth_nonfinite_fails_naming_pass(bad):
    out = np.full((1, 4, 6), 1.0, np.float32)
    out[0, 0, 0] = bad
    with pytest.raises(RuntimeError, match="depth.*non-finite"):
        _onnx_backend(backends.DepthAnythingOnnx, out).raw_depth(FRAME)


@pytest.mark.parametrize("shape", [(1, 3, 4, 6), (2, 4, 6), (4,),
                                   (), (1, 1, 0, 6), (4, 6, 1)])
def test_wrong_shape_fails_naming_pass(shape):
    out = np.zeros(shape, np.float32)
    with pytest.raises(RuntimeError, match="alpha"):
        _onnx_backend(backends.BiRefNetOnnx, out).alpha(FRAME)
    with pytest.raises(RuntimeError, match="depth"):
        _onnx_backend(backends.DepthAnythingOnnx, out).raw_depth(FRAME)


def test_marigold_cuda_index_is_cuda():
    pytest.importorskip("torch")
    import torch
    backend = backends.MarigoldBackend(device="cuda:1")
    assert backend.dtype is torch.float16
    assert backend._processing_resolution() == 768
    assert backend.device_info["is_gpu"] is True
    cpu = backends.MarigoldBackend(device="cpu")
    assert cpu.dtype is torch.float32
    assert cpu._processing_resolution() == 512


def _marigold_with_fake_torch(cuda):
    backend = backends.MarigoldBackend.__new__(backends.MarigoldBackend)
    backend.torch = SimpleNamespace(cuda=cuda)
    backend._iid = object()
    backend._normals = object()
    return backend


def test_marigold_free_releases_vram(monkeypatch):
    calls = {"gc": 0, "empty": 0}
    monkeypatch.setattr(gc, "collect",
                        lambda: calls.__setitem__("gc", calls["gc"] + 1))
    cuda = SimpleNamespace(
        is_available=lambda: True,
        empty_cache=lambda: calls.__setitem__(
            "empty", calls["empty"] + 1))
    backend = _marigold_with_fake_torch(cuda)
    backend.free_iid()
    assert backend._iid is None
    backend.free_normals()
    assert backend._normals is None
    assert calls == {"gc": 2, "empty": 2}


def test_marigold_free_guarded_without_cuda():
    def boom():
        raise RuntimeError("no driver")
    backend = _marigold_with_fake_torch(
        SimpleNamespace(is_available=boom, empty_cache=boom))
    backend.free_iid()       # must not raise
    backend.free_normals()
    backend.torch = None
    backend.free_iid()


# ---------------------------------------------------------- io_utils

@pytest.mark.parametrize("fmt,ext", [("png", ".png"),
                                     ("jpeg", ".jpg"),
                                     ("tiff", ".tif")])
def test_save_image_atomic_failure_keeps_previous(tmp_path,
                                                  monkeypatch,
                                                  fmt, ext):
    path = tmp_path / f"frame{ext}"
    io_utils.save_image(str(path), np.full((4, 4, 3), 0.5, np.float32),
                       fmt)
    before = path.read_bytes()
    assert before

    def fail(*_a, **_k):
        raise OSError("disk full")
    monkeypatch.setattr(io_utils, "_write_image", fail)
    with pytest.raises(OSError, match="disk full"):
        io_utils.save_image(str(path), np.zeros((4, 4, 3), np.float32),
                            fmt)
    assert path.read_bytes() == before
    assert not list(tmp_path.glob(".amvfx-*"))  # no temp litter


def test_save_image_symlink_written_through(tmp_path):
    real = tmp_path / "real.png"
    io_utils.save_image(str(real), np.zeros((4, 4), np.float32), "png")
    link = tmp_path / "link.png"
    link.symlink_to(real)
    io_utils.save_image(str(link), np.ones((4, 4), np.float32), "png")
    assert link.is_symlink()
    assert io_utils.load_image(str(real)).mean() > 0.9


def test_tiff_rounds_not_truncates(tmp_path):
    import cv2
    path = str(tmp_path / "r.tif")
    # 0.5 * 65535 = 32767.5 -> 32768 rounded, 32767 truncated.
    io_utils.save_image(path, np.full((2, 2), 0.5, np.float32), "tiff")
    raw = cv2.imread(path, cv2.IMREAD_UNCHANGED)
    assert raw.dtype == np.uint16
    assert int(raw[0, 0]) == 32768


@pytest.mark.parametrize("shape", [(4, 4, 4), (4, 4, 2), (4,),
                                   (4, 4, 0), (2, 2, 2, 2)])
def test_save_image_unsupported_channels_value_error(tmp_path, shape):
    with pytest.raises(ValueError, match="save_image needs"):
        io_utils.save_image(str(tmp_path / "x.png"),
                            np.zeros(shape, np.float32), "png")


def test_save_image_single_channel_and_extension_truth(tmp_path):
    io_utils.save_image(str(tmp_path / "g.png"),
                        np.full((4, 4, 1), 0.5, np.float32), "png")
    assert (tmp_path / "g.png").stat().st_size > 0
    with pytest.raises(OSError, match="extension"):
        io_utils.save_image(str(tmp_path / "x.nope"),
                            np.zeros((4, 4), np.float32), "png")
    assert not (tmp_path / "x.nope").exists()


def test_exr_duplicate_layer_names_rejected(tmp_path):
    if not io_utils.has_exr():
        pytest.skip("OpenEXR not available")
    with pytest.raises(ValueError, match="both map to EXR layer"):
        io_utils.write_multilayer_exr(
            str(tmp_path / "a.exr"),
            {"alpha": np.zeros((4, 4), np.float32),
             "Alpha": np.ones((4, 4), np.float32)})
    assert not (tmp_path / "a.exr").exists()


def test_exr_writer_closes_on_write_failure(tmp_path, monkeypatch):
    if not io_utils.has_exr():
        pytest.skip("OpenEXR not available")
    closed = []

    class FakeOut:
        def __init__(self, *_a):
            pass

        def writePixels(self, _data):
            raise RuntimeError("write failed")

        def close(self):
            closed.append(True)

    monkeypatch.setattr(io_utils.OpenEXR, "OutputFile", FakeOut)
    with pytest.raises(RuntimeError, match="write failed"):
        io_utils.write_multilayer_exr(
            str(tmp_path / "a.exr"),
            {"alpha": np.zeros((4, 4), np.float32)})
    assert closed == [True]


# --------------------------------------------------------------- CLI

def _fake_run_factory(captured, manifest=None):
    def fake_run(input_path, out, **kwargs):
        captured.update(kwargs)
        captured["input"] = input_path
        captured["out"] = out
        kwargs["progress"]("working on it")
        return manifest or {"ok": True}
    return fake_run


def test_cli_export_fps_and_progress_to_stderr(monkeypatch, capsys):
    captured = {}
    monkeypatch.setattr(cli, "run", _fake_run_factory(captured))
    rc = cli.main(["in.mp4", "-o", "out", "--export-fps", "23.976",
                   "--output-mode", "video"])
    assert rc == 0
    assert captured["export_fps"] == 23.976
    out, err = capsys.readouterr()
    assert json.loads(out) == {"ok": True}   # stdout is pure JSON
    assert "[amvfx] working on it" in err


@pytest.mark.parametrize("fps", ["nan", "inf", "-1", "241"])
def test_cli_export_fps_validated(monkeypatch, fps):
    monkeypatch.setattr(cli, "run", _fake_run_factory({}))
    with pytest.raises(SystemExit) as exc:
        cli.main(["in.mp4", "-o", "out", "--export-fps", fps])
    assert exc.value.code != 0


def test_cli_no_mp4_conflicts_with_video_mode(monkeypatch, capsys):
    captured = {}
    monkeypatch.setattr(cli, "run", _fake_run_factory(captured))
    with pytest.raises(SystemExit) as exc:
        cli.main(["in.mp4", "-o", "out", "--no-mp4",
                  "--output-mode", "video"])
    assert exc.value.code != 0
    assert "--no-mp4 conflicts with --output-mode video" \
        in capsys.readouterr().err
    assert captured == {}  # never reached the pipeline
    # --no-mp4 alone (and with explicit sequence) still works.
    assert cli.main(["in.mp4", "-o", "out", "--no-mp4"]) == 0
    assert captured["output_mode"] == "sequence"


@pytest.mark.parametrize("error", [RuntimeError("model missing\n"
                                                "details here"),
                                   OSError("output unwritable")])
def test_cli_runtime_os_errors_clean_one_line(monkeypatch, capsys,
                                              error):
    def fail(*_a, **_k):
        raise error
    monkeypatch.setattr(cli, "run", fail)
    rc = cli.main(["in.mp4", "-o", "out"])
    assert rc == 1
    out, err = capsys.readouterr()
    assert out == ""
    lines = [ln for ln in err.splitlines() if ln.strip()]
    assert len(lines) == 1
    assert lines[0].startswith("error: ")
    assert "Traceback" not in err


# ---------------------------------------------------------- settings

@pytest.fixture()
def user_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("AMVFX_USER_DIR", str(tmp_path / "user"))
    (tmp_path / "user").mkdir(parents=True)
    return tmp_path / "user"


def test_extensions_enabled_strict_bools():
    warnings = []
    out = user_settings.validate_settings(
        {"extensions_enabled": {"a": "false", "b": False,
                                "c": True, "d": 1, "e": 0,
                                "f": "yes"}}, warnings)
    assert out["extensions_enabled"] == {"b": False, "c": True}
    joined = "; ".join(warnings)
    for key in ("'a'", "'d'", "'e'", "'f'"):
        assert key in joined


def test_set_extension_enabled_rejects_string_bool(user_dir):
    with pytest.raises(ValueError, match="true/false"):
        user_settings.set_extension_enabled("blender", "false")
    user_settings.set_extension_enabled("blender", False)
    assert user_settings.load_settings()["extensions_enabled"] == \
        {"blender": False}


def test_enum_case_normalised_with_warning():
    warnings = []
    out = user_settings.validate_settings(
        {"device": "GPU", "output_mode": " Video ",
         "image_format": "TIFF", "theme": "NEON"}, warnings)
    assert out["device"] == "gpu"
    assert out["output_mode"] == "video"
    assert out["image_format"] == "tiff"
    assert out["theme"] == "neon"
    joined = "; ".join(warnings)
    for key in ("device", "output_mode", "image_format", "theme"):
        assert f"{key}=" in joined and "normalised" in joined
    # Genuinely unknown values still fall back to the default.
    warnings.clear()
    out = user_settings.validate_settings({"device": "quantum"},
                                          warnings)
    assert out["device"] == "auto" and warnings


def test_unknown_keys_preserved_on_save(user_dir):
    (user_dir / "settings.json").write_text(json.dumps(
        {"theme": "mono", "future_key": {"nested": [1, 2]},
         "another_future": "kept"}))
    user_settings.update_settings({"theme": "neon"})
    on_disk = json.loads((user_dir / "settings.json").read_text())
    assert on_disk["theme"] == "neon"
    assert on_disk["future_key"] == {"nested": [1, 2]}
    assert on_disk["another_future"] == "kept"
    # Unknown keys in the dict being saved survive too, and the
    # app-facing load still exposes known keys only.
    saved = user_settings.save_settings({"theme": "mono",
                                         "brand_new": 42})
    assert "brand_new" not in saved  # app-facing dict: known only
    on_disk = json.loads((user_dir / "settings.json").read_text())
    assert on_disk["brand_new"] == 42
    assert on_disk["future_key"] == {"nested": [1, 2]}
    assert "future_key" not in user_settings.load_settings()


def test_corrupt_settings_backed_up_before_overwrite(user_dir):
    (user_dir / "settings.json").write_text("{not json!!")
    user_settings.update_settings({"theme": "neon"})
    assert (user_dir / "settings.json.bak").read_text() == "{not json!!"
    on_disk = json.loads((user_dir / "settings.json").read_text())
    assert on_disk["theme"] == "neon"
    # A later save over the now-valid file keeps the backup.
    user_settings.update_settings({"theme": "mono"})
    assert (user_dir / "settings.json.bak").read_text() == "{not json!!"
    # Non-object JSON is corrupt too.
    (user_dir / "settings.json").write_text("[1, 2]")
    user_settings.save_settings({"theme": "neon"})
    assert (user_dir / "settings.json.bak").read_text() == "[1, 2]"
    assert json.loads(
        (user_dir / "settings.json").read_text())["theme"] == "neon"
