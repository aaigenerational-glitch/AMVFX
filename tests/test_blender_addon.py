"""Headless verification of the AMVFX Blender Export add-on.

Run:  AMVFX_JOB_DIR=<job> blender -b --factory-startup -P tests/test_blender_addon.py
Requires an AMVFX job folder (lite profile is enough) and Blender 3.6-4.x.
Verified passing on Blender 4.0.2 (2026-10-30); camera checks added
2026-11-18, ground-plane checks added 2026-11-19, depth-layer checks
added 2026-11-20, key-light checks added 2026-11-21, motion-path
checks added 2026-11-22, camera-animation checks added 2026-11-23,
subject-path checks and the motion-path start-distance regression
added 2026-11-24, subject-animation checks added 2026-11-25, key-light arc animation
and path-rebuild preservation added 2026-11-26 (not runnable on the
dev VM, which has no Blender binary - syntax-checked only).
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

bpy.ops.wm.save_as_mainfile(filepath=os.path.join(os.environ.get("TMPDIR", "/tmp"), "amvfx_blender_test.blend"))
print("AMVFX BLENDER ADDON TEST: ALL PASS")
