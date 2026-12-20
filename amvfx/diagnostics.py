"""Opt-in diagnostics export: one JSON bundle, no footage.

Research #16: a user reporting a bug can hand over version, system
check, settings, recent job summaries and the host-extension sync
report in one file -- generated only when they ask (desktop Updates
button, ``python -m amvfx diagnostics``, POST /api/diagnostics),
never sent anywhere by AMVFX itself.

Privacy rules, enforced by construction and pinned by tests:

- NO footage or frames: job data is a whitelist summary of history
  entries and manifest.json *metadata* (passes, frame count, fps,
  resolution, warnings count). Frame files are never read, no
  thumbnails/previews/contact sheets, no embedded image data --
  keys that could carry it are dropped by the sanitizer.
- No paths beyond basenames: every string that looks like a path
  (POSIX, Windows drive/UNC, ~/...) is reduced to its final
  component, including paths embedded in longer sentences
  (system-check details, error strings).
- No secrets: keys naming a token/secret/password/api key/auth/
  credential/cookie are dropped, URL query strings (where tokens
  ride) are stripped, data URIs and long base64 blobs are
  redacted, and settings are limited to the known settings keys
  (an unknown key in a hand-edited settings.json cannot ride
  along).
- Read-only: building the bundle writes nothing. The host sync
  section is host_extensions.host_sync_status(), not a sync.
"""
import json
import math
import os
import platform
import re
import sys
from datetime import datetime, timezone

_SECRET_KEY = re.compile(
    r"(token|secret|passw|api[_-]?key|auth|credential|cookie|"
    r"private[_-]?key|bearer|session)", re.IGNORECASE)
# Keys that could carry pixels/footage, however a manifest or a
# future report names them.
_FRAME_KEY = re.compile(
    r"(frame[_-]?(data|image|bytes)|image[_-]?(data|bytes)|"
    r"thumbnail|preview[_-]?(image|data)|contact[_-]?sheet|"
    r"data[_-]?uri|base64|pixels|footage)", re.IGNORECASE)
# A path inside a longer string: Windows drive/UNC, ~/..., or a
# POSIX absolute path with at least one more component. The match
# stops at whitespace/quotes/brackets so the sentence around it
# survives; only the basename is kept.
_PATH_IN_TEXT = re.compile(
    r"(?<![\w.-])(?:[A-Za-z]:[\\/]|\\\\|~/|/)"
    # Segments may contain spaces ("After Effects 2026/Scripts")
    # as long as a slash follows the spaced segment.
    r"(?:[^\s\"'<>|()\[\]{}\\/]+"
    r"(?: [A-Za-z0-9][^\s\"'<>|()\[\]{}\\/]*)*[\\/])+"
    r"([^\s\"'<>|()\[\]{}\\/]+)")
_BARE_PATH = re.compile(
    r"^(?:[A-Za-z]:[\\/]|\\\\|~/|/|\.{1,2}[\\/])")
_URL = re.compile(r"https?://[^\s\"'<>]+", re.IGNORECASE)
_LONG_BLOB = re.compile(r"^[A-Za-z0-9+/=_-]{200,}$")


def _basename(value):
    text = str(value).replace("\\", "/").rstrip("/")
    return text.rsplit("/", 1)[-1] if text else ""


def sanitize_string(text):
    """One string made safe: data URIs / long blobs redacted, URL
    query+fragment stripped, paths reduced to basenames."""
    text = str(text)
    if text.strip().lower().startswith("data:"):
        return "[redacted: embedded data]"
    if _LONG_BLOB.match(text.strip()):
        return "[redacted: long encoded blob]"
    # URLs first, parked behind placeholders: a query string is
    # where tokens ride, and the path rule below would mangle
    # https://host/a/b into "httpb". Only scheme+host survive --
    # the path can name a private repo/folder too.
    urls = []

    def _clean_url(match):
        url = match.group(0).split("?", 1)[0].split("#", 1)[0]
        url = re.sub(r"://[^/@\s]+@", "://", url)
        urls.append(re.match(r"https?://[^/\s]+", url,
                             re.IGNORECASE).group(0))
        return f"\x00{len(urls) - 1}\x00"
    text = _URL.sub(_clean_url, text)
    if _BARE_PATH.match(text.strip()) and " " not in text.strip():
        text = _basename(text.strip())
    else:
        text = _PATH_IN_TEXT.sub(lambda m: m.group(1), text)
        # Relative file paths (AE/AMVFX_Panel.jsx,
        # Documents/Adobe/panel.jsx): the final component's
        # extension is what separates a path from alpha/depth.
        text = re.sub(
            r"(?:[\w.-]+[\\/])+([\w.-]+\.[A-Za-z0-9]{1,8})\b",
            r"\1", text)
    for i, url in enumerate(urls):
        text = text.replace(f"\x00{i}\x00", url)
    return text


def sanitize(value, _depth=0):
    """Recursively sanitize any JSON-shaped value for the bundle.

    Dict keys naming secrets or frame/footage data are dropped
    outright; strings go through sanitize_string; lists are
    capped; non-finite floats and non-JSON types degrade to
    strings (then sanitized) instead of breaking the export."""
    if _depth > 12:
        return "[truncated]"
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            name = str(key)
            # The bundle's own privacy flags name what is absent;
            # they are booleans, not footage.
            if name in ("contains_footage", "contains_frames"):
                out[name] = bool(item)
                continue
            if _SECRET_KEY.search(name) or _FRAME_KEY.search(name):
                continue
            out[name] = sanitize(item, _depth + 1)
        return out
    if isinstance(value, (list, tuple)):
        return [sanitize(item, _depth + 1)
                for item in list(value)[:100]]
    if isinstance(value, str):
        return sanitize_string(value)
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else str(value)
    return sanitize_string(str(value))


