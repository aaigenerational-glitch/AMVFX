"""Keep host-app extension copies at the AMVFX app version.

The installer copies the AE ScriptUI panel, AE CEP extension, Blender
add-on and DaVinci Resolve script into each host app's own folders.
Those copies used to be written once at install time and never again:
the in-app updater replaced only the payload inside the AMVFX install
folder, so After Effects / Blender / Resolve kept running whatever
extension version was current on install day (John, 2026-12-11).

sync_host_extensions() is the single repair path: it compares every
detected host copy with the payload in the app folder and replaces
any that differ, so app + extensions always move together. It runs
after every in-app update, from the installer GUI even when the app
is already current, on desktop sidecar startup, and via
``python -m amvfx.updater --sync-extensions``.

Stdlib only. Detection paths can be overridden for testing with the
same env vars the installer uses: AMVFX_BLENDER_ADDONS_DIRS /
AMVFX_AE_PANEL_DIRS / AMVFX_CEP_DIR / AMVFX_RESOLVE_SCRIPTS_DIR.
"""
import filecmp
import glob
import os
import platform
import shutil
import subprocess
import threading

IS_WIN = platform.system() == "Windows"
IS_MAC = platform.system() == "Darwin"
IGNORE = shutil.ignore_patterns(".git", ".venv", "__pycache__", "*.pyc",
                                "*.zip", ".DS_Store")
STAMP = ".amvfx-version"
# Startup sync, the Sync button and update-apply can all call in
# at once; they shared staging paths (dst + ".amvfx-new"), so two
# syncs deleted/replaced each other's staging tree mid-copy.
_SYNC_LOCK = threading.Lock()


# --------------------------------------------------------------------------
# detection (mirrors installer/install.py; keep the two in step)
# --------------------------------------------------------------------------

def _versioned_dirs(base, leaf):
    out = []
    if os.path.isdir(base):
        for ver in sorted(os.listdir(base)):
            if os.path.isdir(os.path.join(base, ver)):
                out.append(os.path.join(base, ver, *leaf))
    return out


def _blender_env_addons_dir():
    """Legacy addons dir from Blender's own env overrides, or None.

    BLENDER_USER_RESOURCES replaces the whole user directory and
    BLENDER_USER_SCRIPTS overrides just the scripts folder inside
    it (Blender manual, command-line arguments / directory
    layout); the finer BLENDER_USER_* variables win over
    RESOURCES. A user who relocated Blender this way (portable /
    studio / dev setups) previously read as "no Blender
    detected" and the add-on never synced to the folder Blender
    actually reads. The version is not in these paths, so
    blender_install_plan() also emits the Extensions-layout copy
    (see _blender_env_extensions_dir)."""
    scripts = os.environ.get("BLENDER_USER_SCRIPTS")
    if scripts:
        return os.path.join(scripts, "addons")
    resources = os.environ.get("BLENDER_USER_RESOURCES")
    if resources:
        return os.path.join(resources, "scripts", "addons")
    return None


def _blender_env_extensions_dir():
    """Extensions dir from Blender's env overrides, or None."""
    extensions = os.environ.get("BLENDER_USER_EXTENSIONS")
    if extensions:
        return extensions
    resources = os.environ.get("BLENDER_USER_RESOURCES")
    if resources:
        return os.path.join(resources, "extensions")
    return None


def detect_blender_addons_dirs():
    override = os.environ.get("AMVFX_BLENDER_ADDONS_DIRS")
    if override:
        return [p for p in override.split(os.pathsep) if p]
    env_dir = _blender_env_addons_dir()
    if os.environ.get("BLENDER_USER_RESOURCES"):
        # RESOURCES replaces the user directory outright: the
        # default versioned folders are not read by that Blender.
        return [env_dir]
    home = os.path.expanduser("~")
    if IS_WIN:
        base = os.path.join(os.environ.get("APPDATA", ""),
                            "Blender Foundation", "Blender")
    elif IS_MAC:
        base = os.path.join(home, "Library", "Application Support",
                            "Blender")
    else:
        # Blender honours $XDG_CONFIG_HOME on Linux (manual,
        # "Blender's Directory Layout"); ignoring it meant a user
        # with a relocated config home got "no Blender detected"
        # and the add-on silently never synced.
        config = os.environ.get("XDG_CONFIG_HOME") or os.path.join(
            home, ".config")
        base = os.path.join(config, "blender")
    dirs = _versioned_dirs(base, ["scripts", "addons"])
    if env_dir and env_dir not in dirs:
        # BLENDER_USER_SCRIPTS alone: legacy addons move, but the
        # default Extensions folders are still read, so keep both.
        dirs.insert(0, env_dir)
    return dirs


