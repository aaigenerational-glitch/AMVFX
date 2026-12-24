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
import zipfile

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


def _ae_year(path):
    """AE year from an app or per-user panel path, or None."""
    for part in str(path).replace("\\", "/").split("/"):
        for prefix in ("Adobe After Effects ", "After Effects "):
            if part.startswith(prefix):
                year = part[len(prefix):].strip()
                if year.isdigit():
                    return year
    return None


def detect_ae_user_panel_map(app_dirs=None):
    """{year: per-user ScriptUI Panels dir} for every AE year seen.

    Union of folders that already exist under Documents/Adobe and
    folders derived from detected app installs. The old version
    returned ONLY the existing folders when any existed, so with
    AE 2025's user folder present and AE 2026 newly installed,
    the 2026 per-user folder was never created and the 2026
    Program Files copy kept failing with Errno 13 (John photo,
    2026-12-19)."""
    override = os.environ.get("AMVFX_AE_USER_PANEL_DIRS")
    if override:
        out = {}
        for p in override.split(os.pathsep):
            if p:
                out[_ae_year(p) or p] = p
        return out
    home = os.path.expanduser("~")
    docs = os.path.join(home, "Documents", "Adobe")
    out = {}
    for found in sorted(glob.glob(os.path.join(
            docs, "After Effects *", "Scripts", "ScriptUI Panels"))):
        out[_ae_year(found) or found] = found
    for d in app_dirs or []:
        year = _ae_year(d)
        if year and year not in out:
            out[year] = os.path.join(
                docs, f"After Effects {year}", "Scripts",
                "ScriptUI Panels")
    return out


def detect_ae_user_panel_dirs(app_dirs=None):
    """Per-user ScriptUI Panels folders AE also loads:
    Documents/Adobe/After Effects <year>/Scripts/ScriptUI Panels.
    The app folder under Program Files needs admin (Errno 13,
    John 2026-12-13); the per-user copy needs none and appears in
    the same Window menu."""
    return [detect_ae_user_panel_map(app_dirs)[k]
            for k in sorted(detect_ae_user_panel_map(app_dirs))]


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
    seen, unique = set(), []
    for dest, module in plan:
        key = os.path.normcase(os.path.abspath(dest))
        if key not in seen:
            seen.add(key)
            unique.append((dest, module))
    plan = unique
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



_ZIP_JUNK_SUFFIXES = (".tmp", ".pyc", ".zip")
_ZIP_JUNK_NAMES = {".DS_Store", "Thumbs.db", STAMP}


def _zip_entries(src_dir, prefix=""):
    """[(path, arcname)] for a manual-install zip, junk excluded
    (mirrors AE/build_cep.py + Blender Export/build_zip.py)."""
    out = []
    for root, dirs, files in os.walk(src_dir):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for fn in sorted(files):
            if fn in _ZIP_JUNK_NAMES or fn.endswith(
                    _ZIP_JUNK_SUFFIXES):
                continue
            path = os.path.join(root, fn)
            arc = os.path.relpath(path, src_dir).replace(
                os.sep, "/")
            out.append((path, prefix + arc))
    return sorted(out, key=lambda e: e[1])


def _rebuild_manual_zip(name, src_dir, out, version, log, report,
                        prefix=""):
    """Rebuild one manual-install zip from the payload source.

    The zips are gitignored (text-only update channel), so the
    payload swap never refreshed them: the CEP zip sat at v0.263.0
    and the Blender zips at v0.44.0 while the source was v0.287.0,
    and the installer tells the user to Install from Disk with
    exactly that stale zip. Sync is the repair path that runs on
    update/install/startup, so it rebuilds them here. A zip whose
    entries already match the source byte-for-byte is left alone
    (current); a missing source tree is skipped silently (partial
    payloads in tests / minimal installs). Never raises.
    """
    if not os.path.isdir(src_dir):
        return
    entries = _zip_entries(src_dir, prefix)
    if not entries:
        return
    try:
        current = False
        if os.path.isfile(out):
            try:
                with zipfile.ZipFile(out) as z:
                    current = (
                        sorted(z.namelist())
                        == [arc for _p, arc in entries]
                        and all(
                            z.read(arc) == open(path, "rb").read()
                            for path, arc in entries))
            except Exception:
                current = False
        if current:
            report.append({"name": name, "destination": out,
                           "status": "current",
                           "version": version})
            return
        tmp = out + ".amvfx-new"
        try:
            with zipfile.ZipFile(tmp, "w",
                                 zipfile.ZIP_DEFLATED) as z:
                for path, arc in entries:
                    z.write(path, arc)
            os.replace(tmp, out)
        except BaseException:
            try:
                os.remove(tmp)
            except OSError:
                pass
            raise
    except Exception as exc:
        report.append({"name": name, "destination": out,
                       "status": "error", "detail": str(exc)})
        log(f"{name}: could not rebuild {out} ({exc}); the "
            "manual-install zip may be stale.")
        return
    report.append({"name": name, "destination": out,
                   "status": "updated", "version": version})
    log(f"{name}: rebuilt at v{version} -> {out}")


