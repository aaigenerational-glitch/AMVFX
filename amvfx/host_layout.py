"""
WORK order parity (Phase 4): Fusion/Nuke layouts are the Timeline surface; node names stay AMVFX_<layer> / AMVFX_Merge_NN in layer order.
Fusion / Nuke node layouts for an AMVFX job folder.

Generates importable text layouts (no host needed to create them):

- ``fusion_setting(job_dir)`` -> a Fusion ``.setting`` table with one
  Loader per pass/layer plus a Merge chain (ApplyMode + Blend) and
  MediaOut. Paste it into a Fusion comp (or save as ``.setting``
  and drag in).
- ``nuke_script(job_dir)`` -> a Nuke ``.nk`` script fragment with one
  Read node per pass/layer (``frame_%04d`` pattern for sequences,
  the movie file itself for video jobs) plus a Merge2 chain,
  Viewer and Write, ready to paste into the node graph.

Merge chains (v0.255.0, WIP): when the job folder holds
``amvfx_timeline.json`` the chain follows its layers (blend/
opacity/guide/start/in/duration; guides passthrough); otherwise
source is the base, relit merges Normal over it and every other
pass is a guide passthrough. ``transfer_file`` is the desktop
file-route hand-off for Blender/Resolve/Fusion/Nuke (writes the
timeline JSON + layouts, returns instructions; never claims
sent). WIP: layouts not yet pasted into a real Fusion/Nuke.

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
        # Work-area truth (v0.286.0): first/last are the SOURCE
        # frames on disk (sequence filename numbers, or 0..n-1
        # for a trimmed movie); timeline_first is where frame
        # one of the relit belongs against the source passes --
        # frame_range.start from the record. The two differ for
        # a trimmed relit movie (source 0, timeline 48) and for
        # a starting_frame sequence (source 1049, timeline 48);
        # layouts used to infer placement from filenames alone,
        # so both landed misaligned. Absent/null/invalid
        # frame_range = whole job = timeline_first is first.
        fr = relight.get("frame_range") if relight else None
        start = fr.get("start") if isinstance(fr, dict) else None
        if isinstance(start, int) and not isinstance(start, bool) \
                and start >= 0:
            relit_entry["timeline_first"] = start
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



# ------------------------------------------------------------------
# Merge chains (v0.255.0, WIP): Fusion .setting / Nuke .nk with a
# real Merge chain, not just a row of Loaders/Reads. When the job
# folder holds amvfx_timeline.json the chain follows its layers
# (blend/opacity/guide/start/in/duration, duplicates as separate
# Loaders/Reads); otherwise the pass stack is used -- source as
# base, relit merged Normal over it, every other pass a guide
# passthrough (Loader/Read present and labelled, unwired).
BLEND_MODES = ("normal", "multiply", "screen", "overlay", "add",
               "subtract", "divide", "soft_light", "hard_light",
               "color_dodge", "color_burn", "linear_dodge",
               "darken", "lighten", "difference")
# Fusion Merge ApplyMode tokens; Add/Linear Dodge use Normal +
# Alpha Gain 0 (Fusion's pure-addition route), named below.
FUSION_APPLY_MODE_MAP = {
    "normal": "Normal", "multiply": "Multiply",
    "screen": "Screen", "overlay": "Overlay", "add": "Normal",
    "subtract": "Subtract", "divide": "Divide",
    "soft_light": "SoftLight", "hard_light": "HardLight",
    "color_dodge": "ColorDodge", "color_burn": "ColorBurn",
    "linear_dodge": "Normal", "darken": "Darken",
    "lighten": "Lighten", "difference": "Difference",
}
FUSION_BLEND_FALLBACKS = {
    "add": "no Add Apply Mode in Fusion; Normal with Alpha "
           "Gain 0 (pure addition)",
    "linear_dodge": "no Linear Dodge Apply Mode in Fusion; "
                    "Normal with Alpha Gain 0 (pure addition)",
}
# Nuke Merge2 operation (A = foreground/top, B = background/
# base; AMVFX subtract is base-top = Nuke "from", darken/
# lighten are min/max, add/linear_dodge are plus). Divide is
# A/B in Nuke but base/top in AMVFX -- direction reversed,
# named as an approximation rather than silently swapped.
NUKE_OPERATION_MAP = {
    "normal": "over", "multiply": "multiply",
    "screen": "screen", "overlay": "overlay", "add": "plus",
    "subtract": "from", "divide": "divide",
    "soft_light": "soft-light", "hard_light": "hard-light",
    "color_dodge": "color-dodge", "color_burn": "color-burn",
    "linear_dodge": "plus", "darken": "min", "lighten": "max",
    "difference": "difference",
}
NUKE_BLEND_FALLBACKS = {
    "linear_dodge": "Linear Dodge approximated as plus in Nuke",
    "divide": "Nuke divide is foreground/background; AMVFX "
              "divide is background/foreground (direction "
              "reversed)",
}


def _slug(text, fallback="layer"):
    slug = re.sub(r"[^A-Za-z0-9_]+", "_", str(text or "")).strip("_")
    return slug or fallback


def _hex_rgb(value):
    s = str(value or "").strip().lstrip("#")
    if len(s) == 3:
        s = "".join(c * 2 for c in s)
    if len(s) != 6:
        return (1.0, 1.0, 1.0)
    try:
        return tuple(int(s[i:i + 2], 16) / 255.0
                     for i in (0, 2, 4))
    except ValueError:
        return (1.0, 1.0, 1.0)


def _job_timeline(job_dir):
    data = _read_json(os.path.join(str(job_dir),
                                   "amvfx_timeline.json"))
    if data and data.get("kind") == "amvfx-timeline":
        return data
    return None


def merge_chain_plan(job_dir, plan=None):
    """Rows bottom->top for the Fusion/Nuke merge chain (pure).

    Row: node, name, kind, pattern (Loader/Read file or None),
    first/last (source frames or None), color, blend, opacity
    (0..1), guide, enabled, passthrough, start/in/duration,
    notes. Raises ValueError when the job has no passes and no
    usable timeline layers (same contract as the layouts)."""
    job_dir = str(job_dir)
    plan = plan if plan is not None else layout_plan(job_dir)
    by_name = {p["name"]: p for p in plan["passes"]}
    tl = _job_timeline(job_dir)
    rows, warnings = [], list(plan["warnings"])
    if tl is not None:
        used = set()
        for index, layer in enumerate(tl.get("layers") or []):
            if not isinstance(layer, dict):
                continue
            name = str(layer.get("name") or layer.get("id")
                       or f"layer-{index + 1}")
            kind = str(layer.get("kind") or "")
            blend = str(layer.get("blend") or "normal")
            notes = []
            if blend not in BLEND_MODES:
                notes.append(f"unknown blend {blend!r}; normal")
                blend = "normal"
            for table in (FUSION_BLEND_FALLBACKS,
                          NUKE_BLEND_FALLBACKS):
                if blend in table:
                    notes.append(f"{blend}: {table[blend]}")
            try:
                opacity = max(0.0, min(
                    100.0, float(layer.get("opacity", 100))))
            except (TypeError, ValueError):
                opacity = 100.0
            overlay = layer.get("overlay") \
                if isinstance(layer.get("overlay"), dict) else {}
            media = layer.get("media")
            pattern, first, last, color = None, None, None, None
            if kind == "overlay" and str(
                    overlay.get("source") or "solid") in (
                    "solid", "gradient"):
                color = _hex_rgb(overlay.get("color"))
                if overlay.get("source") == "gradient":
                    notes.append("gradient approximated as "
                                 "solid colour")
            else:
                # Match the layer to a declared pass entry by
                # pass name or media folder/file stem.
                entry = by_name.get(str(layer.get("pass") or ""))
                if entry is None and media:
                    stem = os.path.splitext(
                        os.path.basename(str(media).rstrip("/\\"))
                    )[0]
                    entry = by_name.get(stem) or by_name.get(
                        str(media))
                if entry is not None:
                    pattern = entry["pattern"]
                    first, last = entry["first"], entry["last"]
                elif media:
                    cand = media if os.path.isabs(str(media)) \
                        else os.path.join(job_dir, str(media))
                    root = os.path.realpath(job_dir)
                    real = os.path.realpath(cand)
                    if real != root and not real.startswith(
                            root + os.sep):
                        notes.append(
                            f"media {media!r} escapes the job "
                            "folder; passthrough")
                    elif os.path.isfile(cand):
                        pattern = _fwd(cand)
                    else:
                        notes.append(
                            f"media {media!r} not in the job "
                            "layout; passthrough")
                else:
                    notes.append(
                        f"{kind or 'layer'} layer has no media; "
                        "passthrough placeholder")
            guide = bool(layer.get("guide"))
            enabled = bool(layer.get("enabled", True))
            base_node = "AMVFX_" + _slug(
                layer.get("id") or name)
            node, n = base_node, 2
            while node in used:
                node = f"{base_node}_{n}"
                n += 1
            used.add(node)
            passthrough = guide or not enabled \
                or (pattern is None and color is None)
            rows.append({
                "node": node, "name": name, "kind": kind,
                "pattern": pattern, "first": first,
                "last": last, "color": color, "blend": blend,
                "opacity": opacity / 100.0, "guide": guide,
                "enabled": enabled,
                "passthrough": passthrough,
                "start_frame": int(layer.get("start_frame")
                                   or 0),
                "in_frame": int(layer.get("in_frame") or 0),
                "duration_frames": int(
                    layer.get("duration_frames") or 0),
                "notes": notes})
            warnings.extend(f"{name}: {note}" for note in notes)
        if not rows:
            raise ValueError(
                f"amvfx_timeline.json in {job_dir} has no "
                "layers")
        return {"rows": rows, "warnings": warnings,
                "missing": plan["missing"], "timeline": True}
    if not plan["passes"]:
        _plan_or_raise(job_dir)  # raises with the missing detail
    # Pass stack: guides (every pass but source/relit) first,
    # then source base, relit merged over it. With neither hero
    # present the first pass becomes the base so the viewer
    # shows something real instead of black.
    heroes = [n for n in ("source", "relit") if n in by_name]
    ordered = [p for p in plan["passes"]
               if p["name"] not in heroes]
    ordered += [by_name[n] for n in heroes]
    if not heroes and ordered:
        heroes = [ordered[0]["name"]]
    for entry in ordered:
        guide = entry["name"] not in heroes
        rows.append({
            "node": f"AMVFX_{entry['name']}",
            "name": entry["name"], "kind": entry["kind"],
            "pattern": entry["pattern"],
            "first": entry["first"], "last": entry["last"],
            "color": None, "blend": "normal", "opacity": 1.0,
            "guide": guide, "enabled": True,
            "passthrough": guide,
            # Pass-stack start is where the entry belongs on the
            # timeline: frame_range.start for a work-area relit
            # (movie or sequence), else its first frame. in_frame
            # stays the source frame on disk (Trim / Read range).
            "start_frame": entry.get("timeline_first",
                                     entry["first"]) or 0,
            "in_frame": entry["first"] or 0,
            "duration_frames": entry["frames"] or 0,
            "notes": []})
    return {"rows": rows, "warnings": warnings,
            "missing": plan["missing"], "timeline": False}


def _chain_rows(chain):
    return [r for r in chain["rows"] if not r["passthrough"]]


def fusion_setting(job_dir, chain=None):
    """Fusion .setting text: Loader per layer/pass + Merge chain.

    Guides are passthrough Loaders (labelled in comments,
    unwired); the chain merges bottom->top with ApplyMode +
    Blend, ending in MediaOut (Resolve Fusion output) with the
    chain end as ActiveTool for the viewer. WIP: not yet
    pasted into a real Fusion/Resolve."""
    chain = chain or merge_chain_plan(job_dir)
    tools = []
    for i, row in enumerate(chain["rows"]):
        label = ("GUIDE passthrough: " if row["guide"]
                 else "passthrough: " if row["passthrough"]
                 else "")
        if label:
            tools.append(f"\t\t-- {label}{row['name']}")
        if row["color"] is not None:
            r, g, b = row["color"]
            tools.append(
                f"\t\t{row['node']} = Background {{\n"
                f"\t\t\tInputs = {{\n"
                f"\t\t\t\tTopLeftRed = Input {{ Value = {r:g} }},\n"
                f"\t\t\t\tTopLeftGreen = Input {{ Value = {g:g} }},\n"
                f"\t\t\t\tTopLeftBlue = Input {{ Value = {b:g} }},\n"
                f"\t\t\t\tTopLeftAlpha = Input {{ Value = 1 }},\n"
                f"\t\t\t}},\n"
                f"\t\t\tViewInfo = OperatorInfo {{ Pos = "
                f"{{ {i * 220}, 0 }} }},\n"
                f"\t\t}},")
        elif row["pattern"]:
            extra = ""
            if chain["timeline"] and row["duration_frames"]:
                extra = (
                    f"\t\t\t\tGlobalIn = Input {{ Value = "
                    f"{row['start_frame']} }},\n"
                    f"\t\t\t\tGlobalOut = Input {{ Value = "
                    f"{row['start_frame'] + row['duration_frames'] - 1} }},\n"
                    f"\t\t\t\tTrimIn = Input {{ Value = "
                    f"{row['in_frame']} }},\n"
                    f"\t\t\t\tTrimOut = Input {{ Value = "
                    f"{row['in_frame'] + row['duration_frames'] - 1} }},\n")
            elif (not chain["timeline"]
                    and row["first"] is not None
                    and row["last"] is not None
                    and row["duration_frames"] > 0
                    and (row["start_frame"] > 0
                         or row["start_frame"] != row["first"])):
                # Work-area relit (v0.284.0 sequence, v0.286.0
                # movie + starting_frame): Global In/Out place
                # the clip at its original timeline frames and
                # Trim selects the source frames on disk, so the
                # relit only exists where it belongs and aligns
                # with the source passes. Sequence keeping
                # original numbers: Global == Trim. Trimmed
                # movie: Global 48-59, Trim 0-11. starting_frame
                # sequence: Global 48-59, Trim 1049-1060.
                # Whole-job rows (start == first == 0) emit
                # nothing, as before.
                extra = (
                    f"\t\t\t\tGlobalIn = Input {{ Value = "
                    f"{row['start_frame']} }},\n"
                    f"\t\t\t\tGlobalOut = Input {{ Value = "
                    f"{row['start_frame'] + row['duration_frames'] - 1} }},\n"
                    f"\t\t\t\tTrimIn = Input {{ Value = "
                    f"{row['first']} }},\n"
                    f"\t\t\t\tTrimOut = Input {{ Value = "
                    f"{row['last']} }},\n")
            tools.append(
                f"\t\t{row['node']} = Loader {{\n"
                f"\t\t\tInputs = {{\n"
                f"\t\t\t\tClip = Input {{ Value = "
                f"{_lua_str(row['pattern'])} }},\n"
                f"{extra}"
                f"\t\t\t}},\n"
                f"\t\t\tViewInfo = OperatorInfo {{ Pos = "
                f"{{ {i * 220}, 0 }} }},\n"
                f"\t\t}},")
        else:
            tools.append(
                f"\t\t-- {row['name']}: no media node "
                f"({'; '.join(row['notes']) or 'placeholder'})")
    current = None
    merge_index = 0
    for row in _chain_rows(chain):
        if current is None:
            current = row["node"]
            continue
        merge_index += 1
        merge_node = f"AMVFX_Merge_{merge_index:02d}"
        alpha_gain = ""
        if row["blend"] in FUSION_BLEND_FALLBACKS:
            alpha_gain = ("\t\t\t\tAlphaGain = Input "
                          "{ Value = 0 },\n")
        tools.append(
            f"\t\t{merge_node} = Merge {{\n"
            f"\t\t\tInputs = {{\n"
            f"\t\t\t\tBackground = Input {{ SourceOp = "
            f"{_lua_str(current)}, Source = \"Output\" }},\n"
            f"\t\t\t\tForeground = Input {{ SourceOp = "
            f"{_lua_str(row['node'])}, Source = \"Output\" }},\n"
            f"\t\t\t\tApplyMode = Input {{ Value = FuID "
            f"{{ {_lua_str(FUSION_APPLY_MODE_MAP[row['blend']])} }} }},\n"
            f"{alpha_gain}"
            f"\t\t\t\tBlend = Input {{ Value = "
            f"{row['opacity']:g} }},\n"
            f"\t\t\t}},\n"
            f"\t\t\tViewInfo = OperatorInfo {{ Pos = "
            f"{{ {merge_index * 220}, 220 }} }},\n"
            f"\t\t}},")
        current = merge_node
    if current is not None:
        tools.append(
            f"\t\tAMVFX_MediaOut = MediaOut {{\n"
            f"\t\t\tInputs = {{\n"
            f"\t\t\t\tInput = Input {{ SourceOp = "
            f"{_lua_str(current)}, Source = \"Output\" }},\n"
            f"\t\t\t}},\n"
            f"\t\t\tViewInfo = OperatorInfo {{ Pos = "
            f"{{ {(merge_index + 1) * 220}, 220 }} }},\n"
            f"\t\t}},")
    body = "\n".join(tools)
    active = current or chain["rows"][0]["node"]
    return ("{\n"
            "\tTools = ordered() {\n"
            f"{body}\n"
            "\t},\n"
            f"\tActiveTool = {_lua_str(active)},\n"
            "}\n")


def nuke_script(job_dir, chain=None):
    """Nuke .nk fragment: Read per layer/pass + Merge2 chain.

    Guides are passthrough Reads labelled GUIDE (unwired); the
    chain merges bottom->top (Merge2 input 0 = background/base,
    input 1 = foreground/top, operation + mix from blend/
    opacity), ending in Viewer + Write. WIP: not yet pasted
    into a real Nuke."""
    chain = chain or merge_chain_plan(job_dir)
    blocks = []
    for i, row in enumerate(chain["rows"]):
        label = _PASS_LABEL.get(row["name"],
                                row["name"].capitalize())
        if row["guide"]:
            label = f"GUIDE: {label} (passthrough)"
        elif row["passthrough"]:
            label = f"{label} (passthrough)"
        if row["color"] is not None:
            r, g, b = row["color"]
            blocks.append("\n".join([
                "Constant {",
                f" color {{{r:g} {g:g} {b:g} 1}}",
                f" name {row['node']}",
                f" label {_lua_str(label)}",
                f" xpos {i * 220}",
                " ypos 0",
                "}"]))
        elif row["pattern"]:
            lines = ["Read {",
                     f" file {_lua_str(row['pattern'])}"]
            if row["first"] is not None:
                if chain["timeline"] and row["duration_frames"]:
                    # Timeline layer: Read range is the trimmed
                    # source window (in .. in+duration-1), placed
                    # at start_frame by the expression below --
                    # matching Fusion Global/Trim. This used to
                    # emit the full on-disk range at frame 0, so
                    # a trimmed/offset relit merged over the whole
                    # timeline in Nuke while Fusion was correct.
                    first = row["in_frame"]
                    last = row["in_frame"] + \
                        row["duration_frames"] - 1
                else:
                    first, last = row["first"], row["last"]
                lines.append(f" first {first}")
                lines.append(f" last {last}")
                if row["start_frame"] != first:
                    # Work-area relit whose source frames are
                    # not its timeline frames (trimmed movie
                    # 0-11 at 48-59, starting_frame sequence
                    # 1049-1060 at 48-59): Foundry Read docs --
                    # frame_mode expression changes the relation
                    # between current frame and frame read in
                    # (frame+499 reads image.0500 at frame 1).
                    # first/last stay the source range; the
                    # expression shifts it onto the timeline.
                    delta = first - row["start_frame"]
                    sign = "+" if delta >= 0 else "-"
                    lines.append(" frame_mode expression")
                    lines.append(
                        f' frame "frame{sign}{abs(delta)}"')
            lines += [f" name {row['node']}",
                      f" label {_lua_str(label)}",
                      f" xpos {i * 220}",
                      " ypos 0",
                      "}"]
            blocks.append("\n".join(lines))
        else:
            blocks.append(
                f"# {row['name']}: no media node "
                f"({'; '.join(row['notes']) or 'placeholder'})")
    current = None
    merge_index = 0
    for row in _chain_rows(chain):
        if current is None:
            current = row["node"]
            continue
        merge_index += 1
        merge_node = f"AMVFX_Merge_{merge_index:02d}"
        blocks.append("\n".join([
            "Merge2 {",
            f" inputs {{0 {current} 1 {row['node']}}}",
            f" operation {NUKE_OPERATION_MAP[row['blend']]}",
            f" mix {row['opacity']:g}",
            f" name {merge_node}",
            f" label {_lua_str(row['name'] + ' (' + row['blend'] + ')')}",
            f" xpos {merge_index * 220}",
            " ypos 220",
            "}"]))
        current = merge_node
    if current is not None:
        blocks.append("\n".join([
            "Viewer {",
            f" inputs {{0 {current}}}",
            " name AMVFX_Viewer",
            f" xpos {(merge_index + 1) * 220}",
            " ypos 220",
            "}"]))
        write_path = _fwd(os.path.join(
            str(job_dir), "AMVFX_layout_render.%04d.exr"))
        blocks.append("\n".join([
            "Write {",
            f" inputs {{0 {current}}}",
            f" file {_lua_str(write_path)}",
            " name AMVFX_Write",
            f" xpos {(merge_index + 2) * 220}",
            " ypos 220",
            "}"]))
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


def layouts_report(job_dir, out_dir=None):
    """write_layouts + a JSON-able report for CLI/desktop."""
    chain = merge_chain_plan(job_dir)
    fusion, nuke = write_layouts(job_dir, out_dir)
    return {
        "job_dir": str(job_dir),
        "fusion": fusion, "nuke": nuke,
        "paths": [fusion, nuke],
        "timeline": chain["timeline"],
        "chain": [r["name"] for r in _chain_rows(chain)],
        "guides": [r["name"] for r in chain["rows"]
                   if r["passthrough"]],
        "missing": chain["missing"],
        "warnings": chain["warnings"],
        "wip": True,
    }


TRANSFER_HOSTS = ("blender", "resolve", "fusion", "nuke")


def transfer_file(job_dir, host, timeline=None):
    """File-route transfer for Blender/Resolve/Fusion/Nuke (WIP).

    Writes the timeline JSON into the job folder (the given
    timeline, else the job's existing amvfx_timeline.json, else
    a fresh engine build) plus Fusion/Nuke layouts for those
    hosts, and returns {host, sent: False, wip, timeline_path,
    paths, instructions, warnings}. sent is always False: this
    is a file hand-off with instructions, never a claim the
    host received anything."""
    host = str(host or "").strip().lower()
    if host not in TRANSFER_HOSTS:
        raise ValueError(
            f"unknown transfer host {host!r}; choose from "
            f"{', '.join(TRANSFER_HOSTS)}")
    job_dir = str(job_dir or "")
    if not job_dir or not os.path.isdir(job_dir):
        raise ValueError(f"job folder not found: {job_dir!r}")
    warnings = []
    tl = timeline if isinstance(timeline, dict) else None
    if tl is None:
        tl = _job_timeline(job_dir)
    if tl is None:
        from . import timeline as timeline_mod
        tl = timeline_mod.build_timeline(job_dir)
    else:
        tl = dict(tl)
        tl["job_dir"] = os.path.abspath(job_dir)
    timeline_path = os.path.join(job_dir, "amvfx_timeline.json")
    tmp_path = timeline_path + ".tmp"
    with open(tmp_path, "w") as f:
        json.dump(tl, f, indent=2)
    os.replace(tmp_path, timeline_path)
    paths = [timeline_path]
    if host == "blender":
        instructions = (
            "In Blender, enable the AMVFX Blender Export "
            "add-on, set the job folder (or Timeline JSON path "
            f"to {timeline_path}), then use Timeline Stacks "
            "(WIP): Build VSE Stack or Build Compositor Stack. "
            "A saved Library entry can be built from the same "
            "panel. WIP: not yet verified in a real Blender.")
    elif host == "resolve":
        instructions = (
            "In DaVinci Resolve, run AMVFX_Resolve.py from "
            "Workspace > Scripts with --timeline-json "
            f"{timeline_path} (add --fusion for the Fusion "
            "comp), or --library <id> for a saved timeline. "
            "External scripting needs Resolve Studio with "
            "external scripting set to Local. WIP: not yet "
            "verified in a real Resolve.")
    else:
        report = layouts_report(job_dir)
        paths += report["paths"]
        warnings += report["warnings"]
        if host == "fusion":
            instructions = (
                f"Paste {report['fusion']} into a Fusion comp "
                "(or drag the .setting in): Loaders per layer, "
                "Merge chain in track order, guides "
                "passthrough, MediaOut at the end. WIP: not "
                "yet verified in a real Fusion/Resolve.")
        else:
            instructions = (
                f"Paste {report['nuke']} into the Nuke node "
                "graph: Reads per layer, Merge2 chain in "
                "track order, guides passthrough, Viewer + "
                "Write at the end. WIP: not yet verified in "
                "a real Nuke.")
    return {"host": host, "sent": False, "wip": True,
            "job_dir": job_dir,
            "timeline_path": timeline_path, "paths": paths,
            "instructions": instructions,
            "warnings": warnings}


# ------------------------------------------------------------------
# Export-pieces manifest consumption (Unified Workspace Phase 4)
def read_export_manifest(export_dir):
    """Validated amvfx-export-pieces manifest dict, or ValueError."""
    path = os.path.join(str(export_dir), "manifest.json")
    data = _read_json(path)
    if not isinstance(data, dict) or \
            data.get("kind") != "amvfx-export-pieces":
        raise ValueError(
            f"{path} is not an AMVFX export-pieces manifest; "
            "run Export layers from the Workspace timeline first")
    if not isinstance(data.get("pieces"), list) or \
            not data["pieces"]:
        raise ValueError(f"{path} lists no pieces")
    return data


_CHAIN_KINDS = ("source", "pass", "relight", "overlay", "light",
                "stage")


def _piece_range(manifest):
    """(start, end_inclusive) timeline frames the export covers."""
    rng = manifest.get("frame_range") or {}
    try:
        start = int(rng.get("start") or 0)
    except (TypeError, ValueError):
        start = 0
    try:
        end = int(rng.get("end"))
    except (TypeError, ValueError):
        count = max([int(p.get("frames") or 0)
                     for p in manifest.get("pieces") or []
                     if isinstance(p, dict)] or [1])
        end = start + max(count, 1) - 1
    return start, max(end, start)


def _piece_window(piece, frame_start, frame_end):
    """Layer window [start, end) intersected with the export
    range; full range for pieces without a layer window
    (composite/passes/clean plate/graded/stage)."""
    if piece.get("group") not in ("layers", "overlays", "relit"):
        return frame_start, frame_end + 1
    try:
        start = int(piece.get("start_frame") or 0)
        duration = int(piece.get("duration_frames") or 0)
    except (TypeError, ValueError):
        return frame_start, frame_end + 1
    if duration <= 0:
        return frame_start, frame_end + 1
    return (max(frame_start, start),
            min(frame_end + 1, start + duration))


def _piece_pattern(export_dir, piece, notes):
    """Absolute piece path, or None (named) when the manifest
    path escapes the export folder -- a crafted manifest must
    not point a host import at arbitrary files."""
    root = os.path.realpath(str(export_dir))
    cand = os.path.realpath(os.path.join(
        root, str(piece.get("path") or "")))
    if cand != root and not cand.startswith(root + os.sep):
        notes.append(
            f"piece path {piece.get('path')!r} escapes the "
            "export folder; skipped")
        return None
    return _fwd(cand)


def pieces_to_timeline(export_dir):
    """amvfx-timeline document from an export-pieces folder.

    The one conversion every host builder consumes (AE CEP +
    ScriptUI timeline core, Blender VSE/compositor stacks,
    Resolve timeline/Fusion plans): chain pieces become
    enabled layers bottom->top in manifest order with blend/
    opacity, composite/graded/pass/clean-plate pieces become
    guide layers below them (never double-compositing), and
    timing uses the layer window intersected with the export
    range with in_frame offset into the piece media (piece
    frame 1 = frame_range.start), so hosts place each piece
    exactly where the desktop timeline had it. Raises
    ValueError for a non-pieces folder."""
    export_dir = str(export_dir)
    manifest = read_export_manifest(export_dir)
    pieces = [p for p in manifest["pieces"]
              if isinstance(p, dict) and p.get("path")]
    chain = [p for p in pieces
             if p.get("kind") in _CHAIN_KINDS
             and p.get("group") in ("layers", "overlays",
                                    "relit", "stage")]
    if not chain and pieces:
        base = next((p for p in pieces
                     if p.get("kind") == "composite"), pieces[0])
        chain = [base]
    chain_ids = set(id(p) for p in chain)
    frame_start, frame_end = _piece_range(manifest)
    warnings = list(manifest.get("warnings") or [])
    for skipped in manifest.get("skipped") or []:
        if isinstance(skipped, dict):
            warnings.append(
                f"skipped {skipped.get('piece')}: "
                f"{skipped.get('reason')}")
    audio = manifest.get("audio") or {}
    if audio.get("note"):
        warnings.append(str(audio["note"]))
    layers, used = [], set()
    ordered = [p for p in pieces if id(p) not in chain_ids] + chain
    for piece in ordered:
        pid = str(piece.get("id") or "piece")
        lid, n = pid, 2
        while lid in used:
            lid = f"{pid}-{n}"
            n += 1
        used.add(lid)
        notes = list(piece.get("notes") or [])
        pattern = _piece_pattern(export_dir, piece, notes)
        if pattern is None:
            warnings.extend(f"{pid}: {note}" for note in notes)
            continue
        media = str(piece["path"]).replace("\\", "/")
        if media.endswith("/frame_%04d.png"):
            media = media[: -len("/frame_%04d.png")]
        in_chain = id(piece) in chain_ids
        win_start, win_end = _piece_window(
            piece, frame_start, frame_end)
        if win_end <= win_start:
            win_start, win_end = frame_start, frame_end + 1
            in_chain = False
            notes.append(
                "layer window lies outside the export range; "
                "guide layer")
        blend = str(piece.get("blend") or "normal")
        if blend not in BLEND_MODES:
            notes.append(f"unknown blend {blend!r}; normal")
            blend = "normal"
        try:
            opacity = max(0.0, min(
                100.0, float(piece.get("opacity", 100))))
        except (TypeError, ValueError):
            opacity = 100.0
        # Piece media is rendered pixels: every chain piece is
        # a plain media ("source") layer in the host. Keeping
        # overlay/light/relight kinds would make host builders
        # substitute a solid/null for the exported pixels.
        kind = "source" if in_chain else "pass"
        warnings.extend(f"{pid}: {note}" for note in notes)
        layers.append({
            "id": lid,
            "name": str(piece.get("name") or pid),
            "kind": kind, "media": media, "pass": None,
            "start_frame": win_start,
            "in_frame": win_start - frame_start,
            "duration_frames": win_end - win_start,
            "enabled": in_chain, "guide": not in_chain,
            "blend": blend, "opacity": opacity,
            "effects": [], "relight_settings": None,
            "keyframes": [], "transition_in": None})
    if not layers:
        raise ValueError(
            f"no usable pieces in {export_dir} (every piece "
            "path escaped the export folder)")
    first = pieces[0] if pieces else {}
    return {
        "kind": "amvfx-timeline", "schema": 1,
        "name": str(manifest.get("timeline")
                    or os.path.basename(
                        os.path.abspath(export_dir))
                    or "export pieces"),
        "job_dir": os.path.abspath(export_dir),
        "fps": float(manifest.get("fps") or 24.0),
        "frames": frame_end + 1,
        "width": int(manifest.get("width")
                     or first.get("width") or 0),
        "height": int(manifest.get("height")
                      or first.get("height") or 0),
        "scene_cuts": [], "markers": [], "layers": layers,
        "lights": [],
        "ambient": {"color": "#8899bb", "intensity": 0.0},
        "relight_settings": None,
        "warnings": warnings, "missing": []}


def manifest_chain_plan(export_dir):
    """Merge-chain rows from an export-pieces manifest.

    Layer/overlay/relight/stage pieces form the chain in manifest
    order (blend/opacity/timing preserved); composite/graded/
    pass/clean-plate pieces are guide passthroughs. With no layer
    pieces the composite (else first piece) is the base."""
    export_dir = str(export_dir)
    manifest = read_export_manifest(export_dir)
    pieces = [p for p in manifest["pieces"]
              if isinstance(p, dict) and p.get("path")]
    chain_pieces = [p for p in pieces
                    if p.get("kind") in _CHAIN_KINDS
                    and p.get("group") in ("layers", "overlays",
                                           "relit", "stage")]
    base_id = None
    if not chain_pieces:
        base = next((p for p in pieces
                     if p.get("kind") == "composite"),
                    pieces[0] if pieces else None)
        base_id = base.get("id") if base else None
    frame_start, frame_end = _piece_range(manifest)
    rows, used = [], set()
    for piece in pieces:
        pid = str(piece.get("id") or "piece")
        node, n = "AMVFX_" + _slug(pid), 2
        while node in used:
            node = f"AMVFX_{_slug(pid)}_{n}"
            n += 1
        used.add(node)
        blend = str(piece.get("blend") or "normal")
        if blend not in BLEND_MODES:
            blend = "normal"
        try:
            opacity = max(0.0, min(
                100.0, float(piece.get("opacity", 100))))
        except (TypeError, ValueError):
            opacity = 100.0
        frames = int(piece.get("frames") or 0)
        in_chain = piece in chain_pieces or pid == base_id
        notes = list(piece.get("notes") or [])
        # Piece media frame 1 is timeline frame_range.start
        # (export_pieces renders the whole export range, solo
        # layers transparent outside their window). The chain
        # row trims to the layer window intersected with the
        # export range: start_frame is that window's first
        # timeline frame and in_frame the 1-based media frame
        # showing there -- copying the piece's original
        # start/in would double-trim in the host.
        win_start, win_end = _piece_window(
            piece, frame_start, frame_end)
        if win_end <= win_start:
            win_start, win_end = frame_start, frame_end + 1
            in_chain = False
            notes.append(
                "layer window lies outside the export range; "
                "guide passthrough")
        pattern = _piece_pattern(export_dir, piece, notes)
        if pattern is None:
            in_chain = False
        rows.append({
            "node": node, "name": str(piece.get("name") or pid),
            "kind": str(piece.get("kind") or ""),
            "pattern": pattern,
            "first": 1 if "%04d" in str(piece["path"]) else None,
            "last": frames if "%04d" in str(piece["path"])
            else None,
            "color": None, "blend": blend,
            "opacity": opacity / 100.0,
            "guide": not in_chain, "enabled": True,
            "passthrough": not in_chain,
            "start_frame": win_start,
            "in_frame": win_start - frame_start + 1,
            "duration_frames": win_end - win_start,
            "notes": notes})
    return {"rows": rows,
            "warnings": list(manifest.get("warnings") or []),
            "missing": [], "timeline": True,
            "manifest": manifest}


def fusion_setting_from_manifest(export_dir):
    """Fusion .setting built from an export-pieces manifest."""
    return fusion_setting(
        export_dir, chain=manifest_chain_plan(export_dir))


def nuke_script_from_manifest(export_dir):
    """Nuke .nk fragment built from an export-pieces manifest."""
    return nuke_script(
        export_dir, chain=manifest_chain_plan(export_dir))


def write_manifest_layouts(export_dir):
    """Write Fusion/Nuke layouts beside the export manifest."""
    fusion = os.path.join(str(export_dir), "AMVFX_Fusion.setting")
    nuke = os.path.join(str(export_dir), "AMVFX_Nuke.nk")
    with open(fusion, "w") as f:
        f.write(fusion_setting_from_manifest(export_dir))
    with open(nuke, "w") as f:
        f.write(nuke_script_from_manifest(export_dir))
    chain = manifest_chain_plan(export_dir)
    return {"export_dir": str(export_dir), "fusion": fusion,
            "nuke": nuke, "paths": [fusion, nuke],
            "chain": [r["name"] for r in _chain_rows(chain)],
            "guides": [r["name"] for r in chain["rows"]
                       if r["passthrough"]],
            "warnings": chain["warnings"], "wip": True}
