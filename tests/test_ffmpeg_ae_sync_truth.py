"""FFmpeg truth + AE panel Errno 13 (John, 2026-12-13).

Generate must never block on missing ffmpeg for sequence/EXR/still;
video encode auto-installs the bundled ffmpeg. AE ScriptUI sync
into Program Files fails Errno 13 without admin — the per-user
Documents copy AE loads must be synced instead, reported as
updated, not an error repeated every launch.

Run: python tests/test_ffmpeg_ae_sync_truth.py
"""
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from amvfx import ffmpeg_tools, host_extensions, io_utils  # noqa: E402


def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


def test_ensure_installs_on_demand():
    calls = []
    real_find = ffmpeg_tools.find_ffmpeg
    state = {"found": None}
    ffmpeg_tools.find_ffmpeg = lambda app_dir=None: state["found"]

    def fake_pip():
        calls.append(1)
        state["found"] = "/fake/ffmpeg"

    try:
        path = ffmpeg_tools.ensure_ffmpeg(pip_install=fake_pip)
        assert path == "/fake/ffmpeg" and calls == [1]
        # Already present: no install.
        assert ffmpeg_tools.ensure_ffmpeg(
            pip_install=lambda: (_ for _ in ()).throw(
                AssertionError("must not install"))) == "/fake/ffmpeg"
        # Install failure names the sequence fallback.
        state["found"] = None
        try:
            ffmpeg_tools.ensure_ffmpeg(
                pip_install=lambda: (_ for _ in ()).throw(
                    RuntimeError("no network")))
            raise AssertionError("should raise")
        except RuntimeError as exc:
            assert "Image sequence" in str(exc), exc
    finally:
        ffmpeg_tools.find_ffmpeg = real_find
    print("PASS test_ensure_installs_on_demand")


def test_sequence_generate_never_needs_ffmpeg():
    # Preflight: sequence mode with no ffmpeg = ok, no ffmpeg error.
    from amvfx import preflight
    real = ffmpeg_tools.find_ffmpeg
    ffmpeg_tools.find_ffmpeg = lambda app_dir=None: None
    try:
        with tempfile.TemporaryDirectory() as tmp:
            img = os.path.join(tmp, "in.png")
            import numpy as np
            io_utils.save_png(img, np.zeros((16, 16, 3), np.float32))
            rep = preflight.check_generate(
                img, os.path.join(tmp, "out"), profile="lite",
                passes=["source"], export_video=False)
            assert rep["ok"], rep
            assert not any("ffmpeg" in e for e in rep["errors"])
            rep_v = preflight.check_generate(
                img, os.path.join(tmp, "out"), profile="lite",
                passes=["source"], export_video=True)
            assert rep_v["ok"], rep_v  # auto-install, not a block
            assert any("installed automatically" in w
                       for w in rep_v["warnings"]), rep_v
    finally:
        ffmpeg_tools.find_ffmpeg = real
    print("PASS test_sequence_generate_never_needs_ffmpeg")


def test_ae_panel_permission_fallback_per_user():
    with tempfile.TemporaryDirectory() as tmp:
        app = os.path.join(tmp, "AMVFX")
        _write(os.path.join(app, "VERSION"), "9.9.9\n")
        _write(os.path.join(app, "AE", "AMVFX_Panel.jsx"),
               "// new panel\n")
        app_panels = os.path.join(tmp, "Program Files", "Adobe",
                                  "Adobe After Effects 2025",
                                  "Support Files", "Scripts",
                                  "ScriptUI Panels")
        user_panels = os.path.join(tmp, "Documents", "Adobe",
                                   "After Effects 2025", "Scripts",
                                   "ScriptUI Panels")
        os.makedirs(app_panels)
        env = {"AMVFX_AE_PANEL_DIRS": app_panels,
               "AMVFX_AE_USER_PANEL_DIRS": user_panels,
               "AMVFX_BLENDER_ADDONS_DIRS": os.path.join(tmp, "none"),
               "AMVFX_CEP_DIR": os.path.join(tmp, "cep"),
               "AMVFX_RESOLVE_SCRIPTS_DIR": os.path.join(tmp, "res")}
        old_env = {k: os.environ.get(k) for k in env}
        os.environ.update(env)
        real_copy2 = host_extensions.shutil.copy2

        def denying_copy2(src, dst, *a, **kw):
            if "Program Files" in dst:
                raise PermissionError(13, "Permission denied")
            return real_copy2(src, dst, *a, **kw)

        host_extensions.shutil.copy2 = denying_copy2
        try:
            report = host_extensions.sync_host_extensions(
                app, log=lambda m: None)
        finally:
            host_extensions.shutil.copy2 = real_copy2
            for k, v in old_env.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
        ae = [r for r in report
              if r["name"].startswith("After Effects panel")]
        assert ae and ae[0]["status"] == "updated", report
        assert "per-user" in ae[0].get("detail", ""), ae
        assert "new panel" in open(os.path.join(
            user_panels, "AMVFX_Panel.jsx")).read()
        assert not any(r["status"] == "error" for r in ae), ae
    print("PASS test_ae_panel_permission_fallback_per_user")


if __name__ == "__main__":
    test_ensure_installs_on_demand()
    test_sequence_generate_never_needs_ffmpeg()
    test_ae_panel_permission_fallback_per_user()
    print("all ffmpeg/AE sync truth tests passed")
