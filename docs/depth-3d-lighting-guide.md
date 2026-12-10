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
from the azimuth/elevation you set, plus a pale-warm `AMVFX_LightArrow`
cone floating between the light and the plate, apex pointing along
the light's travel direction — so the key direction reads in the
viewport before you render. The arrow takes the key's gel (pale warm
by default — see "Gelling the key, fill and rim" below). Re-running re-aims the same objects.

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
from the azimuth/elevation you set, plus a pale-cool
`AMVFX_FillArrow` cone floating between the light and the plate,
apex pointing along the light's travel direction — pale cool against the
key arrow's pale warm, so the two lights read apart in the viewport
before you render. The arrow takes the fill's gel (pale cool by
default — see "Gelling the key, fill and rim" below). Re-running re-aims the same objects.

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
light's travel direction — orange against the key arrow's pale warm
and the fill arrow's pale cool, so the three lights read apart in
the viewport before you render. The arrow takes the rim's gel
(orange by default — see "Gelling the key, fill and rim" below). Re-running re-aims the same objects.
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
light's travel direction — green against the key arrow's pale warm, the
fill arrow's pale cool and the rim arrow's warm orange, so the four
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

## A second background wash from the other side (AMVFX add-on, v0.18.0)

The panel's **Scene Planning** box has **Add Second Background Wash
+ Direction Arrow**: it creates an `AMVFX_BgLight2` Sun light aimed
at the plate from low *behind* it, plus a magenta `AMVFX_Bg2Arrow`
cone floating between the light and the plate, apex pointing along
the light's travel direction — magenta against the first wash
arrow's green, the key arrow's pale warm, the fill arrow's pale cool
and the rim arrow's warm orange, so the five lights read apart in
the viewport before you render. Re-running re-aims the same
objects.

Defaults are the second head of the even background pair:
**azimuth 180°** (directly behind the plate — the other side of the
stage from the first wash), **elevation 20°** (low, near floor
level, like the first wash) and **strength 1.0** — the *same* as the
first wash, not half of it. The studio rule for an evenly lit
backdrop is two identically powered heads, one on each side of it
at about 45° off the backdrop's middle: if the light from each head
is the same at the centre, the light is even across the whole area
(see Sources). The direct method is the same idea stated plainly —
two lights aimed straight at the backdrop, one from each side —
and a backdrop light may sit directly behind the subject or to one
side. The AMVFX pair follows that rule: two washes, equal power,
opposite sides.

