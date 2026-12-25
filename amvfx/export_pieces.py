"""Export ALL pieces (Unified Workspace Phase 4, v0.305.0; host import Phase 5, v0.306.0).

John's flow ends at the timeline: export every layer/overlay/pass
as its own piece plus a manifest the hosts build from, instead of
only the flattened composite. ``export_pieces`` renders, per
selected group:

- ``composite``   the timeline composite (existing render path)
- ``layers``      each enabled non-guide layer solo, RGBA where an
                  alpha exists (job alpha for source/relight,
                  overlay alpha, pass luminance for alpha)
- ``overlays``    overlay + light layers solo (subset of layers;
                  selecting both never renders a layer twice)
- ``passes``      alpha/depth/normal/basecolor/roughness/
                  metallic/specular/ao as stored in the job
- ``clean_plate`` Poisson clean plate + background depth
                  (generated into the export when absent)
- ``relit``       relight layer(s) solo, else the job's relit/
                  sequence when one is on disk
- ``graded``      composite carrying effect/adjustment layers;
                  named-skipped when the timeline has no grade
- ``stage``       character plate (source x alpha, straight
                  alpha) + cast-shadow piece (black RGBA, alpha =
                  stage shadow from the rig key light direction)

Output is exclusive per piece group: ``sequence`` writes
``<piece>/frame_%04d.png`` (RGBA PNG), ``video`` encodes one
movie per piece (``<piece>.<container>``) from a temp sequence
that is removed after a successful encode -- never both.
``manifest.json`` in the export root lists every piece with
path/kind/layer/blend/opacity/timing/trim/fps/dimensions/alpha
so host sends preserve order, blends and timing: Fusion/Nuke
layouts are written beside it (host_layout.manifest_chain_plan),
AE (CEP Export tab + ScriptUI Export panel) and Resolve
(--export-pieces) convert it via host_layout.pieces_to_timeline
into the amvfx-timeline their builders read, and Blender's
Export section imports the folder directly as a VSE/compositor
stack from the same conversion embedded in the add-on
(parity-tested; CLI timeline import-pieces remains the
convert-to-JSON route; WIP - experimental, may not work yet,
unverified in real Blender).

Honest limits are named in ``skipped``/``warnings``: effect and
adjustment layers cannot render solo (they grade what is below;
the graded piece carries them), a piece with no media is named,
video pieces carry no alpha unless the codec does (named).
"""
import copy
import json
import os
import re
import shutil
import tempfile

import numpy as np

from . import io_utils, relight, timeline as timeline_mod

PIECE_GROUPS = ("composite", "layers", "overlays", "passes",
                "clean_plate", "relit", "graded", "stage")
PASS_PIECES = tuple(p for p in relight.PASS_NAMES if p != "source")
MANIFEST_KIND = "amvfx-export-pieces"
MANIFEST_SCHEMA = 1
_SAFE = re.compile(r"[^A-Za-z0-9_.-]+")


def _slug(text, fallback="piece"):
    slug = _SAFE.sub("-", str(text or "").strip()).strip("-.")
    return slug or fallback


def _rgba(rgb, alpha=None):
    arr = np.asarray(rgb, dtype=np.float32)
    if arr.ndim == 2:
        arr = np.repeat(arr[..., None], 3, axis=2)
    if arr.shape[2] >= 4:
        return np.clip(arr[..., :4], 0, 1).astype(np.float32)
    h, w = arr.shape[:2]
    if alpha is None:
        a = np.ones((h, w, 1), np.float32)
    else:
        a = np.asarray(alpha, dtype=np.float32)
        if a.ndim == 3:
            a = a[..., :1]
        if a.shape[:2] != (h, w):
            a = np.ones((h, w, 1), np.float32)
        else:
            a = a.reshape(h, w, 1)
    return np.clip(np.concatenate([arr[..., :3], a], axis=2),
                   0, 1).astype(np.float32)


