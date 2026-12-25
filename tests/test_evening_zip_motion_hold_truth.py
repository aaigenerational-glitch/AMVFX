"""Evening bundle (v0.289.0): stale manual-install zips, duplicate
reduced-motion listener, AE hold-keyframe segment truth.

- The manual-install zips are gitignored (text-only update
  channel), so no update ever refreshed them: CEP zip v0.263.0,
  Blender zips v0.44.0 against v0.287.0 source, while the
  installer tells the user to Install from Disk with that zip.
  Extension sync (update/install/startup) now rebuilds them.
- A duplicate unguarded OS reduced-motion listener called
  applySettings({}) before first status arrived, consuming the
  one-time force-all so Customize controls stayed at HTML
  defaults over saved values (then Save wrote defaults back).
- AE opacity hold keys set HOLD incoming+outgoing; AMVFX easing
  governs the segment starting at its key, so incoming HOLD froze
  the previous segment and turned a fade-in into a pop.
"""
import os
import subprocess
import zipfile

from amvfx import host_extensions

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as fh:
        return fh.read()


def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def test_manual_zips_rebuilt_from_payload(tmp_path):
    app = str(tmp_path)
    _write(os.path.join(app, "AE", "cep-extension", "CSXS",
                        "manifest.xml"), "v288")
    _write(os.path.join(app, "AE", "cep-extension", "client",
                        "main.js"), "panel")
    _write(os.path.join(app, "AE", "cep-extension", "junk.tmp"),
           "junk")
    _write(os.path.join(app, "Blender Export",
                        "amvfx_blender_export", "__init__.py"),
           "addon")
    _write(os.path.join(app, "Blender Export",
                        "amvfx_blender_export",
                        "blender_manifest.toml"), "manifest")
    # Stale zips from an old install.
    for stale in (os.path.join(app, "AE", "AMVFX_CEP_Source.zip"),
                  os.path.join(app, "Blender Export",
                               "AMVFX_Blender_Extension.zip"),
                  os.path.join(app, "Blender Export",
                               "AMVFX_Blender_Export.zip")):
        with zipfile.ZipFile(stale, "w") as z:
            z.writestr("old.txt", "v0.44.0")
    report, logs = [], []
    host_extensions._rebuild_manual_zips(
        app, "0.290.0", logs.append, report,
        want=lambda host: True)
    assert [r["status"] for r in report] == ["updated"] * 3
    with zipfile.ZipFile(os.path.join(
            app, "AE", "AMVFX_CEP_Source.zip")) as z:
        assert z.namelist() == ["CSXS/manifest.xml",
                                "client/main.js"]
        assert z.read("CSXS/manifest.xml") == b"v288"
    with zipfile.ZipFile(os.path.join(
            app, "Blender Export",
            "AMVFX_Blender_Extension.zip")) as z:
        assert sorted(z.namelist()) == ["__init__.py",
                                        "blender_manifest.toml"]
    with zipfile.ZipFile(os.path.join(
            app, "Blender Export",
            "AMVFX_Blender_Export.zip")) as z:
        assert sorted(z.namelist()) == [
            "amvfx_blender_export/__init__.py",
            "amvfx_blender_export/blender_manifest.toml"]
    # Second run: byte-identical entries are current, not rewritten.
    mtimes = {r["destination"]: os.path.getmtime(r["destination"])
              for r in report}
    report2 = []
    host_extensions._rebuild_manual_zips(
        app, "0.290.0", logs.append, report2,
        want=lambda host: True)
    assert [r["status"] for r in report2] == ["current"] * 3
    assert all(os.path.getmtime(r["destination"])
               == mtimes[r["destination"]] for r in report2)
    # Host subset: ae-only sync does not touch Blender zips.
    report3 = []
    host_extensions._rebuild_manual_zips(
        app, "0.290.0", logs.append, report3,
        want=lambda host: host == "ae")
    assert len(report3) == 1
    # Sync path actually calls the rebuild.
    assert "_rebuild_manual_zips(app_dir, version, log, report," \
        in read("amvfx", "host_extensions.py")


def test_single_guarded_reduced_motion_listener():
    app_js = read("desktop", "renderer", "app.js")
    assert app_js.count(
        'reducedMotionQuery.addEventListener("change"') == 1
    # The surviving listener is the guarded one.
    idx = app_js.index('reducedMotionQuery.addEventListener("change"')
    window = app_js[idx:idx + 400]
    assert "Object.keys(state.settings).length" in window
    assert "new Set()" in window
    assert "syncHeroVideo()" in window


def test_ae_hold_key_governs_only_its_own_segment():
    for parts in (("AE", "AMVFX_Panel.jsx"),
                  ("AE", "cep-extension", "host",
                   "AMVFX_Host.jsx")):
        jsx = read(*parts)
        assert "prevHold" in jsx, parts
        assert "opacityKeys[i - 1].easing" in jsx, parts
        # No HOLD/HOLD pair remains.
        assert "KeyframeInterpolationType.HOLD,\n" \
               "                            " \
               "KeyframeInterpolationType.HOLD" not in jsx
        # Syntax check (JSX is plain ES3; node via stdin).
        proc = subprocess.run(
            ["node", "--check"], input=jsx.encode(),
            capture_output=True)
        assert proc.returncode == 0, proc.stderr.decode()


def test_version_bumped_everywhere():
    assert read("VERSION").strip() == "0.308.0"
    assert '__version__ = "0.308.0"' in read("amvfx", "__init__.py")
    assert '"version": "0.308.0"' in read("desktop", "package.json")
    assert 'ExtensionBundleVersion="0.308.0"' in read(
        "AE", "cep-extension", "CSXS", "manifest.xml")
    assert '__version__ = "0.308.0"' in read(
        "DaVinci", "AMVFX_Resolve.py")
