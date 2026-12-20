"""Fusion / Nuke node layouts for an AMVFX job folder.

Generates importable text layouts (no host needed to create them):

- ``fusion_setting(job_dir)`` -> a Fusion ``.setting`` table with one
  Loader per pass present, laid out in a row. Paste it into a Fusion
  comp (or save as ``.setting`` and drag in).
- ``nuke_script(job_dir)`` -> a Nuke ``.nk`` script fragment with one
  Read node per pass (``frame_%04d`` pattern for sequences, the movie
  file itself for video jobs), labelled, ready to paste into the
  node graph.

Job-format parity with Generate/Relight (v0.150.0): the layout is
manifest-driven, so every exclusive output mode is read -- PNG/JPEG/
TIFF image sequences, per-pass MP4/MOV/MKV/WebM movies, multi-layer
EXR primary/companion, and the relit sequence/movie described by
``relight_settings.json``. Declared formats win: stale frames or
movies from an earlier export in another format never substitute
for (or split) the published output, and declared-but-absent passes
are named as missing instead of silently dropped. A corrupt or
absent manifest falls back to what is actually on disk.

Paths are written with forward slashes (both hosts accept them on
Windows too) and quotes/backslashes escaped, so job folders with
spaces survive. Only passes actually present on disk are included.
"""
import json
import os
import re

from . import output_module

PASSES = ["source", "relit", "alpha", "depth", "normal", "basecolor",
          "roughness", "specular", "metallic", "ao"]
_PASS_LABEL = {name: name.capitalize() for name in PASSES}
# Pinned to the Output Module by tests: a new sequence format or
# video container there must be taught to these layouts too.
SEQUENCE_EXTS = tuple(spec["ext"]
                      for spec in output_module.IMAGE_SPECS.values())
VIDEO_EXTS = tuple("." + c for c in output_module.CONTAINER_CODECS)
_FRAME_RE = re.compile(r"^frame_(\d+)(\.[^.]+)$", re.IGNORECASE)


def _read_json(path):
    try:
        with open(path) as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _fwd(path):
    return path.replace(os.sep, "/")


def _sequence_entry(job_dir, name, ext, warnings):
    """Entry for <job>/<name>/frame_*<ext>, or None if no frames."""
    folder = os.path.join(job_dir, name)
    try:
        names = os.listdir(folder)
    except OSError:
        return None
    indices, empty = [], []
    for fn in names:
        m = _FRAME_RE.match(fn)
        if not m or m.group(2).lower() != ext:
            continue
        idx = int(m.group(1))
        try:
            size = os.path.getsize(os.path.join(folder, fn))
        except OSError:
            continue
        (indices if size else empty).append(idx)
    if empty:
        warnings.append(
            f"{name}: empty frame file(s) at index "
            f"{', '.join(str(i) for i in sorted(empty))} -- the host "
            "will fail on them; re-export or delete them")
    if not indices:
        return None
    indices.sort()
    gaps = [i for i in range(indices[0], indices[-1] + 1)
            if i not in set(indices)]
    if gaps:
        shown = ", ".join(str(i) for i in gaps[:8])
        warnings.append(
            f"{name}: sequence gap at frame index {shown}"
            f"{'…' if len(gaps) > 8 else ''} -- hosts will hold/error "
            "there; re-export for a complete sequence")
    return {"name": name, "kind": "sequence",
            "pattern": _fwd(os.path.join(folder, "frame_%04d" + ext)),
            "frames": len(indices), "first": indices[0],
            "last": indices[-1]}


def _video_entry(job_dir, name, filename, frames):
    path = os.path.join(job_dir, filename)
    try:
        if not os.path.isfile(path) or not os.path.getsize(path):
            return None
    except OSError:
        return None
    known = isinstance(frames, int) and not isinstance(frames, bool) \
        and frames > 0
    return {"name": name, "kind": "video", "pattern": _fwd(path),
            "frames": frames if known else None,
            "first": 0 if known else None,
            "last": frames - 1 if known else None}


