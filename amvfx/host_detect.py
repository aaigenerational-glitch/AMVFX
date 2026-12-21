"""Desktop -> After Effects transfer (v0.254.0, WIP).

Detect installed AE years (via host_extensions panel dirs) and
running AE processes (tasklist / PowerShell on Windows, ps on
macOS/Linux -- parsers are pure functions over fixture text),
choose the target (most recently started running AE, else the
latest installed year), and transfer a timeline:

* always writes a mailbox entry ``<user_dir>/transfer/<id>.json``
  plus a generated standalone ``<id>.jsx`` (the CEP host's rig +
  timeline-builder core extracted verbatim between its markers,
  the timeline embedded, and a result-file writer);
* when a running AE with a known executable is found, invokes
  ``AfterFX -r <id>.jsx`` and polls for ``<id>.result.json`` --
  ``sent`` is True ONLY when that result file confirms the comp
  was built;
* otherwise returns an honest fallback ``{sent: False, reason,
  fallback_path, instructions}`` -- AE is never launched cold
  and success is never claimed without confirmation.

WIP boundary: the ``-r`` invocation against a running AE and
the generated script have not been verified inside a real
After Effects on this machine; the mailbox + fallback path is
the dependable route until John confirms the live send.
"""
import csv
import datetime
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import uuid

from . import settings as user_settings
from . import timeline as timeline_mod

IS_WIN = sys.platform.startswith("win")
IS_MAC = sys.platform == "darwin"

TRANSFER_KIND = "amvfx-transfer"
DEFAULT_TIMEOUT = 60.0
DEFAULT_POLL = 0.25

_RIG_BEGIN = "/* AMVFX_RIG_CORE_BEGIN */"
_RIG_END = "/* AMVFX_RIG_CORE_END */"
_CORE_BEGIN = "/* AMVFX_TIMELINE_CORE_BEGIN */"
_CORE_END = "/* AMVFX_TIMELINE_CORE_END */"


# ------------------------------------------------------------------
# installed AE (from host_extensions detection)
def _ae_year(path):
    for part in str(path).replace("\\", "/").split("/"):
        for prefix in ("Adobe After Effects ", "After Effects "):
            if part.startswith(prefix):
                year = part[len(prefix):].strip()
                if year.isdigit():
                    return int(year)
    return None


def installed_from_panel_dirs(panel_dirs, platform=None):
    """[{year, panel_dir, exe}] from ScriptUI Panels dirs.

    Pure: derives the AfterFX executable path from the panel
    dir layout (Windows Support Files, macOS app bundle)."""
    platform = platform or ("win" if IS_WIN else
                            "mac" if IS_MAC else "linux")
    out, seen = [], set()
    for panel_dir in panel_dirs or []:
        year = _ae_year(panel_dir)
        key = (year, str(panel_dir))
        if key in seen:
            continue
        seen.add(key)
        exe = None
        norm = str(panel_dir).replace("\\", "/").rstrip("/")
        if platform == "win":
            suffix = "/Support Files/Scripts/ScriptUI Panels"
            if norm.lower().endswith(suffix.lower()):
                exe = norm[:-len(suffix)] + \
                    "/Support Files/AfterFX.exe"
        elif platform == "mac":
            suffix = "/Scripts/ScriptUI Panels"
            if norm.endswith(suffix) and year:
                root = norm[:-len(suffix)]
                exe = (f"{root}/Adobe After Effects {year}.app"
                       f"/Contents/MacOS/After Effects")
        out.append({"year": year, "panel_dir": str(panel_dir),
                    "exe": exe})
    out.sort(key=lambda e: (e["year"] or 0), reverse=True)
    return out


def detect_installed_ae():
    from . import host_extensions
    panel_dirs = list(host_extensions.detect_ae_panel_dirs())
    installed = installed_from_panel_dirs(panel_dirs)
    # Per-user panel folders are weaker evidence (no exe path)
    # but still name a year the user has run.
    known_years = {e["year"] for e in installed}
    for year, path in sorted(
            host_extensions.detect_ae_user_panel_map(
                panel_dirs).items()):
        year_int = int(year) if str(year).isdigit() else None
        if year_int and year_int not in known_years:
            installed.append({"year": year_int,
                              "panel_dir": path, "exe": None,
                              "per_user_only": True})
    installed.sort(key=lambda e: (e["year"] or 0), reverse=True)
    return installed


