"""Project file (.amvfxproj, bundle 19): the whole workspace in
one JSON document -- jobs, Generate fields, Relight settings,
Color Correction stack, timeline, app settings and any queued
renders -- so a session can be saved, shared and reopened.

The engine validates/cleans every project on save AND on open
(``validate_project``): kind/schema are checked, the CC stack
goes through ``effects.validate_stack``, the timeline through
``timeline.validate_timeline``, settings are filtered to known
keys, and missing job folders are named as warnings (a project
opened on another machine still loads; its paths just point at
folders that are not there yet). Nothing in a project file is
executed, and opening one never starts a render: queued renders
are restored into a PAUSED render queue for the user to resume.
"""
import copy
import os
import re
import time

PROJECT_KIND = "amvfx-project"
PROJECT_SCHEMA = 1
EXTENSION = ".amvfxproj"
MAX_TEXT_BYTES = 16 * 1024 * 1024

# Workspace field ids the renderer may carry (Generate / Relight
# output / CC header). Values are plain scalars; anything else
# is dropped by name so a hand-edited file cannot smuggle
# objects into DOM fields.
FIELD_IDS = frozenset({
    "gen-input", "gen-profile", "gen-device", "gen-onnx-provider",
    "gen-onnx-fp16", "gen-speed-profile", "gen-alpha-size",
    "gen-depth-size", "gen-alpha-source", "gen-depth-polarity",
    "gen-marigold-steps", "gen-encode-preset", "gen-alpha-quality",
    "gen-keep-blinks", "gen-settings-in-output-name",
    "gen-start", "gen-end", "gen-max-width", "gen-output-mode",
    "gen-exr-companion", "gen-imgfmt", "gen-container",
    "gen-codec", "gen-crf", "gen-fps", "gen-collision",
    "gen-resume", "rel-output-mode", "rel-imgfmt",
    "rel-container", "rel-codec", "rel-crf", "rel-also-exr",
    "rel-custom-name", "cc-export-mode", "cc-match-strength",
    "cc-frame",
    # Bundle 24 render work area (the renderer has collected
    # these since v0.282.0; without them here the engine dropped
    # all three as unknown and a reopened project silently
    # rendered the whole job).
    "rel-wa-use", "rel-wa-in", "rel-wa-out",
})
_JOB_KEYS = ("generate_input", "relight_job", "cc_job",
             "stage_character", "stage_background",
             # Which job the work area belongs to: Relight and CC
             # can point at different jobs, and guessing
             # cc-else-relight applied one job's range to the other.
             "work_area_job")


def _scalar(value):
    return isinstance(value, (str, int, float, bool)) and \
        not (isinstance(value, float)
             and (value != value or value in
                  (float("inf"), float("-inf"))))


def _clean_fields(fields, warnings):
    if fields is None:
        return {}
    if not isinstance(fields, dict):
        raise ValueError("project workspace.fields must be an "
                         "object of field values")
    out = {}
    for key, value in fields.items():
        if key not in FIELD_IDS:
            warnings.append(f"unknown workspace field {key!r} "
                            "dropped")
            continue
        if not _scalar(value):
            warnings.append(f"workspace field {key!r} was not a "
                            "plain value -- dropped")
            continue
        out[key] = value[:4096] if isinstance(value, str) else value
    return out


def _clean_settings(settings_in, warnings):
    from . import settings as user_settings
    if settings_in is None:
        return {}
    if not isinstance(settings_in, dict):
        raise ValueError("project workspace.settings must be an "
                         "object")
    known = set(user_settings.DEFAULT_SETTINGS)
    out = {}
    for key, value in settings_in.items():
        if key not in known:
            warnings.append(f"unknown setting {key!r} dropped")
            continue
        # The CC autosave draft belongs to the live session, not
        # the project (the project's own stack is the grade).
        # Recent-project snapshots likewise belong to the live
        # session: carrying them inside a project would recurse
        # (recents of recents) and bloat every saved file.
        if key in ("cc_draft", "cc_draft_parked",
                   "recent_projects"):
            continue
        default = user_settings.DEFAULT_SETTINGS[key]
        # Type must match the default's shape (bool is not int):
        # a hand-edited project must not poison applySettings.
        if isinstance(default, bool):
            ok_type = isinstance(value, bool)
        elif isinstance(default, (int, float)):
            ok_type = isinstance(value, (int, float)) and \
                not isinstance(value, bool)
        elif default is None:
            ok_type = value is None or _scalar(value)
        else:
            ok_type = isinstance(value, type(default))
        if not ok_type:
            warnings.append(
                f"setting {key!r} had the wrong type -- dropped")
            continue
        out[key] = copy.deepcopy(value)
    return out


def _clean_queue(queue, warnings):
    from . import render_queue
    if queue is None:
        return []
    if not isinstance(queue, list):
        raise ValueError("project workspace.render_queue must be "
                         "a list")
    out = []
    for i, entry in enumerate(queue[:render_queue.MAX_QUEUED]):
        if not isinstance(entry, dict) or \
                not isinstance(entry.get("payload"), dict):
            warnings.append(f"queued render {i + 1} was not an "
                            "object with a payload -- dropped")
            continue
        try:
            kind = render_queue.canonical_kind(entry.get("kind"))
        except ValueError as exc:
            warnings.append(f"queued render {i + 1}: {exc} -- "
                            "dropped")
            continue
        out.append({"kind": kind,
                    "label": str(entry.get("label") or "")[:160],
                    "payload": copy.deepcopy(entry["payload"])})
    if len(queue) > render_queue.MAX_QUEUED:
        warnings.append(
            f"project carried {len(queue)} queued renders; "
            f"only the first {render_queue.MAX_QUEUED} kept")
    return out


