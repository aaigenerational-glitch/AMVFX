"""Workspace report: what AMVFX is holding on disk, read-only.

Research queue #15 (docs/RESEARCH_2026-12-19.md): workspace cleanup
with cache size. This bundle is the report half only -- it lists
the model cache (total + by model), stale/active incomplete
downloads, orphaned ``.amvfx_export_*`` staging folders (left behind
when a generate is killed mid-export; the pipeline builds exports
there and publishes atomically) and history jobs whose output is
missing on disk. It deletes NOTHING: deletion is the separate
confirmed cleanup action below (cleanup_workspace, dry-run by
default), and a report that quietly removed files would destroy
the evidence it exists to show.

Discovery is deliberately bounded: the HF model cache, the output
folders named in job history, the remembered last job folder, the
app folder, and any extra folders the caller names. Each known
folder and its immediate subfolders are checked for staging
orphans; the report never walks a whole drive.
"""
import os
import time

STAGING_PREFIX = ".amvfx_export_"
# An active (still resumable) incomplete download older than this is
# flagged old: nobody is coming back for a week-old partial, but it
# is still only reported, never deleted here.
OLD_INCOMPLETE_SECONDS = 7 * 24 * 3600


def _fmt_bytes(nbytes):
    nbytes = int(nbytes or 0)
    if nbytes >= 1073741824:
        return f"{nbytes / 1073741824:.2f} GB"
    if nbytes >= 1048576:
        return f"{nbytes / 1048576:.1f} MB"
    if nbytes >= 1024:
        return f"{nbytes / 1024:.1f} KB"
    return f"{nbytes} B"


def _tree_size(path, errors=None):
    """(bytes, files) under ``path``, each real file counted once.

    Snapshot symlinks share blobs in the HF cache, so counting by
    path would double-count every model; dedupe by (device, inode)
    of the resolved file. Symlinked directories are not followed
    (a link out of the cache must not inflate or escape the report);
    broken links and unreadable entries are counted in ``errors``
    when a list is passed, never raised.
    """
    total = 0
    files = 0
    seen = set()
    if os.path.isfile(path) and not os.path.islink(path):
        try:
            return os.path.getsize(path), 1
        except OSError:
            return 0, 0
    for root, dirs, names in os.walk(path):
        dirs[:] = [d for d in dirs
                   if not os.path.islink(os.path.join(root, d))]
        for name in names:
            fpath = os.path.join(root, name)
            try:
                st = os.stat(fpath)  # follows snapshot -> blob links
            except OSError:
                if errors is not None:
                    errors.append(fpath)
                continue
            key = (st.st_dev, st.st_ino)
            if key in seen:
                continue
            seen.add(key)
            total += st.st_size
            files += 1
    return total, files


def _age_seconds(path, now):
    try:
        return max(0.0, now - os.path.getmtime(path))
    except OSError:
        return None


def _incomplete_downloads(cache_dir, now):
    """Every ``*.incomplete`` under a models--* cache folder.

    kind "stale" = the finished blob already exists beside it (the
    download completed another way; reclaimable leftovers, the same
    definition models_library.prune_stale_incomplete uses).
    kind "active" = no finished blob: a partial download Repair can
    still resume. Both are reported with age/size; neither is
    deleted here.
    """
    out = []
    try:
        folders = sorted(os.listdir(cache_dir))
    except OSError:
        return out
    for folder_name in folders:
        if not folder_name.startswith("models--"):
            continue
        folder = os.path.join(cache_dir, folder_name)
        if not os.path.isdir(folder):
            continue
        repo = folder_name[len("models--"):].replace("--", "/")
        for root, dirs, names in os.walk(folder):
            dirs[:] = [d for d in dirs
                       if not os.path.islink(os.path.join(root, d))]
            for name in sorted(names):
                if not name.endswith(".incomplete"):
                    continue
                path = os.path.join(root, name)
                try:
                    size = os.path.getsize(path)
                except OSError:
                    continue
                finished = os.path.join(root, name.split(".", 1)[0])
                stale = (os.path.basename(root) == "blobs"
                         and os.path.isfile(finished)
                         and os.path.getsize(finished) > 0)
                age = _age_seconds(path, now)
                out.append({
                    "repo": repo, "path": path,
                    "kind": "stale" if stale else "active",
                    "stale": stale, "size_bytes": size,
                    "age_seconds": round(age, 1)
                                   if age is not None else None,
                    "old": bool(age is not None
                                and age > OLD_INCOMPLETE_SECONDS),
                })
    out.sort(key=lambda e: (-e["size_bytes"], e["path"]))
    return out


