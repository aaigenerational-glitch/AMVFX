"""v0.148.0: Gradio Generate Output Module parity.

Bugs fixed: the Gradio Generate tab offered no output choice (always
the pipeline-default PNG sequence, unlike desktop/CLI/AE exclusive
sequence OR video OR EXR), and its progress bar was pinned at 10%
for the whole job -- the pipeline's (message, fraction) callback was
flattened to a constant, so a long alpha stage read as a hang.
Previews also assumed sequence files, so a video/EXR job would have
shown an empty gallery.
"""
import os
import zipfile

os.environ["no_proxy"] = "localhost,127.0.0.1"
os.environ["NO_PROXY"] = "localhost,127.0.0.1"

import numpy as np
import pytest

import app as app_module
from amvfx import io_utils


def _still(tmp_path):
    src = tmp_path / "still.png"
    io_utils.save_png(str(src), np.full((16, 16, 3), 0.5, np.float32))
    return str(src)


def _fake_run(captured, mode="sequence"):
    def run(src, out_dir, **kw):
        captured.update(kw)
        kw["progress"]("Alpha — frame 1/2", 0.42)
        for pname in ("source", "alpha"):
            io_utils.save_png(
                os.path.join(out_dir, pname, "frame_0000.png"),
                np.full((16, 16, 3), 0.5, np.float32))
        return {"profile": "lite", "frames": 1, "resolution": [16, 16],
                "passes": ["source", "alpha"],
                "exports": {"output_mode": mode,
                            "image_format": kw.get("image_format", "png"),
                            "video_container": kw.get("video_container"),
                            "multilayer_exr": bool(kw.get("exr_companion"))}}
    return run


class _Progress:
    def __init__(self):
        self.calls = []

    def __call__(self, fraction, desc=None):
        self.calls.append((fraction, desc))


def test_output_choices_forwarded_and_progress_real(tmp_path, monkeypatch):
    captured = {}
    monkeypatch.setattr(app_module, "run", _fake_run(captured))
    prog = _Progress()
    previews, _z, _zl, zip_path, note, _h, _out, _g = app_module.process(
        _still(tmp_path), "lite", ["source", "alpha"],
        "BiRefNet (AI matte)", "green",
        output_mode="sequence", image_format="tiff",
        exr_companion=True, progress=prog)
    assert captured["output_mode"] == "sequence"
    assert captured["image_format"] == "tiff"
    assert captured["exr_companion"] is True
    # Real fraction forwarded, not pinned at 0.1.
    assert prog.calls == [(0.42, "Alpha — frame 1/2")]
    assert [label for _p, label in previews] == ["source", "alpha"]
    assert all(os.path.exists(p) for p, _l in previews)
    assert "TIFF sequences" in note
    with zipfile.ZipFile(zip_path) as z:
        names = z.namelist()
    assert not any("preview_" in n for n in names)


def test_invalid_combo_refused_before_run(tmp_path, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("run called for invalid combo")

    monkeypatch.setattr(app_module, "run", boom)
    with pytest.raises(Exception) as exc:  # ProRes only in MOV
        app_module.process(
            _still(tmp_path), "lite", ["source"], "BiRefNet (AI matte)",
            "green", output_mode="video", video_container="mp4",
            video_codec="prores", progress=_Progress())
    assert "prores" in str(exc.value).lower()


def test_video_from_still_refused_before_run(tmp_path, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("run called for video-from-still")

    monkeypatch.setattr(app_module, "run", boom)
    with pytest.raises(Exception) as exc:
        app_module.process(
            _still(tmp_path), "lite", ["source"], "BiRefNet (AI matte)",
            "green", output_mode="video", progress=_Progress())
    assert "still image" in str(exc.value)
