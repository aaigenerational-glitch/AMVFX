"""User settings, custom presets and the extension registry.

Everything user-owned lives OUTSIDE the app payload in ~/.amvfx/ so
updates and reinstalls never touch it:

  ~/.amvfx/settings.json        theme / nav / animation / update prefs
  ~/.amvfx/custom_presets.json  user's own relight presets
  ~/.amvfx/extensions/*.json    third-party extension manifests
  ~/.amvfx/history.json         job history (existing)

The updater and installer preserve this whole folder, plus the venv
and the model cache; a model is only removed when a new release's
model manifest says it was replaced/removed, and the user is told.
"""
import json
import math
import os
import re
import tempfile
import threading

# The desktop engine is a ThreadingHTTPServer: a Generate job
# persisting its output module can overlap a Relight/Generate
# control change.  update_settings is read-modify-write, so without
# this lock both merge over the same stale base and the later write
# silently loses the earlier patch.  Custom presets/looks and the
# extension toggle are the same read-modify-write shape over
# kept-forever user data, so they share the lock: two overlapping
# preset saves used to each load the same base dict and the later
# write silently dropped the other preset.  RLock: update -> save
# and import -> save re-enter.
_SETTINGS_LOCK = threading.RLock()


def _user_data_locked(fn):
    """Hold the user-data lock for a whole read-modify-write."""
    import functools

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        with _SETTINGS_LOCK:
            return fn(*args, **kwargs)

    return wrapper

DEFAULT_SETTINGS = {
    "theme": "midnight",          # midnight|sakura|neon|mono|sunset|forest|custom
    "accent": "#ff2e63",
    "accent2": "#08d9d6",
    "nav_layout": "vertical",     # vertical | horizontal
    "density": "comfortable",     # comfortable | compact
    "animations": True,
    "motion": "system",           # system | full | reduced (OS pref)
    "hero_media": "",             # user's own anime edit clip/gif for hero
    "auto_update": True,
    "update_interval_hours": 24,
    "update_countdown_seconds": 60,
    "last_update_check": 0,
    "extensions_enabled": {},
    "last_job_dir": "",
    # Recent media (v0.318.0): newest-first {path, kind, at}
    # clips/jobs for one-click reopen in Generate (max 12).
    "recent_media": [],
    "profile": "lite",
    "device": "auto",             # auto | gpu | cpu
    "onnx_provider": "auto",      # auto | cuda | directml | coreml | cpu
    "torch_device": "auto",       # auto | cuda | cpu (Marigold/MoGe leg)
    "onnx_fp16": False,           # opt-in FP16 where the provider supports it
    "alpha_quality": False,       # legacy: force BiRefNet 1024 alpha
    "speed_profile": "balanced",  # ultra | speed | balanced | quality
    "alpha_size": 0,              # 0=profile | 512 | 1024
    "depth_size": 0,              # 0=profile | 256 | 384 | 518
    "depth_polarity": "near-white",  # near-white (1=near) | near-black (exported depth only)
    "alpha_source": "auto",       # auto | input (still passthrough) | model | chroma
    "marigold_steps": 0,          # 0=profile | 1-100
    "encode_preset": "",          # ''=profile | x264 preset name
    "keep_blinks": True,          # region guard: blink-sized motion breaks a hold
    "settings_in_output_name": False,  # opt-in: _amvfx_<profile>_a<alpha>_d<depth> job folder
    "temporal_deflicker": 0.0,    # opt-in EMA strength 0-0.9 for depth/normal (0=off)
    "collision_policy": "overwrite",  # overwrite | version | fail
    "resume": True,               # reuse verified identical job
    "output_mode": "sequence",    # sequence | video | exr (exclusive)
    "exr_companion": False,       # multi-layer EXR alongside primary
    "image_format": "png",        # png | jpeg | tiff
    "video_container": "mp4",     # mp4 | mov | mkv | webm
    "video_codec": "h264",        # h264 | h265 | prores | vp9
    "video_crf": 18,
    "export_fps": 0,              # 0 = source fps
    "max_width": 0,               # 0 = source width (downscale cap)
    "relight_output_mode": "sequence",  # sequence | video (exclusive)
    "relight_image_format": "png",      # png | jpeg | tiff
    "relight_video_container": "mp4",   # mp4 | mov | mkv | webm
    "relight_video_codec": "h264",      # h264 | h265 | prores | vp9
    "relight_video_crf": 18,
    # AE-style Format Options per side (Generate / Relight), each
    # a dict validated by output_module.validate_options; empty =
    # backend defaults. also_exr is the Relight EXR companion.
    "output_options": {"gen": {}, "rel": {}},
    "also_exr": False,
    # Explicit Generate pass selection (bundle 10 cards); []
    # means "profile defaults" (lite five / gpu nine), never an
    # empty job -- the renderer omits passes entirely then.
    "passes": [],
    # Per-pass model choice (v0.315.1): {pass: model_id} among
    # wired models; {} = profile defaults. Validated below.
    "model_choices": {},
    # Workspace layout (bundle 13): where the user left the app --
    # last section, per-panel collapse states (panel key -> open),
    # whether the first-run tour is done, and the Color Correction
    # chain autosave draft ({} = no draft; otherwise
    # {name, job_dir, frame, saved_at, stack}). All renderer-owned
    # state, validated below so a hand-edited file cannot poison
    # startup or resurrect a corrupt chain.
    "last_section": "home",
    "panel_states": {},
    "onboarding_done": False,
    "cc_draft": {},
    # Drafts the user kept for later instead of restoring or
    # discarding at the recovery banner (max 4, oldest first).
    # Their own slot, so declining to restore never pauses
    # autosave of the current chain or overwrites the kept one.
    "cc_draft_parked": [],
    # Studio view prefs (bundle 15): chain cards vs node graph,
    # scope layout, vectorscope skin-tone line. Renderer-owned,
    # validated as enums/bool below.
    "cc_chain_view": "cards",     # cards | nodes
    "cc_scope_layout": "single",  # single | 2up | 4up
    "cc_scope_skin_tone": False,
    # Studio panel layout (bundle 21): splitter column widths for
    # the Color Correction / Relight studios (px, clamped below)
    # plus the shared preview-guides mode. {} = defaults. Focus
    # mode and the Relight reference frame are session-only and
    # deliberately never stored (a restart must not reopen with
    # panels hidden or a stale reference over a new clip).
    "studio_layout": {},
    # Favourite / recent Color Correction tools (bundle 22):
    # effect ids, favourites in the order starred, recents
    # newest-first. Renderer-owned, validated below so a
    # hand-edited file cannot inject junk rows into the Tools
    # browser; unknown ids are kept (a later build may restore
    # the effect) and simply not rendered.
    "cc_tool_favourites": [],
    "cc_tool_recents": [],
    # Relight <-> Color Correction frame sync (bundle 23):
    # stepping/playing/scrubbing in one studio moves the other
    # studio's playhead to the same frame of the same job.
    "studio_frame_sync": True,
    # Recent projects (bundle 23): newest-first snapshots of
    # saved/opened .amvfxproj workspaces so Home can reopen one
    # in a click. Each entry is {name, saved_at, project} and
    # the project goes through project.validate_project below;
    # a snapshot is never trusted raw on reopen either (the
    # renderer re-validates through /api/project/validate).
    "recent_projects": [],
    # Proxy preview quality (bundle 24): how wide the Relight /
    # Color Correction live previews render. proxy=480px,
    # balanced=960px, full=source width. Preview only -- renders
    # always use full resolution. Balanced is the default: CC
    # used to grade every preview at full source width (slow on
    # 4K jobs) while Relight was capped at 720 with no choice.
    "preview_quality": "balanced",  # proxy | balanced | full
}

# Preview width per quality (0 = source width / full).
PREVIEW_QUALITY_WIDTHS = {"proxy": 480, "balanced": 960,
                          "full": 0}