def _model_cache(cache_dir, now, errors):
    from . import models_library
    exists = os.path.isdir(cache_dir)
    total, files = _tree_size(cache_dir, errors) if exists else (0, 0)
    by_model = []
    catalog_repos = set()
    for entry in models_library.CATALOG:
        catalog_repos.add(entry["repo"])
        state = models_library.model_state(entry["repo"],
                                           cache_dir=cache_dir)
        folder = models_library._repo_folder(entry["repo"], cache_dir)
        folder_bytes, _ = (_tree_size(folder)
                           if os.path.isdir(folder) else (0, 0))
        by_model.append({
            "id": entry["id"], "name": entry["name"],
            "repo": entry["repo"], "wired": bool(entry.get("wired")),
            "state": state["state"],
            "installed": bool(state["installed"]),
            # Whole folder (blobs + snapshots + incomplete), deduped:
            # what removing this model would actually reclaim.
            "size_bytes": folder_bytes,
            "weight_bytes": state["size_bytes"],
            "incomplete_files": state["incomplete_files"],
            "incomplete_bytes": state["incomplete_bytes"],
            "stale_incomplete_files":
                state["stale_incomplete_files"],
            "stale_incomplete_bytes":
                state["stale_incomplete_bytes"],
            "detail": state["detail"],
        })
    # Cache folders no catalog entry claims (another tool's models,
    # or a model AMVFX dropped): still disk the user is paying for.
    unknown = []
    if exists:
        try:
            names = sorted(os.listdir(cache_dir))
        except OSError:
            names = []
        for name in names:
            if not name.startswith("models--"):
                continue
            repo = name[len("models--"):].replace("--", "/")
            if repo in catalog_repos:
                continue
            folder = os.path.join(cache_dir, name)
            if not os.path.isdir(folder):
                continue
            size, _ = _tree_size(folder)
            unknown.append({"repo": repo, "size_bytes": size,
                            "path": folder})
    by_model.sort(key=lambda e: (-e["size_bytes"], e["id"]))
    incomplete = _incomplete_downloads(cache_dir, now) if exists \
        else []
    return {
        "dir": cache_dir, "exists": exists,
        "total_bytes": total, "total_human": _fmt_bytes(total),
        "files": files,
        "by_model": by_model,
        "unknown_models": unknown,
        "incomplete_downloads": incomplete,
        "stale_incomplete_count":
            sum(1 for e in incomplete if e["stale"]),
        "stale_incomplete_bytes":
            sum(e["size_bytes"] for e in incomplete if e["stale"]),
        "active_incomplete_count":
            sum(1 for e in incomplete if not e["stale"]),
        "active_incomplete_bytes":
            sum(e["size_bytes"] for e in incomplete
                if not e["stale"]),
    }


def _staging_orphans(known_dirs, now):
    """``.amvfx_export_*`` folders in known dirs / their subfolders.

    The pipeline creates staging inside the job output folder, so a
    known job folder is checked directly; a known parent (app dir,
    a caller-named folder) is checked one level down, where its job
    folders sit. Nothing deeper is walked.
    """
    found = {}
    checked = []
    for known in known_dirs:
        if not known or not os.path.isdir(known):
            continue
        checked.append(known)
        candidates = [known]
        try:
            candidates += [os.path.join(known, name)
                           for name in sorted(os.listdir(known))]
        except OSError:
            pass
        for cand in candidates:
            if not os.path.isdir(cand):
                continue
            try:
                names = sorted(os.listdir(cand))
            except OSError:
                continue
            for name in names:
                if not name.startswith(STAGING_PREFIX):
                    continue
                path = os.path.join(cand, name)
                if not os.path.isdir(path) or path in found:
                    continue
                size, files = _tree_size(path)
                age = _age_seconds(path, now)
                found[path] = {
                    "path": path, "parent": cand,
                    "size_bytes": size, "files": files,
                    "age_seconds": round(age, 1)
                                   if age is not None else None,
                }
    orphans = sorted(found.values(),
                     key=lambda e: (-e["size_bytes"], e["path"]))
    return orphans, checked


