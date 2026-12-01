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

## Fill light in one click (AMVFX add-on, v0.13.0)

The panel's **Scene Planning** box has **Add Fill Light + Direction
Arrow**: it creates an `AMVFX_FillLight` Sun light aimed at the plate
from the azimuth/elevation you set, plus a cool-blue
`AMVFX_FillArrow` cone floating between the light and the plate,
apex pointing along the light's travel direction — blue against the
key arrow's yellow, so the two lights read apart in the viewport
before you render. Re-running re-aims the same objects.

Defaults are the classic three-point fill: **azimuth 45°**
(front-right, on the opposite side of the camera from the 315° key),
**elevation 30°** (lower than the key, near camera height) and
**strength 1.5** — half the key's 3.0, the standard 2:1 key:fill
ratio. Five independent guides agree on the placement (see Sources):
the fill sits opposite the key at 30–45° off the camera axis, lower
than the key, and at about half its brightness — it lifts the
shadows the key leaves so they hold detail, without making shadows
of its own. Turn the fill down toward 0.75 (a 4:1 ratio) for
defined shape and gentle drama, or up toward 3.0 (1:1) for a flat,
even interview look — but a fill as strong as the key erases the
modelling the key just built, so 2:1 is the starting point, not a
rule. The same honest limits as the key apply: a Sun's location
does not affect the render, and its strength here is a planning
value, not a calibrated sun.

## Animating the fill light along an arc (AMVFX add-on, v0.13.0)

The panel's **Scene Planning** box has **Animate Fill Light on Arc**:
it drives the `AMVFX_FillLight` Sun along an arc around the plate,
so the fill direction itself moves during the shot — against the
key's arc. It needs the fill light first (the button above it), and
refuses in plain language when there is none.

The arc is centred on the panel fill azimuth at the panel elevation,
sweeping **Fill Light Arc** degrees (default 60°) from camera-left
toward camera-right — the opposite direction to the key, which
sweeps right-to-left — so the default 45° fill starts at 15° and
ends at 75°, crossing the front of the subject the other way. The
point is the ratio, not the path: as the key arcs one way and the
fill arcs the other, the key-to-fill ratio — and which side of the
subject holds the shadow — travels during the shot, instead of both
lights sliding the same way together and the lighting staying
effectively still. The arc curve (`AMVFX_FillPath`) and one
`AMVFX_FillArc_NN` empty per step are drawn on the stage, each empty
aimed at the plate centre, so the sweep reads in the viewport before
anything plays.

What it sets up, following the Blender manual — the same recipe as
the key-light arc, on its own curve:

- A **Follow Path** constraint on the fill, targeting the
  `AMVFX_FillPath` curve (curve-follow off — the aim comes from the
  Damped Track, not the curve tangent).
- A **Damped Track** constraint on the fill, aiming its -Z axis at
  the same `AMVFX_PlateTarget` empty at the plate centre the camera
  and the key aim at. Damped Track, not Locked Track, for the same
  reason as the key: the fill arc leaves the y=0 plane the camera
  paths live in (at elevation 30° the light sits 2.5 units above
  it), so a lock-Y track could never aim down at the plate. For a
  Sun light the unconstrained roll is irrelevant: only the -Z
  direction reaches the render.
- The curve becomes a path (`use_path`, `path_duration` = the frame
  count) and its **Evaluation Time** is keyframed 0 at the start
  frame and the frame count at the end frame — the same ramp as the
  key, camera and subject moves, both keys LINEAR, so give all four
  the same frame count and the key, the fill, the camera and the
  subject stay in step; give them different counts or start frames
  and the fill crosses while the key is still travelling, or after
  it.

Defaults: 60° arc, 48 frames starting at frame 1. Change **Fill
Light Arc** / **Fill Animation Frames** / **Fill Animation Start
Frame** and re-run to retime or widen the move; re-running rebuilds
the arc, replaces the two constraints and re-keys the curve (no
duplicates, no stacked F-curves). The same two honest limits as the
key arc: the direction arrow stays where Add Fill Light put it — it
marks the sweep centre (the panel azimuth/elevation), not the
light's current position, so read the arc curve for where the light
is mid-move — and the light's own location is zeroed when the
constraints are added (a Follow Path owner's location is used as an
offset from its position on the curve; a Sun's location does not
affect the render, so zeroing it costs nothing).

