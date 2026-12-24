"""AMVFX in-app updater.

Checks the public GitHub repo for a newer VERSION and, on request,
updates the installed app **in place** - no reinstall. Only the app
payload is overwritten; the private ``.venv`` and any user outputs are
never touched, so models and settings survive an update.

Stdlib only (urllib + zipfile), so it works in the app, the CLI and the
installer alike:

    python -m amvfx.updater --check
    python -m amvfx.updater --apply
"""
import io
import json
import math
import os
import shutil
import sys
import tempfile
import time
import urllib.request
import zipfile

REPO = "aaigenerational-glitch/AMVFX"
BRANCH = "main"
VERSION_URL = (f"https://raw.githubusercontent.com/{REPO}/{BRANCH}/VERSION")
ZIPBALL_URL = f"https://codeload.github.com/{REPO}/zip/refs/heads/{BRANCH}"
COMMITS_URL = (f"https://api.github.com/repos/{REPO}/commits"
               f"?sha={BRANCH}&per_page=")

# Files/dirs an update is allowed to overwrite (mirrors the installer).
UPDATE_ITEMS = ["app.py", "launch_amvfx.py", "amvfx", "requirements.txt",
                "requirements-lite.txt", "LICENSE", "README.md", "MODELS.md",
                "VERSION", "AE", "Blender Export", "blender", "docs",
                "examples", "tests", "installer", "desktop", "DaVinci",
                "models.json", "CHANGELOG.md"]
# NEVER removed or overwritten by an update/install: the private venv,
# downloaded models, and everything user-owned (settings, custom
# presets, extensions, outputs). A model leaves the cache ONLY when a
# new release's models.json marks it removed/replaced, and the user is
# notified first (see model_changes).
PRESERVE = [".venv", "models", ".git", "outputs"]
# Host-extension payload inside UPDATE_ITEMS. The installer GUI's
# "Update host extensions" checkbox maps to these: unchecked means
# the AE/Blender/Resolve payload in the install folder is left
# exactly as it is (the app/engine still update). Nothing else is
# skippable - VERSION/amvfx must always move together.
EXTENSION_ITEMS = ["AE", "Blender Export", "blender", "DaVinci"]
# Payload a real AMVFX archive always carries. Verification used
# to require only VERSION + an amvfx/ dir, and every other
# UPDATE_ITEMS entry absent from the zip was deleted from the
# install ("absent from new release: stays removed") -- so a
# truncated or wrong-repo archive that was still a valid zip
# gutted the working app (app.py, desktop/, AE/...) and reported
# success. Core items must be present or the update refuses
# before touching anything; a non-core item absent from the
# archive keeps its installed copy instead of being deleted.
CORE_ITEMS = ["app.py", "launch_amvfx.py", "amvfx/__init__.py",
              "desktop", "installer", "VERSION", "requirements.txt"]
USER_DATA_NOTE = ("settings, custom presets, extensions, models and "
                  "the venv are preserved")
IGNORE = shutil.ignore_patterns(".git", ".venv", "__pycache__", "*.pyc",
                                "*.zip", ".DS_Store", "node_modules")
# Packaged Electron (electron-builder): main.js/preload/renderer
# load from the asar archive, while this updater swaps the
# extraResources copy under process.resourcesPath -- a copy the
# shell never loads. An in-app "update" therefore bumped VERSION
# and the engine while the shell/renderer stayed at the packaged
# version forever (or failed outright on read-only AppImage /
# /Applications layouts). Packaged builds must update by
# installing a fresh packaged release (electron-builder's
# auto-update route), never by swapping payload files. The shell
# passes AMVFX_PACKAGED=1 to the engine; apply refuses by name.
PACKAGED_NOTE = ("this is a packaged AMVFX build: in-app update "
                 "cannot replace the packaged shell/renderer, so "
                 "download and install the new packaged release "
                 "instead (settings, models and presets are kept)")


def is_packaged():
    return os.environ.get("AMVFX_PACKAGED") == "1"
TIMEOUT = 30


def _bust(url):
    """Append a unique cache-busting query parameter.

    raw.githubusercontent.com serves Cache-Control: max-age=300, so
    minutes after a push the CDN still returns the previous VERSION
    and the app reported "up to date" on the old release (John,
    2026-12-20: v0.248 installed, v0.258 pushed, check said current).
    A unique query makes every check/download a fresh cache key.
    """
    sep = "&" if "?" in url else "?"
    return f"{url}{sep}_amvfx_cb={time.time_ns()}"


