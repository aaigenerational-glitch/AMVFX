"""Local API sidecar for the AMVFX desktop (Electron) app.

Stdlib-only HTTP server bound to 127.0.0.1. The Electron shell spawns
``python -m amvfx.desktop_api --port 0`` and reads the chosen port from
stdout ("AMVFX_API_PORT=<n>"). The renderer talks JSON to /api/* and
loads job images through /file?path=... (restricted to image files).

Endpoints:
  GET  /api/status            version, settings, presets, extensions,
                              pass catalogue (``passes``)
  POST /api/clip-frame        {path, frame?, max_width?} -> extracted
                              still frame for any clip/image (G1)
  POST /api/playback/proxy    {path|job_dir, max_width?} -> cached
                              playback proxy info or needs_build
                              (build = job kind "playback-proxy")
  GET  /api/job-info          ?job_dir= -> one-call job summary (G2)
  POST /api/timeline/frame    {timeline, frame, preview_width?} ->
                              composite frame at the playhead (G4)
  GET  /api/history           recent generate jobs (+ on-disk truth)
  POST /api/history/clear     clear recent generate jobs
  POST /api/settings          save customization/update preferences
  POST /api/generate          {input, profile, passes} -> job + previews
  POST /api/preset-previews   {job_dir} -> presets on the user's clip
  POST /api/relight           {job_dir, preset|settings} -> relit render
  POST /api/custom-preset     {name, settings} / {name, delete:true}
  POST /api/extension/toggle  {id, enabled}
  GET  /api/update/check      manual update check (+ model changes)
  POST /api/update/apply      apply update, preserving user data
  GET  /api/system-check      readiness rows (+ workspace report)
  GET  /api/workspace-report  read-only cache/orphan/history report
  POST /api/workspace-cleanup dry-run by default; {confirm:true}
                              deletes only stale incomplete
                              downloads + old staging orphans
  POST /api/benchmark         fixed-clip lite benchmark (no downloads)
  GET  /api/timelines         saved timeline library (+ corrupt named)
  POST /api/timelines/save    {timeline, name?} -> metadata
  GET  /api/timelines/<id>    one saved timeline (or ?id=)
  POST /api/timelines/delete  {id}
  POST /api/timeline/build    {job_dir, settings?|preset?} -> timeline
  POST /api/timeline/validate {timeline} -> {ok, errors, warnings}
  POST /api/timeline/media/probe {paths} -> media-bin entries
  POST /api/timeline/render   {timeline, job_dir?, out_dir?}
  POST /api/timeline/export-pieces {timeline, groups?, output_mode?}
                              -> async job {job_id, kind}
                              (PNG sequence beside the job folder)
  GET  /api/hosts             installed/running After Effects
                              + chosen transfer target (WIP)
  POST /api/transfer/ae       {timeline|job_dir} -> send to AE
                              (WIP; sent only on result-file
                              confirmation, else honest fallback
                              with mailbox + generated .jsx)
  POST /api/layouts           {job_dir, out_dir?} -> Fusion/Nuke
                              merge-chain layouts (WIP)
  POST /api/effects/render    {job_dir, stack, output_mode?}
                              -> colour stack over every frame
                              (sequence <job>/color/ or video
                              <job>/color.<container>); async
                              twin: job kind "color-render"
  GET  /api/gallery/stills    saved gallery stills (bundle 15)
  POST /api/gallery/stills    {action: grab|delete, source:
                              cc|relight, job_dir, frame, stack|
                              settings, name?} -- grab renders a
                              fresh frame and copies it into the
                              stills library (~/.amvfx/stills/)
  POST /api/gallery/shot-match {still_id, job_dir, frame, stack,
                              strength 0..1} -- WB/exposure/
                              saturation ESTIMATE toward the
                              still, as editable CC layer params
  GET  /api/render-queue      queued/running renders + history
  POST /api/render-queue/add  {kind: relight|color-render|
                              timeline-render, label?, payload}
                              -> sequential queue (bundle 19)
  POST /api/render-queue/cancel {id} / move {id, delta} /
       pause {paused} / clear-history
  POST /api/project/validate  {project} or {text} -> cleaned
                              .amvfxproj workspace + warnings
                              (bundle 19; save and open share it)
  POST /api/gallery/reference {path | data_url, name?} ->
                              import a dropped reference image
                              into the stills library (bundle 19)
  POST /api/audio/waveform    {path | job_dir, buckets?} ->
                              measured audio peaks for the
                              player/timeline waveform lanes
                              (bundle 18; named note when the
                              file/job has no audio to measure)
  POST /api/transfer/file     {host, job_dir, timeline?} ->
                              Blender/Resolve/Fusion/Nuke file
                              hand-off (WIP; writes timeline
                              JSON + layouts + instructions,
                              sent always False)
"""
import argparse
import hashlib
import hmac
import json
import mimetypes
import os
import re
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# ---- request guard ------------------------------------------------------
# Binding 127.0.0.1 is not authentication: any local process, and any
# website that finds/guesses the ephemeral port (simple cross-origin
# POSTs need no preflight, DNS rebinding defeats the bind), could call
# generate / update-apply / model-remove or read media through /file.
# The Electron shell therefore mints a per-launch token, passes it via
# AMVFX_API_TOKEN, and sends it as X-AMVFX-Token on every IPC-proxied
# request; /file media elements cannot set headers, so they carry it as
# a query parameter instead. Host/Origin checks run even without a
# token (manual runs) to stop rebinding/CSRF from real websites, while
# the trusted file:// renderer (Origin "null"/file://) and the shell's
# header-less IPC requests still pass.
_LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}


def _api_token():
    return (os.environ.get("AMVFX_API_TOKEN") or "").strip()


def _header(headers, name):
    # email.message.Message.get is case-insensitive; a plain dict is
    # not, so fall through to a scan when the direct get misses.
    value = headers.get(name)
    if value is None:
        for key, val in dict(headers).items():
            if str(key).lower() == name.lower():
                value = val
                break
    return str(value).strip() if value is not None else ""


def _host_name(value):
    host = value.strip().lower()
    if host.startswith("["):
        return host[1:].split("]", 1)[0]
    return host.rsplit(":", 1)[0] if ":" in host else host


def request_rejection(headers, query=None, allow_query_token=False):
    """None if the request may proceed, else a plain-language reason.

    Pure and header-only so the guard is unit-testable without a socket;
    Handler applies it to every GET/HEAD/POST before routing."""
    host = _header(headers, "Host")
    if host and _host_name(host) not in _LOCAL_HOSTS:
        return ("request Host is not local -- the AMVFX engine only "
                "answers its own desktop app")
    origin = _header(headers, "Origin")
    if origin and origin != "null":
        parsed = urlparse(origin)
        local = parsed.hostname in _LOCAL_HOSTS
        if parsed.scheme not in ("file",) and not (
                parsed.scheme in ("http", "https") and local):
            return ("cross-origin request refused -- websites cannot "
                    "drive the AMVFX engine; use the desktop app")
    token = _api_token()
    if token:
        supplied = _header(headers, "X-AMVFX-Token")
        if not supplied and query and allow_query_token:
            supplied = str((query.get("token") or [""])[0] or "")
        if not hmac.compare_digest(supplied, token):
            return ("missing or wrong AMVFX session token -- restart "
                    "the desktop app so shell and engine share a fresh "
                    "token")
    return None

# Async jobs with progress bars: POST /api/job/start {kind, ...} ->
# {job_id}; GET /api/job?id=... -> {status, percent, stage, result}.
JOBS = {}
_JOBS_LOCK = threading.Lock()
# Cancel events live outside the job dict: GET /api/job returns the dict
# as JSON and an Event is not serializable.
_JOB_CANCEL = {}
_FFMPEG_INSTALL_LOCK = threading.Lock()
# Only kinds that actually check the cancel event may offer Cancel.
# Before v0.165.0 every job showed a Cancel button, but
# preset-previews / install-model / install-profile / update-apply /
# remove-model / prune-model-incomplete never looked at the event:
# the UI said "Cancelling..." while the job ran to completion.
# Preset previews and model installs now checkpoint for real;
# update-apply (half-applied update) and the short destructive
# remove/prune stay deliberately non-cancellable and say so.
CANCELLABLE_KINDS = frozenset({
    "generate", "relight", "preset-previews", "color-render",
    "timeline-render", "export-pieces", "install-model",
    "install-profile", "playback-proxy", "verify-model",
    "install-cuda-torch"})
_NON_CANCELLABLE_REASON = {
    "update-apply": "an update that has started applying must "
                    "finish, so the app is never left half-updated",
    "remove-model": "removing a model from the cache is short and "
                    "must finish so the cache is never half-deleted",
    "prune-model-incomplete": "cleaning up a partial download is "
                              "short and must finish so the cache "
                              "is never half-deleted",
    "workspace-cleanup": "workspace cleanup is short and must "
                         "finish so nothing is half-deleted",
    "ffmpeg-install": "an FFmpeg install already downloading via "
                      "pip must finish so the environment is never "
                      "left half-installed",
}
_CANCELLED_STAGE = {
    "generate": "Cancelled — stopped at a frame checkpoint; "
                "no manifest written, partial files incomplete",
    "relight": "Cancelled — stopped at a frame checkpoint; "
               "the previous render (if any) is untouched",
    "color-render": "Cancelled — stopped at a frame checkpoint; "
                    "the previous colour render (if any) is untouched",
    "timeline-render": "Cancelled — stopped at a frame "
                       "checkpoint; frames already written are "
                       "a partial sequence",
    "export-pieces": "Cancelled — stopped at a frame "
                     "checkpoint; pieces already written stay, "
                     "manifest not written",
    "preset-previews": "Cancelled — preset previews stopped; "
                       "previews already written stay usable",
    "install-model": "Cancelled — model install stopped at a "
                     "checkpoint; any partial download stays in "
                     "the cache for Repair to resume",
    "install-profile": "Cancelled — profile install stopped at a "
                       "checkpoint; models already installed stay, "
                       "partial downloads can be repaired",
    "playback-proxy": "Cancelled — playback proxy build stopped; "
                      "the partial encode was deleted and preview "
                      "keeps frame-stepping stills",
    "verify-model": "Cancelled — model verify stopped; the "
                    "model files are untouched",
    "install-cuda-torch": "Cancelled — CUDA torch install "
                          "stopped; pip was terminated, run "
                          "Install CUDA torch again to resume",
}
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


def _default_out(src):
    """Default job folder beside the source, Windows-safe and
    length-bounded (amvfx.naming) -- the raw stem used to make
    uncreatable folders for long/illegal/whitespace stems."""
    from . import naming
    return naming.default_job_dir(src)


def _refuse_same_file(out, inputs, what):
    """An export must never overwrite one of its own inputs (same
    guard as the CLI stage/look commands)."""
    if not out:
        return
    target = os.path.normcase(os.path.realpath(str(out)))
    for label, path in inputs:
        if path and target == os.path.normcase(
                os.path.realpath(str(path))):
            raise ValueError(
                f"{what} output {out!r} is the {label} input itself "
                "-- refusing to overwrite the source; choose a "
                "different output path")


# Job conflict guard: the renderer only disables the one progress bar
# a job was started from, so Generate could run while Models removed
# the model it was loading, a second Generate wrote the same job
# folder, a relight rendered into a folder being regenerated, or an
# update swapped the code under a running job. The engine is the
# choke point every tab (and the legacy synchronous routes) share,
# so conflicts are refused here with a plain reason.
JOB_KINDS = {"generate", "preset-previews", "relight", "update-apply",
             "install-model", "prune-model-incomplete", "remove-model",
             "install-profile", "workspace-cleanup", "ffmpeg-install",
             "timeline-render", "export-pieces", "color-render",
             "playback-proxy", "verify-model",
             "install-cuda-torch"}
_MODEL_KINDS = {"install-model", "prune-model-incomplete",
                "remove-model", "install-profile", "verify-model"}
_DIR_KINDS = {"generate", "preset-previews", "relight",
              "timeline-render", "export-pieces", "color-render",
             "playback-proxy"}


def _job_target(kind, body):
    """What a job mutates: a normalised folder for dir jobs, the
    model/profile name for model jobs, "" otherwise. A generate with
    no explicit out targets its default job folder, so a relight of
    that folder conflicts even before the folder exists."""
    body = body if isinstance(body, dict) else {}
    if kind == "generate":
        out = body.get("out")
        if not out and isinstance(body.get("input"), str) \
                and body["input"]:
            out = _default_out(body["input"])
        if body.get("settings_in_output_name") is True and out:
            # The conflict target is the suffixed folder Generate
            # will write, not the unsuffixed name the caller sent.
            # Best-effort: invalid speed fields are refused by the
            # job itself; registration must not crash on them.
            try:
                from . import naming, speed as _speed
                eff = _speed.resolve(
                    body.get("speed_profile") or "balanced",
                    alpha_quality=body.get("alpha_quality")
                    if isinstance(body.get("alpha_quality"), bool)
                    else None,
                    alpha_size=body.get("alpha_size") or 0,
                    depth_size=body.get("depth_size") or 0)
                out = naming.apply_settings_suffix(
                    out, naming.settings_suffix(eff))
            except Exception:
                pass
        return _norm_path(out)
    if kind in ("preset-previews", "relight", "color-render"):
        return _norm_path(body.get("job_dir"))
    if kind in ("timeline-render", "export-pieces"):
        tl = body.get("timeline")
        job_dir = body.get("job_dir") or (
            tl.get("job_dir") if isinstance(tl, dict) else None)
        return _norm_path(job_dir)
    if kind in _MODEL_KINDS:
        return str(body.get("model") or body.get("profile") or "")
    return ""


def _norm_path(value):
    if not isinstance(value, str) or not value.strip():
        return ""
    # realpath, not abspath: the same job folder reached through a
    # symlink/junction alias (linked jobs drive, synced folder,
    # macOS /tmp -> /private/tmp) must compare equal, or the
    # conflict guard and the sync Stage/Looks guard both miss it
    # and two writers share one folder. realpath also resolves the
    # existing parent of a not-yet-created job folder.
    return os.path.normcase(os.path.realpath(value.strip()))


def _elapsed_seconds(job):
    started = job.get("started_at")
    if not isinstance(started, (int, float)) or isinstance(started, bool):
        return 0
    return max(0, int(time.time() - started))


def _elapsed_text(job):
    secs = _elapsed_seconds(job)
    if secs < 60:
        return f"{secs}s"
    if secs < 3600:
        return f"{secs // 60}m {secs % 60:02d}s"
    return f"{secs // 3600}h {(secs % 3600) // 60:02d}m"


def _job_conflict(kind, target, other):
    """Plain reason `kind` may not start while `other` runs, or None.
    Unknown kinds keep their legacy async-error path and never block
    (or get blocked by) real work."""
    other_kind = other.get("kind")
    if kind not in JOB_KINDS or other_kind not in JOB_KINDS:
        return None
    if "update-apply" in (kind, other_kind):
        return "an update replaces the app code in place"
    if "workspace-cleanup" in (kind, other_kind):
        # Cleanup deletes staging orphans + stale partials: a
        # running generate/model job could be writing exactly
        # those, and a job starting mid-cleanup could recreate
        # them under the deleter. Conflicts with everything.
        return ("workspace cleanup deletes stale partials/staging "
                "the other job may be writing")
    if "ffmpeg-install" in (kind, other_kind) and (
            kind == other_kind or "generate" in (kind, other_kind)):
        # pip installing imageio-ffmpeg into the environment a
        # Generate is encoding from (or a second install racing the
        # same pip) can swap the binary mid-encode.
        return ("FFmpeg is being installed into the environment "
                "the other job runs from")
    if kind in _MODEL_KINDS and other_kind in _MODEL_KINDS:
        return "both jobs change the local model cache"
    if "generate" in (kind, other_kind) and (
            kind in _MODEL_KINDS or other_kind in _MODEL_KINDS):
        return ("Generate loads models from the cache the other job "
                "is changing")
    if kind == "generate" and other_kind == "generate":
        return ("two Generate jobs would fight over GPU/RAM and may "
                "write the same job folder")
    if kind in _DIR_KINDS and other_kind in _DIR_KINDS and target \
            and target == other.get("target"):
        return f"both jobs write the same job folder ({target})"
    return None


def _register_job(kind, body):
    """Register a running job or raise ValueError naming the running
    job it conflicts with. Shared by async starts and the legacy
    synchronous routes so neither can bypass the guard."""
    import uuid
    target = _job_target(kind, body)
    with _JOBS_LOCK:
        for other in JOBS.values():
            if other.get("status") != "running":
                continue
            reason = _job_conflict(kind, target, other)
            if reason:
                raise ValueError(
                    f"cannot start {kind}: a {other['kind']} job is "
                    f"already running for {_elapsed_text(other)} "
                    f"({other.get('stage') or 'working'})"
                    f" — {reason}; wait for it to finish or cancel it")
        job_id = uuid.uuid4().hex[:12]
        job = {"id": job_id, "kind": kind, "status": "running",
               "percent": 2, "stage": "Starting…", "result": None,
               "error": None, "target": target,
               "cancellable": kind in CANCELLABLE_KINDS,
               "cancel_requested": False,
               "detail": "", "log_tail": [],
               "last_output_age_s": 0, "stall": False,
               "elapsed_s": 0, "indeterminate": False,
               "phase": "", "pkg_index": 0, "pkg_count": 0,
               "pkg_current": "",
               "started_at": time.time()}
        cancel_event = threading.Event()
        JOBS[job_id] = job
        _JOB_CANCEL[job_id] = cancel_event
        # Bound the registry: a long session must not leak every job
        # (results can hold full manifests). Keep the newest 50.
        finished = [k for k, v in JOBS.items()
                    if v["status"] in ("done", "error", "cancelled")]
        for k in finished[:-50]:
            del JOBS[k]
            _JOB_CANCEL.pop(k, None)
    return job, cancel_event


def _refuse_job_folder_busy(what, folders=(), write_paths=()):
    """Refuse a synchronous Stage/Looks/relight-preview request that
    reads passes from, or writes into, a folder a running Generate
    is republishing. The job-conflict guard only covered job starts:
    these sync routes had no check, so a Stage composite could mix
    source/alpha/depth from two generations while publish moved new
    pass files in one by one, and a look apply reported "saved"
    into a folder being replaced under it. A running Relight never
    replaces passes, so it does not block reads; a running update
    swaps the app code, so it blocks sync writes like any job."""
    wanted = {_norm_path(f) for f in folders if f}
    wanted.discard("")
    writes = [_norm_path(p) for p in write_paths if p]
    with _JOBS_LOCK:
        running = [dict(j) for j in JOBS.values()
                   if j.get("status") == "running"]
    for other in running:
        if other.get("kind") == "update-apply":
            raise ValueError(
                f"cannot {what}: an update-apply job is already "
                f"running for {_elapsed_text(other)} "
                f"({other.get('stage') or 'working'}) — an "
                "update replaces the app code in place; wait for it "
                "to finish")
        if other.get("kind") != "generate":
            continue
        target = other.get("target") or ""
        if not target:
            continue
        hit = target in wanted or any(
            w == target or w.startswith(target + os.sep)
            for w in writes if w)
        if hit:
            raise ValueError(
                f"cannot {what}: a generate job is already running "
                f"for {_elapsed_text(other)} "
                f"({other.get('stage') or 'working'}) and is "
                f"republishing {target} — its passes are being "
                "replaced, so reading or writing that folder now "
                "could mix two generations; wait for it to finish "
                "or cancel it")


def _finish_sync_job(job, error=None):
    with _JOBS_LOCK:
        job["status"] = "error" if error else "done"
        job["error"] = str(error) if error else None
        # 100% is Done's number: an errored sync job used to show a
        # full bar in /api/status running-job history and any poller,
        # reading as completed work. Keep the last real percent.
        if not error:
            job["percent"] = 100
        job["stage"] = f"Error: {error}" if error else "Done"


from contextlib import contextmanager


@contextmanager
def _sync_job(kind, body):
    """Register a legacy synchronous route as a running job so it
    conflicts (and is conflicted with) exactly like an async job."""
    job, _cancel = _register_job(kind, body)
    try:
        yield job
    except BaseException as exc:
        _finish_sync_job(job, exc)
        raise
    else:
        _finish_sync_job(job)


def _run_sync(kind, body):
    """Run a legacy synchronous route through the SAME _run_job the
    async job API uses. The sync routes used to carry their own
    copies and had drifted: /api/generate ignored the Output
    Module (a video request silently produced a PNG sequence),
    trim, max_width (hardcoded 1024/48 frames), collision policy,
    resume, preflight and settings persistence; /api/relight
    dropped settings-adjustment warnings. One implementation, so
    the two surfaces cannot drift again. Progress stages are
    collected and returned as progress_log for API clients."""
    stages = []

    def progress(stage, percent=None, detail=None):
        stages.append({"stage": stage, "percent": percent,
                       **({"detail": detail} if detail else {})})

    with _sync_job(kind, body):
        result = _run_job(kind, body, progress)
    if isinstance(result, dict):
        result = {**result, "progress_log": stages}
    return result