Also fixed in v0.13.0: re-adding the key light (or the camera) after
animating it used to leave its Follow Path + aim constraints in
place, so the static placement was treated as an offset from the
curve and the object ended up shifted off it. Re-adding now clears
the animation first — the button means "put it back at the panel
position, unanimated" — and says so in its report. The fill light
is built with the same guard from the start.

## Rim light in one click (AMVFX add-on, v0.14.0)

The panel's **Scene Planning** box has **Add Rim Light + Direction
Arrow**: it creates an `AMVFX_RimLight` Sun light aimed at the plate
from behind the subject, plus a warm-orange `AMVFX_RimArrow` cone
floating between the light and the plate, apex pointing along the
light's travel direction — orange against the key arrow's yellow
and the fill arrow's cool blue, so the three lights read apart in
the viewport before you render. Re-running re-aims the same objects.
The rim is the third light of the three-point rig, completing it:
it traces a thin edge of light around the hair and shoulders, which
pulls the subject away from the background and gives the frame
depth — without it, a subject against a dark background melts into
it.

Defaults are the classic three-point rim: **azimuth 225°**
(back-left, on the same side as the 315° key, about 45° behind the
subject), **elevation 45°** (above head height, so it catches hair
and shoulders) and **strength 1.5** — half the key's 3.0, the usual
back-light starting level. Six independent guides agree on the
shape (see Sources): behind the subject, above head height,
pointing back toward the camera side, starting at about half the
key. They disagree on one point — which side: Campus Technology
puts the back light on the same side as the key, about 45° behind
the subject, while MediaGear puts it roughly 45° opposite the key.
AMVFX defaults to the same-side reading because it is the one with
an explicit angle attached; if you prefer the opposite-side rim,
set **Rim Light Azimuth** to 135° and the arrow follows. Start low
and raise it until you see a clean edge: a rim as strong as the key
reads as a glow around the head, not separation. The same honest
limits as the key apply: a Sun's location does not affect the
render, and its strength here is a planning value, not a calibrated
sun. The rim is built with the re-add-clears-animation guard from
the start, like the fill.

## Animating the rim light along an arc (AMVFX add-on, v0.14.0)

The panel's **Scene Planning** box has **Animate Rim Light on Arc**:
it drives the `AMVFX_RimLight` Sun along an arc around the plate,
so the rim direction itself moves during the shot — with the key's
arc, against the fill's. It needs the rim light first (the button
above it), and refuses in plain language when there is none.

The arc is centred on the panel rim azimuth at the panel elevation,
sweeping **Rim Light Arc** degrees (default 60°) from camera-right
toward camera-left — the same direction as the key, which also
sweeps right-to-left — so the default 225° rim starts at 255° and
ends at 195°, crossing behind the subject while the key crosses in
front of it. The point is the pairing, not the path: as the key
and the rim travel together, the edge light stays on the key side
of the subject while the fill arcs the other way — the key-to-fill
ratio still travels, but the rim never leaves the key's side, so
the separation holds on the lit side for the whole move. The arc
curve (`AMVFX_RimPath`) and one `AMVFX_RimArc_NN` empty per step
are drawn on the stage, each empty aimed at the plate centre, so
the sweep reads in the viewport before anything plays.

What it sets up, following the Blender manual — the same recipe as
the key-light and fill-light arcs, on its own curve:

- A **Follow Path** constraint on the rim, targeting the
  `AMVFX_RimPath` curve (curve-follow off — the aim comes from the
  Damped Track, not the curve tangent).
- A **Damped Track** constraint on the rim, aiming its -Z axis at
  the same `AMVFX_PlateTarget` empty at the plate centre the camera,
  the key and the fill aim at. Damped Track, not Locked Track, for
  the same reason as the key: the rim arc leaves the y=0 plane the
  camera paths live in (at elevation 45° the light sits ~3.5 units
  above it), so a lock-Y track could never aim down at the plate.
  For a Sun light the unconstrained roll is irrelevant: only the -Z
  direction reaches the render.