def _fetch(url):
    # No-cache headers on every updater fetch (VERSION, commits,
    # models.json, zipball): none of these may ever be served stale.
    req = urllib.request.Request(url, headers={
        "User-Agent": "AMVFX-Updater",
        "Cache-Control": "no-cache",
        "Pragma": "no-cache",
    })
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        return resp.read()


def parse_version(text):
    # A prerelease/build suffix must not merge into the patch
    # number: "0.94.0-rc1" used to parse as (0, 94, 1) — newer
    # than the 0.94.0 release, a phantom update offered forever
    # (same for "+build5"). Cut the suffix off first, then take
    # each chunk's leading ASCII digits only: str.isdigit() also
    # matches superscripts ("\u00b2"), which int() then crashed
    # on, killing the update check outright.
    core = str(text).strip().lstrip("vV")
    core = core.split("-", 1)[0].split("+", 1)[0]
    parts = []
    for chunk in core.split("."):
        digits = ""
        for c in chunk.strip():
            if not ("0" <= c <= "9"):
                break
            digits += c
        # Cap the digit run before int(): a version chunk with
        # more than Python's 4300-digit int limit (a corrupt or
        # hostile VERSION file) crashed the update check with a
        # raw ValueError. 18 digits is beyond any real version,
        # and capping keeps the leading digits, so ordering
        # between huge chunks still reads correctly.
        parts.append(int(digits[:18]) if digits else 0)
    return tuple(parts) or (0,)


def is_version_text(text):
    """True only for a plausible version string ("0.200.0", "v1.2",
    "1.2.3-rc1"). parse_version is deliberately forgiving (garbage
    parses as 0), which is right for comparisons but wrong for
    deciding whether a fetched VERSION is a version at all: a proxy
    error page or an empty body used to read as "latest = <html>..."
    and the check reported "up to date" instead of failing."""
    core = str(text).strip().lstrip("vV")
    core = core.split("-", 1)[0].split("+", 1)[0]
    if not core:
        return False
    return all(chunk.strip() and all("0" <= c <= "9"
                                     for c in chunk.strip())
               for chunk in core.split("."))


def is_newer(remote, local):
    # Pad to equal length: "0.35" == "0.35.0", not older (tuple
    # comparison alone would call (0, 35) < (0, 35, 0) and offer a
    # phantom update forever).
    r, l = parse_version(remote), parse_version(local)
    n = max(len(r), len(l))
    return r + (0,) * (n - len(r)) > l + (0,) * (n - len(l))


def local_version(app_dir):
    vf = os.path.join(app_dir, "VERSION")
    if os.path.isfile(vf):
        # A corrupt/unreadable VERSION (binary bytes from a bad
        # unzip, a locked file) used to raise UnicodeDecodeError
        # / OSError here and kill the whole update check before
        # it started; fall through to the packaged version.
        try:
            with open(vf, encoding="utf-8", errors="replace") as f:
                v = f.read().strip()
        except OSError:
            v = ""
        # Replacement characters mean the bytes were not a
        # version at all — do not report them as one.
        if v and "\ufffd" not in v:
            return v
    try:
        from amvfx import __version__
        return __version__
    except Exception:
        return "0.0.0"


def remote_version():
    return _fetch(_bust(VERSION_URL)).decode("utf-8", "replace").strip()


def recent_commits(limit=5):
    """Return the latest commits on main as [{sha, message, date}].

    Uses the public GitHub REST commits endpoint (unauthenticated:
    60 requests/hour, and "Check for updates" makes one call, so this
    is well inside the budget). Any failure — offline, rate-limited,
    unexpected payload — returns [] instead of raising: the update
    check must never fail because the changelog could not be fetched.
    """
    try:
        n = max(1, min(int(limit), 20))
    except (TypeError, ValueError):
        n = 5
    try:
        raw = _fetch(_bust(COMMITS_URL + str(n)))
        data = json.loads(raw.decode("utf-8", "replace"))
    except Exception:
        return []
    commits = []
    if isinstance(data, list):
        for c in data:
            if not isinstance(c, dict):
                continue
            # Field types are not guaranteed either: a non-dict
            # commit/committer or a non-string sha/message/date
            # (a proxy, a mock, a changed API) used to crash here
            # with AttributeError/TypeError, breaking the promise
            # above that this never raises. Coerce defensively.
            inner = c.get("commit")
            inner = inner if isinstance(inner, dict) else {}
            msg = inner.get("message")
            msg = msg if isinstance(msg, str) else ""
            sha = c.get("sha")
            committer = inner.get("committer")
            committer = (committer if isinstance(committer, dict)
                         else {})
            date = committer.get("date")
            commits.append({
                "sha": sha[:7] if isinstance(sha, str) else "",
                "message": msg.splitlines()[0].strip() if msg else "",
                "date": date if isinstance(date, str) else "",
            })
    return commits