def detect_ae_panel_dirs():
    override = os.environ.get("AMVFX_AE_PANEL_DIRS")
    if override:
        return [p for p in override.split(os.pathsep) if p]
    if IS_WIN:
        return sorted(glob.glob(
            r"C:\Program Files\Adobe\Adobe After Effects *"
            r"\Support Files\Scripts\ScriptUI Panels"))
    if IS_MAC:
        return sorted(glob.glob("/Applications/Adobe After Effects */"
                                "Scripts/ScriptUI Panels"))
    return []


def detect_ae_user_panel_dirs(app_dirs=None):
    """Per-user ScriptUI Panels folders AE also loads:
    Documents/Adobe/After Effects <year>/Scripts/ScriptUI Panels.
    The app folder under Program Files needs admin (Errno 13,
    John 2026-12-13); the per-user copy needs none and appears in
    the same Window menu."""
    override = os.environ.get("AMVFX_AE_USER_PANEL_DIRS")
    if override:
        return [p for p in override.split(os.pathsep) if p]
    home = os.path.expanduser("~")
    docs = os.path.join(home, "Documents", "Adobe")
    found = sorted(glob.glob(os.path.join(
        docs, "After Effects *", "Scripts", "ScriptUI Panels")))
    if found:
        return found
    # Derive the year(s) from detected app installs so the folder
    # can be created for exactly the AE versions present.
    out = []
    for d in app_dirs or []:
        for part in d.replace("\\", "/").split("/"):
            if part.startswith("Adobe After Effects "):
                year = part.rsplit(" ", 1)[-1]
                out.append(os.path.join(
                    docs, f"After Effects {year}", "Scripts",
                    "ScriptUI Panels"))
    return sorted(set(out))


def detect_cep_dir():
    override = os.environ.get("AMVFX_CEP_DIR")
    if override:
        return override
    home = os.path.expanduser("~")
    if IS_WIN:
        return os.path.join(os.environ.get("APPDATA", ""), "Adobe",
                            "CEP", "extensions")
    if IS_MAC:
        return os.path.join(home, "Library", "Application Support",
                            "Adobe", "CEP", "extensions")
    return os.path.join(home, ".config", "Adobe", "CEP", "extensions")


def detect_resolve_scripts_dir():
    override = os.environ.get("AMVFX_RESOLVE_SCRIPTS_DIR")
    if override:
        return override
    home = os.path.expanduser("~")
    if IS_WIN:
        return os.path.join(os.environ.get("APPDATA", ""),
                            "Blackmagic Design", "DaVinci Resolve",
                            "Support", "Fusion", "Scripts", "Utility")
    if IS_MAC:
        return os.path.join(home, "Library", "Application Support",
                            "Blackmagic Design", "DaVinci Resolve",
                            "Fusion", "Scripts", "Utility")
    return os.path.join(home, ".local", "share", "DaVinciResolve",
                        "Fusion", "Scripts", "Utility")


def _blender_version_of_dir(path):
    """(major, minor) of the <ver> folder in <base>/<ver>/scripts/addons.

    Anchored to the component directly above scripts/addons (the
    layout in Blender's manual): scanning the whole path for the
    first dotted-number component misread a dotted username or
    parent folder (C:/Users/john.2026/.../Blender/4.0/...)
    as version (2026, 12), sending a legacy install to the
    extensions layout where that Blender never looks. A path that
    does not end in scripts/addons has no known version."""
    parts = [p for p in path.replace("\\", "/").split("/") if p]
    if len(parts) >= 3 and parts[-2:] == ["scripts", "addons"]:
        bits = parts[-3].split(".")
        if len(bits) >= 2 and all(b.isdigit() for b in bits[:2]):
            return (int(bits[0]), int(bits[1]))
    return None


