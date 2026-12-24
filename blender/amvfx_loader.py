"""AMVFX -> Blender loader.

Run inside Blender's Scripting workspace (or `blender -b -P amvfx_loader.py -- <job_dir>`)
after generating passes with AMVFX. It builds:

1. A "AMVFX_Plate" material for a plane: Basecolor -> Principled Base Color,
   Roughness -> Roughness, Metallic -> Metallic, Normal -> Normal Map,
   using the pass image sequences (PNG/JPEG/TIFF, animated via
   ImageUser frame_duration/offset; a single file stays a still).
2. A compositor node group that loads the multi-layer EXR sequence so all
   passes (Source, Alpha, Normal, Basecolor, Depth, Roughness, Metallic,
   Specular) are available as sockets for relighting/comp.

This mirrors the role of Beeble's PBR loader for Blender.
"""
import os
import re
import sys

import bpy


def _job_dir():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if argv:
        return os.path.abspath(argv[0])
    return os.path.abspath(".")


_IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".tif", ".tiff")


def _natural_key(name):
    return [int(t) if t.isdigit() else t
            for t in re.split(r"(\d+)", name)]


def _first_number(name):
    """Trailing frame number of a file name, or None."""
    stem = os.path.splitext(os.path.basename(str(name)))[0]
    digits = ""
    for ch in reversed(stem):
        if ch.isdigit():
            digits = ch + digits
        else:
            break
    return int(digits) if digits else None


def _sequence_files(job, pass_name):
    """Frame files for a pass folder, natural-sorted (v0.284.0).

    One extension per folder: the image extension with the most
    numbered frame files wins (ties break by _IMAGE_EXTS order),
    so a JPEG/TIFF job loads instead of only PNG and a stray
    contact sheet never joins the sequence. No numbered files =
    the first image by extension priority (a still). [] when the
    folder is missing/empty."""
    d = os.path.join(job, pass_name)
    if not os.path.isdir(d):
        return []
    by_ext = {}
    stills = {}
    for fn in os.listdir(d):
        ext = os.path.splitext(fn)[1].lower()
        if ext not in _IMAGE_EXTS:
            continue
        if _first_number(fn) is not None:
            by_ext.setdefault(ext, []).append(fn)
        else:
            stills.setdefault(ext, []).append(fn)
    if by_ext:
        chosen = max(_IMAGE_EXTS,
                     key=lambda e: (len(by_ext.get(e, ())),
                                    -_IMAGE_EXTS.index(e)))
        names = sorted(by_ext[chosen], key=_natural_key)
    elif stills:
        chosen = next(e for e in _IMAGE_EXTS if e in stills)
        names = sorted(stills[chosen], key=_natural_key)[:1]
    else:
        return []
    return [os.path.join(d, f) for f in names]


def _first_png(job, pass_name):
    files = _sequence_files(job, pass_name)
    return files[0] if files else None


def build_material(job):
    mat = bpy.data.materials.new("AMVFX_Plate")
    mat.use_nodes = True
    nt = mat.node_tree
    bsdf = nt.nodes["Principled BSDF"]

    def tex(pass_name, colorspace):
        files = _sequence_files(job, pass_name)
        if not files:
            return None
        node = nt.nodes.new("ShaderNodeTexImage")
        node.image = bpy.data.images.load(files[0])
        node.image.colorspace_settings.name = colorspace
        if len(files) > 1:
            # Animate (v0.284.0): without SEQUENCE + ImageUser
            # timing every pass was a frozen first frame. Scene
            # frame 1 shows the first file (offset = its number
            # - 1, so frame_0000 plays from scene frame 1).
            try:
                node.image.source = "SEQUENCE"
            except Exception:
                pass
            user = getattr(node, "image_user", None)
            if user is not None:
                first = _first_number(files[0])
                for attr, value in (
                        ("frame_duration", len(files)),
                        ("frame_start", 1),
                        ("frame_offset",
                         first - 1 if first is not None else 0),
                        ("use_auto_refresh", True)):
                    try:
                        setattr(user, attr, value)
                    except Exception:
                        pass
        return node

    bc = tex("basecolor", "sRGB")
    if bc:
        nt.links.new(bc.outputs["Color"], bsdf.inputs["Base Color"])
    rough = tex("roughness", "Non-Color")
    if rough:
        nt.links.new(rough.outputs["Color"], bsdf.inputs["Roughness"])
    metal = tex("metallic", "Non-Color")
    if metal:
        nt.links.new(metal.outputs["Color"], bsdf.inputs["Metallic"])
    normal = tex("normal", "Non-Color")
    if normal:
        nmap = nt.nodes.new("ShaderNodeNormalMap")
        nt.links.new(normal.outputs["Color"], nmap.inputs["Color"])
        nt.links.new(nmap.outputs["Normal"], bsdf.inputs["Normal"])
    alpha = tex("alpha", "Non-Color")
    if alpha:
        nt.links.new(alpha.outputs["Color"], bsdf.inputs["Alpha"])
    return mat


def build_compositor(job):
    exr_dir = os.path.join(job, "exr")
    if not os.path.isdir(exr_dir):
        return None
    files = sorted((f for f in os.listdir(exr_dir)
                    if f.endswith(".exr")),
                   key=lambda f: [int(t) if t.isdigit() else t
                                  for t in re.split(r"(\d+)", f)])
    if not files:
        return None
    scene = bpy.context.scene
    # Blender 5.0 removed scene.use_nodes/scene.node_tree.
    nt = getattr(scene, "compositing_node_group", None)
    if nt is None and hasattr(scene, "compositing_node_group"):
        nt = bpy.data.node_groups.new("AMVFX Compositor",
                                      "CompositorNodeTree")
        scene.compositing_node_group = nt
    if nt is None:
        scene.use_nodes = True
        nt = scene.node_tree
    node = nt.nodes.new("CompositorNodeImage")
    node.image = bpy.data.images.load(os.path.join(exr_dir, files[0]))
    if len(files) > 1:
        node.image.source = "SEQUENCE"
        node.frame_duration = len(files)
        stem = os.path.splitext(files[0])[0]
        digits = stem[len(stem.rstrip("0123456789")):]
        if digits:
            try:
                node.frame_offset = int(digits) - 1
            except Exception:
                pass
    node.label = "AMVFX Passes (multi-layer EXR)"
    return node


def main():
    job = _job_dir()
    mat = build_material(job)
    plane = bpy.data.objects.new("AMVFX_Plate", None)
    bpy.context.collection.objects.link(plane)
    mesh = bpy.data.meshes.new("AMVFX_PlateMesh")
    obj = bpy.data.objects.new("AMVFX_PlateMesh", mesh)
    bpy.context.collection.objects.link(obj)
    obj.data.materials.append(mat)
    build_compositor(job)
    print(f"[AMVFX] Loaded passes from {job}")


if __name__ == "__main__":
    main()
