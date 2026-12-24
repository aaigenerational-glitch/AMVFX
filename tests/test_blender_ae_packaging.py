"""Blender 5.x extension + AE CEP packaging/structure tests.

John's live-testing bundle (2026-12-10): add-on missing in Blender
5.2.2 Preferences, AE extension errors + no preview/studio. No real
Blender/AE here — these pin the packaging contracts and panel
structure that the official docs require.
"""
import importlib.util
import os
import tomllib
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load(name, relpath):
    spec = importlib.util.spec_from_file_location(
        name, os.path.join(ROOT, relpath))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_blender_manifest_schema():
    path = os.path.join(ROOT, "Blender Export", "amvfx_blender_export",
                        "blender_manifest.toml")
    with open(path, "rb") as f:
        m = tomllib.load(f)
    for field in ("schema_version", "id", "version", "name", "tagline",
                  "maintainer", "type", "blender_version_min", "license"):
        assert m[field], field
    assert m["schema_version"] == "1.0.0"
    assert m["type"] == "add-on"
    assert m["id"] == "amvfx_blender_export"
    assert len(m["tagline"]) <= 64 and not m["tagline"].endswith(".")
    assert m["blender_version_min"] >= "4.2.0"
    assert m["license"] == ["SPDX:MIT"]
    version = open(os.path.join(ROOT, "VERSION")).read().strip()
    assert m["version"] == version


def test_blender_extension_zip_layout(tmp_path):
    build = _load("blender_build_zip", "Blender Export/build_zip.py")
    out, names = build.build_extension(tmp_path / "ext.zip")
    # Official extension layout: manifest + __init__ at zip root.
    assert "blender_manifest.toml" in names
    assert "__init__.py" in names
    assert not any(n.startswith("amvfx_blender_export/") for n in names)
    out2, names2 = build.build_legacy(tmp_path / "legacy.zip")
    assert "amvfx_blender_export/__init__.py" in names2
    assert zipfile.ZipFile(out).testzip() is None


def test_installer_blender_plan_5x_vs_legacy():
    inst = _load("amvfx_installer", "installer/install.py")
    plan = inst.blender_install_plan([
        r"C:\Users\x\AppData\Roaming\Blender Foundation\Blender\5.2"
        r"\scripts\addons",
        "/home/x/.config/blender/4.0/scripts/addons",
    ])
    assert plan[0][0].endswith(
        "5.2/extensions/user_default/amvfx_blender_export")
    assert plan[0][1] == "bl_ext.user_default.amvfx_blender_export"
    assert plan[1][0].endswith("4.0/scripts/addons/amvfx_blender_export")
    assert plan[1][1] == "amvfx_blender_export"


def test_cep_package_layout(tmp_path):
    build = _load("ae_build_cep", "AE/build_cep.py")
    out, names = build.build(tmp_path / "cep.zip")
    for required in build.REQUIRED:
        assert required in names
    manifest = open(os.path.join(
        ROOT, "AE", "cep-extension", "CSXS", "manifest.xml")).read()
    assert "<Menu>AMVFX</Menu>" in manifest  # Window > Extensions > AMVFX
    assert "--enable-nodejs" in manifest
    version = open(os.path.join(ROOT, "VERSION")).read().strip()
    assert f'ExtensionBundleVersion="{version}"' in manifest


def test_cep_panel_structure_and_fixes():
    client = os.path.join(ROOT, "AE", "cep-extension", "client")
    html = open(os.path.join(client, "index.html")).read()
    for tab in ("generate", "studio", "color", "timeline", "stage", "library", "customize"):
        assert f'data-tab="{tab}"' in html
        assert f'id="tab-{tab}"' in html
    assert 'id="stage"' in html and 'id="handles"' in html
    assert 'id="addLight"' in html and 'id="libraryGrid"' in html
    js = open(os.path.join(client, "main.js")).read()
    # Root-cause fixes: JSON bridge, no tilde/python3 Windows defaults,
    # engine stderr surfaced, Node spawn with progress.
    assert "JSON.stringify(JSON.stringify" in js
    assert 'value="~/AMVFX"' not in html
    assert "child_process" in js and "stderr" in js
    assert "relight_frame_preview" in js  # live studio preview
    assert "history.json" in js           # library of generated jobs
    host = open(os.path.join(ROOT, "AE", "cep-extension", "host",
                             "AMVFX_Host.jsx")).read()
    for fn in ("amvfxPickFolder", "amvfxPickFile",
               "amvfxImportFolderJson", "amvfxImportRelightJson",
               "amvfxImportRelitJson", "amvfxSelectedSourceJson"):
        assert f"function {fn}" in host
    assert "amvfxSortedFiles" in host  # sequences sorted, frame_0000 first
    assert "openInViewer" in host
    # John's exact errors: DONE_NO_MANIFEST / no output folder /
    # generate passes first — job state must persist and Done must
    # verify the manifest; import/relight fall back to picker.
    assert "DONE_NO_MANIFEST" not in js and "DONE_NO_MANIFEST" not in host
    assert "amvfxJobDir" in js and "ensureJobDir" in js
    assert 'exists(job.out + "/manifest.json")' in js