- The curve becomes a path (`use_path`, `path_duration` = the frame
  count) and its **Evaluation Time** is keyframed 0 at the start
  frame and the frame count at the end frame — the same ramp as the
  key, fill, camera and subject moves, both keys LINEAR, so give
  all five the same frame count and the key, the fill, the rim, the
  camera and the subject stay in step; give them different counts
  or start frames and the rim crosses behind while the key is still
  travelling in front, or after it.

Defaults: 60° arc, 48 frames starting at frame 1. Change **Rim
Light Arc** / **Rim Animation Frames** / **Rim Animation Start
Frame** and re-run to retime or widen the move; re-running rebuilds
the arc, replaces the two constraints and re-keys the curve (no
duplicates, no stacked F-curves). The same two honest limits as the
key arc: the direction arrow stays where Add Rim Light put it — it
marks the sweep centre (the panel azimuth/elevation), not the
light's current position, so read the arc curve for where the light
is mid-move — and the light's own location is zeroed when the
constraints are added (a Follow Path owner's location is used as an
offset from its position on the curve; a Sun's location does not
affect the render, so zeroing it costs nothing).

## Background light in one click (AMVFX add-on, v0.15.0)

The panel's **Scene Planning** box has **Add Background Light +
Direction Arrow**: it creates an `AMVFX_BgLight` Sun light aimed at
the plate from low in front of it, plus a green `AMVFX_BgArrow` cone
floating between the light and the plate, apex pointing along the
light's travel direction — green against the key arrow's yellow, the
fill arrow's cool blue and the rim arrow's warm orange, so the four
lights read apart in the viewport before you render. Re-running
re-aims the same objects. The background light is the fourth light
of the four-point rig: it washes the backdrop behind the subject,
controlling how bright and how separated the background looks — the
thing that keeps the subject from melting into a dark backdrop, and
the usual place to put colour (a warm practical glow, a cool night
wash) for atmosphere.

Defaults are the classic four-point background wash: **azimuth 0°**
(straight in front, camera side), **elevation 20°** (low, near
floor level, so it washes the backdrop instead of shaping the
subject) and **strength 1.0** — a third of the key's 3.0, a wash
that lifts the backdrop without competing with the subject
lighting. Four independent guides agree on the job (see Sources):
the fourth light is aimed at the backdrop behind the subject, and
a single light behind the subject aimed at the wall is the usual
way to do it.

Why the wash sits in front, low, instead of behind the plate: a
Sun's position does not affect the render, only its direction (the
Blender manual says so — see Sources), and the backdrop the camera
sees is lit by light travelling toward it, away from the camera. A
light placed behind the plate would light only the backs of the
depth-layer planes, which the camera never sees — so the panel
default is front-low, where the wash actually reaches the backdrop
the camera sees. The panel azimuth stays adjustable: swing it to
45° and the wash comes in from camera-right, like a practical lamp
off to one side. Start at 1.0 and raise it until the backdrop
reads: a background wash as strong as the key flattens the frame
instead of separating it. The same honest limits as the key apply:
a Sun's location does not affect the render, and its strength here
is a planning value, not a calibrated sun. The background light is
built with the re-add-clears-animation guard from the start, like
the fill and the rim.

## Animating the background light along an arc (AMVFX add-on, v0.15.0)

The panel's **Scene Planning** box has **Animate Background Light
on Arc**: it drives the `AMVFX_BgLight` Sun along an arc around the
plate, so the backdrop wash itself moves during the shot — against
the key's arc, with the fill's. It needs the background light first
(the button above it), and refuses in plain language when there is
none.