def running_jobs():
    """Snapshot of running jobs for /api/status (QA/support truth:
    which tab's work is holding the engine, and since when)."""
    with _JOBS_LOCK:
        return [{"id": j["id"], "kind": j["kind"],
                 "target": j.get("target", ""),
                 "percent": j.get("percent", 0),
                 "stage": j.get("stage", ""),
                 "cancellable": bool(j.get("cancellable")),
                 "cancel_requested": bool(j.get("cancel_requested")),
                 "detail": j.get("detail", ""),
                 "log_tail": list(j.get("log_tail") or []),
                 "last_output_age_s": j.get("last_output_age_s", 0),
                 "stall": bool(j.get("stall")),
                 "started_at": j.get("started_at"),
                 "elapsed_seconds": _elapsed_seconds(j)}
                for j in JOBS.values() if j.get("status") == "running"]


def start_job(kind, body):
    job, cancel_event = _register_job(kind, body)
    job_id = job["id"]

    def progress(message, fraction=None, detail=None):
        with _JOBS_LOCK:
            job["stage"] = str(message)
            if isinstance(detail, dict) and detail:
                # Streaming install truth (v0.321.0): stage detail,
                # pip log tail, last-output age, stall flag ride the
                # job record so System Check can render them live.
                job["detail"] = str(detail.get("detail")
                                    or message)
                if isinstance(detail.get("log_tail"), list):
                    job["log_tail"] = [str(x)[:300] for x in
                                       detail["log_tail"][-40:]]
                try:
                    job["last_output_age_s"] = int(
                        detail.get("last_output_age_s") or 0)
                except (TypeError, ValueError):
                    job["last_output_age_s"] = 0
                job["stall"] = bool(detail.get("stall"))
                for _k in ("elapsed_s", "pkg_index", "pkg_count"):
                    try:
                        job[_k] = int(detail.get(_k) or 0)
                    except (TypeError, ValueError):
                        job[_k] = 0
                job["indeterminate"] = bool(
                    detail.get("indeterminate"))
                job["phase"] = str(detail.get("phase") or "")
                job["pkg_current"] = str(
                    detail.get("pkg_current") or "")
            frac = None
            if fraction is not None:
                try:
                    frac = float(fraction)
                except (TypeError, ValueError):
                    frac = None
                # NaN clamped to 100% (min(1.0, nan) is 1.0) and
                # inf likewise: a corrupt progress value painted
                # the bar Done mid-job. Ignore non-finite values;
                # the stage text still updates.
                if frac is not None and (
                        frac != frac
                        or frac in (float("inf"), float("-inf"))):
                    frac = None
            if frac is not None:
                pct = int(round(max(0.0, min(1.0, frac)) * 100))
                job["percent"] = max(job["percent"], pct)
            else:
                job["percent"] = _stage_percent(message, job["percent"])

    def run():
        try:
            job["result"] = _run_job(kind, body, progress,
                                     cancel_event=cancel_event)
            job["status"] = "done"
            job["percent"] = 100
            job["stage"] = "Done"
        except Exception as exc:
            from .pipeline import CancelledError
            if isinstance(exc, CancelledError):
                job["status"] = "cancelled"
                job["error"] = str(exc)
                job["stage"] = _CANCELLED_STAGE.get(
                    kind, "Cancelled — stopped at a checkpoint")
            else:
                from .errors import report_error
                info = report_error(exc, kind)
                job["status"] = "error"
                job["error"] = info["message"]
                job["error_detail"] = info
                job["stage"] = f"Error: {info['cause']}"

    threading.Thread(target=run, daemon=True).start()
    return job_id


# ---- Render queue (bundle 19) -----------------------------------
# Sequential relight / colour / timeline renders. The runner is
# the same _run_job the direct buttons use, registered in the
# job-conflict guard, so queued and manual renders can never
# write the same job folder at once.
_RENDER_QUEUE = None
_RENDER_QUEUE_LOCK = threading.Lock()


def _queue_runner(kind, payload, progress, cancel_event):
    job, _event = _register_job(kind, payload)
    try:
        result = _run_job(kind, payload, progress,
                          cancel_event=cancel_event)
    except BaseException as exc:
        from .pipeline import CancelledError
        with _JOBS_LOCK:
            job["status"] = ("cancelled"
                             if isinstance(exc, CancelledError)
                             else "error")
            job["error"] = str(exc)
            job["stage"] = _CANCELLED_STAGE.get(
                kind, f"Error: {exc}")
        raise
    _finish_sync_job(job)
    return result


def render_queue():
    global _RENDER_QUEUE
    with _RENDER_QUEUE_LOCK:
        if _RENDER_QUEUE is None:
            from . import render_queue as _rq
            _RENDER_QUEUE = _rq.RenderQueue(
                _queue_runner,
                history_path=_rq.default_history_path())
        return _RENDER_QUEUE


def _generate_numbers(body):
    """Validate the numeric generate fields once, before preflight.

    The old inline coercions silently produced wrong output:
    ``int(body.get("video_crf") or 18)`` turned an explicit CRF 0
    (lossless, the UI minimum) into 18, ``int(True)`` made
    max_width=1, a negative trim start passed preflight and only
    failed in the pipeline AFTER model installs, and export_fps
    accepted NaN / 10000 (the settings schema caps it at 240).
    Returns a dict; raises ValueError naming the field and fix.
    """
    import math

    def _int_field(name, default, lo, hi, fix):
        value = body.get(name, default)
        if value is None:
            value = default
        if isinstance(value, str):
            try:
                value = float(value.strip())
            except ValueError:
                raise ValueError(
                    f"{name} must be a whole number {lo}-{hi} "
                    f"({fix}), got {value!r}")
        # Huge-int safe: math.isfinite(10**400) raises OverflowError;
        # an int is finite by construction and the range check below
        # compares it exactly.
        if (isinstance(value, bool)
                or not isinstance(value, (int, float))
                or (isinstance(value, float)
                    and not math.isfinite(value))
                or int(value) != value):
            raise ValueError(
                f"{name} must be a whole number {lo}-{hi} "
                f"({fix}), got {value!r}")
        value = int(value)
        if not lo <= value <= hi:
            raise ValueError(
                f"{name} must be {lo}-{hi} ({fix}), got {value}")
        return value

    nums = {
        "start_frame": _int_field("start_frame", 0, 0, 10 ** 9,
                                  "0 = from the first frame"),
        "end_frame": _int_field("end_frame", 0, 0, 10 ** 9,
                                "0 = to the end, exclusive"),
        "max_frames": _int_field("max_frames", 0, 0, 10 ** 9,
                                 "0 = no limit"),
        "max_width": _int_field("max_width", 0, 0, 10 ** 9,
                                "0 = source width"),
        "video_crf": _int_field("video_crf", 18, 0, 51,
                                "0 = lossless, lower = better"),
        "alpha_size": _int_field("alpha_size", 0, 0, 1024,
                                 "0 = speed profile, 512 fast, "
                                 "1024 quality"),
        "depth_size": _int_field("depth_size", 0, 0, 518,
                                 "0 = speed profile"),
        "marigold_steps": _int_field("marigold_steps", 0, 0, 100,
                                     "0 = speed profile"),
    }
    if nums["end_frame"] and nums["end_frame"] <= nums["start_frame"]:
        raise ValueError(
            f"end_frame ({nums['end_frame']}) must be greater than "
            f"start_frame ({nums['start_frame']}) -- widen the trim "
            "range or set end_frame to 0 for 'to the end'")
    fps = body.get("export_fps", 0)
    if fps is None:
        fps = 0
    if isinstance(fps, str):
        try:
            fps = float(fps.strip())
        except ValueError:
            raise ValueError(
                f"export_fps must be 0-240 (0 = source fps), "
                f"got {fps!r}")
    if (isinstance(fps, bool) or not isinstance(fps, (int, float))
            or (isinstance(fps, float) and not math.isfinite(fps))
            or not 0 <= fps <= 240):
        raise ValueError(
            f"export_fps must be 0-240 (0 = source fps), got {fps!r}")
    nums["export_fps"] = float(fps)
    return nums


GPU_ONLY_PASSES = ("basecolor", "roughness", "metallic", "specular")


def _cohere_profile(profile, chosen):
    """GPU-only passes on lite auto-switch to gpu (John wants all
    passes; the AE panel errored exit 2 on exactly this). Returns
    (profile, note-or-None)."""
    blocked = [p for p in (chosen or []) if p in GPU_ONLY_PASSES]
    if profile == "lite" and blocked:
        return "gpu", (f"Profile switched lite -> gpu: "
                       f"{blocked} need Marigold intrinsics")
    return profile, None


def _alpha_quality(body, profile):
    """Strict alpha_quality from a request body.

    ``bool(body.get("alpha_quality"))`` made the string "false" (and
    0-length anything truthy) switch ON the 1024 alpha model while
    the UI said off -- and the resume fingerprint recorded the lie.
    Absent/None defaults on for the gpu profile (it installs the
    1024 model); anything present must be a real boolean.
    """
    value = body.get("alpha_quality")
    if value is None:
        # Speed profile decides (balanced = 512); the gpu profile
        # no longer silently forces the slowest alpha path.
        return None
    if not isinstance(value, bool):
        raise ValueError("alpha_quality must be true or false, "
                         f"got {value!r}")
    return value


def _onnx_provider(body):
    """Strict ONNX provider preference (absent = auto)."""
    from . import devices
    return devices.validate_provider_preference(
        (body or {}).get("onnx_provider"))


def _torch_device(body):
    from . import devices
    if body and "torch_device" in body:
        return devices.validate_torch_preference(body.get("torch_device"))
    from . import settings as _s
    return devices.validate_torch_preference(_s.load_settings().get("torch_device") or "auto")

def _onnx_fp16(body):
    """Strict onnx_fp16 from a request body (absent = off).

    A truthy string must never switch precision or persist the lie
    into settings / the resume fingerprint."""
    value = (body or {}).get("onnx_fp16", False)
    if not isinstance(value, bool):
        raise ValueError(
            f"onnx_fp16 must be true or false, got {value!r}")
    return value


def _alpha_source(body):
    """Strict alpha_source from a request body (absent = auto)."""
    from .pipeline import validate_alpha_source
    return validate_alpha_source((body or {}).get("alpha_source"))


def _keep_blinks(body):
    """Strict keep_blinks from a request body (absent = on).

    The safe default is on; bool("false") switching the region
    guard ON while the UI said off -- or a truthy string keeping
    it on after the user unticked it -- would persist a lie into
    settings and the resume fingerprint. Anything present must
    be a real boolean."""
    value = (body or {}).get("keep_blinks", True)
    if not isinstance(value, bool):
        raise ValueError("keep_blinks must be true or false, "
                         f"got {value!r}")
    return value


def _settings_in_output_name(body):
    """Strict settings_in_output_name from a request body
    (absent = off, the default). A truthy string must never
    silently rename the job folder or persist the lie."""
    value = (body or {}).get("settings_in_output_name", False)
    if not isinstance(value, bool):
        raise ValueError(
            "settings_in_output_name must be true or false, "
            f"got {value!r}")
    return value


def _depth_polarity(body):
    """Strict depth_polarity from a request body (absent = default)."""
    from .pipeline import validate_depth_polarity
    return validate_depth_polarity((body or {}).get("depth_polarity"))


def _persist_generate_settings(profile, requested_mode, om, nums,
                               body=None, device=None,
                               alpha_quality=None,
                               collision_policy=None, resume=None,
                               keep_blinks=None,
                               settings_in_output_name=None,
                               onnx_provider=None, onnx_fp16=None, torch_device=None):
    """Save the Generate choices so a restart restores them.

    settings.py has carried output_mode/container/codec/crf/fps
    since the Output Module landed, but desktop generate never
    wrote them and the renderer never restored them -- every
    launch silently reset to sequence/PNG/MP4/H.264/CRF18.
    ``requested_mode`` (not om["mode"]) is stored: a still image
    forces sequence for that job only and must not overwrite the
    user's standing video preference. Likewise ``profile`` is the
    profile the user asked for, not the lite->gpu coercion a
    GPU-only pass forced for one job.

    Called only after validation + preflight accept the job
    (v0.229.0): a failed job used to rewrite the standing defaults
    before it was refused. device/alpha_quality/collision/resume
    are part of the accepted choices now -- they were restored by
    the renderer but never written here, so a generate-only change
    to them silently reverted on restart. None = not part of this
    request, leave the standing value alone; anything present is
    validated strictly before it is stored.
    """
    from . import settings as user_settings
    patch = {
        "profile": profile,
        "output_mode": requested_mode,
        "exr_companion": om["exr_companion"],
        "image_format": om["image_format"],
        "video_container": om["video_container"],
        "video_codec": om["video_codec"],
        "video_crf": nums["video_crf"],
        # Float end to end: round() here silently turned a dialled
        # 23.976/29.97 into 24/30 on the next launch (the field kept
        # showing the fractional rate, masking the change), while
        # the change-save path stored it correctly.
        "export_fps": nums["export_fps"],
        "max_width": nums.get("max_width", 0),
        "speed_profile": (body or {}).get("speed_profile")
                         or "balanced",
        "alpha_size": nums.get("alpha_size", 0),
        "depth_size": nums.get("depth_size", 0),
        "depth_polarity": _depth_polarity(body),
        "alpha_source": _alpha_source(body),
        "marigold_steps": nums.get("marigold_steps", 0),
        "encode_preset": (body or {}).get("encode_preset") or "",
    }
    if device is not None:
        from . import devices
        patch["device"] = devices.validate_device(device)
    if alpha_quality is not None:
        if not isinstance(alpha_quality, bool):
            raise ValueError(
                "alpha_quality must be true or false, "
                f"got {alpha_quality!r}")
        patch["alpha_quality"] = alpha_quality
    if collision_policy is not None:
        from . import output_module
        patch["collision_policy"] = \
            output_module.validate_collision_policy(collision_policy)
    if resume is not None:
        if not isinstance(resume, bool):
            raise ValueError(
                f"resume must be true or false, got {resume!r}")
        patch["resume"] = resume
    if keep_blinks is not None:
        if not isinstance(keep_blinks, bool):
            raise ValueError(
                f"keep_blinks must be true or false, "
                f"got {keep_blinks!r}")
        patch["keep_blinks"] = keep_blinks
    if onnx_provider is not None:
        from . import devices
        patch["onnx_provider"] = \
            devices.validate_provider_preference(onnx_provider)
    if torch_device is not None:
        from . import devices
        patch["torch_device"] = devices.validate_torch_preference(torch_device)
    if onnx_fp16 is not None:
        if not isinstance(onnx_fp16, bool):
            raise ValueError(
                f"onnx_fp16 must be true or false, "
                f"got {onnx_fp16!r}")
        patch["onnx_fp16"] = onnx_fp16
    if settings_in_output_name is not None:
        if not isinstance(settings_in_output_name, bool):
            raise ValueError(
                "settings_in_output_name must be true or false, "
                f"got {settings_in_output_name!r}")
        patch["settings_in_output_name"] = \
            settings_in_output_name
    # Explicit pass selection (bundle 10 cards) persists; an
    # omitted passes field means profile defaults and must not
    # overwrite the standing selection with the resolved list
    # (that would freeze lite's five passes onto a later gpu
    # profile switch). The renderer saves [] itself when the
    # user returns to profile defaults.
    if isinstance((body or {}).get("passes"), list):
        patch["passes"] = list(body["passes"])
    if isinstance((body or {}).get("model_choices"), dict):
        patch["model_choices"] = dict(body["model_choices"])
    return user_settings.update_settings(patch)


def _record_generate_history(src, profile, manifest, out):
    """Record a finished desktop generate in job history.

    Only the Gradio app recorded history before v0.131.0, so the
    desktop app -- the main surface -- had no accurate recent-jobs
    list at all (last_job_dir remembered exactly one folder).
    Best-effort: a history failure never breaks a finished job.
    Returns (entry_or_None, annotated_recent_entries)."""
    from . import history
    manifest = manifest if isinstance(manifest, dict) else {}
    exports = manifest.get("exports")
    exports = exports if isinstance(exports, dict) else {}
    try:
        entry = history.record_job(
            src, profile, manifest.get("passes") or [], out,
            manifest.get("frames"), manifest.get("resolution"),
            output_mode=exports.get("output_mode") or "",
            resumed=bool(manifest.get("resumed")),
            hold_report=manifest.get("hold_report"),
            depth_convention=manifest.get("depth_convention") or "",
            scene_cuts=manifest.get("scene_cuts"),
            contact_sheet=((manifest.get("contact_sheet") or {})
                           .get("path") or "")
            if isinstance(manifest.get("contact_sheet"), dict)
            else "")
    except Exception:
        entry = None
    try:
        recent = history.annotate_history(history.load_history())
    except Exception:
        recent = []
    return entry, recent


def _preset_previews_best_effort(out, progress, cancel_event=None):
    """Preset thumbnails after a finished generate: (previews, warning).

    The manifest/history/last_job_dir are already written when this
    runs, so a preview failure (or a Cancel pressed during the
    thumbnail render) must not fail the whole job -- it reported
    "cancelled, no manifest written" for a job that was complete on
    disk, and the desktop discarded the result. The job succeeds
    with an explicit warning instead."""
    from . import relight
    try:
        return relight.preset_previews(
            out, progress=progress, cancel_event=cancel_event), None
    except Exception as exc:
        return [], (f"passes are complete in {out}, but preset "
                    f"previews could not be rendered ({exc}); use "
                    "Preset previews on my clip in Anime Relight "
                    "to retry them")


def _history_payload():
    from . import history
    return {"history": history.annotate_history(history.load_history())}


def _install_ffmpeg(progress):
    """Install/repair FFmpeg once, shared by the async job and the
    legacy sync route. The pip download can run minutes (its own
    timeout is 600s) -- far past the Electron shell's 120s socket
    inactivity timeout on a synchronous request, which reported
    "engine timed out" while the install kept running and a retry
    then hit "already running". The desktop therefore starts this
    as a polled job; the sync route stays for API clients."""
    from . import ffmpeg_tools
    if not _FFMPEG_INSTALL_LOCK.acquire(blocking=False):
        raise RuntimeError(
            "an FFmpeg install is already running -- wait for it "
            "to finish")
    try:
        progress("Checking for FFmpeg…", 0.1)
        path_found = ffmpeg_tools.ensure_ffmpeg(
            progress=lambda m: progress(m, 0.5), app_dir=APP_DIR)
    finally:
        _FFMPEG_INSTALL_LOCK.release()
    return {"installed": True, "path": path_found,
            **ffmpeg_tools.ffmpeg_status(APP_DIR)}


