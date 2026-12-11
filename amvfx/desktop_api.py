"""Local API sidecar for the AMVFX desktop (Electron) app.

Stdlib-only HTTP server bound to 127.0.0.1. The Electron shell spawns
``python -m amvfx.desktop_api --port 0`` and reads the chosen port from
stdout ("AMVFX_API_PORT=<n>"). The renderer talks JSON to /api/* and
loads job images through /file?path=... (restricted to image files).

Endpoints:
  GET  /api/status            version, settings, presets, extensions
  POST /api/settings          save customization/update preferences
  POST /api/generate          {input, profile, passes} -> job + previews
  POST /api/preset-previews   {job_dir} -> presets on the user's clip
  POST /api/relight           {job_dir, preset|settings} -> relit render
  POST /api/custom-preset     {name, settings} / {name, delete:true}
  POST /api/extension/toggle  {id, enabled}
  GET  /api/update/check      manual update check (+ model changes)
  POST /api/update/apply      apply update, preserving user data
"""
import argparse
import json
import mimetypes
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Async jobs with progress bars: POST /api/job/start {kind, ...} ->
# {job_id}; GET /api/job?id=... -> {status, percent, stage, result}.
JOBS = {}
_JOBS_LOCK = threading.Lock()
_STAGE_PERCENT = [("alpha", 15), ("depth", 35), ("normal", 55),
                  ("base", 70), ("rough", 78), ("specular", 84),
                  ("metal", 88), ("ao", 92), ("exr", 96),
                  ("mp4", 98), ("done", 100)]


def _stage_percent(message, fallback):
    low = str(message).lower()
    for key, pct in _STAGE_PERCENT:
        if key in low:
            return max(fallback, pct)
    return fallback


def start_job(kind, body):
    import uuid
    job_id = uuid.uuid4().hex[:12]
    job = {"id": job_id, "kind": kind, "status": "running",
           "percent": 2, "stage": "Starting…", "result": None,
           "error": None}
    with _JOBS_LOCK:
        JOBS[job_id] = job
        # Bound the registry: a long session must not leak every job
        # (results can hold full manifests). Keep the newest 50.
        finished = [k for k, v in JOBS.items()
                    if v["status"] in ("done", "error")]
        for k in finished[:-50]:
            del JOBS[k]

    def progress(message, fraction=None):
        with _JOBS_LOCK:
            job["stage"] = str(message)
            if fraction is not None:
                job["percent"] = max(job["percent"],
                                     int(round(fraction * 100)))
            else:
                job["percent"] = _stage_percent(message, job["percent"])

    def run():
        try:
            job["result"] = _run_job(kind, body, progress)
            job["status"] = "done"
            job["percent"] = 100
            job["stage"] = "Done"
        except Exception as exc:
            job["status"] = "error"
            job["error"] = str(exc)
            job["stage"] = f"Error: {exc}"

    threading.Thread(target=run, daemon=True).start()
    return job_id


def _run_job(kind, body, progress):
    from . import relight, settings as user_settings, updater
    if kind == "generate":
        from . import models_library
        from .pipeline import run
        progress("Checking models for this profile…", 0.02)
        models_library.ensure_profile_ready(
            body.get("profile", "lite"), progress=progress)
        src = body["input"]
        out = body.get("out") or os.path.join(
            os.path.dirname(os.path.abspath(src)),
            os.path.splitext(os.path.basename(src))[0] + "_amvfx")
        manifest = run(src, out, profile=body.get("profile", "lite"),
                       passes=body.get("passes") or None,
                       max_frames=int(body.get("max_frames") or 0),
                       max_width=int(body.get("max_width") or 0),
                       start_frame=int(body.get("start_frame") or 0),
                       end_frame=int(body.get("end_frame") or 0),
                       image_format=body.get("image_format", "png"),
                       video_container=body.get("video_container", "mp4"),
                       video_codec=body.get("video_codec", "h264"),
                       video_crf=int(body.get("video_crf") or 18),
                       export_fps=float(body.get("export_fps") or 0),
                       progress=progress)
        settings = user_settings.load_settings()
        settings["last_job_dir"] = out
        user_settings.save_settings(settings)
        progress("Rendering preset previews on your clip…", 0.97)
        return {"job_dir": out, "manifest": manifest,
                "preset_previews": relight.preset_previews(
                    out, progress=progress)}
    if kind == "preset-previews":
        return {"preset_previews": relight.preset_previews(
            body["job_dir"], progress=progress)}
    if kind == "relight":
        settings = None
        if body.get("settings"):
            settings = relight.RelightSettings.from_dict(body["settings"])
        record = relight.relight_job(body["job_dir"], settings=settings,
                                     preset=body.get("preset"),
                                     progress=progress)
        if body.get("save_custom_preset"):
            user_settings.save_custom_preset(
                body["save_custom_preset"], record["settings"])
        return record
    if kind == "update-apply":
        progress("Checking for updates…", 0.1)
        info = updater.check_for_update(APP_DIR)
        if info.get("error"):
            raise RuntimeError(info["error"])
        if not info["update_available"]:
            return {"updated": False, **info}
        progress(f"Downloading v{info['latest']}…", 0.4)
        new = updater.apply_update(
            APP_DIR, log=lambda m: progress(m, 0.8))
        return {"updated": True, "version": new,
                "model_changes": info.get("model_changes", [])}
    if kind == "install-model":
        from . import models_library
        return models_library.install_model(body["model"],
                                            progress=progress)
    if kind == "install-profile":
        from . import models_library
        return models_library.ensure_profile_ready(body["profile"],
                                                   progress=progress)
    raise ValueError(f"unknown job kind {kind!r}")