# Mirrors pipeline.ALL_PASSES (kept local: settings must not
# import the pipeline/model stack just to validate a list).
# tests/test_polish_bundle10.py pins the two equal.
PASS_NAMES = ("source", "alpha", "depth", "normal", "basecolor",
              "roughness", "metallic", "specular", "ao")


def _default_settings():
    """Fresh defaults (output_options is nested -- a shallow copy
    would share it with DEFAULT_SETTINGS and let one caller mutate
    every later load)."""
    import copy
    return copy.deepcopy(DEFAULT_SETTINGS)

_ENUMS = {
    # sunset/forest were offered in the desktop UI + CSS but
    # missing here, so those two theme buttons reverted to
    # midnight on the save response and never persisted.
    "theme": {"midnight", "sakura", "neon", "mono", "sunset",
              "forest", "custom"},
    "nav_layout": {"vertical", "horizontal"},
    "density": {"comfortable", "compact"},
    "motion": {"system", "full", "reduced"},
    "profile": {"lite", "gpu"},
    "depth_polarity": {"near-white", "near-black"},
    "alpha_source": {"auto", "input", "model", "chroma"},
    "speed_profile": {"ultra", "speed", "balanced", "quality"},
    "encode_preset": {"", "ultrafast", "superfast", "veryfast",
                      "faster", "fast", "medium", "slow", "slower",
                      "veryslow"},
    "device": {"auto", "gpu", "cpu"},
    "onnx_provider": {"auto", "cuda", "directml", "coreml", "cpu"},
    "torch_device": {"auto", "cuda", "cpu"},
    "collision_policy": {"overwrite", "version", "fail"},
    "relight_output_mode": {"sequence", "video"},
    "relight_image_format": {"png", "jpeg", "tiff"},
    "relight_video_container": {"mp4", "mov", "mkv", "webm"},
    "relight_video_codec": {"h264", "h265", "prores", "vp9"},
    "output_mode": {"sequence", "video", "exr"},
    "last_section": {"home", "workspace", "timeline",
                     "generate", "relight", "stage",
                     "color", "presets", "models", "extensions",
                     "updates", "latest", "archive", "settings",
                     # UI redo (v0.313.0) sections; old values kept
                     # so a pre-redo settings file still validates.
                     "export", "library", "system"},
    "image_format": {"png", "jpeg", "tiff"},
    "video_container": {"mp4", "mov", "mkv", "webm"},
    "video_codec": {"h264", "h265", "prores", "vp9"},
    "cc_chain_view": {"cards", "nodes"},
    "cc_scope_layout": {"single", "2up", "4up"},
    "preview_quality": {"proxy", "balanced", "full"},
}
_BOOL_KEYS = {"animations", "auto_update", "exr_companion",
              "alpha_quality", "resume", "keep_blinks",
              "settings_in_output_name", "onnx_fp16", "also_exr",
              "onboarding_done", "cc_scope_skin_tone",
              "studio_frame_sync"}
# export_fps is a float end to end (23.976 / 29.97 are standard
# rates; pipeline + API accept them).  It used to sit in
# _INT_RANGES, so a stored 23.976 silently truncated to 23 and the
# restored Generate tab exported at the wrong rate.
_FLOAT_RANGES = {  # key: (min, max)
    "export_fps": (0, 240),
    # Mirrors pipeline.TEMPORAL_DEFLICKER_MAX: 1.0 would freeze
    # the depth/normal at frame 0 for the whole shot.
    "temporal_deflicker": (0, 0.9),
}
_INT_RANGES = {  # key: (min, max)
    "update_interval_hours": (1, 24 * 30),
    "update_countdown_seconds": (0, 3600),
    "last_update_check": (0, 4102444800),
    "video_crf": (0, 51),
    "alpha_size": (0, 1024),
    "depth_size": (0, 518),
    "marigold_steps": (0, 100),
    "relight_video_crf": (0, 51),
    "max_width": (0, 16384),
}
# fullmatch semantics: a bare $ also matches before a trailing
# newline, so "#aabbcc\n" used to validate and store the newline.
_HEX = re.compile(r"#[0-9a-fA-F]{6}")


def _validate_cc_draft(value, warn):
    """Clean Color Correction autosave draft, or {} for none.

    The draft is a whole layer chain the renderer will offer to
    restore on restart, so it is held to the same bar as a saved
    preset: JSON-safe, bounded, plain types. A corrupt draft is
    dropped with a warning instead of crashing startup or
    restoring half a chain; the saved stack in the job folder and
    stack presets are untouched either way.
    """
    if value in (None, {}):
        return {}
    if not isinstance(value, dict):
        warn(f"cc_draft={value!r} is not an object -- draft dropped")
        return {}
    stack = value.get("stack")
    if not isinstance(stack, list) or not stack:
        warn("cc_draft has no layer stack -- draft dropped")
        return {}
    if len(stack) > 64:
        warn(f"cc_draft stack has {len(stack)} layers (max 64) "
             "-- draft dropped")
        return {}
    if not all(isinstance(layer, dict) for layer in stack):
        warn("cc_draft stack layers must be objects -- draft dropped")
        return {}
    try:
        clean_stack = _json_safe_settings(stack)
        encoded = json.dumps(clean_stack)
    except (ValueError, TypeError) as exc:
        warn(f"cc_draft stack is not JSON-safe ({exc}) -- "
             "draft dropped")
        return {}
    # 4 MB: a chain carrying an imported 33^3 .cube table
    # (bundle 14) is ~1 MB of JSON; the old 256 KB cap dropped
    # the whole autosave for exactly the chains worth keeping.
    if len(encoded) > 4 * 1024 * 1024:
        warn("cc_draft stack is over 4 MB -- draft dropped")
        return {}
    frame = value.get("frame", 0)
    if isinstance(frame, bool) or not isinstance(frame, (int, float)) \
            or not math.isfinite(frame):
        warn(f"cc_draft frame={frame!r} is not a number -- using 0")
        frame = 0
    mgmt = value.get("colour_mgmt")
    if mgmt is not None and not (
            isinstance(mgmt, dict)
            and set(mgmt) <= {"input", "output"}
            and all(v in ("srgb", "linear", "rec709")
                    for v in mgmt.values())):
        warn("cc_draft colour_mgmt is invalid -- using sRGB")
        mgmt = None
    return {
        "name": str(value.get("name") or "Autosave draft")[:120],
        "job_dir": str(value.get("job_dir") or "")[:4096],
        "frame": max(0, min(1000000, int(frame))),
        "saved_at": str(value.get("saved_at") or "")[:64],
        "stack": clean_stack,
        "colour_mgmt": {"input": (mgmt or {}).get("input",
                                                  "srgb"),
                        "output": (mgmt or {}).get("output",
                                                   "srgb")},
    }


# Studio splitter widths (bundle 21): key -> (min, max) px. The
# renderer mirrors these clamps; a hand-edited width outside the
# range is clamped with a warning, never applied raw (a 4000px
# Looks column would squeeze the preview off screen).
# UI redo (v0.313.0, design R3/R5): rails never squeeze below
# 260px -- the old 180px floor is how pass cards ended up as
# vertical letters. Left rail 260-300, right inspector 300-340.
STUDIO_LAYOUT_WIDTHS = {
    "cc_left": (260, 300), "cc_right": (300, 340),
    "rel_left": (260, 300), "rel_right": (300, 340),
    "rail_left": (260, 300), "rail_right": (300, 340),
}
STUDIO_GUIDES_MODES = ("off", "safe", "thirds", "centre", "all")