def _run_job(kind, body, progress, cancel_event=None):
    from . import relight, settings as user_settings, updater
    if kind == "generate":
        from . import models_library, preflight
        from .pipeline import run, validate_request, _check_cancel
        src = body["input"]
        out = body.get("out") or _default_out(src)
        # The profile the user asked for is their standing
        # preference; a lite->gpu coercion for GPU-only passes is
        # this job only and must not be persisted over it.
        requested_profile = body.get("profile", "lite")
        profile = requested_profile
        # Preflight FIRST: before v0.116.0 a missing/undecodable input
        # or unwritable output was discovered only after profile models
        # had been installed/downloaded. Settings persist only after
        # validation + preflight accept the job (v0.229.0): a refused
        # job used to rewrite the standing defaults on its way out.
        progress("Preflight: checking input, output, device, deps…", 0.01)
        # Per-pass model choice governs this job (v0.315.1):
        # validated before preflight/downloads, profile coerced
        # with a named note, chosen models installed below.
        _choice = models_library.validate_model_choices(
            body.get("model_choices"), profile=profile,
            passes=body.get("passes"))
        if _choice["profile"] != profile:
            progress(f"Profile switched {profile} -> "
                     f"{_choice['profile']}: a chosen pass model "
                     "needs the GPU profile", 0.012)
            profile = _choice["profile"]
        profile, _note = _cohere_profile(profile, body.get("passes"))
        if _note:
            progress(_note, 0.012)
        from . import devices as devices_mod
        device = devices_mod.validate_device(
            body.get("device", "auto"))
        onnx_provider = _onnx_provider(body)
        torch_device = _torch_device(body)
        onnx_fp16 = _onnx_fp16(body)
        if "onnx_fp16" not in body:
            _gpu = _gpu_summary_safe()
            if (_gpu.get("defaults") or {}).get("onnx_fp16"):
                onnx_fp16 = True
                progress(
                    f"{_gpu.get('headline')}: "
                    f"{_gpu['defaults']['note']} -- ONNX FP16 "
                    "defaulted on for this VRAM class", 0.013)
        chosen = validate_request(
            profile, body.get("passes"), device=device,
            onnx_provider=onnx_provider, onnx_fp16=onnx_fp16, torch_device=torch_device)
        # Output Module validated before preflight/model installs: an
        # invalid container/codec pair or video mode on a still must
        # fail in seconds, not after downloads + generation.
        # exr_companion is strict: bool("false") used to switch the
        # EXR companion ON and persist the lie.
        exr_companion = body.get("exr_companion", False)
        if not isinstance(exr_companion, bool):
            raise ValueError(
                "exr_companion must be true or false, "
                f"got {exr_companion!r}")
        from . import output_module
        om = output_module.resolve(
            src, output_mode=body.get("output_mode") or "sequence",
            exr_companion=exr_companion,
            image_format=body.get("image_format", "png"),
            video_container=body.get("video_container", "mp4"),
            video_codec=body.get("video_codec", "h264"))
        nums = _generate_numbers(body)
        depth_polarity = _depth_polarity(body)
        alpha_source = _alpha_source(body)
        keep_blinks = _keep_blinks(body)
        settings_in_output_name = _settings_in_output_name(body)
        # Effective source against the actual input (auto on an
        # RGBA still = passthrough, no alpha model to install;
        # input on video refuses here with the fix named).
        from .pipeline import resolve_alpha_source_for_input
        alpha_effective, _alpha_info = \
            resolve_alpha_source_for_input(src, alpha_source)
        progress(output_module.summary(om, chosen), 0.015)
        # Collision policy before preflight/model installs: 'fail'
        # refuses an existing job folder and 'version' picks its _2
        # sibling now, not after downloads; preflight then checks the
        # folder that will actually be written.
        from .pipeline import ALL_PASSES
        collision_policy = output_module.validate_collision_policy(
            body.get("collision_policy") or "overwrite")
        # alpha_quality resolved BEFORE preflight so its effective
        # settings + time estimate describe the job that will run
        # (it used to be read only after preflight, which therefore
        # estimated a forced-1024 alpha at the profile's 512).
        alpha_quality = _alpha_quality(body, profile)
        if _choice["alpha_quality"] is not None:
            alpha_quality = _choice["alpha_quality"]
        # Opt-in settings suffix BEFORE the collision policy, so
        # fail/version/resume/preflight all see the suffixed
        # folder that will actually be written (version then picks
        # <suffixed>_2, never a suffix stacked after _2).
        from . import naming as _naming, speed as _speed_early
        eff_early = _speed_early.resolve(
            body.get("speed_profile") or "balanced",
            alpha_quality=alpha_quality,
            alpha_size=nums["alpha_size"],
            depth_size=nums["depth_size"],
            marigold_steps=nums["marigold_steps"],
            encode_preset=body.get("encode_preset") or "",
            keep_blinks=keep_blinks)
        settings_suffix = (
            _naming.settings_suffix(eff_early)
            if settings_in_output_name else "")
        if settings_suffix:
            out = _naming.apply_settings_suffix(out,
                                                settings_suffix)
        out = output_module.resolve_output_dir(
            out, collision_policy, ALL_PASSES)
        report = preflight.check_generate(
            src, out, profile=profile, passes=chosen,
            device=device,
            export_video=om["mode"] == "video",
            export_exr=om["mode"] == "exr" or om["exr_companion"],
            start_frame=nums["start_frame"],
            end_frame=nums["end_frame"],
            max_frames=nums["max_frames"],
            max_width=nums["max_width"],
            output=om,
            speed_profile=body.get("speed_profile") or "balanced",
            alpha_size=nums["alpha_size"],
            depth_size=nums["depth_size"],
            marigold_steps=nums["marigold_steps"],
            alpha_quality=alpha_quality,
            encode_preset=body.get("encode_preset") or "",
            alpha_source=alpha_source, keep_blinks=keep_blinks,
            settings_in_output_name=settings_in_output_name,
            onnx_provider=onnx_provider, onnx_fp16=onnx_fp16, torch_device=torch_device)
        if not report["ok"]:
            raise RuntimeError("preflight failed: "
                               + "; ".join(report["errors"]))
        progress(preflight.summary_line(report), 0.03)
        from . import speed as speed_mod
        eff_speed = speed_mod.resolve(
            body.get("speed_profile") or "balanced",
            alpha_quality=alpha_quality,
            alpha_size=nums["alpha_size"],
            depth_size=nums["depth_size"],
            marigold_steps=nums["marigold_steps"],
            encode_preset=body.get("encode_preset") or "",
            keep_blinks=keep_blinks)
        # Resume hit => no model installs either: re-checking/downloading
        # models for a job that will not run was pure waste (and could
        # fail an otherwise-complete job on a network hiccup).
        resume = body.get("resume", True)
        if not isinstance(resume, bool):
            raise ValueError(f"resume must be true or false, "
                             f"got {resume!r}")
        # Accepted: every field validated and preflight passed, so
        # now -- and only now -- these choices become the standing
        # defaults. The requested (uncoerced) profile is stored;
        # device/alpha_quality/collision/resume ride along.
        _check_cancel(cancel_event, "settings persist")
        saved_settings = _persist_generate_settings(
            requested_profile,
            body.get("output_mode") or "sequence", om, nums, body,
            device=device, alpha_quality=alpha_quality,
            collision_policy=collision_policy, resume=resume,
            keep_blinks=keep_blinks,
            settings_in_output_name=settings_in_output_name,
            onnx_provider=onnx_provider, onnx_fp16=onnx_fp16, torch_device=torch_device)
        resumed = False
        if resume and collision_policy == "overwrite":
            from .pipeline import check_resume, request_fingerprint
            fingerprint = request_fingerprint(
                src, profile=profile, passes=chosen,
                alpha_quality=eff_speed["alpha_quality"],
                marigold_steps=eff_speed["marigold_steps"],
                normal_format="opengl",
                normal_backend=_choice["normal_backend"],
                alpha_backend="birefnet", alpha_source=alpha_source,
                alpha_source_effective=alpha_effective,
                key_color="green",
                key_similarity=0.25, key_smoothness=0.15,
                max_frames=nums["max_frames"],
                max_width=nums["max_width"],
                start_frame=nums["start_frame"],
                end_frame=nums["end_frame"],
                output_mode=om["mode"],
                exr_companion=om["exr_companion"],
                image_format=om["image_format"],
                video_container=om["video_container"],
                video_codec=om["video_codec"],
                video_crf=nums["video_crf"],
                export_fps=nums["export_fps"],
                device=device,
                speed_settings=eff_speed,
                depth_polarity=depth_polarity,
                settings_in_output_name=settings_in_output_name,
                settings_suffix=settings_suffix,
                onnx_provider=onnx_provider,
                onnx_fp16=onnx_fp16, torch_device=torch_device,
                output_options=body.get("output_options"),
                model_choices=_choice["choices"] or None)
            cached, reason = check_resume(out, fingerprint)
            resumed = cached is not None
            if resumed:
                progress(f"Resume: {reason} — skipping model check "
                         "and generate", 0.9)
        _check_cancel(cancel_event, "model check")
        if not resumed:
            progress("Checking models for this profile…", 0.02)
            # Passthrough/chroma alpha needs no alpha model:
            # installing BiRefNet for it would be pure waste (and
            # a network failure could block a job that never
            # runs the model).
            model_passes = chosen if alpha_effective == "model" \
                else [p for p in chosen if p != "alpha"]
            models_library.ensure_profile_ready(
                profile, progress=progress,
                cancel_event=cancel_event, passes=model_passes,
                alpha_quality=eff_speed["alpha_quality"],
                model_ids=_choice["model_ids"])
        _check_cancel(cancel_event, "generate start")
        manifest = run(src, out, profile=profile,
                       passes=body.get("passes"),
                       alpha_quality=alpha_quality,
                       speed_profile=body.get("speed_profile")
                       or "balanced",
                       alpha_size=nums["alpha_size"],
                       depth_size=nums["depth_size"],
                       depth_polarity=depth_polarity,
                       alpha_source=alpha_source,
                       marigold_steps=nums["marigold_steps"],
                       encode_preset=body.get("encode_preset") or "",
                       device=device,
                       max_frames=nums["max_frames"],
                       max_width=nums["max_width"],
                       start_frame=nums["start_frame"],
                       end_frame=nums["end_frame"],
                       output_mode=om["mode"],
                       exr_companion=om["exr_companion"],
                       image_format=om["image_format"],
                       video_container=om["video_container"],
                       video_codec=om["video_codec"],
                       video_crf=nums["video_crf"],
                       export_fps=nums["export_fps"],
                       cancel_event=cancel_event,
                       preflight_report=report,
                       collision_policy=collision_policy,
                       resume=resume, keep_blinks=keep_blinks,
                       settings_in_output_name=
                       settings_in_output_name,
                       onnx_provider=onnx_provider,
                       onnx_fp16=onnx_fp16, torch_device=torch_device,
                       output_options=body.get("output_options"),
                       model_choices=_choice["choices"] or None,
                       progress=progress)
        out = manifest.get("output_dir") or out
        settings = user_settings.load_settings()
        settings["last_job_dir"] = out
        user_settings.save_settings(settings)
        history_entry, recent = _record_generate_history(
            src, profile, manifest, out)
        progress("Rendering preset previews on your clip…", 0.97)
        previews, preview_warning = _preset_previews_best_effort(
            out, progress, cancel_event)
        result = {"job_dir": out, "manifest": manifest,
                  # Top-level too: the renderer status line names
                  # held frames + depth convention without digging
                  # through the manifest.
                  "hold_report": manifest.get("hold_report"),
                  "depth_convention": manifest.get(
                      "depth_convention"),
                  "alpha_source_effective": manifest.get(
                      "alpha_source_effective"),
                  "settings_in_output_name":
                      settings_in_output_name,
                  "settings_suffix": settings_suffix,
                  # Pass monitor + scene cuts top-level too: the
                  # renderer shows the sheet and cut count in the
                  # result without digging through the manifest.
                  "contact_sheet": manifest.get("contact_sheet"),
                  "scene_cuts": manifest.get("scene_cuts") or [],
                  "scene_cut_count": len(
                      manifest.get("scene_cuts") or []),
                  "effective_settings": speed_mod.effective_settings(
                      body.get("speed_profile") or "balanced",
                      alpha_quality=alpha_quality,
                      alpha_size=nums["alpha_size"],
                      depth_size=nums["depth_size"],
                      marigold_steps=nums["marigold_steps"],
                      encode_preset=body.get("encode_preset") or "",
                      keep_blinks=keep_blinks),
                  "settings": saved_settings,
                  "history_entry": history_entry, "history": recent,
                  "preset_previews": previews}
        if preview_warning:
            result["warnings"] = [preview_warning]
        return result
    if kind == "preset-previews":
        return {"preset_previews": relight.preset_previews(
            body["job_dir"], progress=progress,
            cancel_event=cancel_event)}
    if kind == "relight":
        settings = None
        if body.get("settings") and body.get("preset") and \
                user_settings.existing_custom_preset_name(
                    body["preset"]) is None:
            settings = relight.merged_settings(
                body["preset"], body["settings"])
        elif body.get("settings"):
            settings = relight.RelightSettings.from_dict(body["settings"])
        elif body.get("preset"):
            # Custom presets resolve by stored name here: relight_job
            # only knows built-ins, so a saved preset applied by name
            # used to raise "unknown relight preset" -- saved presets
            # could be exported/deleted but never actually used.
            stored = user_settings.existing_custom_preset_name(
                body["preset"])
            if stored is not None:
                settings = relight.RelightSettings.from_dict(
                    user_settings.load_custom_presets()[stored])
        record = relight.relight_job(
            body["job_dir"], settings=settings,
            preset=body.get("preset"), progress=progress,
            output_mode=body.get("output_mode") or "sequence",
            cancel_event=cancel_event,
            image_format=body.get("image_format") or "png",
            video_container=body.get("video_container") or "mp4",
            video_codec=body.get("video_codec") or "h264",
            video_crf=(18 if body.get("video_crf") is None
                       else body.get("video_crf")),
            output_options=body.get("output_options"),
            also_exr=body.get("also_exr") is True,
            export_fps=body.get("export_fps") or 0,
            encode_preset=body.get("encode_preset") or "medium",
            frame_range=body.get("frame_range"))
        if settings is not None and settings.adjustments:
            # Imported/API settings pulled into the renderable
            # range: say so in the status line instead of silently
            # rendering a different look than the numbers asked for.
            seen_w = set()
            record["warnings"] = [
                w for w in
                [f"settings adjusted: {a}"
                 for a in settings.adjustments]
                + list(record.get("warnings") or [])
                if not (w in seen_w or seen_w.add(w))]
        if body.get("save_custom_preset"):
            _presets, saved_name, replaced = \
                user_settings.save_custom_preset_reported(
                    body["save_custom_preset"], record["settings"])
            record["saved_custom_preset"] = saved_name
            record["replaced_custom_preset"] = replaced
        return record
    if kind == "color-render":
        from . import effects
        if not isinstance(body.get("job_dir"), str) or \
                not body["job_dir"].strip():
            raise ValueError(
                "color render needs the job folder path (text)")
        progress("Rendering colour stack…", 0.02)
        return effects.render_stack_job(
            body["job_dir"], body.get("stack"),
            out_dir=body.get("out_dir") or body.get("out"),
            output_mode=body.get("output_mode") or "sequence",
            image_format=body.get("image_format") or "png",
            video_container=body.get("video_container") or "mp4",
            video_codec=body.get("video_codec") or "h264",
            video_crf=(18 if body.get("video_crf") is None
                       else body.get("video_crf")),
            export_fps=body.get("export_fps") or 0,
            source_pass=body.get("source_pass") or "source",
            progress=progress, cancel_event=cancel_event,
            frame_range=body.get("frame_range"),
            colour_mgmt=body.get("colour_mgmt"))
    if kind == "timeline-render":
        from . import timeline as timeline_mod
        tl = body.get("timeline")
        if not isinstance(tl, dict):
            raise ValueError(
                "timeline must be a timeline object -- build or "
                "load one in the Relight Studio timeline first")
        job_dir = body.get("job_dir") or tl.get("job_dir") or ""
        out_dir = body.get("out_dir") or body.get("out")
        if not out_dir:
            if not job_dir:
                raise ValueError(
                    "timeline render needs a job_dir (or an "
                    "explicit out_dir outside the job folder)")
            # Beside the job, never inside it: render_timeline
            # refuses output inside the job whose passes it reads.
            out_dir = os.path.normpath(str(job_dir).rstrip(
                "/\\")) + "_timeline"
        # Work area governs the timeline render too (AE renders
        # Work Area Only when set): direct + queued renders pass
        # frame_range; it used to be dropped here, so a set work
        # area silently rendered the whole timeline (v0.290.0).
        from . import relight as _relight
        _frames = tl.get("frames")
        _start, _end, _warn = _relight.clean_frame_range(
            body.get("frame_range"),
            _frames if isinstance(_frames, int)
            and not isinstance(_frames, bool) and _frames > 0
            else None)
        progress("Rendering timeline…", 0.02)
        report = timeline_mod.render_timeline(
            tl, out_dir, start_frame=_start,
            end_frame=(_end + 1 if _end is not None else None),
            job_dir=job_dir or None,
            cancel_event=cancel_event,
            progress=lambda done, total: progress(
                f"Rendering timeline frame {done}/{total}…",
                done / total if total else None))
        if _warn:
            report["warnings"] = _warn + list(
                report.get("warnings") or [])
        return report
    if kind == "export-pieces":
        from . import export_pieces as pieces_mod
        tl = body.get("timeline")
        if not isinstance(tl, dict):
            raise ValueError(
                "timeline must be a timeline object -- build or "
                "load one in the Workspace timeline first")
        job_dir = body.get("job_dir") or tl.get("job_dir") or ""
        out_dir = body.get("out_dir") or body.get("out")
        if not out_dir:
            if not job_dir:
                raise ValueError(
                    "export pieces needs a job_dir (or an "
                    "explicit out_dir outside the job folder)")
            out_dir = os.path.normpath(str(job_dir).rstrip(
                "/\\")) + "_pieces"
        from . import relight as _relight
        _frames = tl.get("frames")
        _start, _end, _warn = _relight.clean_frame_range(
            body.get("frame_range"),
            _frames if isinstance(_frames, int)
            and not isinstance(_frames, bool) and _frames > 0
            else None)
        progress("Exporting pieces…", 0.02)
        report = pieces_mod.export_pieces(
            tl, out_dir, job_dir=job_dir or None,
            groups=body.get("groups") or None,
            output_mode=body.get("output_mode") or "sequence",
            video_container=body.get("video_container") or "mp4",
            video_codec=body.get("video_codec") or "h264",
            start_frame=_start,
            end_frame=(_end + 1 if _end is not None else None),
            cancel_event=cancel_event,
            exclude_pieces=body.get("exclude_pieces") or None,
            progress=lambda done, total: progress(
                f"Exporting pieces {done}/{total}…",
                done / total if total else None))
        if _warn:
            report["warnings"] = _warn + list(
                report.get("warnings") or [])
        return report
    if kind == "update-apply":
        progress("Checking for updates…", 0.1)
        info = updater.check_for_update(APP_DIR)
        if info.get("error"):
            raise RuntimeError(info["error"])
        # Installer GUI opt-out only: anything but an explicit
        # False updates the host extensions as before.
        update_extensions = body.get("update_extensions") is not False
        if info.get("packaged") and info["update_available"]:
            # Packaged build: payload swap cannot update the
            # asar shell/renderer (updater.PACKAGED_NOTE). Still
            # sync host extensions to this version, and name the
            # real update route instead of claiming an update.
            sync_report = []
            if update_extensions:
                from . import host_extensions
                progress("Syncing host extensions…", 0.8)
                sync_report = host_extensions.sync_host_extensions(
                    APP_DIR, log=lambda m: progress(m, 0.9))
            return {"updated": False, **info,
                    "extensions_updated": update_extensions,
                    "extension_sync": sync_report}
        if not info["update_available"]:
            # App current != host copies current. The installer GUI
            # used to stop here, leaving AE/Blender/Resolve running
            # install-day extensions forever (John, 2026-12-11).
            sync_report = []
            if update_extensions:
                from . import host_extensions
                progress("Syncing host extensions…", 0.8)
                sync_report = host_extensions.sync_host_extensions(
                    APP_DIR, log=lambda m: progress(m, 0.9))
            return {"updated": False, **info,
                    "extensions_updated": update_extensions,
                    "extension_sync": sync_report}
        progress(f"Downloading v{info['latest']}…", 0.4)
        result = {}
        new = updater.apply_update(
            APP_DIR, log=lambda m: progress(m, 0.8),
            skip_extensions=not update_extensions, result=result)
        return {"updated": True, "version": new,
                "extensions_updated": update_extensions,
                "extension_sync": result.get("extension_sync", []),
                "model_changes": info.get("model_changes", [])}
    if kind == "playback-proxy":
        from . import playback
        return playback.build_proxy(
            path=body.get("path"), job_dir=body.get("job_dir"),
            max_width=body.get("max_width", 1280),
            progress=progress, cancel_event=cancel_event)
    if kind == "ffmpeg-install":
        return _install_ffmpeg(progress)
    if kind == "install-model":
        from . import models_library
        return models_library.install_model(
            body["model"], progress=progress,
            force=bool(body.get("force")), cancel_event=cancel_event)
    if kind == "prune-model-incomplete":
        from . import models_library
        return models_library.prune_stale_incomplete(
            body["model"], progress=progress)
    if kind == "remove-model":
        from . import models_library
        return models_library.remove_model(body["model"],
                                           progress=progress)
    if kind == "install-cuda-torch":
        from . import gpu_probe
        return gpu_probe.install_cuda_torch(
            progress=progress, cancel_event=cancel_event,
            force=body.get("force") is True)
    if kind == "verify-model":
        from . import models_library
        return models_library.verify_model(
            body["model"], online=bool(body.get("online")),
            progress=progress, cancel_event=cancel_event)
    if kind == "install-profile":
        from . import models_library
        return models_library.ensure_profile_ready(
            body["profile"], progress=progress,
            cancel_event=cancel_event)
    if kind == "workspace-cleanup":
        # Async start of the same confirmed cleanup the sync
        # route runs; confirm stays strict (absent = dry run,
        # which deletes nothing even as a job).
        from . import workspace_report
        confirm = body.get("confirm", False)
        if not isinstance(confirm, bool):
            raise ValueError(
                "confirm must be true or false -- cleanup is a "
                "dry run unless confirm is exactly true")
        days = body.get("older_than_days", 7)
        if isinstance(days, bool) or \
                not isinstance(days, (int, float)) or \
                days != days or days in (float("inf"),
                                         float("-inf")) or \
                not 0 <= days <= 3650:
            raise ValueError(
                "older_than_days must be a number in [0, 3650], "
                f"got {days!r}")
        dirs = body.get("dirs") or []
        if isinstance(dirs, str):
            dirs = [dirs]
        if not isinstance(dirs, list) or not all(
                isinstance(d, str) for d in dirs):
            raise ValueError("dirs must be a list of folder paths")
        progress("Workspace cleanup: "
                 + ("deleting confirmed candidates…"
                    if confirm else "dry run, listing only…"), 0.5)
        return workspace_report.cleanup_workspace(
            extra_dirs=dirs, app_dir=APP_DIR,
            older_than_seconds=days * 86400, confirm=confirm)
    raise ValueError(f"unknown job kind {kind!r}")