def _declared_ext(image_format):
    spec = output_module.IMAGE_SPECS.get(str(image_format).lower())
    return spec["ext"] if spec else None


def layout_plan(job_dir):
    """{'passes': [entry...], 'missing': [name...], 'warnings': [...]}.

    Entry: name/kind ('sequence'|'video'|'exr')/pattern/frames/
    first/last. ``frames``/``first``/``last`` are None for a movie
    whose frame count no manifest declares -- never invented.
    """
    job_dir = str(job_dir)
    warnings, entries, missing = [], {}, []
    manifest = _read_json(os.path.join(job_dir, "manifest.json"))
    exports = (manifest or {}).get("exports") or {}
    if not isinstance(exports, dict):
        exports = {}
    declared = [p for p in (manifest or {}).get("passes") or []
                if p in PASSES and p != "relit"]
    mode = str(exports.get("output_mode") or "").lower()
    frames = (manifest or {}).get("frames")

    if manifest and mode == "sequence":
        ext = _declared_ext(exports.get("image_format")) or ".png"
        for name in declared or [p for p in PASSES if p != "relit"]:
            entry = _sequence_entry(job_dir, name, ext, warnings)
            if entry:
                entries[name] = entry
            elif name in declared:
                missing.append(name)
    elif manifest and mode == "video":
        files = exports.get("video_files") or []
        by_pass = {}
        for fn in files:
            # Declared names only: a crafted manifest must not point
            # a Loader/Read outside the job folder.
            if not isinstance(fn, str) or os.path.basename(fn) != fn:
                continue
            stem, ext = os.path.splitext(fn)
            if stem in PASSES and ext.lower() in VIDEO_EXTS:
                by_pass[stem] = fn
        for name in declared or sorted(by_pass):
            fn = by_pass.get(name)
            entry = _video_entry(job_dir, name, fn, frames) if fn \
                else None
            if entry:
                entries[name] = entry
            elif name in declared:
                missing.append(name)
    elif manifest and mode == "exr":
        pass  # passes live as layers in exr/; handled below
    else:
        # No usable manifest: read what is on disk, any format.
        for name in PASSES:
            if name == "relit":
                continue
            for ext in SEQUENCE_EXTS:
                entry = _sequence_entry(job_dir, name, ext, warnings)
                if entry:
                    entries[name] = entry
                    break
            if name not in entries:
                for ext in VIDEO_EXTS:
                    entry = _video_entry(job_dir, name, name + ext,
                                         frames)
                    if entry:
                        entries[name] = entry
                        break

    # Multi-layer EXR: primary mode, explicit companion, or (with no
    # manifest) simply present on disk.
    if mode == "exr" or exports.get("exr_companion") \
            or exports.get("multilayer_exr") or not manifest:
        entry = _sequence_entry(job_dir, "exr", ".exr", warnings)
        if entry:
            entry["kind"] = "exr"
            entries["exr"] = entry
        elif mode == "exr":
            missing.extend(declared or ["exr"])

    # Relit output follows relight_settings.json when it exists;
    # otherwise whatever relit sequence/movie is on disk.
    relight = _read_json(os.path.join(job_dir,
                                      "relight_settings.json"))
    relit_entry = None
    rmode = ""
    if relight:
        rmode = str(relight.get("output_mode") or "").lower()
        if rmode == "sequence":
            ext = _declared_ext(relight.get("image_format")) or ".png"
            relit_entry = _sequence_entry(job_dir, "relit", ext,
                                          warnings)
        elif rmode == "video":
            container = str(relight.get("video_container")
                            or "").lower()
            if "." + container in VIDEO_EXTS:
                relit_entry = _video_entry(
                    job_dir, "relit", f"relit.{container}",
                    relight.get("frames"))
        if relit_entry is None and rmode in ("sequence", "video"):
            missing.append("relit")
    # Partial/invalid record (no valid output_mode) is legacy,
    # not a declaration: it used to suppress this scan and the
    # relit vanished with no missing/warning entry.
    if relit_entry is None and rmode not in ("sequence", "video"):
        for ext in SEQUENCE_EXTS:
            relit_entry = _sequence_entry(job_dir, "relit", ext,
                                          warnings)
            if relit_entry:
                break
        if relit_entry is None:
            for ext in VIDEO_EXTS:
                relit_entry = _video_entry(job_dir, "relit",
                                           "relit" + ext, None)
                if relit_entry:
                    break
    if relit_entry:
        entries["relit"] = relit_entry

    ordered = [entries[name] for name in PASSES if name in entries]
    if "exr" in entries:
        ordered.append(entries["exr"])
    return {"passes": ordered, "missing": missing,
            "warnings": warnings}


