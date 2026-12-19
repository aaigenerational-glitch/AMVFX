"""Evening bundle v0.212.0: hero canvas / Blender detection /
host zip packaging / swatch labels.

Regressions: the hero particle canvas bitmap was CSS-sized, so on
150%/200% scaled displays the browser upscaled it into soft blobs,
and getComputedStyle ran every frame for two accent strings; Linux
Blender detection ignored $XDG_CONFIG_HOME (Blender's manual says
the user dir moves with it), and the version parse scanned the
whole path, so a dotted username (john.2026) read as Blender
(2026, 12) and a legacy install was sent to the extensions layout;
the CEP/Blender zip builders packaged interrupted-write *.tmp and
OS junk, wrote the zip in place (half-written zip looks
installable), and the CEP build never required the panel icons its
manifest references; desktop accent swatches had only a title, no
accessible name.
"""
import importlib.util
import json
import os
import shutil
import subprocess
import zipfile

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as fh:
        return fh.read()


def _load(name, relpath):
    spec = importlib.util.spec_from_file_location(
        name, os.path.join(ROOT, relpath))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


JS = _read("desktop", "renderer", "app.js")
HTML = _read("desktop", "renderer", "index.html")


@pytest.mark.skipif(not shutil.which("node"), reason="node not available")
def test_hero_canvas_size_dpr():
    start = JS.index("function heroCanvasSize")
    end = JS.index("const reducedMotionQuery")
    script = JS[start:end] + """
const out = {
  retina: heroCanvasSize(800, 360, 2),
  scaled: heroCanvasSize(800, 360, 1.5),
  plain: heroCanvasSize(800, 360, 1),
  capped: heroCanvasSize(800, 360, 3),
  junk: heroCanvasSize(800, 360, undefined),
  tiny: heroCanvasSize(801, 361, 1.25),
};
console.log(JSON.stringify(out));
"""
    r = subprocess.run(["node", "-e", script], capture_output=True,
                       text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    assert out["retina"] == {"width": 1600, "height": 720, "scale": 2}
    assert out["scaled"] == {"width": 1200, "height": 540, "scale": 1.5}
    assert out["plain"] == {"width": 800, "height": 360, "scale": 1}
    assert out["capped"]["scale"] == 2
    assert out["junk"]["scale"] == 1
    assert out["tiny"]["width"] == 1001  # rounded, not truncated


def test_hero_loop_draws_in_css_pixels_and_caches_accents():
    assert "ctx.setTransform(size.scale" in JS
    assert "particleAdvance(p, dt, cssW, cssH)" in JS
    assert "accentKey" in JS
    # DPR change (drag to a differently-scaled monitor) re-sizes.
    assert "dppx" in JS


def test_accent_swatches_have_accessible_names():
    assert HTML.count('aria-label="Accent ') == 4


@pytest.mark.parametrize("relpath", ["amvfx/host_extensions.py",
                                     "installer/install.py"])
def test_blender_version_parse_anchored(relpath):
    mod = _load("blender_parse_" + relpath.replace("/", "_"), relpath)
    parse = mod._blender_version_of_dir
    # Dotted username / parent folder must not win over the real
    # <ver> component above scripts/addons.
    assert parse(r"C:\Users\john.2026\AppData\Roaming"
                 r"\Blender Foundation\Blender\4.0\scripts\addons") \
        == (4, 0)
    assert parse("/home/john.2026/.config/blender/5.2/scripts/addons") \
        == (5, 2)
    assert parse("/x/2026.12/blender/3.6/scripts/addons") == (3, 6)
    # No scripts/addons tail: no known version, legacy layout.
    assert parse("/home/x/custom-addons") is None
    plan = mod.blender_install_plan([
        r"C:\Users\john.2026\AppData\Roaming\Blender Foundation"
        r"\Blender\4.0\scripts\addons"])
    assert plan[0][1] == "amvfx_blender_export"
    assert "extensions" not in plan[0][0].replace("\\", "/")


def test_blender_detection_honours_xdg_config_home(tmp_path,
                                                    monkeypatch):
    from amvfx import host_extensions
    if host_extensions.IS_WIN or host_extensions.IS_MAC:
        pytest.skip("Linux XDG path")
    cfg = tmp_path / "xdg"
    addons = cfg / "blender" / "5.2" / "scripts" / "addons"
    addons.mkdir(parents=True)
    monkeypatch.delenv("AMVFX_BLENDER_ADDONS_DIRS", raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(cfg))
    assert host_extensions.detect_blender_addons_dirs() == [str(addons)]
    inst = _load("amvfx_installer_xdg", "installer/install.py")
    assert inst.detect_blender_addons_dirs() == [str(addons)]


def test_cep_zip_excludes_junk_and_requires_icons(tmp_path):
    build = _load("ae_build_cep_v212", "AE/build_cep.py")
    for icon in ("images/IconLight.png", "images/IconLight@2X.png",
                 "images/IconDark.png", "images/IconDark@2X.png"):
        assert icon in build.REQUIRED
    out, names = build.build(tmp_path / "cep.zip")
    assert not any(n.endswith((".tmp", ".pyc", ".zip"))
                   or ".DS_Store" in n or "__pycache__" in n
                   for n in names)
    assert zipfile.ZipFile(out).testzip() is None
    assert not os.path.exists(str(out) + ".tmp")


def test_blender_zips_exclude_junk_and_write_atomically(tmp_path):
    build = _load("blender_build_zip_v212", "Blender Export/build_zip.py")
    for fn, name in ((build.build_extension, "ext.zip"),
                     (build.build_legacy, "legacy.zip")):
        out, names = fn(tmp_path / name)
        assert not any(n.endswith((".tmp", ".pyc", ".zip"))
                       or ".DS_Store" in n or "__pycache__" in n
                       for n in names)
        assert zipfile.ZipFile(out).testzip() is None
        assert not os.path.exists(str(out) + ".tmp")
