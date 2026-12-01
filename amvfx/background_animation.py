"""Background-light arc animation math for the AMVFX Blender
scene-planning tools.

Pure stdlib (no bpy), so the Gradio app, the CLI and the tests can use
it — the Blender add-on calls the same values through the same
convention as amvfx/light_animation.py, amvfx/fill_animation.py and
amvfx/rim_animation.py (the add-on ships standalone, so it
re-implements the keyframing inline; the values must match, which
tests/test_background_animation.py pins down).

The background light is the fourth light of the four-point rig: it
is aimed at the backdrop behind the subject and controls how bright
and how separated the background looks, so the subject lifts off it
instead of melting into it. The guides agree on the job (see
docs/depth-3d-lighting-guide.md) — a background light is a wash
aimed at the wall behind the subject, and coloured background lights
are the usual way to add atmosphere.

Where it sits on the AMVFX stage, and why: a Sun's position does
not affect the render, only its direction — and the backdrop the
camera sees is lit by light travelling toward it (-Z). So the
background light sits LOW on the camera side (azimuth 0, straight
in front, elevation 20, near floor level) and is aimed at the
plate, like a floor wash aimed at the backdrop. A light placed
behind the plate would light only the backs of the depth layers,
which the camera never sees — so the panel default is front-low,
and the azimuth is adjustable for editors who want the wash to
come in from a side.

Defaults: azimuth 0 (straight in front, camera side), elevation 20
(low, a wash — not a key), strength 1.0 (a third of the key's 3.0 —
a wash that lifts the backdrop without competing with the subject
lighting; judge it on the monitor).

How the add-on animates the background light along an arc (Blender
manual, Follow Path constraint + Path Animation + Damped Track —
the same recipe as the key, fill and rim lights):

- the light travels an arc of positions around the plate at a fixed
  elevation, centred on the panel azimuth — but it sweeps the
  OPPOSITE way to the key: the key starts at azimuth + arc/2
  (camera-right) and ends at - arc/2 (camera-left), while the
  background light starts at azimuth - arc/2 and ends at + arc/2.
  The backdrop wash travels against the key, like the fill does —
  as the key sweeps right-to-left across the subject, the wash
  sweeps left-to-right across the backdrop, so the background
  brightness travels the other way to the subject lighting;
- the arc radius is 5.0, the same radius build_key_light places the
  static lights at, so the animated background light starts and
  ends exactly where the static background light would sit at
  those azimuths;
- the curve becomes a path (``use_path = True``) with
  ``path_duration = frames`` — the number of frames the move takes,
  and the maximum value of the curve's Evaluation Time;
- Evaluation Time is keyframed 0 at ``start_frame`` and ``frames``
  at ``start_frame + frames - 1`` — eval_time is the parametric
  position along the curve in frames, so 0 is the path start and
  ``frames`` is the path end; the two keyframes are LINEAR, so the
  light travels at a constant speed — ease in/out is an edit the
  user makes in the Graph Editor, not a default. This is the same
  ramp as amvfx/path_animation.py, and the functions below delegate
  to it so the background light, the key, the fill, the rim, the
  camera and the subject can never disagree about what a frame
  count means;
- a Follow Path constraint puts the light on the curve with
  ``use_curve_follow`` OFF — the aim comes from the Damped Track,
  not the curve tangent — and a Damped Track constraint aims the
  light's -Z axis at the plate centre. Damped Track, not Locked
  Track: the manual's Damped Track constrains one local axis to
  point at the target with a pure swing rotation, from any
  position. Locked Track would be wrong here — its track axis is
  confined to the plane perpendicular to the locked axis, and the
  background arc leaves the y=0 plane the camera paths live in
  (at elevation 20 the light sits ~1.7 units above it), so a
  lock-Y track could never aim down at the plate. For a Sun light
  the unconstrained roll is irrelevant: only the -Z direction
  reaches the render;
- the light's own location is zeroed first, exactly as the key's,
  the fill's and the rim's are: a Follow Path owner's location is
  used as an offset from its position on the path (manual), so a
  non-zero location would shift the light off the curve. (A Sun's
  location does not affect the render — only its rotation does —
  so zeroing it costs nothing.)

``bg_arc_points`` returns the sampled positions the add-on builds
its curve from; ``bg_keyframes`` returns the (frame, eval_time)
pairs the add-on inserts; ``bg_eval_time_at`` is the same ramp
evaluated at any frame, so tests (and the add-on) agree on where
the background light is mid-move.
"""
import math

