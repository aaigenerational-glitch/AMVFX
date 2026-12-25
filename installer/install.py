#!/usr/bin/env python3
"""AMVFX installer.

One installer for the whole local workflow:

  * the AMVFX app itself (copied to the install folder + a private venv),
  * the local models (pre-downloaded into the Hugging Face cache so the
    first run is instant and works offline afterwards),
  * the Blender add-on   -- checkbox, installed into every detected
                            Blender version's user addons folder (and
                            auto-enabled when a Blender binary is found),
  * the After Effects panel (.jsx) -- checkbox, copied into every
                            detected AE ScriptUI Panels folder,
  * the After Effects CEP extension -- separate checkbox, copied into the
                            per-user CEP extensions folder (no admin),
  * a Desktop shortcut -- checkbox; opens the app (via launch_amvfx.py,
                            which starts it with the install's own venv
                            Python and opens the browser).

Usage:
  python install.py                 # interactive checkboxes (GUI if a
                                    # display is available, else terminal)
  python install.py --gui           # force the checkbox window
  python install.py --yes           # non-interactive, everything on
  python install.py --with-blender --no-ae-panel --no-models
  python install.py --dry-run       # print the plan, change nothing
  python install.py --repair        # refresh an existing install: new
                                    # app files + add-ons, venv and models kept

Stdlib only. Detection paths can be overridden for testing with
AMVFX_BLENDER_ADDONS_DIRS / AMVFX_AE_PANEL_DIRS / AMVFX_CEP_DIR
(os.pathsep-separated lists).
"""

import argparse
import glob
import io
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
if getattr(sys, "frozen", False):
    # PyInstaller build: the payload travels inside the executable and is
    # unpacked to a temp dir (sys._MEIPASS) at runtime.
    PAYLOAD = getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
else:
    PAYLOAD = os.path.dirname(HERE)  # the AMVFX repo root
IS_WIN = platform.system() == "Windows"
IS_MAC = platform.system() == "Darwin"

LITE_MODELS = [
    "onnx-community/depth-anything-v2-small",
    "onnx-community/BiRefNet_512x512-ONNX",
]
FULL_MODELS = LITE_MODELS + [
    "onnx-community/BiRefNet-ONNX",
    "prs-eth/marigold-iid-appearance-v1-1",
    "prs-eth/marigold-normals-v1-1",
]
PAYLOAD_ITEMS = ["app.py", "launch_amvfx.py", "amvfx", "requirements.txt",
                 "requirements-lite.txt", "LICENSE", "README.md", "MODELS.md",
                 "VERSION", "AE", "Blender Export",
                 "blender", "docs", "examples", "tests", "installer",
                 "desktop", "DaVinci", "models.json", "CHANGELOG.md"]
# Install/update replaces ONLY the payload above. Preserved forever:
# .venv, downloaded models, and ~/.amvfx (settings, customization,
# custom presets, user extensions). A model is removed only when a
# release's models.json replaces/retires it, with user notification
# (amvfx.updater.model_changes).
IGNORE = shutil.ignore_patterns(".git", ".venv", "__pycache__", "*.pyc",
                                "*.zip", ".DS_Store", "node_modules")


def log(msg):
    print(f"[AMVFX] {msg}", flush=True)


REPO = "aaigenerational-glitch/AMVFX"
_SELF_UPDATE_TMP = None


def _looks_like_version(text):
    # Mirror of amvfx.updater.is_version_text: _ver_tuple is
    # forgiving (garbage -> (0,)), so without this a proxy error
    # page read as "installer is current" and a corrupt payload
    # VERSION displayed replacement characters as a version.
    core = str(text).strip().lstrip("vV")
    core = core.split("-", 1)[0].split("+", 1)[0]
    if not core:
        return False
    return all(chunk.strip() and all("0" <= c <= "9"
                                     for c in chunk.strip())
               for chunk in core.split("."))


def payload_version():
    try:
        with open(os.path.join(PAYLOAD, "VERSION"),
                  encoding="utf-8", errors="replace") as f:
            v = f.read().strip()
        return v if _looks_like_version(v) else "0.0.0"
    except OSError:
        return "0.0.0"


def _ver_tuple(text):
    # Same rules as amvfx.updater.parse_version: a prerelease/build
    # suffix must not merge into the patch number ("0.94.0-rc1"
    # parsed as (0, 94, 1), so the installer thought itself newer
    # than the release and never self-updated), isdigit() matches
    # superscripts int() crashes on, and a huge digit run must not
    # hit Python's int-conversion limit.
    core = str(text).strip().lstrip("vV")
    core = core.split("-", 1)[0].split("+", 1)[0]
    out = []
    for chunk in core.split("."):
        digits = ""
        for c in chunk.strip():
            if not ("0" <= c <= "9"):
                break
            digits += c
        out.append(int(digits[:18]) if digits else 0)
    return tuple(out) or (0,)