def _rebuild_manual_zips(app_dir, version, log, report, want):
    if want("ae") and os.path.isdir(
            os.path.join(app_dir, "AE", "cep-extension")):
        # Icons are generated, not shipped: ensure them before
        # zipping or the manual zip's manifest points at missing
        # panel icons (same reason the CEP tree sync does this).
        _ensure_cep_icons(app_dir, log)
        _rebuild_manual_zip(
            "After Effects CEP manual-install zip",
            os.path.join(app_dir, "AE", "cep-extension"),
            os.path.join(app_dir, "AE", "AMVFX_CEP_Source.zip"),
            version, log, report)
    if want("blender"):
        src = os.path.join(app_dir, "Blender Export",
                           "amvfx_blender_export")
        _rebuild_manual_zip(
            "Blender extension manual-install zip", src,
            os.path.join(app_dir, "Blender Export",
                         "AMVFX_Blender_Extension.zip"),
            version, log, report)
        _rebuild_manual_zip(
            "Blender legacy add-on manual-install zip", src,
            os.path.join(app_dir, "Blender Export",
                         "AMVFX_Blender_Export.zip"),
            version, log, report,
            prefix="amvfx_blender_export/")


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
    # check (all eight CEP icons, decode-verified at exact sizes,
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


def host_sync_status(app_dir, version=None):
    """Read-only host-extension sync report: same detection and
    comparison as sync_host_extensions(), but writes nothing -- no
    copies replaced, no version stamps, no CEP icons generated, no
    PlayerDebugMode touched. Diagnostics export uses this: asking
    for a report must never mutate the host apps' folders.

    Rows: {name, destination, status, version?, detail?} with
    status current (host copy matches the payload), stale (host
    copy exists but differs), missing (host detected, no copy
    there yet) or skipped (payload missing from the app folder).
    Empty list = no host install detected."""
    app_dir = os.path.abspath(app_dir)
    version = version or app_version(app_dir)
    report = []

    def tree_row(name, src, dst):
        if not os.path.isdir(src):
            report.append({"name": name, "destination": dst,
                           "status": "skipped",
                           "detail": "payload missing from app "
                                     "folder"})
        elif _same_tree(src, dst):
            report.append({"name": name, "destination": dst,
                           "status": "current",
                           "version": version})
        elif os.path.isdir(dst):
            report.append({"name": name, "destination": dst,
                           "status": "stale",
                           "detail": "host copy differs from the "
                                     "app payload; Sync host "
                                     "extensions replaces it"})
        else:
            report.append({"name": name, "destination": dst,
                           "status": "missing",
                           "detail": "no host copy there yet; "
                                     "Sync host extensions "
                                     "installs it"})

    def file_row(name, src, dst):
        if not os.path.isfile(src):
            report.append({"name": name, "destination": dst,
                           "status": "skipped",
                           "detail": "payload missing from app "
                                     "folder"})
        elif _same_file(src, dst):
            report.append({"name": name, "destination": dst,
                           "status": "current",
                           "version": version})
        elif os.path.isfile(dst):
            report.append({"name": name, "destination": dst,
                           "status": "stale",
                           "detail": "host copy differs from the "
                                     "app payload; Sync host "
                                     "extensions replaces it"})
        else:
            report.append({"name": name, "destination": dst,
                           "status": "missing",
                           "detail": "no host copy there yet; "
                                     "Sync host extensions "
                                     "installs it"})

    for dst, _module in blender_install_plan(
            detect_blender_addons_dirs()):
        parts = [p for p in dst.replace("\\", "/").split("/") if p]
        ver = next((p for p in parts
                    if p[0].isdigit() and "." in p
                    and all(b.isdigit() for b in p.split(".")[:2])),
                   None)
        tree_row(f"Blender add-on ({ver})" if ver
                 else "Blender add-on",
                 os.path.join(app_dir, "Blender Export",
                              "amvfx_blender_export"),
                 dst)

    ae_src = os.path.join(app_dir, "AE", "AMVFX_Panel.jsx")
    ae_app_dirs = detect_ae_panel_dirs()
    for d in ae_app_dirs:
        year = _ae_year(d)
        file_row(f"After Effects panel ({year})" if year
                 else "After Effects panel",
                 ae_src, os.path.join(d, "AMVFX_Panel.jsx"))
    # Per-user copies: report the ones that exist, plus -- when no
    # app install was detected -- any existing per-user folder
    # (mirrors where sync would write, without writing).
    for year, ud in sorted(
            detect_ae_user_panel_map(ae_app_dirs).items(),
            key=lambda kv: str(kv[0])):
        dst = os.path.join(ud, "AMVFX_Panel.jsx")
        if not os.path.isfile(dst):
            continue
        label_year = year if str(year).isdigit() else _ae_year(ud)
        file_row(f"After Effects panel ({label_year}, per-user)"
                 if label_year else
                 "After Effects panel (per-user)",
                 ae_src, dst)

    cep_base = detect_cep_dir()
    if os.path.isdir(cep_base) or os.path.isdir(
            os.path.dirname(cep_base)) or os.environ.get(
            "AMVFX_CEP_DIR"):
        tree_row("After Effects CEP extension",
                 os.path.join(app_dir, "AE", "cep-extension"),
                 os.path.join(cep_base, "com.amvfx.panel"))

    resolve_dir = detect_resolve_scripts_dir()
    if (os.path.isdir(resolve_dir)
            or os.path.isdir(os.path.dirname(resolve_dir))
            or os.environ.get("AMVFX_RESOLVE_SCRIPTS_DIR")):
        file_row("DaVinci Resolve script",
                 os.path.join(app_dir, "DaVinci",
                              "AMVFX_Resolve.py"),
                 os.path.join(resolve_dir, "AMVFX_Resolve.py"))

    # One row per (name, destination), like the sync report.
    seen, unique = set(), []
    for row in report:
        key = (row.get("name"),
               os.path.normcase(os.path.abspath(
                   row.get("destination", ""))))
        if key not in seen:
            seen.add(key)
            unique.append(row)
    return unique