def load_model_manifest(app_dir):
    try:
        with open(os.path.join(app_dir, "models.json")) as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def model_changes(old_manifest, new_manifest):
    """Diff two models.json manifests -> user-facing notices.

    A model is only ever removed when the new manifest drops it or
    marks it replaced; each such change becomes a notice so the user
    is told before anything leaves their cache.
    """
    # Manifest shapes are not guaranteed either: a hand-edited or
    # corrupt models.json (local or remote) whose "models" or a
    # model entry is a string/list used to crash here with
    # AttributeError. Coerce non-dicts to empty so good entries
    # still produce their notices.
    def _models(manifest):
        models = (manifest.get("models")
                  if isinstance(manifest, dict) else None)
        return models if isinstance(models, dict) else {}

    def _repo(info):
        return info.get("repo", "") if isinstance(info, dict) else ""

    old = _models(old_manifest)
    new = _models(new_manifest)
    notices = []
    for name, info in new.items():
        if name not in old:
            notices.append({"model": name, "change": "added",
                            "detail": _repo(info)})
        elif _repo(old[name]) != _repo(info):
            notices.append({"model": name, "change": "replaced",
                            "detail": f"{_repo(old[name])} -> "
                                      f"{_repo(info)}; the old "
                                      "model will be removed"})
    for name, info in old.items():
        if name not in new:
            # Same malformed-entry guard as above: this branch
            # still called info.get() directly, so a removed
            # model whose old entry was a string/list crashed
            # the diff the v0.98.0 fix was meant to harden.
            repo = _repo(info)
            notices.append({"model": name, "change": "removed",
                            "detail": (f"{repo} is no longer used "
                                       "and will be removed"
                                       if repo else
                                       "no longer used and will "
                                       "be removed")})
    return notices


def next_check_due(settings, now):
    """Auto-update schedule: (due: bool, seconds_until_due)."""
    settings = settings if isinstance(settings, dict) else {}
    if not settings.get("auto_update", True):
        return False, None
    # NaN/inf survive float() (JSON allows both literals, and a
    # hand-edited settings file can carry them): int(inf) raised
    # OverflowError and int(nan) ValueError, crashing the
    # auto-update schedule instead of falling back to defaults.
    try:
        hours_f = float(settings.get("update_interval_hours", 24))
        hours = int(hours_f) if math.isfinite(hours_f) else 24
    except (TypeError, ValueError, OverflowError):
        hours = 24
    interval = max(1, min(hours, 24 * 30)) * 3600
    try:
        last = float(settings.get("last_update_check") or 0)
        if not math.isfinite(last):
            last = 0
    except (TypeError, ValueError, OverflowError):
        last = 0
    if not isinstance(now, (int, float)) or not math.isfinite(now):
        return True, 0
    due_at = last + interval
    return now >= due_at, max(0, int(due_at - now))


def check_for_update(app_dir):
    """Return {current, latest, update_available} or {error: ...}."""
    current = local_version(app_dir)
    try:
        latest = remote_version()
    except Exception as exc:
        return {"current": current, "latest": None,
                "update_available": False, "error": str(exc)}
    if not is_version_text(latest):
        # A 200 response that is not a version (proxy/captive-portal
        # HTML, empty body) is a failed check, not "up to date".
        return {"current": current, "latest": None,
                "update_available": False,
                "error": "GitHub returned an unreadable version "
                         f"response ({latest[:60]!r}); check the "
                         "connection and try again"}
    available = is_newer(latest, current)
    changes = []
    if available:
        try:
            remote_manifest = json.loads(_fetch(_bust(
                f"https://raw.githubusercontent.com/{REPO}/{BRANCH}"
                "/models.json")).decode("utf-8", "replace"))
            changes = model_changes(load_model_manifest(app_dir),
                                    remote_manifest)
        except Exception:
            changes = []
    return {"current": current, "latest": latest,
            "update_available": available, "error": None,
            "model_changes": changes,
            "preserves": USER_DATA_NOTE,
            "packaged": is_packaged(),
            "apply_blocked": PACKAGED_NOTE if is_packaged()
            else None,
            "recent_commits": recent_commits() if available else []}


