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


def user_dir():
    return os.environ.get("AMVFX_USER_DIR") or os.path.join(
        os.path.expanduser("~"), ".amvfx")


def _path(name):
    return os.path.join(user_dir(), name)


def load_settings():
    settings = dict(DEFAULT_SETTINGS)
    try:
        with open(_path("settings.json")) as f:
            data = json.load(f)
        if isinstance(data, dict):
            settings.update({k: v for k, v in data.items()
                             if k in DEFAULT_SETTINGS})
    except Exception:
        pass
    return settings


def save_settings(settings):
    merged = dict(DEFAULT_SETTINGS)
    merged.update({k: v for k, v in (settings or {}).items()
                   if k in DEFAULT_SETTINGS})
    os.makedirs(user_dir(), exist_ok=True)
    with open(_path("settings.json"), "w") as f:
        json.dump(merged, f, indent=2)
    return merged


def load_custom_presets():
    try:
        with open(_path("custom_presets.json")) as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_custom_preset(name, relight_settings_dict):
    name = str(name).strip()
    if not name:
        raise ValueError("custom preset needs a name")
    presets = load_custom_presets()
    presets[name] = relight_settings_dict
    os.makedirs(user_dir(), exist_ok=True)
    with open(_path("custom_presets.json"), "w") as f:
        json.dump(presets, f, indent=2)
    return presets


def delete_custom_preset(name):
    presets = load_custom_presets()
    presets.pop(name, None)
    os.makedirs(user_dir(), exist_ok=True)
    with open(_path("custom_presets.json"), "w") as f:
        json.dump(presets, f, indent=2)
    return presets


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
