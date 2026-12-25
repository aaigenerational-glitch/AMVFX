"""Preview playback proxies (v0.315.0).

The centre preview used to show one engine-extracted still and
"play" by swapping stills on a timer: no audio, no smooth motion,
and a clip whose codec Chromium cannot decode (ProRes/HEVC .mov)
never played at all. This module builds an honest playback proxy:
a cached H.264 MP4 (AAC audio when the source has an audio track)
at preview width, keyed by source path+mtime+size+width. The
proxy is labelled a proxy everywhere it surfaces -- Generate,
relight and export always read the original clip / job frames,
never the proxy.

Truth rules:
* A partial/interrupted build is never served: ffmpeg writes a
  temp file in the cache dir and only a verified-complete encode
  is atomically renamed into place (with its metadata sidecar).
* ``has_audio`` is only claimed when the source was probed with an
  audio track AND the encode mapped it; a silent source says so.
* No ffmpeg -> a named error, and the renderer falls back to
  frame-stepping the extracted stills (named, not silent).
"""
import hashlib
import json
import os
import subprocess
import threading

PROXY_MAX_WIDTHS = (640, 960, 1280, 1920)
_BUILD_LOCK = threading.Lock()


def proxy_dir():
    from . import settings as user_settings
    path = os.path.join(user_settings.user_dir(), "previews",
                        "proxies")
    os.makedirs(path, exist_ok=True)
    return path


def _validate_width(max_width):
    if isinstance(max_width, bool) or not isinstance(
            max_width, (int, float)) or int(max_width) != max_width:
        raise ValueError(
            f"bad proxy max_width {max_width!r} - use one of "
            f"{PROXY_MAX_WIDTHS}")
    max_width = int(max_width)
    if max_width not in PROXY_MAX_WIDTHS:
        raise ValueError(
            f"proxy max_width {max_width} is not one of "
            f"{PROXY_MAX_WIDTHS}")
    return max_width


def _digest(parts):
    return hashlib.sha256(
        "|".join(str(p) for p in parts).encode()).hexdigest()[:24]


def _source_signature(path):
    stat = os.stat(path)
    return (os.path.abspath(path), stat.st_mtime_ns, stat.st_size)


def _job_source(job_dir):
    """(kind, frames_or_movie, fps, audio_path, audio_note).

    A job proxy plays the job's own source pass: the sequence when
    present (frame-exact with the studios), else the source movie.
    Audio only ever comes from the job's source movie (the file
    that carries the original track); a sequence job without one
    is honestly silent.
    """
    from . import audio as audio_mod
    from .desktop_api import job_frames
    info = job_frames(job_dir, "source")
    audio_path, audio_note = audio_mod.job_audio_source(job_dir)
    if info["frames"]:
        return ("sequence", info["frames"], info["fps"],
                audio_path, audio_note)
    if info["video"]:
        return ("movie", info["video"], info["fps"],
                audio_path, audio_note)
    raise ValueError(
        info.get("warning")
        or "job has no source frames or movie to play")


def _plan(path=None, job_dir=None, max_width=1280):
    """Resolve + validate a proxy request without building it."""
    max_width = _validate_width(max_width)
    if bool(path) == bool(job_dir):
        raise ValueError(
            "playback proxy needs exactly one of path (a clip) or "
            "job_dir (a generated job)")
    if path:
        if not isinstance(path, str) or not os.path.isfile(path):
            raise ValueError(f"clip not found: {path!r}")
        ext = os.path.splitext(path)[1].lower()
        if ext in (".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp",
                   ".avif", ".tif", ".tiff"):
            raise ValueError(
                "a still image has one frame - there is nothing "
                "to play back")
        from . import io_utils
        fidelity = io_utils.probe_video_fidelity(path)
        has_audio = bool(fidelity.get("has_audio"))
        audio_note = (
            "original audio track carried into the proxy (AAC)"
            if has_audio else
            "no audio track probed in this clip - playback is "
            "silent" if fidelity.get("probed") else
            "audio could not be probed (no ffprobe) - the proxy "
            "encode maps audio if present and the result names "
            "whether it landed")
        digest = _digest(["clip", *_source_signature(path),
                          max_width])
        return {"kind": "clip", "path": path, "job_dir": None,
                "max_width": max_width, "digest": digest,
                "has_audio": has_audio,
                "audio_probed": bool(fidelity.get("probed")),
                "audio_note": audio_note, "fps": None,
                "frames": None}
    if not isinstance(job_dir, str) or not os.path.isdir(job_dir):
        raise ValueError(f"job folder not found: {job_dir!r}")
    kind, source, fps, audio_path, audio_note = _job_source(job_dir)
    if kind == "sequence":
        sig = [_source_signature(source[0]),
               _source_signature(source[-1]), len(source)]
        frames = len(source)
    else:
        sig = [_source_signature(source)]
        frames = None
    if audio_path:
        sig.append(_source_signature(audio_path))
    digest = _digest(["job", os.path.abspath(job_dir), kind, *sig,
                      fps, max_width])
    return {"kind": "job", "path": None, "job_dir": job_dir,
            "source_kind": kind, "source": source,
            "audio_path": audio_path, "max_width": max_width,
            "digest": digest, "has_audio": bool(audio_path),
            "audio_probed": True, "audio_note": audio_note,
            "fps": fps, "frames": frames}


