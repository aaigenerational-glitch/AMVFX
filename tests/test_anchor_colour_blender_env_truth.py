"""Anchor bundle v0.214.0: movie colour tags / Blender env dirs.

Regressions: encode_video passed -color_primaries/-color_trc as
output options, but ffprobe showed primaries/transfer "unknown"
on every codec (matrix+range landed) -- the encoder takes colour
properties from the frames, so AE/Resolve colour management had
to guess; the legacy encode_mp4 had no tags at all. The filter
chain now stamps BT.709 primaries/transfer/matrix/range via
scale+setparams, asserted here with real ffprobe reads (an
argv-only test passed while the files were untagged).
Blender detection ignored BLENDER_USER_RESOURCES /
BLENDER_USER_SCRIPTS / BLENDER_USER_EXTENSIONS (Blender manual:
they replace/override the user directory), so a portable/studio
Blender read as "not detected" and the add-on never synced to
the folder Blender actually reads.
"""
import importlib.util
import json
import os
import shutil
import subprocess

import numpy as np
import pytest

from amvfx import host_extensions, io_utils

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load_installer():
    spec = importlib.util.spec_from_file_location(
        "amvfx_installer_v214",
        os.path.join(ROOT, "installer", "install.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _seq(tmp_path):
    d = tmp_path / "seq"
    d.mkdir()
    frame = np.zeros((64, 64, 3), dtype=np.float32)
    frame[:, :, 0] = 0.8
    frame[:, :, 1] = 0.4
    for i in range(3):
        io_utils.save_png(str(d / f"frame_{i:04d}.png"), frame)
    return str(d)


def _probe_colour(path):
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        pytest.skip("ffprobe not available")
    r = subprocess.run(
        [ffprobe, "-v", "error", "-select_streams", "v:0",
         "-show_entries",
         "stream=color_space,color_transfer,color_primaries,"
         "color_range",
         "-of", "json", path],
        capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)["streams"][0]


@pytest.mark.skipif(shutil.which("ffmpeg") is None,
                    reason="ffmpeg not installed")
@pytest.mark.parametrize("container,codec", [
    ("mp4", "h264"), ("mp4", "h265"), ("mkv", "h264"),
    ("mov", "prores"), ("webm", "vp9"),
])
def test_movie_colour_tags_land_in_file(tmp_path, container, codec):
    out = str(tmp_path / f"o.{container}")
    assert io_utils.encode_video(_seq(tmp_path), out, 24,
                                 container=container, codec=codec), \
        io_utils.last_encode_error()
    colour = _probe_colour(out)
    assert colour["color_primaries"] == "bt709"
    assert colour["color_transfer"] == "bt709"
    assert colour["color_space"] == "bt709"
    assert colour["color_range"] == "tv"


@pytest.mark.skipif(shutil.which("ffmpeg") is None,
                    reason="ffmpeg not installed")
def test_encode_mp4_colour_tags_land_in_file(tmp_path):
    out = str(tmp_path / "o.mp4")
    assert io_utils.encode_mp4(_seq(tmp_path), out, 24), \
        io_utils.last_encode_error()
    colour = _probe_colour(out)
    assert colour["color_primaries"] == "bt709"
    assert colour["color_transfer"] == "bt709"
    assert colour["color_space"] == "bt709"
    assert colour["color_range"] == "tv"


@pytest.fixture
def clean_blender_env(monkeypatch):
    for var in ("AMVFX_BLENDER_ADDONS_DIRS", "BLENDER_USER_RESOURCES",
                "BLENDER_USER_SCRIPTS", "BLENDER_USER_EXTENSIONS"):
        monkeypatch.delenv(var, raising=False)
    return monkeypatch


def _both_modules():
    return [host_extensions, _load_installer()]


def test_blender_user_resources_replaces_user_dir(tmp_path,
                                                  clean_blender_env):
    res = tmp_path / "blender-user"
    clean_blender_env.setenv("BLENDER_USER_RESOURCES", str(res))
    for mod in _both_modules():
        assert mod.detect_blender_addons_dirs() == [
            str(res / "scripts" / "addons")]
        plan = mod.blender_install_plan(
            mod.detect_blender_addons_dirs())
        dests = [p[0] for p in plan]
        # Legacy copy + Extensions-layout copy (version is not in
        # the path; legacy alone does not show on 4.2+/5.x).
        assert str(res / "scripts" / "addons"
                   / "amvfx_blender_export") in dests
        assert str(res / "extensions" / "user_default"
                   / "amvfx_blender_export") in dests
        assert ("bl_ext.user_default.amvfx_blender_export"
                in [p[1] for p in plan])


def test_blender_user_scripts_and_extensions_win(tmp_path,
                                                 clean_blender_env):
    res = tmp_path / "res"
    scripts = tmp_path / "scripts"
    ext = tmp_path / "ext"
    clean_blender_env.setenv("BLENDER_USER_RESOURCES", str(res))
    clean_blender_env.setenv("BLENDER_USER_SCRIPTS", str(scripts))
    clean_blender_env.setenv("BLENDER_USER_EXTENSIONS", str(ext))
    for mod in _both_modules():
        assert mod.detect_blender_addons_dirs() == [
            str(scripts / "addons")]
        plan = mod.blender_install_plan(
            mod.detect_blender_addons_dirs())
        dests = [p[0] for p in plan]
        assert str(ext / "user_default"
                   / "amvfx_blender_export") in dests
        assert not any(str(res) in d for d in dests)


def test_blender_user_extensions_alone_still_plans(tmp_path,
                                                   clean_blender_env):
    ext = tmp_path / "ext"
    clean_blender_env.setenv("BLENDER_USER_EXTENSIONS", str(ext))
    for mod in _both_modules():
        # No default user folders needed for the env copy to plan
        # (installer used to skip on empty addons dirs).
        plan = mod.blender_install_plan([])
        assert plan == [(str(ext / "user_default"
                             / "amvfx_blender_export"),
                         "bl_ext.user_default.amvfx_blender_export")]


def test_amvfx_override_beats_blender_env(tmp_path,
                                          clean_blender_env):
    clean_blender_env.setenv("BLENDER_USER_RESOURCES",
                             str(tmp_path / "res"))
    clean_blender_env.setenv("AMVFX_BLENDER_ADDONS_DIRS",
                             str(tmp_path / "mine"))
    for mod in _both_modules():
        assert mod.detect_blender_addons_dirs() == [
            str(tmp_path / "mine")]
        plan = mod.blender_install_plan([str(tmp_path / "mine")])
        assert plan == [(str(tmp_path / "mine"
                             / "amvfx_blender_export"),
                         "amvfx_blender_export")]


def test_cep_panel_controls_have_programmatic_labels():
    import re
    html = open(os.path.join(
        ROOT, "AE", "cep-extension", "client", "index.html"),
        encoding="utf-8").read()
    labelled = set(re.findall(r'<label[^>]*for="([^"]+)"', html))
    for m in re.finditer(r"<label[^>]*>(.*?)</label>", html, re.S):
        labelled.update(re.findall(r'\bid="([^"]+)"', m.group(1)))
    labelled.update(re.findall(
        r'<(?:input|select|textarea)[^>]*\bid="([^"]+)"[^>]*'
        r'aria-label="[^"]+"', html))
    controls = re.findall(
        r'<(?:input|select|textarea)[^>]*\bid="([^"]+)"', html)
    assert controls
    # Visual <label> text without for= neither focuses the control
    # on click nor names it for assistive tech.
    assert [c for c in controls if c not in labelled] == []
    # Symbol-only frame steppers need names too.
    assert 'id="framePrev" aria-label="Previous frame"' in html
    assert 'id="frameNext" aria-label="Next frame"' in html


def test_desktop_controls_have_programmatic_labels():
    import re
    html = open(os.path.join(ROOT, "desktop", "renderer",
                             "index.html"), encoding="utf-8").read()
    labelled = set(re.findall(r'<label[^>]*for="([^"]+)"', html))
    for m in re.finditer(r"<label[^>]*>(.*?)</label>", html, re.S):
        labelled.update(re.findall(r'\bid="([^"]+)"', m.group(1)))
    labelled.update(re.findall(
        r'<(?:input|select|textarea)[^>]*\bid="([^"]+)"[^>]*'
        r'aria-label="[^"]+"', html))
    controls = re.findall(
        r'<(?:input|select|textarea)[^>]*\bid="([^"]+)"', html)
    assert len(controls) > 50
    assert [c for c in controls if c not in labelled] == []


def test_installer_refuses_non_install_target_with_conflicts(tmp_path):
    inst = _load_installer()
    target = tmp_path / "my-stuff"
    for name in ("desktop", "docs", "examples"):
        (target / name).mkdir(parents=True)
        (target / name / "KEEP.txt").write_text("mine")
    with pytest.raises(SystemExit, match="not an AMVFX install"):
        inst.install_app(str(target), dry=False)
    for name in ("desktop", "docs", "examples"):
        assert (target / name / "KEEP.txt").read_text() == "mine"


def test_cli_relight_stdout_is_json_and_errors_clean(monkeypatch,
                                                    capsys):
    from amvfx import cli, relight

    def fake_job(job_dir, progress=None, **kw):
        progress("rendering frame 1")
        return {"ok": True}

    monkeypatch.setattr(relight, "relight_job", fake_job)
    assert cli.relight_main(["some-job"]) == 0
    out, err = capsys.readouterr()
    assert json.loads(out) == {"ok": True}  # progress not in stdout
    assert "[amvfx] rendering" in err

    def boom(job_dir, progress=None, **kw):
        raise RuntimeError("output folder is read-only")

    monkeypatch.setattr(relight, "relight_job", boom)
    assert cli.relight_main(["some-job"]) == 1
    out, err = capsys.readouterr()
    assert out == ""
    assert err.strip() == "error: output folder is read-only"
