# Depth-map 3D lighting guide

How to turn an AMVFX depth pass into real 3D relighting — in After
Effects and in Blender. The lite profile is enough: you need the
**depth** pass (and the **normal** pass helps you place the light).

## What the depth pass is

AMVFX normalises depth **clip-wide** (see `amvfx/geometry.py`): brighter
pixels are nearer the camera, darker pixels are farther away. The same
convention as the grayscale depth maps After Effects' own 3D Channel
Extract produces (closer = brighter). If an effect wants the opposite
polarity, invert the depth layer first.

## After Effects — native route (no paid plug-ins)

1. Generate passes for the clip (lite profile: source, alpha, depth,
   normal, AO) and import the **source** and **depth** sequences.
2. **Relief with Displacement Map.** Put the depth layer above the
   source, then on the source apply Effect > Distort > Displacement
   Map, set the depth layer as the Displacement Map Layer, and dial a
   small horizontal/vertical displacement (start around 5–20). The
   picture gains parallax-style relief that follows the depth.
   Honest limit: this is a **2D distortion, not true geometry** — the
   light cannot wrap around anything, and there are no real shadows.
3. **Real light needs a 3D layer.** Make the source layer 3D, then
   Layer > New > Light and pick **Point** (omnidirectional, like a
   bare bulb) or **Spot** (directional, with spread and falloff).
   Adobe's own docs stress that lights affect **only 3D layers**, so
   the layer must be 3D before the light does anything; the Classic,
   Cinema 4D and Advanced 3D renderers all support lights.
4. **True geometry route.** The AMV community tutorial "3D Lighting
   with Depth Maps in After Effects" (amvtutorial.com, Mar 2026)
   builds **real 3D geometry from a generated depth map with MIR3**
   and then throws a point light at it that reacts physically to the
   depth — no manual masking. That is the paid-plug-in version of
   step 2; the Blender route below is the free equivalent.

## Blender — free true-geometry route (AMVFX add-on)

1. In the AMVFX panel, build the plate from the job folder, then
   enable **Z-Depth Displacement** — the depth pass now displaces
   real subdivided geometry (strength/midlevel on the panel or on the
   AMVFX_PBR group node).
2. Add a light (Area or Point) and move it off-axis: a low key from
   one side rakes across the displaced geometry and the relief reads
   immediately. Add **Add Camera from Plate** to frame the shot, and
   **Add Ground Plane** (v0.5.0) so the light has a floor to land on
   and you can judge contact shadows.
3. Render in Cycles (displacement method switches to BOTH when
   Z-Depth is on) or Eevee for a quick preview.

## Key light in one click (AMVFX add-on, v0.7.0)

The panel's **Scene Planning** box has **Add Key Light + Direction
Arrow**: it creates an `AMVFX_KeyLight` Sun light aimed at the plate
from the azimuth/elevation you set, plus a yellow `AMVFX_LightArrow`
cone floating between the light and the plate, apex pointing along
the light's travel direction — so the key direction reads in the
viewport before you render. Re-running re-aims the same objects.

Defaults are the classic three-point key: **azimuth 315°**
(front-left, 45° off the camera axis) and **elevation 45°** (45°
above eye level). That double-45° position is the standard key
placement in three-point lighting — three independent guides agree
on it (see Sources). Swing the azimuth toward 90° for a hard
camera-right side light, or toward 0°/180° for flat frontal or
back/rim light; raise the elevation toward 80°+ for a steep top
light. Two honest limits: a Sun's **location** does not affect the
render (Blender manual — only its rotation sets the direction, which
is why the arrow matters), and its strength here is a planning value
(3.0 default), not a calibrated sun — the manual's physical clear-sky
value is ~1000 W/m², far brighter than a planning light needs to be.

## Motion paths in one click (AMVFX add-on, v0.8.0)

The panel's **Scene Planning** box has **Add Motion Path**: it draws
the camera move on the stage as an `AMVFX_MotionPath` curve with one
`AMVFX_Path_NN` empty per sampled step, every empty aimed at the
plate centre — so a move can be planned and previewed before a single
keyframe is set. Re-running replaces the path (no duplicates). Three
travel moves, matching the definitions the camera-move guides agree
on (see Sources):

- **Dolly-in (push-in)** — the camera travels straight toward the
  plate, ending `Length` units closer. The subject grows in frame and
  the background grows more slowly, so near/far parallax changes —
  that is what makes it a dolly and not a zoom (a zoom changes the
  lens, the camera never moves, and the background simply magnifies).
  The guides agree the push-in is the workhorse move: realisation,
  rising pressure. Length must stay shorter than the camera distance
  — the add-on refuses a path that would pass through the plate.