# Icon binaries are generated from desktop/assets/icon.svg and are
# not in git, so the update zipball never carries them -- but the
# payload swap replaces desktop/ and AE/ wholesale, deleting every
# generated icon. The post-update restart is Electron app.relaunch()
# (not launch_amvfx.py, the only ensure_icons caller), so the app
# came back with the default Electron icon, 404 favicons and a
# shortcut pointing at a deleted icon.ico until a manual relaunch.
_GENERATED_ICONS = (
    os.path.join("desktop", "assets", "icon.png"),
    os.path.join("desktop", "assets", "icon-512.png"),
    os.path.join("desktop", "assets", "icon-256.png"),
    os.path.join("desktop", "assets", "icon-128.png"),
    os.path.join("desktop", "assets", "icon.ico"),
    os.path.join("desktop", "assets", "icon-mac.png"),
    os.path.join("desktop", "renderer", "favicon.ico"),
    os.path.join("desktop", "renderer", "favicon.png"),
    os.path.join("desktop", "renderer", "apple-touch-icon.png"),
    os.path.join("AE", "cep-extension", "images", "IconLight.png"),
    os.path.join("AE", "cep-extension", "images", "IconLight@2X.png"),
    os.path.join("AE", "cep-extension", "images", "IconDark.png"),
    os.path.join("AE", "cep-extension", "images", "IconDark@2X.png"),
    os.path.join("AE", "cep-extension", "images",
                 "IconLightRollOver.png"),
    os.path.join("AE", "cep-extension", "images",
                 "IconLightRollOver@2X.png"),
    os.path.join("AE", "cep-extension", "images",
                 "IconDarkRollOver.png"),
    os.path.join("AE", "cep-extension", "images",
                 "IconDarkRollOver@2X.png"),
)


def _restore_generated_icons(app_dir, backup, log):
    """Regenerate icons after the payload swap; fall back to the
    pre-update copies in the backup when generation cannot run
    (e.g. Pillow absent from the updater's interpreter)."""
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "amvfx_make_icons_update",
            os.path.join(app_dir, "desktop", "make_icons.py"))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module.ensure_icons()
    except Exception as exc:
        log(f"Icon regeneration after update skipped ({exc}); "
            "restoring the previous icons.")
    for rel in _GENERATED_ICONS:
        dst = os.path.join(app_dir, rel)
        saved = os.path.join(backup, rel)
        if not os.path.isfile(dst) and os.path.isfile(saved):
            try:
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copy2(saved, dst)
            except OSError:
                pass