from amvfx import lighting, path_animation

BG_PATH_NAME = "AMVFX_BgPath"
BG_ARC_EMPTY_PREFIX = "AMVFX_BgArc"
BG_FOLLOW_CONSTRAINT_NAME = "AMVFX_FollowPath"
BG_AIM_CONSTRAINT_NAME = "AMVFX_AimPlate"

DEFAULT_AZIMUTH = 0.0  # straight in front (camera side), a wash
DEFAULT_ELEVATION = 20.0  # low, near floor level — a wash, not a key
DEFAULT_STRENGTH = 1.0  # a third of the key's 3.0 — lifts, not competes
DEFAULT_ARC_DEGREES = 60.0  # same default sweep as the key, fill, rim
DEFAULT_STEPS = 6
DEFAULT_RADIUS = 5.0  # where build_key_light places the static lights
DEFAULT_START_FRAME = path_animation.DEFAULT_START_FRAME
DEFAULT_FRAMES = path_animation.DEFAULT_FRAMES


def _check(azimuth_deg, elevation_deg, arc_degrees, steps, radius):
    if not 0.0 <= azimuth_deg <= 360.0:
        raise ValueError(f"azimuth must be in [0, 360], got {azimuth_deg}")
    if not 0.0 <= elevation_deg <= 90.0:
        raise ValueError(
            f"elevation must be in [0, 90], got {elevation_deg}")
    if not 1.0 <= arc_degrees <= 180.0:
        raise ValueError(
            f"arc_degrees must be in [1, 180], got {arc_degrees}")
    if steps < 2:
        raise ValueError(f"steps must be >= 2, got {steps}")
    if radius <= 0.0:
        raise ValueError(f"radius must be > 0, got {radius}")


def bg_arc_points(azimuth_deg=DEFAULT_AZIMUTH,
                  elevation_deg=DEFAULT_ELEVATION,
                  arc_degrees=DEFAULT_ARC_DEGREES,
                  steps=DEFAULT_STEPS, radius=DEFAULT_RADIUS):
    """Sampled background-light positions along the arc.

    Returns ``steps`` (x, y, z) tuples, endpoints included, in move
    order: the background light starts at azimuth - arc/2 and sweeps
    toward azimuth + arc/2, at a fixed elevation and radius — the
    same left-to-right sweep as the fill light (see
    amvfx/fill_animation.py), against the key light's right-to-left
    sweep, so the backdrop wash travels against the key while the
    rim stays on the key side. The midpoint is the panel azimuth,
    i.e. where the static background light sits.
    """
    _check(azimuth_deg, elevation_deg, arc_degrees, steps, radius)
    pts = []
    for i in range(steps):
        t = i / (steps - 1)  # 0 at the start of the move, 1 at the end
        # Wrap into [0, 360): the sweep can cross the 0/360 seam
        # (e.g. centre azimuth 0 with a 60-degree arc starts at 330
        # and ends at 30).
        az = (azimuth_deg - arc_degrees / 2.0 * (1.0 - 2.0 * t)) % 360.0
        px, py, pz = lighting.light_position(az, elevation_deg)
        pts.append((px * radius, py * radius, pz * radius))
    return pts


def bg_keyframes(start_frame=DEFAULT_START_FRAME,
                 frames=DEFAULT_FRAMES):
    """Evaluation-Time keyframes for a background-light move along
    its arc.

    Returns [(start_frame, 0.0), (end_frame, float(frames))] — the
    background light is at the arc start on the first frame and at
    the arc end on the last frame. Same ramp as the key, fill, rim,
    camera and subject moves (path_animation.path_keyframes), so a
    background move and a key move with the same frame count stay
    in step.
    """
    return path_animation.path_keyframes(start_frame=start_frame,
                                         frames=frames)


def bg_eval_time_at(frame, start_frame=DEFAULT_START_FRAME,
                    frames=DEFAULT_FRAMES):
    """Evaluation Time at ``frame`` on the linear keyframe ramp.

    0.0 before the move starts, ``frames`` once it has ended, linear
    in between — the constant-speed ramp the LINEAR keyframes produce.
    """
    return path_animation.eval_time_at(frame, start_frame=start_frame,
                                       frames=frames)