def workspace_report(cache_dir=None, history_path=None,
                     history_entries=None, extra_dirs=None,
                     app_dir=None, last_job_dir=None, now=None):
    """Read-only workspace report dict. Deletes nothing, ever.

    cache_dir / history_path / history_entries / last_job_dir are
    injectable for tests and support; by default the HF cache, the
    recorded job history and the remembered last job folder are
    discovered. ``extra_dirs`` names more folders to check for
    staging orphans (each plus its immediate subfolders).
    """
    from . import history as history_mod, models_library
    now = time.time() if now is None else float(now)
    errors = []
    cache_dir = cache_dir or models_library.hf_cache_dir()
    cache = _model_cache(cache_dir, now, errors)

    if history_entries is None:
        history_entries = history_mod.load_history(history_path)
    annotated = history_mod.annotate_history(history_entries)
    missing, partial = [], []
    for row in annotated:
        item = {"time": row.get("time", ""),
                "input": row.get("input", ""),
                "output": row.get("output", ""),
                "status": row.get("status", ""),
                "missing_passes": row.get("missing_passes") or []}
        if row.get("status") == "partial":
            partial.append(item)
        elif not row.get("available"):
            missing.append(item)

    if last_job_dir is None:
        try:
            from . import settings as user_settings
            last_job_dir = user_settings.load_settings().get(
                "last_job_dir", "")
        except Exception:
            last_job_dir = ""
    known = []
    for cand in ([row.get("output") for row in annotated]
                 + [last_job_dir, app_dir]
                 + list(extra_dirs or [])):
        if isinstance(cand, str) and cand and cand not in known:
            known.append(cand)
    orphans, checked = _staging_orphans(known, now)

    return {
        "kind": "amvfx-workspace-report",
        "read_only": True,
        "deletion": "none -- report only; deletion needs the "
                    "separate confirmed workspace cleanup",
        "model_cache": cache,
        "staging_orphans": orphans,
        "staging_orphan_count": len(orphans),
        "staging_orphan_bytes": sum(e["size_bytes"]
                                     for e in orphans),
        "known_dirs_checked": checked,
        "history": {
            "total": len(annotated),
            "available": sum(1 for r in annotated
                             if r.get("available")),
            "missing": missing,
            "partial": partial,
        },
        "unreadable_entries": len(errors),
        "summary": (
            f"model cache {_fmt_bytes(cache['total_bytes'])} in "
            f"{cache['dir']}; "
            f"{cache['stale_incomplete_count']} stale incomplete "
            f"download(s) ({_fmt_bytes(cache['stale_incomplete_bytes'])})"
            f", {cache['active_incomplete_count']} active partial(s) "
            f"({_fmt_bytes(cache['active_incomplete_bytes'])}); "
            f"{len(orphans)} staging orphan(s) "
            f"({_fmt_bytes(sum(e['size_bytes'] for e in orphans))}); "
            f"{len(missing)} history job(s) missing on disk, "
            f"{len(partial)} partial. Report only -- nothing deleted."),
    }


def format_markdown(report):
    """The workspace report as markdown."""
    cache = report["model_cache"]
    lines = [
        "# AMVFX workspace report (read-only)",
        "",
        report["summary"],
        "",
        f"## Model cache: {cache['total_human']} "
        f"({cache['total_bytes']} bytes, {cache['files']} files) "
        f"in {cache['dir']}"
        + ("" if cache["exists"] else " (does not exist yet)"),
        "",
        "| Model | Repo | State | Size |",
        "|---|---|---|---:|",
    ]
    shown = [m for m in cache["by_model"] if m["size_bytes"]
             or m["state"] != "missing"]
    for m in shown:
        lines.append(f"| {m['name']} | {m['repo']} | {m['state']} | "
                     f"{_fmt_bytes(m['size_bytes'])} |")
    for m in cache["unknown_models"]:
        lines.append(f"| (not in catalog) | {m['repo']} | unknown | "
                     f"{_fmt_bytes(m['size_bytes'])} |")
    if not shown and not cache["unknown_models"]:
        lines.append("| (no models downloaded) | | | 0 B |")
    lines += ["", "## Incomplete downloads", ""]
    if cache["incomplete_downloads"]:
        for e in cache["incomplete_downloads"]:
            age = (f"{e['age_seconds'] / 3600:.1f}h old"
                   if e["age_seconds"] is not None else "age unknown")
            lines.append(
                f"- {e['kind']}: {e['repo']} -- "
                f"{_fmt_bytes(e['size_bytes'])}, {age} -- {e['path']}")
    else:
        lines.append("- none")
    lines += ["", "## Staging orphans (.amvfx_export_*)", ""]
    if report["staging_orphans"]:
        for e in report["staging_orphans"]:
            age = (f"{e['age_seconds'] / 3600:.1f}h old"
                   if e["age_seconds"] is not None else "age unknown")
            lines.append(
                f"- {_fmt_bytes(e['size_bytes'])} ({e['files']} "
                f"files), {age} -- {e['path']}")
    else:
        lines.append("- none in the known job/output folders")
    hist = report["history"]
    lines += ["", f"## History jobs ({hist['total']} recorded, "
                  f"{hist['available']} available)", ""]
    if hist["missing"]:
        for e in hist["missing"]:
            lines.append(f"- missing ({e['status']}): "
                         f"{e['input'] or '(unknown input)'} -> "
                         f"{e['output'] or '(no output folder)'}")
    else:
        lines.append("- none missing on disk")
    for e in hist["partial"]:
        lines.append(f"- partial (missing passes "
                     f"{', '.join(e['missing_passes'])}): "
                     f"{e['input']} -> {e['output']}")
    lines += ["", "Report only: nothing was deleted. "
                  "Confirmed cleanup (dry-run first): "
                  "python -m amvfx workspace-cleanup"]
    return "\n".join(lines) + "\n"


