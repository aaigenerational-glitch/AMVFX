"""v0.123.0: AE Library/import read every Output Module mode.

The CEP panel + host and the ScriptUI panel scanned only PNG
sequences and per-pass .mp4, so a ProRes .mov / VP9 .webm / JPEG /
TIFF-sequence / EXR-mode job read as "no passes", video-mode relit
(relit.mp4, no relit/ folder) could not be imported, library
thumbnails broke, and AE conformed sequences to its default fps
instead of the manifest fps. These contract tests pin the AE-side
extension sets to the engine's own matrix so they cannot drift.
"""
import os
import re

from amvfx import output_module

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(*parts):
    with open(os.path.join(ROOT, *parts)) as f:
        return f.read()


HOST = _read("AE", "cep-extension", "host", "AMVFX_Host.jsx")
MAIN = _read("AE", "cep-extension", "client", "main.js")
PANEL = _read("AE", "AMVFX_Panel.jsx")


def test_ae_video_exts_cover_every_output_container():
    containers = set(output_module.CONTAINER_CODECS)
    for src, name in ((HOST, "host"), (MAIN, "main"), (PANEL, "panel")):
        for ext in containers:
            assert f'"{ext}"' in src, f"{name} missing .{ext} jobs"


def test_ae_sequence_exts_cover_every_image_format():
    exts = {spec["ext"].lstrip(".")
            for spec in output_module.IMAGE_SPECS.values()}
    for src, name in ((HOST, "host"), (PANEL, "panel")):
        for ext in exts:
            assert f'"{ext}"' in src, f"{name} missing .{ext} sequences"
    # client regex form: png|jpe?g|tiff?|exr
    assert r"\.(png|jpe?g|tiff?|exr)$" in MAIN


def test_host_import_is_manifest_driven():
    assert "amvfxReadManifest" in HOST
    assert "video_files" in HOST          # declared movie, exact container
    assert "image_format" in HOST         # declared sequence format wins
    assert "AMVFX_multilayer_EXR" in HOST  # EXR-mode job imports at all
    assert "conformFrameRate" in HOST     # manifest fps, not AE default


def test_host_relit_accepts_video_mode():
    assert '"/relit.mp4"' in HOST
    assert "relight_settings.json" in HOST
    assert "declaredName" in HOST
    assert '"/relit.mp4"' in PANEL


def test_client_scan_and_library_are_mode_aware():
    assert "passMovie" in MAIN and "readManifest" in MAIN
    assert 'found.push("exr")' in MAIN
    # frame count from manifest (video/EXR jobs have no source/*.png)
    assert "manifest.frames" in MAIN
    # no hardcoded single-format thumbnail / movie paths left
    assert "frame_0001.png" not in MAIN
    assert '"/source.mp4"' not in MAIN
    assert "libNoThumb" in MAIN  # EXR card placeholder, not broken <img>


def test_client_preview_fallback_uses_real_frame_file():
    # frames are 0-based (frame_0000.*); the old fallback asked for
    # frame+1 as .png only, so it showed the wrong/missing frame.
    assert 'String(state.frame + 1).padStart(4, "0") + ".png"' not in MAIN
    assert "seqFiles(state.jobDir" in MAIN


def test_no_png_or_mp4_only_scans_left_in_ae():
    for src, name in ((HOST, "host"), (MAIN, "main"), (PANEL, "panel")):
        assert not re.search(r'getFiles\("\*\.png"\) \|\| \[\];\s*\n'
                             r'\s*files\.sort', src), name
    assert 'name + ".mp4"' not in HOST
    assert 'name + ".mp4"' not in MAIN
    assert 'name + ".mp4"' not in PANEL
