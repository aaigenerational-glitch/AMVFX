"""Depth -> mesh + Blender Cycles build + AE Z-Stack v2 plan
(Phase 6, John 2026-12-24 reel direction).

Clean-plate background depth (character hole inpainted, Phase 5)
becomes a pinhole-projected grid mesh with UVs; the character
becomes a depth layer / convex-bulge silhouette extrude.  A
generated Blender Python script builds the scene (mesh + clean
plate texture + character + camera from plate FOV + Cycles lights
mirroring the rig).  After Effects has no true mesh displacement
for a plate, so the AE route is honestly a layered 3D Z-Stack v2
(clean plate + depth bands + character + camera), never claimed
as mesh.

Everything here is WIP-labelled until verified in John's real
Blender / After Effects.
"""
import json
import math
import os

import numpy as np

from . import clean_plate, io_utils, relight
from .pass_tools import _inside

WIP_LABEL = "WIP - experimental, may not work yet"
AE_LIMIT = ("After Effects cannot displace a plate into a true "
            "mesh; Z-Stack v2 is layered 3D (clean plate + depth "
            "bands + character + camera) for parallax, not mesh "
            "geometry — use the Blender build for real mesh/Cycles")


def _check_step(step):
    step = int(step)
    if not 1 <= step <= 64:
        raise ValueError(f"mesh step {step} must be within 1..64")
    return step


def _grid_indices(h, w, step):
    rows = list(range(0, h, step))
    cols = list(range(0, w, step))
    if rows[-1] != h - 1:
        rows.append(h - 1)
    if cols[-1] != w - 1:
        cols.append(w - 1)
    return rows, cols


def depth_to_grid_mesh(depth, step=4, near=2.0, far=12.0,
                       fov_deg=50.0):
    """Pinhole grid mesh from depth (1 = near).  Camera at origin
    looking down -Z, X right, Y up; UV (0,0) bottom-left.
    Returns dict(vertices (N,3), uvs (N,2), faces (M,3))."""
    d = np.asarray(depth, dtype=np.float64)
    if d.ndim == 3:
        d = d[..., 0]
    if d.ndim != 2 or min(d.shape) < 2:
        raise ValueError(f"depth shape {d.shape}; need HxW >= 2x2")
    if not np.isfinite(d).all():
        raise ValueError("depth contains non-finite values")
    step = _check_step(step)
    near, far, fov = float(near), float(far), float(fov_deg)
    if not (math.isfinite(near) and math.isfinite(far)
            and 0 < near < far):
        raise ValueError("need 0 < near < far for mesh depth range")
    if not (math.isfinite(fov) and 5.0 <= fov <= 170.0):
        raise ValueError("fov_deg must be within 5..170")
    h, w = d.shape
    rows, cols = _grid_indices(h, w, step)
    tan_h = math.tan(math.radians(fov) / 2.0)
    tan_v = tan_h * h / w
    verts, uvs = [], []
    for r in rows:
        for c in cols:
            dist = near + (1.0 - float(np.clip(d[r, c], 0, 1))) \
                * (far - near)
            u = c / (w - 1)
            v = r / (h - 1)
            verts.append(((u - 0.5) * 2 * tan_h * dist,
                          (0.5 - v) * 2 * tan_v * dist, -dist))
            uvs.append((u, 1.0 - v))
    faces = []
    ncol = len(cols)
    for i in range(len(rows) - 1):
        for j in range(ncol - 1):
            a = i * ncol + j
            b, c, e = a + 1, a + ncol, a + ncol + 1
            # Winding: face normal toward camera (+Z).
            faces.append((a, c, b))
            faces.append((b, c, e))
    return {"vertices": np.array(verts), "uvs": np.array(uvs),
            "faces": np.array(faces, dtype=np.int64)}


