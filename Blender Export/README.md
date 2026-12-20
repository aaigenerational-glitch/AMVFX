# AMVFX Blender Export

A Blender add-on that turns an AMVFX job folder (the output of an AMVFX
run) into a relightable plate, with all passes wired into the correct PBR
sockets — the Blender counterpart of Beeble's PBR loader.

## Install

**Blender 4.2+ / 5.x (incl. 5.2.2 LTS) — extension build:**
`AMVFX_Blender_Extension.zip` (contains `blender_manifest.toml` +
`__init__.py` at the zip root) → **Edit > Preferences > Add-ons >
Install from Disk…**, pick the zip, then tick **AMVFX Blender
Export** to enable it. The legacy-layout zip does not show up
reliably in 5.x Preferences — use the extension zip there.

**Blender < 4.2 — legacy build:** `AMVFX_Blender_Export.zip` →
Edit > Preferences > Add-ons > Install…, enable **AMVFX Blender
Export**.

The AMVFX installer does this automatically: it detects each Blender
version folder and installs the extension layout into
`<version>/extensions/user_default/` for 4.2+/5.x (legacy
`scripts/addons/` before that), then enables it. Rebuild both zips
after an add-on change: `python3 build_zip.py` from this folder.
Zips are not in git (`*.zip` ignored, snapshot push is text-only);
the tracked source folder is the GitHub copy.

## Use

1. Generate passes with AMVFX (`python -m amvfx shot.mp4 --out job/`).
2. In the 3D Viewport sidebar (**N**) open the **AMVFX** tab.
3. Point **AMVFX Job Folder** at the job folder. The **Job
   Status** header shows the job, its present/missing passes and
   fps before anything is built. Hit **Build Everything** for the
   one-step setup (plate, camera, ground, five-light rig, both
   practical lamps, plus the EXR compositor when the job carries
   a multi-layer EXR; an EXR-only job builds the compositor
   alone), or **Build AMVFX Plate** for just the plate. A job
   with no loadable passes leaves the previous plate untouched —
   passes load before the old `AMVFX_PBR` group is replaced. Import is manifest-exclusive: a sequence job loads
   only its declared image format, a video job only its declared
   per-pass movie files/container, and stale output from an earlier
   export in another mode never substitutes (a declared-but-missing
   pass is named in the result). The per-pass-movies toggle only
   breaks ties for legacy jobs with no declared mode. Building
   also sets the scene frame rate from the manifest's effective
   fps and the frame range to the job's frames.

You get a plane in the source's aspect ratio and an **AMVFX_PBR** node
group (on the `AMVFX_Plate` material) with everything connected:

| Pass      | Wired to                                              |
|-----------|-------------------------------------------------------|
| BaseColor | Principled **Base Color** (multiplied by AO if present; falls back to the Source plate) |
| Source    | loaded alongside (original plate texture)             |
| Roughness | Principled **Roughness**                              |
| Metallic  | Principled **Metallic**                               |
| Specular  | Principled **Specular IOR Level** (4.x) / **Specular** (3.x), via luminance |
| Normal    | **Normal Map** node → Principled **Normal**           |
| Alpha     | Principled **Alpha** (material set to transparent blend) |
| Depth     | **Displacement** node → material Displacement output  |
| Relit     | group **Relit** output (finished relight; not re-lit through the Principled BSDF) |

Sequences and per-pass movies auto-play in sync (`frame_duration` set
from the manifest). The relit pass follows `relight_settings.json`
(declared sequence format or movie container only). **Add Multi-Layer
EXR to Compositor** drops the job's EXR sequence into the compositor
with every layer available as sockets, wired to a Viewer (and a
Composite output when the tree has none of your own); clicking again
replaces the AMVFX EXR nodes instead of stacking orphans.

## Z-Depth displacement

Tick **Z-Displacement (Z-Depth)** in the AMVFX panel and the depth pass
starts displacing the plate's geometry (a Subdivision modifier is added
and only enabled while Z-Depth is on; displacement method switches to
"Both"). **Z-Depth Strength** and **Z-Depth Midlevel** tune the push.