def blender_install_plan(addons_dirs):
    """[(dest_dir, module_name)] — Blender 4.2+/5.x Extensions layout
    vs legacy scripts/addons (same rule as the installer)."""
    plan = []
    for d in addons_dirs:
        ver = _blender_version_of_dir(d)
        norm = d.replace("\\", "/").rstrip("/")
        ver_dir = norm.rsplit("/", 2)[0]
        if ver and ver >= (4, 2):
            plan.append((os.path.join(ver_dir, "extensions",
                                      "user_default",
                                      "amvfx_blender_export"),
                         "bl_ext.user_default.amvfx_blender_export"))
        else:
            plan.append((os.path.join(d, "amvfx_blender_export"),
                         "amvfx_blender_export"))
    # Env-relocated Blender: the version is not in the path, and
    # the legacy copy alone does not show on 4.2+/5.x (John,
    # 2026-12-10), so also place the Extensions-layout copy where
    # BLENDER_USER_EXTENSIONS / BLENDER_USER_RESOURCES point.
    # Both copies are kept current by sync; whichever layout the
    # running Blender reads is the one that appears.
    if not os.environ.get("AMVFX_BLENDER_ADDONS_DIRS"):
        ext = _blender_env_extensions_dir()
        if ext:
            dest = os.path.join(ext, "user_default",
                                "amvfx_blender_export")
            if dest not in [p[0] for p in plan]:
                plan.append(
                    (dest, "bl_ext.user_default.amvfx_blender_export"))
    return plan


# --------------------------------------------------------------------------
# sync
# --------------------------------------------------------------------------

def _tree_files(root):
    out = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames
                       if d not in ("__pycache__", ".git")]
        for fn in filenames:
            if fn.endswith((".pyc", ".zip")) or fn == ".DS_Store":
                continue
            full = os.path.join(dirpath, fn)
            out[os.path.relpath(full, root)] = full
    return out


def _same_tree(src, dst):
    if not os.path.isdir(dst):
        return False
    a, b = _tree_files(src), _tree_files(dst)
    # The version stamp is ours, not payload; ignore it in the diff.
    b.pop(STAMP, None)
    if set(a) != set(b):
        return False
    try:
        return all(filecmp.cmp(a[k], b[k], shallow=False) for k in a)
    except OSError:
        # An unreadable host copy (locked folder, permissions) is
        # "differs", not a crash: the comparison ran outside the
        # sync try blocks, so filecmp's OSError escaped
        # sync_host_extensions entirely, breaking its never-raises
        # promise. Returning False lets the replace attempt run
        # and land as a named error row if it also fails.
        return False


def _same_file(src, dst):
    if not os.path.isfile(dst):
        return False
    try:
        return filecmp.cmp(src, dst, shallow=False)
    except OSError:
        return False


def _write_stamp(dst_dir, version):
    try:
        with open(os.path.join(dst_dir, STAMP), "w") as f:
            f.write(str(version) + "\n")
    except OSError:
        pass


def _sync_tree(name, src, dst, version, log, report):
    if not os.path.isdir(src):
        report.append({"name": name, "destination": dst,
                       "status": "skipped",
                       "detail": "payload missing from app folder"})
        return
    if _same_tree(src, dst):
        _write_stamp(dst, version)
        report.append({"name": name, "destination": dst,
                       "status": "current", "version": version})
        log(f"{name}: already v{version} ({dst})")
        return
    staging = dst + ".amvfx-new"
    saved = dst + ".amvfx-old"
    try:
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.rmtree(staging, ignore_errors=True)
        shutil.rmtree(saved, ignore_errors=True)
        shutil.copytree(src, staging, ignore=IGNORE)
        # Move the old copy aside instead of deleting it first: a
        # failure between rmtree(dst) and replace left the host with
        # NO extension at all, and the retry advice ("close the host
        # and sync again") could not restore what was deleted.
        if os.path.lexists(dst):
            os.replace(dst, saved)
        try:
            os.replace(staging, dst)
        except OSError:
            if os.path.lexists(saved) and not os.path.lexists(dst):
                os.replace(saved, dst)
            raise
        shutil.rmtree(saved, ignore_errors=True)
    except OSError as exc:
        shutil.rmtree(staging, ignore_errors=True)
        report.append({"name": name, "destination": dst,
                       "status": "error", "detail": str(exc)})
        log(f"{name}: could not update {dst} ({exc}). Close the host "
            "app and run Update / Sync extensions again.")
        return
    _write_stamp(dst, version)
    report.append({"name": name, "destination": dst,
                   "status": "updated", "version": version})
    log(f"{name}: updated to v{version} -> {dst} "
        "(restart the host app to load it)")