The arc is centred on the panel background azimuth at the panel
elevation, sweeping **Background Light Arc** degrees (default 60°)
from camera-left toward camera-right — the opposite direction to
the key, which sweeps right-to-left — so the default 0° wash starts
at 330° and ends at 30°, crossing the 0°/360° seam in front of the
plate while the key crosses in front of the subject the other way.
The point is the pairing, not the path: as the key sweeps
right-to-left across the subject, the wash sweeps left-to-right
across the backdrop, so the background brightness travels the other
way to the subject lighting — the backdrop brightens on the side
the key is leaving. The arc curve (`AMVFX_BgPath`) and one
`AMVFX_BgArc_NN` empty per step are drawn on the stage, each empty
aimed at the plate centre, so the sweep reads in the viewport
before anything plays.

What it sets up, following the Blender manual — the same recipe as
the key-light, fill-light and rim-light arcs, on its own curve:

- A **Follow Path** constraint on the background light, targeting
  the `AMVFX_BgPath` curve (curve-follow off — the aim comes from
  the Damped Track, not the curve tangent).
- A **Damped Track** constraint on the background light, aiming its
  -Z axis at the same `AMVFX_PlateTarget` empty at the plate centre
  the camera, the key, the fill and the rim aim at. Damped Track,
  not Locked Track, for the same reason as the key: the background
  arc leaves the y=0 plane the camera paths live in (at elevation
  20° the light sits ~1.7 units above it), so a lock-Y track could
  never aim down at the plate. For a Sun light the unconstrained
  roll is irrelevant: only the -Z direction reaches the render.
- The curve becomes a path (`use_path`, `path_duration` = the frame
  count) and its **Evaluation Time** is keyframed 0 at the start
  frame and the frame count at the end frame — the same ramp as the
  key, fill, rim, camera and subject moves, both keys LINEAR, so
  give all six the same frame count and the key, the fill, the rim,
  the background light, the camera and the subject stay in step;
  give them different counts or start frames and the wash crosses
  the backdrop while the key is still travelling in front, or after
  it.

Defaults: 60° arc, 48 frames starting at frame 1. Change
**Background Light Arc** / **Background Animation Frames** /
**Background Animation Start Frame** and re-run to retime or widen
the move; re-running rebuilds the arc, replaces the two constraints
and re-keys the curve (no duplicates, no stacked F-curves). The
same two honest limits as the key arc: the direction arrow stays
where Add Background Light put it — it marks the sweep centre (the
panel azimuth/elevation), not the light's current position, so read
the arc curve for where the light is mid-move — and the light's own
location is zeroed when the constraints are added (a Follow Path
owner's location is used as an offset from its position on the
curve; a Sun's location does not affect the render, so zeroing it
costs nothing).

## Practical lamp in one click (AMVFX add-on, v0.16.0)

The panel's **Scene Planning** box has **Add Practical Lamp
(Visible Source)**: it stands a lamp on the ground plane in front of
the plate — a lamp the camera can see — so the background wash has a
source in frame. The four-point rig was complete after v0.15.0 but
sourceless: the background light is a Sun, directional and invisible
in frame, so the wash it throws has nothing in the shot to justify
it. The practical closes that gap.

What it builds, under one parent empty (`AMVFX_Practical`) so the
lamp moves as one:

- A **base disc** and a **stand** in dark metal, a **shade cone**
  (wider at the bottom, like a real lampshade) in warm dark fabric,
  and a **bulb sphere** sitting mid-shade with an emissive
  warm-tungsten material (`AMVFX_PracticalGlow`, about 2700 K,
  emission strength 5) — so the bulb glows without clipping the
  plate.
- A **Point light** (`AMVFX_PracticalLight`) inside the shade at the
  bulb, same warm colour, at the panel strength — 2.0 W by default,
  about an 800 lm LED bulb (Blender manual's "Power of Lights"
  table: 800 lm LED = 2.1 W, 1000 lm bulb = 2.9 W, candle = 0.05 W).
  A Point light's power is radiant flux in Watts, not the electrical
  watts on a bulb's box (manual, same page), so the panel value is a
  real-world power, not a planning fudge like the Sun strengths.