# ------------------------------------------------------------------
# running AE process parsers (pure, fixture-tested)
def parse_tasklist_csv(text):
    """`tasklist /FO CSV` output -> running AE rows.

    Columns: Image Name, PID, Session Name, Session#, Mem Usage
    (header row optional with /NH). Only AfterFX.exe counts."""
    rows = []
    for row in csv.reader(io.StringIO(text or "")):
        if len(row) < 2:
            continue
        name = row[0].strip().strip('"')
        if name.lower() != "afterfx.exe":
            continue
        try:
            pid = int(row[1].strip().strip('"'))
        except ValueError:
            continue
        rows.append({"pid": pid, "name": name, "exe": None,
                     "year": None, "started_at": None})
    return rows


def parse_powershell_processes(text):
    """PowerShell Get-CimInstance Win32_Process JSON -> rows.

    Accepts a single object or a list (ConvertTo-Json emits a
    bare object for one process)."""
    try:
        data = json.loads(text or "")
    except (ValueError, TypeError):
        return []
    if isinstance(data, dict):
        data = [data]
    rows = []
    for proc in data if isinstance(data, list) else []:
        if not isinstance(proc, dict):
            continue
        name = str(proc.get("Name") or "")
        exe = proc.get("ExecutablePath") or None
        if name.lower() != "afterfx.exe" and not (
                exe and os.path.basename(
                    str(exe).replace("\\", "/")).lower()
                == "afterfx.exe"):
            continue
        rows.append({
            "pid": proc.get("ProcessId"),
            "name": name or "AfterFX.exe",
            "exe": exe,
            "year": _ae_year(exe) if exe else None,
            "started_at": proc.get("CreationDate") or None,
        })
    return rows


_PS_RE = re.compile(r"^\s*(\d+)\s+(.*\S)\s*$")


def parse_ps_output(text):
    """`ps -axo pid=,command=` output -> running AE rows.

    Matches the macOS app binary (.../Adobe After Effects
    <year>.app/Contents/MacOS/After Effects) and any AfterFX
    command line."""
    rows = []
    for line in (text or "").splitlines():
        match = _PS_RE.match(line)
        if not match:
            continue
        pid, command = int(match.group(1)), match.group(2)
        exe = command.split(" -")[0].strip()
        base = os.path.basename(exe.replace("\\", "/"))
        if base not in ("After Effects", "AfterFX",
                        "AfterFX.exe") and \
                "Adobe After Effects" not in exe:
            continue
        if "Adobe After Effects" not in exe and \
                base not in ("AfterFX", "AfterFX.exe"):
            continue
        rows.append({"pid": pid, "name": base, "exe": exe,
                     "year": _ae_year(exe),
                     "started_at": None})
    return rows


def _run_capture(cmd, timeout=15):
    proc = subprocess.run(cmd, capture_output=True, text=True,
                          timeout=timeout)
    return proc.stdout or ""


def detect_running_ae(runner=None):
    """Running AE processes on this machine ([] when none or
    detection is unavailable -- never raises)."""
    runner = runner or _run_capture
    try:
        if IS_WIN:
            ps_cmd = [
                "powershell", "-NoProfile", "-Command",
                "Get-CimInstance Win32_Process -Filter "
                "\"Name='AfterFX.exe'\" | Select-Object "
                "ProcessId,Name,ExecutablePath,CreationDate | "
                "ConvertTo-Json"]
            try:
                rows = parse_powershell_processes(runner(ps_cmd))
                if rows:
                    return rows
            except Exception:
                pass
            return parse_tasklist_csv(
                runner(["tasklist", "/FO", "CSV"]))
        return parse_ps_output(
            runner(["ps", "-axo", "pid=,command="]))
    except Exception:
        return []


# ------------------------------------------------------------------
# choice logic
def _norm_exe(path):
    return str(path or "").replace("\\", "/").rstrip("/").lower()


def choose_ae(installed, running):
    """Pick the transfer target.

    A running AE wins over an installed one (the transfer goes
    to the open app); among running instances the most
    recently started (started_at, then highest pid as a weak
    proxy) wins. With nothing running, the latest installed
    year is the named target for the fallback instructions.
    Returns {target, running, reason} (target may be None)."""
    installed = installed or []
    running = running or []
    if running:
        def recency(row):
            return (str(row.get("started_at") or ""),
                    row.get("pid") or 0)
        best = max(running, key=recency)
        match = None
        for entry in installed:
            if best.get("exe") and entry.get("exe") and \
                    _norm_exe(best["exe"]) == \
                    _norm_exe(entry["exe"]):
                match = entry
                break
            if best.get("year") and \
                    entry.get("year") == best["year"]:
                match = entry
        target = {
            "year": best.get("year") or
                    (match or {}).get("year"),
            "exe": best.get("exe") or (match or {}).get("exe"),
            "pid": best.get("pid"),
            "panel_dir": (match or {}).get("panel_dir"),
        }
        label = f"After Effects {target['year']}" \
            if target["year"] else "the running After Effects"
        return {"target": target, "running": True,
                "reason": f"{label} is running (pid "
                          f"{best.get('pid')}); sending to the "
                          "open app"}
    if installed:
        latest = max(installed,
                     key=lambda e: e.get("year") or 0)
        label = f"After Effects {latest['year']}" \
            if latest.get("year") else "After Effects"
        return {"target": dict(latest, pid=None),
                "running": False,
                "reason": f"{label} is installed but not "
                          "running"}
    return {"target": None, "running": False,
            "reason": "no After Effects install detected"}