def _sync_file(name, src, dst, version, log, report, fix_hint=""):
    if not os.path.isfile(src):
        report.append({"name": name, "destination": dst,
                       "status": "skipped",
                       "detail": "payload missing from app folder"})
        return
    if _same_file(src, dst):
        report.append({"name": name, "destination": dst,
                       "status": "current", "version": version})
        log(f"{name}: already v{version} ({dst})")
        return
    tmp = dst + ".amvfx-new"
    try:
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(src, tmp)
        os.replace(tmp, dst)
    except OSError as exc:
        try:
            os.remove(tmp)
        except OSError:
            pass
        report.append({"name": name, "destination": dst,
                       "status": "error", "detail": str(exc)})
        log(f"{name}: could not update {dst} ({exc}). {fix_hint}")
        return
    report.append({"name": name, "destination": dst,
                   "status": "updated", "version": version})
    log(f"{name}: updated to v{version} -> {dst} "
        "(restart the host app to load it)")


def _cep_debug_mode(log):
    """Unsigned CEP extensions need PlayerDebugMode=1 (per-user)."""
    try:
        if IS_MAC:
            for v in ("9", "10", "11", "12"):
                subprocess.run(["defaults", "write",
                                f"com.adobe.CSXS.{v}",
                                "PlayerDebugMode", "1"],
                               capture_output=True)
        elif IS_WIN:
            import winreg
            for v in ("9", "10", "11", "12"):
                key = winreg.CreateKey(
                    winreg.HKEY_CURRENT_USER,
                    rf"Software\Adobe\CSXS.{v}")
                winreg.SetValueEx(key, "PlayerDebugMode", 0,
                                  winreg.REG_SZ, "1")
                winreg.CloseKey(key)
    except Exception as exc:
        log(f"AE CEP extension: could not set PlayerDebugMode "
            f"automatically ({exc}); see AE/README.md.")


def app_version(app_dir):
    try:
        with open(os.path.join(app_dir, "VERSION"),
                  encoding="utf-8", errors="replace") as f:
            v = f.read().strip()
        if v and "\ufffd" not in v:
            return v
    except OSError:
        pass
    return "0.0.0"


def _ensure_cep_icons(app_dir, log):
    """Generate the CEP panel icons into the payload before syncing.

    The update channel is text-only, so images/IconLight.png never
    arrives with a release and the payload swap deletes the copies
    generated at install time; without this the synced panel's
    manifest points at missing icons and AE shows a generic one.
    Best-effort: Pillow ships with the app venv, but a failure here
    must not block the extension sync itself.
    """
    # No existence gate here: the old one checked only IconLight.png
    # + IconDark@2X.png, so a missing/corrupt IconDark.png or
    # IconLight@2X.png (partial update, interrupted generation) was
    # synced to AE as-is and the panel fell back to a generic icon
    # on that theme/DPI. ensure_icons() itself is the completeness
    # check (all four CEP icons, decode-verified at exact sizes,
    # plus the desktop set) and is a no-op when everything is intact.
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "amvfx_make_icons",
            os.path.join(app_dir, "desktop", "make_icons.py"))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module.ensure_icons()
    except Exception as exc:
        log(f"AE CEP panel icons could not be generated ({exc}); "
            "the panel will show a generic icon until the app "
            "next launches.")