def sanitize_settings(settings):
    """Known settings keys only, sanitized. hero_media /
    last_job_dir are paths on the user's machine: basename only
    (empty stays empty, so 'not set' still reads as not set)."""
    from . import settings as user_settings
    settings = settings if isinstance(settings, dict) else {}
    out = {}
    for key in user_settings.DEFAULT_SETTINGS:
        if key not in settings:
            continue
        value = settings[key]
        if key in ("hero_media", "last_job_dir"):
            out[key] = _basename(value) if value else ""
        else:
            out[key] = sanitize(value)
    return out


def _manifest_summary(folder):
    """Whitelist summary of a job folder's manifest.json metadata.
    Reads manifest.json only -- never a frame, preview or contact
    sheet. None when there is no readable manifest."""
    if not folder or not isinstance(folder, str):
        return None
    try:
        with open(os.path.join(folder, "manifest.json"),
                  encoding="utf-8") as f:
            manifest = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(manifest, dict):
        return None
    exports = manifest.get("exports")
    exports = exports if isinstance(exports, dict) else {}
    warnings = manifest.get("warnings")
    scene_cuts = manifest.get("scene_cuts")
    summary = {
        "app_version": manifest.get("app_version"),
        "input": _basename(manifest.get("input") or ""),
        "kind": manifest.get("kind"),
        "frames": manifest.get("frames"),
        "fps": manifest.get("fps"),
        "resolution": manifest.get("resolution"),
        "profile": manifest.get("profile"),
        "device": manifest.get("device"),
        "alpha_source_effective":
            manifest.get("alpha_source_effective"),
        "depth_polarity": manifest.get("depth_polarity"),
        "normal_format": manifest.get("normal_format"),
        "passes": manifest.get("passes"),
        "scene_cut_count": (len(scene_cuts)
                            if isinstance(scene_cuts, list)
                            else None),
        "warning_count": (len(warnings)
                          if isinstance(warnings, list)
                          else None),
        "output_mode": exports.get("output_mode"),
        "image_format": exports.get("image_format"),
        "video_container": exports.get("video_container"),
        "video_codec": exports.get("video_codec"),
        "exr_companion": exports.get("exr_companion"),
        "resumed": manifest.get("resumed"),
    }
    return sanitize({k: v for k, v in summary.items()
                     if v is not None})


def job_summary(entry):
    """One recent-job row: history fields whitelisted, paths as
    basenames, plus the manifest metadata summary when the job
    folder still has one."""
    entry = entry if isinstance(entry, dict) else {}
    folder = entry.get("output")
    row = {
        "time": entry.get("time"),
        "input": _basename(entry.get("input") or ""),
        "profile": entry.get("profile"),
        "passes": entry.get("passes"),
        "frames": entry.get("frames"),
        "resolution": entry.get("resolution"),
        "output_folder": _basename(folder or ""),
        "output_mode": entry.get("output_mode"),
        "resumed": entry.get("resumed"),
        "status": entry.get("status"),
        "manifest": _manifest_summary(folder),
    }
    return sanitize({k: v for k, v in row.items()
                     if v is not None})


def diagnostics_bundle(app_dir=None, settings=None, history_entries=None,
                       system_report=None, host_sync_report=None,
                       max_jobs=10):
    """Build the bundle. Every section is injectable for tests;
    None means read the real machine (read-only). The whole bundle
    passes through sanitize() as a final guard, so a future
    section cannot leak a path or secret by forgetting to."""
    from . import __version__, history, model_licences
    from . import settings as user_settings
    from . import system_check as system_check_mod
    app_dir = app_dir or system_check_mod.default_app_dir()
    if settings is None:
        settings = user_settings.load_settings()
    if history_entries is None:
        history_entries = history.annotate_history(
            history.load_history())
    if system_report is None:
        # Check the provider/precision the stored settings will
        # actually use, not auto defaults.
        _s = settings if isinstance(settings, dict) else {}
        system_report = system_check_mod.system_check(
            app_dir, device=_s.get("device") or "auto",
            provider_preference=_s.get("onnx_provider") or "auto",
            fp16=_s.get("onnx_fp16") is True)
    if host_sync_report is None:
        from . import host_extensions
        host_sync_report = host_extensions.host_sync_status(app_dir)
    manifest = model_licences.licence_manifest()
    bundle = {
        "amvfx_diagnostics": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(
            timespec="seconds"),
        "opt_in": True,
        "privacy": {
            "contains_footage": False,
            "contains_frames": False,
            "paths": "basenames only",
            "secrets": "redacted/dropped",
            "note": "Generated only because you asked for it; "
                    "AMVFX does not send this anywhere. Review "
                    "it before sharing.",
        },
        "version": __version__,
        "platform": {
            "system": platform.system(),
            "release": platform.release(),
            "machine": platform.machine(),
            "python": sys.version.split()[0],
        },
        "system_check": system_report,
        "settings": sanitize_settings(settings),
        "recent_jobs": [job_summary(entry)
                        for entry in
                        list(history_entries or [])[:max_jobs]],
        "host_sync_report": host_sync_report,
        "model_licences": {
            "summary": manifest["summary"],
            "wired_gate": manifest["wired_gate"],
            "wired_models": [
                {"id": r["id"], "license": r["license"],
                 "commercial_class": r["commercial_class"]}
                for r in manifest["models"] if r["wired"]],
        },
    }
    return sanitize(bundle)
