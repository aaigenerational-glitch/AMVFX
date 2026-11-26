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
dolly *and* arc at once reads as a camera wandering. Since v0.9.0
the path is also animatable — see the next section; before that,
use the empties as framing checkpoints: put the camera at step 00,
check the framing, then at the last step, and keyframe between them
by hand.

## Animating the camera along the path (AMVFX add-on, v0.9.0)

The panel's **Scene Planning** box has **Animate Camera on Path**:
it turns the planned move into a real camera move in the timeline.
It needs the AMVFX camera and a motion path first (both buttons
above it), and refuses in plain language when either is missing.

What it sets up, following the Blender manual's flying-camera
recipe — a Follow Path constraint "works well with" a Locked Track
constraint:

- A **Follow Path** constraint on the camera, targeting the
  `AMVFX_MotionPath` curve (curve-follow off — the aim comes from
  the Locked Track, not the curve tangent).
- A **Locked Track** constraint on the camera, aiming its -Z axis at
  an `AMVFX_PlateTarget` empty at the plate centre, with Y locked as
  up — so the subject stays framed while the camera travels. It aims
  exactly here because every AMVFX path lies in the y=0 plane and the
  target is at the origin.
- The curve becomes a path (`use_path`, `path_duration` = the frame
  count) and its **Evaluation Time** is keyframed 0 at the start
  frame and the frame count at the end frame — eval_time is the
  parametric position along the curve in frames, so those two keys
  are the path start and end. The keys are **LINEAR**, so the camera
  travels at a constant speed; ease in/out is a Graph Editor edit
  (select the Evaluation Time curve, change the keyframe
  interpolation), not a default.

Defaults: 48 frames starting at frame 1 — a 2-second move at 24
fps. Change **Path Animation Frames** / **Path Animation Start
Frame** and re-run to retime the move; re-running replaces the two
constraints and re-keys the curve (no duplicates, no stacked
F-curves). Two honest limits: the camera's own location is zeroed
when the constraints are added (a Follow Path owner's location is
used as an offset from its position on the curve, so a non-zero
location would shift the camera off the path), and the move is one
constant-speed travel along the path — a compound move is still two
moves cut together, not one path.

## Subject paths in one click (AMVFX add-on, v0.10.0)

The panel's **Scene Planning** box has **Add Subject Path**: it draws
the *subject's* move on the stage as an `AMVFX_SubjectPath` curve
with one `AMVFX_Subject_NN` marker empty per sampled step — the
actor half of blocking, planned against the camera's motion path on
the same stage. Blocking is the planned positions and movements of
performers *and* camera together, worked out before shooting: actor
blocking is the path each person walks and where they stop, camera
blocking is where the camera starts, moves and ends while the actors
move, and light placement ties to both (cues land as actors cross
marks) — four independent guides agree on the split (see Sources).
A subject path plus a camera path on one stage is that plan made
visible: put the subject's cross and the camera's move side by side
and a cross that would hide the actor's face from the camera shows
up before anything is keyframed.

Three subject moves, all in the plate plane a short way in front of
it (default 0.25 units, so the markers read in the viewport instead
of z-fighting the plate):

- **Walk (left to right)** — a lateral cross at mid-height, `Span`
  wide. The standard walk-and-talk / crossing-the-room move.
- **Rise (bottom to top)** — a vertical climb at centre, `Span`
  tall. Standing up, rising into frame, a reveal.
- **Circle (turn in place)** — the subject turns around a fixed
  point on the plate, diameter `Span`. The spline is cyclic (it
  closes on itself); the sampled points are evenly spaced around the
  loop with no duplicated closing point, so every marker is distinct.

Defaults: 6 steps, span 1.6 units (the plate is 2 units tall, so the
default stays inside the frame with room at the edges), depth 0.25.
Each marker faces the direction the subject travels at that step —
not the plate centre, the way the camera-path empties face: a marker
faces where it is heading. Re-running replaces the path (no
duplicates). One honest limit: the path is drawn in the plate plane,
so a subject move toward or away from the camera is still a
depth-layer or camera move, not a subject path — and the path on its
own is only the plan; the move itself is **Animate Subject on
Path**, below.

## Animating the subject along its path (AMVFX add-on, v0.11.0)

The panel's **Scene Planning** box has **Animate Subject on Path**:
it drives the first marker, `AMVFX_Subject_00`, along the
`AMVFX_SubjectPath` curve with a Follow Path constraint, so the
subject's cross plays in the timeline against the camera's move on
the same stage — the two halves of blocking, moving together. The
other markers stay where they were sampled, as blocking reference:
one marker travels the move, the rest show where the subject stops
along the way.