def apply_update(app_dir, source=None, log=print, skip_extensions=False,
                 result=None, packaged=None):
    """Download the latest repo ZIP and overwrite the payload in place.

    `source` may be a local .zip path (used by the tests); default is the
    GitHub zipball of the main branch. Returns the new version string.
    Refuses before downloading when packaged (see PACKAGED_NOTE).
    """
    if packaged is None:
        packaged = is_packaged()
    if packaged:
        raise RuntimeError(
            "Update not applied: " + PACKAGED_NOTE + ".")
    app_dir = os.path.abspath(app_dir)
    if source and os.path.isfile(source):
        with open(source, "rb") as f:
            data = f.read()
    else:
        log("Downloading the latest AMVFX from GitHub...")
        data = _fetch(_bust(source) if source else _bust(ZIPBALL_URL))
    work = tempfile.mkdtemp(prefix="amvfx_update_")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            # Zip-slip guard: never extract a member that would land
            # outside the staging dir (../, absolute, drive paths).
            root = os.path.realpath(work)
            for member in z.infolist():
                dest = os.path.realpath(os.path.join(work, member.filename))
                if dest != root and not dest.startswith(root + os.sep):
                    raise RuntimeError(
                        f"Unsafe path in update archive: {member.filename}")
            z.extractall(work)
        # __MACOSX/ rides along in zips made on macOS; counting it
        # as a second root rejected a perfectly good archive.
        roots = [d for d in os.listdir(work)
                 if d != "__MACOSX"
                 and os.path.isdir(os.path.join(work, d))]
        if len(roots) != 1:
            raise RuntimeError("Unexpected update archive layout.")
        src_root = os.path.join(work, roots[0])
        # Verify the archive really is AMVFX before touching the
        # installed payload - a truncated/wrong zip must not delete
        # the working app.
        # Type matters, not just existence: a zip with app.py/ as
        # a directory and desktop as a file passed the exists
        # check and swapped the installed app.py file for a dir
        # and desktop/ for a file, reporting success.
        missing_core = [item for item in CORE_ITEMS
                        if not (os.path.isdir(os.path.join(
                                    src_root, item))
                                if item in ("desktop", "installer")
                                else os.path.isfile(os.path.join(
                                    src_root, item)))]
        if missing_core:
            raise RuntimeError(
                "Update archive is incomplete (missing "
                + ", ".join(missing_core)
                + "); installed app left untouched. "
                "Try the update again.")
        # Read the archive's own VERSION directly: local_version()
        # falls back to the *installed* package version, so a
        # corrupt archive VERSION reported "Updated -> v<old>" for
        # whatever was actually swapped in. A branch zipball can
        # also move between check and apply (GitHub docs), and the
        # Gradio Update button applies without a prior check, so
        # refuse an unreadable or older archive before touching
        # the payload; an equal version is a repair reinstall.
        try:
            with open(os.path.join(src_root, "VERSION"),
                      encoding="utf-8", errors="replace") as f:
                new_version = f.read().strip()
        except OSError:
            new_version = ""
        if not is_version_text(new_version):
            raise RuntimeError(
                "Update archive VERSION is unreadable; installed "
                "app left untouched. Try the update again.")
        installed = local_version(app_dir)
        if is_newer(installed, new_version):
            raise RuntimeError(
                f"Update archive is v{new_version}, older than "
                f"the installed v{installed}; refusing to "
                "downgrade. Installed app left untouched.")
        repair = not is_newer(new_version, installed)
        for notice in model_changes(load_model_manifest(app_dir),
                                    load_model_manifest(src_root)):
            log(f"Model {notice['change']}: {notice['model']} - "
                f"{notice['detail']}")
        # Swap payload items via a backup dir: each old item is moved
        # aside (not deleted) and only dropped once every new item is
        # in place, so a failure mid-update rolls back to the working
        # version instead of leaving a half-replaced app. Preserved /
        # user data is never in UPDATE_ITEMS, so it is never touched.
        # Backup lives inside app_dir so os.replace stays on one
        # filesystem (temp dir may be a different device).
        backup = os.path.join(app_dir, ".amvfx-update-backup")
        shutil.rmtree(backup, ignore_errors=True)
        if os.path.lexists(backup):
            # A locked leftover backup (antivirus, a crashed update)
            # used to merge with this update's backup: rollback then
            # restored stale files, and os.replace onto a non-empty
            # stale dir failed mid-swap. Refuse before touching the
            # payload, naming the fix.
            raise RuntimeError(
                f"could not clear the previous update backup at "
                f"{backup} (a file there may be locked) -- close "
                "AMVFX/host apps, delete that folder, and retry; "
                "the installed app was left untouched")
        os.makedirs(backup, exist_ok=True)
        swapped = []
        try:
            for item in UPDATE_ITEMS:
                if item in PRESERVE:
                    continue
                if skip_extensions and item in EXTENSION_ITEMS:
                    # Installer opt-out: leave the installed host
                    # extensions untouched (not moved to backup, so
                    # a rollback cannot disturb them either).
                    log(f"Skipping host extension payload: {item} "
                        "(left as installed)")
                    continue
                src = os.path.join(src_root, item)
                dst = os.path.join(app_dir, item)
                if not os.path.lexists(src):
                    # Absent from the archive: keep the installed
                    # copy. Deleting it (the old behaviour) let a
                    # partial archive gut the app; a genuinely
                    # retired payload item lingering is harmless
                    # next to a broken install, and the log names
                    # it so the skew is never silent.
                    if os.path.lexists(dst):
                        log(f"Update archive has no {item}; "
                            "keeping the installed copy.")
                    continue
                if os.path.lexists(dst):
                    os.replace(dst, os.path.join(backup, item))
                swapped.append(item)
                if os.path.isdir(src):
                    shutil.copytree(src, dst, ignore=IGNORE)
                elif os.path.isfile(src):
                    shutil.copy2(src, dst)
        except BaseException:
            for item in swapped:
                dst = os.path.join(app_dir, item)
                saved = os.path.join(backup, item)
                if os.path.isdir(dst) and not os.path.islink(dst):
                    shutil.rmtree(dst, ignore_errors=True)
                elif os.path.lexists(dst):
                    os.remove(dst)
                if os.path.lexists(saved):
                    os.replace(saved, dst)
            shutil.rmtree(backup, ignore_errors=True)
            raise
        _restore_generated_icons(app_dir, backup, log)
        # desktop/node_modules is the locally installed Electron
        # (launch_amvfx.py prefers it; without it launch falls
        # back to npx --yes electron, a network download). The
        # wholesale desktop/ swap deleted it on every update.
        saved_modules = os.path.join(backup, "desktop",
                                     "node_modules")
        live_modules = os.path.join(app_dir, "desktop",
                                    "node_modules")
        if os.path.isdir(saved_modules) and \
                not os.path.lexists(live_modules):
            try:
                os.replace(saved_modules, live_modules)
            except OSError as exc:
                log(f"Could not restore desktop/node_modules "
                    f"({exc}); the next launch will fetch "
                    "Electron again.")
        shutil.rmtree(backup, ignore_errors=True)
        # App and host extensions move together: replace the copies
        # inside After Effects / Blender / Resolve too, not just the
        # payload in this folder (the stale-extension bug, John
        # 2026-12-11). A locked host folder is reported, never fatal.
        sync_report = []
        if skip_extensions:
            log("Host extension copies left as installed "
                "(installer opt-out).")
        else:
            from . import host_extensions
            try:
                sync_report = host_extensions.sync_host_extensions(
                    app_dir, log=log, version=new_version)
            except Exception as exc:
                # The payload swap already succeeded and the backup
                # is gone: raising here reported "update failed" for
                # an app that HAD updated (and the restart prompt
                # never showed). Report the sync failure as its own
                # error row instead.
                sync_report = [{
                    "name": "Host extensions", "destination": "",
                    "status": "error",
                    "detail": f"extension sync failed after the app "
                              f"updated ({exc}); run Sync host "
                              "extensions from the Updates tab"}]
                log(sync_report[0]["detail"])
        if result is not None:
            result["extension_sync"] = sync_report
        if repair:
            log(f"Reinstalled AMVFX v{new_version} in place "
                "(already current; payload repaired). "
                "Restart the app to use it.")
        else:
            log(f"Updated AMVFX in place -> v{new_version}. "
                "Restart the app to use it.")
        return new_version
    finally:
        shutil.rmtree(work, ignore_errors=True)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    app_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if "--app-dir" in argv:
        i = argv.index("--app-dir")
        if i + 1 >= len(argv):
            print("--app-dir needs a path")
            return 2
        app_dir = argv[i + 1]
    if "--sync-extensions" in argv:
        from . import host_extensions
        report = host_extensions.sync_host_extensions(app_dir)
        bad = [r for r in report if r["status"] == "error"]
        return 1 if bad else 0
    if "--apply" in argv:
        info = check_for_update(app_dir)
        if info.get("error"):
            print(f"Update check failed: {info['error']}")
            return 1
        if not info["update_available"]:
            print(f"Already up to date (v{info['current']}).")
            # Still repair stale host-extension copies: app current
            # does not mean AE/Blender/Resolve copies are.
            from . import host_extensions
            host_extensions.sync_host_extensions(app_dir)
            return 0
        print(f"Updating v{info['current']} -> v{info['latest']} ...")
        apply_update(app_dir)
        return 0
    info = check_for_update(app_dir)
    if info.get("error"):
        print(f"Could not check for updates: {info['error']}")
        return 1
    if info["update_available"]:
        print(f"Update available: v{info['current']} -> v{info['latest']} "
              "(run with --apply to install it)")
        for c in info.get("recent_commits") or []:
            print(f"  {c['sha']} {c['message']}")
    else:
        print(f"AMVFX v{info['current']} is up to date.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