The honest limit, stated plainly because it decides what the
second wash is for: a Sun behind the plate cannot light the
plate's front faces. The backdrop the camera sees is lit by light
travelling toward it, away from the camera, so a wash from behind
lights only the backs of the depth-layer planes — which the camera
never sees — and the ground plane in front of the plate. What you
see from the second wash is a pool of light on the floor in front
of the plate, spilling in from behind the subject, plus the
separation a second head gives the backdrop from the other side.
It is a back wash, not a second front wash, and it does not replace
the first wash: the first wash is the one that lifts the backdrop
the camera sees. The magenta arrow is the gelled second wash of
the studio guides — a blue gel high on one side and a purple gel
low on the other is the colour-split background — so use the second
wash for the colour the first wash is not carrying: since v0.19.0
both washes take a gel colour from the panel (see "Gelling the two
washes" below), magenta on the second wash and green on the first
by default.

**Animate Second Background Wash on Arc** drives the `AMVFX_BgLight2`
Sun along an arc around the plate, so the back wash itself moves
during the shot — against the first wash's arc, with the key's. It
needs the second wash first (the button above it), and refuses in
plain language when there is none.

The arc is centred on the panel second-wash azimuth at the panel
elevation, sweeping **Second Wash Arc** degrees (default 60°) from
camera-right toward camera-left — the opposite direction to the
first wash, which sweeps left-to-right — so the default 180° wash
starts at 210° and ends at 150°, behind the plate, while the first
wash crosses in front of it the other way. The point is the
crossing: as the first wash sweeps left-to-right across the front
of the backdrop, the second wash sweeps right-to-left across the
back of it, so the backdrop brightness travels both ways at once
instead of sliding one way together — and the key sweeps the same
way as the back wash, so the subject lighting and the back wash
move together while the front wash moves against both. The arc
curve (`AMVFX_Bg2Path`) and one `AMVFX_Bg2Arc_NN` empty per step
are drawn on the stage, each empty aimed at the plate centre, so
the sweep reads in the viewport before anything plays.

What it sets up, following the Blender manual — the same recipe as
the first wash's arc, on its own curve:

- A **Follow Path** constraint on the second wash, targeting the
  `AMVFX_Bg2Path` curve (curve-follow off — the aim comes from the
  Damped Track, not the curve tangent).
- A **Damped Track** constraint on the second wash, aiming its -Z
  axis at the same `AMVFX_PlateTarget` empty at the plate centre
  the camera, the key, the fill, the rim and the first wash aim at.
  Damped Track, not Locked Track, for the same reason as the first
  wash: the second-wash arc leaves the y=0 plane the camera paths
  live in (at elevation 20° the light sits ~1.7 units above it), so
  a lock-Y track could never aim down at the plate. For a Sun light
  the unconstrained roll is irrelevant: only the -Z direction
  reaches the render.
- The curve becomes a path (`use_path`, `path_duration` = the frame
  count) and its **Evaluation Time** is keyframed 0 at the start
  frame and the frame count at the end frame — the same ramp as the
  first wash, the key, the fill, the rim, the camera and the
  subject moves, both keys LINEAR, so give all seven the same frame
  count and the key, the fill, the rim, the two washes, the camera
  and the subject stay in step; give them different counts or start
  frames and the back wash crosses behind the plate while the front
  wash is still travelling in front, or after it.

Defaults: 60° arc, 48 frames starting at frame 1. Change **Second
Wash Arc** / **Second Wash Animation Frames** / **Second Wash
Animation Start Frame** and re-run to retime or widen the move;
re-running rebuilds the arc, replaces the two constraints and
re-keys the curve (no duplicates, no stacked F-curves). The same
two honest limits as the first wash's arc: the direction arrow
stays where Add Second Background Wash put it — it marks the sweep
centre (the panel azimuth/elevation), not the light's current
position, so read the arc curve for where the light is mid-move —
and the light's own location is zeroed when the constraints are
added. The practical lamp does **not** move with the second wash:
it travels with the first (front) wash, which is the light it
motivates — the lamp stands where the front wash comes from, and
the back wash has no visible source in frame, by design.

## Gelling the two washes (AMVFX add-on, v0.19.0)

The panel's **Scene Planning** box has **Background Light Gel** and
**Second Wash Gel**: each wash takes a gel colour, and the Sun light
and its direction arrow take the *same* gel — so the colour you see
on the arrow is the colour the wash throws at the backdrop, and the
arrow still shows which light is which. Re-running the Add button
with a different gel re-colours the same Sun and the same arrow (no
duplicates); the animated arc does not touch the colour, so a gelled
wash keeps its gel while it sweeps.

Defaults are the colour split the two washes already showed: **green**
on the first wash, **magenta** on the second — the high-energy
modern pair. Picking **None (white)** on both gels gives back the
plain even white backdrop the two washes threw before gels existed.
The panel offers eleven gels: None (white), Green, Magenta, Blue,
Orange, Red, Teal, Purple, Warm (pale CTO), Cool (pale CTB) and
Warm tungsten (~2700 K) — the last three are the correction gels
added for the three-point rig (v0.20.0) and the lamps (v0.24.0).

The pairs the studio guides agree on — complementary colours on the
wheel, one from each side of the backdrop:

- **Green + magenta** (the default) — high-energy and modern, the
  look that reads as music video and fashion work.
- **Blue + orange** — the most popular complementary pair: cool blue
  on one side, warm orange on the other, dusk light against a cool
  backdrop, and flattering on skin if any of it spills forward.
- **Red + teal** — the cinema split; red-and-teal is the colour
  relation audiences read as film.
- **None + none** — the even white backdrop, for when the colour
  belongs in the grade, not on the stage.

Two cool tones together, or two warm tones together, are additive
rather than contrasting — the split needs one colour from each side
of the wheel, or two colours from opposite sides. And gel the
background washes, not the key: the subject stays neutrally lit
while the colour lives behind them, which is what keeps skin tones
believable — the guides agree that gelling the key turns the face
the gel's colour, which only works when the whole shot is stylised.

Two honest limits. First, the gel colours are **planning colours,
not measured gel spectra**: a real Rosco or Lee gel is a spectral
transmission curve, not one RGB triple, so the exact hue is finished
in the grade — the gel picks the colour relation (which side is cool,
which is warm, how split the backdrop is), not the final grade.
Second, a saturated gel eats light output — the deeper the colour,
the less light gets through — so a gelled wash reads dimmer than the
same wash white at the same strength; turn the wash's strength up,
or accept the deeper colour, rather than expecting the same
brightness. A grey backdrop reads a gel's colour better than a white
one, and better than a coloured one fighting it.

## Gelling the key, fill and rim (AMVFX add-on, v0.20.0)

The panel's **Scene Planning** box has **Key Light Gel**, **Fill Light
Gel** and **Rim Light Gel**: each of the three-point lights takes a gel
colour, and the Sun light and its direction arrow take the *same* gel
— so the colour you see on the arrow is the colour the light throws
at the subject, and the arrow still shows which light is which.
Re-running the Add button with a different gel re-colours the same
Sun and the same arrow (no duplicates); the animated arc does not
touch the colour, so a gelled light keeps its gel while it sweeps.

Defaults are the **warm-key / cool-fill split** the studio guides
describe: **Warm (pale CTO)** on the key, **Cool (pale CTB)** on the
fill, **Orange** on the rim. The split is the classic tungsten-key +
daylight-fill look: the warm key flatters skin, and the pale cool
fill makes the warm key read warm by contrast, while the warm rim
restores warmth at the edges — the guides' baseline rule is that a
cool gelled light wants a warm kicker at the back, about half the
key's power, and the rim *is* that light, at half the key's strength.

The key's gel is kept **light on purpose**: Warm is about a quarter
CTO, not the full orange. A full CTO on the key, with a daylight
white balance, turns the face saturated orange; a quarter CTO simply
warms it. The same restraint applies to the fill: a saturated blue
fill flattens warm skin and reads sickly, so the fill's Cool is a
pale blue, not the full blue in the panel. The rim can carry a fuller
warm — it lights hair and shoulders, not the face — so its default
is the full Orange, the colour its arrow already was.

That is also why the wash section above says "gel the background
washes, not the key": a *saturated* gel on the key turns the face
the gel's colour, which only works when the whole shot is stylised.
The pale Warm default is the exception the guides allow — a light
correction gel on the key, not a creative colour. If you do want the
stylised look, the panel offers it: put Orange or Red on the key and
the face takes it, deliberately. Picking **None (white)** on all
three gels gives back the plain white rig the three-point lights
threw before gels existed.

The panel offers eleven gels: None (white), Green, Magenta, Blue,
Orange, Red, Teal, Purple, Warm (pale CTO), Cool (pale CTB) and
Warm tungsten (~2700 K) — the last one is the lamps' gel, added in
v0.24.0. The two new ones — Warm and Cool — are correction gels, not creative
colours: they shift colour temperature a little, the way a quarter
CTO or a quarter CTB would on a real light. They are available on
the washes too, for a wash that only needs warming or cooling.

The honest limits from the wash section apply here as well: the gel
colours are **planning colours, not measured gel spectra**, and a
saturated gel eats light output — a full blue fill costs far more
light than a pale cool one (blue gels cost the most, because a light
has relatively little blue to spare once the red and green are
filtered out), so turn the strength up, or accept the deeper colour,
rather than expecting the same brightness.

## Lighting presets in one click (AMVFX add-on, v0.21.0)

The panel's **Scene Planning** box has **Lighting Preset** and
**Apply Lighting Preset**: pick a preset, press Apply, and all five
lights — key, fill, rim and both background washes — take the
preset's azimuth, elevation, strength and gel at once, and both
practical lamps take the preset's gel and strength too (v0.25.0),
so the visible sources match the look: a preset that set the
washes green + magenta while leaving both lamps warm tungsten
would leave the alibi and the worker disagreeing. The rig starts
from a known look instead of five separate dials, and the preset
only ever touches those twenty-four values: arcs, frame counts
and the lamps' positions are yours, and a preset never touches
them. Any of the five lights — or either lamp — already in the
scene is re-placed in place (Sun energy and colour and the arrow's
gel change with it; a lamp's bulb and its Point light take the
preset's gel and watts); a light or lamp not in the scene yet
takes the preset when it is added. Re-placing a light or a lamp
is the same as pressing its Add button again, so it also clears
that light's or lamp's arc animation, if it had one — the preset
sets a look, not a move.

**Interview** is the rig's default look, named: a soft key 45
degrees off the camera axis and 45 degrees up, a fill on the
opposite side near camera height at half the key (the 2:1 key:fill
ratio the interview guides quote), a rim behind at half the key,
and the two washes at a third of the key in the green + magenta
split, warm key against cool fill. Applying Interview to a fresh
panel changes nothing — it is the look the panel already ships.
Both lamps stay warm tungsten at full strength, the domestic room
the interview look assumes.

**Music video** is the same geometry turned up: the key takes a
saturated orange gel and the fill a full blue one — the
complementary pair the music-video guides name (blue on the key
and orange on the fill reads dark and eerie; orange on the key and
blue on the fill reads warmer, which is the one used here) — the
fill drops to a third of the key so the contrast bites, the rim
runs near the key's strength in magenta so the edge pops off the
background, and both washes run at 1.5 in the green + magenta split
so the colour lives behind the subject too. Coloured gels and haze
are the music-video look the guides describe; the preset supplies
the colour, and the haze is still yours to add. The lamps join the
colour: the first takes a warm gel, the second a saturated magenta
— the magenta bulb matches the back wash it motivates, so the
visible source and the wash agree.

**Noir** is low-key 15:1: a hard key, steep (60 degrees up, at the
top of the 45–60 degree band the noir guides quote) and off to one
side, almost no fill — 0.2 against a 3.0 key, so the shadow side
goes nearly black — a strong rim for separation (the backlight the
noir checklist keeps), and the background washes dropped to 0.3 so
the backdrop falls off into darkness. No gels on the Suns: noir is
white hard light and shadow, and a gelled key would tint the one
face the frame has. The lamps are the exception the noir guides
themselves name: a low-powered practical with a warm bulb, kept
dim, is the single pool of light in the dark room — so both lamps
drop to a warm gel at 0.5 W, a quarter of their interview
strength.

The honest limit is the same one as the gels: a preset is a
starting point, not a grade. The ratios are the guides' numbers
(2:1 interview, 15:1 noir), but how dark a ratio *looks* depends
on exposure and the grade, and the right move after applying a
preset is still to look at the frame and move one light.

## Riding the whole rig: the master dimmer (AMVFX add-on, v0.26.0)

The panel's **Scene Planning** box has a **Rig Master Dimmer**
slider: one exposure control for the whole rig. It scales all five
Suns and both practical lamps' Point lights — and the bulbs' glow —
by the same factor, live as you drag, so every ratio you dialled in
survives the ride: the 2:1 key:fill stays 2:1, the wash pair stays
even, a noir 15:1 stays 15:1. Gels and positions are untouched, and
the panel strengths themselves never change — the dimmer is a
multiplier on top of them, so returning it to **1.0** restores the
exact rig. **0.5** is one stop down, **2.0** is one stop up, and
**0** is a blackout that changes no programmed level. This is the
lighting-console grand master idea — one fader scaling every
fixture's intensity proportionally while colour and position
attributes stay put — widened past 100% so the rig can also be
ridden up against a brighter grade. A lighting preset never
touches the dimmer (a grand master is not stored in a cue), so
applying Noir while dimmed to 0.5 gives you noir at half exposure,
and a light or lamp added while dimmed takes the dimmer when it is
added.

The honest limit: the dimmer scales the rig, not the plate. The
plate's own material still shows its baked-in lighting, so riding
the dimmer changes how the planned rig reads against the shot, not
the shot itself — it is an exposure-planning tool, not a relight.

## Gelling the practical lamps (AMVFX add-on, v0.24.0)

The panel's **Scene Planning** box has **Practical Lamp Gel** and
**Second Practical Lamp Gel**: each lamp's bulb takes a gel colour,
and the bulb AND its Point light take the *same* gel — so the glow
you see on the bulb is the colour the lamp throws at the room, and
the two never disagree. Re-running the Add button with a different
gel re-colours the same bulb and the same Point light (no
duplicates); the animated arc does not touch the colour, so a gelled
lamp keeps its gel while it sweeps. A preset DOES set the lamp gels
— and their strengths — since v0.25.0 (see "Lighting presets in one
click" above): Interview keeps them tungsten + tungsten, Music video
takes them warm + saturated, Noir drops them to a dim warm bulb.
What a preset never touches is where the lamps stand, or their arcs
and frame counts.

A gel on a lamp is a different thing from a gel on a Sun: there is
no sheet in front of the bulb, the bulb *is* the colour. A tungsten
bulb is a domestic lamp; a cool bulb is a daylight bulb; a red bulb
is a red bulb. That is why the panel gains one new gel for the
lamps, **Warm tungsten (~2700 K)**, which is the bulb colour the
lamps already had — both lamps default to it, so the default look of
the stage is unchanged, and picking **None (white)** on a lamp gives
a plain white bulb and a plain white light.

Defaults are tungsten + tungsten, on purpose. The recommended pair
is **tungsten + cool** — a warm 2700 K lamp in front and a cool
daylight bulb behind — the opposite-temperature pair, one warm
domestic bulb and one cool daylight bulb in the same room. The
guides agree on the numbers behind it: household bulbs sit around
2700–2900 K, studio tungsten at 3200 K, daylight at 5600 K, and a
room lit by a window and a tungsten lamp contains two temperatures
at once. The guides also agree on the catch, and it is the honest
limit of this piece: **no single white balance neutralises both
lamps at once**, so one lamp will always render blue or orange
against the other. The fix happens on set, not in the grade — gel
one source to match the other, turn one off, or overwhelm it — and
here the mixed temperature *is* the look: the editor picks which
lamp reads "right" and lets the other read as colour contrast, the
way a warm practical against a cool window reads in a real room.
One guide's rule is worth keeping in mind while you do it: if you
are dressing a set, buy every practical in a room at the same
Kelvin — matching is the default, mixing is the deliberate choice,
and the panel defaults to matching.

Two more honest limits. First, each lamp has its **own glow
material** (`AMVFX_PracticalGlow` and `AMVFX_Practical2Glow`): the
two lamps used to share one, which would have meant gelling one
lamp re-coloured the other's bulb too — the split is what makes the
two gels independent, and it is why the shade and metal materials
stay shared (they are the same kind of fixture) while the glow does
not. Second, the gel colours are **planning colours, not measured
bulb spectra**, the same limit as the wash and key gels: a real
2700 K bulb is a spectral curve, not one RGB triple, so the exact
hue is finished in the grade — the gel picks the colour relation
(which lamp is warm, which is cool), not the final grade. And a
saturated gel on a lamp eats light output like any gel — a red bulb
throws less light than a tungsten one at the same watts — so turn
the lamp's strength up, or accept the deeper colour.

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

## A second practical lamp, behind the plate (AMVFX add-on, v0.22.0)

The panel's **Scene Planning** box has **Add Second Practical
Lamp (Back Wash Source)**: it stands a second lamp on the ground
plane **behind** the plate — the same lamp, built twice — so the
second background wash has a visible source in frame too. The
four-point rig got its second wash in v0.18.0, an even pair with
the first, but the back wash was still sourceless: a wash thrown
from behind the plate by an invisible Sun, with nothing in the
shot to justify it. The first lamp did this job for the front
wash; the second lamp does it for the back wash, on the other
side of the stage.

What it builds, under one parent empty (`AMVFX_Practical2`) so the
lamp moves as one:

- A **base disc** and a **stand** in dark metal, a **shade cone**
  (wider at the bottom, like a real lampshade) in warm dark fabric,
  and a **bulb sphere** sitting mid-shade — the same parts, the
  same proportions, the same scaling with height as the first
  lamp, so a taller second lamp is the same lamp, bigger.
- The same **emissive warm-tungsten bulb** (`AMVFX_PracticalGlow`,
  about 2700 K, emission strength 5) and the same **Point light**
  (`AMVFX_Practical2Light`) inside the shade at the bulb, same
  warm colour, at the panel strength — 2.0 W by default, about an
  800 lm LED bulb. The two lamps share the bulb, shade and metal
  materials: they are the same kind of fixture in the same room.

Defaults: azimuth 180 (directly behind the plate — where the
second wash comes from, so the lamp motivates that wash), distance
2.5 (on the floor behind the plate, inside the ground plane's
default depth of 4.0 — push it further out and extend the ground
plane to match), height 0.9 (a floor lamp against a 2-unit plate),
strength 2.0 W. Re-running replaces the whole lamp (no
duplicates) and never touches the first lamp, and re-placing the
first lamp no longer deletes the second: the two clears match only
their own names, which is also the v0.22.0 bug fix (see below).

Why two lamps: the guides agree that two practicals sell a room
better than one. Tal Lazar's MZed setup is lit, to the audience's
eye, by two lamps in frame (cined.com), and StudioBinder's
motivated-lighting piece points at *Get Out*, where the light on
the character seems to come from the practicals of the two lamps
on both sides. One practical gives you a look; two gives you a
place (elabsai) — and a dark lamp in frame with a face lit from
the camera is a lie (melies.co), so each lamp earns its place by
actually throwing its warm pool. The AMVFX pair follows that
split honestly on both sides: each lamp is the alibi the audience
reads, and the Point light inside its shade is the worker that
throws the pool. The two lamps straddle the plate — the first in
front at azimuth 0, the second behind it at azimuth 180, the same
distance out — the way the two washes straddle the backdrop.

Two honest limits, both on purpose. First, the second lamp is
warm tungsten like the first, even though its wash's gel is
magenta by default: the wash gels are planning colours for the
Suns, not the lamps' bulbs — the first lamp stays warm while its
wash is green, so the second lamp stays warm while its wash is
magenta. A lamp whose bulb matched its wash's gel would be a
different fixture (a coloured practical, a neon), not the same
lamp built twice; if an editor wants the two lamps at opposite
colour temperatures, that is a gel-for-lamps piece, not this one.
Second, the second lamp does not travel yet: it stands still at
the second wash's sweep centre while the second wash arcs across
the backdrop, the same standing-start the first lamp had in
v0.16.0 before its animation landed in v0.17.0. Animating the
second lamp along a floor arc with the back wash — right-to-left,
with the key, against the first wash — is the next stone.

### Bug fix in this version: re-placing the first lamp deleted the second

`_clear_practical` matched the bare `"AMVFX_Practical"` prefix,
which `"AMVFX_Practical2..."` starts with — so the moment the
second lamp existed, re-placing the first lamp deleted it (parent,
parts and Point light) with no warning. The clear now matches
exact part names or the `"AMVFX_Practical_"` prefix, so the two
clears can only ever delete their own lamp. The headless test
pins it both ways: re-place the first lamp and the second lamp
survives intact at (0, -1, -2.5); re-place the second and the
first survives intact at (0, -1, 2.5).

## Animating the second practical lamp with the back wash (AMVFX add-on, v0.23.0)

The panel's **Scene Planning** box has **Animate Second Practical
Lamp on Arc**: it drives the second lamp along a floor arc of its
own, behind the plate, with the second background wash — so the
back wash's visible source travels with the light it motivates, the
way the first lamp already travels with the front wash. The second
lamp stood still at the sweep centre in v0.22.0 while its wash arced
across the backdrop; the motivation held at the centre and drifted
at the ends, the same cheat as on a real set, where the practical
stays put and the working light moves. This stone closes that drift
on the other side.

What it builds, from the panel props (`practical2_arc` 60,
`practical2_frames` 48, `practical2_start_frame` 1 by default):

- An `AMVFX_Practical2Path` curve through the sampled floor arc —
  on the ground plane (y = -1) at the lamp's own distance (2.5 by
  default), centred on the panel lamp azimuth (180 by default) —
  plus one `AMVFX_Practical2Arc_NN` empty per sampled step, so the
  sweep reads in the viewport before anything plays. The step
  empties are deliberately unrotated: they mark floor positions,
  and a floor position has no direction.
- A Follow Path constraint on the `AMVFX_Practical2` parent empty
  (curve-follow off — a lamp stays upright, it does not lean into
  its direction of travel) and **no aim constraint**: the Point
  light inside the shade is omnidirectional, so there is nothing
  to aim, and the base, stand, shade, bulb and Point light are all
  parented to the empty, so the whole lamp rides the curve as one.
  The parent's location is zeroed first (Follow Path offset rule),
  and the curve's Evaluation Time is keyframed 0 at the start
  frame and `frames` at the end frame, both LINEAR — the same ramp
  as the other eight moves, so all nine stay in step at equal
  frame counts.

Which way it sweeps, and why it matters: the second lamp starts at
azimuth + arc/2 and ends at azimuth − arc/2 — **right-to-left**,
with the key and the second wash, against the first wash and the
first lamp. The default centre azimuth 180 with a 60-degree arc
starts at 210 and ends at 150, behind the plate. The two lamps
cross each other while the key and the back wash move the same way,
so the pair of lamps and the pair of washes travel as a matched
set: each wash has its lamp, and each lamp moves with its wash.
Re-running rebuilds the arc and replaces the constraint and keys
(no duplicates); a missing lamp is refused in plain language; and
re-adding the lamp after animating it removes the whole stale arc —
curve object, curve datablock and step empties — the v0.22.0 clear
wired ahead of this stone, now exercised by the headless test. The
first lamp's move is never disturbed: the two animations are
independent, and the test pins that the first lamp stays on its
path while the second lamp is re-added and re-animated.

Why the guides want this move: a practical anchors the lighting —
once a lamp is visible at the left of the frame, light on faces had
better come from the left (flashboards) — and a scene earns special
attention to motivation when the light itself changes during the
scene, because a character acts on the source and the image changes
with them (screenweaver: for moving sources, sketch start and end
positions with a curved arrow and a timing note). Dfirentals puts it
plainly: "Movement in the light makes it believable" — fire
flickers, TVs pulse, car headlights pass by. NoFilmSchool's
continuity rule is the other half: lighting must stay consistent
from shot to shot unless there is a narrative reason for a change —
a lamp that stays put while its wash travels is exactly the
unexplained shift the rule warns against. A lamp that slides across
the floor behind the plate while the back wash it motivates slides
across the backdrop is the same idea, planned, on the other side.

One honest limit, carried over from the first lamp: the second
lamp's bulb stays warm tungsten even while its wash is magenta by
default — the wash gels are planning colours for the Suns, not the
lamps' bulbs. A lamp whose bulb matched its wash's gel would be a
different fixture (a coloured practical, a neon), not the same lamp
built twice.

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
- Two background lights / a second wash from the other side (an
  evenly lit backdrop needs two identically powered heads, one on
  each side at about 45° off the backdrop's middle; the direct
  method is two lights aimed at the backdrop, one from each side;
  a backdrop light may sit directly behind the subject or to one
  side; high-key is two lights on opposite sides toward the
  backdrop) — four guides agree, checked 2026-12-02:
  Layers Magazine, "Photographer's Lighting Handbook: Lighting
  Backgrounds" (evenly lighting a background requires at least two
  identically powered heads, both delivering the same amount of
  light at the centre of the background, from positions on either
  side of it)
  https://layersmagazine.com/lighting-backgrounds.html ;
  vFlat World, "How to Light a Background: 3 Pro Studio Techniques"
  (the direct method: two lights with standard reflectors aimed
  straight at the backdrop, one from each side; a blue gel high on
  one side and a purple gel low on the other gives a colour-split
  background)
  https://vflatworld.com/blogs/behind-the-scenes/how-to-light-a-background-3-studio-techniques ;
  Photography Skool, "What is the Backdrop Light in Photography?"
  (a backdrop light can be placed directly behind the subject or to
  one side; several lights can point at the backdrop from different
  sides and different heights to produce an evenly lit backdrop)
  https://photographyskool.com/what-is-the-backdrop-light-in-photography-illustrated-guide/ ;
  Improve Photography, "Lighting in a Studio" (for high key, point
  two lights on opposite sides towards the backdrop)
  https://improvephotography.com/41032/lighting-studio-ps-ep-73/ .
- Gel colours on background lights / colour-split backdrops (two
  background lights, one on each side of the backdrop at about 45°
  off its middle, each gelled its own colour, is the colour-split
  background; complementary pairs — blue + orange the most popular,
  magenta + green high-energy and modern, red + teal the cinema
  split; gel the background/secondary lights, not the key, to keep
  skin tones neutral; a grey backdrop reads a gel's colour best; a
  saturated gel eats light output, so colour strength is controlled
  by power as much as by the gel) — four guides agree, checked
  2026-12-03:
  DIYPhotography, "How to easily use gels to create virtually any
  color background" (two background lights angled in toward a grey
  backdrop at about 45°, one gel each; two lights control the
  colour better than one; lower the power for a less saturated
  colour)
  https://www.diyphotography.net/easily-use-gels-create-virtually-color-background/ ;
  Photo Solutions Studio, "Color Gels: Adding Creative Color to
  Your Portraits" (complementary colours make the most dynamic
  two-colour setups — blue and orange the most popular, magenta
  and green high-energy and modern, red and cyan sci-fi; gel the
  background light with a saturated colour and keep the subject
  neutrally lit)
  https://www.photosolutions.info/posts/color-gels-creative-portraits/ ;
  Rice University Library, "Using Colored Gels with the Studio
  Lights" (split toning is a cool colour contrasted with a warm
  colour from opposite directions; two cool or two warm tones are
  additive, not contrasting; saturated gels reduce output)
  https://libguides.rice.edu/dmc-photo-video-studio/colored-gels ;
  TOV Studio, "Color Gel Lighting for Portraits: Creative
  Techniques (2026)" (red-and-teal splits evoke cinema,
  magenta-and-cyan suggests synthwave; gel secondary lights only
  and keep skin tones neutral; a bare strobe with a coloured gel
  pointed at a grey seamless produces a coloured backdrop on
  demand)
  https://tovstudiophoto.com/color-gel-lighting-for-portraits/ .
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
- Gradio 6.33.0 (1 Dec 2026) is the latest stable (7.0.0.dev0 is
  a pre-release) and the minimum AMVFX now requires: CVE-2026-134825
  (disclosed 22 Nov 2026) is an auth bypass in gradio/history.py
  affecting up to 6.31.99 — a forged Host: localhost header lets a
  remote unauthenticated attacker use the operator's locally saved
  Hugging Face token; fixed in 6.32.0. AMVFX pinned
  `gradio>=6.33.0` in both requirements files (v0.18.0).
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
  stays valid. (Gradio 6.33.0, 1 Dec 2026, is still the latest
  stable — 7.0.0.dev0 is a pre-release — so the `gradio>=6.33.0`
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
- Two practical lamps — two visible sources sell a room better than
  one: the audience believes the light comes from the two lamps in
  frame; a dark lamp in frame with a face lit from camera is a lie;
  two practicals at opposite temperatures give colour contrast
  inside the frame ("One practical gives you a look; two gives you
  a place"); practical and cinema fixture must agree on colour
  temperature and direction. Five guides agree, checked 2026-12-06:
  CineD, "Practical Lights or Movie Lights? — How and Why to Use
  Them" (Tal Lazar, MZed — two lamps in frame)
  https://www.cined.com/practical-lights-or-movie-lights-how-and-why-to-use-them/ ;
  StudioBinder, "What is Motivated Lighting in Film" (Get Out —
  two lamps on both sides)
  https://www.studiobinder.com/blog/what-is-motivated-lighting-in-film/ ;
  Melies, "Practical Lighting: Definition and Examples"
  https://melies.co/cinematic-techniques/lighting/practical-lighting ;
  BOLD University, "Mixing Practicals with Cinema Lights"
  https://boldcine.com/university/lessons/mixing-practicals-with-cinema-lights ;
  Elabs AI, "Neon and Practicals: Colour That Comes From the Frame"
  https://www.elabsai.com/blog/neon-and-practicals/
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
- NoFilmSchool, "What Is Motivated Lighting in Film?" — lighting
  continuity: keep the lighting consistent from shot to shot
  unless there is a narrative reason for a change, and use
  practical lights visible on screen as the sources wherever
  possible. Checked 2026-12-07, for the second lamp's move.
  https://nofilmschool.com/motivated-lighting
- Refrain Log, "Film Noir Lighting: A Beginner's Guide for Movie
  Lovers" — noir's light is motivated by a window, a desk lamp or
  a streetlight, and "a low-powered practical lamp — a desk lamp
  with a warm bulb, say — can add depth without ruining the mood";
  "use a practical lamp ... in the background for depth, but keep
  it dim". Checked 2026-12-09, for the Noir preset's dim warm
  lamps.
  https://www.refrainlog.co.uk/film-noir-lighting-a-beginners-guide-for-movie-lovers/
- Site Noir, "Chiaroscuro: How Noir Builds a Shot Out of Shadow" —
  the recurring noir device list includes the "Single practical
  lamp: a visible, low source that motivates a tight pool of light
  in an otherwise dark room". Checked 2026-12-09, for the Noir
  preset's dim warm lamps.
  https://sitenoir.com/chiaroscuro-lighting-in-film-noir
- Luminxel, "Color Mixing and Lighting Gels Explained" — creative
  gels add deliberate colour for mood: "deep blues for night
  exteriors, ambers and reds for practicals like neon signs or
  fire, saturated colors for music videos and stylized narrative
  work". Checked 2026-12-09, for the Music video preset's warm +
  saturated lamps.
  https://luminxel.com/color-mixing-and-lighting-gels/
- HSM University, "Tungsten fixtures" (CINE-220 Lesson 2) — household
  incandescent bulbs are about 2700–2900 K, professional tungsten
  lamps about 3200 K, daylight about 5600 K; tungsten light looks
  orange mixed with daylight unless corrected with CTB, and full CTB
  passes only about a third of the light, a loss of about 1.5 stops.
  Checked 2026-12-08, for the lamp gels.
  https://hsmuniversity.org/us/course/cine-220-lighting-for-the-moving-image-i/lesson-2-tungsten-fixtures
- DFI Rentals, "What Is Color Temperature in Film?" — the two
  reference points the set settled on, 3200 K (tungsten) and 5600 K
  (daylight), because those were the two dominant sources; household
  incandescent around 2700 K, nominal daylight 5500–5600 K.
  Checked 2026-12-08, for the lamp gels.
  https://www.dfirentals.com/news/what-is-color-temperature-in-film
- KEV, "Colour Temperature Chart (Kelvin Reference)" — 2700 K "soft
  white" household bulb, 3000 K "warm white", 3200 K the tungsten
  anchor, 5500/5600 K the daylight anchor; "if you are dressing a
  set, buy every practical in a room at the same Kelvin" — matching
  is the default, mixing is the deliberate choice. Checked
  2026-12-08, for the lamp gels.
  https://kevwb.app/learn/color-temperature-chart/
- Infinite Creation, "Color Temperature Reference" — mixed lighting:
  a room lit by a window and a tungsten lamp contains two
  temperatures at once, and no single white balance neutralises
  both, so one will render blue or orange; the fix happens on set —
  gel one source to match the other, turn one off, or overwhelm it —
  or aim for a 4500 K compromise and fix in post. Checked
  2026-12-08, for the lamp gels.
  https://infinitecreation.io/app-color-temp
- Blender manual, "Light Objects" / "Power of Lights" — a Point
  light's power is in Watts (radiant flux, not electrical watts);
  the manual's table: candle 0.05 W, 800 lm LED bulb 2.1 W, 1000 lm
  bulb 2.9 W, 1500 lm PAR38 floodlight 4 W, 5000 lm car headlight
  22 W; Sun strength is in W/m² (clear sky ~1000).
  https://docs.blender.org/manual/en/latest/render/lights/light_object.html
- Versions, checked 2026-12-09: Blender 5.3.1 is the current release
  (VersionCat + patchletter agree: released 7 Dec 2026; Blender's own
  announcement + games64bit agree it is a corrective release
  addressing 67 issues in 5.3.0, no new features — the 2026-11-20
  project meeting had it slated for early December); 5.2.5 LTS and
  4.5.17 LTS maintenance releases (23–24 Nov 2026) are bug fixes
  only. No API change affecting the add-on. (Gradio 6.33.0, 1 Dec
  2026, is still the latest stable — 7.0.0.dev0 is a pre-release —
  so the `gradio>=6.33.0` pin stands; 6.33.0 is above the
  CVE-2026-134825 fix in 6.32.0, so the pin is also above the
  known auth-bypass range.)
- Master / grand-master dimmers, checked 2026-12-10 for the rig
  master dimmer: Aputure Sidus Link Pro, "Using Masters" — a master
  slider scales the output of every fixture assigned to it, the
  grand master scales the entire show, masters multiply rather than
  add, and dimming a cue with a master does not re-record the cue
  https://help.aputure.com/en/sidus-link-pro/using-masters ; MA
  Lighting grandMA3 manual, "Grand Master" — limits the intensity
  output of all fixtures patched in the show
  https://help.malighting.com/grandMA3/2.3/HTML/do_control_grand.html
  — both agree: one proportional intensity multiplier over the
  whole rig, programmed levels untouched underneath.