def sync_host_extensions(app_dir, log=print, version=None):
    """Replace every detected host copy that differs from the payload
    in app_dir. Returns a report list; never raises for one host's
    failure (a locked AE folder must not fail the app update).
    Serialised: concurrent callers queue instead of racing staging."""
    with _SYNC_LOCK:
        return _sync_host_extensions(app_dir, log=log, version=version)


def _sync_host_extensions(app_dir, log=print, version=None):
    app_dir = os.path.abspath(app_dir)
    version = version or app_version(app_dir)
    report = []

    for dst, _module in blender_install_plan(
            detect_blender_addons_dirs()):
        _sync_tree("Blender add-on",
                   os.path.join(app_dir, "Blender Export",
                                "amvfx_blender_export"),
                   dst, version, log, report)

    ae_src = os.path.join(app_dir, "AE", "AMVFX_Panel.jsx")
    ae_app_dirs = detect_ae_panel_dirs()
    ae_user_dirs = detect_ae_user_panel_dirs(ae_app_dirs)
    ae_fallback_done = False
    for d in ae_app_dirs:
        before = len(report)
        _sync_file("After Effects panel", ae_src,
                   os.path.join(d, "AMVFX_Panel.jsx"),
                   version, log, report,
                   fix_hint="The Adobe Program Files folder needs "
                            "admin; re-run the AMVFX installer as "
                            "administrator, or copy AE/AMVFX_Panel.jsx "
                            "there manually.")
        entry = report[before] if len(report) > before else None
        if entry and entry["status"] == "error" and ae_user_dirs \
                and not ae_fallback_done:
            # Errno 13 on Program Files is expected without admin;
            # the per-user copy is the one AE loads for this user.
            # Once only: with two AE versions installed the fallback
            # re-synced (and re-reported) every per-user folder for
            # each app folder that failed.
            ae_fallback_done = True
            report.pop(before)
            for ud in ae_user_dirs:
                ub = len(report)
                _sync_file("After Effects panel", ae_src,
                           os.path.join(ud, "AMVFX_Panel.jsx"),
                           version, log, report,
                           fix_hint="Copy AE/AMVFX_Panel.jsx into "
                                    "Documents/Adobe/After Effects "
                                    "<year>/Scripts/ScriptUI Panels "
                                    "manually, or re-run the AMVFX "
                                    "installer as administrator.")
                if len(report) > ub and \
                        report[ub]["status"] in ("updated", "current"):
                    report[ub]["detail"] = (
                        "per-user copy (app folder needs admin); "
                        "restart After Effects to load it")
                    log("After Effects panel: per-user copy synced "
                        f"({ud}); the Program Files copy needs "
                        "admin and was left as-is.")
    if not ae_app_dirs:
        for ud in ae_user_dirs:
            _sync_file("After Effects panel", ae_src,
                       os.path.join(ud, "AMVFX_Panel.jsx"),
                       version, log, report)

    cep_base = detect_cep_dir()
    cep_dst = os.path.join(cep_base, "com.amvfx.panel")
    # Only where CEP exists (or our panel already does): never create
    # Adobe folders on a machine without After Effects.
    if os.path.isdir(cep_base) or os.path.isdir(
            os.path.dirname(cep_base)) or os.environ.get(
            "AMVFX_CEP_DIR"):
        _ensure_cep_icons(app_dir, log)
        _sync_tree("After Effects CEP extension",
                   os.path.join(app_dir, "AE", "cep-extension"),
                   cep_dst, version, log, report)
        _cep_debug_mode(log)

    resolve_dir = detect_resolve_scripts_dir()
    resolve_dst = os.path.join(resolve_dir, "AMVFX_Resolve.py")
    if (os.path.isdir(resolve_dir)
            or os.path.isdir(os.path.dirname(resolve_dir))
            or os.environ.get("AMVFX_RESOLVE_SCRIPTS_DIR")):
        _sync_file("DaVinci Resolve script",
                   os.path.join(app_dir, "DaVinci",
                                "AMVFX_Resolve.py"),
                   resolve_dst, version, log, report)

    if not report:
        log("Host extensions: no Blender / After Effects / Resolve "
            "install detected; nothing to sync.")
    return report