def status_payload():
    from . import __version__, models_library, relight
    from . import settings as user_settings
    return {
        "version": __version__,
        "app_dir": APP_DIR,
        "settings": user_settings.load_settings(),
        "presets": [{"id": n, "label": relight.preset_label(n)}
                    for n in relight.preset_names()],
        "custom_presets": list(user_settings.load_custom_presets()),
        "extensions": user_settings.list_extensions(APP_DIR),
        "models": models_library.library(),
        "gpu_deps_missing": models_library.gpu_deps_missing(),
    }


_PASS_NAME_OK = __import__("re").compile(r"^[A-Za-z0-9_-]+$")


def job_frames(job_dir, pass_name="source"):
    import glob
    if not _PASS_NAME_OK.match(str(pass_name)):
        raise ValueError(f"bad pass name {pass_name!r}")
    frames = sorted(glob.glob(os.path.join(
        job_dir, pass_name, "frame_*.png")))
    fps = 24.0
    try:
        with open(os.path.join(job_dir, "manifest.json")) as f:
            fps = float(json.load(f).get("fps") or 24.0)
    except Exception:
        pass
    return {"job_dir": job_dir, "pass": pass_name, "fps": fps,
            "frames": frames, "count": len(frames)}


def relight_frame_preview(body):
    """Relight ONE frame fast for the live player overlay."""
    from . import io_utils, relight
    job_dir = body["job_dir"]
    index = int(body.get("frame") or 0)
    settings = None
    if body.get("settings"):
        settings = relight.RelightSettings.from_dict(body["settings"])
    elif body.get("preset"):
        settings = relight.preset_settings(body["preset"])
    settings = settings or relight.RelightSettings()
    source = relight._read_pass_frames(job_dir, "source")
    if not source:
        raise RuntimeError("no source frames - generate passes first")
    index = max(0, min(index, len(source) - 1))
    passes = {}
    for name in relight.PASS_NAMES:
        if name == "source":
            continue
        frames = relight._read_pass_frames(job_dir, name)
        if frames:
            arr = frames[min(index, len(frames) - 1)]
            if arr.shape[:2] != source[index].shape[:2]:
                import cv2
                arr = cv2.resize(arr, (source[index].shape[1],
                                       source[index].shape[0]))
            passes[name] = arr
    img, comp = relight.relight_frame(source[index], passes, settings,
                                      return_components=True)
    out = os.path.join(job_dir, "relit_preview.png")
    io_utils.save_png(out, img)
    return {"frame": index, "path": out,
            "used_passes": comp["used_passes"],
            "derived": comp["derived"]}