def detect_hosts(runner=None):
    installed = detect_installed_ae()
    running = detect_running_ae(runner=runner)
    choice = choose_ae(installed, running)
    return {"installed": installed, "running": running,
            "chosen": choice["target"],
            "chosen_running": choice["running"],
            "reason": choice["reason"],
            "platform": sys.platform}


# ------------------------------------------------------------------
# standalone transfer script generation
def _extract_block(text, begin, end, what):
    start = text.find(begin)
    stop = text.find(end)
    if start < 0 or stop < 0 or stop <= start:
        raise ValueError(
            f"CEP host is missing the {what} markers "
            f"({begin} .. {end}); cannot generate the "
            "standalone transfer script")
    return text[start:stop + len(end)]


def host_builder_source(app_dir):
    """Rig + timeline-builder core extracted verbatim from the
    CEP host, so the generated script runs the same logic."""
    path = os.path.join(app_dir, "AE", "cep-extension", "host",
                        "AMVFX_Host.jsx")
    with open(path, encoding="utf-8") as f:
        text = f.read()
    rig = _extract_block(text, _RIG_BEGIN, _RIG_END, "rig")
    core = _extract_block(text, _CORE_BEGIN, _CORE_END,
                          "timeline core")
    return rig + "\n\n" + core


def generate_transfer_jsx(timeline, result_path, app_dir):
    """Standalone ExtendScript: builder core + embedded
    timeline + result-file writer (the confirmation the
    desktop polls for; also written when run by hand)."""
    embedded = json.dumps(timeline).replace(
        "\u2028", "\\u2028").replace("\u2029", "\\u2029")
    return (
        "/* AMVFX transfer script (generated, v0.254.0 WIP).\n"
        " * Run inside After Effects (File > Scripts > Run\n"
        " * Script File) or via AfterFX -r. Builds the timeline\n"
        " * comp with the same builder core as the CEP panel\n"
        " * and writes a result JSON the desktop app polls. */\n"
        + host_builder_source(app_dir) + "\n\n"
        "var AMVFX_TRANSFER_TIMELINE = " + embedded + ";\n"
        "var AMVFX_TRANSFER_RESULT = " +
        json.dumps(str(result_path)) + ";\n"
        "(function () {\n"
        "    var result;\n"
        "    try {\n"
        "        var built = amvfxBuildTimeline(\n"
        "            AMVFX_TRANSFER_TIMELINE, {\n"
        "                buildRig: amvfxBuildRelightRig,\n"
        "                addControls: amvfxRelightControls});\n"
        "        result = {ok: true, comp: built.compName,\n"
        "                  created: built.created,\n"
        "                  skipped: built.skipped,\n"
        "                  notes: built.notes};\n"
        "    } catch (e) {\n"
        "        result = {ok: false,\n"
        "                  error: e.toString()};\n"
        "    }\n"
        "    try {\n"
        "        var f = new File(AMVFX_TRANSFER_RESULT);\n"
        "        f.encoding = \"UTF-8\";\n"
        "        if (f.open(\"w\")) {\n"
        "            f.write(amvfxTlStringify(result));\n"
        "            f.close();\n"
        "        }\n"
        "    } catch (e2) {}\n"
        "    if (!result.ok)\n"
        "        alert(\"AMVFX transfer failed: \" +\n"
        "              result.error);\n"
        "})();\n")


def transfer_dir():
    return os.path.join(user_settings.user_dir(), "transfer")


def _atomic_write(path, text):
    folder = os.path.dirname(path)
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=".amvfx-",
                               suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def _fallback(reason, jsx_path, mailbox_path, choice):
    return {
        "sent": False,
        "reason": reason,
        "fallback_path": jsx_path,
        "mailbox_path": mailbox_path,
        "chosen": choice.get("target"),
        "instructions": (
            "Open After Effects, then File > Scripts > Run "
            f"Script File and choose {jsx_path} -- or open the "
            "AMVFX CEP panel's Library tab and Import to AE "
            "from the saved timeline. The timeline was NOT "
            "sent automatically."),
    }