The move is keyframed the same way as the camera's: the curve's
Evaluation Time runs 0 at the start frame to the frame count at the
end frame, both keys LINEAR, so the subject travels at a constant
speed — give the subject and the camera the same frame count and the
two moves stay in step; give them different counts or start frames
and the subject crosses while the camera is still travelling, or
after it. Change **Subject Animation Frames** / **Subject
Animation Start Frame** and re-run to retime the move; re-running
replaces the constraint and re-keys the curve (no duplicates, no
stacked F-curves).

Two honest differences from the camera move, and one shared limit.
The subject has no aim target — it faces where it travels, so the
constraint uses Follow Curve (on), where the camera uses Follow
Curve off plus a Locked Track aim at the plate. And the animated
marker's rotation is cleared to identity first: the Blender manual's
rule is that with Follow Curve the owner's Y axis aligns with the
curve direction only from its rest state, so the animated marker's
Y axis rides the travel direction — while the static markers face
travel with their -Z axis. For a plain-axes empty that is a label
difference, not a visible one, but the two conventions are not the
same. The shared limit: the marker's own location is zeroed when the
constraint is added (a Follow Path owner's location is used as an
offset from its position on the curve), and the move is one
constant-speed travel along the path.

## Animating the key light along an arc (AMVFX add-on, v0.12.0)

The panel's **Scene Planning** box has **Animate Key Light on Arc**:
it drives the `AMVFX_KeyLight` Sun along an arc around the plate, so
the key direction itself moves during the shot — the light sweeps
across the subject while the camera and the subject move, and the
three halves of blocking play in the same timeline. It needs the key
light first (the button above it), and refuses in plain language
when there is none.

The arc is centred on the panel azimuth at the panel elevation,
sweeping **Key Light Arc** degrees (default 60°) from camera-right
toward camera-left — so the default 315° key starts at 345° and ends
at 285°, crossing the front of the subject. The move is the planning
version of a passing source: the motivated-lighting guides agree
that light which changes during a scene — car headlights sweeping
across a face, streetlights passing a window, a practical switched
off mid-conversation — is a real technique, and a key arcing across
the subject is that move drawn on the stage. The arc curve
(`AMVFX_LightPath`) and one `AMVFX_LightArc_NN` empty per step are
drawn on the stage, each empty aimed at the plate centre, so the
sweep reads in the viewport before anything plays.

What it sets up, following the Blender manual:

- A **Follow Path** constraint on the light, targeting the
  `AMVFX_LightPath` curve (curve-follow off — the aim comes from the
  Damped Track, not the curve tangent).
- A **Damped Track** constraint on the light, aiming its -Z axis at
  the same `AMVFX_PlateTarget` empty at the plate centre the camera
  aims at. Damped Track, not Locked Track, and the difference
  matters: the manual's Damped Track constrains one local axis to
  point at the target with a pure swing rotation, from any position,
  while Locked Track confines its track axis to the plane
  perpendicular to the locked axis — and the light arc leaves the
  y=0 plane the camera paths live in (at elevation 45° the light
  sits ~3.5 units above it), so a lock-Y track could never aim down
  at the plate. For a Sun light the unconstrained roll is
  irrelevant: only the -Z direction reaches the render.
- The curve becomes a path (`use_path`, `path_duration` = the frame
  count) and its **Evaluation Time** is keyframed 0 at the start
  frame and the frame count at the end frame — the same ramp as the
  camera and subject moves, both keys LINEAR, so give all three the
  same frame count and the light, the camera and the subject stay in
  step; give them different counts or start frames and the light
  crosses while the camera is still travelling, or after it.

Defaults: 60° arc, 48 frames starting at frame 1. Change **Key
Light Arc** / **Light Animation Frames** / **Light Animation Start
Frame** and re-run to retime or widen the move; re-running rebuilds
the arc, replaces the two constraints and re-keys the curve (no
duplicates, no stacked F-curves). Two honest limits: the direction
arrow stays where Add Key Light put it — it marks the sweep centre
(the panel azimuth/elevation), not the light's current position, so
read the arc curve for where the light is mid-move — and the light's
own location is zeroed when the constraints are added (a Follow Path
owner's location is used as an offset from its position on the
curve; a Sun's location does not affect the render, so zeroing it
costs nothing). The move is one constant-speed sweep — a light that
pauses on a mark mid-arc is still two moves cut together, not one
arc.