def _extension_sync_status():
    """Read-only host-copy sync rows for the Extensions/Updates
    tabs (bundle 11). Never raises into status: a detection
    failure reports itself so the tabs say "unavailable" instead
    of painting every host as synced."""
    from . import host_extensions
    try:
        return host_extensions.host_sync_status(APP_DIR), ""
    except Exception as exc:
        return [], f"host sync status unavailable: {exc}"


# Pass catalogue (G3, UI redo v0.313.0): labels/descriptions used
# to live only in the old renderer, so hosts and the new shell had
# no shared truth. Order/profile come from pipeline.ALL_PASSES /
# LITE_PASSES; wording kept from the old PASS_CARDS.
PASS_CATALOGUE = [
    {"id": "source", "label": "Source", "profile": "lite",
     "description": "Your original frames, copied into the job."},
    {"id": "alpha", "label": "Alpha", "profile": "lite",
     "description": "Character matte — white is subject, black "
                    "is not."},
    {"id": "depth", "label": "Depth", "profile": "lite",
     "description": "Near/far map that drives shadows, fog and "
                    "focus."},
    {"id": "normal", "label": "Normal", "profile": "lite",
     "description": "Surface direction as RGB — the main relight "
                    "input."},
    {"id": "basecolor", "label": "Base colour", "profile": "gpu",
     "description": "Flat colour with the shading removed "
                    "(Marigold)."},
    {"id": "roughness", "label": "Roughness", "profile": "gpu",
     "description": "How rough each surface is — sharp vs soft "
                    "specular."},
    {"id": "metallic", "label": "Metallic", "profile": "gpu",
     "description": "Metal vs non-metal, for tinted reflections."},
    {"id": "specular", "label": "Specular", "profile": "gpu",
     "description": "Highlight strength map for glossy relighting."},
    {"id": "ao", "label": "Ambient occlusion", "profile": "lite",
     "description": "Contact shading in creases and under the "
                    "chin/hair."},
]


def pass_catalogue():
    """Catalogue rows in pipeline order, profile truth checked
    against pipeline so the two can never drift silently."""
    from .pipeline import ALL_PASSES, LITE_PASSES
    by_id = {row["id"]: row for row in PASS_CATALOGUE}
    return [{**by_id[pid],
             "profile": "lite" if pid in LITE_PASSES else "gpu"}
            for pid in ALL_PASSES if pid in by_id]


def _gpu_summary_safe():
    try:
        from . import gpu_probe
        from . import settings as _s
        diag = gpu_probe.gpu_summary(verify=False, use_cache=True, torch_preference=_s.load_settings().get("torch_device") or "auto")
        return {k: v for k, v in diag.items() if k != "facts"}
    except Exception as exc:
        return {"headline": f"GPU probe failed: {exc}",
                "blockers": [], "cuda_ready": False}


def status_payload():
    from . import __version__, devices, models_library, relight
    from . import output_module
    from . import settings as user_settings
    extension_sync, extension_sync_error = _extension_sync_status()
    settings, settings_warnings = \
        user_settings.load_settings_with_warnings()
    settings_warnings = settings_warnings + \
        user_settings.user_data_warnings()
    return {
        "version": __version__,
        "app_dir": APP_DIR,
        "passes": pass_catalogue(),
        "settings": settings,
        # Validated one-click Output Module setups (bundle 22);
        # the renderer applies exactly these values.
        "export_presets": output_module.export_presets(),
        "settings_warnings": settings_warnings,
        "presets": [{"id": n, "label": relight.preset_label(n),
                     "category": relight.preset_category(n),
                     "description":
                         relight.preset_description(n),
                     "settings": relight.preset_settings(n).to_dict()}
                    for n in relight.preset_names()],
        "custom_presets": list(user_settings.load_custom_presets()),
        # Settings too, not just names: clicking a custom preset
        # must move the Relight sliders/extra tools to that look
        # (built-ins already ship their settings above).
        "custom_preset_settings":
            user_settings.load_custom_presets(),
        "extensions": user_settings.list_extensions(APP_DIR),
        "extension_sync": extension_sync,
        "extension_sync_error": extension_sync_error,
        "models": models_library.library(),
        "pass_models": models_library.pass_model_options(
            profile=settings.get("profile") or "lite",
            choices=settings.get("model_choices") or {}),
        "model_profiles": models_library.profile_readiness(),
        "gpu_deps_missing": models_library.gpu_deps_missing(),
        "disk_usage": models_library.disk_usage(),
        "gpu": _gpu_summary_safe(), "builds": (_gpu_summary_safe().get("builds") or []),
        "devices": devices.device_report(
            settings.get("device") or "auto",
            provider_preference=settings.get("onnx_provider")
            or "auto",
            fp16=settings.get("onnx_fp16") is True, torch_preference=settings.get("torch_device") or "auto"),
        "ffmpeg": __import__("amvfx.ffmpeg_tools",
                             fromlist=["ffmpeg_status"]
                             ).ffmpeg_status(APP_DIR),
        "history": _history_payload()["history"],
        # Truthful security posture for QA/support: never the token
        # itself, just whether this engine requires one.
        "running_jobs": running_jobs(),
        "api_security": {"bind": "127.0.0.1",
                         "token_required": bool(_api_token()),
                         "host_origin_guard": True},
    }


_PASS_NAME_OK = __import__("re").compile(r"^[A-Za-z0-9_-]+$")


def job_frames(job_dir, pass_name="source"):
    import glob
    if not _PASS_NAME_OK.match(str(pass_name)):
        raise ValueError(f"bad pass name {pass_name!r}")
    # Sequence jobs may be PNG/JPEG/TIFF (Output Module) and video
    # jobs have no sequence at all -- the player used to glob only
    # frame_*.png, so a JPEG/TIFF/video job loaded as an empty player
    # even though relight could read it. Prefer the manifest's
    # declared format so stale frames of another format never mix in;
    # fall back to any sequence extension, then to the per-pass movie.
    manifest = {}
    try:
        with open(os.path.join(job_dir, "manifest.json")) as f:
            manifest = json.load(f) or {}
    except Exception:
        manifest = {}
    if not isinstance(manifest, dict):
        manifest = {}  # corrupt/hand-edited manifest: never 500
    exports = manifest.get("exports")
    if not isinstance(exports, dict):
        exports = {}
    exts = [".png", ".jpg", ".jpeg", ".tif", ".tiff"]
    declared = {".png": ".png", "png": ".png", "jpeg": ".jpg",
                ".jpg": ".jpg", "jpg": ".jpg", "tiff": ".tif",
                ".tif": ".tif", "tif": ".tif"}.get(str(
                    exports.get("image_format") or "").lower())
    fmt_name = {".png": "png", ".jpg": "jpeg", ".jpeg": "jpeg",
                ".tif": "tiff", ".tiff": "tiff"}
    mode = str(exports.get("output_mode") or "").lower()
    if mode not in ("sequence", "video", "exr"):
        mode = None  # legacy/corrupt manifest: filesystem fallback
    from .relight import natural_key

    def seq(ext):
        return sorted(glob.glob(os.path.join(
            job_dir, pass_name, "frame_*" + ext)),
            key=lambda p: natural_key(os.path.basename(p)))

    def movie(ext):
        candidate = os.path.join(job_dir, pass_name + ext)
        return candidate if os.path.isfile(candidate) else None

    frames, video, kind, fmt, warning = [], None, "none", None, None
    exr_frames = sorted(glob.glob(os.path.join(
        job_dir, "exr", "frame_*.exr")),
        key=lambda p: natural_key(os.path.basename(p)))
    if mode == "sequence" and declared:
        # Manifest-strict: stale frames of another format must never
        # stand in for the published sequence -- the player would
        # preview frames the relighter does not read.
        frames = seq(declared)
        if frames:
            kind, fmt = "sequence", fmt_name[declared]
        else:
            stale = [e for e in exts if e != declared and seq(e)]
            warning = (
                f"manifest declares a {fmt_name[declared].upper()} "
                f"sequence but no {pass_name}/frame_*{declared} files "
                "are on disk"
                + (f" (stale {stale[0]} frames ignored -- re-generate "
                   "or restore the declared format)" if stale else
                   " -- re-generate the job or check the folder"))
    elif mode == "video":
        container = str(exports.get("video_container") or "").lower()
        if container not in ("mp4", "mov", "mkv", "webm"):
            container = "mp4"
        video = movie("." + container)
        if video:
            kind, fmt = "video", container
        else:
            stale = [e for e in (".mp4", ".mov", ".mkv", ".webm")
                     if e != "." + container and movie(e)]
            warning = (
                f"manifest declares {pass_name}.{container} but it is "
                "not on disk"
                + (f" (stale {pass_name}{stale[0]} ignored -- "
                   "re-generate or restore the declared container)"
                   if stale else
                   " -- re-generate the job or check the folder"))
    elif mode == "exr":
        if exr_frames:
            kind, fmt = "exr", "exr"
            warning = ("multi-layer EXR job: the player cannot scrub "
                       "EXR frames directly, but Anime Relight can "
                       "render it -- or re-generate as a sequence/"
                       "video job to preview frames here")
        else:
            warning = ("manifest declares a multi-layer EXR job but "
                       "no exr/frame_*.exr files are on disk -- "
                       "re-generate the job or check the folder")
    else:
        for ext in exts:
            frames = seq(ext)
            if frames:
                kind, fmt = "sequence", fmt_name[ext]
                break
        if not frames:
            for ext in (".mp4", ".mov", ".mkv", ".webm"):
                video = movie(ext)
                if video:
                    kind, fmt = "video", ext[1:]
                    break
        if not frames and not video and exr_frames:
            kind, fmt = "exr", "exr"
            warning = ("multi-layer EXR job: the player cannot scrub "
                       "EXR frames directly, but Anime Relight can "
                       "render it")
    if kind == "none" and warning is None:
        warning = (f"no {pass_name} sequence, per-pass movie or EXR "
                   "frames found in that folder -- pick a generated "
                   "AMVFX job folder")
    # Effective playback rate (export rate when set), recovered
    # from the fingerprint for pre-v0.185.0 jobs whose manifest
    # fps recorded the source rate; corrupt values fall back to 24
    # inside manifest_fps so player timing never breaks.
    from .pipeline import manifest_fps
    fps = manifest_fps(manifest)
    count = len(frames)
    if kind == "exr":
        count = len(exr_frames)
    if video and not count:
        try:
            raw_count = manifest.get("frames") or 0
            if isinstance(raw_count, bool):
                raise ValueError("bool frames")
            count = max(0, int(raw_count))
        except (TypeError, ValueError, OverflowError):
            count = 0
    passes = manifest.get("passes")
    return {"job_dir": job_dir, "pass": pass_name, "fps": fps,
            "frames": frames, "count": count, "video": video,
            "kind": kind, "format": fmt, "warning": warning,
            # Manifest pass truth for the studio's pass badges;
            # None when the manifest does not say (badge only,
            # never disable on a guess).
            "passes": passes if isinstance(passes, list) and
            all(isinstance(x, str) for x in passes) else None,
            "output_mode": exports.get("output_mode")}


_PREVIEW_CACHE = {}
_PREVIEW_CACHE_LOCK = threading.Lock()


def _preview_passes(job_dir, index, max_width):
    """Decoded+downscaled passes for live preview, cached.

    Dragging the key light used to re-read and re-decode every
    full-res pass PNG and shade at full resolution on every move
    (~13 s/frame measured on a synthetic 1080p all-passes job).
    Cache key includes each pass file's path/mtime/size AND the
    manifest depth polarity, so a regenerated job never previews
    stale passes. Polarity matters on its own: the cached depth
    is flipped by ``internal_depth_frame`` per the manifest, so a
    polarity-only manifest change (depth file untouched) used to
    preview the wrongly-oriented depth forever (v0.310.0)."""
    from . import relight
    import cv2
    sig = [("depth_polarity", relight.job_depth_polarity(job_dir))]
    for name in relight.PASS_NAMES:
        files = relight._seq_files(job_dir, name)
        path = files[min(index, len(files) - 1)] if files else \
            relight._video_path(job_dir, name)
        if path and os.path.isfile(path):
            st = os.stat(path)
            sig.append((name, os.path.abspath(path),
                        st.st_mtime_ns, st.st_size))
    # EXR-only jobs have no sequence/video pass files, so the
    # signature above was empty and a regenerated EXR (same folder,
    # same index) previewed the stale cached passes forever.
    exr_files = relight._exr_files(job_dir)
    if exr_files:
        exr_path = exr_files[min(index, len(exr_files) - 1)]
        if os.path.isfile(exr_path):
            st = os.stat(exr_path)
            sig.append(("exr", os.path.abspath(exr_path),
                        st.st_mtime_ns, st.st_size))
    key = (os.path.abspath(job_dir), index, max_width, tuple(sig))
    with _PREVIEW_CACHE_LOCK:
        hit = _PREVIEW_CACHE.get(key)
    if hit is not None:
        return hit
    source = relight.read_pass_frame(job_dir, "source", index)
    if source is None:
        return None
    h, w = source.shape[:2]
    scale = min(1.0, max_width / float(w)) if max_width else 1.0
    tw, th = max(2, int(round(w * scale))), max(2, int(round(h * scale)))
    def shrink(arr):
        if scale >= 1.0:
            return arr
        return cv2.resize(arr, (tw, th), interpolation=cv2.INTER_AREA)
    passes = {}
    for name in relight.PASS_NAMES:
        if name == "source":
            continue
        arr = relight.read_pass_frame(job_dir, name, index)
        if arr is not None:
            if arr.shape[:2] != source.shape[:2]:
                arr = cv2.resize(arr, (w, h))
            if name == "depth":
                arr = relight.internal_depth_frame(job_dir, arr)
            passes[name] = shrink(arr)
    entry = (shrink(source), passes, scale)
    with _PREVIEW_CACHE_LOCK:
        _PREVIEW_CACHE.clear()
        _PREVIEW_CACHE[key] = entry
    return entry


def relight_frame_preview(body):
    """Relight ONE frame fast for the live player overlay."""
    from . import io_utils, relight
    job_dir = body["job_dir"]
    _refuse_job_folder_busy("preview a relight frame",
                            folders=[job_dir])
    index = _frame_index(body)
    settings = None
    if body.get("settings"):
        settings = relight.RelightSettings.from_dict(body["settings"])
    elif body.get("preset"):
        settings = relight.preset_settings(body["preset"])
    settings = settings or relight.RelightSettings()
    # One frame only: this used to decode every frame of every pass
    # per slider move, so scrubbing a long job re-read the whole job.
    count = relight.pass_frame_count(job_dir, "source")
    requested = index
    index = max(0, min(index, count - 1)) if count else max(0, index)
    # Name a clamped frame like Stage/Looks previews do: asking for
    # frame 99 of a 3-frame job previewed the last frame silently.
    warnings = []
    note = _frame_clamp_warning(requested, index, count)
    if note:
        warnings.append(note)
    # preview_width 0 = full source width (bundle 24 proxy
    # quality "full"); absent keeps the old 720 default.
    raw_width = body.get("preview_width")
    fast_preview = body.get("fast_preview") is True
    try:
        # Drag preview (v0.316.1): downscaled + diffuse-only so
        # light handles track under ~100ms; full on release.
        max_width = (384 if fast_preview else 720) \
            if raw_width is None else int(raw_width)
    except (TypeError, ValueError):
        max_width = 720
    if max_width:
        max_width = max(160, min(3840, max_width))
    started = time.perf_counter()
    cached = _preview_passes(job_dir, index, max_width)
    if cached is None:
        raise RuntimeError("no source frames - generate passes first")
    source, passes, scale = cached
    settings = relight.interpolated_settings(
        settings, index / (count - 1) if count > 1 else 0.0)
    # Light solo (bundle 16) is preview-only: it never enters
    # the saved settings or a render, it only isolates one
    # light's contribution in this frame. Unknown name = named
    # warning + full rig, never a black preview.
    solo = str(body.get("solo_light") or "").strip()
    if solo:
        if any(l.name == solo for l in settings.lights):
            settings = relight.solo_settings(settings, solo)
            warnings.append(
                f"solo preview: only the {solo} light is "
                "contributing (render keeps the full rig)")
        else:
            warnings.append(
                f"solo light {solo!r} is not in the rig; "
                "showing the full rig")
    img, comp = relight.relight_frame(
        source, passes, settings, return_components=True,
        fast_preview=fast_preview)
    out = os.path.join(job_dir, "relit_preview.png")
    # save_png is already atomic via a UNIQUE temp file. The old
    # PID-only temp name was shared by every preview thread on the
    # ThreadingHTTPServer engine: overlapping previews wrote the
    # same temp, the first publish moved it, and the second died
    # with FileNotFoundError (or published the other request's
    # image under its own frame index).
    io_utils.save_png(out, img)
    return {"frame": index, "requested_frame": requested,
            "frame_count": count, "path": out,
            "used_passes": comp["used_passes"],
            "derived": comp["derived"], "warnings": warnings,
            "preview_width": int(source.shape[1]),
            "preview_scale": scale,
            "elapsed_ms": round((time.perf_counter() - started) * 1000),
            "preview_mode": "fast-drag" if fast_preview else "full",
            "settings_warnings": list(settings.adjustments)}


def _all_look_dicts():
    from . import looks, settings as user_settings
    out = [{**look.to_dict(), "custom": False}
           for look in looks.BUILTIN_LOOKS]
    out += [{**value, "custom": True} for value in
            user_settings.load_custom_looks().values()]
    return out


def _preview_dir():
    from . import settings as user_settings
    path = os.path.join(user_settings.user_dir(), "previews")
    os.makedirs(path, exist_ok=True)
    return path


_CLIP_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".webp",
                    ".bmp", ".avif", ".tif", ".tiff"}
_CLIP_VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".webm", ".m4v", ".avi"}


def _preview_width_field(body, default=960):
    raw = body.get("max_width", body.get("preview_width", default))
    if raw is None or raw == "":
        raw = default
    if isinstance(raw, str) and raw.strip().lstrip("+-").isdigit():
        raw = int(raw)
    if isinstance(raw, bool) or not isinstance(raw, (int, float)) \
            or raw != raw or raw in (float("inf"), float("-inf")) \
            or raw != int(raw):
        raise ValueError(
            f"bad max_width {raw!r} - use 0 for full width or a "
            "whole number of pixels between 160 and 3840")
    raw = int(raw)
    if raw != 0 and not 160 <= raw <= 3840:
        raise ValueError(
            f"max_width {raw} is outside 160-3840 (0 = full width)")
    return raw


