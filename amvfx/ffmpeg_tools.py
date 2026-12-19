"""FFmpeg resolution + on-demand install.

FFmpeg is only needed to *encode video* (per-pass movies, relit
movie). Image-sequence / EXR / still generation must never block on
it (John, 2026-12-13: "ffmpeg not installed — even though it
shouldn't matter, I should still be able to generate passes; but
make it so it installs ffmpeg anyways").

Resolution order: $AMVFX_FFMPEG -> PATH -> the static binary bundled
by the imageio-ffmpeg wheel (in requirements, so a normal install
already has it) -> an app-local tools/ folder. When video output is
chosen and none is found, ensure_ffmpeg() pip-installs
imageio-ffmpeg into the running interpreter's environment (the app
venv) with progress, then re-resolves.

Licence honesty: the imageio-ffmpeg Python wrapper is BSD-2-Clause;
the static FFmpeg binary it bundles is a separate work under
LGPL/GPL depending on build configuration (the Windows build enables
GPL components such as libx264). AMVFX invokes it as a subprocess
only. See MODELS.md.
"""
import os
import shutil
import subprocess
import sys

_ENCODER_CACHE = {}


def _usable_exe(path):
    """Existing AND executable: the exec bit is routinely lost
    unzipping on Linux/macOS, and a non-executable candidate used
    to be accepted here then crash encode with a raw
    PermissionError. On Windows os.access X_OK is existence-only,
    which is the best available check there."""
    return bool(path) and os.path.isfile(path) \
        and os.access(path, os.X_OK)


def _imageio_ffmpeg_exe():
    try:
        import imageio_ffmpeg
        exe = imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None
    return exe if _usable_exe(exe) else None


def find_ffmpeg(app_dir=None):
    """Path to a usable ffmpeg, or None. Never installs anything."""
    override = os.environ.get("AMVFX_FFMPEG")
    if _usable_exe(override):
        return override
    found = shutil.which("ffmpeg")
    if found:
        return found
    bundled = _imageio_ffmpeg_exe()
    if bundled:
        return bundled
    if app_dir:
        for name in ("ffmpeg.exe", "ffmpeg"):
            cand = os.path.join(app_dir, "tools", name)
            if _usable_exe(cand):
                return cand
    return None


def ffmpeg_source(path):
    if not path:
        return None
    if os.environ.get("AMVFX_FFMPEG") == path:
        return "AMVFX_FFMPEG override"
    if shutil.which("ffmpeg") == path:
        return "system PATH"
    if "imageio_ffmpeg" in path.replace("\\", "/"):
        return "bundled (imageio-ffmpeg)"
    return "app tools folder"


def ffmpeg_status(app_dir=None):
    path = find_ffmpeg(app_dir)
    return {"available": bool(path), "path": path,
            "source": ffmpeg_source(path),
            "needed_for": "video output only — image sequence, EXR "
                          "and still generation work without it"}


def encoder_available(encoder, app_dir=None):
    """True/False/None(unknown): does the resolved ffmpeg carry the
    named encoder (libx264, libx265, prores_ks, libvpx-vp9)?"""
    exe = find_ffmpeg(app_dir)
    if not exe:
        return False
    key = (exe, encoder)
    if key in _ENCODER_CACHE:
        return _ENCODER_CACHE[key]
    try:
        r = subprocess.run([exe, "-hide_banner", "-encoders"],
                           capture_output=True, text=True, timeout=30)
        ok = encoder in (r.stdout or "")
    except Exception:
        ok = None
    _ENCODER_CACHE[key] = ok
    return ok


def ensure_ffmpeg(progress=None, app_dir=None, pip_install=None):
    """Return an ffmpeg path, installing imageio-ffmpeg on demand.

    pip_install is injectable for tests. Raises RuntimeError with
    the fix named when installation fails — callers encoding video
    surface it; sequence generation never calls this.
    """
    path = find_ffmpeg(app_dir)
    if path:
        return path
    def say(msg):
        if progress:
            try:
                progress(msg)
            except TypeError:
                progress(msg, None)
    say("FFmpeg not found — installing the bundled FFmpeg "
        "(imageio-ffmpeg) into the AMVFX environment…")
    if pip_install is None:
        def pip_install():
            r = subprocess.run(
                [sys.executable, "-m", "pip", "install",
                 "imageio-ffmpeg"],
                capture_output=True, text=True, timeout=600)
            if r.returncode != 0:
                tail = [ln.strip() for ln in
                        (r.stderr or r.stdout or "").splitlines()
                        if ln.strip()]
                raise RuntimeError(tail[-1] if tail else
                                   f"pip exited {r.returncode}")
    try:
        pip_install()
    except Exception as exc:
        raise RuntimeError(
            f"could not install FFmpeg automatically ({exc}). "
            "Video output needs it; image-sequence output does not. "
            "Fix: run the AMVFX installer repair, or install FFmpeg "
            "and put it on PATH, or choose Image sequence output.")
    _ENCODER_CACHE.clear()
    path = find_ffmpeg(app_dir)
    if not path:
        raise RuntimeError(
            "FFmpeg install finished but no ffmpeg binary was found. "
            "Choose Image sequence output (no FFmpeg needed) or "
            "install FFmpeg on PATH.")
    say(f"FFmpeg ready: {path}")
    return path