def transfer_to_ae(timeline=None, job_dir=None, app_dir=None,
                   hosts=None, runner=None,
                   timeout=DEFAULT_TIMEOUT,
                   poll_interval=DEFAULT_POLL, sleep=time.sleep):
    """Send a timeline (or a job's built timeline) to AE.

    ``runner(cmd, timeout)`` is injectable for tests; the
    default is subprocess.run. ``sent`` is True only when the
    generated script's result file confirms the build."""
    if timeline is None and job_dir:
        timeline = timeline_mod.build_timeline(job_dir)
    if not isinstance(timeline, dict):
        raise ValueError("transfer needs a timeline object or "
                         "a job_dir")
    report = timeline_mod.validate_timeline(timeline)
    if not report["ok"]:
        raise ValueError("invalid timeline: " +
                         "; ".join(report["errors"]))
    if app_dir is None:
        app_dir = os.path.dirname(os.path.dirname(
            os.path.abspath(__file__)))
    transfer_id = datetime.datetime.now(
        datetime.timezone.utc).strftime("%Y%m%dT%H%M%S") + \
        "-" + uuid.uuid4().hex[:8]
    folder = transfer_dir()
    mailbox_path = os.path.join(folder, transfer_id + ".json")
    jsx_path = os.path.join(folder, transfer_id + ".jsx")
    result_path = os.path.join(folder,
                               transfer_id + ".result.json")
    jsx = generate_transfer_jsx(timeline, result_path, app_dir)
    _atomic_write(jsx_path, jsx)
    mailbox = {
        "kind": TRANSFER_KIND, "schema": 1, "id": transfer_id,
        "created_at": datetime.datetime.now(
            datetime.timezone.utc).isoformat(timespec="seconds"),
        "status": "pending",
        "timeline_name": timeline.get("name"),
        "job_dir": timeline.get("job_dir"),
        "jsx_path": jsx_path, "result_path": result_path,
        "timeline": timeline,
    }
    _atomic_write(mailbox_path,
                  json.dumps(mailbox, indent=2))

    hosts = hosts if hosts is not None else detect_hosts()
    choice = {"target": hosts.get("chosen"),
              "running": hosts.get("chosen_running")}
    target = choice["target"] or {}
    if not choice["running"]:
        return _fallback(
            hosts.get("reason") or
            "After Effects is not running; the transfer was "
            "written to the mailbox instead of being sent",
            jsx_path, mailbox_path, choice)
    exe = target.get("exe")
    if not exe:
        return _fallback(
            "After Effects is running but its executable path "
            "could not be determined, so the transfer script "
            "cannot be invoked automatically",
            jsx_path, mailbox_path, choice)

    def default_runner(cmd, timeout):
        return subprocess.run(cmd, capture_output=True,
                              text=True, timeout=timeout)

    runner = runner or default_runner
    try:
        runner([exe, "-r", jsx_path], timeout=timeout)
    except subprocess.TimeoutExpired:
        return _fallback(
            f"AfterFX -r did not finish within {timeout:g}s "
            "and no result file confirmed the build; the "
            "timeline may or may not have been built -- check "
            "After Effects before retrying",
            jsx_path, mailbox_path, choice)
    except OSError as exc:
        return _fallback(
            f"could not invoke {exe} -r: {exc}",
            jsx_path, mailbox_path, choice)

    deadline = time.monotonic() + timeout
    while True:
        if os.path.isfile(result_path):
            try:
                with open(result_path, encoding="utf-8") as f:
                    result = json.load(f)
            except (OSError, ValueError):
                result = None
            if isinstance(result, dict) and result.get("ok"):
                mailbox["status"] = "sent"
                mailbox["result"] = result
                _atomic_write(mailbox_path,
                              json.dumps(mailbox, indent=2))
                return {"sent": True, "comp": result.get("comp"),
                        "created": result.get("created"),
                        "skipped": result.get("skipped") or [],
                        "notes": result.get("notes") or [],
                        "mailbox_path": mailbox_path,
                        "fallback_path": jsx_path,
                        "chosen": target}
            if isinstance(result, dict):
                return _fallback(
                    "After Effects ran the transfer script but "
                    "the build failed: " +
                    str(result.get("error") or result),
                    jsx_path, mailbox_path, choice)
        if time.monotonic() >= deadline:
            return _fallback(
                "AfterFX -r ran but no result file confirmed "
                f"the build within {timeout:g}s; not claiming "
                "the timeline was sent -- check After Effects, "
                "or run the fallback script by hand",
                jsx_path, mailbox_path, choice)
        sleep(poll_interval)
