"""Afternoon bundle truth (v0.239.0): long work is a polled job,
never a silent synchronous request.

Regression: the Electron shell kills a silent socket after 120s
(Node http request.setTimeout is socket inactivity, and the engine
sends nothing until a sync route finishes). The installer applied
updates through the synchronous /api/update/apply and the desktop
installed FFmpeg through synchronous /api/ffmpeg/install (pip's own
timeout is 600s), so any download over two minutes reported
failure ("nothing removed" / "engine timed out") while the work
kept running -- and a retry collided with it. Both now run as
polled async jobs with real progress (the Updates tab already did
this for update-apply); the shell timeout is route-aware for the
remaining long synchronous routes.

Run: python tests/test_afternoon_long_job_truth.py
"""
import os
import re
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
MAIN = open(os.path.join(ROOT, "desktop/main.js")).read()
JS = open(os.path.join(ROOT, "desktop/renderer/app.js")).read()
INDEX = open(os.path.join(ROOT, "desktop/renderer/index.html")).read()
INSTALLER = open(os.path.join(
    ROOT, "desktop/renderer/installer.html")).read()

from amvfx import desktop_api, ffmpeg_tools  # noqa: E402


def test_installer_applies_via_polled_job_not_sync_route():
    assert '"/api/update/apply"' not in INSTALLER
    assert 'kind: "update-apply"' in INSTALLER
    assert '"/api/job/start"' in INSTALLER
    assert '"/api/job?id="' in INSTALLER
    # real engine percent/stage, monotonic, poll-failure tolerant
    assert "Math.max(shown" in INSTALLER
    assert "pollFails >= 20" in INSTALLER
    # state flipping between check and job is reported truthfully
    assert "if (r.updated)" in INSTALLER
    assert "r.updated === false" in INSTALLER
    assert "Already up to date" in INSTALLER


def test_desktop_ffmpeg_install_is_a_polled_job():
    assert 'api("POST", "/api/ffmpeg/install"' not in JS
    assert 'runJob("ffmpeg-install"' in JS
    assert 'id="gen-ffmpeg-progress"' in INDEX
    assert '"gen-ffmpeg-progress"' in JS


def test_shell_timeout_is_route_aware():
    m = re.search(r"function apiTimeoutMs.*?\n\}\n", MAIN, re.S)
    assert m, "apiTimeoutMs not found"
    script = m.group(0) + """
const eq = (got, want, label) => {
  if (got !== want) { console.error(label, got, "want", want);
    process.exit(1); } };
eq(apiTimeoutMs("/api/update/apply"), 900000, "apply");
eq(apiTimeoutMs("/api/ffmpeg/install"), 900000, "ffmpeg");
eq(apiTimeoutMs("/api/extensions/sync"), 300000, "sync");
eq(apiTimeoutMs("/api/relight-frame"), 300000, "relight-frame");
eq(apiTimeoutMs("/api/status"), 120000, "status");
eq(apiTimeoutMs("/api/job?id=abc"), 120000, "poll stays snappy");
eq(apiTimeoutMs(""), 120000, "empty");
eq(apiTimeoutMs(null), 120000, "null");
console.log("ok");
"""
    r = subprocess.run(["node", "-e", script],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert "req.setTimeout(apiTimeoutMs(route)" in MAIN


def test_ffmpeg_install_job_kind_and_conflicts():
    assert "ffmpeg-install" in desktop_api.JOB_KINDS
    assert "ffmpeg-install" not in desktop_api.CANCELLABLE_KINDS
    assert "ffmpeg-install" in desktop_api._NON_CANCELLABLE_REASON
    conflict = desktop_api._job_conflict
    assert conflict("ffmpeg-install", "",
                    {"kind": "ffmpeg-install"})
    assert conflict("ffmpeg-install", "", {"kind": "generate"})
    assert conflict("generate", "", {"kind": "ffmpeg-install"})
    assert conflict("ffmpeg-install", "", {"kind": "update-apply"})
    assert conflict("ffmpeg-install", "",
                    {"kind": "workspace-cleanup"})
    # unrelated work is not blocked
    assert conflict("ffmpeg-install", "", {"kind": "relight"}) is None
    assert conflict("ffmpeg-install", "",
                    {"kind": "install-model"}) is None


def _fake_ffmpeg(monkeypatch=None):
    real_ensure = ffmpeg_tools.ensure_ffmpeg
    real_status = ffmpeg_tools.ffmpeg_status
    ffmpeg_tools.ensure_ffmpeg = (
        lambda progress=None, app_dir=None: "/fake/ffmpeg")
    ffmpeg_tools.ffmpeg_status = lambda app_dir=None: {
        "available": True, "path": "/fake/ffmpeg",
        "source": "bundled"}
    return real_ensure, real_status


def test_ffmpeg_install_job_runs_and_reports():
    real = _fake_ffmpeg()
    try:
        code, started = desktop_api.handle(
            "POST", "/api/job/start", {"kind": "ffmpeg-install"})
        assert code == 202, started
        assert started["cancellable"] is False
        deadline = time.time() + 10
        job = None
        while time.time() < deadline:
            _code, job = desktop_api.handle(
                "GET", "/api/job?id=" + started["job_id"])
            if job["status"] in ("done", "error"):
                break
            time.sleep(0.02)
        assert job["status"] == "done", job
        assert job["result"]["installed"] is True
        assert job["result"]["available"] is True
        assert job["percent"] == 100
    finally:
        ffmpeg_tools.ensure_ffmpeg, ffmpeg_tools.ffmpeg_status = real


def test_ffmpeg_sync_route_still_409_when_busy():
    real = _fake_ffmpeg()
    assert desktop_api._FFMPEG_INSTALL_LOCK.acquire(blocking=False)
    try:
        code, payload = desktop_api.handle(
            "POST", "/api/ffmpeg/install", {})
        assert code == 409, payload
        assert "already running" in payload["error"]
    finally:
        desktop_api._FFMPEG_INSTALL_LOCK.release()
        ffmpeg_tools.ensure_ffmpeg, ffmpeg_tools.ffmpeg_status = real


def test_version_pins():
    version = open(os.path.join(ROOT, "VERSION")).read().strip()
    assert version == "0.258.0"
    for rel in ("amvfx/__init__.py", "desktop/package.json",
                "AE/cep-extension/CSXS/manifest.xml",
                "Blender Export/amvfx_blender_export/"
                "blender_manifest.toml",
                "DaVinci/AMVFX_Resolve.py"):
        assert version in open(os.path.join(ROOT, rel)).read(), rel
    blender = open(os.path.join(
        ROOT, "Blender Export/amvfx_blender_export/__init__.py")).read()
    assert '"version": (0, 258, 0)' in blender


if __name__ == "__main__":
    for name, fn in sorted(list(globals().items())):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("all ok")