def _alpha_at(job_dir, source_frame):
    if not job_dir or not relight.pass_frame_count(job_dir, "alpha"):
        return None
    frame = relight.read_pass_frame(job_dir, "alpha", source_frame)
    if frame is None:
        return None
    return np.asarray(frame, dtype=np.float32).mean(axis=2) \
        if np.asarray(frame).ndim == 3 else frame


def _solo_layer_frame(tl, layer, frame, job_dir, notes):
    """RGBA for one layer alone at a timeline frame, or None."""
    kind = layer.get("kind")
    if not timeline_mod.layer_active_at(layer, frame):
        return None
    source_frame = timeline_mod.layer_source_frame(layer, frame)
    if kind == "overlay":
        shape = (int(tl.get("height") or 0),
                 int(tl.get("width") or 0))
        if not shape[0] or not shape[1]:
            return None
        return timeline_mod.render_overlay(
            layer.get("overlay") or {}, shape, notes, job_dir)
    if kind == "light":
        shape = (int(tl.get("height") or 0),
                 int(tl.get("width") or 0))
        if not shape[0] or not shape[1]:
            return None
        light = layer.get("light") or {}
        return timeline_mod.render_overlay({
            "id": layer.get("id"), "source": "gradient",
            "gradient": "radial",
            "color": light.get("color", "#ffffff"),
            "color2": "#000000", "x": light.get("x", 0.5),
            "y": light.get("y", 0.5),
            "scale": light.get("scale", 1.0)}, shape, notes)
    solo = copy.deepcopy(tl)
    one = copy.deepcopy(layer)
    one["enabled"] = True
    one["guide"] = False
    # Solo piece carries full-strength pixels; blend/opacity/
    # transition live in the manifest for the host to apply --
    # baking opacity here would double-apply it in the host.
    one["opacity"] = 100
    one["keyframes"] = [k for k in one.get("keyframes") or []
                        if k.get("property") != "opacity"]
    one["transition_in"] = None
    solo["layers"] = [one]
    rgb = timeline_mod.render_timeline_frame(
        solo, frame, job_dir=job_dir, notes=notes)
    if kind in ("source", "relight"):
        return _rgba(rgb, _alpha_at(job_dir, source_frame))
    if kind == "pass" and layer.get("pass") == "alpha":
        return _rgba(rgb, np.asarray(rgb).mean(axis=2))
    return _rgba(rgb)


def _piece(pid, name, kind, group, render, layer=None,
           blend="normal", opacity=100, start=0, in_frame=0,
           duration=0, alpha=False, notes=None):
    return {"id": pid, "name": name, "kind": kind, "group": group,
            "render": render, "layer": layer, "blend": blend,
            "opacity": opacity, "start_frame": int(start),
            "in_frame": int(in_frame),
            "duration_frames": int(duration), "alpha": bool(alpha),
            "notes": list(notes or [])}