def _validate_studio_layout(value, warn):
    """Clean the studio_layout dict, or {} for defaults."""
    if value in (None, {}):
        return {}
    if not isinstance(value, dict):
        warn(f"studio_layout={value!r} is not an object -- "
             "using default panel widths")
        return {}
    out = {}
    for key, raw in value.items():
        if key in STUDIO_LAYOUT_WIDTHS:
            lo, hi = STUDIO_LAYOUT_WIDTHS[key]
            if isinstance(raw, bool) or not isinstance(
                    raw, (int, float)) or not math.isfinite(raw):
                warn(f"studio_layout[{key!r}]={raw!r} is not a "
                     "width in px -- using the default column")
                continue
            clamped = max(lo, min(hi, int(round(raw))))
            if clamped != raw:
                warn(f"studio_layout[{key!r}]={raw!r} is outside "
                     f"{lo}-{hi}px -- clamped to {clamped}")
            out[key] = clamped
        elif key == "guides":
            if isinstance(raw, str) and \
                    raw.strip().lower() in STUDIO_GUIDES_MODES:
                out[key] = raw.strip().lower()
            else:
                warn(f"studio_layout['guides']={raw!r} is not one "
                     f"of {list(STUDIO_GUIDES_MODES)} -- guides off")
        else:
            warn(f"studio_layout[{key!r}] is not a known panel "
                 "setting -- dropped")
    return out


_TOOL_ID_OK = None


def _validate_tool_id_list(value, warn, key, cap):
    """Clean a favourite/recent effect-id list, or []."""
    global _TOOL_ID_OK
    if _TOOL_ID_OK is None:
        import re
        _TOOL_ID_OK = re.compile(r"^[A-Za-z0-9_.-]{1,80}$")
    if value in (None, []):
        return []
    if not isinstance(value, list):
        warn(f"{key}={value!r} is not a list of effect ids -- "
             "using none")
        return []
    out, dropped = [], []
    for item in value:
        if isinstance(item, str) and _TOOL_ID_OK.match(item):
            if item not in out:
                out.append(item)
        else:
            dropped.append(item)
    if dropped:
        warn(f"{key} entries {dropped!r} are not effect ids -- "
             f"dropped, keeping {out!r}")
    if len(out) > cap:
        warn(f"{key} had over {cap} tools -- extra entries "
             "dropped")
        out = out[:cap]
    return out


# Recent-project caps (bundle 23): a project can carry a whole
# .cube LUT table (~1 MB of JSON), so entries are bounded per
# project and in total; the oldest fall off, named in warnings,
# instead of settings.json growing without limit.
RECENT_PROJECTS_MAX = 8
RECENT_PROJECT_MAX_BYTES = 1536 * 1024
RECENT_PROJECTS_MAX_BYTES = 4 * 1024 * 1024


def _validate_recent_projects(value, warn):
    """Clean recent-project snapshots, or [] for none.

    Every entry's project is run through the same
    validate_project the save/open routes use, so a hand-edited
    settings file cannot smuggle an unvalidated workspace into
    the one-click reopen list. Nested settings inside a project
    never carry recent_projects/cc_draft (project.py strips
    them), so snapshots cannot recurse or bloat each other.
    """
    if value in (None, []):
        return []
    if not isinstance(value, list):
        warn(f"recent_projects={value!r} is not a list of "
             "project snapshots -- using none")
        return []
    from . import project as project_mod
    out, seen_names, total = [], set(), 0
    for entry in value:
        if not isinstance(entry, dict) or \
                not isinstance(entry.get("project"), dict):
            warn("recent_projects entry was not a project "
                 "snapshot -- dropped")
            continue
        try:
            cleaned = project_mod.validate_project(
                entry["project"])["project"]
        except Exception as exc:  # invalid snapshot, named
            warn(f"recent_projects entry dropped: {exc}")
            continue
        name = cleaned["name"]
        if name in seen_names:
            warn(f"recent_projects had {name!r} twice -- "
                 "keeping the newest")
            continue
        try:
            size = len(json.dumps(cleaned).encode("utf-8"))
        except (TypeError, ValueError) as exc:
            warn(f"recent project {name!r} is not JSON-safe "
                 f"({exc}) -- dropped")
            continue
        if size > RECENT_PROJECT_MAX_BYTES:
            warn(f"recent project {name!r} is over "
                 f"{RECENT_PROJECT_MAX_BYTES // 1024} KB -- "
                 "not kept in recents (the .amvfxproj file "
                 "still opens normally)")
            continue
        if total + size > RECENT_PROJECTS_MAX_BYTES:
            warn("recent_projects over "
                 f"{RECENT_PROJECTS_MAX_BYTES // (1024 * 1024)} "
                 "MB total -- oldest entries dropped")
            break
        seen_names.add(name)
        total += size
        out.append({"name": name,
                    "saved_at": cleaned["saved_at"],
                    "project": cleaned})
        if len(out) >= RECENT_PROJECTS_MAX:
            if len(value) > RECENT_PROJECTS_MAX:
                warn(f"recent_projects had over "
                     f"{RECENT_PROJECTS_MAX} projects -- "
                     "oldest dropped")
            break
    return out