def character_mesh(alpha, depth, step=4, near=2.0, far=12.0,
                   fov_deg=50.0, mode="extrude", thickness=0.35,
                   bulge=0.25, threshold=0.05):
    """Character silhouette mesh.  mode 'plane': flat depth layer
    (per-vertex depth).  mode 'extrude': convex-bulge front
    (alpha-weighted) + back shell + boundary sides — a prism
    with a rounded front, not a sculpted body."""
    if mode not in ("plane", "extrude"):
        raise ValueError(f"character mode {mode!r} must be "
                         "'plane' or 'extrude'")
    a = np.asarray(alpha, dtype=np.float64)
    if a.ndim == 3:
        a = a[..., 0]
    base = depth_to_grid_mesh(depth, step=step, near=near, far=far,
                              fov_deg=fov_deg)
    h, w = a.shape
    rows, cols = _grid_indices(h, w, _check_step(step))
    ncol = len(cols)
    keep_cell = {}
    for i in range(len(rows) - 1):
        for j in range(ncol - 1):
            r0, r1, c0, c1 = rows[i], rows[i + 1], cols[j], cols[j + 1]
            if a[r0:r1 + 1, c0:c1 + 1].max() > float(threshold):
                keep_cell[(i, j)] = True
    if not keep_cell:
        raise ValueError(
            "alpha silhouette is empty at this threshold — no "
            "character mesh; lower the threshold or check the "
            "alpha pass")
    used = sorted({v for (i, j) in keep_cell
                   for v in (i * ncol + j, i * ncol + j + 1,
                             (i + 1) * ncol + j,
                             (i + 1) * ncol + j + 1)})
    remap = {old: n for n, old in enumerate(used)}
    front = base["vertices"][used].copy()
    if mode == "extrude":
        alpha_at = np.array([a[rows[old // ncol], cols[old % ncol]]
                             for old in used])
        front[:, 2] += float(bulge) * np.clip(alpha_at, 0, 1)
    uvs = base["uvs"][used]
    faces = []
    for (i, j) in keep_cell:
        v00 = remap[i * ncol + j]
        v01 = remap[i * ncol + j + 1]
        v10 = remap[(i + 1) * ncol + j]
        v11 = remap[(i + 1) * ncol + j + 1]
        faces.append((v00, v10, v01))
        faces.append((v01, v10, v11))
    verts = front
    if mode == "extrude":
        back = front.copy()
        back[:, 2] -= float(thickness)
        off = len(front)
        back_faces = [(x + off, z + off, y + off)
                      for (x, y, z) in faces]
        sides = []
        for (i, j) in keep_cell:
            edges = [((i, j), (i, j + 1), (i - 1, j)),
                     ((i + 1, j), (i + 1, j + 1), (i + 1, j)),
                     ((i, j), (i + 1, j), (i, j - 1)),
                     ((i, j + 1), (i + 1, j + 1), (i, j + 1))]
            for (p, q, neighbour) in edges:
                if neighbour in keep_cell:
                    continue
                fp = remap[p[0] * ncol + p[1]]
                fq = remap[q[0] * ncol + q[1]]
                sides.append((fp, fq, fq + off))
                sides.append((fp, fq + off, fp + off))
        verts = np.vstack([front, back])
        uvs = np.vstack([uvs, uvs])
        faces = faces + back_faces + sides
    return {"vertices": verts, "uvs": uvs,
            "faces": np.array(faces, dtype=np.int64)}


def validate_mesh(mesh):
    """Geometry stats + honesty checks.  Raises on broken mesh."""
    v = np.asarray(mesh["vertices"], dtype=np.float64)
    uv = np.asarray(mesh["uvs"], dtype=np.float64)
    f = np.asarray(mesh["faces"], dtype=np.int64)
    if v.ndim != 2 or v.shape[1] != 3 or not len(v):
        raise ValueError("mesh has no vertices")
    if uv.shape != (len(v), 2):
        raise ValueError("mesh UV count does not match vertices")
    if f.ndim != 2 or f.shape[1] != 3 or not len(f):
        raise ValueError("mesh has no faces")
    if not np.isfinite(v).all() or not np.isfinite(uv).all():
        raise ValueError("mesh contains NaN/infinite values")
    if f.min() < 0 or f.max() >= len(v):
        raise ValueError("mesh face index out of range")
    if uv.min() < -1e-9 or uv.max() > 1 + 1e-9:
        raise ValueError("mesh UV outside 0..1")
    tri = v[f]
    normals = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    area2 = np.linalg.norm(normals, axis=1)
    degenerate = int((area2 <= 1e-12).sum())
    facing = normals[area2 > 1e-12]
    mean_nz = float((facing[:, 2] / np.linalg.norm(
        facing, axis=1)).mean()) if len(facing) else 0.0
    return {"vertices": int(len(v)), "faces": int(len(f)),
            "degenerate_faces": degenerate,
            "uv_min": [round(float(x), 6) for x in uv.min(axis=0)],
            "uv_max": [round(float(x), 6) for x in uv.max(axis=0)],
            "bounds_min": [round(float(x), 4) for x in v.min(axis=0)],
            "bounds_max": [round(float(x), 4) for x in v.max(axis=0)],
            "mean_face_normal_z": round(mean_nz, 4),
            "finite": True}


def _vertex_normals(mesh):
    v, f = mesh["vertices"], mesh["faces"]
    tri = v[f]
    fn = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    n = np.zeros_like(v)
    for k in range(3):
        np.add.at(n, f[:, k], fn)
    norm = np.linalg.norm(n, axis=1, keepdims=True)
    return n / np.maximum(norm, 1e-12)


def write_obj(mesh, path, name="amvfx_mesh"):
    n = _vertex_normals(mesh)
    lines = [f"# AMVFX depth mesh — {WIP_LABEL}", f"o {name}"]
    lines += [f"v {x:.6f} {y:.6f} {z:.6f}"
              for x, y, z in mesh["vertices"]]
    lines += [f"vt {u:.6f} {v:.6f}" for u, v in mesh["uvs"]]
    lines += [f"vn {x:.6f} {y:.6f} {z:.6f}" for x, y, z in n]
    lines += ["f " + " ".join(f"{i + 1}/{i + 1}/{i + 1}"
                              for i in face)
              for face in mesh["faces"]]
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    return path


def write_ply(mesh, path):
    v, uv, f = mesh["vertices"], mesh["uvs"], mesh["faces"]
    head = ["ply", "format ascii 1.0",
            f"comment AMVFX depth mesh — {WIP_LABEL}",
            f"element vertex {len(v)}",
            "property float x", "property float y",
            "property float z", "property float s",
            "property float t", f"element face {len(f)}",
            "property list uchar int vertex_indices", "end_header"]
    body = [f"{x:.6f} {y:.6f} {z:.6f} {u:.6f} {t:.6f}"
            for (x, y, z), (u, t) in zip(v, uv)]
    body += ["3 " + " ".join(str(int(i)) for i in face)
             for face in f]
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(head + body) + "\n")
    return path


def _norm_lights(lights):
    default = [
        {"name": "key", "azimuth": 315.0, "elevation": 35.0,
         "color": "#ffd9a0", "intensity": 1.4, "distance": 6.0},
        {"name": "fill", "azimuth": 45.0, "elevation": 15.0,
         "color": "#bcd2ff", "intensity": 0.5, "distance": 6.0},
        {"name": "rim", "azimuth": 180.0, "elevation": 40.0,
         "color": "#ffffff", "intensity": 1.0, "distance": 6.0}]
    out = []
    for i, item in enumerate(lights or default):
        if not isinstance(item, dict):
            raise ValueError(f"light {i} must be an object")
        colour = str(item.get("color", "#ffffff"))
        clean_plate._hex_rgb(colour)  # validates #rrggbb
        out.append({
            "name": str(item.get("name") or f"light_{i}"),
            "azimuth": float(item.get("azimuth", 315.0)),
            "elevation": float(item.get("elevation", 35.0)),
            "color": colour,
            "intensity": float(item.get("intensity", 1.0)),
            "distance": float(item.get("distance", 6.0))})
        if not all(math.isfinite(out[-1][k]) for k in
                   ("azimuth", "elevation", "intensity",
                    "distance")) or out[-1]["distance"] <= 0:
            raise ValueError(f"light {i} has invalid values")
    return out


def blender_build_script():
    """Standalone bpy script written beside depth_mesh.json.
    Run inside Blender (Scripting > Open > Run) or headless:
    blender -b --python build_blender_scene.py"""
    return '''"""AMVFX depth-mesh scene build.
WIP - experimental, may not work yet.  Reads depth_mesh.json beside this file: imports
background mesh + clean plate texture, character mesh/plane,
camera from plate FOV, Cycles lights mirroring the AMVFX rig.
"""
import json
import math
import os

import bpy

HERE = os.path.dirname(os.path.abspath(__file__))


def _load():
    with open(os.path.join(HERE, "depth_mesh.json"),
              encoding="utf-8") as fh:
        return json.load(fh)


def _import_obj(path, name):
    before = set(bpy.data.objects)
    if hasattr(bpy.ops.wm, "obj_import"):
        bpy.ops.wm.obj_import(filepath=path)
    else:
        bpy.ops.import_scene.obj(filepath=path)
    new = [o for o in bpy.data.objects if o not in before]
    obj = new[0]
    obj.name = name
    return obj


def _material(name, image_path, alpha=False):
    mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    bsdf = nodes["Principled BSDF"]
    tex = nodes.new(type="ShaderNodeTexImage")
    tex.image = bpy.data.images.load(image_path)
    mat.node_tree.links.new(tex.outputs["Color"],
                            bsdf.inputs["Base Color"])
    if alpha:
        mat.node_tree.links.new(tex.outputs["Alpha"],
                                bsdf.inputs["Alpha"])
        mat.blend_method = "BLEND"
    bsdf.inputs["Roughness"].default_value = 0.9
    return mat


def _light(spec):
    data = bpy.data.lights.new(name="AMVFX_" + spec["name"],
                               type="POINT")
    rgb = spec["color"].lstrip("#")
    data.color = tuple(int(rgb[i:i + 2], 16) / 255.0
                       for i in (0, 2, 4))
    data.energy = 800.0 * float(spec["intensity"])
    data.shadow_soft_size = 0.5
    obj = bpy.data.objects.new(name="AMVFX_" + spec["name"],
                               object_data=data)
    az = math.radians(float(spec["azimuth"]))
    el = math.radians(float(spec["elevation"]))
    dist = float(spec["distance"])
    # AMVFX azimuth: 0 front (camera side), 90 right, 180 behind.
    # Blender: camera looks +Y here (mesh at negative Y after the
    # OBJ Z-up conversion), so front is -Y.
    obj.location = (math.sin(az) * math.cos(el) * dist,
                    -math.cos(az) * math.cos(el) * dist - 4.0,
                    math.sin(el) * dist + 1.5)
    bpy.context.collection.objects.link(obj)
    return obj


def build():
    meta = _load()
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.samples = int(meta["render"]["samples"])
    scene.cycles.use_denoising = bool(meta["render"]["denoise"])
    scene.render.resolution_x = int(meta["width"])
    scene.render.resolution_y = int(meta["height"])
    scene.render.film_transparent = bool(
        meta["render"]["film_transparent"])
    bg = _import_obj(os.path.join(HERE, meta["files"]["bg_obj"]),
                     "AMVFX_BackgroundMesh")
    bg.data.materials.append(_material(
        "AMVFX_CleanPlate",
        os.path.join(HERE, meta["files"]["clean_plate"])))
    char = _import_obj(
        os.path.join(HERE, meta["files"]["character_obj"]),
        "AMVFX_Character")
    char.data.materials.append(_material(
        "AMVFX_CharacterTex",
        os.path.join(HERE, meta["files"]["character_texture"]),
        alpha=True))
    cam_data = bpy.data.cameras.new(name="AMVFX_Camera")
    cam_data.sensor_width = 36.0
    cam_data.lens = 18.0 / math.tan(
        math.radians(float(meta["camera"]["fov_deg"])) / 2.0)
    cam_data.clip_start = 0.1
    cam_data.clip_end = 100.0
    cam = bpy.data.objects.new(name="AMVFX_Camera",
                               object_data=cam_data)
    cam.location = (0.0, 0.0, 0.0)
    cam.rotation_euler = (math.radians(90.0), 0.0, 0.0)
    bpy.context.collection.objects.link(cam)
    scene.camera = cam
    for spec in meta["lights"]:
        _light(spec)
    print("AMVFX depth-mesh scene built:",
          meta["wip"], "| lights:",
          [s["name"] for s in meta["lights"]])
    return meta


if __name__ == "__main__":
    build()
'''


def export_depth_mesh(job_dir, out_dir=None, hero_frame=0, step=4,
                      near=2.0, far=12.0, fov_deg=50.0,
                      character_mode="extrude", thickness=0.35,
                      bulge=0.25, alpha_threshold=0.05,
                      dilate_px=2, iterations=2000, lights=None,
                      samples=128, denoise=True,
                      film_transparent=False, progress=None):
    """Export bg mesh + character mesh + textures + Blender build
    script + AE Z-Stack v2 plan from a generated job (hero frame;
    animation is the AE layered route / per-frame re-export)."""
    job_dir = os.path.abspath(os.fspath(job_dir))
    out_dir = os.path.abspath(os.fspath(out_dir)) if out_dir else \
        os.path.join(job_dir, "depth_mesh_export")
    if os.path.realpath(out_dir) == os.path.realpath(job_dir):
        raise ValueError("out_dir must not be the job folder itself")
    for name in relight.PASS_NAMES:
        if _inside(out_dir, os.path.join(job_dir, name)):
            raise ValueError(
                f"out_dir {out_dir} is inside the job's {name} "
                "pass folder; refusing to overwrite originals")
    count = relight.pass_frame_count(job_dir, "source")
    if not count:
        raise ValueError("no source frames - generate passes first")
    for needed in ("alpha", "depth"):
        if relight.pass_frame_count(job_dir, needed) < count:
            raise ValueError(
                f"depth mesh needs a {needed} pass for every "
                f"source frame; generate with {needed} enabled")
    hero = int(hero_frame)
    if not 0 <= hero < count:
        raise ValueError(f"hero_frame {hero} outside 0..{count - 1}")
    source = relight.read_pass_frame(job_dir, "source", hero)
    alpha = relight.read_pass_frame(job_dir, "alpha", hero)
    depth = relight.read_pass_frame(job_dir, "depth", hero)
    if source is None or alpha is None or depth is None:
        raise ValueError(f"frame {hero} source/alpha/depth "
                         "corrupt or missing; nothing written")
    depth = relight.internal_depth_frame(job_dir, depth)
    src = relight._as_rgb(source, None)
    dep = relight._as_gray(depth, src.shape[:2], "depth")
    alp = relight._as_gray(alpha, src.shape[:2], "alpha")
    plate, _hole, plate_info = clean_plate.clean_plate_frame(
        src, alp, alpha_threshold=alpha_threshold,
        dilate_px=dilate_px, iterations=iterations)
    bg_depth, depth_info = clean_plate.background_depth(
        dep, alp, alpha_threshold=alpha_threshold,
        dilate_px=dilate_px, iterations=iterations)
    if progress:
        progress("Building background + character meshes", 0.5)
    bg_mesh = depth_to_grid_mesh(bg_depth, step=step, near=near,
                                 far=far, fov_deg=fov_deg)
    char_mesh = character_mesh(
        alp, dep, step=step, near=near, far=far, fov_deg=fov_deg,
        mode=character_mode, thickness=thickness, bulge=bulge,
        threshold=alpha_threshold)
    bg_stats = validate_mesh(bg_mesh)
    char_stats = validate_mesh(char_mesh)
    if bg_stats["mean_face_normal_z"] <= 0:
        raise ValueError("background mesh faces point away from "
                         "camera; refusing to export")
    os.makedirs(out_dir, exist_ok=True)
    files = {"bg_obj": "background_mesh.obj",
             "bg_ply": "background_mesh.ply",
             "character_obj": "character_mesh.obj",
             "character_ply": "character_mesh.ply",
             "clean_plate": "clean_plate.png",
             "character_texture": "character_texture.png",
             "blender_script": "build_blender_scene.py",
             "manifest": "depth_mesh.json"}
    write_obj(bg_mesh, os.path.join(out_dir, files["bg_obj"]),
              "AMVFX_BackgroundMesh")
    write_ply(bg_mesh, os.path.join(out_dir, files["bg_ply"]))
    write_obj(char_mesh, os.path.join(out_dir, files["character_obj"]),
              "AMVFX_Character")
    write_ply(char_mesh, os.path.join(out_dir, files["character_ply"]))
    io_utils.save_png(os.path.join(out_dir, files["clean_plate"]),
                      plate)
    io_utils.save_png_rgba(
        os.path.join(out_dir, files["character_texture"]),
        np.dstack([src, alp]).astype(np.float32))
    with open(os.path.join(out_dir, files["blender_script"]), "w",
              encoding="utf-8") as fh:
        fh.write(blender_build_script())
    h, w = src.shape[:2]
    manifest = {
        "kind": "amvfx-depth-mesh", "wip": WIP_LABEL,
        "source_job": job_dir, "hero_frame": hero,
        "frames": count, "fps": relight.job_fps(job_dir),
        "width": int(w), "height": int(h),
        "step": _check_step(step),
        "camera": {"fov_deg": float(fov_deg), "near": float(near),
                   "far": float(far),
                   "convention": "camera at origin looking -Z, "
                                 "depth 1 = near"},
        "character_mode": character_mode,
        "thickness": float(thickness), "bulge": float(bulge),
        "background_mesh": bg_stats, "character_mesh": char_stats,
        "lights": _norm_lights(lights),
        "render": {"engine": "CYCLES", "samples": int(samples),
                   "denoise": bool(denoise),
                   "film_transparent": bool(film_transparent)},
        "files": files,
        "provenance": {
            "background_depth": "job depth with character hole "
                                "Poisson-inpainted (Phase 5)",
            "clean_plate": "Poisson inpainting — filled, not "
                           "recovered detail",
            "plate_solver": plate_info, "depth_solver": depth_info},
        "ae_zstack_v2": {
            "limit": AE_LIMIT,
            "layers": ["clean plate (3D, far)", "depth bands "
                       "(zstack export, 3D)", "character plate "
                       "(3D, near)", "camera"],
            "doorway": "AE panel: Z-Stack v2 (clean plate + "
                       "bands + character + camera)"},
        "warnings": [WIP_LABEL, AE_LIMIT,
                     "hero-frame mesh: static/slow-pan backgrounds; "
                     "moving camera needs per-frame re-export",
                     "depth is relative (1 = near), mesh scale is "
                     "the near/far range you set, not metres"],
    }
    with open(os.path.join(out_dir, files["manifest"]), "w",
              encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=1)
    if progress:
        progress("Depth mesh export complete", 1.0)
    return {**manifest, "out_dir": out_dir}
