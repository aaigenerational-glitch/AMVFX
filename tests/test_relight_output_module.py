"""v0.144.0: Relight uses the same Output Module as Generate.

Bug fixed: `amvfx relight --set exposure=999` (any clamped setting)
crashed with NameError: name 'sys' is not defined -- relight_main
printed clamp warnings to sys.stderr without importing sys, so the
v0.132.0 range-clamping report killed the CLI exactly when it had
something to report. Unknown --set fields likewise tracebacked.

Feature: relight export was hardcoded PNG sequence / H.264
relit.mp4 while Generate had the full Output Module. Relight now
takes image_format (png/jpeg/16-bit tiff) and video
container/codec/CRF with the same container/codec matrix, invalid
pairs refused before rendering, exclusive publish across every
relit container, and the record naming what was actually written.
"""
import json
import shutil

import numpy as np
import pytest

from amvfx import io_utils, relight
from amvfx.cli import relight_main


def _job(tmp_path, frames=2):
    job = tmp_path / "job"
    for i in range(frames):
        io_utils.save_png(str(job / "source" / f"frame_{i:04d}.png"),
                          np.full((24, 32, 3), 0.2, np.float32))
        io_utils.save_png(str(job / "depth" / f"frame_{i:04d}.png"),
                          np.full((24, 32, 3), 0.5, np.float32))
    (job / "manifest.json").write_text(
        json.dumps({"fps": 24, "frames": frames}))
    return job


def test_cli_clamped_setting_warns_instead_of_nameerror(
        tmp_path, capsys):
    job = _job(tmp_path)
    assert relight_main([str(job), "--set", "exposure=999"]) == 0
    err = capsys.readouterr().err
    assert "settings adjusted" in err and "exposure" in err
    assert (job / "relit" / "frame_0000.png").exists()


def test_cli_unknown_override_is_clean_error(tmp_path):
    job = _job(tmp_path)
    with pytest.raises(SystemExit):
        relight_main([str(job), "--set", "bogus=1"])


def test_invalid_combo_refused_before_touching_previous(tmp_path):
    job = _job(tmp_path)
    relight.relight_job(str(job))
    before = (job / "relit" / "frame_0000.png").read_bytes()
    settings_before = (job / "relight_settings.json").read_bytes()
    with pytest.raises(ValueError, match="cannot go in"):
        relight.relight_job(str(job), output_mode="video",
                            video_container="mp4", video_codec="prores")
    for bad_crf in (True, -1, 52, 10 ** 9, "18"):
        with pytest.raises(ValueError, match="video_crf"):
            relight.relight_job(str(job), output_mode="video",
                                video_crf=bad_crf)
    with pytest.raises(ValueError, match="image_format"):
        relight.relight_job(str(job), image_format="gif")
    assert (job / "relit" / "frame_0000.png").read_bytes() == before
    assert (job / "relight_settings.json").read_bytes() == settings_before


def test_jpeg_sequence_replaces_previous_movie(tmp_path):
    job = _job(tmp_path)
    (job / "relit.mov").write_bytes(b"previous movie")
    record = relight.relight_job(str(job), image_format="jpeg")
    assert record["image_format"] == "jpeg"
    assert record["first_frame"].endswith("frame_0000.jpg")
    assert (job / "relit" / "frame_0000.jpg").exists()
    assert (job / "relit" / "frame_0001.jpg").exists()
    assert not list((job / "relit").glob("*.png"))
    assert not (job / "relit.mov").exists()  # exclusive output
    assert any("JPEG" in w for w in record["warnings"])


def test_tiff_sequence_is_16bit(tmp_path):
    job = _job(tmp_path)
    record = relight.relight_job(str(job), image_format="tiff")
    assert record["first_frame"].endswith("frame_0000.tif")
    import cv2
    img = cv2.imread(record["first_frame"], cv2.IMREAD_UNCHANGED)
    assert img is not None and img.dtype == np.uint16


@pytest.mark.skipif(not shutil.which("ffmpeg"),
                    reason="ffmpeg not available")
def test_prores_mov_video_replaces_mp4_and_sequence(tmp_path):
    job = _job(tmp_path)
    relight.relight_job(str(job))  # sequence first
    (job / "relit.mp4").write_bytes(b"previous mp4")
    record = relight.relight_job(
        str(job), output_mode="video", video_container="mov",
        video_codec="prores", video_crf=10)
    assert record["video_container"] == "mov"
    assert record["video_codec"] == "prores"
    assert record["relit_video"].endswith("relit.mov")
    assert record["relit_mp4"] is None  # truthful, not a stale name
    assert (job / "relit.mov").stat().st_size > 0
    assert not (job / "relit.mp4").exists()
    assert not list((job / "relit").glob("frame_*"))
    assert any("ProRes" in w for w in record["warnings"])


def test_desktop_and_ae_surfaces_carry_output_module():
    import pathlib
    root = pathlib.Path(__file__).resolve().parent.parent
    html = (root / "desktop/renderer/index.html").read_text()
    app = (root / "desktop/renderer/app.js").read_text()
    for ident in ("rel-imgfmt", "rel-container", "rel-codec", "rel-crf"):
        assert ident in html and ident in app
    assert "renderRelightOutputModule" in app
    host = (root / "AE/cep-extension/host/AMVFX_Host.jsx").read_text()
    panel = (root / "AE/AMVFX_Panel.jsx").read_text()
    for text in (host, panel):
        for ext in ("/relit.mp4", "/relit.mov", "/relit.mkv",
                    "/relit.webm"):
            assert ext in text