def validate_settings(data, warnings=None):
    """Coerce a settings dict to known keys with sane types/values.

    A hand-edited or half-written settings.json must never crash the
    app or feed nonsense (crf=999, theme=42) into the UI/encoder:
    bad values fall back to the default, numbers are clamped.
    Repairs used to be silent -- a stored video_crf=999 quietly
    became 51 and an unknown output_mode quietly became sequence,
    so the next generate produced different output than the file
    said with no explanation. Pass a list as ``warnings`` to collect
    one plain-language note per repair (load_settings_with_warnings
    surfaces them in the desktop Generate tab).
    """
    def warn(msg):
        if warnings is not None:
            warnings.append(msg)
    out = _default_settings()
    if not isinstance(data, dict):
        if data is not None:
            warn("settings file was not an object -- defaults restored")
        return out
    for key, value in data.items():
        if key not in DEFAULT_SETTINGS:
            continue
        if key in _ENUMS:
            if isinstance(value, str) and value in _ENUMS[key]:
                out[key] = value
            elif isinstance(value, str) \
                    and value.strip().lower() in _ENUMS[key]:
                # Hand-edited "GPU" / " Video " used to fall back
                # to the default (auto/sequence) with only a
                # warning; normalise the case instead and say so.
                out[key] = value.strip().lower()
                warn(f"{key}={value!r} normalised to "
                     f"{out[key]!r}")
            else:
                warn(f"{key}={value!r} is not a known choice -- "
                     f"using {out[key]!r}")
        elif key in _BOOL_KEYS:
            if isinstance(value, bool):
                out[key] = value
            else:
                warn(f"{key}={value!r} is not true/false -- "
                     f"using {out[key]!r}")
        elif key in _FLOAT_RANGES:
            try:
                if isinstance(value, bool):
                    raise ValueError
                fnum = float(value)
                if not math.isfinite(fnum):
                    raise ValueError
            except (TypeError, ValueError, OverflowError):
                warn(f"{key}={value!r} is not a number -- "
                     f"using {out[key]!r}")
                continue
            lo, hi = _FLOAT_RANGES[key]
            clamped = max(lo, min(hi, fnum))
            # Keep whole rates whole (24, not 24.0) in the file/UI.
            out[key] = int(clamped) if clamped == int(clamped) \
                else clamped
            if clamped != fnum:
                warn(f"{key}={fnum} is outside {lo}-{hi} -- "
                     f"clamped to {out[key]}")
        elif key in _INT_RANGES:
            try:
                if isinstance(value, bool):
                    raise ValueError
                fnum = float(value)
                if not math.isfinite(fnum):
                    raise ValueError
                num = int(fnum)
            except (TypeError, ValueError, OverflowError):
                # int(float("inf")) raises OverflowError, and JSON
                # happily parses Infinity / 1e999 — one such value
                # used to crash update_settings outright and make
                # load_settings drop every preference to defaults.
                warn(f"{key}={value!r} is not a number -- "
                     f"using {out[key]!r}")
                continue
            lo, hi = _INT_RANGES[key]
            out[key] = max(lo, min(hi, num))
            _SIZE_ENUMS = {"alpha_size": (0, 512, 1024),
                      "depth_size": (0, 196, 256, 384, 518)}
            if key in _SIZE_ENUMS and out[key] not in _SIZE_ENUMS[key]:
                # Persisting alpha_size=777 made Generate reject a
                # settings file the app itself saved (audit).
                warn(f"{key}={num} is not one of "
                     f"{list(_SIZE_ENUMS[key])} -- using 0 (profile)")
                out[key] = 0
            if fnum != num:
                # A stored 18.5 CRF used to truncate to 18 with no
                # warning, while the API rejects fractional CRF.
                warn(f"{key}={value!r} is not a whole number -- "
                     f"using {out[key]}")
            elif out[key] != num:
                warn(f"{key}={num} is outside {lo}-{hi} -- "
                     f"clamped to {out[key]}")
        elif key in ("accent", "accent2"):
            if isinstance(value, str) and _HEX.fullmatch(value):
                out[key] = value.lower()
            else:
                warn(f"{key}={value!r} is not a #rrggbb colour -- "
                     f"using {out[key]!r}")
        elif key == "output_options":
            # {"gen": {...}, "rel": {...}}; a flat options dict
            # (older desktop builds sent Generate's options flat)
            # is read as the Generate side. Each field is checked
            # through output_module.validate_options so stored
            # values are exactly what Generate/Relight accept;
            # invalid fields drop to the backend default with a
            # warning instead of poisoning the next render.
            from . import output_module
            if not isinstance(value, dict):
                warn(f"output_options={value!r} is not an object -- "
                     "using Format Options defaults")
                continue
            sides = value
            if not ({"gen", "rel"} & set(value)):
                sides = {"gen": value}
            cleaned = {"gen": {}, "rel": {}}
            for side in ("gen", "rel"):
                raw = sides.get(side)
                if raw is None:
                    continue
                if not isinstance(raw, dict):
                    warn(f"output_options[{side!r}] is not an "
                         "object -- using defaults for that side")
                    continue
                for opt_key, opt_val in raw.items():
                    try:
                        checked = output_module.validate_options(
                            {opt_key: opt_val})
                    except ValueError as exc:
                        warn(f"output_options[{side!r}] "
                             f"{opt_key}={opt_val!r} dropped: {exc}")
                        continue
                    cleaned[side][opt_key] = checked[opt_key]
            out[key] = cleaned
        elif key == "passes":
            if isinstance(value, list):
                chosen, dropped = [], []
                for name in value:
                    if isinstance(name, str) and \
                            name in PASS_NAMES:
                        if name not in chosen:
                            chosen.append(name)
                    else:
                        dropped.append(name)
                out[key] = chosen
                if dropped:
                    warn(f"passes={dropped!r} are not known pass "
                         f"names -- dropped, keeping {chosen!r} "
                         "([] = profile defaults)")
            else:
                warn(f"passes={value!r} is not a list of pass "
                     "names -- using [] (profile defaults)")
        elif key == "model_choices":
            if isinstance(value, dict):
                cleaned = {}
                for pass_name, mid in value.items():
                    if pass_name in PASS_NAMES and \
                            isinstance(mid, str) and mid and \
                            len(mid) <= 80:
                        cleaned[pass_name] = mid
                    else:
                        warn(f"model_choices[{pass_name!r}]="
                             f"{mid!r} is not a pass/model-id "
                             "pair -- dropped")
                out[key] = cleaned
            else:
                warn(f"model_choices={value!r} is not an object "
                     "-- using profile defaults")
        elif key == "panel_states":
            if isinstance(value, dict):
                flags = {}
                for k, v in value.items():
                    key_text = str(k)[:160]
                    if isinstance(v, bool) and key_text:
                        flags[key_text] = v
                    else:
                        warn(f"panel_states[{k!r}]={v!r} is not "
                             "true/false -- ignored (panel uses "
                             "its default collapse state)")
                    if len(flags) >= 200:
                        warn("panel_states had over 200 panels -- "
                             "extra entries dropped")
                        break
                out[key] = flags
            else:
                warn("panel_states was not an object -- ignored")
        elif key == "cc_draft":
            out[key] = _validate_cc_draft(value, warn)
        elif key == "cc_draft_parked":
            if not isinstance(value, list):
                warn(f"cc_draft_parked={value!r} is not a list "
                     "-- kept drafts dropped")
                out[key] = []
            else:
                kept = [d for d in
                        (_validate_cc_draft(v, warn)
                         for v in value) if d]
                if len(kept) > 4:
                    warn(f"cc_draft_parked has {len(kept)} "
                         "drafts (max 4) -- oldest four kept")
                    kept = kept[:4]
                out[key] = kept
        elif key == "studio_layout":
            out[key] = _validate_studio_layout(value, warn)
        elif key == "cc_tool_favourites":
            out[key] = _validate_tool_id_list(
                value, warn, key, 64)
        elif key == "cc_tool_recents":
            out[key] = _validate_tool_id_list(
                value, warn, key, 24)
        elif key == "recent_media":
            if not isinstance(value, list):
                warn(f"recent_media={value!r} is not a list -- "
                     "dropped")
                out[key] = []
            else:
                cleaned, seen = [], set()
                for entry in value:
                    if not isinstance(entry, dict):
                        continue
                    path = entry.get("path")
                    kind = entry.get("kind")
                    if not isinstance(path, str) or not path \
                            or len(path) > 4096 \
                            or kind not in ("clip", "job") \
                            or path in seen:
                        continue
                    seen.add(path)
                    at = entry.get("at")
                    cleaned.append({
                        "path": path, "kind": kind,
                        "at": int(at) if isinstance(
                            at, (int, float))
                        and not isinstance(at, bool) else 0})
                    if len(cleaned) >= 12:
                        break
                out[key] = cleaned
        elif key == "recent_projects":
            out[key] = _validate_recent_projects(value, warn)
        elif key == "extensions_enabled":
            if isinstance(value, dict):
                # Strict bools, like _BOOL_KEYS: bool("false") is
                # True, so a hand-edited "false" silently ENABLED
                # the extension it meant to disable. Non-bool
                # entries are dropped (absence = enabled default)
                # with a warning naming the extension.
                flags = {}
                for k, v in value.items():
                    if isinstance(v, bool):
                        flags[str(k)] = v
                    else:
                        warn(f"extensions_enabled[{k!r}]={v!r} is "
                             "not true/false -- ignored (extension "
                             "uses its enabled default)")
                out[key] = flags
            else:
                warn("extensions_enabled was not an object -- ignored")
        elif isinstance(value, str):  # hero_media, last_job_dir
            out[key] = value[:4096]
            if len(value) > 4096:
                warn(f"{key} was over 4096 characters -- truncated")
        else:
            warn(f"{key}={value!r} is not text -- using {out[key]!r}")
    # Migrate a stored container/codec pair that can never encode
    # (e.g. prores+mp4 saved before the output-module matrix): keep
    # the container, repair the codec to its default.
    from . import output_module
    container, codec = output_module.migrate_video_combo(
        out["video_container"], out["video_codec"])
    if (container, codec) != (out["video_container"],
                              out["video_codec"]):
        warn(f"video_codec={out['video_codec']!r} cannot go in a "
             f"{out['video_container']} container -- using {codec!r}")
    out["video_container"], out["video_codec"] = container, codec
    r_container, r_codec = output_module.migrate_video_combo(
        out["relight_video_container"], out["relight_video_codec"])
    if (r_container, r_codec) != (out["relight_video_container"],
                                   out["relight_video_codec"]):
        warn(f"relight_video_codec={out['relight_video_codec']!r} "
             f"cannot go in a {out['relight_video_container']} "
             f"container -- using {r_codec!r}")
    out["relight_video_container"] = r_container
    out["relight_video_codec"] = r_codec
    # Legacy settings (before alpha_quality was persisted): the GPU
    # profile installs the 1024 alpha model and selecting it in the
    # UI checks the box, but a restored GPU profile never fired
    # that handler, so it silently generated with the lite alpha.
    # Absent key + GPU profile = migrate on; explicit false stays.
    if "alpha_quality" not in data and out["profile"] == "gpu":
        out["alpha_quality"] = True
        warn("GPU profile restored -- high-quality alpha (BiRefNet "
             "1024) enabled to match; untick it in Generate to keep "
             "the lite alpha model")
    return out