# ---- confirmed cleanup (v0.233.0) ------------------------------------
# The report above stays read-only. Cleanup is a separate, explicit
# action: dry-run by default (lists candidates + bytes, deletes
# nothing) and deletion only with confirm=True. It may delete ONLY
#   * stale incomplete downloads (finished blob already beside the
#     .incomplete, so nothing resumable is lost), and
#   * .amvfx_export_* staging orphans in the known job/output
#     folders the report checks,
# each older than the caller's threshold. Active partial downloads
# are kept at ANY age (Repair can resume them), finished model
# blobs/snapshots are never touched, and job folders/history are
# never touched. Every candidate is re-validated immediately
# before deletion (type, location, staleness, age), so a file that
# stopped being stale -- or a staging folder a generate just
# started writing -- between listing and deleting is kept.

DEFAULT_CLEANUP_OLDER_THAN_SECONDS = OLD_INCOMPLETE_SECONDS


def _validate_older_than(older_than_seconds):
    if isinstance(older_than_seconds, bool):
        raise ValueError(
            "older_than_seconds must be a number of seconds, "
            f"got {older_than_seconds!r}")
    try:
        value = float(older_than_seconds)
    except (TypeError, ValueError):
        raise ValueError(
            "older_than_seconds must be a number of seconds, "
            f"got {older_than_seconds!r}") from None
    import math
    if not math.isfinite(value) or value < 0:
        raise ValueError(
            "older_than_seconds must be finite and >= 0, "
            f"got {older_than_seconds!r}")
    return value


def _newest_mtime(path):
    """Newest mtime in a staging tree (dir + entries), or None.

    A staging folder's own mtime goes stale while files inside are
    still being written, so eligibility uses the newest entry:
    an orphan whose newest file is young is a live export, not
    garbage. Symlinked dirs are not followed (their link mtime
    counts, their target's contents never do). Unreadable entries
    return None -- unknown age is kept, never deleted."""
    newest = None
    stack = [path]
    while stack:
        current = stack.pop()
        try:
            mtime = os.lstat(current).st_mtime
        except OSError:
            return None
        newest = mtime if newest is None else max(newest, mtime)
        if os.path.isdir(current) and not os.path.islink(current):
            try:
                names = os.listdir(current)
            except OSError:
                return None
            stack.extend(os.path.join(current, n) for n in names)
    return newest


def _is_stale_incomplete_path(path, cache_dir):
    """Re-check, at deletion time, that ``path`` is still a stale
    incomplete inside the model cache: a real (non-symlink) file
    named *.incomplete in a models--*/blobs folder whose finished
    blob exists non-empty beside it. Anything else -- active
    partial, finished model, a path outside the cache -- is not
    deletable here, whatever an earlier listing said."""
    if os.path.islink(path) or not os.path.isfile(path):
        return False
    name = os.path.basename(path)
    if not name.endswith(".incomplete"):
        return False
    blobs = os.path.dirname(path)
    if os.path.basename(blobs) != "blobs":
        return False
    repo_folder = os.path.dirname(blobs)
    if not os.path.basename(repo_folder).startswith("models--"):
        return False
    cache_abs = os.path.normcase(os.path.abspath(cache_dir))
    path_abs = os.path.normcase(os.path.abspath(path))
    try:
        if os.path.commonpath([path_abs, cache_abs]) != cache_abs:
            return False
    except ValueError:
        return False
    finished = os.path.join(blobs, name.split(".", 1)[0])
    return (os.path.isfile(finished)
            and not os.path.islink(finished)
            and os.path.getsize(finished) > 0)