def _paths(plan):
    base = os.path.join(proxy_dir(), f"proxy_{plan['digest']}")
    return base + ".mp4", base + ".json"


def _cached(plan):
    mp4, meta_path = _paths(plan)
    if not (os.path.isfile(mp4) and os.path.getsize(mp4) > 0
            and os.path.isfile(meta_path)):
        return None
    try:
        with open(meta_path, encoding="utf-8") as fh:
            meta = json.load(fh)
    except (OSError, ValueError):
        return None
    if not isinstance(meta, dict) or meta.get("digest") != \
            plan["digest"]:
        return None
    return {**meta, "proxy_path": mp4, "cached": True,
            "needs_build": False}


def proxy_status(path=None, job_dir=None, max_width=1280):
    """Cached proxy info, or {needs_build: True} -- never builds.

    The renderer asks this first so opening a clip never blocks on
    an encode; a miss starts the cancellable playback-proxy job.
    """
    plan = _plan(path, job_dir, max_width)
    hit = _cached(plan)
    if hit:
        return hit
    return {"needs_build": True, "cached": False,
            "kind": plan["kind"], "max_width": plan["max_width"],
            "has_audio": plan["has_audio"],
            "audio_note": plan["audio_note"],
            "label": _label(plan, cached=False)}


def _label(plan, cached, width=None, has_audio=None):
    w = width or plan["max_width"]
    audio = plan["has_audio"] if has_audio is None else has_audio
    return (f"Playback proxy {w}px H.264"
            + (" + AAC audio" if audio else ", silent")
            + (" (cached)" if cached else "")
            + " - preview only; Generate/export use the original")


def _ffmpeg_cmd(exe, plan, tmp_path):
    scale = (f"scale='min({plan['max_width']},iw)':-2"
             ":flags=lanczos,format=yuv420p")
    cmd = [exe, "-v", "error", "-nostdin", "-y"]
    audio_input = None
    if plan["kind"] == "clip":
        cmd += ["-i", plan["path"]]
        video_map, audio_map = "0:v:0", "0:a:0?"
    elif plan["source_kind"] == "sequence":
        frames = plan["source"]
        first = frames[0]
        folder, name = os.path.split(first)
        stem, ext = os.path.splitext(name)
        # frame_0007.png -> frame_%04d.png (the sequence contract).
        digits = len(stem) - len(stem.rstrip("0123456789"))
        if digits == 0:
            raise ValueError(
                f"job source frame {name!r} carries no frame "
                "number - cannot build a playback proxy from it")
        pattern = os.path.join(
            folder, stem[:-digits] + f"%0{digits}d" + ext)
        start = int(stem[-digits:])
        cmd += ["-framerate", str(plan["fps"] or 24),
                "-start_number", str(start), "-i", pattern]
        video_map = "0:v:0"
        if plan["audio_path"]:
            cmd += ["-i", plan["audio_path"]]
            audio_input = 1
            audio_map = "1:a:0?"
        else:
            audio_map = None
    else:  # job source movie
        cmd += ["-i", plan["source"]]
        video_map, audio_map = "0:v:0", "0:a:0?"
    cmd += ["-map", video_map]
    if audio_map:
        cmd += ["-map", audio_map]
    cmd += ["-vf", scale, "-c:v", "libx264", "-preset", "veryfast",
            "-crf", "20", "-g", "6", "-movflags", "+faststart"]
    if audio_map:
        cmd += ["-c:a", "aac", "-b:a", "160k", "-shortest"]
    else:
        cmd += ["-an"]
    cmd += ["-progress", "pipe:1", "-nostats", tmp_path]
    return cmd


def _duration_seconds(plan):
    if plan["kind"] == "job" and plan["frames"] and plan["fps"]:
        return plan["frames"] / float(plan["fps"])
    try:
        import cv2
        src = plan["path"] or plan["source"]
        if isinstance(src, list):
            return None
        cap = cv2.VideoCapture(src)
        try:
            count = cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0
            fps = cap.get(cv2.CAP_PROP_FPS) or 0
        finally:
            cap.release()
        if count > 0 and fps > 0:
            return count / fps
    except Exception:
        pass
    return None


