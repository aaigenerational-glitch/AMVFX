"""Second-background-wash arc animation math for the AMVFX Blender
scene-planning tools.

Pure stdlib (no bpy), so the Gradio app, the CLI and the tests can use
it — the Blender add-on calls the same values through the same
convention as amvfx/background_animation.py, amvfx/light_animation.py
and amvfx/fill_animation.py (the add-on ships standalone, so it
re-implements the keyframing inline; the values must match, which
tests/test_second_background_animation.py pins down).

The second wash is the second head of the background wash: the
studio-standard pair for an evenly lit backdrop is two identically
powered heads, one on each side of it at about 45 degrees off the
backdrop's middle (see docs/depth-3d-lighting-guide.md). The first
wash sits low in front of the plate (azimuth 0, camera side); the
second wash sits low BEHIND the plate (azimuth 180, the other side
of the stage), at the same elevation (20) and the same strength
(1.0) — the even-coverage rule says both heads must deliver the
same amount of light at the backdrop, so the two washes are equals,
not a main and a spare.

How the add-on animates the second wash along an arc (Blender
manual, Follow Path constraint + Path Animation + Damped Track —
the same recipe as the first wash):

- the light travels an arc of positions around the plate at a fixed
  elevation, centred on the panel azimuth — but it sweeps the
  OPPOSITE way to the first wash: the first wash starts at azimuth
  - arc/2 (camera-left) and ends at + arc/2 (camera-right), while
  the second wash starts at azimuth + arc/2 and ends at - arc/2.
  The two washes travel against each other — as the first wash
  sweeps left-to-right across the front of the backdrop, the second
  sweeps right-to-left across the back of it, so the backdrop
  brightness travels both ways at once instead of sliding one way
  together. The second wash sweeps WITH the key (which also starts
  at + arc/2), so the back wash and the subject lighting move the
  same way while the front wash moves against both;
- the arc radius is 5.0, the same radius build_key_light places the
  static lights at, so the animated second wash starts and ends
  exactly where the static second wash would sit at those azimuths;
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
  to it so the second wash, the first wash, the key, the fill, the
  rim, the camera and the subject can never disagree about what a
  frame count means;
- a Follow Path constraint puts the light on the curve with
  ``use_curve_follow`` OFF — the aim comes from the Damped Track,
  not the curve tangent — and a Damped Track constraint aims the
  light's -Z axis at the plate centre. Damped Track, not Locked
  Track: the manual's Damped Track constrains one local axis to
  point at the target with a pure swing rotation, from any
  position. Locked Track would be wrong here — its track axis is
  confined to the plane perpendicular to the locked axis, and the
  second-wash arc leaves the y=0 plane the camera paths live in
  (at elevation 20 the light sits ~1.7 units above it), so a
  lock-Y track could never aim down at the plate. For a Sun light
  the unconstrained roll is irrelevant: only the -Z direction
  reaches the render;
- the light's own location is zeroed first, exactly as the first
  wash's, the key's, the fill's and the rim's are: a Follow Path
  owner's location is used as an offset from its position on the
  path (manual), so a non-zero location would shift the light off
  the curve. (A Sun's location does not affect the render — only
  its rotation does — so zeroing it costs nothing.)

The honest limit, stated here and in the guide: a Sun behind the
plate cannot light the plate's front faces — the backdrop the camera
sees is lit by light travelling toward it (-Z), so a wash from
behind lights only the backs of the depth-layer planes (which the
camera never sees) and the ground plane in front of the plate. Its
visible job on the stage is the floor pool in front of the plate —
light spilling onto the floor from behind the subject — plus the
separation a second head gives the backdrop from the other side.
It is a back wash, not a second front wash, and the guide says so.

``bg2_arc_points`` returns the sampled positions the add-on builds
its curve from; ``bg2_keyframes`` returns the (frame, eval_time)
pairs the add-on inserts; ``bg2_eval_time_at`` is the same ramp
evaluated at any frame, so tests (and the add-on) agree on where
the second wash is mid-move.
"""
import math