def _is_staging_path(path, known_dirs):
    """Re-check that ``path`` is a real (non-symlink)
    .amvfx_export_* folder directly inside a known job/output
    folder or one of its immediate subfolders -- the same bounded
    discovery the report uses. A symlinked staging name pointing
    elsewhere is never followed or deleted."""
    if os.path.islink(path) or not os.path.isdir(path):
        return False
    if not os.path.basename(path).startswith(STAGING_PREFIX):
        return False
    parent = os.path.normcase(os.path.abspath(
        os.path.dirname(path)))
    grandparent = os.path.normcase(os.path.abspath(
        os.path.dirname(os.path.dirname(path))))
    for known in known_dirs or []:
        known_abs = os.path.normcase(os.path.abspath(known))
        if parent == known_abs or grandparent == known_abs:
            return True
    return False


def cleanup_workspace(cache_dir=None, history_path=None,
                      history_entries=None, extra_dirs=None,
                      app_dir=None, last_job_dir=None, now=None,
                      older_than_seconds=
                      DEFAULT_CLEANUP_OLDER_THAN_SECONDS,
                      confirm=False):
    """Confirmed workspace cleanup; dry-run unless confirm=True.

    Candidates are ONLY stale incomplete downloads and
    .amvfx_export_* staging orphans older than
    ``older_than_seconds`` (default 7 days). Active partials,
    finished models and job folders are always kept and counted
    in ``kept`` so the result says what was deliberately spared.
    ``confirm`` must be a real boolean: a truthy string from a
    hand-rolled API call must never authorise deletion."""
    import shutil
    if not isinstance(confirm, bool):
        raise ValueError(
            f"confirm must be true or false, got {confirm!r} -- "
            "cleanup is a dry run unless confirm is exactly true")
    threshold = _validate_older_than(older_than_seconds)
    now = time.time() if now is None else float(now)
    report = workspace_report(
        cache_dir=cache_dir, history_path=history_path,
        history_entries=history_entries, extra_dirs=extra_dirs,
        app_dir=app_dir, last_job_dir=last_job_dir, now=now)
    cache = report["model_cache"]
    known_dirs = report["known_dirs_checked"]
    candidates = []
    kept = {"active_incomplete": 0, "active_incomplete_bytes": 0,
            "young_stale_incomplete": 0,
            "young_stale_incomplete_bytes": 0,
            "young_staging_orphans": 0,
            "young_staging_orphan_bytes": 0,
            "symlink_staging_orphans": 0}
    for entry in cache["incomplete_downloads"]:
        if not entry["stale"]:
            # Active partial: resumable, kept at any age.
            kept["active_incomplete"] += 1
            kept["active_incomplete_bytes"] += entry["size_bytes"]
            continue
        age = entry["age_seconds"]
        if age is None or age <= threshold:
            kept["young_stale_incomplete"] += 1
            kept["young_stale_incomplete_bytes"] += \
                entry["size_bytes"]
            continue
        candidates.append({
            "kind": "stale_incomplete", "path": entry["path"],
            "repo": entry["repo"], "size_bytes": entry["size_bytes"],
            "age_seconds": age})
    for entry in report["staging_orphans"]:
        if os.path.islink(entry["path"]):
            kept["symlink_staging_orphans"] += 1
            continue
        newest = _newest_mtime(entry["path"])
        age = None if newest is None else max(0.0, now - newest)
        if age is None or age <= threshold:
            kept["young_staging_orphans"] += 1
            kept["young_staging_orphan_bytes"] += \
                entry["size_bytes"]
            continue
        candidates.append({
            "kind": "staging_orphan", "path": entry["path"],
            "size_bytes": entry["size_bytes"],
            "files": entry["files"], "age_seconds": round(age, 1)})
    candidates.sort(key=lambda e: (-e["size_bytes"], e["path"]))
    candidate_bytes = sum(e["size_bytes"] for e in candidates)
    deleted, errors = [], []
    if confirm:
        for cand in candidates:
            path = cand["path"]
            try:
                if cand["kind"] == "stale_incomplete":
                    if not _is_stale_incomplete_path(
                            path, cache["dir"]):
                        errors.append({
                            "path": path,
                            "error": "kept: no longer a stale "
                                     "incomplete download in the "
                                     "model cache"})
                        continue
                    age = _age_seconds(path, time.time())
                    if age is None or age <= threshold:
                        errors.append({
                            "path": path,
                            "error": "kept: no longer older than "
                                     "the cleanup threshold"})
                        continue
                    size = os.path.getsize(path)
                    os.unlink(path)
                else:
                    if not _is_staging_path(path, known_dirs):
                        errors.append({
                            "path": path,
                            "error": "kept: no longer a staging "
                                     "folder in a known job/output "
                                     "folder"})
                        continue
                    newest = _newest_mtime(path)
                    if newest is None or \
                            time.time() - newest <= threshold:
                        errors.append({
                            "path": path,
                            "error": "kept: staging contents are "
                                     "no longer older than the "
                                     "cleanup threshold"})
                        continue
                    size, _files = _tree_size(path)
                    shutil.rmtree(path)
            except OSError as exc:
                errors.append({"path": path, "error": str(exc)})
                continue
            deleted.append({**cand, "size_bytes": size})
    deleted_bytes = sum(e["size_bytes"] for e in deleted)
    days = threshold / 86400.0
    if confirm:
        summary = (
            f"deleted {len(deleted)} item(s), "
            f"{_fmt_bytes(deleted_bytes)} reclaimed "
            f"(stale incomplete downloads + staging orphans older "
            f"than {days:g} day(s)); "
            f"{kept['active_incomplete']} active partial(s) and all "
            f"models/jobs kept"
            + (f"; {len(errors)} kept/failed -- see errors"
               if errors else "") + ".")
    else:
        summary = (
            f"dry run: {len(candidates)} item(s), "
            f"{_fmt_bytes(candidate_bytes)} would be deleted "
            f"(stale incomplete downloads + staging orphans older "
            f"than {days:g} day(s)); nothing deleted -- pass "
            f"confirm to delete. "
            f"{kept['active_incomplete']} active partial(s) and all "
            f"models/jobs are always kept.")
    return {
        "kind": "amvfx-workspace-cleanup",
        "dry_run": not confirm,
        "confirmed": confirm,
        "older_than_seconds": threshold,
        "older_than_days": days,
        "candidates": candidates,
        "candidate_count": len(candidates),
        "candidate_bytes": candidate_bytes,
        "candidate_human": _fmt_bytes(candidate_bytes),
        "deleted": deleted,
        "deleted_count": len(deleted),
        "deleted_bytes": deleted_bytes,
        "deleted_human": _fmt_bytes(deleted_bytes),
        "errors": errors,
        "kept": kept,
        "summary": summary,
    }