def job_passes(job_dir):
    """[(pass_name, pattern, frame_count)] for passes on disk.

    frame_count is None for a movie with no declared frame count.
    """
    return [(p["name"], p["pattern"], p["frames"])
            for p in layout_plan(job_dir)["passes"]]


def _lua_str(text):
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _plan_or_raise(job_dir):
    plan = layout_plan(job_dir)
    if not plan["passes"]:
        detail = ""
        if plan["missing"]:
            detail = (" (declared in the manifest but missing on "
                      f"disk: {', '.join(plan['missing'])})")
        raise ValueError(
            f"no AMVFX pass sequences or movies in {job_dir}{detail}")
    return plan


def fusion_setting(job_dir):
    """Fusion .setting text: one Loader per pass, in a row."""
    plan = _plan_or_raise(job_dir)
    tools = []
    for i, entry in enumerate(plan["passes"]):
        tools.append(
            f"\t\tAMVFX_{entry['name']} = Loader {{\n"
            f"\t\t\tInputs = {{\n"
            f"\t\t\t\tClip = Input {{ Value = "
            f"{_lua_str(entry['pattern'])} }},\n"
            f"\t\t\t}},\n"
            f"\t\t\tViewInfo = OperatorInfo {{ Pos = {{ {i * 220}, 0 }} }},\n"
            f"\t\t}},")
    body = "\n".join(tools)
    return ("{\n"
            "\tTools = ordered() {\n"
            f"{body}\n"
            "\t},\n"
            f"\tActiveTool = \"AMVFX_{plan['passes'][0]['name']}\",\n"
            "}\n")


def nuke_script(job_dir):
    """Nuke .nk fragment: one labelled Read node per pass."""
    plan = _plan_or_raise(job_dir)
    blocks = []
    for i, entry in enumerate(plan["passes"]):
        lines = ["Read {",
                 f" file {_lua_str(entry['pattern'])}"]
        if entry["first"] is not None:
            lines.append(f" first {entry['first']}")
            lines.append(f" last {entry['last']}")
        label = _PASS_LABEL.get(entry["name"], entry["name"].upper())
        if entry["frames"]:
            label += f" ({entry['frames']}f)"
        lines += [f" name AMVFX_{entry['name']}",
                  f" label {_lua_str(label)}",
                  f" xpos {i * 220}",
                  " ypos 0",
                  "}"]
        blocks.append("\n".join(lines))
    return "\n".join(blocks) + "\n"


def write_layouts(job_dir, out_dir=None):
    """Write AMVFX_Fusion.setting + AMVFX_Nuke.nk; return their paths."""
    out_dir = out_dir or job_dir
    os.makedirs(out_dir, exist_ok=True)
    fusion = os.path.join(out_dir, "AMVFX_Fusion.setting")
    nuke = os.path.join(out_dir, "AMVFX_Nuke.nk")
    with open(fusion, "w") as f:
        f.write(fusion_setting(job_dir))
    with open(nuke, "w") as f:
        f.write(nuke_script(job_dir))
    return fusion, nuke
