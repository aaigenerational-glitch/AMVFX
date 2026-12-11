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
import os
import re
import tempfile

DEFAULT_SETTINGS = {
    "theme": "midnight",          # midnight | sakura | neon | mono | custom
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
    "profile": "lite",
    "image_format": "png",        # png | jpeg | tiff
    "video_container": "mp4",     # mp4 | mov | mkv | webm
    "video_codec": "h264",        # h264 | h265 | prores | vp9
    "video_crf": 18,
    "export_fps": 0,              # 0 = source fps
}

_ENUMS = {
    "theme": {"midnight", "sakura", "neon", "mono", "custom"},
    "nav_layout": {"vertical", "horizontal"},
    "density": {"comfortable", "compact"},
    "motion": {"system", "full", "reduced"},
    "profile": {"lite", "gpu"},
    "image_format": {"png", "jpeg", "tiff"},
    "video_container": {"mp4", "mov", "mkv", "webm"},
    "video_codec": {"h264", "h265", "prores", "vp9"},
}
_BOOL_KEYS = {"animations", "auto_update"}
_INT_RANGES = {  # key: (min, max)
    "update_interval_hours": (1, 24 * 30),
    "update_countdown_seconds": (0, 3600),
    "last_update_check": (0, 4102444800),
    "video_crf": (0, 51),
    "export_fps": (0, 240),
}
# fullmatch semantics: a bare $ also matches before a trailing
# newline, so "#aabbcc\n" used to validate and store the newline.
_HEX = re.compile(r"#[0-9a-fA-F]{6}")


def validate_settings(data):
    """Coerce a settings dict to known keys with sane types/values.

    A hand-edited or half-written settings.json must never crash the
    app or feed nonsense (crf=999, theme=42) into the UI/encoder:
    bad values fall back to the default, numbers are clamped.
    """
    out = dict(DEFAULT_SETTINGS)
    if not isinstance(data, dict):
        return out
    for key, value in data.items():
        if key not in DEFAULT_SETTINGS:
            continue
        if key in _ENUMS:
            if isinstance(value, str) and value in _ENUMS[key]:
                out[key] = value
        elif key in _BOOL_KEYS:
            if isinstance(value, bool):
                out[key] = value
        elif key in _INT_RANGES:
            try:
                if isinstance(value, bool):
                    raise ValueError
                num = int(float(value))
            except (TypeError, ValueError, OverflowError):
                # int(float("inf")) raises OverflowError, and JSON
                # happily parses Infinity / 1e999 — one such value
                # used to crash update_settings outright and make
                # load_settings drop every preference to defaults.
                continue
            lo, hi = _INT_RANGES[key]
            out[key] = max(lo, min(hi, num))
        elif key in ("accent", "accent2"):
            if isinstance(value, str) and _HEX.fullmatch(value):
                out[key] = value.lower()
        elif key == "extensions_enabled":
            if isinstance(value, dict):
                out[key] = {str(k): bool(v) for k, v in value.items()}
        elif isinstance(value, str):  # hero_media, last_job_dir
            out[key] = value[:4096]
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


def load_settings():
    try:
        with open(_path("settings.json")) as f:
            return validate_settings(json.load(f))
    except Exception:
        return dict(DEFAULT_SETTINGS)


def save_settings(settings):
    merged = validate_settings(settings)
    _atomic_write_json(_path("settings.json"), merged)
    return merged


def update_settings(patch):
    """Merge a partial patch over current settings (a POST with only
    {theme: ...} must not reset every other preference to defaults)."""
    merged = load_settings()
    if isinstance(patch, dict):
        merged.update(patch)
    return save_settings(merged)


def export_user_data():
    """Settings + custom presets as one portable dict (backup /
    move to another machine)."""
    return {"amvfx_export": 1, "settings": load_settings(),
            "custom_presets": load_custom_presets(),
            "custom_looks": load_custom_looks()}


def import_user_data(data):
    """Import an export_user_data() dict; everything is validated,
    unknown/corrupt entries are dropped, existing presets with the
    same name are overwritten by the imported ones."""
    if not isinstance(data, dict):
        raise ValueError("import data must be an object")
    settings = save_settings(data.get("settings") or {})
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
    _atomic_write_json(_path("custom_presets.json"),
                       {"amvfx_presets_schema": PRESET_SCHEMA,
                        "presets": presets})


def load_custom_presets():
    try:
        with open(_path("custom_presets.json")) as f:
            return _presets_from_data(json.load(f))
    except Exception:
        return {}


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


def delete_custom_preset(name):
    presets = load_custom_presets()
    target = _clean_preset_name(
        name if isinstance(name, str) else str(name)).lower()
    for existing in [k for k in presets
                     if k.lower() == target]:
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
        with open(_path("custom_looks.json")) as f:
            return _looks_from_data(json.load(f))
    except Exception:
        return {}


def _write_custom_looks(looks):
    _atomic_write_json(_path("custom_looks.json"),
                       {"amvfx_looks_schema": LOOKS_SCHEMA,
                        "looks": looks})


def save_custom_look(look_dict):
    from . import looks as looks_mod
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


def delete_custom_look(name):
    looks = load_custom_looks()
    # Case-insensitive like find_look: deleting "mine" used to
    # silently leave "Mine" in place.
    # Clean like save_custom_look cleans the stored name: a
    # pasted newline / double space in the lookup used to
    # silently leave the look in place.
    target = _clean_preset_name(
        name if isinstance(name, str) else str(name)).lower()
    for existing in [k for k in looks if k.lower() == target]:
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
     "host": "Fusion / Nuke", "version": "1.1",
     "description": "Generated node layouts for a job folder: Fusion "
                    ".setting (Loader per pass) + Nuke .nk (Read per "
                    "pass), plus multi-layer EXR passes.",
     "entry": "amvfx/host_layout.py",
     "install_hint": "amvfx.host_layout.write_layouts(job_dir) writes "
                     "AMVFX_Fusion.setting + AMVFX_Nuke.nk into the "
                     "job folder; paste/drag into your comp."},
]


def list_extensions(app_dir=None):
    settings = load_settings()
    enabled = settings.get("extensions_enabled") or {}
    out = []
    for ext in BUILTIN_EXTENSIONS:
        item = dict(ext)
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
                with open(os.path.join(ext_dir, fn)) as f:
                    manifest = json.load(f)
            except Exception:
                continue
            if not isinstance(manifest, dict) or "id" not in manifest:
                continue
            manifest.setdefault("name", manifest["id"])
            manifest.setdefault("host", "Custom")
            manifest.setdefault("description", "")
            manifest.setdefault("version", "0.1")
            manifest["builtin"] = False
            manifest["enabled"] = bool(enabled.get(manifest["id"], True))
            manifest["present"] = True
            out.append(manifest)
    return out


def set_extension_enabled(ext_id, enabled):
    settings = load_settings()
    flags = dict(settings.get("extensions_enabled") or {})
    flags[str(ext_id)] = bool(enabled)
    settings["extensions_enabled"] = flags
    return save_settings(settings)