def format_cleanup_markdown(result):
    """The cleanup result (dry-run listing or deletion record)."""
    title = ("# AMVFX workspace cleanup (dry run -- nothing deleted)"
             if result["dry_run"]
             else "# AMVFX workspace cleanup (confirmed)")
    lines = [title, "", result["summary"], ""]
    shown = result["deleted"] if not result["dry_run"] \
        else result["candidates"]
    if shown:
        for e in shown:
            age = (f"{e['age_seconds'] / 3600:.1f}h old"
                   if e.get("age_seconds") is not None
                   else "age unknown")
            lines.append(
                f"- {e['kind']}: {_fmt_bytes(e['size_bytes'])} "
                f"({e['size_bytes']} bytes), {age} -- {e['path']}")
    else:
        lines.append("- nothing eligible at this age threshold")
    for e in result["errors"]:
        lines.append(f"- kept/failed: {e['path']} -- {e['error']}")
    kept = result["kept"]
    lines += ["",
              f"Always kept: {kept['active_incomplete']} active "
              f"partial download(s) "
              f"({_fmt_bytes(kept['active_incomplete_bytes'])}), "
              "finished models, and job folders."]
    if result["dry_run"]:
        lines.append("Re-run with --confirm to delete exactly the "
                     "items listed above.")
    return "\n".join(lines) + "\n"