from amvfx import background_animation, lighting, path_animation

BG2_PATH_NAME = "AMVFX_Bg2Path"
BG2_ARC_EMPTY_PREFIX = "AMVFX_Bg2Arc"
BG2_FOLLOW_CONSTRAINT_NAME = "AMVFX_FollowPath"
BG2_AIM_CONSTRAINT_NAME = "AMVFX_AimPlate"

DEFAULT_AZIMUTH = 180.0  # behind the plate — the other side of the stage
DEFAULT_ELEVATION = 20.0  # low, near floor level — a wash, not a key
DEFAULT_STRENGTH = 1.0  # same as the first wash: an even pair
DEFAULT_ARC_DEGREES = 60.0  # same default sweep as the first wash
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


def bg2_arc_points(azimuth_deg=DEFAULT_AZIMUTH,
                   elevation_deg=DEFAULT_ELEVATION,
                   arc_degrees=DEFAULT_ARC_DEGREES,
                   steps=DEFAULT_STEPS, radius=DEFAULT_RADIUS):
    """Sampled second-wash positions along the arc.

    Returns ``steps`` (x, y, z) tuples, endpoints included, in move
    order: the second wash starts at azimuth + arc/2 and sweeps
    toward azimuth - arc/2, at a fixed elevation and radius — the
    same right-to-left sweep as the key light (see
    amvfx/light_animation.py), against the first wash's
    left-to-right sweep, so the two washes cross each other while
    the key and the back wash move the same way. The midpoint is
    the panel azimuth, i.e. where the static second wash sits.
    """
    _check(azimuth_deg, elevation_deg, arc_degrees, steps, radius)
    pts = []
    for i in range(steps):
        t = i / (steps - 1)  # 0 at the start of the move, 1 at the end
        # Wrap into [0, 360): the sweep can cross the 0/360 seam
        # (e.g. centre azimuth 180 with a 60-degree arc starts at
        # 210 and ends at 150 — no seam, but a wide arc from a side
        # centre can cross it).
        az = (azimuth_deg + arc_degrees / 2.0 * (1.0 - 2.0 * t)) % 360.0
        px, py, pz = lighting.light_position(az, elevation_deg)
        pts.append((px * radius, py * radius, pz * radius))
    return pts


def bg2_keyframes(start_frame=DEFAULT_START_FRAME,
                  frames=DEFAULT_FRAMES):
    """Evaluation-Time keyframes for a second-wash move along its
    arc.

    Returns [(start_frame, 0.0), (end_frame, float(frames))] — the
    second wash is at the arc start on the first frame and at the
    arc end on the last frame. Same ramp as the first wash, the key,
    the fill, the rim, the camera and the subject moves
    (path_animation.path_keyframes), so a second-wash move and a
    first-wash move with the same frame count stay in step.
    """
    return path_animation.path_keyframes(start_frame=start_frame,
                                         frames=frames)


def bg2_eval_time_at(frame, start_frame=DEFAULT_START_FRAME,
                     frames=DEFAULT_FRAMES):
    """Evaluation Time at ``frame`` on the linear keyframe ramp.

    0.0 before the move starts, ``frames`` once it has ended, linear
    in between — the constant-speed ramp the LINEAR keyframes produce.
    """
    return path_animation.eval_time_at(frame, start_frame=start_frame,
                                       frames=frames)


def washes_cross():
    """Pin the pairing: the second wash is the first wash's twin
    from the other side.

    The default second wash (centre 180) is the default first wash
    (centre 0) shifted half a turn and run backwards: each second-
    wash point is the matching first-wash point in reverse order
    with x and z negated (the 180-degree shift), y unchanged. True
    when the two arcs are the even pair the guides describe.
    """
    first = background_animation.bg_arc_points()
    second = bg2_arc_points()
    if len(first) != len(second):
        return False
    for s, f in zip(second, reversed(first)):
        if abs(s[0] + f[0]) > 1e-9 or abs(s[1] - f[1]) > 1e-9 \
                or abs(s[2] + f[2]) > 1e-9:
            return False
    return True
