"""Render queue (bundle 19): sequential relight / colour /
timeline renders with progress, cancel and persisted history.

One worker thread runs queued renders in order through a runner
callback the desktop API supplies (the same ``_run_job`` the
direct Render buttons use, registered in the job-conflict guard,
so a queued render and a manual render can never write the same
job folder at once -- the queued one fails by name and the queue
carries on). Payloads are snapshotted (deep-copied) at enqueue
time: moving sliders afterwards never changes a queued render.

Finished items (done / error / cancelled) persist to
``~/.amvfx/render_queue.json`` (history, newest first, capped),
so history survives restarts. Queued/running items are
session-only by design -- a restart must not silently resume
renders the user may no longer want; the project file carries
queued items explicitly instead (see amvfx.project).
"""
import copy
import json
import os
import threading
import time
import uuid

from . import settings as _settings

KINDS = {"relight": "Relight render",
         "color-render": "Color Correction render",
         "timeline-render": "Timeline render"}
# Friendly aliases the UI / project files may use.
ALIASES = {"cc": "color-render", "color": "color-render",
           "timeline": "timeline-render"}
MAX_QUEUED = 50
MAX_HISTORY = 50
_FINISHED = ("done", "error", "cancelled")


def canonical_kind(kind):
    kind = ALIASES.get(str(kind or "").strip(), str(kind or ""))
    if kind not in KINDS:
        raise ValueError(
            f"render queue kind {kind!r} is not queueable -- "
            f"choose from {sorted(KINDS)}")
    return kind


def _summary(result):
    """Small, JSON-safe record of a render result for history:
    frames, output paths, audio truth, warnings. Full manifests
    stay in the job folder, not in the queue file."""
    if not isinstance(result, dict):
        return {}
    out = {}
    for key in ("frames", "relit_dir", "relit_video", "color_dir",
                "color_video", "out_dir", "fps", "output_mode"):
        value = result.get(key)
        if isinstance(value, (int, float, str)) and \
                not isinstance(value, bool):
            out[key] = value
    frame_range = result.get("frame_range")
    if isinstance(frame_range, dict):
        out["frame_range"] = {
            k: frame_range.get(k) for k in ("start", "end")}
    audio = result.get("audio")
    if isinstance(audio, dict):
        out["audio"] = {k: audio.get(k)
                        for k in ("ok", "mode", "note")}
    warnings = result.get("warnings")
    if isinstance(warnings, list) and warnings:
        out["warnings"] = [str(w)[:300] for w in warnings[:10]]
    return out


def _label(kind, payload, label):
    if isinstance(label, str) and label.strip():
        return label.strip()[:160]
    job = ""
    if isinstance(payload, dict):
        job = str(payload.get("job_dir") or "")
        if not job and isinstance(payload.get("timeline"), dict):
            job = str(payload["timeline"].get("job_dir") or
                      payload["timeline"].get("name") or "")
    base = os.path.basename(job.rstrip("/\\")) if job else ""
    return f"{KINDS[kind]} — {base}" if base else KINDS[kind]