def _collect(tl, job_dir, groups, out_dir, warnings, skipped):
    pieces, seen = [], set()

    def add(piece):
        if piece["id"] in seen:
            return
        seen.add(piece["id"])
        pieces.append(piece)

    total = int(tl["frames"])
    layers = [l for l in tl.get("layers") or []
              if isinstance(l, dict)]
    if "composite" in groups:
        add(_piece(
            "composite", "Composite", "composite", "composite",
            lambda f, n: _rgba(timeline_mod.render_timeline_frame(
                tl, f, job_dir=job_dir, notes=n)),
            duration=total))
    want_layers = "layers" in groups
    want_overlays = "overlays" in groups
    want_relit = "relit" in groups
    for layer in layers:
        kind = layer.get("kind")
        lid = str(layer.get("id") or "layer")
        if kind in ("effect", "adjustment"):
            if want_layers:
                skipped.append({
                    "piece": f"layer-{lid}", "group": "layers",
                    "reason": f"{kind} layer {layer.get('name')!r} "
                              "cannot render solo — it grades the "
                              "stack below it; the graded piece "
                              "carries it"})
            continue
        selected = (want_layers and layer.get("enabled", True)
                    and not layer.get("guide", False)) or \
            (want_overlays and kind in ("overlay", "light")) or \
            (want_relit and kind == "relight")
        if not selected:
            continue
        group = "overlays" if kind in ("overlay", "light") else \
            "relit" if kind == "relight" and not want_layers \
            else "layers"
        add(_piece(
            f"layer-{_slug(lid)}",
            str(layer.get("name") or lid), kind, group,
            lambda f, n, layer=layer: _solo_layer_frame(
                tl, layer, f, job_dir, n),
            layer=lid, blend=str(layer.get("blend") or "normal"),
            opacity=layer.get("opacity", 100),
            start=layer.get("start_frame", 0),
            in_frame=layer.get("in_frame", 0),
            duration=layer.get("duration_frames", total),
            alpha=kind in ("source", "relight", "overlay",
                           "light")
            or layer.get("pass") == "alpha"))
    if want_relit and not any(p["kind"] == "relight"
                              for p in pieces):
        count = relight.pass_frame_count(job_dir, "relit") \
            if job_dir else 0
        if count:
            add(_piece(
                "relit", "Relit", "relit", "relit",
                lambda f, n: _rgba(
                    relight.read_pass_frame(job_dir, "relit", f),
                    _alpha_at(job_dir, f))
                if relight.read_pass_frame(job_dir, "relit", f)
                is not None else None,
                duration=total, alpha=True))
        else:
            skipped.append({
                "piece": "relit", "group": "relit",
                "reason": "no relight layer in the timeline and "
                          "no relit sequence/movie in the job; "
                          "render relight first"})
    if "passes" in groups:
        for name in PASS_PIECES:
            count = relight.pass_frame_count(job_dir, name) \
                if job_dir else 0
            if not count:
                skipped.append({
                    "piece": f"pass-{name}", "group": "passes",
                    "reason": f"pass {name!r} not in the job; "
                              "generate it first"})
                continue
            add(_piece(
                f"pass-{name}", name.capitalize(), "pass",
                "passes",
                lambda f, n, name=name: _rgba(
                    relight.read_pass_frame(job_dir, name, f),
                    np.asarray(relight.read_pass_frame(
                        job_dir, name, f)).mean(axis=2)
                    if name == "alpha" else None)
                if relight.read_pass_frame(job_dir, name, f)
                is not None else None,
                layer=f"pass-{name}", duration=total,
                alpha=name == "alpha",
                notes=["depth exported as stored in the job"]
                if name == "depth" else []))
    if "clean_plate" in groups:
        _collect_clean_plate(tl, job_dir, out_dir, add, warnings,
                             skipped, total)
    if "graded" in groups:
        grade_layers = [l for l in layers
                        if l.get("kind") in ("effect", "adjustment")
                        and l.get("enabled", True)]
        if grade_layers:
            add(_piece(
                "graded", "Graded composite", "graded", "graded",
                lambda f, n: _rgba(
                    timeline_mod.render_timeline_frame(
                        tl, f, job_dir=job_dir, notes=n)),
                duration=total,
                notes=["composite carrying effect/adjustment "
                       "layers: " + ", ".join(
                           str(l.get("name") or l.get("id"))
                           for l in grade_layers)]))
        else:
            skipped.append({
                "piece": "graded", "group": "graded",
                "reason": "timeline has no effect/adjustment "
                          "grade layers; grade in Color mode "
                          "first (the composite piece is the "
                          "ungraded render)"})
    if "stage" in groups:
        _collect_stage(tl, job_dir, add, skipped, total)
    return pieces