def self_update_payload(log_fn=log):
    """Download the latest AMVFX payload when this installer folder
    is older than GitHub main, so opening an old installer still
    installs the current app + extensions + installer UI (John,
    2026-12-11: 'the installer folder shows an unchanged installer').
    Failure is non-fatal: the bundled payload installs instead, and
    the log says which version that is."""
    global PAYLOAD, _SELF_UPDATE_TMP
    if os.environ.get("AMVFX_INSTALLER_NO_SELF_UPDATE"):
        return payload_version()
    current = payload_version()
    try:
        req = urllib.request.Request(
            f"https://raw.githubusercontent.com/{REPO}/main/VERSION"
            f"?_amvfx_cb={time.time_ns()}",
            headers={"User-Agent": "AMVFX-Installer",
                     "Cache-Control": "no-cache",
                     "Pragma": "no-cache"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            latest = resp.read().decode("utf-8", "replace").strip()
    except Exception as exc:
        log_fn(f"Installer self-update check failed ({exc}); "
               f"installing bundled v{current}.")
        return current
    if not _looks_like_version(latest):
        log_fn("Installer self-update check returned an unreadable "
               f"version response ({latest[:60]!r}); installing "
               f"bundled v{current}.")
        return current
    if _ver_tuple(latest) <= _ver_tuple(current):
        log_fn(f"Installer is current (v{current}).")
        return current
    log_fn(f"Installer v{current} is outdated; downloading "
           f"v{latest} payload (app + extensions together)...")
    try:
        req = urllib.request.Request(
            f"https://codeload.github.com/{REPO}/zip/refs/heads/main"
            f"?_amvfx_cb={time.time_ns()}",
            headers={"User-Agent": "AMVFX-Installer",
                     "Cache-Control": "no-cache",
                     "Pragma": "no-cache"})
        with urllib.request.urlopen(req, timeout=120) as resp:
            data = resp.read()
        work = tempfile.mkdtemp(prefix="amvfx_installer_")
        _SELF_UPDATE_TMP = work
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            root = os.path.realpath(work)
            for member in z.infolist():
                dest = os.path.realpath(os.path.join(work,
                                                     member.filename))
                if dest != root and not dest.startswith(root + os.sep):
                    raise RuntimeError("unsafe path in update archive")
            z.extractall(work)
        roots = [d for d in os.listdir(work)
                 if d != "__MACOSX"
                 and os.path.isdir(os.path.join(work, d))]
        if len(roots) != 1:
            raise RuntimeError("unexpected archive layout")
        src_root = os.path.join(work, roots[0])
        if not (os.path.isfile(os.path.join(src_root, "VERSION"))
                and os.path.isdir(os.path.join(src_root, "amvfx"))):
            raise RuntimeError("archive missing VERSION/amvfx")
        # A branch zipball can move between check and download;
        # never switch to a payload older than the bundled one
        # (or with an unreadable VERSION) and call it an update.
        with open(os.path.join(src_root, "VERSION"),
                  encoding="utf-8", errors="replace") as f:
            archive_version = f.read().strip()
        if not _looks_like_version(archive_version) or \
                _ver_tuple(archive_version) < _ver_tuple(current):
            raise RuntimeError(
                f"downloaded payload version {archive_version!r} "
                f"is not newer than bundled v{current}")
        PAYLOAD = src_root
        log_fn(f"Installer payload updated to v{payload_version()}.")
        return payload_version()
    except Exception as exc:
        log_fn(f"Installer self-update failed ({exc}); "
               f"installing bundled v{current}.")
        return current


def _looks_like_install(target):
    """True when target already holds an AMVFX install (app payload).

    Strong marker only: a lone app.py (the most generic filename
    in Python) or amvfx/ dir used to bypass the non-install
    conflict refusal, so an unrelated project folder with an
    app.py had its docs/examples/desktop deleted by an install
    pointed at it. A real install always carries a version-like
    VERSION plus the amvfx package and app.py together.
    """
    if not os.path.isdir(target):
        return False
    if not (os.path.isfile(os.path.join(target, "app.py"))
            and os.path.isfile(os.path.join(
                target, "amvfx", "__init__.py"))):
        return False
    try:
        with open(os.path.join(target, "VERSION"),
                  encoding="utf-8", errors="replace") as f:
            return _looks_like_version(f.read().strip())
    except OSError:
        return False


# Payload items that must exist with the right type before the
# installer touches the target (mirror of amvfx.updater CORE_ITEMS):
# a partial payload (truncated self-update archive, broken frozen
# bundle) used to delete the installed copies of whatever it was
# missing and report success.
CORE_PAYLOAD = [("app.py", "file"), ("launch_amvfx.py", "file"),
                (os.path.join("amvfx", "__init__.py"), "file"),
                ("desktop", "dir"), ("installer", "dir"),
                ("VERSION", "file"), ("requirements.txt", "file")]


def _payload_problems():
    problems = []
    for item, kind in CORE_PAYLOAD:
        path = os.path.join(PAYLOAD, item)
        ok = (os.path.isfile(path) if kind == "file"
              else os.path.isdir(path))
        if not ok:
            problems.append(f"{item} (expected {kind})")
    if not problems and payload_version() == "0.0.0":
        problems.append("VERSION (unreadable version)")
    return problems


def default_target():
    if IS_WIN:
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        return os.path.join(base, "AMVFX")
    return os.path.join(os.path.expanduser("~"), "AMVFX")


# --------------------------------------------------------------------------
# detection
# --------------------------------------------------------------------------

def _versioned_dirs(base, leaf):
    out = []
    if os.path.isdir(base):
        for ver in sorted(os.listdir(base)):
            d = os.path.join(base, ver, *leaf)
            if os.path.isdir(os.path.join(base, ver)):
                out.append(d)
    return out


def _blender_env_addons_dir():
    """Mirror host_extensions.py: BLENDER_USER_SCRIPTS wins over
    BLENDER_USER_RESOURCES/scripts (Blender manual)."""
    scripts = os.environ.get("BLENDER_USER_SCRIPTS")
    if scripts:
        return os.path.join(scripts, "addons")
    resources = os.environ.get("BLENDER_USER_RESOURCES")
    if resources:
        return os.path.join(resources, "scripts", "addons")
    return None


def _blender_env_extensions_dir():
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
        # RESOURCES replaces the user directory outright.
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
        # "Blender's Directory Layout"); mirror host_extensions.py.
        config = os.environ.get("XDG_CONFIG_HOME") or os.path.join(
            home, ".config")
        base = os.path.join(config, "blender")
    dirs = _versioned_dirs(base, ["scripts", "addons"])
    if env_dir and env_dir not in dirs:
        dirs.insert(0, env_dir)
    return dirs


def detect_blender_binary():
    cand = shutil.which("blender")
    if cand:
        return cand
    pats = []
    if IS_WIN:
        pats = [r"C:\Program Files\Blender Foundation\Blender *\blender.exe"]
    elif IS_MAC:
        pats = ["/Applications/Blender.app/Contents/MacOS/Blender"]
    for pat in pats:
        hits = sorted(glob.glob(pat))
        if hits:
            return hits[-1]
    return None


def detect_ae_panel_dirs():
    override = os.environ.get("AMVFX_AE_PANEL_DIRS")
    if override:
        return [p for p in override.split(os.pathsep) if p]
    if IS_WIN:
        hits = glob.glob(r"C:\Program Files\Adobe\Adobe After Effects *"
                         r"\Support Files\Scripts\ScriptUI Panels")
        return sorted(hits)
    if IS_MAC:
        return sorted(glob.glob("/Applications/Adobe After Effects */"
                                "Scripts/ScriptUI Panels"))
    return []


def _ae_year(path):
    for part in str(path).replace("\\", "/").split("/"):
        for prefix in ("Adobe After Effects ", "After Effects "):
            if part.startswith(prefix):
                year = part[len(prefix):].strip()
                if year.isdigit():
                    return year
    return None


def detect_ae_user_panel_dirs(app_dirs=None):
    """Per-user ScriptUI Panels: Documents/Adobe/After Effects
    <year>/Scripts/ScriptUI Panels (no admin needed). Union of
    existing folders and folders derived from app installs: the
    old found-only return never created the per-user folder for
    a newer AE year, so its Program Files copy kept failing
    Errno 13 (John, 2026-12-19)."""
    override = os.environ.get("AMVFX_AE_USER_PANEL_DIRS")
    if override:
        return [p for p in override.split(os.pathsep) if p]
    docs = os.path.join(os.path.expanduser("~"), "Documents", "Adobe")
    out = {}
    for found in sorted(glob.glob(os.path.join(
            docs, "After Effects *", "Scripts", "ScriptUI Panels"))):
        out[_ae_year(found) or found] = found
    for d in app_dirs or []:
        year = _ae_year(d)
        if year and year not in out:
            out[year] = os.path.join(
                docs, "After Effects " + year, "Scripts",
                "ScriptUI Panels")
    return [out[k] for k in sorted(out)]


def detect_cep_dir():
    override = os.environ.get("AMVFX_CEP_DIR")
    if override:
        return override
    home = os.path.expanduser("~")
    if IS_WIN:
        return os.path.join(os.environ.get("APPDATA", ""), "Adobe", "CEP",
                            "extensions")
    if IS_MAC:
        return os.path.join(home, "Library", "Application Support", "Adobe",
                            "CEP", "extensions")
    return os.path.join(home, ".config", "Adobe", "CEP", "extensions")


# --------------------------------------------------------------------------
# install steps
# --------------------------------------------------------------------------

def install_app(target, dry):
    log(f"App -> {target}")
    if not target or not str(target).strip():
        raise SystemExit("AMVFX installer: install folder is empty "
                         "-- choose a folder and retry.")
    # Installing over the payload folder itself (the repo/installer
    # folder picked as target) rmtree'd each payload dir and then
    # copied from the hole it just made, destroying the source.
    if os.path.realpath(target) == os.path.realpath(PAYLOAD):
        raise SystemExit(
            "AMVFX installer: the install folder is the installer "
            f"payload folder itself ({PAYLOAD}) -- choose a "
            "different folder; nothing was changed.")
    # An ancestor of the payload is just as destructive (the swap
    # rmtree'd the payload's own parent folder, source included),
    # and a folder inside the payload copies the payload into
    # itself. Refuse both directions.
    _t = os.path.realpath(target)
    _p = os.path.realpath(PAYLOAD)
    if _p.startswith(_t + os.sep) or _t.startswith(_p + os.sep):
        raise SystemExit(
            "AMVFX installer: the install folder "
            f"({target}) contains or sits inside the installer "
            f"payload folder ({PAYLOAD}) -- choose a different "
            "folder; nothing was changed.")
    problems = _payload_problems()
    if problems:
        raise SystemExit(
            "AMVFX installer: the installer payload is incomplete "
            "(missing/wrong type: " + ", ".join(problems) + ") -- "
            "re-download the installer; nothing was changed.")
    if os.path.isdir(target) and not _looks_like_install(target):
        # Payload names are generic (desktop/, docs/, examples/,
        # tests/...): installing into a non-AMVFX folder that
        # already has same-named folders rmtree'd the user's own
        # files. Refuse, naming the conflicts; an empty/new
        # folder, a folder with no payload-name conflicts, or an
        # existing AMVFX install are all fine.
        conflicts = [item for item in PAYLOAD_ITEMS
                     if os.path.lexists(os.path.join(target, item))]
        if conflicts:
            raise SystemExit(
                "AMVFX installer: "
                f"{target} is not an AMVFX install folder and "
                "already contains "
                + ", ".join(conflicts)
                + ", which installing would replace/delete. "
                "Choose an empty/new folder (or your existing "
                "AMVFX folder to update it); nothing was changed.")
    if dry:
        return
    os.makedirs(target, exist_ok=True)
    # Swap via a backup dir (updater parity): each old item is
    # moved aside, not deleted, and only dropped once every new
    # item is in place -- a copy failure mid-install used to
    # leave a mixed-version install with the old items already
    # rmtree'd. Backup lives inside target so os.replace stays
    # on one filesystem.
    backup = os.path.join(target, ".amvfx-install-backup")
    shutil.rmtree(backup, ignore_errors=True)
    if os.path.lexists(backup):
        raise SystemExit(
            "AMVFX installer: could not clear the previous "
            f"install backup at {backup} (a file there may be "
            "locked) -- close AMVFX/host apps, delete that "
            "folder, and retry; nothing was changed.")
    os.makedirs(backup)
    swapped = []
    try:
        for item in PAYLOAD_ITEMS:
            src = os.path.join(PAYLOAD, item)
            dst = os.path.join(target, item)
            if not os.path.lexists(src) and not os.path.lexists(dst):
                continue
            if os.path.lexists(dst):
                os.replace(dst, os.path.join(backup, item))
            swapped.append(item)
            if os.path.isdir(src):
                shutil.copytree(src, dst, ignore=IGNORE)
            elif os.path.isfile(src):
                shutil.copy2(src, dst)
            else:
                # Item dropped from this release (core payload
                # verified above, so absence is a retirement,
                # not a partial payload): remove the stale copy
                # instead of leaving an old module shadowing
                # the new app.
                log(f"Removed {item} (no longer in this release)")
    except BaseException:
        for item in swapped:
            dst = os.path.join(target, item)
            saved = os.path.join(backup, item)
            if os.path.isdir(dst) and not os.path.islink(dst):
                shutil.rmtree(dst, ignore_errors=True)
            elif os.path.lexists(dst):
                os.remove(dst)
            if os.path.lexists(saved):
                os.replace(saved, dst)
        shutil.rmtree(backup, ignore_errors=True)
        raise
    # Preserve the locally installed Electron (updater parity):
    # the wholesale desktop/ swap deleted desktop/node_modules,
    # so the next launch fell back to an npx network download.
    _saved_modules = os.path.join(backup, "desktop", "node_modules")
    _live_modules = os.path.join(target, "desktop", "node_modules")
    if os.path.isdir(_saved_modules) and \
            not os.path.lexists(_live_modules):
        try:
            os.replace(_saved_modules, _live_modules)
        except OSError as exc:
            log(f"Could not restore desktop/node_modules ({exc}); "
                "the next launch will fetch Electron again.")
    shutil.rmtree(backup, ignore_errors=True)
    # App icon binaries are generated from desktop/assets/icon.svg
    # (they cannot ride the text-only update channel).
    try:
        sys.path.insert(0, os.path.join(target, "desktop"))
        import make_icons
        make_icons.make_icons()
        log("App icon generated (desktop/assets/icon.ico)")
    except Exception as exc:
        log(f"App icon generation skipped ({exc}); shortcut will use "
            "the default icon until the app first runs.")


def _python_exe():
    """A real Python interpreter for venv creation. When this installer is
    a frozen PyInstaller binary, sys.executable is the installer itself -
    so find the user's Python instead."""
    if not getattr(sys, "frozen", False):
        return sys.executable
    for name in ("py", "python", "python3"):
        found = shutil.which(name)
        if found:
            return found
    raise RuntimeError(
        "Python 3.10+ is required to install AMVFX but was not found on "
        "PATH. Install it from python.org (tick 'Add to PATH' on Windows) "
        "and re-run this installer.")


def install_venv(target, full, dry):
    req = "requirements.txt" if full else "requirements-lite.txt"
    log(f"Python environment -> {target}/.venv (from {req})")
    if dry:
        return
    venv = os.path.join(target, ".venv")
    if not os.path.exists(venv):
        subprocess.run([_python_exe(), "-m", "venv", venv], check=True)
    py = os.path.join(venv, "Scripts" if IS_WIN else "bin",
                      "python.exe" if IS_WIN else "python")
    subprocess.run([py, "-m", "pip", "install", "--upgrade", "pip"],
                   check=False, capture_output=True)
    subprocess.run([py, "-m", "pip", "install", "-r",
                    os.path.join(target, req)], check=True)


def install_models(target, full, dry):
    models = FULL_MODELS if full else LITE_MODELS
    log("Local models -> Hugging Face cache: " + ", ".join(models))
    if dry:
        return
    py = os.path.join(target, ".venv", "Scripts" if IS_WIN else "bin",
                      "python.exe" if IS_WIN else "python")
    if not os.path.exists(py):
        py = _python_exe()
    code = ("from huggingface_hub import snapshot_download\n"
            "import sys\n"
            "for m in sys.argv[1:]:\n"
            "    print('downloading', m)\n"
            "    snapshot_download(m)\n")
    subprocess.run([py, "-c", code] + models, check=True)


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
    """Where the add-on goes per detected Blender user folder.

    Blender 4.2+/5.x (incl. 5.2.2 LTS) uses the Extensions system:
    the package (with blender_manifest.toml) belongs in
    <ver>/extensions/user_default/amvfx_blender_export and enables as
    module 'bl_ext.user_default.amvfx_blender_export'. Dropping it in
    the legacy scripts/addons folder is why it did not show in
    Preferences > Add-ons on 5.2.2 (John, 2026-12-10). Older Blender
    keeps the legacy scripts/addons layout.
    Returns [(dest_dir, module_name), ...]."""
    plan = []
    for d in addons_dirs:
        ver = _blender_version_of_dir(d)
        # d is <base>/<ver>/scripts/addons (either separator style)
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
    # Env-relocated Blender (mirror host_extensions.py): version
    # is not in the path and the legacy copy alone does not show
    # on 4.2+/5.x, so also place the Extensions-layout copy.
    if not os.environ.get("AMVFX_BLENDER_ADDONS_DIRS"):
        ext = _blender_env_extensions_dir()
        if ext:
            dest = os.path.join(ext, "user_default",
                                "amvfx_blender_export")
            if dest not in [p[0] for p in plan]:
                plan.append(
                    (dest, "bl_ext.user_default.amvfx_blender_export"))
    return plan


def blender_enable_expr():
    """Headless Blender expression enabling exactly ONE AMVFX
    copy in that Blender: the extension module on 4.2+/5.x, the
    legacy module below, disabling the other copy first. Both
    layouts may exist on disk (different Blender versions / env
    relocation), but both enabled in one Blender register the
    same operators/panels twice and the stale copy can win."""
    return (
        "import bpy\n"
        "_ext = 'bl_ext.user_default.amvfx_blender_export'\n"
        "_legacy = 'amvfx_blender_export'\n"
        "_want, _other = ((_ext, _legacy) "
        "if bpy.app.version >= (4, 2, 0) "
        "else (_legacy, _ext))\n"
        "try:\n"
        "    bpy.ops.preferences.addon_disable(module=_other)\n"
        "except Exception:\n"
        "    pass\n"
        "try:\n"
        "    bpy.ops.preferences.addon_enable(module=_want)\n"
        "except Exception:\n"
        "    pass\n"
        "bpy.ops.wm.save_userpref()\n")


def install_blender_addon(target, dry):
    dirs = detect_blender_addons_dirs()
    plan = blender_install_plan(dirs)
    src = os.path.join(PAYLOAD, "Blender Export", "amvfx_blender_export")
    if not plan:
        log("Blender add-on: no Blender user folders detected - skipped. "
            "In Blender 4.2+/5.x use Edit > Preferences > Add-ons > "
            "Install from Disk with AMVFX_Blender_Extension.zip "
            "(build it: python \"Blender Export/build_zip.py\").")
        return
    for dst, _module in plan:
        log(f"Blender add-on -> {dst}")
        if dry:
            continue
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        if os.path.exists(dst):
            shutil.rmtree(dst)
        shutil.copytree(src, dst, ignore=IGNORE)
    binary = detect_blender_binary()
    if binary and not dry:
        log("Blender add-on: enabling in Blender preferences "
            "(exactly one copy: extension on 4.2+/5.x, legacy "
            "below; the other copy is disabled if it was on)...")
        # NOTE: no --factory-startup (would overwrite user prefs).
        expr = blender_enable_expr()
        try:
            done = subprocess.run([binary, "-b", "--python-expr", expr],
                                  capture_output=True, timeout=300)
            if done.returncode == 0:
                log("Blender add-on: enabled (restart Blender if it "
                    "is open).")
            else:
                # The return code was ignored: a Blender that
                # failed to start/enable still logged "enabled".
                log("Blender add-on: copied, but auto-enable exited "
                    f"with code {done.returncode}; enable it in "
                    "Edit > Preferences > Add-ons.")
        except Exception as exc:
            log(f"Blender add-on: auto-enable failed ({exc}); enable it in "
                "Edit > Preferences > Add-ons.")
    elif binary:
        log("Blender add-on: (dry-run) would auto-enable via " + binary)

def install_ae_panel(target, dry):
    dirs = detect_ae_panel_dirs()
    src = os.path.join(PAYLOAD, "AE", "AMVFX_Panel.jsx")
    if not dirs:
        log("AE panel: no After Effects install detected - skipped. Copy "
            "AE/AMVFX_Panel.jsx into AE's Scripts/ScriptUI Panels folder "
            "manually (see AE/README.md).")
        return
    for d in dirs:
        dst = os.path.join(d, "AMVFX_Panel.jsx")
        log(f"AE panel -> {dst}")
        if dry:
            continue
        try:
            shutil.copy2(src, dst)
        except OSError:
            # Errno 13: Program Files needs admin. AE also loads
            # the per-user Documents copy — install that instead
            # of failing (John, 2026-12-13).
            year = _ae_year(d)
            user_dirs = [ud for ud in
                         detect_ae_user_panel_dirs(dirs)
                         if _ae_year(ud) == year] or \
                detect_ae_user_panel_dirs(dirs)
            done = False
            for ud in user_dirs:
                try:
                    os.makedirs(ud, exist_ok=True)
                    shutil.copy2(src, os.path.join(ud,
                                                   "AMVFX_Panel.jsx"))
                    log(f"AE panel -> {ud} (per-user copy; app "
                        "folder needs admin). Restart After "
                        "Effects to load it.")
                    done = True
                except OSError as exc:
                    log(f"AE panel: per-user copy failed ({exc}).")
            if not done:
                log("AE panel: permission denied (the Adobe Program "
                    "Files folder needs admin) and no per-user "
                    "folder worked. Copy AE/AMVFX_Panel.jsx into "
                    "Documents/Adobe/After Effects <year>/Scripts/"
                    "ScriptUI Panels manually, or re-run this "
                    "installer as administrator.")


def install_cep(target, dry):
    base = detect_cep_dir()
    dst = os.path.join(base, "com.amvfx.panel")
    src = os.path.join(PAYLOAD, "AE", "cep-extension")
    # Prefer the installed copy: install_app generated the CEP panel
    # icons (images/IconLight.png etc.) into the target tree, while
    # the payload source is text-only and has none -- copying from
    # PAYLOAD left AE with a generic panel icon.
    target_src = os.path.join(target, "AE", "cep-extension")
    if os.path.isfile(os.path.join(target_src, "images",
                                   "IconLight.png")):
        src = target_src
    log(f"AE CEP extension -> {dst}")
    if dry:
        return
    if not os.environ.get("AMVFX_CEP_DIR") and not (
            os.path.isdir(base)
            or os.path.isdir(os.path.dirname(base))):
        # No Adobe CEP folder at all = no After Effects: creating
        # the whole Adobe tree on such a machine (the checkbox
        # defaults on) left orphan folders and claimed an install
        # no host would ever load. Same rule as host sync.
        log("AE CEP extension: no After Effects CEP folder "
            "detected - skipped.")
        return
    os.makedirs(base, exist_ok=True)
    if os.path.exists(dst):
        shutil.rmtree(dst)
    shutil.copytree(src, dst, ignore=IGNORE)
    # unsigned extensions need PlayerDebugMode=1 (per-user, no admin)
    try:
        if IS_MAC:
            for v in ("9", "10", "11", "12"):
                subprocess.run(["defaults", "write", f"com.adobe.CSXS.{v}",
                                "PlayerDebugMode", "1"], capture_output=True)
        elif IS_WIN:
            import winreg
            for v in ("9", "10", "11", "12"):
                key = winreg.CreateKey(winreg.HKEY_CURRENT_USER,
                                       rf"Software\Adobe\CSXS.{v}")
                winreg.SetValueEx(key, "PlayerDebugMode", 0, winreg.REG_SZ, "1")
                winreg.CloseKey(key)
    except Exception as exc:
        log(f"CEP: could not set PlayerDebugMode automatically ({exc}); "
            "see AE/README.md.")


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


def install_davinci(target, dry):
    src = os.path.join(PAYLOAD, "DaVinci", "AMVFX_Resolve.py")
    dst_dir = detect_resolve_scripts_dir()
    dst = os.path.join(dst_dir, "AMVFX_Resolve.py")
    log(f"DaVinci Resolve script -> {dst}")
    if dry or not os.path.isfile(src):
        return
    if not os.environ.get("AMVFX_RESOLVE_SCRIPTS_DIR") and not (
            os.path.isdir(dst_dir)
            or os.path.isdir(os.path.dirname(dst_dir))):
        log("DaVinci Resolve script: no Resolve scripts folder "
            "detected - skipped.")
        return
    os.makedirs(dst_dir, exist_ok=True)
    shutil.copy2(src, dst)


def detect_desktop_dir():
    override = os.environ.get("AMVFX_DESKTOP_DIR")
    if override:
        return override
    home = os.path.expanduser("~")
    if IS_WIN:
        return os.path.join(os.environ.get("USERPROFILE", home), "Desktop")
    return os.path.join(home, "Desktop")


def _venv_python(target, windowed=False):
    if IS_WIN:
        names = ("pythonw.exe", "python.exe") if windowed else ("python.exe",)
        sub = "Scripts"
    else:
        names = ("python",)
        sub = "bin"
    for n in names:
        p = os.path.join(target, ".venv", sub, n)
        if os.path.exists(p):
            return p
    return os.path.join(target, ".venv", sub, names[-1])


def _ps_quote(s):
    """Quote a string as a PowerShell single-quoted literal: wrap in
    single quotes and double any embedded single quote (the PowerShell
    escape). Paths with spaces already worked; a ' in a username or
    folder name used to break the .lnk creation command."""
    return "'" + str(s).replace("'", "''") + "'"


def install_shortcut(target, dry):
    """Desktop shortcut that opens the app (via launch_amvfx.py)."""
    desktop = detect_desktop_dir()
    launcher = os.path.join(target, "launch_amvfx.py")
    py = _venv_python(target, windowed=True)
    if IS_WIN:
        lnk = os.path.join(desktop, "AMVFX.lnk")
        log(f"Desktop shortcut -> {lnk}")
        if dry:
            return
        os.makedirs(desktop, exist_ok=True)
        ps = ("$ws = New-Object -ComObject WScript.Shell; "
              f"$s = $ws.CreateShortcut({_ps_quote(lnk)}); "
              f"$s.TargetPath = {_ps_quote(py)}; "
              f"$s.Arguments = {_ps_quote('\"' + launcher + '\"')}; "
              f"$s.WorkingDirectory = {_ps_quote(target)}; "
              "$s.Description = 'AMVFX - Anime Relight & VFX Passes'; "
              f"$s.IconLocation = {_ps_quote(os.path.join(target, 'desktop', 'assets', 'icon.ico'))}; "
              "$s.Save()")
        try:
            subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                           check=True, capture_output=True, timeout=60)
        except Exception as exc:
            bat = os.path.join(desktop, "AMVFX.bat")
            with open(bat, "w") as f:
                f.write(f'@echo off\r\ncd /d "{target}"\r\n'
                        f'"{py}" "{launcher}"\r\n')
            log(f"Desktop shortcut: .lnk creation failed ({exc}); "
                f"wrote {bat} instead.")
        return
    if IS_MAC:
        bundle = os.path.join(desktop, "AMVFX.app")
        log(f"Desktop app shortcut -> {bundle}")
        if dry:
            return
        macos_dir = os.path.join(bundle, "Contents", "MacOS")
        os.makedirs(macos_dir, exist_ok=True)
        script = os.path.join(macos_dir, "AMVFX")
        with open(script, "w") as f:
            f.write(f'#!/bin/sh\nexec "{py}" "{launcher}"\n')
        os.chmod(script, 0o755)
        resources = os.path.join(bundle, "Contents", "Resources")
        os.makedirs(resources, exist_ok=True)
        icon_src = os.path.join(target, "desktop", "assets", "icon.png")
        if os.path.isfile(icon_src):
            shutil.copy2(icon_src, os.path.join(resources, "icon.png"))
        with open(os.path.join(bundle, "Contents", "Info.plist"), "w") as f:
            f.write('<?xml version="1.0" encoding="UTF-8"?>\n'
                    '<plist version="1.0"><dict>'
                    '<key>CFBundleName</key><string>AMVFX</string>'
                    '<key>CFBundleExecutable</key><string>AMVFX</string>'
                    '<key>CFBundleIconFile</key><string>icon.png</string>'
                    '<key>CFBundleIdentifier</key><string>com.amvfx.app'
                    '</string></dict></plist>\n')
        return
    entry = os.path.join(desktop, "AMVFX.desktop")
    log(f"Desktop shortcut -> {entry}")
    if dry:
        return
    os.makedirs(desktop, exist_ok=True)
    with open(entry, "w") as f:
        f.write("[Desktop Entry]\nType=Application\nName=AMVFX\n"
                f'Exec="{py}" "{launcher}"\n'
                f"Path={target}\nTerminal=false\nCategories=Graphics;Video;\n"
                f"Icon={os.path.join(target, 'desktop', 'assets', 'icon.png')}\n")
    os.chmod(entry, 0o755)


# --------------------------------------------------------------------------
# UI: GUI checkboxes, terminal prompts, or flags
# --------------------------------------------------------------------------

# auto_update is deliberately NOT a default: do_install only writes
# the preference when a surface explicitly chose it (GUI checkbox
# seeded from the saved value, terminal prompt, --auto-update flag).
# Defaulting it True silently re-enabled auto-update on every
# reinstall for users who had turned it off in the app.
DEFAULTS = dict(app=True, models=True, full=False, blender=True,
                ae_panel=True, cep=True, davinci=True, shortcut=True,
                repair=False)


def _saved_auto_update():
    try:
        with open(os.path.join(os.path.expanduser("~"), ".amvfx",
                               "settings.json"),
                  encoding="utf-8") as f:
            cfg = json.load(f)
        if isinstance(cfg, dict) and "auto_update" in cfg:
            return bool(cfg["auto_update"])
    except Exception:
        pass
    return True


def gui_choices():
    """Modern installer window (same identity as the desktop app).
    Self-updates the payload first: an old installer folder must
    never install an old app/extensions again."""
    import tkinter as tk
    from tkinter import filedialog, scrolledtext
    boot_log = []
    version = self_update_payload(log_fn=boot_log.append)
    state = dict(DEFAULTS)
    state["auto_update"] = _saved_auto_update()
    if _looks_like_install(default_target()):
        state["repair"] = True
    BG, CARD, FG, MUTED, ACCENT = ("#14101f", "#1e1832", "#f2efff",
                                   "#b9b3d9", "#8b5cf6")
    root = tk.Tk()
    root.title(f"AMVFX Installer v{version}")
    root.configure(bg=BG)
    root.minsize(560, 640)
    tk.Label(root, text="AMVFX", bg=BG, fg=FG,
             font=("TkDefaultFont", 22, "bold")).pack(
                 anchor="w", padx=18, pady=(16, 0))
    tk.Label(root, text=f"Anime Relight & VFX Passes · v{version}",
             bg=BG, fg=MUTED, font=("TkDefaultFont", 11)).pack(
                 anchor="w", padx=18)
    tk.Label(root, text="App and host extensions install/update "
                        "together at the same version. Models, venv, "
                        "settings and custom presets are preserved.",
             bg=BG, fg=MUTED, wraplength=510, justify="left").pack(
                 anchor="w", padx=18, pady=(8, 4))
    target_var = tk.StringVar(value=default_target())
    row = tk.Frame(root, bg=BG); row.pack(anchor="w", padx=18, pady=8)
    tk.Label(row, text="Install folder:", bg=BG, fg=FG).pack(side="left")
    tk.Entry(row, textvariable=target_var, width=40, bg=CARD, fg=FG,
             insertbackground=FG, relief="flat").pack(side="left", padx=6)
    tk.Button(row, text="Browse...", bg=CARD, fg=FG, relief="flat",
              command=lambda: target_var.set(
                  filedialog.askdirectory() or target_var.get())).pack(
                      side="left")
    vars_ = {}
    boxes = [
        ("app", "AMVFX desktop app (required)", True),
        ("models", "Local models (Depth Anything V2 + BiRefNet, ~400 MB)", False),
        ("full", "Full model set (adds Marigold IID + Normals, GPU profile)", False),
        ("blender", "Blender add-on (updated in place, same version)", False),
        ("ae_panel", "After Effects panel — ScriptUI (updated in place)", False),
        ("cep", "After Effects CEP studio extension (updated in place)", False),
        ("davinci", "DaVinci Resolve script (updated in place)", False),
        ("shortcut", "Desktop shortcut (opens the desktop app)", False),
        ("auto_update", "Auto-update app + extensions together "
                        "(notification + countdown)", False),
        ("repair", "Repair / update existing install (keep venv + models)", False),
    ]
    for key, label, locked in boxes:
        v = tk.BooleanVar(value=state[key])
        vars_[key] = v
        cb = tk.Checkbutton(root, text=label, variable=v, bg=BG, fg=FG,
                            activebackground=BG, activeforeground=FG,
                            selectcolor=CARD, highlightthickness=0)
        if locked:
            cb.configure(state="disabled")
        cb.pack(anchor="w", padx=22, pady=1)
    out = scrolledtext.ScrolledText(root, width=68, height=11, bg=CARD,
                                    fg="#cfc9ff", relief="flat",
                                    insertbackground=FG)
    out.pack(padx=18, pady=10, fill="both", expand=True)
    for line in boot_log:
        out.insert("end", line + "\n")
    out.insert("end", "Ready.\n")

    def run_install():
        for k, v in vars_.items():
            state[k] = bool(v.get())
        state["target"] = target_var.get()
        out.insert("end", "Installing...\n")
        root.update_idletasks()
        try:
            do_install(state, dry=False, gui_log=lambda m: (
                out.insert("end", m + "\n"), out.see("end"),
                root.update_idletasks()))
            out.insert("end", "Done. Restart After Effects / Blender / "
                              "Resolve to load the updated extensions.\n")
        except Exception as exc:
            out.insert("end", f"Install failed: {exc}\n")
        out.see("end")

    tk.Button(root, text="Install / Update", command=run_install,
              bg=ACCENT, fg="white", relief="flat", width=22,
              font=("TkDefaultFont", 11, "bold")).pack(pady=(0, 16))
    root.mainloop()
    return None  # install already ran inside the GUI


def prompt_choices():
    state = dict(DEFAULTS)
    state["target"] = default_target()
    print("AMVFX installer — press Enter to accept the default.")
    t = input(f"Install folder [{state['target']}]: ").strip()
    if t:
        state["target"] = t
    questions = [
        ("models", "Download the local models now?"),
        ("full", "Include the full GPU model set (Marigold)?"),
        ("blender", "Install the Blender add-on into detected Blender folders?"),
        ("ae_panel", "Install the After Effects panel (.jsx) into detected AE folders?"),
        ("cep", "Install the After Effects CEP extension (unsigned mode)?"),
        ("davinci", "Install the DaVinci Resolve script?"),
        ("shortcut", "Create a Desktop shortcut that opens the app?"),
        ("auto_update", "Auto-update app + extensions together "
                        "(notification + countdown)?"),
    ]
    for key, q in questions:
        default_on = (_saved_auto_update() if key == "auto_update"
                      else DEFAULTS[key])
        d = "Y" if default_on else "n"
        ans = input(f"{q} [{'Y/n' if d == 'Y' else 'y/N'}]: ").strip().lower()
        state[key] = (ans not in ("n", "no")) if d == "Y" else (ans in ("y", "yes"))
    return state


def do_install(state, dry=False, gui_log=None):
    global log
    # The GUI log sink used to replace the module log forever, so a
    # later CLI/test install in the same process wrote into a dead
    # Tk widget. Restore it when this install returns.
    _prev_log = log
    if gui_log:
        log = gui_log
    try:
        return _do_install(state, dry=dry)
    finally:
        log = _prev_log


def _do_install(state, dry=False):
    target = state["target"]
    repair = state.get("repair", False)
    if repair:
        if not _looks_like_install(target):
            raise SystemExit(
                f"AMVFX repair: no existing install found at {target}. "
                "Run the installer without --repair for a fresh install.")
        log(f"Repair mode: refreshing files in {target}; "
            "keeping the venv and local models untouched.")
        state["skip_venv"] = True
        state["models"] = False
    elif _looks_like_install(target):
        log(f"Existing install detected at {target} - re-run with "
            "--repair to refresh files without touching the venv or "
            "local models.")
    install_app(target, dry)
    if not state.get("skip_venv"):
        install_venv(target, state.get("full", False), dry)
    if not dry:
        # FFmpeg is only needed for video output, but install the
        # bundled one anyway so video never fails on it later.
        py = _venv_python(target)
        if os.path.exists(py):
            r = subprocess.run(
                [py, "-m", "pip", "install", "imageio-ffmpeg"],
                capture_output=True, text=True)
            if r.returncode == 0:
                log("FFmpeg: bundled binary installed "
                    "(imageio-ffmpeg) for video output.")
            else:
                log("FFmpeg: bundled install failed; video output "
                    "will retry automatically, image-sequence "
                    "output works without it.")
    if state.get("models"):
        install_models(target, state.get("full", False), dry)
    if state.get("blender"):
        install_blender_addon(target, dry)
    if state.get("ae_panel"):
        install_ae_panel(target, dry)
    if state.get("cep"):
        install_cep(target, dry)
    if state.get("davinci", True):
        install_davinci(target, dry)
    if state.get("shortcut"):
        install_shortcut(target, dry)
    if not dry and "auto_update" in state:
        try:
            cfg_dir = os.path.join(os.path.expanduser("~"), ".amvfx")
            os.makedirs(cfg_dir, exist_ok=True)
            cfg_path = os.path.join(cfg_dir, "settings.json")
            cfg = {}
            if os.path.isfile(cfg_path):
                with open(cfg_path, encoding="utf-8") as f:
                    cfg = json.load(f) or {}
            if not isinstance(cfg, dict):
                cfg = {}
            cfg["auto_update"] = bool(state["auto_update"])
            with open(cfg_path, "w", encoding="utf-8") as f:
                json.dump(cfg, f, indent=2)
            log("Auto-update " + ("on (notification + countdown; "
                "app and host extensions update together)."
                if state["auto_update"] else "off."))
        except Exception as exc:
            log(f"Could not save auto-update preference ({exc}).")
    log(f"Finished. AMVFX v{payload_version()} -> {target}")
    log("Open the app from the Desktop shortcut, or run:  " +
        os.path.join(target, ".venv", "Scripts" if IS_WIN else "bin",
                     "python") + " " +
        os.path.join(target, "launch_amvfx.py"))


def main():
    ap = argparse.ArgumentParser(description="AMVFX installer")
    ap.add_argument("--target", default=None)
    ap.add_argument("--gui", action="store_true")
    ap.add_argument("--yes", action="store_true",
                    help="non-interactive: app + models + Blender + AE panel")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--repair", action="store_true",
                    help="repair an existing install: refresh the app "
                         "files and add-ons, keep the venv and models")
    ap.add_argument("--skip-venv", action="store_true",
                    help="copy files only; do not create the Python venv")
    ap.add_argument("--self-update", action="store_true",
                    help="download the latest payload first if this "
                         "installer folder is outdated")
    ap.add_argument("--auto-update", dest="auto_update",
                    action="store_true", default=None)
    ap.add_argument("--no-auto-update", dest="auto_update",
                    action="store_false", default=None)
    for name in ("models", "full", "blender", "ae-panel", "cep",
                 "davinci", "shortcut"):
        ap.add_argument(f"--with-{name}", dest=name.replace("-", "_"),
                        action="store_true", default=None)
        ap.add_argument(f"--no-{name}", dest=name.replace("-", "_"),
                        action="store_false", default=None)
    args = ap.parse_args()

    flags = {k: v for k, v in vars(args).items()
             if k in ("models", "full", "blender", "ae_panel", "cep",
                      "davinci", "shortcut", "auto_update")
             and v is not None}
    if args.gui:
        gui_choices()
        return 0
    if args.yes or flags or args.target or args.dry_run or args.skip_venv or args.repair:
        state = dict(DEFAULTS)
        state["target"] = args.target or default_target()
        state["skip_venv"] = args.skip_venv
        state["repair"] = args.repair
        state.update(flags)
        if args.yes:
            state.update(models=True, blender=True, ae_panel=True,
                         cep=True, davinci=True)
        if args.self_update and not args.dry_run:
            self_update_payload()
        do_install(state, dry=args.dry_run)
        return 0
    # interactive: GUI when a display exists, else terminal prompts
    if os.environ.get("DISPLAY") or IS_WIN or IS_MAC:
        try:
            gui_choices()
            return 0
        except Exception:
            pass
    state = prompt_choices()
    do_install(state, dry=args.dry_run)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