def clip_frame(body):
    """G1: extract one still frame from an arbitrary clip/image.

    This is the never-empty-preview guarantee: a ProRes/HEVC/alpha
    .mov Chromium cannot decode still shows an engine-extracted
    frame (same OpenCV decode Generate uses, so preview truth =
    generate truth), cached under the previews dir keyed by
    path+mtime+size+frame+width. Undecodable files raise a named
    error -- the shell shows it in the preview area, never black.
    """
    from . import io_utils
    path = body.get("path")
    if not path or not isinstance(path, str):
        raise KeyError("path")
    if os.path.isdir(path):
        raise ValueError(
            f"{path!r} is a folder, not a clip - pick a video or "
            "image file (for a generated job, open the job folder "
            "instead)")
    if not os.path.isfile(path):
        raise ValueError(f"clip not found: {path}")
    parent = os.path.dirname(os.path.abspath(path))
    if os.path.basename(parent) in _PASS_SUBDIRS and os.path.isfile(
            os.path.join(os.path.dirname(parent), "manifest.json")):
        raise ValueError(
            f"{path!r} is a generated pass frame inside a job "
            "folder - open the job folder so every studio sees the "
            "whole job, not one pass file")
    requested = _frame_index(body)
    max_width = _preview_width_field(body, default=960)
    ext = os.path.splitext(path)[1].lower()
    if ext not in _CLIP_IMAGE_EXTS | _CLIP_VIDEO_EXTS:
        raise ValueError(
            f"unsupported clip type {ext or '(no extension)'!r} - "
            "AMVFX previews mp4/mov/mkv/webm/m4v/avi video and "
            "png/jpg/gif/webp/bmp/avif/tif images")
    stat = os.stat(path)
    digest = hashlib.sha256(
        f"{os.path.abspath(path)}|{stat.st_mtime_ns}|{stat.st_size}"
        f"|{requested}|{max_width}".encode()).hexdigest()[:24]
    frame_path = os.path.join(
        _preview_dir(), f"clip_frame_{digest}.png")
    cached = os.path.isfile(frame_path)
    warnings = []

    if ext in _CLIP_IMAGE_EXTS:
        info = io_utils.probe_image(path)
        clamped = 0
        if requested != 0:
            warnings.append(
                f"frame index {requested} requested from a still "
                "image; showing its only frame (index 0)")
        if not cached:
            rgb, alpha = io_utils.load_image_rgba(
                path, max_width=max_width)
            if info["has_alpha"]:
                import numpy as np
                io_utils.save_png_rgba(
                    frame_path,
                    np.dstack([rgb, alpha]).astype(np.float32))
            else:
                io_utils.save_png(frame_path, rgb)
        return {"path": path, "frame_path": frame_path,
                "frame": clamped, "requested_frame": requested,
                "frame_count": 1, "fps": None,
                "width": info["width"], "height": info["height"],
                "kind": "image", "has_alpha": bool(info["has_alpha"]),
                "cached": cached, "warnings": warnings}

    import cv2
    cap = cv2.VideoCapture(path)
    if not cap.isOpened():
        cap.release()
        raise ValueError(
            f"could not decode {os.path.basename(path)} - the "
            "codec inside this file is not one AMVFX can read. "
            "Re-export it as H.264 MP4 or ProRes MOV from your "
            "editor, then pick that file")
    try:
        try:
            count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        except Exception:
            count = 0
        fps, fps_fallback = io_utils.sane_fps(
            cap.get(cv2.CAP_PROP_FPS))
        if fps_fallback:
            warnings.append(
                "the file does not report a usable frame rate; "
                f"preview timing assumes {fps:g} fps")
        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
        clamped = requested
        if count > 0:
            clamped = max(0, min(requested, count - 1))
            warn = _frame_clamp_warning(requested, clamped, count)
            if warn:
                warnings.append(warn)
        else:
            clamped = max(0, requested)
        if not cached:
            # Sequential decode (exact on keyframe-seek codecs,
            # like extract_frames); keep the last decoded frame so
            # a container that over-promises its frame count still
            # previews its real last frame, named.
            frame = None
            idx = 0
            while idx <= clamped:
                ok, bgr = cap.read()
                if not ok or bgr is None:
                    break
                frame = bgr
                idx += 1
            if frame is None:
                raise ValueError(
                    f"could not decode any frame from "
                    f"{os.path.basename(path)} - the file may be "
                    "truncated or use an unsupported codec. "
                    "Re-export it as H.264 MP4 or ProRes MOV and "
                    "pick that file")
            decoded = idx - 1
            if decoded != clamped:
                warnings.append(
                    "the container reports "
                    f"{count or 'an unknown number of'} frames but "
                    f"decoding stopped at frame {decoded}; "
                    "showing that frame")
                clamped = decoded
            if not width or not height:
                height, width = frame.shape[:2]
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB) \
                .astype("float32") / 255.0
            target = io_utils.scaled_dimensions(
                rgb.shape[1], rgb.shape[0], max_width)
            if target != (rgb.shape[1], rgb.shape[0]):
                rgb = cv2.resize(rgb, target,
                                 interpolation=cv2.INTER_AREA)
            io_utils.save_png(frame_path, rgb)
    finally:
        cap.release()
    fidelity = io_utils.probe_video_fidelity(path)
    if fidelity.get("has_alpha"):
        warnings.append(
            "this clip carries an alpha channel; the preview "
            "still is colour-only, Generate keeps the matte as "
            "the alpha pass when alpha source is Input/Auto")
    return {"path": path, "frame_path": frame_path,
            "frame": clamped, "requested_frame": requested,
            "frame_count": count or None, "fps": float(fps),
            "width": width or None, "height": height or None,
            "kind": "video",
            "has_alpha": bool(fidelity.get("has_alpha")),
            "cached": cached, "warnings": warnings}


def job_info(job_dir):
    """G2: one-call job summary for opening a job in any studio."""
    from .pipeline import ALL_PASSES, manifest_fps
    if not job_dir or not isinstance(job_dir, str):
        raise KeyError("job_dir")
    if not os.path.isdir(job_dir):
        raise ValueError(f"job folder not found: {job_dir}")
    warnings = []
    manifest = {}
    manifest_path = os.path.join(job_dir, "manifest.json")
    if os.path.isfile(manifest_path):
        try:
            with open(manifest_path) as f:
                manifest = json.load(f) or {}
        except Exception as exc:
            warnings.append(
                f"manifest.json could not be read ({exc}); pass "
                "presence below is from the files on disk")
            manifest = {}
    else:
        warnings.append(
            "no manifest.json in this folder - it may not be an "
            "AMVFX job folder; pass presence is from disk only")
    if not isinstance(manifest, dict):
        manifest = {}
    declared = manifest.get("passes")
    declared = [p for p in declared if p in ALL_PASSES] \
        if isinstance(declared, list) else []
    present = []
    for name in ALL_PASSES:
        seq_dir = os.path.join(job_dir, name)
        has_seq = os.path.isdir(seq_dir) and any(
            fn.startswith("frame_") for fn in os.listdir(seq_dir))
        has_movie = any(os.path.isfile(
            os.path.join(job_dir, name + ext))
            for ext in (".mp4", ".mov", ".mkv", ".webm"))
        if has_seq or has_movie:
            present.append(name)
    if not present and os.path.isdir(os.path.join(job_dir, "exr")):
        present = list(declared)
        warnings.append(
            "multi-layer EXR job: passes live in exr/ and cannot "
            "be scrubbed as frames; relight can render it")
    missing = [p for p in ALL_PASSES if p not in present]
    for name in declared:
        if name not in present:
            warnings.append(
                f"manifest declares the {name} pass but no "
                f"{name} frames/movie are on disk")
    frames_info = job_frames(job_dir, "source")
    if frames_info.get("warning"):
        warnings.append(frames_info["warning"])
    exports = manifest.get("exports") \
        if isinstance(manifest.get("exports"), dict) else {}
    width = height = None
    for key_w, key_h in (("width", "height"),
                         ("output_width", "output_height")):
        if isinstance(manifest.get(key_w), int) \
                and isinstance(manifest.get(key_h), int):
            width, height = manifest[key_w], manifest[key_h]
            break
    if width is None:
        res = manifest.get("resolution") or \
            manifest.get("output_resolution")
        if isinstance(res, (list, tuple)) and len(res) == 2:
            width, height = res
    scene_cuts = manifest.get("scene_cuts")
    return {"job_dir": job_dir,
            "name": os.path.basename(
                os.path.abspath(job_dir)) or job_dir,
            "passes": present,
            "declared_passes": declared,
            "missing_passes": missing,
            "frames": frames_info.get("count") or
            manifest.get("frames") or 0,
            "fps": manifest_fps(manifest),
            "width": width, "height": height,
            "output_mode": exports.get("output_mode"),
            "scene_cuts": scene_cuts if isinstance(
                scene_cuts, list) else [],
            "source_kind": frames_info.get("kind"),
            "warnings": warnings}


def timeline_frame(body):
    """G4: truthful Timeline composite at the playhead, wrapping
    timeline.render_timeline_frame (previously engine-internal)."""
    from . import io_utils
    from . import timeline as timeline_mod
    tl = body.get("timeline")
    if not isinstance(tl, dict):
        raise ValueError("timeline must be a timeline object")
    requested = _frame_index(body)
    preview_width = _preview_width_field(body, default=960)
    total = tl.get("frames")
    total = int(total) if isinstance(total, int) \
        and not isinstance(total, bool) and total > 0 else None
    clamped = requested
    warnings = []
    if total:
        clamped = max(0, min(requested, total - 1))
        warn = _frame_clamp_warning(requested, clamped, total)
        if warn:
            warnings.append(warn)
    else:
        clamped = max(0, requested)
    notes = []
    image = timeline_mod.render_timeline_frame(
        tl, clamped, job_dir=body.get("job_dir") or None,
        notes=notes)
    warnings.extend(notes)
    if preview_width and image.shape[1] > preview_width:
        import cv2
        target = io_utils.scaled_dimensions(
            image.shape[1], image.shape[0], preview_width)
        image = cv2.resize(image, target,
                           interpolation=cv2.INTER_AREA)
    digest = hashlib.sha256(json.dumps(
        {"timeline": tl, "frame": clamped,
         "preview_width": preview_width},
        sort_keys=True, default=str).encode()).hexdigest()[:24]
    path = os.path.join(_preview_dir(),
                        f"timeline_frame_{digest}.png")
    io_utils.save_png(path, image)
    return {"path": path, "frame": clamped,
            "requested_frame": requested,
            "frame_count": total, "warnings": warnings}


def _frame_index(body):
    raw = body.get("frame")
    if raw is None or raw == "":
        return 0
    if isinstance(raw, str) and raw.strip().lstrip("+-").isdigit():
        raw = int(raw)  # query-string / form values arrive as text
    if isinstance(raw, bool) or not isinstance(raw, (int, float)) \
            or raw != raw or raw in (float("inf"), float("-inf")) \
            or raw != int(raw):
        raise ValueError(
            f"bad frame index {raw!r} - use a whole frame number")
    return int(raw)


def _job_pass_frame(job_dir, name, index):
    """(frame, clamped_index, count) for one pass of a generated job,
    sequence or video mode alike; frame None when the pass is absent."""
    from . import relight
    count = relight.pass_frame_count(job_dir, name)
    clamped = max(0, min(index, count - 1)) if count else max(0, index)
    return relight.read_pass_frame(job_dir, name, clamped), clamped, count


def _frame_clamp_warning(requested, clamped, count):
    """Naming a clamped frame instead of silently showing another:
    asking Stage/Looks for frame 99 of a 3-frame job used to preview
    the last frame with nothing saying it was not frame 99."""
    if requested == clamped:
        return None
    return (f"frame index {requested} is outside this job's "
            f"{count} frame(s); showing frame index {clamped}")


_PASS_SUBDIRS = ("source", "alpha", "depth", "normal", "basecolor",
                 "roughness", "metallic", "specular", "ao", "exr",
                 "relit")


def _refuse_write_into_passes(what, job_dirs, write_paths):
    """Refuse an export that would overwrite a job's pass files.

    Looks-apply with a job folder only same-file-checked the still
    image path, so out=<job>/source/frame_0000.png silently
    destroyed the source pass (and Stage could do the same); the
    busy guard only fires while a Generate is running. Exports at
    the job root (the look_frame_*.png default) stay allowed."""
    roots = [_norm_path(d) for d in job_dirs if d]
    for raw in write_paths:
        if not raw or not isinstance(raw, str):
            continue
        target = _norm_path(raw)
        for root in roots:
            for sub in _PASS_SUBDIRS:
                if target == root + os.sep + sub or target.startswith(
                        root + os.sep + sub + os.sep):
                    raise ValueError(
                        f"{what} output {raw!r} is inside the job's "
                        f"{sub}/ pass folder -- refusing to overwrite "
                        "generated passes; choose a path outside the "
                        "pass folders (the job folder root is fine)")


def _is_job_dir(path):
    return bool(path) and os.path.isdir(str(path))



def looks_previews(body):
    """Film-strip previews: every built-in + custom look rendered on
    the user's own image (downscaled), one PNG each."""
    from . import io_utils, looks, settings as user_settings
    image_path = body.get("job_dir") or body.get("image")
    if not image_path:
        raise KeyError("image")
    if _is_job_dir(image_path):
        _refuse_job_folder_busy("preview looks on this job",
                                folders=[image_path])
    frame_info = None
    warnings = []
    if _is_job_dir(image_path):
        # A generated job (sequence OR video mode) instead of a still:
        # preview looks on that job frame. Before this, pasting a job
        # folder failed with "Could not read image" even though the
        # passes were right there.
        requested = _frame_index(body)
        image, clamped, count = _job_pass_frame(
            image_path, "source", requested)
        if image is None:
            raise RuntimeError(
                f"no source frames in job {image_path} - generate "
                "passes first, or pick a still image")
        note = _frame_clamp_warning(requested, clamped, count)
        if note:
            warnings.append(note)
        if image.shape[1] > 480:
            import cv2
            image = cv2.resize(
                image, io_utils.scaled_dimensions(
                    image.shape[1], image.shape[0], 480),
                interpolation=cv2.INTER_AREA)
        frame_info = {"job_dir": image_path, "frame": clamped,
                      "frame_count": count}
    else:
        image = io_utils.load_image(image_path, max_width=480)
    out_dir = _preview_dir()
    previews = []
    for entry in _all_look_dicts():
        look = looks.Look.from_dict(entry)
        # Sanitizing alone collides: custom looks "Warm!" and "Warm?"
        # (or emoji-only names) mapped to one file, so the later look
        # overwrote the earlier thumbnail and both strip entries
        # showed the same image. A short digest of the exact name +
        # custom flag keeps every preview distinct and bounded, on
        # Windows filename rules too (ASCII-only stem).
        safe = "".join(c if c.isascii() and (c.isalnum() or c in "-_")
                       else "_" for c in look.name).strip("_")[:48] \
            or "look"
        digest = hashlib.sha1(
            f"{'custom' if entry['custom'] else 'builtin'}"
            f"\0{look.name}".encode("utf-8")).hexdigest()[:8]
        out = os.path.join(out_dir, f"look_{safe}-{digest}.png")
        io_utils.save_png(out, looks.apply_look(image, look))
        previews.append({"name": look.name, "custom": entry["custom"],
                         "path": out, "look": entry})
    # Previews of deleted/renamed looks (and pre-digest filenames)
    # lingered forever in the previews folder; prune only our own
    # look_*.png files that this render did not just produce.
    current = {os.path.basename(p["path"]) for p in previews}
    pruned = 0
    for fn in os.listdir(out_dir):
        if fn.startswith("look_") and fn.endswith(".png") \
                and fn not in current:
            try:
                os.remove(os.path.join(out_dir, fn))
                pruned += 1
            except OSError:
                pass  # a locked stale preview must not fail the strip
    return {"image": image_path, "previews": previews,
            "frame_info": frame_info, "warnings": warnings,
            "preview_count": len(previews),
            "custom_count": sum(1 for p in previews if p["custom"]),
            "pruned_previews": pruned}


def _stage_alpha_1024(job_dir, frame, char, warnings):
    """Upgrade a job's 512 alpha to BiRefNet 1024 for staging
    (John 2026-12-20: stage alpha quality 1024 by default).
    Only when the job manifest records a 512 alpha; cached by
    character content; honest fallback (None + warning) if the
    model is unavailable. Returns (alpha_or_None, info_dict)."""
    import hashlib as _hashlib
    info = {"requested": 1024, "used": None, "upgraded": False}
    manifest = {}
    try:
        with open(os.path.join(job_dir, "manifest.json")) as fh:
            manifest = json.load(fh)
    except (OSError, ValueError):
        pass
    request = manifest.get("request") or {}
    alpha_size = request.get("alpha_size") or manifest.get("alpha_size")
    if alpha_size is None and request.get("alpha_quality") is False:
        alpha_size = 512
    if alpha_size is None:
        info["used"] = "job alpha (size not recorded)"
        return None, info
    if int(alpha_size) >= 1024:
        info["used"] = 1024
        return None, info
    # Content-keyed (v0.310.0): the old job-folder+frame+shape key
    # staged the PREVIOUS clip's 1024 alpha when a job was
    # regenerated in the same folder with a different character of
    # the same dimensions. The alpha is a pure function of the
    # character pixels, so digest those (dtype+shape+bytes).
    import numpy as _np
    char_arr = _np.ascontiguousarray(char)
    key = _hashlib.sha256(
        f"{char_arr.dtype}|{char_arr.shape}|".encode()
        + char_arr.tobytes()).hexdigest()[:20]
    cache = os.path.join(_preview_dir(), f"stage_alpha1024_{key}.png")
    from . import io_utils
    if os.path.isfile(cache):
        try:
            alpha = io_utils.load_image(cache)[:, :, 0]
            if alpha.shape == char.shape[:2]:
                info.update(used=1024, upgraded=True, cached=True)
                warnings.append(
                    f"stage alpha upgraded {alpha_size} -> 1024 "
                    "(BiRefNet quality, cached) for sharper "
                    "character edges")
                return alpha, info
        except Exception:
            pass
    try:
        from . import backends
        model = backends.BiRefNetOnnx(quality=True)
        alpha = model.alpha(char)
    except Exception as exc:
        warnings.append(
            f"alpha 1024 upgrade unavailable ({exc}); staging with "
            f"the job's {alpha_size} alpha - install the BiRefNet "
            "1024 model in Models for sharper stage edges")
        info["used"] = int(alpha_size)
        return None, info
    try:
        io_utils.save_png(cache, alpha)
    except Exception:
        pass
    warnings.append(
        f"stage alpha upgraded {alpha_size} -> 1024 (BiRefNet "
        "quality) for sharper character edges")
    info.update(used=1024, upgraded=True, cached=False)
    return alpha, info


def _load_extra_stage_character(spec, frame, warnings, label):
    """One additional staged character (bundle 17): an RGBA
    image or a generated job folder (source+alpha+depth of the
    stage frame). Returns (char, alpha, depth_or_None)."""
    from . import character_stage, io_utils
    import numpy as np
    path = str(spec.get("character") or
               spec.get("job_dir") or "").strip()
    if not path:
        raise ValueError(
            f"{label} needs a character image or job folder")
    if _is_job_dir(path):
        char, clamped, _count = _job_pass_frame(
            path, "source", frame)
        if char is None:
            raise RuntimeError(
                f"{label}: no source frames in job {path}")
        alpha_arr, _, _ = _job_pass_frame(path, "alpha", clamped)
        if alpha_arr is None:
            alpha = np.ones(char.shape[:2], np.float32)
            warnings.append(
                f"{label}: job has no alpha pass - treated as "
                "fully opaque")
        else:
            alpha = alpha_arr[:, :, 0]
            if alpha.shape != char.shape[:2]:
                alpha = character_stage._resize_bilinear(
                    alpha, char.shape[0], char.shape[1])
        depth = None
        depth_arr, _, _ = _job_pass_frame(path, "depth", clamped)
        if depth_arr is not None:
            from . import relight as _relight_depth
            depth = _relight_depth.internal_depth_frame(
                path, depth_arr)[:, :, 0]
            if depth.shape != char.shape[:2]:
                depth = character_stage._resize_bilinear(
                    depth, char.shape[0], char.shape[1])
        return char, alpha, depth
    char, alpha = io_utils.load_image_rgba(path)
    return char, alpha, None