def handle(method, path, body=None):
    """Pure request handler (testable without a socket)."""
    from . import relight, settings as user_settings, updater
    body = body or {}
    if "?" in path:
        path, query = path.split("?", 1)
        body = {**dict(parse_qs(query)), **body}
        body = {k: (v[0] if isinstance(v, list) else v)
                for k, v in body.items()}
    if method == "POST" and path == "/api/job/start":
        return 202, {"job_id": start_job(body["kind"], body)}
    if method == "GET" and path == "/api/job":
        with _JOBS_LOCK:
            job = JOBS.get(body.get("id", ""))
            if not job:
                return 404, {"error": "unknown job"}
            return 200, dict(job)
    if method == "GET" and path == "/api/status":
        return 200, status_payload()
    if method == "POST" and path == "/api/settings":
        return 200, {"settings": user_settings.save_settings(body)}
    if method == "POST" and path == "/api/custom-preset":
        if body.get("delete"):
            presets = user_settings.delete_custom_preset(body["name"])
        else:
            presets = user_settings.save_custom_preset(
                body["name"], body.get("settings") or {})
        return 200, {"custom_presets": list(presets)}
    if method == "POST" and path == "/api/extension/toggle":
        user_settings.set_extension_enabled(body["id"],
                                            body.get("enabled", True))
        return 200, {"extensions": user_settings.list_extensions(APP_DIR)}
    if method == "POST" and path == "/api/generate":
        from .pipeline import run
        src = body["input"]
        out = body.get("out") or os.path.join(
            os.path.dirname(os.path.abspath(src)),
            os.path.splitext(os.path.basename(src))[0] + "_amvfx")
        manifest = run(src, out, profile=body.get("profile", "lite"),
                       passes=body.get("passes") or None,
                       max_frames=48, max_width=1024)
        settings = user_settings.load_settings()
        settings["last_job_dir"] = out
        user_settings.save_settings(settings)
        return 200, {"job_dir": out, "manifest": manifest,
                     "preset_previews": relight.preset_previews(out)}
    if method == "POST" and path == "/api/preset-previews":
        return 200, {"preset_previews":
                     relight.preset_previews(body["job_dir"])}
    if method == "POST" and path == "/api/relight":
        settings = None
        if body.get("settings"):
            settings = relight.RelightSettings.from_dict(body["settings"])
        record = relight.relight_job(body["job_dir"], settings=settings,
                                     preset=body.get("preset"))
        if body.get("save_custom_preset"):
            user_settings.save_custom_preset(
                body["save_custom_preset"], record["settings"])
        return 200, record
    if method == "GET" and path == "/api/models":
        from . import models_library
        return 200, {"models": models_library.library(),
                     "gpu_deps_missing":
                         models_library.gpu_deps_missing()}
    if method == "GET" and path == "/api/models/discover":
        from . import models_library
        return 200, {"results": models_library.discover(
            body.get("q", "depth"), int(body.get("limit") or 20))}
    if method == "POST" and path == "/api/relight-frame":
        return 200, relight_frame_preview(body)
    if method == "GET" and path == "/api/job-frames":
        return 200, job_frames(body.get("job_dir", ""),
                               body.get("pass", "source"))
    if method == "GET" and path == "/api/changelog":
        from . import changelog
        return 200, changelog.load_changelog(APP_DIR)
    if method == "GET" and path == "/api/update/check":
        return 200, updater.check_for_update(APP_DIR)
    if method == "POST" and path == "/api/update/apply":
        info = updater.check_for_update(APP_DIR)
        if info.get("error"):
            return 502, info
        if not info["update_available"]:
            return 200, {"updated": False, **info}
        new = updater.apply_update(APP_DIR, log=lambda m: None)
        return 200, {"updated": True, "version": new,
                     "model_changes": info.get("model_changes", [])}
    return 404, {"error": f"no route {method} {path}"}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send_json(self, code, payload):
        data = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        parsed = urlparse(self.path)
        try:
            if parsed.path == "/file":
                return self._serve_file(parse_qs(parsed.query))
            code, payload = handle("GET", self.path)
        except Exception as exc:  # never drop the connection silently
            code, payload = 500, {"error": str(exc)}
        self._send_json(code, payload)

    def do_POST(self):
        parsed = urlparse(self.path)
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return self._send_json(400, {"error": "bad Content-Length"})
        if length < 0 or length > 4 * 1024 * 1024:
            return self._send_json(413, {"error": "request too large"})
        raw = self.rfile.read(length) if length else b"{}"
        try:
            body = json.loads(raw or b"{}")
        except Exception:
            return self._send_json(400, {"error": "bad JSON"})
        try:
            code, payload = handle("POST", parsed.path, body)
        except Exception as exc:
            code, payload = 500, {"error": str(exc)}
        self._send_json(code, payload)

    def _serve_file(self, query):
        """Serve media with HTTP Range support.

        Chromium/Electron <video> REQUIRES range responses to play and
        seek local clips; without them the preview player shows a
        black stage (John's bug, 2026-12-10). Also accepts the video
        containers the player advertises (mov/mkv/m4v/avi).
        """
        path = (query.get("path") or [""])[0]
        ext = os.path.splitext(path)[1].lower()
        if ext not in (".png", ".jpg", ".jpeg", ".gif", ".webp",
                       ".mp4", ".webm", ".mov", ".mkv", ".m4v",
                       ".avi", ".tif", ".tiff") or not os.path.isfile(path):
            return self._send_json(404, {"error": "not found"})
        size = os.path.getsize(path)
        mime = {".mp4": "video/mp4", ".m4v": "video/mp4",
                ".mov": "video/quicktime", ".mkv": "video/x-matroska",
                ".webm": "video/webm", ".avi": "video/x-msvideo",
                }.get(ext) or mimetypes.guess_type(path)[0] \
            or "application/octet-stream"
        start, end, status = 0, size - 1, 200
        range_header = self.headers.get("Range") or ""
        if range_header.startswith("bytes="):
            try:
                first, _, last = range_header[6:].partition("-")
                if first:
                    start = int(first)
                    end = int(last) if last else size - 1
                elif last:  # suffix range
                    if int(last) <= 0:
                        raise ValueError
                    start = max(0, size - int(last))
                else:
                    raise ValueError
                end = min(end, size - 1)
                if start < 0 or start > end or start >= size:
                    raise ValueError
                status = 206
            except ValueError:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.end_headers()
                return
        length = end - start + 1
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(length))
        if status == 206:
            self.send_header("Content-Range",
                             f"bytes {start}-{end}/{size}")
        self.end_headers()
        with open(path, "rb") as f:
            f.seek(start)
            remaining = length
            while remaining > 0:
                chunk = f.read(min(1024 * 256, remaining))
                if not chunk:
                    break
                self.wfile.write(chunk)
                remaining -= len(chunk)

def main(argv=None):
    ap = argparse.ArgumentParser(prog="amvfx-desktop-api")
    ap.add_argument("--port", type=int, default=0)
    args = ap.parse_args(argv)
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print(f"AMVFX_API_PORT={server.server_address[1]}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