The split is the point, and it is the one the lighting guides agree
on (see Sources): the lamp is the alibi the audience reads, and the
hidden source from the same direction does the real lighting. A
practical is a working light fixture that appears in the frame; it
justifies where light comes from, adds depth and separation, and
tells the audience what kind of room this is — and the usual working
method is to dim the practical so its shade glows a stop or two
above the face instead of clipping, while a source from the same
direction models the face. The AMVFX lamp follows that split
honestly: the emissive bulb is the visible source, and the Point
light inside it — same colour, same position — is the worker that
throws the warm pool. Neither pretends to be the other.

Defaults: azimuth 0 (straight in front, camera side — where the
background wash comes from, so the lamp motivates that wash),
distance 2.5 (on the floor in front of the plate, inside the ground
plane's default depth of 4.0 — push it further out and extend the
ground plane to match), height 0.9 (a floor lamp against a 2-unit
plate), strength 2.0 W. Base, stand, shade and bulb all scale with
the height, so a taller lamp is the same lamp, bigger. Change the
props and re-run to move or resize it; re-running replaces the whole
lamp (no duplicates).

## Animating the practical lamp along the floor arc (AMVFX add-on, v0.17.0)

The panel's **Scene Planning** box has **Animate Practical Lamp
on Arc**: it drives the lamp along a floor arc with the background
wash, so the visible source travels with the light it motivates.
This retires the v0.16.0 limit — the lamp no longer stands still at
the sweep centre while the wash arcs across the backdrop. The
motivation now holds at the ends of the move as well as the centre,
because the lamp is where the wash is coming from at every frame,
not just the middle one.

What it builds:

- An `AMVFX_PracticalPath` curve through six sampled floor points
  (y = -1, the ground plane's height) at the lamp's own distance —
  the radius is the panel distance (2.5 by default), not the
  lights' 5.0, because a lamp is a thing in the room and the floor
  arc is the only arc it can take — centred on the panel lamp
  azimuth, sweeping 60° by default from camera-left toward
  camera-right, the **same direction as the background wash**,
  against the key, so the lamp and the wash travel together (the
  lamp's azimuth at every step equals the wash's azimuth at that
  step).
- One `AMVFX_PracticalArc_NN` empty per step, so the sweep reads in
  the viewport before anything plays. Unlike the lights' step
  empties, these are **not** aimed at the plate: they mark floor
  positions, and a floor position has no direction, so they stay
  unrotated.
- A **Follow Path** constraint on the lamp's parent empty
  (`AMVFX_Practical`) with curve-follow **off** — a lamp stays
  upright, it does not lean into its direction of travel — and
  **no aim constraint at all**: the Suns need a Damped Track to
  keep their -Z aimed at the plate, but a lamp has nothing to aim
  — its Point light is omnidirectional, and the base, stand, shade,
  bulb and Point light are all parented to the empty, so the whole
  lamp rides the curve as one. The parent's location is zeroed
  first (a Follow Path owner's location is used as an offset from
  its position on the curve); the children sit in local
  coordinates, so they follow it.
- The curve becomes a path (`use_path`, `path_duration` = the frame
  count) and its **Evaluation Time** is keyframed 0 at the start
  frame and the frame count at the end frame — the same ramp as the
  wash, the key, the fill, the rim, the camera and the subject
  moves, both keys LINEAR, so give all seven the same frame count
  and the lamp, the wash, the key, the fill, the rim, the camera
  and the subject stay in step; give them different counts or start
  frames and the lamp crosses the floor while the wash is still
  travelling, or after it.

Defaults: 60° arc, 48 frames starting at frame 1. Change
**Practical Lamp Arc** / **Practical Lamp Animation Frames** /
**Practical Lamp Animation Start Frame** and re-run to retime or
widen the move; re-running rebuilds the arc, replaces the
constraint and re-keys the curve (no duplicates, no stacked
F-curves). The lamp needs to exist first — the operator is refused
in plain language with no lamp yet, nothing half-applied.

Why the lamp moves at all: the guides agree that a practical
anchors the lighting — once a lamp is visible at the left of the
frame, light on faces had better come from the left (flashboards)
— and that a scene earns special attention to motivation when the
light itself changes during the scene (screenweaver: for moving
sources, sketch start and end positions with a curved arrow and a
timing note). Dfirentals puts it plainly: "Movement in the light
makes it believable" — fire flickers, TVs pulse, car headlights
pass by. A lamp that slides across the floor while the wash it
motivates slides across the backdrop is the same idea, planned:
the source moves, and the light moves with it. PremiumBeat's
follow-fill piece makes the same point from the other side: a
light that travels with the move keeps the subject separated from
the background instead of letting the background swallow it.

One honest limit remains: the lamp travels on the floor at its own
distance, while the wash rides at 5.0 in the air — the two arcs
share an azimuth at every step but not a radius, so the lamp is
the near, low source for a far, high wash, the same way a floor
lamp in a room motivates a wash thrown from further out. And the
lamp still cannot climb: a floor arc is the only arc a lamp in a
room can take, so an editor who wants the source to rise with the
wash is asking for a different fixture (a pendant, a sconce), not
a floor lamp.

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
- Three-point lighting fill placement (opposite side of the camera
  from the key, 30–45° off-axis, lower than the key near camera
  height, about half the key's brightness — the 2:1 key:fill ratio)
  — five guides agree, checked 2026-11-27: LibreTexts, "Chapter 12:
  Three-Point Lighting"
  https://human.libretexts.org/Bookshelves/Theater_Film_and_Storytelling/Lighting_for_Digital_Film_(Smith)/01%3A_Chapters/1.12%3A_Three-Point_Lighting ;
  Wikipedia, "Three-point lighting"
  https://en.wikipedia.org/wiki/Three-point_lighting ; LibreTexts,
  "9.6: Lighting Design"
  https://human.libretexts.org/Bookshelves/Theater_Film_and_Storytelling/Video_Production_Handbook/09%3A_Lighting/9.06%3A_Lighting_Design ;
  StudioBinder, "Three-Point Video Lighting"
  https://www.studiobinder.com/blog/three-point-lighting-setup/ ;
  Artlist, "Everything You Need to Know About the 3-Point Lighting
  Setup"
  https://new-blog.artlist.io/blog/everything-you-need-to-know-about-the-3-point-lighting-setup/ .
- Three-point lighting rim/back-light placement (behind the subject,
  above head height, pointing back toward the camera side, starting
  at about half the key's brightness) — six guides agree on the
  shape, checked 2026-11-28, and disagree on the side: Campus
  Technology, "How To Set up Three-Point Lighting for a Single
  Subject" (back light ~45° behind the subject, on the same side as
  the key)
  https://campustechnology.com/articles/2014/05/28/how-to-set-up-three-point-lighting-for-a-single-subject.aspx ;
  ExpertPhotography, "How to Use a 3 Light Setup for Photography"
  (rim light about 45° behind the subject)
  https://expertphotography.com/3-point-lighting ; Filmmaking
  Central, "Three-Point Lighting: Setup, Diagram and Examples"
  (backlight behind and above, raises a clean rim on hair and
  shoulders)
  https://www.filmmakingcentral.com/three-point-lighting-setup-diagram-examples ;
  FrancalvoActor, "What Is the Three-Point Lighting Rule"
  (backlight at a 45° angle above the subject, lower intensity than
  the key)
  https://francalvoactor.com/what-is-the-3-lighting-rule/ ; MediaGear,
  "Master the 3-Point Video Lighting Setup" (back light ~45° opposite
  the key, slightly above head height, start low)
  https://mediagear.ee/three-point-lighting-for-video/ ; AuraFocus
  Studio, "Three-point lighting on a budget" (back light behind and
  above, about half the key's brightness as a starting level, per
  Nearstream)
  https://aurafocusstudio.com/three-point-lighting-on-a-budget-settings-that-work/ .
  AMVFX defaults to the same-side-as-key reading (azimuth 225 with
  the 315 key); the opposite-side reading is azimuth 135.
- Four-point lighting background-light placement (a fourth light
  aimed at the backdrop behind the subject, controlling how bright
  and how separated the background looks; a single light behind
  the subject aimed at the wall works; coloured background lights
  add atmosphere) — four guides agree, checked 2026-11-29:
  Sequence Handbook, "Lighting" (background lighting added to a
  three-point scheme makes the classic four-point scheme)
  https://sequence-user-docs.vercel.app/handbook/production/lighting ;
  HSM University, "Simple lighting setups for video" (a fourth
  light often lights the background)
  https://www.hsmuniversity.org/us/course/cine-101-moving-image-production-i/lesson-7-simple-lighting-setups-for-video ;
  tutkit, "Perfect videography: Three-Point-Light" (the background
  light sets the subject apart and creates depth; coloured lights
  in the background add atmosphere)
  https://www.tutkit.com/en/text-tutorials/18302-perfect-videography-three-point-light ;
  TacticalGearGuy, "How to Set Up a Portrait Lighting Kit" (light
  the background separately; a single flash behind the subject
  aimed at the wall works)
  https://tacticalgearguy.com/?p=41868 .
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
- Practical lamps / motivated lighting — a practical is a working
  light fixture visible in frame; it justifies the light, adds depth
  and separation, and tells the audience the room; the lamp is
  usually the alibi, not the worker (dim the practical so the shade
  glows 1–3 stops above the face, let a source from the same
  direction do the real lighting); warm tungsten ~2700 K reads
  domestic. Four guides agree, checked 2026-11-30: LibreTexts,
  "Chapter 13: Motivational Lighting"
  https://human.libretexts.org/Bookshelves/Theater_Film_and_Storytelling/Lighting_for_Digital_Film_(Smith)/01%3A_Chapters/1.13%3A_Motivational_Lighting ;
  DFI Rentals, "What Is Motivated Lighting?"
  https://www.dfirentals.com/news/what-is-motivated-lighting ;
  DFI Rentals, "Practical Lighting for Film: Bulbs, Dimmers &
  Tunable LEDs"
  https://www.dfirentals.com/news/practical-lighting-film-bulbs-dimmers-tunable-leds ;
  HSM University, "Practicals and practical integration" (CINE-221
  Lesson 6)
  https://www.hsmuniversity.org/us/course/cine-221-lighting-ii-motivated-and-naturalistic-lighting/lesson-6-practicals-and-practical-integration
- Moving practicals / moving sources — a practical anchors the
  lighting, so a visible source and the light it motivates must
  travel together: once a lamp is visible at the left of the frame,
  light on faces had better come from the left; for moving sources,
  sketch start and end positions with a curved arrow and a timing
  note; "Movement in the light makes it believable" (fire flickers,
  TVs pulse, car headlights pass by); a light that travels with the
  move keeps the subject separated from the background. Three
  guides agree, checked 2026-12-01: DFI Rentals, "What Is
  Motivated Lighting?"
  https://www.dfirentals.com/news/what-is-motivated-lighting ;
  Screenweaver, "Motivated lighting"
  https://www.screenweaver.ai/film-techniques/lighting/motivated-lighting ;
  PremiumBeat, "Follow Fill: The Simple Solution to Lighting a
  Difficult Scene"
  https://www.premiumbeat.com/blog/light-moving-subjects-follow-fill/ ;
  plus Flashboards, "Practical Lighting in Film"
  https://flashboards.yaroflasher.com/learn/lighting/practical-lighting/
- Blender manual, "Light Objects" / "Power of Lights" — a Point
  light's power is in Watts (radiant flux, not electrical watts);
  the manual's table: candle 0.05 W, 800 lm LED bulb 2.1 W, 1000 lm
  bulb 2.9 W, 1500 lm PAR38 floodlight 4 W, 5000 lm car headlight
  22 W; Sun strength is in W/m² (clear sky ~1000).
  https://docs.blender.org/manual/en/latest/render/lights/light_object.html
- Versions, checked 2026-12-01: Blender 5.3.0 (10 Nov 2026) is still
  the current release (blender.org, Linux Journal, 80.lv agree);
  5.2.5 LTS and 4.5.17 LTS maintenance releases (23 Nov 2026,
  endoflife.date agrees) are bug fixes only. No API change affecting
  the add-on. (Gradio 6.32.0, 12 Nov 2026, is still the latest
  stable — 7.0.0.dev0 is a pre-release — so the
  `gradio>=6.32.0` pin stands.)