The same controls live **inside the node space**: the AMVFX_PBR group node
exposes `Z-Depth Enable`, `Z-Depth Strength`, `Z-Depth Midlevel` and
`Normal Strength` as inputs — adjust them right on the group node in the
Shader Editor without touching the panel. The depth feed passes through a
multiply "gate" by the Enable value, so flipping it never rewires the
graph. Note: true displacement renders in Cycles (Eevee supports it from
4.2 in material preview); without Z-Depth the depth pass still feeds the
Displacement output at zero height, leaving bump-style shading intact.

## Verification

Verified headless in **Blender 4.0.2** (2026-10-30) by
`tests/test_blender_addon.py`, and extended with every scene-planning
stone since — the checks now cover: all passes loading as texture
nodes, the Normal → Normal Map, Alpha → Principled and Depth → gate
links, flipping the panel's Z-Displacement checkbox driving the group
input (0.0 → 1.0), the material displacement method (BUMP → BOTH)
and the Subdivision modifier's visibility; camera-from-plate
(resolution matches the plate aspect, background image FIT/BACK,
camera framed from its vertical FOV); the ground plane (horizontal,
at the plate's bottom edge, plate-width, depth from the panel prop);
the depth-layer stage (2–6 layers, Z decreasing with the index,
framing rescale, band mask into Alpha); the key light (Sun energy,
rotation for azimuth/elevation, arrow apex along the travel
direction, re-aim on re-run); the motion path (dolly-in / arc /
truck sampling, empties aimed at the plate centre, over-long
dolly-in refused); animating the camera on the path (Follow Path +
Locked Track, Evaluation Time keyframed 0 → frames LINEAR, camera
location zeroed, missing path refused); the subject path (walk /
rise / circle sampling, markers facing the direction of travel,
circle spline cyclic with no duplicated closing point); animating the
subject on the path (Follow Path with Follow Curve on, marker 00's
location zeroed and rotation cleared, Evaluation Time keyframed
0 → frames LINEAR, the other markers untouched as blocking
reference, missing path refused); and the
motion-path start distance surviving a camera animation (re-adding
a path after animating keeps the old framing distance instead of
resetting to 3.0); animating the key light on an arc (Follow Path +
Damped Track, Evaluation Time keyframed 0 → frames LINEAR, arc
sweeping right-to-left at a fixed elevation, missing key light
refused); the fill light (Sun energy, rotation for azimuth/elevation,
cool-blue arrow, re-aim on re-run); animating the fill light on an
arc the other way (Follow Path + Damped Track, Evaluation Time
keyframed 0 → frames LINEAR, arc sweeping left-to-right at a fixed
elevation, missing fill light refused); the rim light (Sun energy,
rotation for azimuth/elevation, warm-orange arrow, re-aim on
re-run); animating the rim light on an arc the same way as the key
(Follow Path + Damped Track, Evaluation Time keyframed 0 → frames
LINEAR, arc sweeping right-to-left at a fixed elevation behind the
plate, missing rim light refused); the background light (Sun energy,
rotation for azimuth/elevation, green arrow, re-aim on re-run);
animating the background light on an arc the other way to the key
(Follow Path + Damped Track, Evaluation Time keyframed 0 → frames
LINEAR, arc sweeping left-to-right at a fixed low elevation in front
of the plate, crossing the 0°/360° seam, missing background light
refused); and re-adding the camera,
key light, fill light, rim light or background light after animating
it clearing the
stale path animation (the object lands back at its panel position,
unanimated, instead of being offset off the curve) and removing the
stale arc curve + step empties it left behind (no orphaned curve in
the scene); and the practical lamp (parent empty on the floor at the
panel azimuth and distance, base/stand/shade/bulb parts parented to
it and stacked from the floor, emissive warm-tungsten bulb, Point
light inside the shade at the panel watts, re-run replaces, azimuth
and height follow the panel); and animating the practical lamp on a
floor arc (Follow Path with curve-follow off and no aim constraint —
the Point light is omnidirectional — Evaluation Time keyframed
0 → frames LINEAR, arc sweeping left-to-right on the floor at the
lamp's distance with the background wash, step empties unrotated
floor markers, missing lamp refused, re-adding the lamp removing the
stale arc curve + datablock + step empties); and the second
background wash (Sun energy, rotation for azimuth/elevation behind
the plate, magenta arrow, re-aim on re-run); and animating the second
background wash on an arc the other way to the first wash (Follow
Path + Damped Track, Evaluation Time keyframed 0 → frames LINEAR,
arc sweeping right-to-left at a fixed low elevation behind the
plate, the two washes' azimuths crossing, missing second wash
refused); and the gel colour on each wash (Sun and arrow take the
same panel gel — green + magenta by default, blue + orange
re-colours in place, none is white); and the gel colour on the key,
fill and rim lights (Sun and arrow take the same panel gel — pale
warm + pale cool + orange by default, the warm-key/cool-fill split,
orange + blue + red re-colours in place, none is white); and the
named lighting presets (Interview / Music video / Noir — one click
sets all five lights' azimuth, elevation, strength and gel, plus
both practical lamps' gel and strength since v0.25.0 — Interview
keeps the lamps tungsten + tungsten, Music video takes them warm +
saturated, Noir drops them to a dim warm bulb — re-placing any of
the five lights or either lamp already in the scene, Interview is
the panel defaults named, Noir is the 15:1 low-key look, a missing
light or lamp takes the preset when re-added); and the second practical lamp (parent empty
on the floor behind the plate at the panel azimuth and distance,
base/stand/shade/bulb parts parented to it and stacked from the
floor, the same warm-tungsten bulb and Point light as the first
lamp at the panel watts, sharing the first lamp's shade and metal
materials — each lamp has its own glow material since v0.24.0, so
the two gels are independent — re-run replaces, azimuth follows
the panel, the two lamps straddle the plate, and re-placing either
lamp leaves the other intact); and
the second practical lamp animated on a floor arc with the back wash
(Follow Path, curve-follow off, no aim — the Point light is
omnidirectional — Evaluation Time keyframed 0 → frames LINEAR, arc
sweeping right-to-left behind the plate at the lamp's distance, the
lamp's azimuths matching the second wash's step for step and the two
lamps' azimuths crossing, re-run replaces, re-adding the lamp
removes the stale arc curve + datablock + step empties, the first
lamp's move undisturbed, missing second lamp refused); and the gel
colour on the two practical lamps (bulb and Point light take the
same panel gel — warm tungsten by default, cool/red/none re-colour
in place, each lamp has its own glow material so gelling one never
recolours the other, both lamps re-animated so the saved file keeps
both moves); and the lighting presets setting the lamps' gels and
strengths (noir drops both lamps to a dim warm bulb at 0.5 W, music
video takes them warm + saturated magenta at full strength, a missing
lamp takes the preset when re-added, interview restores tungsten +
tungsten, the lamp arcs cleared by the re-place like the lights', and
the Point-light objects re-fetched after every re-add — the gel
section used to hold a stale reference across re-adds, which real
Blender rejects); and the
rig master dimmer (0.5 halves all seven lights and the bulb glow,
panel strengths untouched, a preset never touches the dimmer, 0
blackouts, 1.0 restores the exact rig); and the
stale-arc removal on static re-place now also
asserting the curve datablock is gone, for all five lights. The test needs an AMVFX job folder and a Blender
binary — it is syntax-checked only on the dev VM, which has neither.
The After Effects panel is syntax-checked only — it has not been run
inside AE.

## Legacy loader

`../blender/amvfx_loader.py` remains as a minimal one-shot script version
(first-frame material + compositor EXR) for headless use:
`blender -b -P amvfx_loader.py -- <job_dir>`.
