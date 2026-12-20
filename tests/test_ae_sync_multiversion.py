"""Multi-AE-version sync (John photo, 2026-12-19).

Updates list showed Blender x4 identical rows, AE panel x2
"current — per-user copy", then AE panel ERROR [Errno 13] for
AE 2026 Program Files. Causes: the per-user fallback ran only
once (later AE versions kept their error row), the per-user
folder for a newer AE year was never derived when an older
year's folder existed, and rows carried no version label.
"""
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from amvfx import host_extensions as hx  # noqa: E402


def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


def _setup(tmp):
    app = os.path.join(tmp, "AMVFX")
    _write(os.path.join(app, "VERSION"), "9.9.9\n")
    _write(os.path.join(app, "AE", "AMVFX_Panel.jsx"), "// new\n")
    app_dirs, user_dirs = [], []
    for year in ("2025", "2026"):
        d = os.path.join(tmp, "Program Files", "Adobe",
                         f"Adobe After Effects {year}", "Support Files",
                         "Scripts", "ScriptUI Panels")
        os.makedirs(d)
        _write(os.path.join(d, "AMVFX_Panel.jsx"), "// OLD\n")
        app_dirs.append(d)
        user_dirs.append(os.path.join(
            tmp, "Documents", "Adobe", f"After Effects {year}",
            "Scripts", "ScriptUI Panels"))
    # Only the 2025 per-user folder exists (2026 newly installed).
    os.makedirs(user_dirs[0])
    blender = [os.path.join(tmp, "blender", v, "scripts", "addons")
               for v in ("4.0", "4.2", "5.0", "5.2")]
    for d in blender:
        os.makedirs(d)
    env = {"AMVFX_AE_PANEL_DIRS": os.pathsep.join(app_dirs),
           "AMVFX_AE_USER_PANEL_DIRS": os.pathsep.join(user_dirs),
           "AMVFX_BLENDER_ADDONS_DIRS": os.pathsep.join(blender),
           "AMVFX_CEP_DIR": os.path.join(tmp, "nocep"),
           "AMVFX_RESOLVE_SCRIPTS_DIR": os.path.join(tmp, "nores")}
    return app, app_dirs, user_dirs, env


def test_every_ae_year_falls_back_per_user_no_errno_row(monkeypatch):
    with tempfile.TemporaryDirectory() as tmp:
        app, app_dirs, user_dirs, env = _setup(tmp)
        for k, v in env.items():
            monkeypatch.setenv(k, v)
        real_copy2 = shutil.copy2

        def guarded(src, dst, *a, **kw):
            if "Program Files" in str(dst):
                raise PermissionError(
                    13, "Permission denied", str(dst))
            return real_copy2(src, dst, *a, **kw)

        monkeypatch.setattr(hx.shutil, "copy2", guarded)
        report = hx.sync_host_extensions(app, log=lambda *a: None)
        ae = [r for r in report if "After Effects panel" in r["name"]]
        assert not [r for r in ae if r["status"] == "error"], ae
        assert {r["name"] for r in ae} == {
            "After Effects panel (2025)",
            "After Effects panel (2026)"}
        for ud in user_dirs:
            with open(os.path.join(ud, "AMVFX_Panel.jsx")) as f:
                assert f.read() == "// new\n"
        # Blender rows are version-labelled, never 4 identical rows.
        bl = [r["name"] for r in report if "Blender" in r["name"]]
        assert len(bl) == len(set(bl)) == 4, bl
        # Second sync: still no error row, per-user current.
        report2 = hx.sync_host_extensions(app, log=lambda *a: None)
        assert not [r for r in report2 if r["status"] == "error"]


def test_user_panel_map_unions_existing_and_derived(monkeypatch):
    with tempfile.TemporaryDirectory() as tmp:
        monkeypatch.delenv("AMVFX_AE_USER_PANEL_DIRS", raising=False)
        monkeypatch.setenv("HOME", tmp)
        existing = os.path.join(tmp, "Documents", "Adobe",
                                "After Effects 2025", "Scripts",
                                "ScriptUI Panels")
        os.makedirs(existing)
        app_dirs = [os.path.join(
            "C:\\Program Files\\Adobe\\Adobe After Effects 2026"
            "\\Support Files\\Scripts\\ScriptUI Panels")]
        m = hx.detect_ae_user_panel_map(app_dirs)
        assert set(m) == {"2025", "2026"}, m
        assert m["2026"].endswith(os.path.join(
            "After Effects 2026", "Scripts", "ScriptUI Panels"))