Also fixed in v0.12.0: rebuilding a motion or subject path while the
camera or marker 00 is animated on it used to strand the animation —
the Follow Path constraint was left pointing at the deleted curve
(camera) or died with the deleted marker (subject). Rebuilding now
re-points the camera's constraint at the new curve (or re-makes
marker 00's constraint on the new marker) and re-keys the new curve
with the same frame count and start frame, so the move survives the
rebuild.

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
- Blender manual, "Follow Path Constraint" — the owner's location is
  used as an offset from its position on the path (clear it to sit on
  the path); with Follow Curve the owner's rotation follows the
  curve's bends and its Y axis aligns with the curve direction from
  the rest state; keyframing Evaluation Time is the precise way to
  drive the move along the path.
  https://docs.blender.org/manual/en/2.90/animation/constraints/relationship/follow_path.html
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
- Gradio 6.32.0 (12 Nov 2026) is the latest stable (7.0.0.dev0 is
  a pre-release) and the minimum AMVFX now requires: CVE-2026-134825
  (disclosed 22 Nov 2026) is an auth bypass in gradio/history.py
  affecting up to 6.31.99 — a forged Host: localhost header lets a
  remote unauthenticated attacker use the operator's locally saved
  Hugging Face token; fixed in 6.32.0. AMVFX pinned
  `gradio>=6.32.0` in both requirements files (v0.9.0).
  https://gradio.app/changelog
- Blender manual, "Follow Path Constraint" — the constraint places
  its owner on a curve and moves it along it; movement is controlled
  either by the Frames count in the Path Animation panel or by a
  keyframed Evaluation Time (the precise way), and it "works well
  with Locked Track" — the flying-camera example uses Locked Track
  to control the roll. A Follow Path owner's location is used as an
  offset from its position on the path.
  https://docs.blender.org/manual/en/2.90/animation/constraints/relationship/follow_path.html
- Blender manual, "Locked Track Constraint" — "makes an object point
  towards a certain target... typically called Look At or Aim"; the
  track axis and the locked axis must be different.
  https://docs.blender.org/manual/en/dev/animation/constraints/tracking/locked_track.html
- Blender Python API, `bpy.types.Curve` — `eval_time` is the
  "parametric position along the length of the curve... (position is
  evaluated by dividing by the Path Length value)", float, no
  restrictive range; `path_duration` is "the number of frames that
  are needed to traverse the path, defining the maximum value for
  the Evaluation Time setting", int [1, 1048574], default 100;
  `use_path` enables the curve to become a translation path.
  https://docs.blender.org/api/latest/bpy.types.Curve.html
- Blocking (actor blocking = the path each person walks and where
  they stop; camera blocking = where the camera starts, moves and
  ends while the actors move; the two planned together; light
  placement ties to blocking) — four guides agree: FilmDaft,
  "Blocking in Film | How to Block a Scene in 6 Steps"
  https://filmdaft.com/what-is-blocking-in-film-and-how-do-you-use-it-to-tell-a-story-with-examples/ ;
  academy.filmfreebies, "Blocking in Film: How to Stage Actors and
  Camera"
  https://academy.filmfreebies.com/directing-filmmaking/blocking-actors-and-camera/ ;
  storyboardart, "Blocking in Film: How Actors and the Camera Move
  in a Scene"
  https://storyboardart.org/storyboard-tutorials/blocking-in-film/ ;
  toolsforfilm, "Blocking a Shot"
  https://www.toolsforfilm.com/glossary/blocking-a-shot
- Blender 5.3 released 10 Nov 2026 (official release notes, Steam
  news and Linux Journal agree): native 3D Gaussian Splats import,
  DLSS 4.5 Ray Reconstruction denoiser, Principled BSDF dispersion,
  EEVEE Material Lighting nodes and panoramic cameras, Vulkan the
  default backend on Windows/Linux, VSE ripple editing and initial
  OpenTimelineIO support, a new project system. No API change
  affecting the add-on: the curve-datablock, constraint and empty
  APIs it uses are unchanged, and its `bl_info` minimum (3, 6, 0)
  stays valid. (Gradio 6.32.0, 12 Nov 2026, is still the latest
  stable — 7.0.0.dev0 is a pre-release — so the `gradio>=6.32.0`
  pin stands.)
  https://www.blender.org/download/releases/5-3/
- Blender manual, "Damped Track Constraint" — constrains one local
  axis of the owner to always point towards the target, using a pure
  swing rotation (the shortest possible single-axis rotation); the
  track axis is chosen from the six axis directions, including -Z.
  This is what aims the key light at the plate from anywhere on its
  arc — Locked Track would confine the aim to the plane
  perpendicular to its locked axis.
  https://docs.blender.org/manual/en/4.4/animation/constraints/tracking/damped_track.html
- Motivated lighting — light that changes during a scene is a real
  technique, and the key arcing across the subject is that move
  planned: three guides agree (a passing car's headlights sweeping
  a face, streetlights passing a window, a practical switched off
  mid-scene; "a scene earns special attention to motivation when
  the light itself changes during the scene"). Screenweaver,
  "Motivated lighting"
  https://www.screenweaver.ai/film-techniques/lighting/motivated-lighting ;
  DFI Rentals, "What Is Motivated Lighting?"
  https://www.dfirentals.com/news/what-is-motivated-lighting ;
  FilmDaft, "Motivated Lighting"
  https://filmdaft.com/what-is-motivated-lighting-definition-examples/