def stage_preview(body):
    """Character Stage composite preview (WIP track): character +
    plate -> auto shadow, plate-matched rim, aspect-preserving
    placement; optional finishing look. ``characters`` adds
    more placed characters (bundle 17 multi-character staging):
    each {character|job_dir, name, scale, center_x, bottom_y,
    depth_order}; the primary character takes ``depth_order``
    too. Smaller depth_order = farther back (drawn first)."""
    from . import character_stage, io_utils, looks
    from . import settings as user_settings
    import numpy as np
    # Empty character/plate used to fail as "Could not read
    # image: " with no field named.
    if not str(body.get("character") or "").strip() and \
            not str(body.get("job_dir") or "").strip():
        raise ValueError("stage needs a character image or job "
                         "folder -- pick one first")
    if not str(body.get("plate") or "").strip() and \
            not str(body.get("plate_job_dir") or "").strip():
        raise ValueError("stage needs a plate image -- pick one "
                         "first")
    extras = body.get("characters") or []
    if not isinstance(extras, list) or \
            not all(isinstance(e, dict) for e in extras):
        raise ValueError(
            "characters must be a list of character objects")
    if len(extras) > 11:
        raise ValueError(
            f"{len(extras) + 1} characters is over the "
            "12-character stage limit")
    for i, spec in enumerate(extras):
        if not str(spec.get("character") or
                   spec.get("job_dir") or "").strip():
            raise ValueError(
                f"character {i + 2} needs a character image "
                "or job folder -- pick one or remove the row")
    if body.get("out"):
        _refuse_same_file(
            body["out"],
            [("character", body.get("character"))]
            + [(f"character {i + 2}",
                spec.get("character") or spec.get("job_dir"))
               for i, spec in enumerate(extras)]
            + [
             ("plate", body.get("plate")),
             ("alpha", body.get("alpha")),
             ("depth", body.get("depth")),
             ("shadow preview",
              os.path.join(_preview_dir(), "stage_shadow.png")),
             ("plate preview",
              os.path.join(_preview_dir(), "stage_plate.png"))],
            "stage")
    _refuse_write_into_passes(
        "stage",
        [p for p in (body.get("job_dir"), body.get("character"),
                     body.get("plate_job_dir"), body.get("plate"))
         if _is_job_dir(p)],
        [body.get("out")])
    _refuse_job_folder_busy(
        "composite this stage preview",
        folders=[p for p in (body.get("job_dir"),
                             body.get("character"),
                             body.get("plate_job_dir"),
                             body.get("plate"))
                 if _is_job_dir(p)],
        write_paths=[body.get("out")])
    warnings = []
    frame_info = None
    job_dir = body.get("job_dir") or (
        body.get("character") if _is_job_dir(body.get("character"))
        else None)
    depth = None
    if job_dir:
        # Character from a generated job: source + alpha + depth
        # passes of ONE frame, sequence or video mode. Stage used to
        # accept still files only, so a video-mode job (no PNG
        # folders) could not be staged at all and its alpha/depth
        # passes were never picked up automatically.
        index = _frame_index(body)
        char, clamped, count = _job_pass_frame(job_dir, "source", index)
        if char is None:
            raise RuntimeError(
                f"no source frames in job {job_dir} - generate "
                "passes first, or pick a character image")
        note = _frame_clamp_warning(index, clamped, count)
        if note:
            warnings.append(note)
        alpha_arr, _, _ = _job_pass_frame(job_dir, "alpha", clamped)
        if alpha_arr is None:
            alpha = np.ones(char.shape[:2], np.float32)
            warnings.append(
                "job has no alpha pass - character treated as fully "
                "opaque; generate the alpha pass for a cut-out")
            alpha_from = None
        else:
            alpha = alpha_arr[:, :, 0]
            alpha_from = "alpha pass"
            if alpha.shape != char.shape[:2]:
                # Passes generated at a different size than the source
                # (hand-assembled / partial job) used to hard-fail
                # staging with a shape mismatch; resample like an
                # explicit alpha file and say so.
                warnings.append(
                    f"alpha pass is {alpha.shape[1]}x{alpha.shape[0]} "
                    f"but the source frame is {char.shape[1]}x"
                    f"{char.shape[0]} - alpha resampled to match; "
                    "regenerate the job for exact alignment")
                alpha = character_stage._resize_bilinear(
                    alpha, char.shape[0], char.shape[1])
        depth_arr, _, _ = _job_pass_frame(job_dir, "depth", clamped)
        if depth_arr is not None:
            # Stage placement/shadow read internal 1=near depth; a
            # near-black export flips back (manifest polarity).
            from . import relight as _relight_depth
            depth = _relight_depth.internal_depth_frame(
                job_dir, depth_arr)[:, :, 0]
            if depth.shape != char.shape[:2]:
                warnings.append(
                    f"depth pass is {depth.shape[1]}x{depth.shape[0]} "
                    f"but the source frame is {char.shape[1]}x"
                    f"{char.shape[0]} - depth resampled to match; "
                    "regenerate the job for exact alignment")
                depth = character_stage._resize_bilinear(
                    depth, char.shape[0], char.shape[1])
        alpha_quality = body.get("alpha_quality", 1024)
        if str(alpha_quality) not in ("512", "1024"):
            raise ValueError(
                "alpha_quality must be 512 or 1024, "
                f"got {alpha_quality!r}")
        alpha_info = {"requested": int(alpha_quality),
                      "used": None, "upgraded": False}
        if int(alpha_quality) == 1024 and alpha_from:
            upgraded, alpha_info = _stage_alpha_1024(
                job_dir, clamped, char, warnings)
            if upgraded is not None:
                alpha = upgraded
                alpha_from = "alpha pass upgraded to 1024"
        frame_info = {"job_dir": job_dir, "frame": clamped,
                      "frame_count": count, "alpha_from": alpha_from,
                      "alpha_quality": alpha_info,
                      "depth_from": "depth pass" if depth is not None
                      else None}
    else:
        char, alpha = io_utils.load_image_rgba(body["character"])
    plate_job = body.get("plate_job_dir") or (
        body.get("plate") if _is_job_dir(body.get("plate")) else None)
    if plate_job:
        plate, plate_clamped, plate_count = _job_pass_frame(
            plate_job, "source",
            _frame_index({"frame": body.get("plate_frame",
                                            body.get("frame"))}))
        if plate is None:
            raise RuntimeError(
                f"no source frames in plate job {plate_job}")
        if plate.shape[1] > 1280:
            import cv2
            plate = cv2.resize(
                plate, io_utils.scaled_dimensions(
                    plate.shape[1], plate.shape[0], 1280),
                interpolation=cv2.INTER_AREA)
        if frame_info is not None:
            frame_info["plate_job_dir"] = plate_job
            frame_info["plate_frame"] = plate_clamped
            frame_info["plate_frame_count"] = plate_count
    else:
        plate = io_utils.load_image(body["plate"], max_width=1280)
    if body.get("alpha"):
        alpha = io_utils.load_image(body["alpha"])[:, :, 0]
        if alpha.shape != char.shape[:2]:
            alpha = character_stage._resize_bilinear(
                alpha, char.shape[0], char.shape[1])
    depth_value = body.get("depth_value")
    if body.get("depth"):
        depth = io_utils.load_image(body["depth"])[:, :, 0]
        if depth.shape != char.shape[:2]:
            depth = character_stage._resize_bilinear(
                depth, char.shape[0], char.shape[1])
        if depth_value is None and alpha.sum() > 0:
            depth_value = float((depth * alpha).sum() / alpha.sum())
    placed = character_stage.place_character(
        char, alpha, plate.shape[:2],
        scale=body.get("scale"), center_x=body.get("center_x", 0.5),
        bottom_y=body.get("bottom_y", 1.0), depth_value=depth_value)
    visible = placed["placement"]["visible_fraction"]
    if visible == 0.0:
        warnings.append(
            "character is placed entirely off the plate - the preview "
            "shows the plate only; move center_x/bottom_y or reduce "
            "scale")
    elif visible < 0.25:
        warnings.append(
            f"only {visible:.0%} of the character is on the plate - "
            "the rest is clipped; move center_x/bottom_y or reduce "
            "scale if that is not intended")
    placed_depth = None
    if depth is not None:
        # Re-place the depth map in the same box as the character.
        box = placed["placement"]["box"]
        canvas = character_stage.place_character(
            depth[:, :, None].repeat(3, axis=2), alpha, plate.shape[:2],
            scale=placed["placement"]["scale"],
            center_x=placed["placement"]["center_x"],
            bottom_y=placed["placement"]["bottom_y"],
            premultiply=False)
        assert canvas["placement"]["box"] == box
        placed_depth = canvas["rgb"][:, :, 0]
    light_position = body.get("light_position")
    if light_position is None and any(
            k in body for k in ("light_x", "light_y", "light_z")):
        light_position = [body.get("light_x", 0.55),
                          body.get("light_y", 1.35),
                          body.get("light_z", 0.65)]
    shadow_kw = {
        "shadow_length": body.get("shadow_length", 1.0),
        "shadow_direction": body.get("shadow_direction", 0.0),
        "shadow_contact": body.get("shadow_contact", 1.0),
        "shadow_floor": body.get("shadow_floor", 0.0),
        "shadow_color": body.get("shadow_color") or None,
        "rig_light": body.get("rig_light")
        if isinstance(body.get("rig_light"), dict) else None,
    }
    characters_info = None
    if extras:
        # Multi-character staging: primary + extras placed on
        # the same plate, drawn back-to-front by depth_order.
        staged = [{
            "name": str(body.get("name") or "Character 1"),
            "rgb": placed["rgb"], "alpha": placed["alpha"],
            "depth": placed_depth,
            "depth_order": body.get("depth_order", 0),
            "placement": placed["placement"]}]
        extra_adjustments = []
        for i, spec in enumerate(extras):
            label = str(spec.get("name")
                        or f"Character {i + 2}")
            echar, ealpha, edepth = \
                _load_extra_stage_character(
                    spec, _frame_index(body), warnings, label)
            eplaced = character_stage.place_character(
                echar, ealpha, plate.shape[:2],
                scale=spec.get("scale"),
                center_x=spec.get("center_x", 0.5),
                bottom_y=spec.get("bottom_y", 1.0))
            evisible = eplaced["placement"]["visible_fraction"]
            if evisible == 0.0:
                warnings.append(
                    f"{label} is placed entirely off the "
                    "plate; move its centre X / feet Y or "
                    "reduce scale")
            elif evisible < 0.25:
                warnings.append(
                    f"only {evisible:.0%} of {label} is on "
                    "the plate - the rest is clipped")
            extra_adjustments += [
                f"{label}: {a}" for a in
                eplaced["placement"].get("adjustments") or []]
            eplaced_depth = None
            if edepth is not None:
                ecanvas = character_stage.place_character(
                    edepth[:, :, None].repeat(3, axis=2),
                    ealpha, plate.shape[:2],
                    scale=eplaced["placement"]["scale"],
                    center_x=eplaced["placement"]["center_x"],
                    bottom_y=eplaced["placement"]["bottom_y"],
                    premultiply=False)
                eplaced_depth = ecanvas["rgb"][:, :, 0]
            staged.append({
                "name": label, "rgb": eplaced["rgb"],
                "alpha": eplaced["alpha"],
                "depth": eplaced_depth,
                "depth_order": spec.get("depth_order", i + 1),
                "placement": eplaced["placement"]})
        result = character_stage.composite_multi(
            staged, plate,
            shadow_opacity=body.get("shadow_opacity", 0.55),
            shadow_softness=body.get("shadow_softness", 6),
            rim_strength=body.get("rim_strength", 0.8),
            options=body.get("stage_options"),
            light_position=light_position, **shadow_kw)
        result["adjustments"] = extra_adjustments + list(
            result.get("adjustments") or [])
        characters_info = [
            {**draw,
             "placement": staged[draw["index"]]["placement"]}
            for draw in result["draw_order"]]
    else:
        result = character_stage.composite(
            placed["rgb"], placed["alpha"], plate,
            depth=placed_depth,
            shadow_opacity=body.get("shadow_opacity", 0.55),
            shadow_softness=body.get("shadow_softness", 6),
            rim_strength=body.get("rim_strength", 0.8),
            options=body.get("stage_options"),
            light_position=light_position, **shadow_kw)
    image = result["image"]
    # Out-of-range stage numbers clamp in the engine; say so in
    # the status line (renderer shows warnings) instead of
    # silently compositing with different values than asked.
    adjustments = (list(placed["placement"].get("adjustments") or [])
                   + list(result.get("adjustments") or []))
    if body.get("look"):
        look = user_settings.find_look(body["look"])
        adjustments += list(look.adjustments)
        image = looks.apply_look(image, look)
    if adjustments:
        warnings = [f"settings adjusted: {a}" for a in adjustments] \
            + warnings
    out = body.get("out") or os.path.join(_preview_dir(),
                                          "stage_preview.png")
    io_utils.save_png(out, image)
    shadow_out = os.path.join(_preview_dir(), "stage_shadow.png")
    io_utils.save_png(shadow_out, result["shadow"])
    # Before frame for the Stage before/after compare: the plate
    # exactly as composited on (job frame / 1280px cap applied),
    # so the split lines up pixel for pixel with the composite.
    plate_out = os.path.join(_preview_dir(), "stage_plate.png")
    io_utils.save_png(plate_out, plate)
    return {"path": out, "shadow_path": shadow_out,
            "plate_path": plate_out,
            "plate_sample": result["plate_sample"],
            "placement": placed["placement"],
            "light": result.get("light"),
            "frame_info": frame_info, "warnings": warnings,
            "characters": characters_info,
            "look": body.get("look") or None}



def gallery_stills(body):
    """Gallery stills library (bundle 15): grab renders a FRESH
    frame through the same preview paths the studios use (CC
    stack apply / relight frame), then copies it into the
    library -- never a stale preview file the next slider move
    would overwrite. List/delete ride the validated index."""
    from . import gallery
    action = body.get("action") or "list"
    if action == "list":
        stills, warnings = gallery.list_stills()
        return {"stills": stills, "warnings": warnings}
    if action == "delete":
        if not gallery.delete_still(body.get("id")):
            raise ValueError("that still is not in the library "
                             "(already deleted?)")
        stills, warnings = gallery.list_stills()
        return {"stills": stills, "warnings": warnings,
                "deleted": body.get("id")}
    if action != "grab":
        raise ValueError("gallery action must be grab, list or "
                         "delete")
    source = body.get("source") or "cc"
    if not body.get("job_dir"):
        raise ValueError("pick a job folder first -- a still "
                         "grabs its frame")
    if source == "cc":
        status, result = _handle("POST", "/api/effects/apply", {
            "job_dir": body["job_dir"],
            "frame": body.get("frame", 0),
            "stack": body.get("stack") or []})
        if status != 200 or not result.get("path"):
            raise RuntimeError(result.get("error")
                               or "preview render failed")
        image_path = result["path"]
        layers = len(body.get("stack") or [])
    elif source == "relight":
        result = relight_frame_preview({
            "job_dir": body["job_dir"],
            "frame": body.get("frame", 0),
            "settings": body.get("settings"),
            "preset": body.get("preset"),
            "preview_width": 1280})
        image_path = result["path"]
        layers = None
    else:
        raise ValueError(f"still source must be cc or relight, "
                         f"not {source!r}")
    still = gallery.save_still(
        image_path, name=body.get("name"), source=source,
        job_dir=body["job_dir"], frame=body.get("frame", 0),
        layers=layers)
    stills, warnings = gallery.list_stills()
    return {"still": still, "stills": stills,
            "warnings": warnings}


def shot_match(body):
    """Shot matching estimate (bundle 16): render the current
    chain WITHOUT any previous shot-match layers (the renderer
    strips them and sends that base stack), measure it against
    a gallery still, and return editable exposure/balance layer
    params at the requested strength. Named an estimate in the
    payload, the layer names and the UI -- it matches overall
    colour statistics, not objects."""
    from . import gallery, io_utils, shot_match as _match
    still = gallery.get_still(body.get("still_id"))
    if still is None:
        raise ValueError("that still is not in the library "
                         "(already deleted?)")
    if not body.get("job_dir"):
        raise ValueError("pick a job folder first -- shot match "
                         "measures its graded frame")
    status, result = _handle("POST", "/api/effects/apply", {
        "job_dir": body["job_dir"],
        "frame": body.get("frame", 0),
        "stack": body.get("stack") or []})
    if status != 200 or not result.get("path"):
        raise RuntimeError(result.get("error")
                           or "preview render failed")
    graded = io_utils.load_image(result["path"], max_width=640)
    reference = io_utils.load_image(still["path"], max_width=640)
    estimate = _match.estimate_match(
        graded, reference, strength=body.get("strength", 1.0))
    return {"still": {k: still[k] for k in
                      ("id", "name", "source", "frame")},
            **estimate}


def handle(method, path, body=None):
    """Pure request handler (testable without a socket). A missing
    required field is a clean 400 naming the field, not a 500
    KeyError traceback."""
    try:
        return _handle(method, path, body)
    except KeyError as exc:
        return 400, {"error": f"missing required field {exc.args[0]!r}"}
    except (ValueError, RuntimeError, OSError) as exc:
        return 400, {"error": str(exc)}