SYNC_HOSTS = ("ae", "blender", "resolve")


def sync_host_extensions(app_dir, log=print, version=None,
                         hosts=None):
    """Replace every detected host copy that differs from the payload
    in app_dir. Returns a report list; never raises for one host's
    failure (a locked AE folder must not fail the app update).
    Serialised: concurrent callers queue instead of racing staging.

    ``hosts`` (bundle 11, Extensions tab per-host Sync buttons)
    limits the run to a subset of SYNC_HOSTS; None syncs every
    detected host exactly as before. Fusion/Nuke have no host copy
    to sync (layouts are generated per job), so naming one is an
    error, never a silent no-op that reads as synced."""
    if hosts is not None:
        if isinstance(hosts, str):
            hosts = [hosts]
        hosts = tuple(hosts)
        bad = [h for h in hosts if h not in SYNC_HOSTS]
        if bad or not hosts:
            raise ValueError(
                f"unknown sync host(s) {bad or hosts!r} - use "
                f"{', '.join(SYNC_HOSTS)} (Fusion/Nuke layouts are "
                "generated per job; there is no host copy to sync)")
    with _SYNC_LOCK:
        if hosts is None:
            return _sync_host_extensions(app_dir, log=log,
                                         version=version)
        return _sync_host_extensions(app_dir, log=log,
                                     version=version, hosts=hosts)