def build_proxy(path=None, job_dir=None, max_width=1280,
                progress=None, cancel_event=None):
    """Build (or return the cached) playback proxy. Cancellable:
    a cancel kills ffmpeg and deletes the partial temp file, so a
    half-encoded proxy is never served as if it were whole."""
    plan = _plan(path, job_dir, max_width)
    hit = _cached(plan)
    if hit:
        if progress:
            progress("Playback proxy already cached", 1.0)
        return hit
    from . import ffmpeg_tools
    exe = ffmpeg_tools.find_ffmpeg()
    if not exe:
        raise RuntimeError(
            "ffmpeg is not available, so no playback proxy can be "
            "built - preview falls back to frame-stepping the "
            "extracted stills (silent). Install ffmpeg from "
            "System > FFmpeg to enable smooth playback with audio.")
    if not ffmpeg_tools.encoder_available("libx264"):
        raise RuntimeError(
            "this ffmpeg has no libx264 encoder, so no H.264 "
            "playback proxy can be built - preview falls back to "
            "frame-stepping the extracted stills (silent).")
    mp4, meta_path = _paths(plan)
    tmp_path = mp4 + f".tmp{os.getpid()}.mp4"
    duration = _duration_seconds(plan)
    with _BUILD_LOCK:
        hit = _cached(plan)  # another job may have built it
        if hit:
            return hit
        if progress:
            progress(f"Building {_label(plan, cached=False)}…", 0.05)
        cmd = _ffmpeg_cmd(exe, plan, tmp_path)
        proc = subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True)
        try:
            while True:
                if cancel_event is not None and \
                        cancel_event.is_set():
                    proc.terminate()
                    try:
                        proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait()
                    from .pipeline import CancelledError
                    raise CancelledError(
                        "playback proxy build cancelled - the "
                        "partial encode was deleted; preview keeps "
                        "frame-stepping stills")
                line = proc.stdout.readline()
                if not line:
                    break
                if progress and duration and \
                        line.startswith("out_time_ms="):
                    try:
                        done = int(line.split("=", 1)[1]) / 1e6
                    except ValueError:
                        continue
                    progress(
                        "Building playback proxy…",
                        min(0.95, 0.05 + 0.9 * done / duration))
            stderr = proc.stderr.read() if proc.stderr else ""
            proc.wait()
        except BaseException:
            try:
                os.remove(tmp_path)
            except OSError:
                pass
            raise
        if proc.returncode != 0 or not os.path.isfile(tmp_path) \
                or os.path.getsize(tmp_path) == 0:
            try:
                os.remove(tmp_path)
            except OSError:
                pass
            tail = [ln.strip() for ln in (stderr or "").splitlines()
                    if ln.strip()]
            raise RuntimeError(
                "playback proxy encode failed"
                + (f": {tail[-1]}" if tail else
                   f" (ffmpeg exit {proc.returncode})")
                + " - preview falls back to frame-stepping stills")
        # Verify what actually landed (audio truth, dimensions)
        # before the atomic publish.
        from . import io_utils
        fidelity = io_utils.probe_video_fidelity(tmp_path)
        has_audio = bool(fidelity.get("has_audio")) \
            if fidelity.get("probed") else plan["has_audio"]
        width = height = None
        try:
            import cv2
            cap = cv2.VideoCapture(tmp_path)
            try:
                width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0) \
                    or None
                height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)
                             or 0) or None
            finally:
                cap.release()
        except Exception:
            pass
        meta = {"digest": plan["digest"], "kind": plan["kind"],
                "max_width": plan["max_width"], "width": width,
                "height": height, "has_audio": has_audio,
                "audio_note": plan["audio_note"] if has_audio
                else ("proxy is silent - " + plan["audio_note"]),
                "fps": plan["fps"], "frames": plan["frames"],
                "size_bytes": os.path.getsize(tmp_path),
                "label": _label(plan, cached=True, width=width,
                                has_audio=has_audio)}
        os.replace(tmp_path, mp4)
        tmp_meta = meta_path + f".tmp{os.getpid()}"
        with open(tmp_meta, "w", encoding="utf-8") as fh:
            json.dump(meta, fh)
        os.replace(tmp_meta, meta_path)
        if progress:
            progress(meta["label"], 1.0)
        return {**meta, "proxy_path": mp4, "cached": False,
                "needs_build": False}