def _handle(method, path, body=None):
    from . import relight, settings as user_settings, updater
    if body is not None and not isinstance(body, dict):
        return 400, {"error": "request body must be a JSON object"}
    body = body or {}
    if "?" in path:
        path, query = path.split("?", 1)
        # Query values arrive as lists and flatten to their first
        # value; body values must NOT flatten -- a JSON body list
        # (passes: ["alpha", "depth"]) was truncated to "alpha"
        # whenever the route carried a query string.
        flat_query = {k: v[0] for k, v in parse_qs(query).items() if v}
        body = {**flat_query, **body}
    if method == "POST" and path == "/api/job/start":
        if body.get("kind") not in JOB_KINDS:
            return 400, {"error": f"unknown job kind "
                                  f"{body.get('kind')!r}; choose from "
                                  f"{sorted(JOB_KINDS)}"}
        job_id = start_job(body["kind"], body)
        return 202, {"job_id": job_id, "kind": body["kind"],
                     "cancellable": body["kind"] in CANCELLABLE_KINDS}
    if method == "POST" and path == "/api/job/cancel":
        job_id = body.get("id", "")
        # Status check + cancel flag in ONE lock hold: checked
        # outside the lock, a job that finished in between still
        # answered cancelling:true for work already done.
        with _JOBS_LOCK:
            job = JOBS.get(job_id)
            event = _JOB_CANCEL.get(job_id)
            if not job:
                return 404, {"error": "unknown job"}
            if job["status"] != "running":
                return 200, {"id": job_id, "status": job["status"],
                             "cancelling": False,
                             "reason": f"job already {job['status']}"}
            if job.get("kind") not in CANCELLABLE_KINDS:
                return 200, {"id": job_id, "status": "running",
                             "cancelling": False,
                             "reason": _NON_CANCELLABLE_REASON.get(
                                 job.get("kind"),
                                 "this job cannot be cancelled safely")}
            already = bool(job.get("cancel_requested"))
            job["cancel_requested"] = True
        if event is not None:
            event.set()
        return 200, {"id": job_id, "status": "running",
                     "cancelling": True, "already_requested": already,
                     "note": "stops at the next checkpoint; a model "
                             "download already transferring finishes "
                             "that transfer first"}
    if method == "POST" and path == "/api/preflight":
        from . import output_module, preflight
        from .pipeline import ALL_PASSES, validate_request
        src = body["input"]
        out = body.get("out") or _default_out(src)
        profile = body.get("profile", "lite")
        profile, _note = _cohere_profile(profile, body.get("passes"))
        onnx_provider = _onnx_provider(body)
        torch_device = _torch_device(body)
        onnx_fp16 = _onnx_fp16(body)
        chosen = validate_request(
            profile, body.get("passes"),
            device=body.get("device", "auto"),
            onnx_provider=onnx_provider, onnx_fp16=onnx_fp16, torch_device=torch_device)
        # Resolve the Output Module + collision policy exactly as
        # generate will, so the preview names the real folder/files
        # (sanitised default, _2 version sibling) before anything runs.
        om = output_module.resolve(
            src, output_mode=body.get("output_mode") or "sequence",
            exr_companion=bool(body.get("exr_companion")),
            image_format=body.get("image_format", "png"),
            video_container=body.get("video_container", "mp4"),
            video_codec=body.get("video_codec", "h264"))
        # Same numeric validation as generate, so the pick-probe
        # estimates the trimmed/downscaled job that will actually
        # run -- not the whole clip at source width.
        nums = _generate_numbers(body)
        # Predict Generate exactly: speed.resolve rejects bogus
        # profile/alpha/depth/encode values Generate 400s on;
        # preflight used to say ok:true for them (audit 2026-12-19).
        from . import speed as _speed
        # alpha_quality strict-validated exactly as generate does;
        # the probe payload must equal the generate payload for the
        # speed fields or Suggested/preflight describe another job.
        alpha_quality = _alpha_quality(body, profile)
        keep_blinks = _keep_blinks(body)
        _eff = _speed.resolve(
            body.get("speed_profile") or "balanced",
            alpha_quality=alpha_quality,
            alpha_size=nums["alpha_size"],
            depth_size=nums["depth_size"],
            marigold_steps=nums["marigold_steps"],
            encode_preset=body.get("encode_preset") or "",
            keep_blinks=keep_blinks)
        # Opt-in settings suffix before the collision policy,
        # exactly as Generate resolves it, so the preview names
        # the real (suffixed, possibly _2-versioned) folder.
        settings_in_output_name = _settings_in_output_name(body)
        if settings_in_output_name:
            from . import naming as _naming
            out = _naming.apply_settings_suffix(
                out, _naming.settings_suffix(_eff))
        out = output_module.resolve_output_dir(
            out, body.get("collision_policy") or "overwrite",
            ALL_PASSES)
        report = preflight.check_generate(
            src, out, profile=profile, passes=chosen,
            device=body.get("device", "auto"),
            export_video=om["mode"] == "video",
            export_exr=om["mode"] == "exr" or om["exr_companion"],
            start_frame=nums["start_frame"],
            end_frame=nums["end_frame"],
            max_frames=nums["max_frames"],
            max_width=nums["max_width"],
            output=om,
            speed_profile=body.get("speed_profile") or "balanced",
            alpha_size=nums["alpha_size"],
            depth_size=nums["depth_size"],
            marigold_steps=nums["marigold_steps"],
            alpha_quality=alpha_quality,
            encode_preset=body.get("encode_preset") or "",
            alpha_source=_alpha_source(body),
            keep_blinks=keep_blinks,
            settings_in_output_name=settings_in_output_name,
            onnx_provider=onnx_provider, onnx_fp16=onnx_fp16, torch_device=torch_device)
        # Top-level mirrors so the renderer need not dig into
        # info: effective settings, the structured Suggest
        # Settings recommendation {speed_profile, reason,
        # hold_ratio, ...} (Apply is a renderer button; nothing
        # here ever auto-applies it), and the alpha source.
        report["effective_settings"] = \
            (report.get("info") or {}).get("effective_settings")
        report["suggestion"] = \
            (report.get("info") or {}).get("suggestion")
        report["alpha_source"] = \
            (report.get("info") or {}).get("alpha_source")
        report["output_preview"] = \
            (report.get("info") or {}).get("output_preview")
        report["settings_suffix"] = \
            (report.get("info") or {}).get("settings_suffix", "")
        return 200, report
    if method == "GET" and path == "/api/job":
        with _JOBS_LOCK:
            job = JOBS.get(body.get("id", ""))
            if not job:
                return 404, {"error": "unknown job"}
            out = dict(job)
            out["elapsed_seconds"] = _elapsed_seconds(job)
            return 200, out
    if method == "GET" and path == "/api/status":
        return 200, status_payload()
    if method == "GET" and path == "/api/history":
        return 200, _history_payload()
    if method == "POST" and path == "/api/history/clear":
        from . import history
        status, count = history.clear_history_status()
        if status == "failed":
            # Never report an empty list for a file that survived:
            # the rows would reappear on reload after the UI said
            # "cleared". Hand back the surviving rows with the error.
            return 500, {"error": "could not delete the history file "
                                  "(it may be locked or read-only); "
                                  f"{count} job(s) are still listed",
                         "cleared": False,
                         "history": _history_payload()["history"]}
        return 200, {"cleared": status == "cleared",
                     "already_empty": status == "already_empty",
                     "cleared_count": count, "history": []}
    if method == "POST" and path == "/api/settings":
        return 200, {"settings": user_settings.update_settings(body)}
    if method == "GET" and path == "/api/settings/export":
        return 200, user_settings.export_user_data()
    if method == "POST" and path == "/api/settings/import":
        return 200, user_settings.import_user_data(body)
    if method == "POST" and path == "/api/custom-preset":
        # "import"/"export" by key presence, not truthiness: an empty
        # or invalid file must say so, not fall through to save and
        # report a misleading missing-'name' error.
        replaced = saved_name = None
        adjustments = []
        if "duplicate" in body:
            presets, saved_name = \
                user_settings.duplicate_custom_preset(
                    body["duplicate"])
        elif "import" in body:
            data = body["import"]
            presets, saved_name, replaced = \
                user_settings.import_preset_reported(data)
        elif "export" in body:
            return 200, {"export": user_settings.export_preset(
                body["export"])}
        elif "delete" in body:
            if body["delete"] is not True:
                raise ValueError(
                    "delete must be true to delete a custom preset, "
                    f"got {body['delete']!r} -- nothing was deleted")
            presets = user_settings.delete_custom_preset(body["name"])
            return 200, {"custom_presets": list(presets),
                         "custom_preset_settings": presets,
                         "deleted": body["name"],
                         "saved": None, "replaced": None}
        else:
            # Normalize like a render-save stored record["settings"]:
            # raw slider/API dicts (junk numbers, named lights, no
            # canonical light list) must not be what gets kept
            # forever.  Adjustments are reported, not silent.
            from . import relight
            normalized = relight.RelightSettings.from_dict(
                body.get("settings") or {})
            adjustments = list(normalized.adjustments)
            presets, saved_name, replaced = \
                user_settings.save_custom_preset_reported(
                    body["name"], normalized.to_dict())
        return 200, {"custom_presets": list(presets),
                     "custom_preset_settings": presets,
                     "saved": saved_name, "replaced": replaced,
                     "adjustments": adjustments}
    if method == "POST" and path == "/api/extension/toggle":
        known = {e["id"] for e in
                 user_settings.list_extensions(APP_DIR)}
        if body.get("id") not in known:
            return 400, {"error": f"unknown extension "
                                  f"{body.get('id')!r}"}
        user_settings.set_extension_enabled(body["id"],
                                            body.get("enabled", True))
        return 200, {"extensions": user_settings.list_extensions(APP_DIR)}
    if method == "POST" and path == "/api/generate":
        return 200, _run_sync("generate", body)
    if method == "POST" and path == "/api/preset-previews":
        return 200, _run_sync("preset-previews", body)
    if method == "POST" and path == "/api/relight":
        return 200, _run_sync("relight", body)
    if method == "GET" and path == "/api/models":
        from . import models_library
        return 200, {"models": models_library.library(),
                     "pass_models":
                         models_library.pass_model_options(),
                     "model_profiles":
                         models_library.profile_readiness(),
                     "disk_usage": models_library.disk_usage(),
                     "gpu_deps_missing":
                         models_library.gpu_deps_missing()}
    if method == "GET" and path == "/api/models/discover":
        from . import models_library
        raw_limit = body.get("limit")
        try:
            # `or 20` turned an explicit limit=0 into 20 before the
            # bounds check ever saw it.
            limit = 20 if raw_limit in (None, "") else int(raw_limit)
        except (TypeError, ValueError, OverflowError):
            return 400, {"error": f"bad limit {raw_limit!r}"}
        if isinstance(raw_limit, bool) or not 1 <= limit <= 100:
            return 400, {"error": "limit must be 1-100, got "
                                  f"{body.get('limit')!r}"}
        return 200, {"results": models_library.discover(
            body.get("q", "depth"), limit)}
    if method == "POST" and path == "/api/relight-frame":
        return 200, relight_frame_preview(body)
    if path == "/api/gallery/stills" and method in ("GET", "POST"):
        return 200, gallery_stills(body)
    if method == "POST" and path == "/api/gallery/shot-match":
        return 200, shot_match(body)
    if method == "POST" and path == "/api/audio/waveform":
        from . import audio
        buckets = body.get("buckets") or 240
        if isinstance(buckets, bool) or \
                not isinstance(buckets, (int, float)):
            raise ValueError("buckets must be a number")
        if body.get("job_dir"):
            source, note = audio.job_audio_source(
                body.get("job_dir"))
            if source is None:
                return 200, {"has_audio": False, "note": note,
                             "buckets": 0, "min": [], "max": [],
                             "rms": [], "peak": 0.0,
                             "duration": None}
            result = audio.waveform_peaks(source, int(buckets))
            result["note"] = note + "; " + result["note"]
            return 200, result
        return 200, audio.waveform_peaks(body.get("path"),
                                         int(buckets))
    if method == "GET" and path == "/api/effects":
        from . import effects
        return 200, {"schema": effects.SCHEMA,
                     "categories": effects.CATEGORIES,
                     "stages": effects.STAGES,
                     "blend_modes": list(effects.BLEND_MODES),
                     "targets": list(effects.TARGETS),
                     "effects": effects.registry(),
                     "aliases": {legacy: target for legacy, (target, _m)
                                 in effects.ALIASES.items()},
                     "presets": effects.load_stack_presets(
                         user_settings.user_dir()),
                     "preset_colour_mgmt":
                         effects.load_stack_preset_colour_mgmt(
                             user_settings.user_dir()),
                     "colour_spaces": list(effects.COLOUR_SPACES),
                     "preset_categories": dict(
                         effects.BUILTIN_STACK_PRESET_CATEGORIES)}
    if method == "POST" and path == "/api/effects/preset":
        from . import effects
        if body.get("action") == "delete":
            return 200, effects.delete_stack_preset(
                user_settings.user_dir(), body.get("name"))
        return 200, effects.save_stack_preset(
            user_settings.user_dir(), body.get("name"),
            body.get("stack"),
            colour_mgmt=body.get("colour_mgmt"))
    if method == "POST" and path == "/api/effects/stack":
        from . import effects
        if body.get("action") == "load":
            return 200, effects.load_stack_from_job(
                body.get("job_dir"))
        return 200, effects.save_stack_to_job(
            body.get("job_dir"), body.get("stack"),
            name=body.get("name"),
            colour_mgmt=body.get("colour_mgmt"))
    if method == "POST" and path == "/api/effects/apply":
        from . import effects, io_utils
        import numpy as np
        stack = effects.validate_stack(body.get("stack"))
        passes = {}
        if body.get("job_dir"):
            index = _frame_index(body)
            img, clamped, _count = _job_pass_frame(
                body["job_dir"], body.get("pass") or "source", index)
            if img is None:
                raise RuntimeError(
                    f"no frames in job {body['job_dir']}")
            for name in ("alpha", "depth", "normal", "specular",
                         "ao", "roughness", "metallic", "basecolor"):
                arr, _, _ = _job_pass_frame(body["job_dir"], name,
                                            clamped)
                if arr is not None:
                    if name == "depth":
                        # Internal 1=near, like every other
                        # consumer: near-black exports flipped
                        # fog/DOF in CC preview AND render.
                        from . import relight as _relight
                        arr = _relight.internal_depth_frame(
                            body["job_dir"], arr)
                    passes[name] = arr[:, :, 0] \
                        if name not in ("normal", "basecolor") else arr
            frame_index = clamped
        elif body.get("image"):
            img = io_utils.load_image(body["image"], max_width=1280)
            frame_index = 0
        else:
            return 400, {"error": "effects apply needs job_dir "
                                  "or image"}
        # Proxy preview quality (bundle 24): preview_width
        # downscales the frame AND every pass together before
        # grading, so pass-aware tools stay registered. 0 =
        # full source width; absent = legacy behaviour (job
        # frames full width, stills capped at 1280 on load).
        # Spatial radii are resolution-scaled in the engine,
        # but a proxy is still an approximation of fine
        # detail -- the note says so, renders stay full-res.
        preview_notes = []
        raw_pw = body.get("preview_width")
        if raw_pw is not None:
            if isinstance(raw_pw, bool) or \
                    not isinstance(raw_pw, (int, float)) or \
                    raw_pw != raw_pw or \
                    raw_pw in (float("inf"), float("-inf")):
                return 400, {"error": "preview_width must be "
                                      "a number of pixels "
                                      "(0 = full width)"}
            pw = int(raw_pw)
            if pw and not 160 <= pw <= 3840:
                return 400, {"error": "preview_width must be "
                                      "0 (full) or 160-3840, "
                                      f"got {pw}"}
            src_w = int(img.shape[1])
            if pw and src_w > pw:
                import cv2 as _cv2
                scale = pw / float(src_w)
                tw = pw
                th = max(2, int(round(img.shape[0] * scale)))
                img = _cv2.resize(img, (tw, th),
                                  interpolation=_cv2.INTER_AREA)
                for _name in list(passes):
                    passes[_name] = _cv2.resize(
                        passes[_name], (tw, th),
                        interpolation=_cv2.INTER_AREA)
                preview_notes.append(
                    f"proxy preview at {tw}px wide (source "
                    f"{src_w}px) -- fine detail is approximate; "
                    "Render / Export is always full resolution")
        before = effects._rgb(img)
        out, notes = effects.apply_stack(
            img, stack, passes=passes, frame_index=frame_index,
            colour_mgmt=body.get("colour_mgmt"))
        # Unique preview paths: a shared effects_preview.png let
        # concurrent panels/contexts overwrite each other's frame.
        import uuid as _uuid
        token = _uuid.uuid4().hex[:12]
        path_out = os.path.join(
            _preview_dir(), f"effects_preview_{token}.png")
        before_path = os.path.join(
            _preview_dir(), f"effects_before_{token}.png")
        io_utils.save_png(path_out, out)
        io_utils.save_png(before_path, before)
        result = {"path": path_out, "before_path": before_path,
                  "notes": preview_notes + notes,
                  "preview_width": int(out.shape[1]),
                  "stack": stack,
                  "scopes": effects.scopes(out),
                  "before_scopes": effects.scopes(before),
                  "compiled": effects.compile_stack(stack)}
        if body.get("save_to_job") and body.get("job_dir"):
            result["saved"] = effects.save_stack_to_job(
                body["job_dir"], stack, name=body.get("name"),
                colour_mgmt=body.get("colour_mgmt"))
        return 200, result
    if method == "POST" and path == "/api/effects/lut":
        from . import effects
        action = body.get("action")
        if action == "parse":
            lut = effects.parse_cube(body.get("text"),
                                     name=body.get("name"))
            return 200, {"lut": lut}
        if action == "export":
            size = body.get("size", 33)
            if isinstance(size, bool) or not isinstance(size, int):
                return 400, {"error": "LUT size must be an integer"}
            result = effects.stack_to_cube(
                body.get("stack"), size=size,
                title=body.get("title"),
                colour_mgmt=body.get("colour_mgmt"))
            safe = re.sub(r"[^A-Za-z0-9 _-]+", "",
                          result["title"]).strip() or "amvfx-grade"
            result["filename"] = safe.replace(" ", "_") + ".cube"
            return 200, result
        if action == "check":
            return 200, {"problems":
                         effects.stack_colour_only_problems(
                             body.get("stack"))}
        return 400, {"error": "effects lut action must be "
                              "parse, export or check"}
    if method == "POST" and path == "/api/effects/render":
        # Synchronous twin of the color-render job kind (same
        # _run_job, so the two surfaces cannot drift): render the
        # stack over every job frame to sequence/video.
        return 200, _run_sync("color-render", body)
    if method == "GET" and path == "/api/pass-tools":
        from . import pass_tools
        return 200, {"tools": pass_tools.list_ops()}
    if method == "POST" and path == "/api/pass-tool":
        from . import pass_tools
        # job_dir must be a path string: a number/list used to
        # reach the busy check / pass tools and fail obscurely
        # (or, for a list, join into a folder nobody picked).
        if not isinstance(body.get("job_dir"), str) or \
                not body["job_dir"].strip():
            return 400, {"error": "job_dir must be the generated "
                                  "job folder path (text)"}
        params = body.get("params")
        if params is not None and not isinstance(params, dict):
            return 400, {"error": "params must be an object of "
                                  "pass-tool parameters"}
        _refuse_job_folder_busy("apply a pass tool",
                                folders=[body["job_dir"]])
        return 200, pass_tools.apply_to_job(
            body["job_dir"], body.get("pass") or "alpha",
            body["op"], out_dir=body.get("out") or None,
            params=params if isinstance(params, dict) else None)
    if method == "POST" and path == "/api/character-plate":
        from . import character_plate
        if not isinstance(body.get("job_dir"), str) or \
                not body["job_dir"].strip():
            return 400, {"error": "job_dir must be the generated "
                                  "job folder path (text)"}
        # Real bools only: "false" (string) used to count as true
        # for decontaminate (`is not False`) -- the exact opposite
        # of what the caller asked for.
        for flag in ("decontaminate", "premultiplied"):
            if flag in body and not isinstance(body[flag], bool):
                return 400, {"error": f"{flag} must be true or "
                                      f"false, got {body[flag]!r}"}
        _refuse_job_folder_busy("export a character plate",
                                folders=[body["job_dir"]])
        return 200, character_plate.export_character_plate(
            body["job_dir"], out_dir=body.get("out") or None,
            decontaminate_edges=body.get("decontaminate", True),
            premultiplied=body.get("premultiplied", False))
    if method == "POST" and path == "/api/clean-plate":
        from . import clean_plate
        if not isinstance(body.get("job_dir"), str) or \
                not body["job_dir"].strip():
            return 400, {"error": "job_dir must be the generated "
                                  "job folder path (text)"}
        if "feather" in body and not isinstance(body["feather"],
                                                bool):
            return 400, {"error": "feather must be true or false, "
                                  f"got {body['feather']!r}"}
        _refuse_job_folder_busy("export a clean plate",
                                folders=[body["job_dir"]])
        return 200, clean_plate.export_clean_plate(
            body["job_dir"], out_dir=body.get("out") or None,
            mode=body.get("mode") or "hero",
            hero_frame=body.get("hero_frame", 0),
            alpha_threshold=body.get("alpha_threshold", 0.05),
            dilate_px=body.get("dilate_px", 2),
            feather=body.get("feather", True),
            iterations=body.get("iterations", 2000),
            bg_light_amount=body.get("bg_light_amount", 0.0),
            bg_azimuth=body.get("bg_azimuth", 315.0),
            bg_elevation=body.get("bg_elevation", 45.0),
            bg_color=body.get("bg_color") or "#ffd9a8")
    if method == "POST" and path == "/api/depth-mesh":
        from . import depth_mesh
        if not isinstance(body.get("job_dir"), str) or \
                not body["job_dir"].strip():
            return 400, {"error": "job_dir must be the generated "
                                  "job folder path (text)"}
        _refuse_job_folder_busy("export a depth mesh",
                                folders=[body["job_dir"]])
        return 200, depth_mesh.export_depth_mesh(
            body["job_dir"], out_dir=body.get("out") or None,
            hero_frame=body.get("hero_frame", 0),
            step=body.get("step", 4), near=body.get("near", 2.0),
            far=body.get("far", 12.0),
            fov_deg=body.get("fov_deg", 50.0),
            character_mode=body.get("character_mode") or "extrude",
            thickness=body.get("thickness", 0.35),
            bulge=body.get("bulge", 0.25),
            lights=body.get("lights"),
            samples=body.get("samples", 128))
    if method == "GET" and path == "/api/job-frames":
        return 200, job_frames(body.get("job_dir", ""),
                               body.get("pass", "source"))
    if method == "POST" and path == "/api/clip-frame":
        return 200, clip_frame(body)
    if method == "POST" and path == "/api/playback/proxy":
        from . import playback
        return 200, playback.proxy_status(
            path=body.get("path"), job_dir=body.get("job_dir"),
            max_width=body.get("max_width", 1280))
    if method == "GET" and path == "/api/job-info":
        return 200, job_info(body.get("job_dir", ""))
    if method == "GET" and path == "/api/looks":
        return 200, {"looks": _all_look_dicts()}
    if method == "POST" and path == "/api/looks/previews":
        return 200, looks_previews(body)
    if path == "/api/luts" and method in ("GET", "POST"):
        # LUT folder auto-sync (v0.318.0): list is header-cheap
        # for polling; previews render each .cube on the current
        # frame; get returns the full table for layer.lut;
        # import copies a Find-LUT pick into ~/.amvfx/luts.
        from . import io_utils, lut_library
        action = body.get("action") or "list"
        if action == "list":
            return 200, lut_library.list_luts()
        if action == "import":
            return 200, lut_library.import_lut(body.get("path"))
        if action == "get":
            return 200, {"lut": lut_library.load_lut(
                body.get("file"))}
        if action == "previews":
            image_path = body.get("job_dir") or body.get("image")
            if not image_path:
                return 200, {**lut_library.list_luts(),
                             "thumbs": {}, "errors": {},
                             "note": "open a clip/job for "
                                     "applied-frame previews"}
            if _is_job_dir(image_path):
                image, _c, _n = _job_pass_frame(
                    image_path, "source", _frame_index(body))
                if image is None:
                    raise RuntimeError(
                        f"no source frames in job {image_path}")
            else:
                image = io_utils.load_image(image_path,
                                            max_width=384)
            result = lut_library.preview_thumbs(
                image, _preview_dir())
            return 200, {**lut_library.list_luts(), **result}
        return 400, {"error": "luts action must be list, import, "
                              "get or previews"}
    if method == "POST" and path == "/api/looks/apply":
        from . import io_utils, looks
        look = user_settings.find_look(body["look"])
        apply_job = body.get("job_dir") or (
            body.get("image") if _is_job_dir(body.get("image"))
            else None)
        if apply_job:
            _refuse_job_folder_busy("apply this look",
                                    folders=[apply_job])
            _refuse_write_into_passes(
                "look", [apply_job],
                [body.get("out"),
                 body.get("export_cube")
                 if isinstance(body.get("export_cube"), str) else None])
        frame_info = None
        if apply_job:
            image, clamped, count = _job_pass_frame(
                apply_job, "source", _frame_index(body))
            if image is None:
                raise RuntimeError(
                    f"no source frames in job {apply_job}")
            frame_info = {"job_dir": apply_job, "frame": clamped,
                          "frame_count": count}
            default_out = os.path.join(
                apply_job, f"look_frame_{clamped:04d}.png")
        else:
            image = io_utils.load_image(body["image"])
            from . import naming
            default_out = naming.default_look_path(body["image"])
        out = body.get("out") or default_out
        if not apply_job:
            _refuse_same_file(out, [("image", body.get("image"))],
                              "look")
        if body.get("export_cube") and body["export_cube"] is not True:
            _refuse_same_file(
                body["export_cube"],
                [("image", body.get("image")), ("output", out)],
                "look .cube export")
        _refuse_job_folder_busy(
            "apply this look",
            folders=[apply_job] if apply_job else [],
            write_paths=[out, body.get("export_cube")
                         if isinstance(body.get("export_cube"), str)
                         else os.path.splitext(out)[0] + ".cube"
                         if body.get("export_cube") else None])
        io_utils.save_png(out, looks.apply_look(image, look))
        result = {"out": out, "look": look.to_dict(),
                  "frame_info": frame_info,
                  "warnings": [f"settings adjusted: {a}"
                               for a in look.adjustments]}
        if body.get("export_cube"):
            cube = body["export_cube"]
            if cube is True:
                cube = os.path.splitext(out)[0] + ".cube"
            looks.write_cube(cube, looks.make_lut(look),
                             title=f"AMVFX {look.name}")
            result["exported_cube"] = cube
        return 200, result
    if method == "POST" and path == "/api/custom-look":
        from . import looks
        adjustments = []
        deleted = None
        replaced = saved_name = None
        if "delete" in body:
            if body["delete"] is not True:
                raise ValueError(
                    "delete must be true to delete a custom look, "
                    f"got {body['delete']!r} -- nothing was deleted")
            saved = user_settings.delete_custom_look(body["name"])
            deleted = body["name"]
        elif "import" in body:
            # Validate first so clamp notes survive: save stores
            # only the clamped values, and an imported gamma=99
            # used to become 3 with no explanation anywhere.
            data = body["import"]
            if isinstance(data, dict) and isinstance(
                    data.get("look"), dict):
                adjustments = list(
                    looks.Look.from_dict(data["look"]).adjustments)
            look_name = (data.get("look") or {}).get("name") \
                if isinstance(data, dict) else None
            saved, saved_name, replaced = \
                user_settings.import_look_reported(data)
        elif "export" in body:
            return 200, {"export": user_settings.export_look(
                body["export"])}
        else:
            adjustments = list(
                looks.Look.from_dict(body["look"]).adjustments)
            look_name = (body["look"] or {}).get("name") \
                if isinstance(body.get("look"), dict) else None
            saved, saved_name, replaced = \
                user_settings.save_custom_look_reported(body["look"])
        return 200, {"custom_looks": list(saved),
                     "looks": _all_look_dicts(),
                     "deleted": deleted,
                     "saved": saved_name, "replaced": replaced,
                     "warnings": [f"settings adjusted: {a}"
                                  for a in adjustments]}
    if method == "POST" and path == "/api/stage":
        return 200, stage_preview(body)
    if method == "GET" and path == "/api/ae-plugins/probe":
        from . import ae_plugins
        return 200, {"probe_script": ae_plugins.probe_script(),
                      "plugins": {pid: {"name": p["name"],
                                        "vendor": p["vendor"]}
                                  for pid, p in ae_plugins.PLUGINS.items()}}
    if method == "POST" and path == "/api/ae-plugins/detect":
        from . import ae_plugins
        try:
            detection = ae_plugins.detect(body.get("effects"))
        except ValueError as exc:
            return 400, {"error": str(exc)}
        return 200, {"plugins": detection,
                     "presets": ae_plugins.preset_availability(detection),
                     "summary": ae_plugins.summary(detection)}
    if method == "GET" and path == "/api/changelog":
        from . import changelog
        return 200, changelog.load_changelog(APP_DIR)
    if method == "GET" and path == "/api/update/check":
        return 200, updater.check_for_update(APP_DIR)
    if method == "POST" and path == "/api/update/apply":
        return 200, _run_sync("update-apply", body)
    if method == "GET" and path == "/api/system-check":
        from . import system_check
        from . import settings as _user_settings
        _stored = _user_settings.load_settings()
        return 200, system_check.system_check(
            APP_DIR, device=_stored.get("device") or "auto",
            provider_preference=_stored.get("onnx_provider")
            or "auto",
            fp16=_stored.get("onnx_fp16") is True, torch_preference=_stored.get("torch_device") or "auto")
    if method in ("GET", "POST") and path == "/api/diagnostics":
        # Opt-in diagnostics bundle: built only on this explicit
        # request (the Updates button), read-only, no
        # footage/frames, paths as basenames, secrets redacted.
        from . import diagnostics
        return 200, diagnostics.diagnostics_bundle(APP_DIR)
    if method == "GET" and path == "/api/workspace-report":
        from . import workspace_report
        dirs = body.get("dirs") or []
        if isinstance(dirs, str):
            dirs = [dirs]
        if not isinstance(dirs, list) or not all(
                isinstance(d, str) for d in dirs):
            return 400, {"error": "dirs must be a list of folder "
                                  "paths"}
        return 200, workspace_report.workspace_report(
            extra_dirs=dirs, app_dir=APP_DIR)
    if method == "POST" and path == "/api/workspace-cleanup":
        # Confirmed cleanup, dry-run by default: without an
        # explicit confirm:true this only lists candidates +
        # bytes. Deletion runs as a registered job so it
        # conflicts with (and blocks) generate/model/update work
        # that could be writing the staging/partials it removes.
        # Only stale incomplete downloads + old .amvfx_export_*
        # staging orphans are ever deleted; active partials,
        # finished models and job folders are always kept
        # (workspace_report.cleanup_workspace re-validates each
        # candidate immediately before deleting it).
        from . import workspace_report
        confirm = body.get("confirm", False)
        if not isinstance(confirm, bool):
            return 400, {"error": "confirm must be true or false "
                                  "-- cleanup is a dry run unless "
                                  "confirm is exactly true"}
        days = body.get("older_than_days", 7)
        if isinstance(days, bool) or \
                not isinstance(days, (int, float)) or \
                days != days or days in (float("inf"),
                                         float("-inf")) or \
                not 0 <= days <= 3650:
            return 400, {"error": "older_than_days must be a "
                                  "number in [0, 3650], "
                                  f"got {days!r}"}
        dirs = body.get("dirs") or []
        if isinstance(dirs, str):
            dirs = [dirs]
        if not isinstance(dirs, list) or not all(
                isinstance(d, str) for d in dirs):
            return 400, {"error": "dirs must be a list of folder "
                                  "paths"}
        if not confirm:
            return 200, workspace_report.cleanup_workspace(
                extra_dirs=dirs, app_dir=APP_DIR,
                older_than_seconds=days * 86400, confirm=False)
        with _sync_job("workspace-cleanup", body):
            result = workspace_report.cleanup_workspace(
                extra_dirs=dirs, app_dir=APP_DIR,
                older_than_seconds=days * 86400, confirm=True)
        return 200, result
    if method == "POST" and path == "/api/benchmark":
        from . import benchmark
        # Bounded, cache-only, synchronous: the default clip is
        # 12 frames at 320x180 and missing models use derived
        # stand-ins, so this cannot turn into a download or a
        # minutes-long job. Bad numbers are a clean 400 via
        # run_benchmark's validation (handle() maps ValueError).
        def _int_field(name, default):
            value = body.get(name, default)
            if isinstance(value, bool) or not isinstance(value, int):
                raise ValueError(f"{name} must be an integer, "
                                 f"got {value!r}")
            return value
        report = benchmark.run_benchmark(
            frames=_int_field("frames", 12),
            width=_int_field("width", 320),
            height=_int_field("height", 180),
            speed_profile=body.get("speed_profile") or "balanced",
            device=body.get("device") or "auto",
            alpha_size=_int_field("alpha_size", 0),
            depth_size=_int_field("depth_size", 0),
            keep_blinks=_keep_blinks(body),
            onnx_provider=_onnx_provider(body),
            onnx_fp16=_onnx_fp16(body))
        report["markdown"] = benchmark.format_markdown(report)
        return 200, report
    if method == "GET" and path == "/api/ffmpeg/status":
        from . import ffmpeg_tools
        return 200, ffmpeg_tools.ffmpeg_status(APP_DIR)
    if method == "POST" and path == "/api/ffmpeg/install":
        from . import ffmpeg_tools
        # Two installs raced the same download/extract, and an
        # install during update-apply wrote into a payload being
        # swapped. One at a time, never under an update.
        _refuse_job_folder_busy("install FFmpeg")
        try:
            return 200, _install_ffmpeg(lambda m, f=None: None)
        except RuntimeError as exc:
            busy = "already running" in str(exc)
            return (409 if busy else 502), {
                "error": str(exc),
                **ffmpeg_tools.ffmpeg_status(APP_DIR)}
    if method == "POST" and path == "/api/extensions/sync":
        from . import host_extensions
        # Syncing copies the payload an update-apply is replacing:
        # refuse under an update (sync-vs-sync is serialised inside
        # host_extensions itself, incl. the startup sync thread).
        _refuse_job_folder_busy("sync host extensions")
        # Optional per-host sync (Extensions tab host cards);
        # absent = every detected host, as before. An unknown
        # host (incl. fusion/nuke, which generate per job) is a
        # named error from sync_host_extensions, not a no-op.
        host = body.get("host")
        rows = host_extensions.sync_host_extensions(
            APP_DIR, hosts=[host] if host else None)
        return 200, {"extension_sync": rows,
                     "extension_sync_status":
                         _extension_sync_status()[0]}
    if method == "GET" and path == "/api/timelines" and \
            not body.get("id"):
        from . import timeline_library
        return 200, timeline_library.list_timelines()
    if method == "GET" and (path == "/api/timelines" or
                            path.startswith("/api/timelines/")):
        from . import timeline_library
        entry_id = body.get("id") or path[len("/api/timelines/"):]
        try:
            return 200, timeline_library.load_timeline(entry_id)
        except ValueError as exc:
            return 404, {"error": str(exc)}
    if method == "POST" and path == "/api/timelines/save":
        from . import timeline_library
        tl = body.get("timeline")
        if not isinstance(tl, dict):
            return 400, {"error": "timeline must be a timeline "
                                  "object"}
        metadata = timeline_library.save_timeline(
            tl, name=body.get("name") or None)
        return 200, {"saved": metadata,
                     **timeline_library.list_timelines()}
    if method == "POST" and path == "/api/timelines/delete":
        from . import timeline_library
        if not body.get("id"):
            return 400, {"error": "missing required field 'id'"}
        try:
            deleted = timeline_library.delete_timeline(body["id"])
        except ValueError as exc:
            return 404, {"error": str(exc)}
        return 200, {"deleted": deleted,
                     **timeline_library.list_timelines()}
    if method == "POST" and path == "/api/timeline/build":
        from . import timeline as timeline_mod
        job_dir = body.get("job_dir") or body.get("job")
        if not job_dir:
            return 400, {"error": "missing required field "
                                  "'job_dir'"}
        settings = body.get("settings",
                            body.get("relight_settings"))
        if settings is None and body.get("preset"):
            settings = relight.preset_settings(body["preset"])
        tl = timeline_mod.build_timeline(
            job_dir, relight_settings=settings,
            name=body.get("name") or None)
        return 200, {"timeline": tl}
    if method == "POST" and path == "/api/timeline/media/probe":
        # Media bin import (v0.316.0): probe dropped/picked
        # files into bin entries (kind/size/frames/waveform);
        # unreadable files are named per-file, never silently
        # dropped from the import.
        from . import timeline as timeline_mod
        paths = body.get("paths")
        if paths is None and body.get("path"):
            paths = [body["path"]]
        if not isinstance(paths, list) or not paths:
            return 400, {"error": "paths must be a non-empty "
                                  "list of media files"}
        entries, errors = [], []
        for item in paths[:64]:
            try:
                entry = timeline_mod.probe_media(item)
            except ValueError as exc:
                errors.append(str(exc))
                continue
            if entry["kind"] == "video" and not entry.get("thumb"):
                # Filmstrip thumb: first frame, cached in the
                # preview dir keyed by path+mtime.
                try:
                    import cv2
                    from . import io_utils as _io
                    stamp = int(os.path.getmtime(entry["path"]))
                    digest = hashlib.sha256(
                        f"{entry['path']}:{stamp}".encode()
                    ).hexdigest()[:16]
                    thumb = os.path.join(
                        _preview_dir(),
                        f"media_thumb_{digest}.png")
                    if not os.path.isfile(thumb):
                        cap = cv2.VideoCapture(entry["path"])
                        ok, frame = cap.read()
                        cap.release()
                        if ok and frame is not None:
                            _io.save_png(
                                thumb,
                                frame[..., ::-1].astype(
                                    "float32") / 255.0)
                    if os.path.isfile(thumb):
                        entry["thumb"] = thumb
                except Exception:
                    pass  # thumb is decoration; entry stands
            entries.append(entry)
        return 200, {"media": entries, "errors": errors}
    if method == "POST" and path == "/api/timeline/validate":
        from . import timeline as timeline_mod
        tl = body.get("timeline", body)
        return 200, timeline_mod.validate_timeline(tl)
    if method == "POST" and path == "/api/timeline/frame":
        return 200, timeline_frame(body)
    if method == "POST" and path == "/api/timeline/render":
        # Async job (poll GET /api/job?id=...): a timeline render
        # is a full sequence render, far past a sync request.
        if not isinstance(body.get("timeline"), dict):
            return 400, {"error": "timeline must be a timeline "
                                  "object"}
        job_id = start_job("timeline-render", body)
        return 202, {"job_id": job_id, "kind": "timeline-render",
                     "cancellable": True}
    if method == "POST" and path == "/api/timeline/piece-previews":
        from . import export_pieces as pieces_mod
        if not isinstance(body.get("timeline"), dict):
            return 400, {"error": "timeline must be a timeline "
                                  "object"}
        return 200, pieces_mod.piece_previews(
            body["timeline"], _preview_dir(),
            job_dir=body.get("job_dir") or None,
            frame=_frame_index(body),
            force=bool(body.get("force")))
    if method == "POST" and path == "/api/effects/preset-previews":
        # Starter-look stacks rendered on the current frame
        # (v0.318.0), same frame truth as looks previews.
        from . import effects, io_utils
        import numpy as np
        image_path = body.get("job_dir") or body.get("image")
        if not image_path:
            return 400, {"error": "preset previews need job_dir "
                                  "or image"}
        passes = {}
        if _is_job_dir(image_path):
            image, clamped, _n = _job_pass_frame(
                image_path, "source", _frame_index(body))
            if image is None:
                raise RuntimeError(
                    f"no source frames in job {image_path}")
            for name in ("alpha", "depth", "specular", "ao"):
                arr, _, _ = _job_pass_frame(image_path, name,
                                            clamped)
                if arr is not None:
                    passes[name] = arr[:, :, 0] \
                        if arr.ndim == 3 else arr
        else:
            image = io_utils.load_image(image_path, max_width=480)
            clamped = 0
        if image.shape[1] > 384:
            import cv2
            image = cv2.resize(
                image, io_utils.scaled_dimensions(
                    image.shape[1], image.shape[0], 384),
                interpolation=cv2.INTER_AREA)
            passes = {k: cv2.resize(
                v, (image.shape[1], image.shape[0]),
                interpolation=cv2.INTER_AREA)
                for k, v in passes.items()}
        import hashlib as _hl
        frame_key = _hl.sha1(np.ascontiguousarray(
            (np.clip(image, 0, 1) * 255).astype(np.uint8))
            .tobytes()).hexdigest()[:12]
        previews = []
        presets = effects.load_stack_presets(
            user_settings.user_dir())
        for name, stack in presets.items():
            key = _hl.sha1(
                f"{name}\0{frame_key}\0{json.dumps(stack, sort_keys=True, default=str)}"
                .encode()).hexdigest()[:16]
            out = os.path.join(_preview_dir(),
                               f"preset_{key}.png")
            if not os.path.isfile(out):
                graded, _notes = effects.apply_stack(
                    image, effects.validate_stack(stack),
                    passes=passes, frame_index=clamped)
                io_utils.save_png(out, graded)
            previews.append({"name": name, "path": out})
        return 200, {"previews": previews,
                     "preview_count": len(previews)}
    if method == "POST" and path == "/api/timeline/export-pieces":
        if not isinstance(body.get("timeline"), dict):
            return 400, {"error": "timeline must be a timeline "
                                  "object"}
        job_id = start_job("export-pieces", body)
        return 202, {"job_id": job_id, "kind": "export-pieces",
                     "cancellable": True}
    if method == "GET" and path == "/api/render-queue":
        return 200, render_queue().snapshot(
            with_payloads=bool(body.get("payloads")))
    if method == "POST" and path == "/api/render-queue/add":
        payload = body.get("payload")
        if not isinstance(payload, dict):
            payload = {k: v for k, v in body.items()
                       if k not in ("kind", "label")}
        item = render_queue().enqueue(
            body.get("kind"), payload, label=body.get("label"))
        return 202, {"item": item, **render_queue().snapshot()}
    if method == "POST" and path == "/api/render-queue/cancel":
        result = render_queue().cancel(body.get("id", ""))
        if result is None:
            return 404, {"error": "that render is not in the "
                                  "queue (already finished?)"}
        return 200, {**result, **render_queue().snapshot()}
    if method == "POST" and path == "/api/render-queue/move":
        delta = body.get("delta")
        if isinstance(delta, bool) or \
                not isinstance(delta, (int, float)) or not delta:
            return 400, {"error": "move delta must be -1 or 1"}
        snapshot = render_queue().move(body.get("id", ""),
                                       int(delta))
        if snapshot is None:
            return 404, {"error": "that render is not in the "
                                  "queue (already finished?)"}
        return 200, snapshot
    if method == "POST" and path == "/api/render-queue/pause":
        return 200, render_queue().set_paused(
            body.get("paused") is True)
    if method == "POST" and path == "/api/render-queue/clear-history":
        cleared = render_queue().clear_history()
        return 200, {"cleared": cleared,
                     **render_queue().snapshot()}
    if method == "POST" and path == "/api/project/validate":
        from . import project as project_mod
        if isinstance(body.get("text"), str):
            return 200, project_mod.parse_project_text(body["text"])
        return 200, project_mod.validate_project(
            body.get("project"))
    if method == "POST" and path == "/api/gallery/reference":
        from . import gallery
        still = gallery.import_reference(
            path=body.get("path"), data_url=body.get("data_url"),
            name=body.get("name"))
        stills, warnings = gallery.list_stills()
        return 200, {"still": still, "stills": stills,
                     "warnings": warnings}
    if method == "GET" and path == "/api/hosts":
        from . import host_detect
        return 200, host_detect.detect_hosts()
    if method == "POST" and path == "/api/transfer/ae":
        from . import host_detect
        timeline = body.get("timeline")
        job_dir = body.get("job_dir") or body.get("job")
        if timeline is not None and not isinstance(timeline, dict):
            return 400, {"error": "timeline must be a timeline "
                                  "object"}
        if timeline is None and not job_dir:
            return 400, {"error": "missing required field "
                                  "'timeline' or 'job_dir'"}
        return 200, host_detect.transfer_to_ae(
            timeline=timeline, job_dir=job_dir, app_dir=APP_DIR)
    if method == "POST" and path == "/api/layouts":
        from . import host_layout
        job_dir = body.get("job_dir") or body.get("job")
        if not job_dir:
            return 400, {"error": "missing required field "
                                  "'job_dir'"}
        return 200, host_layout.layouts_report(
            job_dir, out_dir=body.get("out_dir") or None)
    if method == "POST" and path == "/api/transfer/file":
        from . import host_layout
        host = body.get("host")
        job_dir = body.get("job_dir") or body.get("job")
        if not host:
            return 400, {"error": "missing required field "
                                  "'host'"}
        if not job_dir:
            return 400, {"error": "missing required field "
                                  "'job_dir'"}
        timeline = body.get("timeline")
        if timeline is not None and not isinstance(timeline,
                                                   dict):
            return 400, {"error": "timeline must be a timeline "
                                  "object"}
        return 200, host_layout.transfer_file(
            job_dir, host, timeline=timeline)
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

    def _guard(self, parsed, head=False):
        # Query tokens are for /file media elements only; API calls
        # must use the header so tokens stay out of API URLs/logs.
        reason = request_rejection(
            self.headers, parse_qs(parsed.query),
            allow_query_token=(parsed.path == "/file"))
        if reason:
            if head:  # HEAD answers carry no body
                self.send_response(403)
                self.send_header("Content-Length", "0")
                self.end_headers()
            else:
                self._send_json(403, {"error": reason})
            return False
        return True

    def do_GET(self):
        parsed = urlparse(self.path)
        if not self._guard(parsed):
            return
        try:
            if parsed.path == "/file":
                return self._serve_file(parse_qs(parsed.query))
            code, payload = handle("GET", self.path)
        except Exception as exc:  # never drop the connection silently
            code, payload = 500, {"error": str(exc)}
        self._send_json(code, payload)

    def do_HEAD(self):
        # Media probes (Chromium) use HEAD; answer like GET, no body.
        parsed = urlparse(self.path)
        if not self._guard(parsed, head=True):
            return
        if parsed.path == "/file":
            return self._serve_file(parse_qs(parsed.query), head=True)
        self.send_response(404); self.end_headers()

    def do_POST(self):
        parsed = urlparse(self.path)
        if not self._guard(parsed):
            return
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

    def _serve_file(self, query, head=False):
        """Serve media with HTTP Range support.

        Chromium/Electron <video> REQUIRES range responses to play and
        seek local clips; without them the preview player shows a
        black stage (John's bug, 2026-12-10). Also accepts the video
        containers the player advertises (mov/mkv/m4v/avi).
        """
        path = (query.get("path") or [""])[0]
        ext = os.path.splitext(path)[1].lower()
        # .bmp/.avif: the picker offers bmp and the hero/preview
        # renderers classify both as images, but /file 404'd them,
        # so a chosen BMP hero silently never showed.
        if ext not in (".png", ".jpg", ".jpeg", ".gif", ".webp",
                       ".bmp", ".avif",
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
        # The renderer is file:// (Origin "null"); without this its
        # canvas is tainted and an animated hero GIF cannot be
        # frozen to a still frame under reduced motion. The token
        # guard above still gates every /file read.
        self.send_header("Access-Control-Allow-Origin", "null")
        self.send_header("Content-Type", mime)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(length))
        if status == 206:
            self.send_header("Content-Range",
                             f"bytes {start}-{end}/{size}")
        self.end_headers()
        if head:
            return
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
    if not _api_token():
        # Manual runs get a token too -- an open sidecar is never the
        # default. The shell sets AMVFX_API_TOKEN itself and never
        # reads this line; a human running the sidecar by hand copies
        # the token from stdout into their client's header.
        os.environ["AMVFX_API_TOKEN"] = secrets.token_urlsafe(32)
        print(f"AMVFX_API_TOKEN={os.environ['AMVFX_API_TOKEN']}",
              flush=True)
    # App + host extensions always move together: repair any stale
    # AE/Blender/Resolve copy on startup, in the background so a
    # locked host folder can never delay the app opening.
    def _startup_extension_sync():
        try:
            from . import host_extensions
            host_extensions.sync_host_extensions(
                APP_DIR, log=lambda m: print(f"[AMVFX] {m}",
                                             flush=True))
        except Exception as exc:  # never block startup on sync
            print(f"[AMVFX] host extension sync skipped: {exc}",
                  flush=True)
    threading.Thread(target=_startup_extension_sync,
                     daemon=True).start()
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print(f"AMVFX_API_PORT={server.server_address[1]}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