def _atomic_write_json(path, data):
    """Write JSON via temp file + os.replace so a crash/power loss
    mid-write can never leave a truncated settings/presets file."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path),
                               prefix=".amvfx-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(data, f, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def user_dir():
    return os.environ.get("AMVFX_USER_DIR") or os.path.join(
        os.path.expanduser("~"), ".amvfx")


def _path(name):
    return os.path.join(user_dir(), name)


def _load_json_file(path):
    """Parse a user JSON file from raw bytes.

    json.loads(bytes) auto-detects UTF-8/16/32 (BOM or null-byte
    pattern), so a settings.json re-saved by Windows Notepad as
    "Unicode" (UTF-16) still loads. Text-mode json.load used the
    locale/UTF-8 encoding, failed on UTF-16, and reported the file
    corrupt -- while _existing_raw_settings parsed the same bytes
    fine, so no .bak was made and the next save destroyed the
    user's real settings. Every user-data loader goes through
    here so "corrupt" means the same thing on read and on save.
    """
    with open(path, "rb") as f:
        return json.loads(f.read())


def _existing_raw_settings(path):
    """Raw settings dict currently on disk, or None.

    A corrupt (unparseable / non-object) file is backed up to
    ``<path>.bak`` here, before save_settings overwrites it: the
    old flow loaded defaults over a corrupt file and the next save
    destroyed the only copy of whatever the user had hand-edited.
    If the backup itself fails, the OSError propagates and nothing
    is overwritten. Caller must hold _SETTINGS_LOCK.
    """
    try:
        with open(path, "rb") as f:
            raw_bytes = f.read()
    except FileNotFoundError:
        return None
    try:
        data = json.loads(raw_bytes)
    except Exception:
        data = None
    if isinstance(data, dict):
        return data
    with open(path + ".bak", "wb") as f:
        f.write(raw_bytes)
        f.flush()
        os.fsync(f.fileno())
    return None


def _user_file_corrupt(path, schema_key, inner_key):
    """Raw bytes of a corrupt custom presets/looks file, else None.

    Corrupt = unparseable, not an object, or a schema wrapper
    whose inner collection is not an object. load_custom_* maps
    all of those to {} (indistinguishable from "none yet"), so
    without this check the next save rewrote the file from the
    empty base and destroyed the only copy -- settings.json got
    .bak protection, the Custom Presets Forever files did not.
    """
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except FileNotFoundError:
        return None
    except OSError:
        return b""
    try:
        data = json.loads(raw)
    except Exception:
        return raw
    if not isinstance(data, dict):
        return raw
    if schema_key in data and not isinstance(data.get(inner_key),
                                             dict):
        return raw
    return None


def _preserve_corrupt_user_file(path, schema_key, inner_key):
    """Back a corrupt presets/looks file up to <path>.bak before
    a write replaces it. Backup failure raises, writing nothing."""
    raw = _user_file_corrupt(path, schema_key, inner_key)
    if raw is None:
        return
    with open(path + ".bak", "wb") as f:
        f.write(raw)
        f.flush()
        os.fsync(f.fileno())


def user_data_warnings():
    """Plain-language warnings for corrupt presets/looks files,
    surfaced in /api/status instead of silently showing none."""
    out = []
    for name, schema_key, inner_key, label in (
            ("custom_presets.json", "amvfx_presets_schema",
             "presets", "custom presets"),
            ("custom_looks.json", "amvfx_looks_schema",
             "looks", "custom looks")):
        path = _path(name)
        if _user_file_corrupt(path, schema_key, inner_key) \
                is not None:
            out.append(
                f"Your {label} file ({path}) is corrupt and "
                f"could not be read, so no {label} are shown. "
                "Saving a new one first backs the corrupt file "
                f"up to {name}.bak so nothing is lost.")
    return out


def load_settings():
    return load_settings_with_warnings()[0]


def load_settings_with_warnings():
    """(settings, repair warnings) for the stored settings.json.

    A corrupt file still never crashes startup -- defaults load --
    but now the user is told what was repaired instead of the app
    silently generating with different settings than the file said.
    """
    try:
        data = _load_json_file(_path("settings.json"))
    except FileNotFoundError:
        return _default_settings(), []
    except Exception:
        return _default_settings(), [
            "settings.json could not be read (corrupt?) -- "
            "defaults restored; the corrupt file will be backed "
            "up to settings.json.bak before it is overwritten; "
            "your presets/models are untouched"]
    warnings = []
    return validate_settings(data, warnings), warnings


def save_settings(settings):
    with _SETTINGS_LOCK:
        path = _path("settings.json")
        # Backs a corrupt file up to settings.json.bak before we
        # overwrite it (raises, writing nothing, if that fails).
        existing = _existing_raw_settings(path)
        merged = validate_settings(settings)
        # Downgrade safety: unknown keys -- written by a newer
        # AMVFX, or carried in the dict being saved -- survive the
        # save instead of being silently deleted by this version's
        # validate_settings, so re-upgrading finds them intact.
        # Known keys always come from the validated merge above.
        preserved = {}
        for source in (existing, settings):
            if isinstance(source, dict):
                for key, value in source.items():
                    if isinstance(key, str) \
                            and key not in DEFAULT_SETTINGS:
                        try:
                            preserved[key] = \
                                _json_safe_settings(value)
                        except (ValueError, TypeError):
                            continue  # not JSON-representable
        _atomic_write_json(path, {**preserved, **merged})
        # App-facing return stays known-keys-only, like
        # load_settings; preserved unknowns live in the file.
        return merged


def update_settings(patch):
    """Merge a partial patch over current settings (a POST with only
    {theme: ...} must not reset every other preference to defaults).
    The whole read-modify-write holds the lock, so concurrent
    patches compose instead of overwriting each other."""
    with _SETTINGS_LOCK:
        merged = load_settings()
        if isinstance(patch, dict):
            # output_options patches one side at a time (Generate
            # or Relight Format Options); a top-level replace
            # would wipe the other side's saved options.
            patch = dict(patch)
            incoming = patch.pop("output_options", None)
            # panel_states patches one panel at a time (a toggle
            # save must not wipe every other panel's state, and
            # two toggles in flight must compose). An explicit
            # empty dict is the workspace-reset: clear all.
            panels = patch.pop("panel_states", None)
            # studio_layout patches one splitter/guides key at a
            # time for the same reason; {} is the workspace reset.
            layout = patch.pop("studio_layout", None)
            merged.update(patch)
            if isinstance(layout, dict):
                merged["studio_layout"] = (
                    {} if not layout else
                    {**(merged.get("studio_layout") or {}),
                     **layout})
            elif layout is not None:
                merged["studio_layout"] = layout
            if isinstance(panels, dict):
                merged["panel_states"] = (
                    {} if not panels else
                    {**(merged.get("panel_states") or {}),
                     **panels})
            elif panels is not None:
                merged["panel_states"] = panels
            if isinstance(incoming, dict):
                sides = incoming
                if not ({"gen", "rel"} & set(incoming)):
                    sides = {"gen": incoming}
                current = merged.get("output_options") or {}
                merged["output_options"] = {
                    **current,
                    **{side: sides[side] for side in ("gen", "rel")
                       if side in sides}}
            elif incoming is not None:
                merged["output_options"] = incoming
        return save_settings(merged)


@_user_data_locked
def export_user_data():
    """Settings + custom presets as one portable dict (backup /
    move to another machine)."""
    return {"amvfx_export": 1, "settings": load_settings(),
            "custom_presets": load_custom_presets(),
            "custom_looks": load_custom_looks()}


@_user_data_locked
def import_user_data(data):
    """Import an export_user_data() dict; everything is validated,
    unknown/corrupt entries are dropped, existing presets with the
    same name are overwritten by the imported ones."""
    if not isinstance(data, dict):
        raise ValueError("import data must be an object")
    # Wrong-file guard: a single-preset/look export picked in the
    # settings-import dialog carries its own marker and a relight
    # "settings" object -- importing it here used to reset every
    # app preference to defaults while reporting success. And a
    # backup with no settings section (presets-only) must leave
    # current preferences alone, not wipe them via save({}).
    if "amvfx_preset" in data or "amvfx_look" in data:
        raise ValueError(
            "that is a single preset/look file, not an AMVFX "
            "settings export -- import it from the preset/look "
            "import button instead; nothing was changed")
    sections = [k for k in ("settings", "custom_presets",
                            "custom_looks") if k in data]
    if not sections and data.get("amvfx_export") != 1:
        raise ValueError(
            "not an AMVFX settings export (no settings, custom "
            "presets or custom looks in it); nothing was changed")
    if "settings" in data and not isinstance(data["settings"], dict):
        raise ValueError(
            "export file settings must be an object; "
            "nothing was changed")
    settings = (save_settings(data["settings"])
                if "settings" in data else load_settings())
    incoming = data.get("custom_presets")
    presets = load_custom_presets()
    if isinstance(incoming, dict):
        # Route every entry through save_custom_preset: writing
        # them raw bypassed name cleaning (a lone-surrogate name
        # crashed the UTF-8 write), JSON-safety (Infinity wrote
        # invalid JSON) and case-insensitive replace ("Mine" and
        # "MINE" both landed, reload dropped one). Corrupt
        # entries are dropped, like custom looks below.
        for name, value in incoming.items():
            try:
                presets = save_custom_preset(name, value)
            except (ValueError, TypeError):
                continue
    incoming_looks = data.get("custom_looks")
    looks = load_custom_looks()
    if isinstance(incoming_looks, dict):
        for value in incoming_looks.values():
            try:
                looks = save_custom_look(value)
            except (ValueError, TypeError):
                continue  # corrupt/builtin-named entries are dropped
    return {"settings": settings, "custom_presets": list(presets),
            "custom_preset_settings": presets,
            "custom_looks": list(looks)}


# Custom-preset file schema (Custom Presets Forever track): v1 was a
# bare {name: settings} dict; v2 wraps it as
# {"amvfx_presets_schema": 2, "presets": {name: settings}} so future
# migrations have a version to key on. load_custom_presets() always
# returns the bare dict, so old presets load unchanged in new versions
# and no caller changes; the file upgrades on the next save. A file
# from a NEWER schema still yields its presets dict if present (never
# silently wipe a user's presets on downgrade).
PRESET_SCHEMA = 2


def _clean_preset_name(name):
    # Same cleaning look names get: control characters, DEL and
    # lone surrogates (a "\ud800" escape in an imported preset's
    # JSON) collapse to spaces — a surrogate name crashed the
    # UTF-8 write of custom_presets.json with UnicodeEncodeError,
    # and a newline broke every one-line preset list.
    raw = "".join(c if " " <= c != "\x7f"
                  and not "\ud800" <= c <= "\udfff" else " "
                  for c in name) if isinstance(name, str) else ""
    return " ".join(raw.split())


def _presets_from_data(data):
    if not isinstance(data, dict):
        return {}
    if "amvfx_presets_schema" in data:
        inner = data.get("presets")
        if not isinstance(inner, dict):
            return {}
        data = inner
    # Clean names on load and skip case-duplicates ("Mine"/"MINE"
    # in a hand-edited file showed twice and deleting one left
    # the other); first name wins, like custom looks.
    out, seen = {}, set()
    for k, v in data.items():
        name = _clean_preset_name(k if isinstance(k, str) else str(k))
        if not name or name.lower() in seen \
                or not isinstance(v, dict):
            continue
        seen.add(name.lower())
        out[name] = v
    return out


def _json_safe_settings(value, _seen=None, _depth=0):
    # Preset settings must survive the JSON round-trip unchanged.
    # Raw values crashed the write with a bare TypeError (a set,
    # bytes, a numpy scalar from the relight code), wrote invalid
    # JSON other parsers reject (Infinity/NaN), silently changed
    # key types on reload (int keys), or blew up on a circular
    # reference. Convert what converts losslessly (tuples, numpy
    # scalars, int keys) and refuse the rest with a clear error
    # BEFORE anything is written.
    if _depth > 64:
        # A hand-edited/imported preset nested thousands of levels
        # deep crashed the save with a bare RecursionError (and
        # would crash the JSON write/reload the same way); refuse
        # it plainly, existing presets untouched.
        raise ValueError(
            "custom preset settings are nested too deeply")
    if value is None or isinstance(value, (bool, str)):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):
            raise ValueError(
                "custom preset settings must be finite numbers")
        return value
    if type(value).__module__.startswith("numpy") \
            and hasattr(value, "item"):
        return _json_safe_settings(value.item(), _seen, _depth + 1)
    if isinstance(value, (list, tuple)):
        _seen = _seen or set()
        if id(value) in _seen:
            raise ValueError(
                "custom preset settings contain a circular reference")
        _seen.add(id(value))
        try:
            return [_json_safe_settings(v, _seen, _depth + 1)
                    for v in value]
        finally:
            _seen.discard(id(value))
    if isinstance(value, dict):
        _seen = _seen or set()
        if id(value) in _seen:
            raise ValueError(
                "custom preset settings contain a circular reference")
        _seen.add(id(value))
        try:
            out = {}
            for k, v in value.items():
                if isinstance(k, str):
                    key = k
                elif isinstance(k, int) and not isinstance(k, bool):
                    key = str(k)
                else:
                    raise ValueError(
                        "custom preset setting keys must be text")
                out[key] = _json_safe_settings(v, _seen, _depth + 1)
            return out
        finally:
            _seen.discard(id(value))
    raise ValueError(
        "custom preset settings must be JSON values "
        f"(got {type(value).__name__})")


def _write_custom_presets(presets):
    _preserve_corrupt_user_file(_path("custom_presets.json"),
                                "amvfx_presets_schema", "presets")
    _atomic_write_json(_path("custom_presets.json"),
                       {"amvfx_presets_schema": PRESET_SCHEMA,
                        "presets": presets})


def load_custom_presets():
    try:
        return _presets_from_data(
            _load_json_file(_path("custom_presets.json")))
    except Exception:
        return {}


def existing_custom_preset_name(name):
    """Stored name of a custom preset matching `name`
    (cleaned, case-insensitive), or None. Saving/importing over
    an existing name replaces a kept-forever preset, so callers
    report/confirm the replacement instead of doing it silently."""
    if not isinstance(name, str):
        return None
    target = _clean_preset_name(name).lower()
    if not target:
        return None
    for existing in load_custom_presets():
        if existing.lower() == target:
            return existing
    return None


@_user_data_locked
def save_custom_preset(name, relight_settings_dict):
    name = _clean_preset_name(name if isinstance(name, str)
                              else str(name))
    if not name:
        raise ValueError("custom preset needs a name")
    if len(name) > 80:
        raise ValueError("custom preset name too long (80 chars max)")
    if not isinstance(relight_settings_dict, dict):
        raise ValueError("custom preset settings must be an object")
    relight_settings_dict = _json_safe_settings(
        relight_settings_dict)
    presets = load_custom_presets()
    # Case-insensitive like custom looks: re-saving "Mine" as
    # "MINE" used to keep both, and deleting one left the other.
    for existing in [k for k in presets
                     if k.lower() == name.lower()]:
        del presets[existing]
    presets[name] = relight_settings_dict
    _write_custom_presets(presets)
    return presets


@_user_data_locked
def delete_custom_preset(name):
    presets = load_custom_presets()
    cleaned = _clean_preset_name(
        name if isinstance(name, str) else str(name))
    target = cleaned.lower()
    matched = [k for k in presets if k.lower() == target]
    if not matched:
        # A silent success here made the desktop report a delete
        # that never happened (stale list, double-click, typo).
        raise ValueError(
            f"no custom preset named {cleaned!r} — "
            "it may already be deleted")
    for existing in matched:
        del presets[existing]
    _write_custom_presets(presets)
    return presets


def export_preset(name):
    """One custom preset as a shareable single-file dict."""
    presets = load_custom_presets()
    target = _clean_preset_name(
        name if isinstance(name, str) else str(name)).lower()
    for existing, value in presets.items():
        if existing.lower() == target:
            return {"amvfx_preset": 1, "schema": PRESET_SCHEMA,
                    "name": existing, "settings": value}
    raise ValueError(f"no custom preset named {name!r}")


def import_preset(data):
    """Import an export_preset() dict (any schema version)."""
    if not isinstance(data, dict) or data.get("amvfx_preset") != 1:
        raise ValueError("not an AMVFX preset file")
    name = _clean_preset_name(data.get("name"))
    if not name or len(name) > 80:
        raise ValueError("preset file has no valid name")
    if not isinstance(data.get("settings"), dict):
        raise ValueError("preset file settings must be an object")
    return save_custom_preset(name, data["settings"])


@_user_data_locked
def duplicate_custom_preset(name):
    """Copy a custom preset under a fresh ``<name> copy`` name.

    Returns (presets, new_name).  The name search and the write
    hold the user-data lock together, so two duplicates made at
    once cannot pick the same copy name and overwrite each other.
    Lets the user tweak a variant without overwriting the
    kept-forever original."""
    presets = load_custom_presets()
    cleaned = _clean_preset_name(
        name if isinstance(name, str) else str(name))
    stored = next((k for k in presets
                   if k.lower() == cleaned.lower()), None)
    if stored is None:
        raise ValueError(
            f"no custom preset named {cleaned!r} — "
            "it may already be deleted")
    taken = {k.lower() for k in presets}
    n = 1
    while True:
        suffix = " copy" if n == 1 else f" copy {n}"
        candidate = stored[:80 - len(suffix)].rstrip() + suffix
        if candidate.lower() not in taken:
            break
        n += 1
    import copy as _copy
    presets[candidate] = _copy.deepcopy(presets[stored])
    _write_custom_presets(presets)
    return presets, candidate


@_user_data_locked
def save_custom_preset_reported(name, relight_settings_dict):
    """(presets, saved_name, replaced_name) with the replaced
    check and the save atomic: checking first and saving second
    let a concurrent save land in between, so the status line
    could claim a fresh save over a preset it had just replaced
    (or the reverse)."""
    replaced = existing_custom_preset_name(name)
    presets = save_custom_preset(name, relight_settings_dict)
    saved = existing_custom_preset_name(name) or name
    return presets, saved, replaced


@_user_data_locked
def import_preset_reported(data):
    """import_preset + atomic (presets, saved_name, replaced)."""
    name = data.get("name") if isinstance(data, dict) else None
    replaced = existing_custom_preset_name(name)
    presets = import_preset(data)
    saved = existing_custom_preset_name(name) or name
    return presets, saved, replaced


# ---------------------------------------------------------- custom looks
# AMV Looks Pack user looks (Custom Presets Forever track, styles
# beyond relight settings): ~/.amvfx/custom_looks.json, versioned the
# same way as custom presets — {"amvfx_looks_schema": 1, "looks":
# {name: look}}; a bare dict or a newer schema still yields its looks
# (never wipe a user's looks on downgrade). Values are validated
# through looks.Look on save AND load, so a hand-edited file can
# never poison the film-strip with junk numbers. A custom look may
# not shadow a built-in name (case-insensitive) — apply-by-name must
# stay unambiguous.
LOOKS_SCHEMA = 1


def _looks_from_data(data):
    from . import looks as looks_mod
    if not isinstance(data, dict):
        return {}
    if "amvfx_looks_schema" in data:
        inner = data.get("looks")
        if not isinstance(inner, dict):
            return {}
        data = inner
    out = {}
    # Save refuses a custom look shadowing a built-in name, but
    # load did not: a hand-edited/imported file could carry e.g.
    # "Zoom Rush", which then showed twice in the film-strip while
    # find_look always returned the built-in — the custom look was
    # unreachable. Case-duplicates ("Mine"/"MINE") had the same
    # ambiguity. Skip both on load; first name wins.
    builtin = {b.name.lower() for b in looks_mod.BUILTIN_LOOKS}
    seen = set()
    for value in data.values():
        try:
            look = looks_mod.Look.from_dict(value)
        except (ValueError, TypeError):
            continue
        key = look.name.lower()
        if key in builtin or key in seen:
            continue
        seen.add(key)
        out[look.name] = look.to_dict()
    return out


def load_custom_looks():
    try:
        return _looks_from_data(
            _load_json_file(_path("custom_looks.json")))
    except Exception:
        return {}


def _write_custom_looks(looks):
    _preserve_corrupt_user_file(_path("custom_looks.json"),
                                "amvfx_looks_schema", "looks")
    _atomic_write_json(_path("custom_looks.json"),
                       {"amvfx_looks_schema": LOOKS_SCHEMA,
                        "looks": looks})


def existing_custom_look_name(name):
    """Stored name of a custom look matching `name`
    (cleaned, case-insensitive), or None -- see
    existing_custom_preset_name."""
    if not isinstance(name, str):
        return None
    target = _clean_preset_name(name).lower()
    if not target:
        return None
    for existing in load_custom_looks():
        if existing.lower() == target:
            return existing
    return None


@_user_data_locked
def save_custom_look(look_dict):
    from . import looks as looks_mod
    # An empty name silently became "Look" (Look.from_dict's
    # default), so every unnamed save overwrote the last one;
    # custom presets already refuse an empty name.
    raw_name = look_dict.get("name") if isinstance(look_dict, dict) \
        else None
    if not _clean_preset_name(
            raw_name if isinstance(raw_name, str) else ""):
        raise ValueError("custom look needs a name")
    look = looks_mod.Look.from_dict(look_dict)
    if look.name.lower() in {b.name.lower()
                             for b in looks_mod.BUILTIN_LOOKS}:
        raise ValueError(f"{look.name!r} is a built-in look name — "
                         "pick a different name for your custom look")
    looks = load_custom_looks()
    # Names are case-insensitive everywhere else (find_look, the
    # load-time duplicate skip): re-saving "Mine" as "MINE" used
    # to write both keys, and the reload then kept the FIRST —
    # the new save silently vanished. Replace any case-variant.
    for existing in [k for k in looks
                     if k.lower() == look.name.lower()]:
        del looks[existing]
    looks[look.name] = look.to_dict()
    _write_custom_looks(looks)
    return looks


@_user_data_locked
def delete_custom_look(name):
    looks = load_custom_looks()
    # Case-insensitive like find_look: deleting "mine" used to
    # silently leave "Mine" in place.
    # Clean like save_custom_look cleans the stored name: a
    # pasted newline / double space in the lookup used to
    # silently leave the look in place.
    cleaned = _clean_preset_name(
        name if isinstance(name, str) else str(name))
    target = cleaned.lower()
    matched = [k for k in looks if k.lower() == target]
    if not matched:
        # Same truth rule as presets: never report a delete that
        # removed nothing (built-in names land here too).
        raise ValueError(
            f"no custom look named {cleaned!r} — "
            "it may already be deleted, or it is a built-in look")
    for existing in matched:
        del looks[existing]
    _write_custom_looks(looks)
    return looks


def export_look(name):
    """One custom look as a shareable single-file dict."""
    looks = load_custom_looks()
    # Case-insensitive like find_look: exporting "mine" used to
    # refuse a look find_look happily returned.
    target = _clean_preset_name(
        name if isinstance(name, str) else str(name)).lower()
    for existing, value in looks.items():
        if existing.lower() == target:
            return {"amvfx_look": 1, "schema": LOOKS_SCHEMA,
                    "look": value}
    raise ValueError(f"no custom look named {name!r}")


def import_look(data):
    if not isinstance(data, dict) or data.get("amvfx_look") != 1:
        raise ValueError("not an AMVFX look file")
    return save_custom_look(data.get("look"))


@_user_data_locked
def save_custom_look_reported(look_dict):
    """(looks, saved_name, replaced_name), atomic like
    save_custom_preset_reported."""
    name = look_dict.get("name") if isinstance(look_dict, dict) \
        else None
    replaced = existing_custom_look_name(name)
    looks = save_custom_look(look_dict)
    saved = existing_custom_look_name(name) or name
    return looks, saved, replaced


@_user_data_locked
def import_look_reported(data):
    """import_look + atomic (looks, saved_name, replaced)."""
    look = data.get("look") if isinstance(data, dict) else None
    name = look.get("name") if isinstance(look, dict) else None
    replaced = existing_custom_look_name(name)
    looks = import_look(data)
    saved = existing_custom_look_name(name) or name
    return looks, saved, replaced


def find_look(name):
    """Built-in or custom look by name (case-insensitive)."""
    from . import looks as looks_mod
    try:
        return looks_mod.builtin_look(name)
    except ValueError:
        pass
    target = _clean_preset_name(
        name if isinstance(name, str) else str(name)).lower()
    for look_name, value in load_custom_looks().items():
        if look_name.lower() == target:
            return looks_mod.Look.from_dict(value)
    raise ValueError(f"unknown look {name!r}; choices: "
                     f"{looks_mod.look_names()} + "
                     f"{sorted(load_custom_looks())}")


# ------------------------------------------------------------- extensions
# Built-in host integrations + user manifests in ~/.amvfx/extensions/.
# A manifest: {"id", "name", "host", "description", "version",
#              "entry" (path relative to app dir or absolute),
#              "install_hint"}
BUILTIN_EXTENSIONS = [
    {"id": "ae-scriptui", "name": "After Effects Panel (ScriptUI)",
     "host": "After Effects", "version": "1.0",
     "description": "Dockable panel: generate passes, Anime Relight "
                    "presets on your clip, build/render relight comps.",
     "entry": "AE/AMVFX_Panel.jsx",
     "install_hint": "Installer copies it into AE ScriptUI Panels, or "
                     "copy manually and restart AE."},
    {"id": "ae-cep", "name": "After Effects Extension (CEP)",
     "host": "After Effects", "version": "1.0",
     "description": "Full CEP panel with preset thumbnails rendered "
                    "on the selected clip.",
     "entry": "AE/cep-extension",
     "install_hint": "Installer copies it to the per-user CEP "
                     "extensions folder."},
    {"id": "blender", "name": "Blender Add-on",
     "host": "Blender", "version": "1.0",
     "description": "PBR plate, camera-from-plate, depth stage, "
                    "four-point lighting rig, motion paths.",
     "entry": "Blender Export/amvfx_blender_export",
     "install_hint": "Installer installs + enables it in every "
                     "detected Blender version."},
    {"id": "davinci", "name": "DaVinci Resolve Script",
     "host": "DaVinci Resolve", "version": "1.0",
     "description": "Import an AMVFX job (passes + relit) into the "
                    "Resolve media pool / timeline bins.",
     "entry": "DaVinci/AMVFX_Resolve.py",
     "install_hint": "Copy to Resolve's Scripts/Utility folder, run "
                     "from Workspace > Scripts."},
    {"id": "fusion", "name": "Fusion / Nuke Pass Layout",
     "host": "Fusion / Nuke", "version": "1.2",
     "description": "Generated node layouts for a job folder: Fusion "
                    ".setting (Loader per pass) + Nuke .nk (Read per "
                    "pass) for every output mode -- PNG/JPEG/TIFF "
                    "sequences, per-pass MP4/MOV/MKV/WebM movies, "
                    "multi-layer EXR, and the relit output.",
     "entry": "amvfx/host_layout.py",
     "install_hint": "amvfx.host_layout.write_layouts(job_dir) writes "
                     "AMVFX_Fusion.setting + AMVFX_Nuke.nk into the "
                     "job folder; paste/drag into your comp."},
]


def list_extensions(app_dir=None):
    settings = load_settings()
    enabled = settings.get("extensions_enabled") or {}
    # Built-in host extensions ship and sync at the APP version
    # (host_extensions stamps it into every host copy); the registry
    # literals ("1.0") left the Extensions tab claiming v1.0 for a
    # panel actually synced at the current release.
    app_version = ""
    if app_dir:
        try:
            with open(os.path.join(app_dir, "VERSION"),
                      encoding="utf-8", errors="replace") as f:
                app_version = f.read().strip()
        except OSError:
            app_version = ""
        if "\ufffd" in app_version:
            app_version = ""
    out = []
    for ext in BUILTIN_EXTENSIONS:
        item = dict(ext)
        if app_version:
            item["version"] = app_version
        item["builtin"] = True
        item["enabled"] = bool(enabled.get(ext["id"], True))
        if app_dir:
            item["present"] = os.path.exists(
                os.path.join(app_dir, ext["entry"]))
        out.append(item)
    ext_dir = os.path.join(user_dir(), "extensions")
    if os.path.isdir(ext_dir):
        for fn in sorted(os.listdir(ext_dir)):
            if not fn.endswith(".json"):
                continue
            try:
                manifest = _load_json_file(os.path.join(ext_dir, fn))
            except Exception:
                continue
            # A hand-edited manifest with a non-string id (a list,
            # a number) used to crash enabled.get(id) with an
            # unhashable-type TypeError and 500 the Extensions tab
            # on every load, naming no file. Skip it like an
            # unparseable manifest; display fields coerce to text
            # so the renderer never receives a list/dict to print.
            if not isinstance(manifest, dict) \
                    or not isinstance(manifest.get("id"), str) \
                    or not manifest["id"].strip():
                continue
            manifest["id"] = manifest["id"].strip()
            for key, fallback in (("name", manifest["id"]),
                                  ("host", "Custom"),
                                  ("description", ""),
                                  ("version", "0.1")):
                if not isinstance(manifest.get(key), str) \
                        or not manifest[key].strip():
                    manifest[key] = fallback
            manifest["builtin"] = False
            manifest["enabled"] = bool(enabled.get(manifest["id"], True))
            manifest["present"] = True
            out.append(manifest)
    return out


@_user_data_locked
def set_extension_enabled(ext_id, enabled):
    if not isinstance(enabled, bool):
        # bool("false") is True: a stringly-typed toggle must
        # never silently enable what it meant to disable.
        raise ValueError(
            f"extension enabled flag must be true/false, "
            f"got {enabled!r}")
    settings = load_settings()
    flags = dict(settings.get("extensions_enabled") or {})
    flags[str(ext_id)] = enabled
    settings["extensions_enabled"] = flags
    return save_settings(settings)