def _collect_clean_plate(tl, job_dir, out_dir, add, warnings,
                         skipped, total):
    existing = os.path.join(job_dir or "", "clean_plate_export")
    src = existing if os.path.isdir(
        os.path.join(existing, "clean_plate")) else None
    if src is None:
        if not job_dir or not relight.pass_frame_count(
                job_dir, "alpha"):
            skipped.append({
                "piece": "clean-plate", "group": "clean_plate",
                "reason": "no clean plate in the job and no "
                          "alpha pass to solve one from; "
                          "generate alpha first"})
            return
        from . import clean_plate
        src = os.path.join(out_dir, "_clean_plate_src")
        try:
            clean_plate.export_clean_plate(job_dir, out_dir=src)
        except Exception as exc:
            skipped.append({
                "piece": "clean-plate", "group": "clean_plate",
                "reason": f"clean plate solve failed: {exc}"})
            return
        warnings.append(
            "clean plate solved into the export (hero-frame "
            "Poisson fill; filled background, not recovered "
            "detail)")
    for folder, pid, name in (
            ("clean_plate", "clean-plate", "Clean plate"),
            ("bg_depth", "bg-depth", "Background depth"),
            ("clean_plate_lit", "clean-plate-lit",
             "Clean plate (bg-lit)")):
        seq = os.path.join(src, folder)
        files = sorted(f for f in os.listdir(seq)
                       if f.lower().endswith(".png")) \
            if os.path.isdir(seq) else []
        if not files:
            if folder != "clean_plate_lit":
                skipped.append({
                    "piece": pid, "group": "clean_plate",
                    "reason": f"{folder} not in the clean-plate "
                              "export (depth pass missing?)"})
            continue

        def render(f, n, seq=seq, files=files):
            import cv2
            path = os.path.join(
                seq, files[max(0, min(f, len(files) - 1))])
            img = cv2.imread(path, cv2.IMREAD_UNCHANGED)
            if img is None:
                return None
            from . import io_utils as _io
            rgb, _a, _d = _io.normalise_decoded(img)
            return _rgba(rgb)

        add(_piece(pid, name, "clean_plate", "clean_plate",
                   render, duration=total))


def _collect_stage(tl, job_dir, add, skipped, total):
    if not job_dir or not relight.pass_frame_count(job_dir, "alpha") \
            or not relight.pass_frame_count(job_dir, "source"):
        skipped.append({
            "piece": "stage-character", "group": "stage",
            "reason": "stage pieces need source + alpha passes "
                      "in the job; generate them first"})
        return
    settings = tl.get("relight_settings") or {}
    lights = settings.get("lights") or tl.get("lights") or []
    key = next((l for l in lights
                if isinstance(l, dict)
                and l.get("kind") in (None, "point", "spot")), None)
    azimuth = float((key or {}).get("azimuth", 315.0))
    elevation = float((key or {}).get("elevation", 45.0))

    def character(f, n):
        src = relight.read_pass_frame(job_dir, "source", f)
        if src is None:
            return None
        return _rgba(src, _alpha_at(job_dir, f))

    def shadow(f, n):
        from . import character_stage
        alpha = _alpha_at(job_dir, f)
        src = relight.read_pass_frame(job_dir, "source", f)
        if alpha is None or src is None:
            return None
        depth = relight.read_pass_frame(job_dir, "depth", f) \
            if relight.pass_frame_count(job_dir, "depth") else None
        if depth is not None:
            depth = relight.internal_depth_frame(job_dir, depth)
            depth = np.asarray(depth, np.float32)
            if depth.ndim == 3:
                depth = depth.mean(axis=2)
        pos = character_stage.rig_key_light_position(
            azimuth, elevation)
        cast = character_stage.cast_shadow(
            alpha, light_position=pos, depth=depth)
        black = np.zeros(alpha.shape + (3,), np.float32)
        return _rgba(black, cast)

    add(_piece("stage-character", "Stage character", "stage",
               "stage", character, duration=total, alpha=True,
               notes=["straight alpha; decontaminate in host "
                      "if edges spill"]))
    add(_piece("stage-shadow", "Stage shadow", "stage", "stage",
               shadow, duration=total, alpha=True,
               notes=[f"cast shadow from rig key azimuth "
                      f"{azimuth:g} elevation {elevation:g}; "
                      "multiply over the plate in the host"]))