def _sync_host_extensions(app_dir, log=print, version=None,
                          hosts=None):
    app_dir = os.path.abspath(app_dir)
    version = version or app_version(app_dir)
    report = []
    want = lambda host: hosts is None or host in hosts

    for dst, _module in (blender_install_plan(
            detect_blender_addons_dirs()) if want("blender")
            else []):
        # Label by Blender version: four detected version folders
        # used to render as four identical "Blender add-on:
        # current" rows (John photo, 2026-12-19).
        parts = [p for p in dst.replace("\\", "/").split("/") if p]
        ver = next((p for p in parts
                    if p[0].isdigit() and "." in p
                    and all(b.isdigit() for b in p.split(".")[:2])),
                   None)
        _sync_tree(f"Blender add-on ({ver})" if ver
                   else "Blender add-on",
                   os.path.join(app_dir, "Blender Export",
                                "amvfx_blender_export"),
                   dst, version, log, report)

    ae_src = os.path.join(app_dir, "AE", "AMVFX_Panel.jsx")
    ae_app_dirs = detect_ae_panel_dirs() if want("ae") else []
    ae_user_map = (detect_ae_user_panel_map(ae_app_dirs)
                   if want("ae") else {})
    covered_user = set()
    for d in ae_app_dirs:
        year = _ae_year(d)
        label = (f"After Effects panel ({year})" if year
                 else "After Effects panel")
        before = len(report)
        _sync_file(label, ae_src,
                   os.path.join(d, "AMVFX_Panel.jsx"),
                   version, log, report,
                   fix_hint="The Adobe Program Files folder needs "
                            "admin; re-run the AMVFX installer as "
                            "administrator, or copy AE/AMVFX_Panel.jsx "
                            "there manually.")
        entry = report[before] if len(report) > before else None
        if entry and entry["status"] == "error":
            # Errno 13 on Program Files is expected without admin;
            # the per-user copy for THIS AE year is the one AE
            # loads. Fall back per install/year, every time: the
            # old once-only fallback left later AE versions (2026
            # in John's photo) as a raw Errno 13 row beside the
            # per-user "current" rows.
            ud = ae_user_map.get(year) if year else None
            candidates = [ud] if ud else list(ae_user_map.values())
            if candidates:
                report.pop(before)
                for cand in candidates:
                    covered_user.add(os.path.normcase(
                        os.path.abspath(cand)))
                    ub = len(report)
                    _sync_file(label, ae_src,
                               os.path.join(cand, "AMVFX_Panel.jsx"),
                               version, log, report,
                               fix_hint="Copy AE/AMVFX_Panel.jsx into "
                                        "Documents/Adobe/After Effects "
                                        "<year>/Scripts/ScriptUI Panels "
                                        "manually, or re-run the AMVFX "
                                        "installer as administrator.")
                    if len(report) > ub and \
                            report[ub]["status"] in ("updated",
                                                     "current"):
                        report[ub]["detail"] = (
                            "per-user copy (app folder needs "
                            "admin); restart After Effects to "
                            "load it")
                        log(f"{label}: per-user copy synced "
                            f"({cand}); the Program Files copy "
                            "needs admin and was left as-is.")
                    elif len(report) > ub:
                        # Honest single row, never a bare Errno.
                        report[ub]["detail"] = (
                            "could not write the app-folder or "
                            "per-user copy; copy AE/AMVFX_Panel.jsx "
                            "into Documents/Adobe/After Effects "
                            f"{year or '<year>'}/Scripts/ScriptUI "
                            "Panels manually, or re-run the AMVFX "
                            "installer as administrator")
    # Existing per-user copies for years whose app copy synced (or
    # with no app install) must not go stale and shadow the panel.
    for year, ud in sorted(ae_user_map.items()):
        if os.path.normcase(os.path.abspath(ud)) in covered_user:
            continue
        if ae_app_dirs and not os.path.isfile(
                os.path.join(ud, "AMVFX_Panel.jsx")):
            continue
        label = (f"After Effects panel ({year})"
                 if str(year).isdigit() else "After Effects panel")
        _sync_file(label, ae_src,
                   os.path.join(ud, "AMVFX_Panel.jsx"),
                   version, log, report)

    cep_base = detect_cep_dir()
    cep_dst = os.path.join(cep_base, "com.amvfx.panel")
    # Only where CEP exists (or our panel already does): never create
    # Adobe folders on a machine without After Effects.
    if want("ae") and (os.path.isdir(cep_base) or os.path.isdir(
            os.path.dirname(cep_base)) or os.environ.get(
            "AMVFX_CEP_DIR")):
        _ensure_cep_icons(app_dir, log)
        _sync_tree("After Effects CEP extension",
                   os.path.join(app_dir, "AE", "cep-extension"),
                   cep_dst, version, log, report)
        _cep_debug_mode(log)

    resolve_dir = detect_resolve_scripts_dir()
    resolve_dst = os.path.join(resolve_dir, "AMVFX_Resolve.py")
    if want("resolve") and (os.path.isdir(resolve_dir)
            or os.path.isdir(os.path.dirname(resolve_dir))
            or os.environ.get("AMVFX_RESOLVE_SCRIPTS_DIR")):
        _sync_file("DaVinci Resolve script",
                   os.path.join(app_dir, "DaVinci",
                                "AMVFX_Resolve.py"),
                   resolve_dst, version, log, report)

    _rebuild_manual_zips(app_dir, version, log, report, want)

    # One row per (name, destination): a destination synced twice
    # in one run (two app folders falling back to one per-user
    # folder) reported updated+current for the same file.
    best, order = {}, []
    rank = {"error": 0, "skipped": 1, "updated": 2, "current": 3}
    for row in report:
        key = (row.get("name"),
               os.path.normcase(os.path.abspath(
                   row.get("destination", ""))))
        if key not in best:
            order.append(key)
            best[key] = row
        elif rank.get(row.get("status"), 0) >= \
                rank.get(best[key].get("status"), 0):
            best[key] = row
    report = [best[k] for k in order]
    if not report:
        log("Host extensions: no "
            + ("Blender / After Effects / Resolve"
               if hosts is None else " / ".join(hosts))
            + " install detected; nothing to sync.")
    return report