def validate_project(project):
    """Cleaned project dict + warnings, or ValueError naming the
    problem. Used for both save (renderer -> file) and open
    (file -> renderer) so the two directions cannot drift."""
    if not isinstance(project, dict):
        raise ValueError("project file must contain a JSON object")
    if project.get("kind") != PROJECT_KIND:
        raise ValueError(
            f"this is not an AMVFX project file (kind "
            f"{project.get('kind')!r}, expected {PROJECT_KIND!r})")
    schema = project.get("schema")
    if schema != PROJECT_SCHEMA:
        raise ValueError(
            f"project schema {schema!r} is not supported by "
            f"this build (reads schema {PROJECT_SCHEMA}) -- "
            "open it with the AMVFX version that saved it")
    workspace = project.get("workspace")
    if not isinstance(workspace, dict):
        raise ValueError("project has no workspace object")
    warnings = []

    jobs_in = workspace.get("jobs") or {}
    if not isinstance(jobs_in, dict):
        raise ValueError("project workspace.jobs must be an object")
    jobs = {}
    for key in _JOB_KEYS:
        value = jobs_in.get(key)
        jobs[key] = value[:4096] if isinstance(value, str) else ""
        if jobs[key] and key != "generate_input" and \
                not os.path.isdir(jobs[key]):
            warnings.append(
                f"job folder not found on this machine: "
                f"{jobs[key]} (kept in the project; relink by "
                "picking the folder again)")
    if jobs["generate_input"] and \
            not os.path.exists(jobs["generate_input"]):
        warnings.append(
            f"Generate input not found on this machine: "
            f"{jobs['generate_input']}")

    relight_in = workspace.get("relight") or {}
    if not isinstance(relight_in, dict):
        raise ValueError("project workspace.relight must be an "
                         "object")
    relight_settings = relight_in.get("settings")
    if relight_settings is not None:
        if not isinstance(relight_settings, dict):
            raise ValueError("project relight settings must be "
                             "an object")
        from . import relight as relight_mod
        normalized = relight_mod.RelightSettings.from_dict(
            relight_settings)
        relight_settings = normalized.to_dict()
        warnings.extend(
            f"relight setting adjusted: {a}"
            for a in normalized.adjustments)

    color_in = workspace.get("color") or {}
    if not isinstance(color_in, dict):
        raise ValueError("project workspace.color must be an "
                         "object")
    from . import effects
    stack = effects.validate_stack(color_in.get("stack") or [])
    colour_mgmt = effects.validate_colour_mgmt(
        color_in.get("colour_mgmt"))

    timeline = workspace.get("timeline")
    if timeline is not None:
        from . import timeline as timeline_mod
        report = timeline_mod.validate_timeline(timeline)
        if not report["ok"]:
            raise ValueError(
                "project timeline is invalid: " +
                "; ".join(report["errors"][:5]))
        warnings.extend(f"timeline: {w}"
                        for w in report["warnings"][:5])
        timeline = copy.deepcopy(timeline)

    name = str(project.get("name") or "Untitled project")[:160]
    cleaned = {
        "kind": PROJECT_KIND,
        "schema": PROJECT_SCHEMA,
        "name": name,
        "saved_at": str(project.get("saved_at") or
                        time.strftime("%Y-%m-%d %H:%M:%S"))[:64],
        "app_version": str(project.get("app_version") or "")[:32],
        "workspace": {
            "jobs": jobs,
            "fields": _clean_fields(workspace.get("fields"),
                                    warnings),
            "relight": {
                "settings": relight_settings,
                "preset": str(relight_in.get("preset") or "")[:160],
            },
            "color": {
                "stack": stack,
                "colour_mgmt": colour_mgmt,
                "selected_preset": str(
                    color_in.get("selected_preset") or "")[:160],
            },
            "timeline": timeline,
            "settings": _clean_settings(
                workspace.get("settings"), warnings),
            "render_queue": _clean_queue(
                workspace.get("render_queue"), warnings),
        },
    }
    return {"project": cleaned, "warnings": warnings,
            "filename": project_filename(name)}


def project_filename(name):
    safe = re.sub(r"[^A-Za-z0-9 _-]+", "",
                  str(name or "")).strip() or "amvfx-project"
    return safe.replace(" ", "_") + EXTENSION


def parse_project_text(text):
    """Parse + validate .amvfxproj file text (size-capped)."""
    import json
    if not isinstance(text, str) or not text.strip():
        raise ValueError("project file is empty")
    if len(text.encode("utf-8", "ignore")) > MAX_TEXT_BYTES:
        raise ValueError(
            f"project file is over {MAX_TEXT_BYTES // (1024 * 1024)}"
            " MB -- refusing to open it")
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise ValueError(f"project file is not valid JSON ({exc})")
    return validate_project(data)