def _export_pieces_into(tl, out_dir, job_dir=None, groups=None,
                  output_mode="sequence", video_container="mp4",
                  video_codec="h264", start_frame=0,
                  end_frame=None, progress=None,
                  cancel_event=None, exclude_pieces=None):
    """Render the selected piece groups + manifest.json.

    Returns the manifest dict (also written to
    ``out_dir/manifest.json``)."""
    timeline_mod._require_valid(tl)
    groups = tuple(groups) if groups else PIECE_GROUPS
    unknown = [g for g in groups if g not in PIECE_GROUPS]
    if unknown:
        raise ValueError(
            f"unknown piece group(s) {unknown}; choose from "
            f"{', '.join(PIECE_GROUPS)}")
    if output_mode not in ("sequence", "video"):
        raise ValueError(
            f"output_mode {output_mode!r} must be 'sequence' or "
            "'video' (exclusive per piece group)")
    if output_mode == "video":
        from . import output_module
        video_container, video_codec = \
            output_module.validate_video_combo(
                video_container, video_codec)
    total = int(tl["frames"])
    start = int(start_frame)
    end = total if end_frame is None else int(end_frame)
    if not 0 <= start < end <= total:
        raise ValueError(
            f"frame range {start}..{end} is outside the "
            f"{total}-frame timeline")
    job_dir = job_dir or tl.get("job_dir")
    job = os.path.realpath(job_dir) if job_dir else ""
    out = os.path.realpath(str(out_dir))
    if job and (out == job or out.startswith(job + os.sep)):
        raise ValueError(
            f"export output {out_dir!r} is inside the job "
            f"folder {job!r}; choose a folder outside it so "
            "the passes being read are never overwritten")
    os.makedirs(out, exist_ok=True)
    warnings, skipped = [], []
    pieces = _collect(tl, job_dir, set(groups), out, warnings,
                      skipped)
    excluded = {str(x) for x in (exclude_pieces or [])}
    if excluded:
        kept = []
        for piece in pieces:
            if piece["id"] in excluded:
                skipped.append({
                    "piece": piece["id"], "group": piece["group"],
                    "reason": "toggled off in Export pieces"})
            else:
                kept.append(piece)
        pieces = kept
    if not pieces:
        raise ValueError(
            "no pieces to export: " + "; ".join(
                s["reason"] for s in skipped) or "empty selection")
    fps = float(tl.get("fps") or 24.0)
    frames = list(range(start, end))
    manifest_pieces = []
    done_units = 0
    total_units = len(pieces) * len(frames)
    for piece in pieces:
        notes = list(piece["notes"])
        seq_dir = os.path.join(out, piece["id"])
        tmp_dir = None
        write_dir = seq_dir
        if output_mode == "video":
            tmp_dir = tempfile.mkdtemp(
                prefix=".amvfx-pieces-", dir=out)
            write_dir = tmp_dir
        os.makedirs(write_dir, exist_ok=True)
        written, dims, missing_frames = [], None, 0
        for frame in frames:
            if cancel_event is not None and cancel_event.is_set():
                from .pipeline import CancelledError
                raise CancelledError(
                    f"export pieces cancelled at piece "
                    f"{piece['id']!r} frame {frame}; the "
                    "previous export in the destination is "
                    "untouched")
            image = piece["render"](frame, notes)
            if image is None:
                missing_frames += 1
                image = np.zeros(
                    (int(tl.get("height") or 2),
                     int(tl.get("width") or 2), 4), np.float32)
            image = _rgba(image)
            dims = [int(image.shape[1]), int(image.shape[0])]
            name = f"frame_{frame - start + 1:04d}.png"
            io_utils.save_png_rgba(
                os.path.join(write_dir, name), image)
            written.append(name)
            done_units += 1
            if progress:
                progress(done_units, total_units)
        if missing_frames:
            warnings.append(
                f"piece {piece['id']!r}: {missing_frames} "
                "frame(s) had no image and were written "
                "transparent-black (named, not hidden)")
        entry = {
            "id": piece["id"], "name": piece["name"],
            "kind": piece["kind"], "group": piece["group"],
            "layer": piece["layer"], "blend": piece["blend"],
            "opacity": piece["opacity"],
            "start_frame": piece["start_frame"],
            "in_frame": piece["in_frame"],
            "duration_frames": piece["duration_frames"],
            "trim": {"start_frame": piece["start_frame"],
                     "in_frame": piece["in_frame"],
                     "duration_frames":
                         piece["duration_frames"]},
            "fps": fps, "width": dims[0], "height": dims[1],
            "frames": len(written), "alpha": piece["alpha"],
            "notes": list(dict.fromkeys(notes)),
        }
        if output_mode == "sequence":
            entry["path"] = f"{piece['id']}/frame_%04d.png"
            entry["format"] = "png-sequence"
            produced = set(written)
            for fn in sorted(os.listdir(seq_dir)):
                if fn.startswith("frame_") and \
                        fn.lower().endswith(".png") and \
                        fn not in produced:
                    os.unlink(os.path.join(seq_dir, fn))
        else:
            movie = f"{piece['id']}.{video_container}"
            ok = io_utils.encode_video(
                write_dir, os.path.join(out, movie), fps,
                container=video_container, codec=video_codec)
            shutil.rmtree(write_dir, ignore_errors=True)
            if not ok:
                raise RuntimeError(
                    f"video encode failed for piece "
                    f"{piece['id']!r} ({video_container}/"
                    f"{video_codec}); the previous export in "
                    "the destination is untouched")
            entry["path"] = movie
            entry["format"] = f"{video_container}/{video_codec}"
            if piece["alpha"] and video_codec not in (
                    "prores", "vp9"):
                entry["notes"].append(
                    f"{video_codec} carries no alpha; the "
                    "piece is flattened over black — use "
                    "sequence or ProRes/VP9 for alpha")
                entry["alpha"] = False
        manifest_pieces.append(entry)
    manifest = {
        "kind": MANIFEST_KIND, "schema": MANIFEST_SCHEMA,
        "timeline": tl.get("name"), "job_dir": job_dir,
        "fps": fps, "width": tl.get("width"),
        "height": tl.get("height"),
        "frame_range": {"start": start, "end": end - 1},
        "output_mode": output_mode,
        "groups": list(groups),
        "pieces": manifest_pieces,
        "skipped": skipped,
        "warnings": list(dict.fromkeys(warnings)),
        "audio": {"ok": False, "mode": "none",
                  "note": "pieces are silent; mux original "
                          "audio in the host"},
    }
    path = os.path.join(out, "manifest.json")
    fd, tmp = tempfile.mkstemp(dir=out, prefix=".amvfx-",
                               suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(manifest, f, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise
    # Host sends build from the same manifest: Fusion/Nuke
    # layouts beside it; AE/Resolve convert pieces to a
    # timeline document, Blender builds that document.
    host_layouts = None
    try:
        from . import host_layout
        host_layouts = host_layout.write_manifest_layouts(out)
    except Exception as exc:
        manifest["warnings"] = list(dict.fromkeys(
            manifest["warnings"] + [
                f"host layouts from manifest failed: {exc}"]))
    return {**manifest, "out_dir": out, "manifest_path": path,
            "host_layouts": host_layouts}


_MANAGED_LAYOUTS = ("manifest.json", "AMVFX_Fusion.setting",
                    "AMVFX_Nuke.nk", "_clean_plate_src")
_VIDEO_CONTAINERS = ("mp4", "mov", "mkv", "webm")


def _old_managed_names(out, new_pieces):
    """Top-level names a previous export owns in ``out``: every
    piece path in its manifest, the manifest/layouts, and the
    alternate-mode form of each new piece (sequence dir vs
    movie) so a mode/group switch never leaks stale outputs.
    User files not named by a manifest are never touched."""
    names = set(_MANAGED_LAYOUTS)
    try:
        with open(os.path.join(out, "manifest.json")) as f:
            old = json.load(f)
        for piece in old.get("pieces") or []:
            path = str(piece.get("path") or "")
            top = path.split("/")[0].split("\\")[0]
            if top and top not in (".", ".."):
                names.add(top)
            pid = str(piece.get("id") or "")
            if pid:
                names.add(pid)
                names.update(f"{pid}.{c}"
                             for c in _VIDEO_CONTAINERS)
    except (OSError, ValueError, AttributeError):
        pass
    for piece in new_pieces:
        pid = str(piece.get("id") or "")
        if pid:
            names.add(pid)
            names.update(f"{pid}.{c}" for c in _VIDEO_CONTAINERS)
    return names


def export_pieces(tl, out_dir, job_dir=None, groups=None,
                  output_mode="sequence", video_container="mp4",
                  video_codec="h264", start_frame=0,
                  end_frame=None, progress=None,
                  cancel_event=None, exclude_pieces=None):
    """Render the selected piece groups + manifest.json.

    Staged publish: pieces render into a hidden staging folder
    inside the destination and only swap in once every piece,
    the manifest and the host layouts are complete. A cancel or
    failure leaves any previous export byte-for-byte intact
    (its manifest never describes a half-overwritten mix), and
    a successful re-export removes the previous export's
    managed pieces that the new selection/mode no longer
    produces. Returns the manifest dict."""
    out = os.path.realpath(str(out_dir))
    job = os.path.realpath(job_dir or tl.get("job_dir") or "")
    if job and (out == job or out.startswith(job + os.sep)):
        raise ValueError(
            f"export output {out_dir!r} is inside the job "
            f"folder {job!r}; choose a folder outside it so "
            "the passes being read are never overwritten")
    os.makedirs(out, exist_ok=True)
    staging = tempfile.mkdtemp(
        prefix=".amvfx-pieces-staging-", dir=out)
    try:
        report = _export_pieces_into(
            tl, staging, job_dir=job_dir, groups=groups,
            output_mode=output_mode,
            video_container=video_container,
            video_codec=video_codec, start_frame=start_frame,
            end_frame=end_frame, progress=progress,
            cancel_event=cancel_event,
            exclude_pieces=exclude_pieces)
        managed = _old_managed_names(out, report["pieces"])
        backup = os.path.join(staging, ".old-backup")
        os.makedirs(backup)
        moved_old, moved_new = [], []
        try:
            for name in sorted(managed):
                src = os.path.join(out, name)
                if os.path.lexists(src):
                    os.replace(src, os.path.join(backup, name))
                    moved_old.append(name)
            for name in sorted(os.listdir(staging)):
                if name == ".old-backup":
                    continue
                os.replace(os.path.join(staging, name),
                           os.path.join(out, name))
                moved_new.append(name)
        except BaseException:
            for name in moved_new:
                target = os.path.join(out, name)
                if os.path.isdir(target) and not os.path.islink(target):
                    shutil.rmtree(target, ignore_errors=True)
                elif os.path.lexists(target):
                    os.unlink(target)
            for name in moved_old:
                os.replace(os.path.join(backup, name),
                           os.path.join(out, name))
            raise
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    report["out_dir"] = out
    report["manifest_path"] = os.path.join(out, "manifest.json")
    layouts = report.get("host_layouts")
    if isinstance(layouts, dict):
        for key in ("export_dir", "fusion", "nuke"):
            if layouts.get(key):
                layouts[key] = layouts[key].replace(staging, out)
        if layouts.get("paths"):
            layouts["paths"] = [p.replace(staging, out)
                                for p in layouts["paths"]]
    return report


GROUP_LABELS = {
    "composite": "Composite", "layers": "Layers",
    "overlays": "Overlays", "passes": "Passes",
    "clean_plate": "Clean plate", "relit": "Relit",
    "graded": "Graded", "stage": "Stage"}


def piece_previews(tl, preview_dir, job_dir=None, frame=0,
                   width=256, force=False):
    """One thumbnail per exportable piece at the current frame,
    grouped into sections for the Export studio (v0.317.2).

    Reuses the exact _collect renderers the export uses, so a
    thumbnail is the piece itself, not an icon. Clean plate is
    previewed only from an existing solve -- previewing must
    never trigger the Poisson solve (export does that, named).
    Thumbnails keep aspect (contain, never squeezed) and alpha.
    """
    import hashlib
    timeline_mod._require_valid(tl)
    job_dir = job_dir or tl.get("job_dir")
    total = max(1, int(tl["frames"]))
    frame = max(0, min(int(frame), total - 1))
    os.makedirs(preview_dir, exist_ok=True)
    warnings, skipped = [], []
    groups = [g for g in PIECE_GROUPS if g != "clean_plate"]
    pieces = _collect(tl, job_dir, set(groups), preview_dir,
                      warnings, skipped)
    existing = os.path.join(job_dir or "", "clean_plate_export")
    if os.path.isdir(os.path.join(existing, "clean_plate")):
        _collect_clean_plate(tl, job_dir, preview_dir,
                             pieces.append, warnings, skipped,
                             total)
    else:
        skipped.append({
            "piece": "clean-plate", "group": "clean_plate",
            "reason": "no clean-plate solve yet; Export solves "
                      "it (preview never triggers the solve)"})
    tl_key = hashlib.sha1(json.dumps(
        tl, sort_keys=True, default=str).encode()).hexdigest()[:12]
    sections = {}
    for piece in pieces:
        start = int(piece.get("start_frame") or 0)
        dur = int(piece.get("duration_frames") or total)
        at = max(start, min(frame, start + max(1, dur) - 1))
        key = hashlib.sha1(
            f"{tl_key}\0{job_dir}\0{piece['id']}\0{at}\0{width}"
            .encode()).hexdigest()[:16]
        thumb = os.path.join(preview_dir, f"piece_{key}.png")
        error = None
        if force or not os.path.isfile(thumb):
            notes = []
            try:
                rgba = piece["render"](at, notes)
            except Exception as exc:  # named, never a crash
                rgba, error = None, str(exc)
            if rgba is None:
                error = error or (
                    f"no pixels at frame {at + 1} "
                    "(inactive or media missing)")
            else:
                arr = _rgba(rgba)
                if arr.shape[1] > width:
                    import cv2
                    arr = cv2.resize(
                        arr, io_utils.scaled_dimensions(
                            arr.shape[1], arr.shape[0], width),
                        interpolation=cv2.INTER_AREA)
                io_utils.save_png(thumb, arr)
        entry = {
            "id": piece["id"], "name": piece["name"],
            "kind": piece["kind"], "group": piece["group"],
            "layer": piece.get("layer"),
            "blend": piece.get("blend"),
            "opacity": piece.get("opacity"),
            "start_frame": start, "duration_frames": dur,
            "alpha": bool(piece.get("alpha")),
            "notes": list(piece.get("notes") or []),
            "thumb": thumb if not error else None,
            "frame": at, "error": error}
        sections.setdefault(piece["group"], []).append(entry)
    ordered = [{"group": g, "label": GROUP_LABELS[g],
                "pieces": sections[g]}
               for g in PIECE_GROUPS if g in sections]
    return {"sections": ordered, "skipped": skipped,
            "warnings": warnings, "frame": frame,
            "piece_count": sum(len(s["pieces"]) for s in ordered)}