- **Arc (orbit)** — the camera circles the plate at a constant
  distance, sweeping `Arc` degrees (default 60°) from camera-right
  toward camera-left, staying aimed at the plate the whole way: the
  subject stays centred while the background sweeps across. Use it
  for big moments and decisions, the guides' orbit rule.
- **Truck (lateral slide)** — the camera slides sideways parallel to
  the plate at a fixed depth, `Length` wide. The tracking move for
  walking scenes and scanning a place.

Defaults: 6 steps, length 1.5 units, arc 60°, starting from the
AMVFX camera's distance (or 3.0 units if no camera is built yet).
One move per shot is the guides' shared rule — a path that tries to
dolly *and* arc at once reads as a camera wandering. Honest limit:
this is a **planning overlay, not animation yet** — the camera is not
keyframed to the path (that is the next stone: a Follow Path
constraint with keyframed evaluation time). Until then, use the
empties as framing checkpoints: put the camera at step 00, check the
framing, then at the last step, and keyframe between them by hand.

## Placing the light with the normal pass

The **normal** pass encodes which way each surface faces (red = X,
green = Y, blue = Z in the OpenGL convention AMVFX writes by
default). Read it before placing the key light: surfaces whose
normals point toward your planned light position will catch it,
surfaces pointing away will fall off. If a face you want lit is dark
in the normal channel that matches your light direction, move the
light — don't just raise its intensity. In Blender the same normal
pass is already wired into the AMVFX_PBR group, so the Principled
BSDF shades it for you.

## Sources

- "3D Lighting with Depth Maps in After Effects", amvtutorial.com
  tutorials listing, Mar 2, 2026 (by Avoid) — generated depth map +
  MIR3 → real 3D geometry + point light.
  https://amvtutorial.com/tutorials
- Adobe, "Create and work with 3D in After Effects" — lights affect
  only 3D layers; Point / Spot / Parallel / Ambient types.
  https://helpx.adobe.com/ph_fil/after-effects/how-to/work-in-3d.html
- Adobe, "3D depth data extraction" — 3D Channel Extract depth maps,
  Depth of Field / Fog 3D reference depth directly.
  https://helpx.adobe.com/after-effects/desktop/work-with-3d-composition/work-with-3d-scene-depth-data/3d-depth-data-extraction.html
- Blender manual, "Light Objects" — a Sun light provides constant
  directional light; its direction is changed by rotating it, and its
  location does not affect the rendered result; physical sun strengths
  (clear sky ~1000 W/m²).
  https://docs.blender.org/manual/en/latest/render/lights/light_object.html
- Three-point lighting key placement (45° off the camera axis, ~45°
  above eye level, commonly camera-left) — three guides agree:
  Fiat Lux, "Three-Point Lighting Explained"
  https://www.thefiatlux.com/three-point-lighting/ ; JML Tech Studios,
  "Three Point Lighting Setup"
  https://www.jmltechstudios.com/blog/three-point-lighting-guide ;
  Videomaker, "Three-point lighting" (same 45°/45° placement).
- Camera-move definitions (dolly-in = physical travel toward the
  subject with real parallax, not a zoom; arc/orbit = constant-distance
  circle, subject centred; truck = lateral slide; pan/tilt = rotations
  on the spot; one move per shot) — four guides agree: invideo,
  "Camera moves" https://invideo.io/ai/camera-moves/ ; vidpros,
  "Camera Movements Every Video Creator Should Master"
  https://vidpros.com/camera-movements/ ; Quiet Bands, "Camera moves
  for AI video" https://quietbands.com/studio/learn/camera-moves/ ;
  Visual AI Club, "Camera Movements for AI Video: Dolly, Pan, Orbit
  and Crane" https://visualaiclub.com/guides/camera-movements-for-ai-video
- Blender 5.2 LTS release notes (13 Jul 2026, latest 5.2.4) — Python
  API additions are in the new Curves geometry (`reorder_curves`,
  `set_types`); the legacy curve-datablock API (`bpy.data.curves.new`
  + POLY splines) the motion path uses is unchanged.
  https://developer.blender.org/docs/release_notes/5.2/
- Gradio 6.32.0 (12 Nov 2026) still the latest stable (7.0.0.dev0 is
  a pre-release); installed 6.31.0. 6.32.0 adds CLI extensions, console
  forwarding and MCP auth — nothing AMVFX-relevant, no bump.
  https://gradio.app/changelog