class RenderQueue:
    """Sequential queue. ``runner(kind, payload, progress,
    cancel_event) -> result dict``; progress(message, fraction)
    with fraction 0..1 or None. ``history_path`` None disables
    persistence (tests)."""

    def __init__(self, runner, history_path=None):
        self._runner = runner
        self._history_path = history_path
        self._lock = threading.RLock()
        self._items = []          # queued + running, in order
        self._history = []        # finished, newest first
        self._cancel = {}         # id -> Event (running only)
        self._paused = False
        self._worker = None
        self.history_warning = ""
        self._load_history()

    # -- persistence -------------------------------------------------
    def _load_history(self):
        if not self._history_path:
            return
        try:
            with open(self._history_path, "rb") as fh:
                raw = json.loads(fh.read())
        except FileNotFoundError:
            return
        except Exception as exc:
            self.history_warning = (
                f"render queue history is unreadable ({exc}) -- "
                "starting with an empty history; the file is "
                "untouched until the next render finishes")
            return
        rows = raw.get("history") if isinstance(raw, dict) else None
        if not isinstance(rows, list):
            self.history_warning = (
                "render queue history had no history list -- "
                "ignored")
            return
        clean = []
        for row in rows:
            if isinstance(row, dict) and \
                    row.get("status") in _FINISHED and \
                    row.get("kind") in KINDS:
                clean.append({k: row.get(k) for k in (
                    "id", "kind", "label", "status", "percent",
                    "stage", "error", "result", "job_dir",
                    "created_at", "started_at", "finished_at")})
        self._history = clean[:MAX_HISTORY]

    def _save_history(self):
        if not self._history_path:
            return
        try:
            _settings._atomic_write_json(
                self._history_path,
                {"history": self._history[:MAX_HISTORY]})
        except OSError as exc:
            self.history_warning = (
                f"could not save render queue history ({exc}) -- "
                "history is kept for this session only")

    # -- snapshots ---------------------------------------------------
    @staticmethod
    def _public(item, with_payload=False):
        out = {k: item.get(k) for k in (
            "id", "kind", "label", "status", "percent", "stage",
            "error", "result", "job_dir", "created_at",
            "started_at", "finished_at", "cancel_requested")}
        if with_payload:
            out["payload"] = copy.deepcopy(item.get("payload"))
        return out

    def snapshot(self, with_payloads=False):
        with self._lock:
            return {
                "items": [self._public(i, with_payloads)
                          for i in self._items],
                "history": [self._public(i)
                            for i in self._history],
                "paused": self._paused,
                "running": next(
                    (i["id"] for i in self._items
                     if i["status"] == "running"), None),
                "queued_count": sum(
                    1 for i in self._items
                    if i["status"] == "queued"),
                "warning": self.history_warning,
            }

    # -- queue operations --------------------------------------------
    def enqueue(self, kind, payload, label=None):
        kind = canonical_kind(kind)
        if not isinstance(payload, dict):
            raise ValueError("queued render payload must be an "
                             "object of render settings")
        if kind in ("relight", "color-render") and not str(
                payload.get("job_dir") or "").strip():
            raise ValueError(
                f"{KINDS[kind]} needs a job folder -- pick one "
                "before queueing")
        if kind == "timeline-render" and not isinstance(
                payload.get("timeline"), dict):
            raise ValueError(
                "Timeline render needs a timeline -- load a job "
                "so the timeline exists before queueing")
        if kind == "color-render" and not payload.get("stack"):
            raise ValueError(
                "Color Correction render needs a layer chain -- "
                "add a tool or look before queueing")
        with self._lock:
            queued = [i for i in self._items
                      if i["status"] == "queued"]
            if len(queued) >= MAX_QUEUED:
                raise ValueError(
                    f"render queue is full ({MAX_QUEUED} queued) "
                    "-- cancel or wait for some to finish")
            job_dir = str(payload.get("job_dir") or "")
            if not job_dir and isinstance(
                    payload.get("timeline"), dict):
                job_dir = str(
                    payload["timeline"].get("job_dir") or "")
            item = {
                "id": uuid.uuid4().hex[:12], "kind": kind,
                "label": _label(kind, payload, label),
                "status": "queued", "percent": 0,
                "stage": "Queued", "error": None, "result": None,
                "job_dir": job_dir,
                "payload": copy.deepcopy(payload),
                "created_at": time.time(), "started_at": None,
                "finished_at": None, "cancel_requested": False,
            }
            self._items.append(item)
            self._ensure_worker()
            return self._public(item)

    def cancel(self, item_id):
        """Cancel a queued item (immediate) or request cancel of
        the running one (stops at its next frame checkpoint)."""
        with self._lock:
            for item in self._items:
                if item["id"] != item_id:
                    continue
                if item["status"] == "queued":
                    item["status"] = "cancelled"
                    item["stage"] = "Cancelled while queued — " \
                                    "never started"
                    item["finished_at"] = time.time()
                    self._finish_locked(item)
                    return {"id": item_id, "status": "cancelled",
                            "cancelling": True,
                            "note": "removed from the queue before "
                                    "it started"}
                if item["status"] == "running":
                    item["cancel_requested"] = True
                    event = self._cancel.get(item_id)
                    if event is not None:
                        event.set()
                    return {"id": item_id, "status": "running",
                            "cancelling": True,
                            "note": "stops at the next frame "
                                    "checkpoint; renders already "
                                    "queued behind it still run"}
                return {"id": item_id, "status": item["status"],
                        "cancelling": False,
                        "reason": f"already {item['status']}"}
            return None

    def move(self, item_id, delta):
        """Reorder a queued item by delta (-1 up / +1 down).
        The running item never moves."""
        with self._lock:
            index = next((i for i, it in enumerate(self._items)
                          if it["id"] == item_id), None)
            if index is None:
                return None
            item = self._items[index]
            if item["status"] != "queued":
                raise ValueError("only a queued render can move")
            target = index + (1 if delta > 0 else -1)
            if target < 0 or target >= len(self._items) or \
                    self._items[target]["status"] != "queued":
                return self.snapshot()
            self._items[index], self._items[target] = \
                self._items[target], self._items[index]
            return self.snapshot()

    def set_paused(self, paused):
        with self._lock:
            self._paused = bool(paused)
            if not self._paused:
                self._ensure_worker()
            return self.snapshot()

    def clear_history(self):
        with self._lock:
            count = len(self._history)
            self._history = []
            self._save_history()
            return count

    # -- worker --------------------------------------------------------
    def _ensure_worker(self):
        if self._worker is not None and self._worker.is_alive():
            return
        self._worker = threading.Thread(
            target=self._work, daemon=True,
            name="amvfx-render-queue")
        self._worker.start()

    def _finish_locked(self, item):
        self._items = [i for i in self._items
                       if i["id"] != item["id"]]
        self._cancel.pop(item["id"], None)
        record = self._public(item)
        self._history.insert(0, record)
        self._history = self._history[:MAX_HISTORY]
        self._save_history()

    def _work(self):
        try:
            self._work_loop()
        finally:
            # Restart race: an enqueue/resume that landed while
            # this worker was exiting saw a live thread and did
            # not spawn a new one. If work is waiting, hand off.
            with self._lock:
                waiting = not self._paused and any(
                    i["status"] == "queued" for i in self._items)
                if waiting and self._worker is \
                        threading.current_thread():
                    self._worker = None
                    self._ensure_worker()

    def _work_loop(self):
        while True:
            with self._lock:
                if self._paused:
                    return
                item = next((i for i in self._items
                             if i["status"] == "queued"), None)
                if item is None:
                    return
                item["status"] = "running"
                item["started_at"] = time.time()
                item["stage"] = "Starting…"
                item["percent"] = max(item["percent"], 2)
                event = threading.Event()
                self._cancel[item["id"]] = event
                payload = copy.deepcopy(item["payload"])

            def progress(message, fraction=None, _item=item):
                with self._lock:
                    _item["stage"] = str(message)[:300]
                    try:
                        frac = float(fraction)
                    except (TypeError, ValueError):
                        frac = None
                    if frac is not None and frac == frac and \
                            frac not in (float("inf"),
                                         float("-inf")):
                        pct = int(round(
                            max(0.0, min(1.0, frac)) * 100))
                        _item["percent"] = max(
                            _item["percent"], pct)

            try:
                result = self._runner(
                    item["kind"], payload, progress, event)
            except Exception as exc:
                from .pipeline import CancelledError
                with self._lock:
                    if isinstance(exc, CancelledError) or \
                            event.is_set():
                        item["status"] = "cancelled"
                        item["stage"] = (
                            "Cancelled — stopped at a frame "
                            "checkpoint; the previous render (if "
                            "any) is untouched")
                    else:
                        item["status"] = "error"
                        item["stage"] = f"Error: {exc}"
                    item["error"] = str(exc)
                    item["finished_at"] = time.time()
                    self._finish_locked(item)
                continue
            with self._lock:
                item["status"] = "done"
                item["percent"] = 100
                item["stage"] = "Done"
                item["result"] = _summary(result)
                item["finished_at"] = time.time()
                self._finish_locked(item)


def default_history_path():
    return os.path.join(_settings.user_dir(),
                        "render_queue.json")
