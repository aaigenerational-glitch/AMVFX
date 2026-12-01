"""Headless verification of the AMVFX Blender Export add-on.

Run:  AMVFX_JOB_DIR=<job> blender -b --factory-startup -P tests/test_blender_addon.py
Requires an AMVFX job folder (lite profile is enough) and Blender 3.6-4.x.
Verified passing on Blender 4.0.2 (2026-10-30); camera checks added
2026-11-18, ground-plane checks added 2026-11-19, depth-layer checks
added 2026-11-20, key-light checks added 2026-11-21, motion-path
checks added 2026-11-22, camera-animation checks added 2026-11-23,
subject-path checks and the motion-path start-distance regression
added 2026-11-24, subject-animation checks added 2026-11-25, key-light arc animation
and path-rebuild preservation added 2026-11-26, fill light + fill
arc animation and the re-add-clears-animation regressions added
2026-11-27, rim light + rim arc animation and the re-add-clears-
animation regression added 2026-11-28, background light + background
arc animation and the re-add-clears-animation regression added
2026-11-29 (not runnable on the
dev VM, which has no Blender binary - syntax-checked only), practical
lamp and the re-add-removes-stale-arc regression added 2026-11-30
(not runnable on the dev VM, which has no Blender binary -
syntax-checked only).
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "Blender Export"))
import bpy  # noqa: E402

import amvfx_blender_export as addon  # noqa: E402

addon.register()
scene = bpy.context.scene
props = scene.amvfx
props.job_dir = os.environ.get("AMVFX_JOB_DIR", "/tmp/amvfx_job_test")
props.prefer_mp4 = False

res = bpy.ops.amvfx.build_plate()
assert "FINISHED" in res, res

mat = bpy.data.materials["AMVFX_Plate"]
group_node = None
for n in mat.node_tree.nodes:
    if n.type == "GROUP":
        group_node = n
assert group_node is not None, "no group node in material"
ng = group_node.node_tree
assert ng.name == "AMVFX_PBR", ng.name

tex = sorted(n.name for n in ng.nodes if n.type == "TEX_IMAGE")
print("TEX NODES:", tex)
assert "AMVFX_depth" in tex and "AMVFX_normal" in tex and "AMVFX_alpha" in tex

# verify key links exist inside the group
def has_link(from_name, from_sock, to_type, to_sock):
    for link in ng.links:
        if (link.from_node.name == from_name
                and link.from_socket.name == from_sock
                and link.to_node.type == to_type
                and link.to_socket.name == to_sock):
            return True
    return False

checks = {
    "normal->NormalMap": has_link("AMVFX_normal", "Color", "NORMAL_MAP", "Color"),
    "alpha->Principled": has_link("AMVFX_alpha", "Color", "BSDF_PRINCIPLED", "Alpha"),
    "depth->gate": has_link("AMVFX_depth", "Color", "MATH", "Value"),
}
print("LINKS:", checks)
assert all(checks.values()), checks

obj = bpy.data.objects["AMVFX_Plate"]
mod = obj.modifiers.get("AMVFX_Subdiv")
assert mod is not None, "subdiv modifier missing"
def disp_method(m):
    c = getattr(m, "cycles", None)
    if c is not None and hasattr(c, "displacement_method"):
        return c.displacement_method
    return getattr(m, "displacement_method", None)

print("z off: enable input =", group_node.inputs["Z-Depth Enable"].default_value,
      "| mat displacement =", disp_method(mat),
      "| subdiv viewport =", mod.show_viewport)
assert group_node.inputs["Z-Depth Enable"].default_value == 0.0
assert disp_method(mat) == "BUMP"
assert mod.show_viewport is False

# flip the panel checkbox -> update callback should sync the group
props.z_depth_enabled = True
print("z on: enable input =", group_node.inputs["Z-Depth Enable"].default_value,
      "| mat displacement =", disp_method(mat),
      "| subdiv viewport =", mod.show_viewport)
assert group_node.inputs["Z-Depth Enable"].default_value == 1.0
assert disp_method(mat) == "BOTH"
assert mod.show_viewport is True

props.z_depth_strength = 0.8
assert abs(group_node.inputs["Z-Depth Strength"].default_value - 0.8) < 1e-6

# ---- camera-from-plate (v0.4.0) ------------------------------------------
res = bpy.ops.amvfx.add_camera()
assert "FINISHED" in res, res
cam = bpy.data.objects.get("AMVFX_Camera")
assert cam is not None and cam.type == "CAMERA", "no AMVFX_Camera object"
assert bpy.context.scene.camera == cam, "scene camera not set"
rend = bpy.context.scene.render
print("CAMERA:", cam.name, "| res =", rend.resolution_x, "x",
      rend.resolution_y, "| loc =", tuple(round(v, 3) for v in cam.location))
# render resolution must match the plate aspect
src = bpy.data.images.get("source") or None
plate = None
for img in bpy.data.images:
    if img.name.startswith("frame_") or "source" in img.name.lower():
        plate = img
        break
if plate is not None and plate.size[0] and plate.size[1]:
    assert rend.resolution_x == plate.size[0], (rend.resolution_x, plate.size)
    assert rend.resolution_y == plate.size[1], (rend.resolution_y, plate.size)
    assert abs(rend.resolution_x / rend.resolution_y
               - plate.size[0] / plate.size[1]) < 1e-6
assert cam.data.show_background_images is True
bgs = [b for b in cam.data.background_images if b.image is not None]
assert bgs, "no background image on camera"
assert bgs[0].frame_method == "FIT", bgs[0].frame_method
assert bgs[0].depth == "BACK", bgs[0].depth
# camera sits on +Z looking at the plate, far enough to frame it
import math
assert cam.location.z > 1.0 / math.tan(cam.data.angle / 2.0), cam.location

# ---- ground plane (v0.5.0) ---------------------------------------------
res = bpy.ops.amvfx.add_ground_plane()
assert "FINISHED" in res, res
ground = bpy.data.objects.get("AMVFX_Ground")
assert ground is not None and ground.type == "MESH", "no AMVFX_Ground object"
# horizontal: face normal points up (+Y), i.e. -90 deg about X
assert abs(ground.rotation_euler[0] + math.pi / 2.0) < 1e-6, \
    ground.rotation_euler
# sits at the plate's bottom edge (plate is 2 units tall, centred on origin)
assert abs(ground.location.y + 1.0) < 1e-6, ground.location
# extends from the plate toward the camera (+Z)
assert ground.location.z > 0.0, ground.location
# width matches the plate aspect; depth from the panel prop
plate_obj = bpy.data.objects["AMVFX_Plate"]
assert abs(ground.scale[0] - plate_obj.scale[0]) < 1e-6, \
    (ground.scale, plate_obj.scale)
assert abs(ground.scale[1] * 2.0 - props.ground_depth) < 1e-6, ground.scale
assert ground.data.materials \
    and ground.data.materials[0].name == "AMVFX_Ground"
# re-running reuses the same object (no duplicates)
res = bpy.ops.amvfx.add_ground_plane()
assert "FINISHED" in res, res
assert len([o for o in bpy.data.objects
            if o.name == "AMVFX_Ground"]) == 1, \
    [o.name for o in bpy.data.objects if "Ground" in o.name]
print("GROUND:", ground.name, "| loc =",
      tuple(round(v, 3) for v in ground.location), "| scale =",
      tuple(round(v, 3) for v in ground.scale))

# ---- depth-layer stage (v0.6.0) ----------------------------------------
res = bpy.ops.amvfx.add_depth_layers()
assert "FINISHED" in res, res
layers = sorted((o for o in bpy.data.objects
                 if o.name.startswith("AMVFX_Layer_")),
                key=lambda o: o.name)
assert len(layers) == props.depth_layers, \
    [o.name for o in bpy.data.objects if "Layer" in o.name]
assert all(o.type == "MESH" for o in layers)
# layer 00 is the nearest band: z decreases with the index, and the
# framing rescale shrinks near layers and grows far ones
zs = [o.location.z for o in layers]
assert all(zs[i] > zs[i + 1] for i in range(len(zs) - 1)), zs
scales = [o.scale[0] for o in layers]
assert scales[0] < plate_obj.scale[0] < scales[-1], \
    (scales, plate_obj.scale)
# each layer material: source + depth textures, band mask into Alpha
for o in layers:
    mat = o.data.materials[0]
    assert mat.name.startswith("AMVFX_LayerMat"), mat.name
    nt = mat.node_tree
    tex = {n.name: n for n in nt.nodes if n.type == "TEX_IMAGE"}
    assert len(tex) == 2, [n.name for n in nt.nodes]
    assert any(n.type == "MATH" and n.operation == "MULTIPLY"
               for n in nt.nodes), "no band-mask multiply node"
    bsdf = next(n for n in nt.nodes if n.type == "BSDF_PRINCIPLED")
    assert any(l.from_node.type == "MATH"
               and l.to_node == bsdf and l.to_socket.name == "Alpha"
               for l in nt.links), "band mask not linked to Alpha"
    assert any(l.from_node.type == "TEX_IMAGE"
               and l.to_node == bsdf and l.to_socket.name == "Base Color"
               for l in nt.links), "source not linked to Base Color"
# re-running reuses the stage (no duplicates)
res = bpy.ops.amvfx.add_depth_layers()
assert "FINISHED" in res, res
assert len([o for o in bpy.data.objects
            if o.name.startswith("AMVFX_Layer_")]) == props.depth_layers
print("LAYERS:", [(o.name, round(o.location.z, 3),
                   round(o.scale[0], 3)) for o in layers])

# ---- key light + direction arrow (v0.7.0) --------------------------------
props.light_azimuth = 315.0
props.light_elevation = 45.0
props.light_strength = 3.0
res = bpy.ops.amvfx.add_key_light()
assert "FINISHED" in res, res
light = bpy.data.objects.get("AMVFX_KeyLight")
assert light is not None and light.type == "LIGHT", "no AMVFX_KeyLight"
assert light.data.type == "SUN", light.data.type
assert abs(light.data.energy - 3.0) < 1e-6, light.data.energy
# a Sun shines along its local -Z: rotation_quaternion @ (0,0,-1) must be
# the travel direction for az 315, el 45 -> (0.5, -sqrt(2)/2, -0.5)
import mathutils
exp = (0.5, -math.sqrt(2.0) / 2.0, -0.5)
d = light.rotation_quaternion @ mathutils.Vector((0.0, 0.0, -1.0))
assert all(abs(a - b) < 1e-6 for a, b in zip(d, exp)), d
# the light sits out on the light side (position = -direction * 5)
assert all(abs(a - b) < 1e-6
           for a, b in zip(light.location, tuple(-5.0 * v for v in exp))), \
    light.location
arrow = bpy.data.objects.get("AMVFX_LightArrow")
assert arrow is not None and arrow.type == "MESH", "no AMVFX_LightArrow"
assert arrow.data.materials \
    and arrow.data.materials[0].name == "AMVFX_LightArrow"
# cone apex is +Z: rotation_quaternion @ (0,0,1) is the travel direction
apex = arrow.rotation_quaternion @ mathutils.Vector((0.0, 0.0, 1.0))
assert all(abs(a - b) < 1e-6 for a, b in zip(apex, exp)), apex
# re-running reuses both objects (no duplicates)
res = bpy.ops.amvfx.add_key_light()
assert "FINISHED" in res, res
assert len([o for o in bpy.data.objects
            if o.name == "AMVFX_KeyLight"]) == 1
assert len([o for o in bpy.data.objects
            if o.name == "AMVFX_LightArrow"]) == 1
# changing the props re-aims the same light: az 90, el 30 -> travel
# direction (-cos30, -sin30, 0)
props.light_azimuth = 90.0
props.light_elevation = 30.0
res = bpy.ops.amvfx.add_key_light()
assert "FINISHED" in res, res
exp2 = (-math.cos(math.radians(30.0)), -0.5, 0.0)
d2 = light.rotation_quaternion @ mathutils.Vector((0.0, 0.0, -1.0))
assert all(abs(a - b) < 1e-6 for a, b in zip(d2, exp2)), d2
print("KEY LIGHT:", light.name, "| dir =",
      tuple(round(v, 3) for v in d2), "| arrow =", arrow.name)

# ---- motion path (v0.8.0) ------------------------------------------------
props.path_type = "DOLLY_IN"
props.path_steps = 6
props.path_length = 1.5
res = bpy.ops.amvfx.add_motion_path()
assert "FINISHED" in res, res
curve = bpy.data.objects.get("AMVFX_MotionPath")
assert curve is not None and curve.type == "CURVE", "no AMVFX_MotionPath"
assert len(curve.data.splines) == 1, curve.data.splines
spline = curve.data.splines[0]
assert spline.type == "POLY", spline.type
assert len(spline.points) == props.path_steps, len(spline.points)
# dolly-in: on the Z axis, camera distance shrinking toward the plate
pts = [tuple(p.co[:3]) for p in spline.points]
assert all(abs(p[0]) < 1e-6 and abs(p[1]) < 1e-6 for p in pts), pts
zs = [p[2] for p in pts]
assert all(zs[i] > zs[i + 1] for i in range(len(zs) - 1)), zs
assert abs(zs[0] - cam.location.z) < 1e-6, (zs[0], cam.location)
empties = sorted((o for o in bpy.data.objects
                  if o.name.startswith("AMVFX_Path_")),
                 key=lambda o: o.name)
assert len(empties) == props.path_steps, [o.name for o in empties]
assert all(o.type == "EMPTY" for o in empties)
# every empty sits on the curve and looks at the plate centre:
# rotation_quaternion @ (0,0,-1) is the unit vector toward the origin
import mathutils
for o, p in zip(empties, pts):
    assert all(abs(a - b) < 1e-6
               for a, b in zip(o.location, p)), (o.name, o.location, p)
    d = o.rotation_quaternion @ mathutils.Vector((0.0, 0.0, -1.0))
    exp = tuple(-v / math.sqrt(sum(v * v for v in p)) for v in p)
    assert all(abs(a - b) < 1e-6 for a, b in zip(d, exp)), (o.name, d)
# re-running reuses the path (no duplicates)
res = bpy.ops.amvfx.add_motion_path()
assert "FINISHED" in res, res
assert len([o for o in bpy.data.objects
            if o.name == "AMVFX_MotionPath"]) == 1
assert len([o for o in bpy.data.objects
            if o.name.startswith("AMVFX_Path_")]) == props.path_steps
# arc: constant radius from the plate centre, right -> left
props.path_type = "ARC"
props.path_arc = 60.0
res = bpy.ops.amvfx.add_motion_path()
assert "FINISHED" in res, res
curve = bpy.data.objects["AMVFX_MotionPath"]
pts = [tuple(p.co[:3]) for p in curve.data.splines[0].points]
radii = [math.sqrt(sum(v * v for v in p)) for p in pts]
assert all(abs(r - radii[0]) < 1e-6 for r in radii), radii
assert pts[0][0] > 0.0 and pts[-1][0] < 0.0, pts
# truck: lateral slide at a fixed depth
props.path_type = "TRUCK"
res = bpy.ops.amvfx.add_motion_path()
assert "FINISHED" in res, res
curve = bpy.data.objects["AMVFX_MotionPath"]
pts = [tuple(p.co[:3]) for p in curve.data.splines[0].points]
assert all(abs(p[2] - pts[0][2]) < 1e-6 for p in pts), pts
assert pts[0][0] < 0.0 < pts[-1][0], pts
# dolly-in longer than the camera distance is refused, not clamped
props.path_type = "DOLLY_IN"
props.path_length = 99.0
res = bpy.ops.amvfx.add_motion_path()
assert "CANCELLED" in res, res
print("MOTION PATH:", curve.name, "| dolly/arc/truck verified")

# ---- animate camera on path (v0.9.0) --------------------------------------
# The curve still holds the TRUCK path from above (the dolly-in 99.0
# run was refused before clearing it).
props.path_frames = 48
props.path_start_frame = 1
res = bpy.ops.amvfx.animate_camera_on_path()
assert "FINISHED" in res, res
cam = bpy.data.objects["AMVFX_Camera"]
follow = cam.constraints.get("AMVFX_FollowPath")
assert follow is not None and follow.type == "FOLLOW_PATH"
assert follow.target == bpy.data.objects["AMVFX_MotionPath"]
assert follow.use_curve_follow is False
aim = cam.constraints.get("AMVFX_AimPlate")
assert aim is not None and aim.type == "LOCKED_TRACK"
assert aim.target == bpy.data.objects["AMVFX_PlateTarget"]
assert aim.track_axis == "TRACK_NEGATIVE_Z"
assert aim.lock_axis == "LOCK_Y"
tgt = bpy.data.objects.get("AMVFX_PlateTarget")
assert tgt is not None and tgt.type == "EMPTY"
assert tuple(tgt.location) == (0.0, 0.0, 0.0)
# the camera's own location is zeroed: Follow Path treats it as an
# offset from the position on the curve
assert tuple(cam.location) == (0.0, 0.0, 0.0)
curve = bpy.data.objects["AMVFX_MotionPath"].data
assert curve.use_path is True
assert curve.path_duration == 48
# keyframed evaluation time: 0 at frame 1, 48 at frame 48, LINEAR
fc = None
for f in curve.animation_data.action.fcurves:
    if f.data_path == "eval_time":
        fc = f
assert fc is not None, "no eval_time F-curve"
pts = sorted((kp.co.x, kp.co.y) for kp in fc.keyframe_points)
assert pts == [(1.0, 0.0), (48.0, 48.0)], pts
assert all(kp.interpolation == "LINEAR" for kp in fc.keyframe_points)
# re-running replaces the constraints (no duplicates) and re-keys
res = bpy.ops.amvfx.animate_camera_on_path()
assert "FINISHED" in res, res
assert len([c for c in cam.constraints
            if c.type == "FOLLOW_PATH"]) == 1
assert len([c for c in cam.constraints
            if c.type == "LOCKED_TRACK"]) == 1
assert len([f for f in curve.animation_data.action.fcurves
            if f.data_path == "eval_time"]) == 1
# a missing path is refused, not half-applied; rebuild and re-animate
# so the saved file is complete
bpy.data.objects.remove(bpy.data.objects["AMVFX_MotionPath"],
                        do_unlink=True)
res = bpy.ops.amvfx.animate_camera_on_path()
assert "CANCELLED" in res, res
props.path_type = "TRUCK"
res = bpy.ops.amvfx.add_motion_path()
assert "FINISHED" in res, res
res = bpy.ops.amvfx.animate_camera_on_path()
assert "FINISHED" in res, res
print("CAMERA ANIMATION: Follow Path + Locked Track, eval_time 0->48 "
      "over frames 1-48 (LINEAR)")

# ---- subject path (v0.10.0) ---------------------------------------------
# The camera is animated at this point (location zeroed), which is
# fine: the subject path lives in the plate plane, not off the camera.
props.subject_path_type = "WALK"
props.subject_path_steps = 6
props.subject_path_span = 1.6
props.subject_path_depth = 0.25
res = bpy.ops.amvfx.add_subject_path()
assert "FINISHED" in res, res
subj = bpy.data.objects.get("AMVFX_SubjectPath")
assert subj is not None and subj.type == "CURVE", "no AMVFX_SubjectPath"
assert len(subj.data.splines) == 1, subj.data.splines
spline = subj.data.splines[0]
assert spline.type == "POLY", spline.type
assert spline.use_cyclic_u is False, "walk must not be cyclic"
assert len(spline.points) == props.subject_path_steps
# walk: lateral cross at mid-height, in front of the plate
pts = [tuple(p.co[:3]) for p in spline.points]
assert all(abs(p[1]) < 1e-6 and abs(p[2] - 0.25) < 1e-6 for p in pts), pts
xs = [p[0] for p in pts]
assert abs(xs[0] + 0.8) < 1e-6 and abs(xs[-1] - 0.8) < 1e-6, xs
markers = sorted((o for o in bpy.data.objects
                  if o.name.startswith("AMVFX_Subject_")),
                 key=lambda o: o.name)
assert len(markers) == props.subject_path_steps, \
    [o.name for o in markers]
assert all(o.type == "EMPTY" for o in markers)
# every marker sits on the curve and faces the direction of travel:
# rotation_quaternion @ (0,0,-1) is the travel direction (+X for a walk)
for o, p in zip(markers, pts):
    assert all(abs(a - b) < 1e-6
               for a, b in zip(o.location, p)), (o.name, o.location, p)
    d = o.rotation_quaternion @ mathutils.Vector((0.0, 0.0, -1.0))
    assert all(abs(a - b) < 1e-6
               for a, b in zip(d, (1.0, 0.0, 0.0))), (o.name, d)
# rise: vertical climb at centre, markers face +Y
props.subject_path_type = "RISE"
res = bpy.ops.amvfx.add_subject_path()
assert "FINISHED" in res, res
subj = bpy.data.objects["AMVFX_SubjectPath"]
pts = [tuple(p.co[:3]) for p in subj.data.splines[0].points]
assert all(abs(p[0]) < 1e-6 and abs(p[2] - 0.25) < 1e-6 for p in pts), pts
ys = [p[1] for p in pts]
assert abs(ys[0] + 0.8) < 1e-6 and abs(ys[-1] - 0.8) < 1e-6, ys
markers = sorted((o for o in bpy.data.objects
                  if o.name.startswith("AMVFX_Subject_")),
                 key=lambda o: o.name)
for o in markers:
    d = o.rotation_quaternion @ mathutils.Vector((0.0, 0.0, -1.0))
    assert all(abs(a - b) < 1e-6
               for a, b in zip(d, (0.0, 1.0, 0.0))), (o.name, d)
# circle: cyclic spline, constant radius, no duplicated closing point
props.subject_path_type = "CIRCLE"
res = bpy.ops.amvfx.add_subject_path()
assert "FINISHED" in res, res
subj = bpy.data.objects["AMVFX_SubjectPath"]
spline = subj.data.splines[0]
assert spline.use_cyclic_u is True, "circle must be cyclic"
pts = [tuple(p.co[:3]) for p in spline.points]
radii = [math.sqrt(p[0] ** 2 + p[1] ** 2) for p in pts]
assert all(abs(r - 0.8) < 1e-6 for r in radii), radii
assert len({(round(p[0], 6), round(p[1], 6)) for p in pts}) == len(pts), \
    "circle points must not repeat"
markers = sorted((o for o in bpy.data.objects
                  if o.name.startswith("AMVFX_Subject_")),
                 key=lambda o: o.name)
# the last marker wraps to the first point: its -Z is the chord
# toward points[0], not the previous segment's direction
last = markers[-1]
d = last.rotation_quaternion @ mathutils.Vector((0.0, 0.0, -1.0))
exp = tuple((pts[0][i] - pts[-1][i]) for i in range(3))
n = math.sqrt(sum(v * v for v in exp))
exp = tuple(v / n for v in exp)
assert all(abs(a - b) < 1e-6 for a, b in zip(d, exp)), (last.name, d)
# re-running reuses the path (no duplicates)
res = bpy.ops.amvfx.add_subject_path()
assert "FINISHED" in res, res
assert len([o for o in bpy.data.objects
            if o.name == "AMVFX_SubjectPath"]) == 1
assert len([o for o in bpy.data.objects
            if o.name.startswith("AMVFX_Subject_")]) == \
    props.subject_path_steps
print("SUBJECT PATH: walk/rise/circle verified, markers face travel")

# ---- motion-path start distance after camera animation (v0.10.0) --------
# Regression: Animate Camera zeroes the camera location (Follow Path
# offset rule), and Add Motion Path used to fall back to 3.0 then —
# rebuilding the move from a different distance than the one just
# animated. The existing curve is the TRUCK path from the animation
# section; its greatest Z is the framing distance the camera was
# built at. Re-adding a dolly-in path must start from that distance.
path_obj = bpy.data.objects["AMVFX_MotionPath"]
old_max_z = max(float(p.co[2])
                for p in path_obj.data.splines[0].points)
assert tuple(cam.location) == (0.0, 0.0, 0.0), cam.location
props.path_type = "DOLLY_IN"
props.path_length = 1.5
res = bpy.ops.amvfx.add_motion_path()
assert "FINISHED" in res, res
curve = bpy.data.objects["AMVFX_MotionPath"]
pts = [tuple(p.co[:3]) for p in curve.data.splines[0].points]
assert abs(pts[0][2] - old_max_z) < 1e-6, (pts[0][2], old_max_z)
print("MOTION PATH START: preserved", round(old_max_z, 3),
      "after camera animation (not reset to 3.0)")

# ---- re-adding the camera after animating it (v0.13.0) -------------------
# Regression: Add Camera from Plate used to leave the camera's Follow
# Path + Locked Track constraints in place, so the static placement
# was treated as an offset from the curve and the camera ended up
# shifted off it. Re-adding now clears the animation: the camera
# sits back at its framing distance (the dolly-in start above),
# unanimated — then re-animate so the saved file keeps the move.
res = bpy.ops.amvfx.add_camera()
assert "FINISHED" in res, res
assert cam.constraints.get("AMVFX_FollowPath") is None
assert cam.constraints.get("AMVFX_AimPlate") is None
assert tuple(cam.location) == (0.0, 0.0, pts[0][2]), cam.location
res = bpy.ops.amvfx.animate_camera_on_path()
assert "FINISHED" in res, res
assert tuple(cam.location) == (0.0, 0.0, 0.0)
print("CAMERA RE-ADD: stale path animation cleared, camera back at "
      "framing distance, then re-animated")

# ---- animate subject on path (v0.11.0) ------------------------------------
# The subject path still holds the CIRCLE path from the subject-path
# section above (the regression section only rebuilt the motion path).
props.subject_frames = 48
props.subject_start_frame = 1
res = bpy.ops.amvfx.animate_subject_on_path()
assert "FINISHED" in res, res
marker = bpy.data.objects["AMVFX_Subject_00"]
follow = marker.constraints.get("AMVFX_FollowPath")
assert follow is not None and follow.type == "FOLLOW_PATH"
assert follow.target == bpy.data.objects["AMVFX_SubjectPath"]
assert follow.use_curve_follow is True
# the marker's own location is zeroed and its rotation cleared:
# Follow Path treats location as an offset from the path, and with
# Follow Curve the Y axis aligns with the curve direction only from
# the marker's rest state (Blender manual)
assert tuple(marker.location) == (0.0, 0.0, 0.0)
assert tuple(marker.rotation_quaternion) == (1.0, 0.0, 0.0, 0.0)
subj_curve = bpy.data.objects["AMVFX_SubjectPath"].data
assert subj_curve.use_path is True
assert subj_curve.path_duration == 48
# keyframed evaluation time: 0 at frame 1, 48 at frame 48, LINEAR
fc = None
for f in subj_curve.animation_data.action.fcurves:
    if f.data_path == "eval_time":
        fc = f
assert fc is not None, "no eval_time F-curve on subject path"
pts = sorted((kp.co.x, kp.co.y) for kp in fc.keyframe_points)
assert pts == [(1.0, 0.0), (48.0, 48.0)], pts
assert all(kp.interpolation == "LINEAR" for kp in fc.keyframe_points)
# the other markers are untouched blocking reference — still on the
# path, still facing travel, none of them zeroed
others = sorted((o for o in bpy.data.objects
                 if o.name.startswith("AMVFX_Subject_")
                 and o.name != "AMVFX_Subject_00"),
                key=lambda o: o.name)
assert len(others) == props.subject_path_steps - 1
assert all(tuple(o.location) != (0.0, 0.0, 0.0) for o in others), \
    [o.name for o in others]
# re-running replaces the constraint (no duplicates) and re-keys
res = bpy.ops.amvfx.animate_subject_on_path()
assert "FINISHED" in res, res
assert len([c for c in marker.constraints
            if c.type == "FOLLOW_PATH"]) == 1
assert len([f for f in subj_curve.animation_data.action.fcurves
            if f.data_path == "eval_time"]) == 1
# a missing path is refused, not half-applied; rebuild and re-animate
# so the saved file is complete
bpy.data.objects.remove(bpy.data.objects["AMVFX_SubjectPath"],
                        do_unlink=True)
res = bpy.ops.amvfx.animate_subject_on_path()
assert "CANCELLED" in res, res
props.subject_path_type = "WALK"
res = bpy.ops.amvfx.add_subject_path()
assert "FINISHED" in res, res
res = bpy.ops.amvfx.animate_subject_on_path()
assert "FINISHED" in res, res
print("SUBJECT ANIMATION: Follow Path (curve-follow on) + eval_time "
      "0->48 over frames 1-48 (LINEAR), marker 00 travels, others stay")

# ---- path rebuild under a live animation (v0.12.0) ---------------------
# Rebuilding a path used to strand the animation: the Follow Path
# constraint was left pointing at a deleted curve (camera) or died
# with the deleted marker (subject). Rebuild both paths while their
# moves are live — each move must survive on the new curve, with the
# same frame count and start frame.
props.path_type = "TRUCK"
props.path_length = 1.5
res = bpy.ops.amvfx.add_motion_path()
assert "FINISHED" in res, res
cam = bpy.data.objects["AMVFX_Camera"]
follow = cam.constraints.get("AMVFX_FollowPath")
assert follow is not None and follow.type == "FOLLOW_PATH"
assert follow.target == bpy.data.objects["AMVFX_MotionPath"]
new_curve = bpy.data.objects["AMVFX_MotionPath"].data
assert new_curve.use_path is True
assert new_curve.path_duration == 48
fc = None
for f in new_curve.animation_data.action.fcurves:
    if f.data_path == "eval_time":
        fc = f
assert fc is not None, "camera move lost on motion-path rebuild"
pts = sorted((kp.co.x, kp.co.y) for kp in fc.keyframe_points)
assert pts == [(1.0, 0.0), (48.0, 48.0)], pts
assert all(kp.interpolation == "LINEAR" for kp in fc.keyframe_points)
print("MOTION PATH REBUILD: camera animation survived (re-pointed + "
      "re-keyed on the new curve)")

props.subject_path_type = "RISE"
res = bpy.ops.amvfx.add_subject_path()
assert "FINISHED" in res, res
marker = bpy.data.objects["AMVFX_Subject_00"]
follow = marker.constraints.get("AMVFX_FollowPath")
assert follow is not None and follow.type == "FOLLOW_PATH"
assert follow.target == bpy.data.objects["AMVFX_SubjectPath"]
assert follow.use_curve_follow is True
assert tuple(marker.location) == (0.0, 0.0, 0.0)
assert tuple(marker.rotation_quaternion) == (1.0, 0.0, 0.0, 0.0)
new_subj = bpy.data.objects["AMVFX_SubjectPath"].data
assert new_subj.use_path is True
assert new_subj.path_duration == 48
fc = None
for f in new_subj.animation_data.action.fcurves:
    if f.data_path == "eval_time":
        fc = f
assert fc is not None, "subject move lost on subject-path rebuild"
pts = sorted((kp.co.x, kp.co.y) for kp in fc.keyframe_points)
assert pts == [(1.0, 0.0), (48.0, 48.0)], pts
assert all(kp.interpolation == "LINEAR" for kp in fc.keyframe_points)
# the other markers are fresh blocking reference on the new path —
# still on the curve, none of them zeroed
others = sorted((o for o in bpy.data.objects
                 if o.name.startswith("AMVFX_Subject_")
                 and o.name != "AMVFX_Subject_00"),
                key=lambda o: o.name)
assert len(others) == props.subject_path_steps - 1
assert all(tuple(o.location) != (0.0, 0.0, 0.0) for o in others), \
    [o.name for o in others]
print("SUBJECT PATH REBUILD: marker 00 animation survived (re-made "
      "on the new marker, re-keyed on the new curve)")

# ---- animate key light on arc (v0.12.0) ----------------------------------
props.light_azimuth = 315.0
props.light_elevation = 45.0
props.light_strength = 3.0
props.light_arc = 60.0
props.light_frames = 48
props.light_start_frame = 1
res = bpy.ops.amvfx.animate_key_light_on_arc()
assert "FINISHED" in res, res
light = bpy.data.objects["AMVFX_KeyLight"]
follow = light.constraints.get("AMVFX_FollowPath")
assert follow is not None and follow.type == "FOLLOW_PATH"
assert follow.target == bpy.data.objects["AMVFX_LightPath"]
assert follow.use_curve_follow is False
aim = light.constraints.get("AMVFX_AimPlate")
assert aim is not None and aim.type == "DAMPED_TRACK"
assert aim.target == bpy.data.objects["AMVFX_PlateTarget"]
assert aim.track_axis == "TRACK_NEGATIVE_Z"
# the light's own location is zeroed: Follow Path treats it as an
# offset from the position on the curve
assert tuple(light.location) == (0.0, 0.0, 0.0)
arc = bpy.data.objects.get("AMVFX_LightPath")
assert arc is not None and arc.type == "CURVE", "no AMVFX_LightPath"
spline = arc.data.splines[0]
assert spline.type == "POLY", spline.type
assert len(spline.points) == 6, len(spline.points)
pts = [tuple(p.co[:3]) for p in spline.points]
# arc at elevation 45, radius 5, centred on az 315: constant radius,
# constant height, sweeping right-to-left (X falls along the move)
radii = [math.sqrt(sum(v * v for v in p)) for p in pts]
assert all(abs(r - 5.0) < 1e-6 for r in radii), radii
assert all(abs(p[1] - 5.0 * math.sin(math.radians(45.0))) < 1e-6
           for p in pts), pts
assert all(pts[i][0] > pts[i + 1][0] for i in range(len(pts) - 1)), pts
# step empties sit on the curve and aim at the plate centre
empties = sorted((o for o in bpy.data.objects
                  if o.name.startswith("AMVFX_LightArc_")),
                 key=lambda o: o.name)
assert len(empties) == 6, [o.name for o in empties]
for o, p in zip(empties, pts):
    assert all(abs(a - b) < 1e-6
               for a, b in zip(o.location, p)), (o.name, o.location, p)
    d = o.rotation_quaternion @ mathutils.Vector((0.0, 0.0, -1.0))
    exp = tuple(-v / math.sqrt(sum(v * v for v in p)) for v in p)
    assert all(abs(a - b) < 1e-6 for a, b in zip(d, exp)), (o.name, d)
# keyframed evaluation time: 0 at frame 1, 48 at frame 48, LINEAR
assert arc.data.use_path is True
assert arc.data.path_duration == 48
fc = None
for f in arc.data.animation_data.action.fcurves:
    if f.data_path == "eval_time":
        fc = f
assert fc is not None, "no eval_time F-curve on light arc"
pts = sorted((kp.co.x, kp.co.y) for kp in fc.keyframe_points)
assert pts == [(1.0, 0.0), (48.0, 48.0)], pts
assert all(kp.interpolation == "LINEAR" for kp in fc.keyframe_points)
# re-running replaces the constraints (no duplicates) and re-keys
res = bpy.ops.amvfx.animate_key_light_on_arc()
assert "FINISHED" in res, res
assert len([c for c in light.constraints
            if c.type == "FOLLOW_PATH"]) == 1
assert len([c for c in light.constraints
            if c.type == "DAMPED_TRACK"]) == 1
# the arc curve is rebuilt on re-run, so re-fetch it (the old object
# was deleted with the old curve)
arc = bpy.data.objects["AMVFX_LightPath"]
assert len([f for f in arc.data.animation_data.action.fcurves
            if f.data_path == "eval_time"]) == 1
assert len([o for o in bpy.data.objects
            if o.name.startswith("AMVFX_LightArc_")]) == 6
# re-adding the key light after animating it (v0.13.0): the static
# placement used to keep the Follow Path + Damped Track constraints,
# so the panel position was treated as an offset from the arc and
# the light ended up shifted off it. Re-adding now clears the
# animation: the light sits back at the panel position (az 315, el
# 45, radius 5), unanimated — then re-animate below so the saved
# file keeps the move.
res = bpy.ops.amvfx.add_key_light()
assert "FINISHED" in res, res
assert light.constraints.get("AMVFX_FollowPath") is None
assert light.constraints.get("AMVFX_AimPlate") is None
exp_pos = tuple(-5.0 * v for v in
                (0.5, -math.sqrt(2.0) / 2.0, -0.5))
assert all(abs(a - b) < 1e-6
           for a, b in zip(light.location, exp_pos)), light.location
res = bpy.ops.amvfx.animate_key_light_on_arc()
assert "FINISHED" in res, res
assert tuple(light.location) == (0.0, 0.0, 0.0)
print("KEY LIGHT RE-ADD: stale arc animation cleared, light back at "
      "the panel position, then re-animated")
# a missing key light is refused, not half-applied; rebuild and
# re-animate so the saved file is complete
bpy.data.objects.remove(bpy.data.objects["AMVFX_KeyLight"],
                        do_unlink=True)
res = bpy.ops.amvfx.animate_key_light_on_arc()
assert "CANCELLED" in res, res
res = bpy.ops.amvfx.add_key_light()
assert "FINISHED" in res, res
res = bpy.ops.amvfx.animate_key_light_on_arc()
assert "FINISHED" in res, res
print("KEY LIGHT ANIMATION: Follow Path + Damped Track, eval_time "
      "0->48 over frames 1-48 (LINEAR), light sweeps a 60 deg arc")

# ---- fill light + direction arrow (v0.13.0) ------------------------------
# The second half of the three-point rig: az 45 (camera-right,
# opposite the 315 key), el 30 (lower than the key), strength 1.5
# (half the key's 3.0 — the 2:1 key:fill ratio).
props.fill_azimuth = 45.0
props.fill_elevation = 30.0
props.fill_strength = 1.5
res = bpy.ops.amvfx.add_fill_light()
assert "FINISHED" in res, res
fill = bpy.data.objects.get("AMVFX_FillLight")
assert fill is not None and fill.type == "LIGHT", "no AMVFX_FillLight"
assert fill.data.type == "SUN", fill.data.type
assert abs(fill.data.energy - 1.5) < 1e-6, fill.data.energy
# a Sun shines along its local -Z: rotation_quaternion @ (0,0,-1) must
# be the travel direction for az 45, el 30 ->
# (-sin45*cos30, -sin30, -cos45*cos30)
exp = (-math.sin(math.radians(45.0)) * math.cos(math.radians(30.0)),
       -0.5,
       -math.cos(math.radians(45.0)) * math.cos(math.radians(30.0)))
d = fill.rotation_quaternion @ mathutils.Vector((0.0, 0.0, -1.0))
assert all(abs(a - b) < 1e-6 for a, b in zip(d, exp)), d
# the light sits out on the fill side (position = -direction * 5)
assert all(abs(a - b) < 1e-6
           for a, b in zip(fill.location, tuple(-5.0 * v for v in exp))), \
    fill.location
arrow = bpy.data.objects.get("AMVFX_FillArrow")
assert arrow is not None and arrow.type == "MESH", "no AMVFX_FillArrow"
assert arrow.data.materials \
    and arrow.data.materials[0].name == "AMVFX_FillArrow"
# the fill arrow is cool blue, not the key arrow's yellow — the two
# lights read apart in the viewport
bsdf = arrow.data.materials[0].node_tree.nodes.get("Principled BSDF")
assert bsdf is not None
assert tuple(bsdf.inputs["Base Color"].default_value) == \
    (0.35, 0.6, 1.0, 1.0), bsdf.inputs["Base Color"].default_value
# cone apex is +Z: rotation_quaternion @ (0,0,1) is the travel direction
apex = arrow.rotation_quaternion @ mathutils.Vector((0.0, 0.0, 1.0))
assert all(abs(a - b) < 1e-6 for a, b in zip(apex, exp)), apex
# re-running reuses both objects (no duplicates)
res = bpy.ops.amvfx.add_fill_light()
assert "FINISHED" in res, res
assert len([o for o in bpy.data.objects
            if o.name == "AMVFX_FillLight"]) == 1
assert len([o for o in bpy.data.objects
            if o.name == "AMVFX_FillArrow"]) == 1
# changing the props re-aims the same light: az 90, el 30 -> travel
# direction (-cos30, -sin30, 0), same as the key at those angles
props.fill_azimuth = 90.0
props.fill_elevation = 30.0
res = bpy.ops.amvfx.add_fill_light()
assert "FINISHED" in res, res
exp2 = (-math.cos(math.radians(30.0)), -0.5, 0.0)
d2 = fill.rotation_quaternion @ mathutils.Vector((0.0, 0.0, -1.0))
assert all(abs(a - b) < 1e-6 for a, b in zip(d2, exp2)), d2
print("FILL LIGHT:", fill.name, "| dir =",
      tuple(round(v, 3) for v in d2), "| arrow =", arrow.name)

# ---- animate fill light on arc (v0.13.0) ---------------------------------
props.fill_azimuth = 45.0
props.fill_elevation = 30.0
props.fill_strength = 1.5
props.fill_arc = 60.0
props.fill_frames = 48
props.fill_start_frame = 1
res = bpy.ops.amvfx.animate_fill_light_on_arc()
assert "FINISHED" in res, res
fill = bpy.data.objects["AMVFX_FillLight"]
follow = fill.constraints.get("AMVFX_FollowPath")
assert follow is not None and follow.type == "FOLLOW_PATH"
assert follow.target == bpy.data.objects["AMVFX_FillPath"]
assert follow.use_curve_follow is False
aim = fill.constraints.get("AMVFX_AimPlate")
assert aim is not None and aim.type == "DAMPED_TRACK"
assert aim.target == bpy.data.objects["AMVFX_PlateTarget"]
assert aim.track_axis == "TRACK_NEGATIVE_Z"
# the light's own location is zeroed: Follow Path treats it as an
# offset from the position on the curve
assert tuple(fill.location) == (0.0, 0.0, 0.0)
arc = bpy.data.objects.get("AMVFX_FillPath")
assert arc is not None and arc.type == "CURVE", "no AMVFX_FillPath"
spline = arc.data.splines[0]
assert spline.type == "POLY", spline.type
assert len(spline.points) == 6, len(spline.points)
pts = [tuple(p.co[:3]) for p in spline.points]
# arc at elevation 30, radius 5, centred on az 45: constant radius,
# constant height, sweeping left-to-right (X rises along the move —
# the opposite direction to the key's arc)
radii = [math.sqrt(sum(v * v for v in p)) for p in pts]
assert all(abs(r - 5.0) < 1e-6 for r in radii), radii
assert all(abs(p[1] - 5.0 * math.sin(math.radians(30.0))) < 1e-6
           for p in pts), pts
assert all(pts[i][0] < pts[i + 1][0] for i in range(len(pts) - 1)), pts
# step empties sit on the curve and aim at the plate centre
empties = sorted((o for o in bpy.data.objects
                  if o.name.startswith("AMVFX_FillArc_")),
                 key=lambda o: o.name)
assert len(empties) == 6, [o.name for o in empties]
for o, p in zip(empties, pts):
    assert all(abs(a - b) < 1e-6
               for a, b in zip(o.location, p)), (o.name, o.location, p)
    d = o.rotation_quaternion @ mathutils.Vector((0.0, 0.0, -1.0))
    exp = tuple(-v / math.sqrt(sum(v * v for v in p)) for v in p)
    assert all(abs(a - b) < 1e-6 for a, b in zip(d, exp)), (o.name, d)
# keyframed evaluation time: 0 at frame 1, 48 at frame 48, LINEAR
assert arc.data.use_path is True
assert arc.data.path_duration == 48
fc = None
for f in arc.data.animation_data.action.fcurves:
    if f.data_path == "eval_time":
        fc = f
assert fc is not None, "no eval_time F-curve on fill arc"
pts = sorted((kp.co.x, kp.co.y) for kp in fc.keyframe_points)
assert pts == [(1.0, 0.0), (48.0, 48.0)], pts
assert all(kp.interpolation == "LINEAR" for kp in fc.keyframe_points)
# re-running replaces the constraints (no duplicates) and re-keys
res = bpy.ops.amvfx.animate_fill_light_on_arc()
assert "FINISHED" in res, res
assert len([c for c in fill.constraints
            if c.type == "FOLLOW_PATH"]) == 1
assert len([c for c in fill.constraints
            if c.type == "DAMPED_TRACK"]) == 1
# the arc curve is rebuilt on re-run, so re-fetch it (the old object
# was deleted with the old curve)
arc = bpy.data.objects["AMVFX_FillPath"]
assert len([f for f in arc.data.animation_data.action.fcurves
            if f.data_path == "eval_time"]) == 1
assert len([o for o in bpy.data.objects
            if o.name.startswith("AMVFX_FillArc_")]) == 6
# re-adding the fill light after animating it (v0.13.0): the static
# placement used to keep the Follow Path + Damped Track constraints,
# so the panel position was treated as an offset from the arc. It
# now clears the animation and sits back at the panel position
# (az 45, el 30, radius 5) — then re-animate so the saved file
# keeps the move.
res = bpy.ops.amvfx.add_fill_light()
assert "FINISHED" in res, res
assert fill.constraints.get("AMVFX_FollowPath") is None
assert fill.constraints.get("AMVFX_AimPlate") is None
# panel position for az 45, el 30 at radius 5 (exp was reused for the
# empty aims above, so recompute it here)
exp_pos = (5.0 * math.sin(math.radians(45.0))
           * math.cos(math.radians(30.0)),
           5.0 * 0.5,
           5.0 * math.cos(math.radians(45.0))
           * math.cos(math.radians(30.0)))
assert all(abs(a - b) < 1e-6
           for a, b in zip(fill.location, exp_pos)), fill.location
res = bpy.ops.amvfx.animate_fill_light_on_arc()
assert "FINISHED" in res, res
assert tuple(fill.location) == (0.0, 0.0, 0.0)
# a missing fill light is refused, not half-applied; rebuild and
# re-animate so the saved file is complete
bpy.data.objects.remove(bpy.data.objects["AMVFX_FillLight"],
                        do_unlink=True)
res = bpy.ops.amvfx.animate_fill_light_on_arc()
assert "CANCELLED" in res, res
res = bpy.ops.amvfx.add_fill_light()
assert "FINISHED" in res, res
res = bpy.ops.amvfx.animate_fill_light_on_arc()
assert "FINISHED" in res, res
print("FILL LIGHT ANIMATION: Follow Path + Damped Track, eval_time "
      "0->48 over frames 1-48 (LINEAR), fill sweeps a 60 deg arc "
      "the other way to the key")

# ---- rim light + direction arrow (v0.14.0) -------------------------------
# The third light of the three-point rig: az 225 (back-left, same
# side as the 315 key, ~45 deg behind the subject), el 45 (above
# head height), strength 1.5 (half the key's 3.0).
props.rim_azimuth = 225.0
props.rim_elevation = 45.0
props.rim_strength = 1.5
res = bpy.ops.amvfx.add_rim_light()
assert "FINISHED" in res, res
rim = bpy.data.objects.get("AMVFX_RimLight")
assert rim is not None and rim.type == "LIGHT", "no AMVFX_RimLight"
assert rim.data.type == "SUN", rim.data.type
assert abs(rim.data.energy - 1.5) < 1e-6, rim.data.energy
# a Sun shines along its local -Z: rotation_quaternion @ (0,0,-1) must
# be the travel direction for az 225, el 45 ->
# (-sin225*cos45, -sin45, -cos225*cos45) = (0.5, -0.707, 0.5):
# shining forward-right and DOWN at the plate from behind-left.
exp = (-math.sin(math.radians(225.0)) * math.cos(math.radians(45.0)),
       -math.sin(math.radians(45.0)),
       -math.cos(math.radians(225.0)) * math.cos(math.radians(45.0)))
d = rim.rotation_quaternion @ mathutils.Vector((0.0, 0.0, -1.0))
assert all(abs(a - b) < 1e-6 for a, b in zip(d, exp)), d
# the light sits out behind the subject (position = -direction * 5):
# negative Z (behind the plate), positive Y (above head height)
assert all(abs(a - b) < 1e-6
           for a, b in zip(rim.location, tuple(-5.0 * v for v in exp))), \
    rim.location
assert rim.location[2] < 0.0, rim.location
assert rim.location[1] > 0.0, rim.location
arrow = bpy.data.objects.get("AMVFX_RimArrow")
assert arrow is not None and arrow.type == "MESH", "no AMVFX_RimArrow"
assert arrow.data.materials \
    and arrow.data.materials[0].name == "AMVFX_RimArrow"
# the rim arrow is warm orange, not the key arrow's yellow or the
# fill arrow's cool blue — the three lights read apart
bsdf = arrow.data.materials[0].node_tree.nodes.get("Principled BSDF")
assert bsdf is not None
assert tuple(bsdf.inputs["Base Color"].default_value) == \
    (1.0, 0.55, 0.2, 1.0), bsdf.inputs["Base Color"].default_value
# cone apex is +Z: rotation_quaternion @ (0,0,1) is the travel direction
apex = arrow.rotation_quaternion @ mathutils.Vector((0.0, 0.0, 1.0))
assert all(abs(a - b) < 1e-6 for a, b in zip(apex, exp)), apex
# re-running reuses both objects (no duplicates)
res = bpy.ops.amvfx.add_rim_light()
assert "FINISHED" in res, res
assert len([o for o in bpy.data.objects
            if o.name == "AMVFX_RimLight"]) == 1
assert len([o for o in bpy.data.objects
            if o.name == "AMVFX_RimArrow"]) == 1
# changing the props re-aims the same light: az 180, el 45 -> travel
# direction (0, -sin45, +cos45) — straight from behind, above
props.rim_azimuth = 180.0
props.rim_elevation = 45.0
res = bpy.ops.amvfx.add_rim_light()
assert "FINISHED" in res, res
exp2 = (0.0, -math.sin(math.radians(45.0)),
        math.cos(math.radians(45.0)))
d2 = rim.rotation_quaternion @ mathutils.Vector((0.0, 0.0, -1.0))
assert all(abs(a - b) < 1e-6 for a, b in zip(d2, exp2)), d2
print("RIM LIGHT:", rim.name, "| dir =",
      tuple(round(v, 3) for v in d2), "| arrow =", arrow.name)

# ---- animate rim light on arc (v0.14.0) ----------------------------------
props.rim_azimuth = 225.0
props.rim_elevation = 45.0
props.rim_strength = 1.5
props.rim_arc = 60.0
props.rim_frames = 48
props.rim_start_frame = 1
res = bpy.ops.amvfx.animate_rim_light_on_arc()
assert "FINISHED" in res, res
rim = bpy.data.objects["AMVFX_RimLight"]
follow = rim.constraints.get("AMVFX_FollowPath")
assert follow is not None and follow.type == "FOLLOW_PATH"
assert follow.target == bpy.data.objects["AMVFX_RimPath"]
assert follow.use_curve_follow is False
aim = rim.constraints.get("AMVFX_AimPlate")
assert aim is not None and aim.type == "DAMPED_TRACK"
assert aim.target == bpy.data.objects["AMVFX_PlateTarget"]
assert aim.track_axis == "TRACK_NEGATIVE_Z"
# the light's own location is zeroed: Follow Path treats it as an
# offset from the position on the curve
assert tuple(rim.location) == (0.0, 0.0, 0.0)
arc = bpy.data.objects.get("AMVFX_RimPath")
assert arc is not None and arc.type == "CURVE", "no AMVFX_RimPath"
spline = arc.data.splines[0]
assert spline.type == "POLY", spline.type
assert len(spline.points) == 6, len(spline.points)
pts = [tuple(p.co[:3]) for p in spline.points]
# arc at elevation 45, radius 5, centred on az 225: constant radius,
# constant height, all behind the plate (z < 0), sweeping WITH the
# key (right-to-left: az 255 -> 195, crossing behind the subject)
radii = [math.sqrt(sum(v * v for v in p)) for p in pts]
assert all(abs(r - 5.0) < 1e-6 for r in radii), radii
assert all(abs(p[1] - 5.0 * math.sin(math.radians(45.0))) < 1e-6
           for p in pts), pts
assert all(p[2] < 0.0 for p in pts), pts
azs = [math.degrees(math.atan2(p[0], p[2])) % 360.0 for p in pts]
assert abs(azs[0] - 255.0) < 1e-6, azs
assert abs(azs[-1] - 195.0) < 1e-6, azs
# step empties sit on the curve and aim at the plate centre
empties = sorted((o for o in bpy.data.objects
                  if o.name.startswith("AMVFX_RimArc_")),
                 key=lambda o: o.name)
assert len(empties) == 6, [o.name for o in empties]
for o, p in zip(empties, pts):
    assert all(abs(a - b) < 1e-6
               for a, b in zip(o.location, p)), (o.name, o.location, p)
    d = o.rotation_quaternion @ mathutils.Vector((0.0, 0.0, -1.0))
    exp = tuple(-v / math.sqrt(sum(v * v for v in p)) for v in p)
    assert all(abs(a - b) < 1e-6 for a, b in zip(d, exp)), (o.name, d)
# keyframed evaluation time: 0 at frame 1, 48 at frame 48, LINEAR
assert arc.data.use_path is True
assert arc.data.path_duration == 48
fc = None
for f in arc.data.animation_data.action.fcurves:
    if f.data_path == "eval_time":
        fc = f
assert fc is not None, "no eval_time F-curve on rim arc"
pts = sorted((kp.co.x, kp.co.y) for kp in fc.keyframe_points)
assert pts == [(1.0, 0.0), (48.0, 48.0)], pts
assert all(kp.interpolation == "LINEAR" for kp in fc.keyframe_points)
# re-running replaces the constraints (no duplicates) and re-keys
res = bpy.ops.amvfx.animate_rim_light_on_arc()
assert "FINISHED" in res, res
assert len([c for c in rim.constraints
            if c.type == "FOLLOW_PATH"]) == 1
assert len([c for c in rim.constraints
            if c.type == "DAMPED_TRACK"]) == 1
# the arc curve is rebuilt on re-run, so re-fetch it (the old object
# was deleted with the old curve)
arc = bpy.data.objects["AMVFX_RimPath"]
assert len([f for f in arc.data.animation_data.action.fcurves
            if f.data_path == "eval_time"]) == 1
assert len([o for o in bpy.data.objects
            if o.name.startswith("AMVFX_RimArc_")]) == 6
# re-adding the rim light after animating it (v0.14.0): the static
# placement used to keep the Follow Path + Damped Track constraints,
# so the panel position was treated as an offset from the arc. It
# now clears the animation and sits back at the panel position
# (az 225, el 45, radius 5) — then re-animate so the saved file
# keeps the move.
res = bpy.ops.amvfx.add_rim_light()
assert "FINISHED" in res, res
assert rim.constraints.get("AMVFX_FollowPath") is None
assert rim.constraints.get("AMVFX_AimPlate") is None
# panel position for az 225, el 45 at radius 5
exp_pos = (5.0 * math.sin(math.radians(225.0))
           * math.cos(math.radians(45.0)),
           5.0 * math.sin(math.radians(45.0)),
           5.0 * math.cos(math.radians(225.0))
           * math.cos(math.radians(45.0)))
assert all(abs(a - b) < 1e-6
           for a, b in zip(rim.location, exp_pos)), rim.location
res = bpy.ops.amvfx.animate_rim_light_on_arc()
assert "FINISHED" in res, res
assert tuple(rim.location) == (0.0, 0.0, 0.0)
# a missing rim light is refused, not half-applied; rebuild and
# re-animate so the saved file is complete
bpy.data.objects.remove(bpy.data.objects["AMVFX_RimLight"],
                        do_unlink=True)
res = bpy.ops.amvfx.animate_rim_light_on_arc()
assert "CANCELLED" in res, res
res = bpy.ops.amvfx.add_rim_light()
assert "FINISHED" in res, res
res = bpy.ops.amvfx.animate_rim_light_on_arc()
assert "FINISHED" in res, res
print("RIM LIGHT ANIMATION: Follow Path + Damped Track, eval_time "
      "0->48 over frames 1-48 (LINEAR), rim sweeps a 60 deg arc "
      "with the key")

# ---- background light + direction arrow (v0.15.0) -------------------------
# The fourth light of the four-point rig: az 0 (straight in front,
# camera side), el 20 (low, near floor level — a wash, not a key),
# strength 1.0 (a third of the key's 3.0). A Sun's position does not
# affect the render, only its direction — the backdrop the camera
# sees is lit by light travelling toward it (-Z), so the wash sits
# low in front of the plate, aimed at the backdrop behind the
# subject (a light behind the plate would light only the backs of
# the depth layers, which the camera never sees).
props.bg_azimuth = 0.0
props.bg_elevation = 20.0
props.bg_strength = 1.0
res = bpy.ops.amvfx.add_background_light()
assert "FINISHED" in res, res
bg = bpy.data.objects.get("AMVFX_BgLight")
assert bg is not None and bg.type == "LIGHT", "no AMVFX_BgLight"
assert bg.data.type == "SUN", bg.data.type
assert abs(bg.data.energy - 1.0) < 1e-6, bg.data.energy
# a Sun shines along its local -Z: rotation_quaternion @ (0,0,-1) must
# be the travel direction for az 0, el 20 ->
# (0, -sin20, -cos20): shining toward the plate and DOWN at it from
# low in front.
exp = (0.0, -math.sin(math.radians(20.0)),
       -math.cos(math.radians(20.0)))
d = bg.rotation_quaternion @ mathutils.Vector((0.0, 0.0, -1.0))
assert all(abs(a - b) < 1e-6 for a, b in zip(d, exp)), d
# the light sits low in front of the plate (position = -direction * 5):
# positive Z (camera side), low positive Y (near floor level)
assert all(abs(a - b) < 1e-6
           for a, b in zip(bg.location, tuple(-5.0 * v for v in exp))), \
    bg.location
assert bg.location[2] > 0.0, bg.location
assert bg.location[1] > 0.0, bg.location
assert bg.location[1] < 2.5, bg.location  # low: el 20, not the key's 45
arrow = bpy.data.objects.get("AMVFX_BgArrow")
assert arrow is not None and arrow.type == "MESH", "no AMVFX_BgArrow"
assert arrow.data.materials \
    and arrow.data.materials[0].name == "AMVFX_BgArrow"
# the background arrow is green, not the key arrow's yellow, the
# fill arrow's cool blue or the rim arrow's warm orange — the four
# lights read apart
bsdf = arrow.data.materials[0].node_tree.nodes.get("Principled BSDF")
assert bsdf is not None
assert tuple(bsdf.inputs["Base Color"].default_value) == \
    (0.3, 0.85, 0.4, 1.0), bsdf.inputs["Base Color"].default_value
# cone apex is +Z: rotation_quaternion @ (0,0,1) is the travel direction
apex = arrow.rotation_quaternion @ mathutils.Vector((0.0, 0.0, 1.0))
assert all(abs(a - b) < 1e-6 for a, b in zip(apex, exp)), apex
# re-running reuses both objects (no duplicates)
res = bpy.ops.amvfx.add_background_light()
assert "FINISHED" in res, res
assert len([o for o in bpy.data.objects
            if o.name == "AMVFX_BgLight"]) == 1
assert len([o for o in bpy.data.objects
            if o.name == "AMVFX_BgArrow"]) == 1
# changing the props re-aims the same light: az 45, el 20 -> travel
# direction (-sin45*cos20, -sin20, -cos45*cos20)
props.bg_azimuth = 45.0
props.bg_elevation = 20.0
res = bpy.ops.amvfx.add_background_light()
assert "FINISHED" in res, res
exp2 = (-math.sin(math.radians(45.0)) * math.cos(math.radians(20.0)),
        -math.sin(math.radians(20.0)),
        -math.cos(math.radians(45.0)) * math.cos(math.radians(20.0)))
d2 = bg.rotation_quaternion @ mathutils.Vector((0.0, 0.0, -1.0))
assert all(abs(a - b) < 1e-6 for a, b in zip(d2, exp2)), d2
print("BACKGROUND LIGHT:", bg.name, "| dir =",
      tuple(round(v, 3) for v in d2), "| arrow =", arrow.name)

# ---- animate background light on arc (v0.15.0) ---------------------------
props.bg_azimuth = 0.0
props.bg_elevation = 20.0
props.bg_strength = 1.0
props.bg_arc = 60.0
props.bg_frames = 48
props.bg_start_frame = 1
res = bpy.ops.amvfx.animate_background_light_on_arc()
assert "FINISHED" in res, res
bg = bpy.data.objects["AMVFX_BgLight"]
follow = bg.constraints.get("AMVFX_FollowPath")
assert follow is not None and follow.type == "FOLLOW_PATH"
assert follow.target == bpy.data.objects["AMVFX_BgPath"]
assert follow.use_curve_follow is False
aim = bg.constraints.get("AMVFX_AimPlate")
assert aim is not None and aim.type == "DAMPED_TRACK"
assert aim.target == bpy.data.objects["AMVFX_PlateTarget"]
assert aim.track_axis == "TRACK_NEGATIVE_Z"
# the light's own location is zeroed: Follow Path treats it as an
# offset from the position on the curve
assert tuple(bg.location) == (0.0, 0.0, 0.0)
arc = bpy.data.objects.get("AMVFX_BgPath")
assert arc is not None and arc.type == "CURVE", "no AMVFX_BgPath"
spline = arc.data.splines[0]
assert spline.type == "POLY", spline.type
assert len(spline.points) == 6, len(spline.points)
pts = [tuple(p.co[:3]) for p in spline.points]
# arc at elevation 20, radius 5, centred on az 0: constant radius,
# constant low height, all in front of the plate (z > 0), sweeping
# AGAINST the key (left-to-right: az 330 -> 30, crossing the 0/360
# seam) while the fill sweeps the same way
radii = [math.sqrt(sum(v * v for v in p)) for p in pts]
assert all(abs(r - 5.0) < 1e-6 for r in radii), radii
assert all(abs(p[1] - 5.0 * math.sin(math.radians(20.0))) < 1e-6
           for p in pts), pts
assert all(p[2] > 0.0 for p in pts), pts
azs = [math.degrees(math.atan2(p[0], p[2])) % 360.0 for p in pts]
assert abs(azs[0] - 330.0) < 1e-6, azs
assert abs(azs[-1] - 30.0) < 1e-6, azs
# step empties sit on the curve and aim at the plate centre
empties = sorted((o for o in bpy.data.objects
                  if o.name.startswith("AMVFX_BgArc_")),
                 key=lambda o: o.name)
assert len(empties) == 6, [o.name for o in empties]
for o, p in zip(empties, pts):
    assert all(abs(a - b) < 1e-6
               for a, b in zip(o.location, p)), (o.name, o.location, p)
    d = o.rotation_quaternion @ mathutils.Vector((0.0, 0.0, -1.0))
    exp = tuple(-v / math.sqrt(sum(v * v for v in p)) for v in p)
    assert all(abs(a - b) < 1e-6 for a, b in zip(d, exp)), (o.name, d)
# keyframed evaluation time: 0 at frame 1, 48 at frame 48, LINEAR
assert arc.data.use_path is True
assert arc.data.path_duration == 48
fc = None
for f in arc.data.animation_data.action.fcurves:
    if f.data_path == "eval_time":
        fc = f
assert fc is not None, "no eval_time F-curve on background arc"
pts = sorted((kp.co.x, kp.co.y) for kp in fc.keyframe_points)
assert pts == [(1.0, 0.0), (48.0, 48.0)], pts
assert all(kp.interpolation == "LINEAR" for kp in fc.keyframe_points)
# re-running replaces the constraints (no duplicates) and re-keys
res = bpy.ops.amvfx.animate_background_light_on_arc()
assert "FINISHED" in res, res
assert len([c for c in bg.constraints
            if c.type == "FOLLOW_PATH"]) == 1
assert len([c for c in bg.constraints
            if c.type == "DAMPED_TRACK"]) == 1
# the arc curve is rebuilt on re-run, so re-fetch it (the old object
# was deleted with the old curve)
arc = bpy.data.objects["AMVFX_BgPath"]
assert len([f for f in arc.data.animation_data.action.fcurves
            if f.data_path == "eval_time"]) == 1
assert len([o for o in bpy.data.objects
            if o.name.startswith("AMVFX_BgArc_")]) == 6
# re-adding the background light after animating it (v0.15.0): the
# static placement used to keep the Follow Path + Damped Track
# constraints, so the panel position was treated as an offset from
# the arc. It now clears the animation and sits back at the panel
# position (az 0, el 20, radius 5) — then re-animate so the saved
# file keeps the move.
res = bpy.ops.amvfx.add_background_light()
assert "FINISHED" in res, res
assert bg.constraints.get("AMVFX_FollowPath") is None
assert bg.constraints.get("AMVFX_AimPlate") is None
# panel position for az 0, el 20 at radius 5
exp_pos = (0.0,
           5.0 * math.sin(math.radians(20.0)),
           5.0 * math.cos(math.radians(20.0)))
assert all(abs(a - b) < 1e-6
           for a, b in zip(bg.location, exp_pos)), bg.location
res = bpy.ops.amvfx.animate_background_light_on_arc()
assert "FINISHED" in res, res
assert tuple(bg.location) == (0.0, 0.0, 0.0)
# a missing background light is refused, not half-applied; rebuild
# and re-animate so the saved file is complete
bpy.data.objects.remove(bpy.data.objects["AMVFX_BgLight"],
                        do_unlink=True)
res = bpy.ops.amvfx.animate_background_light_on_arc()
assert "CANCELLED" in res, res
res = bpy.ops.amvfx.add_background_light()
assert "FINISHED" in res, res
res = bpy.ops.amvfx.animate_background_light_on_arc()
assert "FINISHED" in res, res
print("BACKGROUND LIGHT ANIMATION: Follow Path + Damped Track, "
      "eval_time 0->48 over frames 1-48 (LINEAR), background sweeps "
      "a 60 deg arc against the key")

# ---- stale arc removal on static re-place (v0.16.0) ----------------------
# Re-placing a static light after animating it used to clear the Follow
# Path + aim constraints but leave the arc curve + step empties orphaned
# in the scene — a dead curve no longer driving anything. All four
# lights now remove their stale arc too. The camera's motion path is
# deliberately NOT covered here: it is a user-built planning object,
# not an animation artifact, so re-adding the camera keeps it.
for add_op, anim_op, path_name, arc_prefix in (
        ("add_key_light", "animate_key_light_on_arc",
         "AMVFX_LightPath", "AMVFX_LightArc_"),
        ("add_fill_light", "animate_fill_light_on_arc",
         "AMVFX_FillPath", "AMVFX_FillArc_"),
        ("add_rim_light", "animate_rim_light_on_arc",
         "AMVFX_RimPath", "AMVFX_RimArc_"),
        ("add_background_light", "animate_background_light_on_arc",
         "AMVFX_BgPath", "AMVFX_BgArc_")):
    res = getattr(bpy.ops.amvfx, anim_op)()
    assert "FINISHED" in res, res
    assert bpy.data.objects.get(path_name) is not None, path_name
    assert len([o for o in bpy.data.objects
                if o.name.startswith(arc_prefix)]) == 6, arc_prefix
    res = getattr(bpy.ops.amvfx, add_op)()
    assert "FINISHED" in res, res
    assert bpy.data.objects.get(path_name) is None, \
        f"stale {path_name} left after re-adding the static light"
    assert not [o for o in bpy.data.objects
                if o.name.startswith(arc_prefix)], \
        f"stale {arc_prefix} empties left after re-adding the static light"
    # Re-animate so the saved file keeps the move.
    res = getattr(bpy.ops.amvfx, anim_op)()
    assert "FINISHED" in res, res
print("STALE ARC REMOVAL: re-placing a static key/fill/rim/background "
      "light removes its arc curve + 6 step empties (no orphans)")

# ---- practical lamp (v0.16.0) --------------------------------------------
# A lamp the camera can see, standing on the ground plane in front of
# the plate — the visible source for the background wash.
props.practical_azimuth = 0.0
props.practical_distance = 2.5
props.practical_height = 0.9
props.practical_strength = 2.0
res = bpy.ops.amvfx.add_practical_lamp()
assert "FINISHED" in res, res
lamp = bpy.data.objects["AMVFX_Practical"]
assert tuple(lamp.location) == (0.0, -1.0, 2.5), lamp.location
# The lamp is one parent empty with four parts + a Point light, all
# parented to it so the lamp moves as one.
for part_name in ("AMVFX_Practical_Base", "AMVFX_Practical_Stand",
                  "AMVFX_Practical_Shade", "AMVFX_Practical_Bulb",
                  "AMVFX_PracticalLight"):
    part = bpy.data.objects.get(part_name)
    assert part is not None, part_name
    assert part.parent == lamp, (part_name, part.parent)
# The parts stack from the floor: base on the floor, shade on top
# (0.9 tall: shade 0.225 tall, centred at 0.7875), bulb mid-shade.
base = bpy.data.objects["AMVFX_Practical_Base"]
assert base.type == "MESH"
assert abs(base.location[1] - 0.01575) < 1e-6, base.location
shade = bpy.data.objects["AMVFX_Practical_Shade"]
assert shade.type == "MESH"
assert abs(shade.location[1] - 0.7875) < 1e-6, shade.location
# The shade stands on local Y (up): its Y extent is its height.
assert abs(shade.dimensions[1] - 0.225) < 1e-5, shade.dimensions
# The shade is wider at the bottom than the top (a lampshade, not a
# funnel): its X/Z extent is the bottom diameter.
assert abs(shade.dimensions[0] - 0.36) < 1e-5, shade.dimensions
bulb = bpy.data.objects["AMVFX_Practical_Bulb"]
assert bulb.type == "MESH"
assert abs(bulb.location[1] - 0.7875) < 1e-6, bulb.location
glow = bpy.data.materials["AMVFX_PracticalGlow"]
glow_bsdf = glow.node_tree.nodes.get("Principled BSDF")
assert glow_bsdf is not None
assert all(abs(a - b) < 1e-6 for a, b in zip(
    tuple(glow_bsdf.inputs["Emission Color"].default_value)[:3],
    (1.0, 0.65, 0.35)))
assert glow_bsdf.inputs["Emission Strength"].default_value == 5.0
plight = bpy.data.objects["AMVFX_PracticalLight"]
assert plight.type == "LIGHT" and plight.data.type == "POINT"
assert plight.data.energy == 2.0, plight.data.energy
assert all(abs(a - b) < 1e-6 for a, b in zip(
    tuple(plight.data.color), (1.0, 0.65, 0.35)))
# Re-running replaces the lamp (no duplicates).
res = bpy.ops.amvfx.add_practical_lamp()
assert "FINISHED" in res, res
for part_name in ("AMVFX_Practical", "AMVFX_Practical_Base",
                  "AMVFX_Practical_Stand", "AMVFX_Practical_Shade",
                  "AMVFX_Practical_Bulb", "AMVFX_PracticalLight"):
    assert len([o for o in bpy.data.objects
                if o.name == part_name]) == 1, part_name
# The lamp follows the azimuth compass: 90 deg puts it camera-right,
# still on the floor — and the bulb's world position follows the parent.
props.practical_azimuth = 90.0
res = bpy.ops.amvfx.add_practical_lamp()
assert "FINISHED" in res, res
lamp = bpy.data.objects["AMVFX_Practical"]
assert tuple(lamp.location) == (2.5, -1.0, 0.0), lamp.location
bpy.context.view_layer.update()
bulb = bpy.data.objects["AMVFX_Practical_Bulb"]
assert all(abs(a - b) < 1e-6 for a, b in
           zip(bulb.matrix_world.translation, (2.5, -1.0 + 0.7875, 0.0))), \
    bulb.matrix_world.translation
# A taller lamp stays in proportion: double the height doubles the
# shade, and the bulb rides up with it. Restore the defaults so the
# saved file keeps the default lamp.
props.practical_height = 1.8
res = bpy.ops.amvfx.add_practical_lamp()
assert "FINISHED" in res, res
shade = bpy.data.objects["AMVFX_Practical_Shade"]
assert abs(shade.dimensions[1] - 0.45) < 1e-5, shade.dimensions
bulb = bpy.data.objects["AMVFX_Practical_Bulb"]
assert abs(bulb.location[1] - 1.575) < 1e-6, bulb.location
props.practical_azimuth = 0.0
props.practical_height = 0.9
res = bpy.ops.amvfx.add_practical_lamp()
assert "FINISHED" in res, res
print("PRACTICAL LAMP: floor lamp at front (0, -1, 2.5), warm 2.0 W "
      "Point light inside the shade, re-run replaces, azimuth + "
      "height follow the panel")

# ---- animate practical lamp on floor arc (v0.17.0) -----------------------
# The visible source travels WITH the background wash: same sweep
# direction (left-to-right, against the key), on the floor at the
# lamp's own distance — so the source and the light it motivates
# never disagree mid-shot.
props.practical_azimuth = 0.0
props.practical_distance = 2.5
props.practical_arc = 60.0
props.practical_frames = 48
props.practical_start_frame = 1
res = bpy.ops.amvfx.animate_practical_lamp_on_arc()
assert "FINISHED" in res, res
lamp = bpy.data.objects["AMVFX_Practical"]
follow = lamp.constraints.get("AMVFX_FollowPath")
assert follow is not None and follow.type == "FOLLOW_PATH"
assert follow.target == bpy.data.objects["AMVFX_PracticalPath"]
assert follow.use_curve_follow is False
# No aim constraint: a lamp stays upright and its Point light is
# omnidirectional — there is nothing to aim, unlike the Suns.
assert lamp.constraints.get("AMVFX_AimPlate") is None
assert not [c for c in lamp.constraints if c.type == "DAMPED_TRACK"]
# the parent's own location is zeroed: Follow Path treats it as an
# offset from the position on the curve
assert tuple(lamp.location) == (0.0, 0.0, 0.0)
# the children still ride the parent, so the whole lamp moves as one
for part_name in ("AMVFX_Practical_Base", "AMVFX_Practical_Stand",
                  "AMVFX_Practical_Shade", "AMVFX_Practical_Bulb",
                  "AMVFX_PracticalLight"):
    assert bpy.data.objects[part_name].parent == lamp, part_name
arc = bpy.data.objects.get("AMVFX_PracticalPath")
assert arc is not None and arc.type == "CURVE", "no AMVFX_PracticalPath"
spline = arc.data.splines[0]
assert spline.type == "POLY", spline.type
assert len(spline.points) == 6, len(spline.points)
pts = [tuple(p.co[:3]) for p in spline.points]
# arc on the floor (y = -1) at the lamp's distance 2.5, all in front
# of the plate (z > 0), sweeping WITH the wash (left-to-right:
# az 330 -> 30, crossing the 0/360 seam) against the key
assert all(p[1] == -1.0 for p in pts), pts
radii = [math.hypot(p[0], p[2]) for p in pts]
assert all(abs(r - 2.5) < 1e-6 for r in radii), radii
assert all(p[2] > 0.0 for p in pts), pts
azs = [math.degrees(math.atan2(p[0], p[2])) % 360.0 for p in pts]
assert abs(azs[0] - 330.0) < 1e-6, azs
assert abs(azs[-1] - 30.0) < 1e-6, azs
# the lamp arc's azimuths match the wash arc's azimuths step for
# step — the source is never left behind by the light it motivates
wash_arc = bpy.data.objects["AMVFX_BgPath"]
wash_pts = [tuple(p.co[:3]) for p in wash_arc.data.splines[0].points]
wash_azs = [math.degrees(math.atan2(p[0], p[2])) % 360.0
            for p in wash_pts]
assert len(azs) == len(wash_azs)
for a, w in zip(azs, wash_azs):
    assert abs(a - w) < 1e-6, (a, w)
# step empties sit on the curve and are NOT aimed anywhere: they
# mark floor positions, and a floor position has no direction
empties = sorted((o for o in bpy.data.objects
                  if o.name.startswith("AMVFX_PracticalArc_")),
                 key=lambda o: o.name)
assert len(empties) == 6, [o.name for o in empties]
for o, p in zip(empties, pts):
    assert all(abs(a - b) < 1e-6
               for a, b in zip(o.location, p)), (o.name, o.location, p)
    assert tuple(o.rotation_euler) == (0.0, 0.0, 0.0), \
        (o.name, o.rotation_euler)
# keyframed evaluation time: 0 at frame 1, 48 at frame 48, LINEAR
assert arc.data.use_path is True
assert arc.data.path_duration == 48
fc = None
for f in arc.data.animation_data.action.fcurves:
    if f.data_path == "eval_time":
        fc = f
assert fc is not None, "no eval_time F-curve on lamp arc"
pts = sorted((kp.co.x, kp.co.y) for kp in fc.keyframe_points)
assert pts == [(1.0, 0.0), (48.0, 48.0)], pts
assert all(kp.interpolation == "LINEAR" for kp in fc.keyframe_points)
# re-running replaces the constraint (no duplicates) and re-keys
res = bpy.ops.amvfx.animate_practical_lamp_on_arc()
assert "FINISHED" in res, res
assert len([c for c in lamp.constraints
            if c.type == "FOLLOW_PATH"]) == 1
arc = bpy.data.objects["AMVFX_PracticalPath"]
assert len([f for f in arc.data.animation_data.action.fcurves
            if f.data_path == "eval_time"]) == 1
assert len([o for o in bpy.data.objects
            if o.name.startswith("AMVFX_PracticalArc_")]) == 6
# re-adding the lamp after animating it (v0.17.0): the static
# placement used to leave the arc's curve datablock orphaned in
# bpy.data.curves — the name-prefix clear removed the curve object
# and the step empties, but not the datablock. It now removes the
# whole arc, and the lamp sits back at the panel position (0, -1,
# 2.5) — then re-animate so the saved file keeps the move.
res = bpy.ops.amvfx.add_practical_lamp()
assert "FINISHED" in res, res
lamp = bpy.data.objects["AMVFX_Practical"]
assert lamp.constraints.get("AMVFX_FollowPath") is None
assert tuple(lamp.location) == (0.0, -1.0, 2.5), lamp.location
assert bpy.data.objects.get("AMVFX_PracticalPath") is None
assert not [o for o in bpy.data.objects
            if o.name.startswith("AMVFX_PracticalArc_")]
assert bpy.data.curves.get("AMVFX_PracticalPath") is None, \
    "stale lamp arc datablock left after re-adding the lamp"
res = bpy.ops.amvfx.animate_practical_lamp_on_arc()
assert "FINISHED" in res, res
assert tuple(lamp.location) == (0.0, 0.0, 0.0)
# a missing lamp is refused, not half-applied; rebuild and
# re-animate so the saved file is complete
bpy.data.objects.remove(bpy.data.objects["AMVFX_Practical"],
                        do_unlink=True)
res = bpy.ops.amvfx.animate_practical_lamp_on_arc()
assert "CANCELLED" in res, res
res = bpy.ops.amvfx.add_practical_lamp()
assert "FINISHED" in res, res
res = bpy.ops.amvfx.animate_practical_lamp_on_arc()
assert "FINISHED" in res, res
print("PRACTICAL LAMP ANIMATION: Follow Path (curve-follow off, no "
      "aim — the Point light is omnidirectional), eval_time 0->48 "
      "over frames 1-48 (LINEAR), lamp sweeps a 60 deg floor arc "
      "with the wash, re-adding the lamp removes the stale arc "
      "curve + datablock + step empties")

bpy.ops.wm.save_as_mainfile(filepath=os.path.join(os.environ.get("TMPDIR", "/tmp"), "amvfx_blender_test.blend"))
print("AMVFX BLENDER ADDON TEST: ALL PASS")
