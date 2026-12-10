"""Second-practical-lamp arc animation math for the AMVFX Blender
scene-planning tools.

Pure stdlib (no bpy), so the Gradio app, the CLI and the tests can use
it — the Blender add-on calls the same values through the same
convention as amvfx/practical_animation.py,
amvfx/second_background_animation.py and the other animation modules
(the add-on ships standalone, so it re-implements the keyframing
inline; the values must match, which
tests/test_second_practical_animation.py pins down).

The second practical is the twentieth stone of the camera-rig track:
a lamp the camera can see, standing on the ground plane BEHIND the
plate, motivating the second background wash. The second wash got
its arc in v0.18.0 — it sweeps right-to-left across the back of the
backdrop, with the key, against the first wash — and the second lamp
in v0.22.0 gave the back wash a visible source, but the lamp stood
still at the sweep centre while the wash arced across the backdrop,
the same standing start the first lamp had in v0.16.0 before its
animation landed in v0.17.0. This stone closes that drift on the
other side: the lamp travels the same arc as the back wash, on the
floor behind the plate, so the visible source and the light it
motivates never disagree mid-shot.

The guides agree on the move (see docs/depth-3d-lighting-guide.md):
a practical anchors the lighting — once a lamp is visible at the
left of the frame, light on faces had better come from the left
(flashboards) — and a scene earns special attention to motivation
when the light itself changes during the scene (screenweaver: for
moving sources, sketch start and end positions with a curved arrow
and a timing note). Dfirentals' motivated-lighting guide puts it
plainly: "Movement in the light makes it believable" — fire
flickers, TVs pulse, car headlights pass by. A lamp that slides
across the floor behind the plate while the back wash it motivates
slides across the backdrop is the same idea, planned, on the other
side: the source moves, and the light moves with it. NoFilmSchool's
continuity rule is the other half: lighting must stay consistent
from shot to shot unless there is a narrative reason for a change —
a lamp that stays put while its wash travels is exactly the
unexplained shift the rule warns against.

How the add-on animates the second lamp along an arc (Blender
manual, Follow Path constraint + Path Animation — the same recipe
as the first lamp, minus the aim, with the sweep reversed):

- the lamp travels an arc of floor positions around the plate at
  the panel distance — the radius is the lamp's own distance
  (2.5 by default), not the lights' 5.0, because the lamp is a
  thing in the room standing on the floor, and the floor arc is
  where a lamp can actually go — centred on the panel azimuth,
  sweeping ``practical2_arc`` degrees from camera-right toward
  camera-left, the OPPOSITE direction to the first lamp: it starts
  at azimuth + arc/2 and ends at azimuth - arc/2, the SAME
  direction as the second background wash (az + arc/2 toward az -
  arc/2), so the lamp and the back wash travel together, WITH the
  key, against the first wash and the first lamp — the two lamps
  cross each other while the key and the back wash move the same
  way;
- the arc sits flat on the floor (y = -1, the ground plane's
  height) for its whole length — a lamp cannot climb into the air
  the way a Sun can, and a floor arc is the only arc a lamp in a
  room can take;
- a Follow Path constraint puts the lamp's parent empty
  (``AMVFX_Practical2``) on the curve with ``use_curve_follow``
  OFF — a lamp stays upright, it does not lean into its direction
  of travel the way a camera or a subject marker does, and its
  Point light is omnidirectional, so there is no aim constraint
  at all: the Suns need a Damped Track to keep their -Z aimed at
  the plate, but a lamp has nothing to aim. The child meshes and
  the Point light are parented to the empty, so the whole lamp
  rides the curve as one;
- the parent's own location is zeroed first, exactly as the first
  lamp's and the lights' are: a Follow Path owner's location is
  used as an offset from its position on the path (manual), so a
  non-zero location would shift the lamp off the curve. The
  children sit in local coordinates relative to the parent, so
  zeroing the parent costs them nothing — they follow it;
- the curve becomes a path (``use_path = True``) with
  ``path_duration = frames`` — the number of frames the move takes,
  and the maximum value of the curve's Evaluation Time;
- Evaluation Time is keyframed 0 at ``start_frame`` and ``frames``
  at ``start_frame + frames - 1`` — eval_time is the parametric
  position along the curve in frames, so 0 is the path start and
  ``frames`` is the path end; the two keyframes are LINEAR, so the
  lamp travels at a constant speed — ease in/out is an edit the
  user makes in the Graph Editor, not a default. This is the same
  ramp as amvfx/path_animation.py, and the functions below delegate
  to it so the second lamp, the second wash, the first lamp, the
  first wash, the key, the fill, the rim, the camera and the
  subject can never disagree about what a frame count means;
- one ``AMVFX_Practical2Arc_NN`` empty marks each sampled step, so
  the sweep reads in the viewport before anything plays. Unlike
  the lights' step empties, these are NOT aimed at the plate: they
  mark floor positions, and a floor position has no direction —
  they stay unrotated, plain floor markers.

``practical2_arc_points`` returns the sampled positions the add-on
builds its curve from; ``practical2_keyframes`` returns the (frame,
eval_time) pairs the add-on inserts; ``practical2_eval_time_at`` is
the same ramp evaluated at any frame, so tests (and the add-on)
agree on where the lamp is mid-move.
"""
import math

from amvfx import (path_animation, practical_lamp,
                   second_background_animation, second_practical_lamp)

PRACTICAL2_PATH_NAME = "AMVFX_Practical2Path"
PRACTICAL2_ARC_EMPTY_PREFIX = "AMVFX_Practical2Arc"
PRACTICAL2_FOLLOW_CONSTRAINT_NAME = "AMVFX_FollowPath"

DEFAULT_AZIMUTH = second_practical_lamp.DEFAULT_AZIMUTH
DEFAULT_DISTANCE = second_practical_lamp.DEFAULT_DISTANCE
DEFAULT_ARC_DEGREES = 60.0  # same default sweep as the four lights
DEFAULT_STEPS = 6
DEFAULT_START_FRAME = path_animation.DEFAULT_START_FRAME
DEFAULT_FRAMES = path_animation.DEFAULT_FRAMES


def _check(azimuth_deg, distance, arc_degrees, steps):
    if not 0.0 <= azimuth_deg <= 360.0:
        raise ValueError(f"azimuth must be in [0, 360], got {azimuth_deg}")
    if not 0.0 < distance <= 10.0:
        raise ValueError(f"distance must be in (0, 10], got {distance}")
    if not 1.0 <= arc_degrees <= 180.0:
        raise ValueError(
            f"arc_degrees must be in [1, 180], got {arc_degrees}")
    if steps < 2:
        raise ValueError(f"steps must be >= 2, got {steps}")


def practical2_arc_points(azimuth_deg=DEFAULT_AZIMUTH,
                          distance=DEFAULT_DISTANCE,
                          arc_degrees=DEFAULT_ARC_DEGREES,
                          steps=DEFAULT_STEPS,
                          floor_y=practical_lamp.FLOOR_Y):
    """Sampled second-lamp positions along the floor arc.

    Returns ``steps`` (x, y, z) tuples, endpoints included, in move
    order: the lamp starts at azimuth + arc/2 and sweeps toward
    azimuth - arc/2, on the floor (y = the ground plane's height)
    at the panel distance — the same right-to-left sweep as the
    second background wash (see
    amvfx/second_background_animation.py), with the key, against
    the first wash and the first lamp, so the visible source
    travels with the light it motivates. The midpoint is the panel
    azimuth, i.e. where the static second lamp stands.
    """
    _check(azimuth_deg, distance, arc_degrees, steps)
    pts = []
    for i in range(steps):
        t = i / (steps - 1)  # 0 at the start of the move, 1 at the end
        # Wrap into [0, 360): the sweep can cross the 0/360 seam
        # (e.g. centre azimuth 180 with a 60-degree arc starts at
        # 210 and ends at 150 — no seam, but a wide arc from a side
        # centre can cross it).
        az = (azimuth_deg + arc_degrees / 2.0 * (1.0 - 2.0 * t)) % 360.0
        pts.append(practical_lamp.practical_position(az, distance,
                                                     floor_y=floor_y))
    return pts


def practical2_keyframes(start_frame=DEFAULT_START_FRAME,
                         frames=DEFAULT_FRAMES):
    """Evaluation-Time keyframes for a second-lamp move along its arc.

    Returns [(start_frame, 0.0), (end_frame, float(frames))] — the
    lamp is at the arc start on the first frame and at the arc end
    on the last frame. Same ramp as the second wash, the first lamp,
    the first wash, the key, the fill, the rim, the camera and the
    subject moves (path_animation.path_keyframes), so a second-lamp
    move and a second-wash move with the same frame count stay in
    step.
    """
    return path_animation.path_keyframes(start_frame=start_frame,
                                         frames=frames)


def practical2_eval_time_at(frame, start_frame=DEFAULT_START_FRAME,
                            frames=DEFAULT_FRAMES):
    """Evaluation Time at ``frame`` on the linear keyframe ramp.

    0.0 before the move starts, ``frames`` once it has ended, linear
    in between — the constant-speed ramp the LINEAR keyframes produce.
    """
    return path_animation.eval_time_at(frame, start_frame=start_frame,
                                       frames=frames)


def lamp2_travels_with_wash2(azimuth_deg=DEFAULT_AZIMUTH,
                             distance=DEFAULT_DISTANCE,
                             arc_degrees=DEFAULT_ARC_DEGREES,
                             steps=DEFAULT_STEPS):
    """True when the second lamp's arc matches the second wash's arc
    in direction and sweep: same centre azimuth, same arc, same
    step order — the lamp starts where the wash starts and ends
    where the wash ends, so the source and the light never
    disagree. (The radii differ on purpose: the wash rides at 5.0,
    the lamp walks the floor at its own distance — see
    second_background_animation.bg2_arc_points for the wash's
    points.)
    """
    lamp = practical2_arc_points(azimuth_deg, distance, arc_degrees,
                                 steps)
    wash = second_background_animation.bg2_arc_points(
        azimuth_deg=azimuth_deg, arc_degrees=arc_degrees, steps=steps)
    # Same azimuth at every step (same sweep, same direction), even
    # though the radius — and the height — differ.
    for (lx, _, lz), (wx, _, wz) in zip(lamp, wash):
        lamp_az = math.degrees(math.atan2(lx, lz)) % 360.0
        wash_az = math.degrees(math.atan2(wx, wz)) % 360.0
        if abs((lamp_az - wash_az + 180.0) % 360.0 - 180.0) > 1e-9:
            return False
    return True


def lamps_cross():
    """Pin the pairing: the second lamp is the first lamp's twin
    from the other side.

    The default second lamp (centre 180) is the default first lamp
    (centre 0) shifted half a turn and run backwards: each second-
    lamp point is the matching first-lamp point in reverse order
    with x and z negated (the 180-degree shift), y unchanged. True
    when the two arcs are the crossing pair the guides describe —
    the lamps travel against each other while the key and the back
    wash move the same way.
    """
    from amvfx import practical_animation

    first = practical_animation.practical_arc_points()
    second = practical2_arc_points()
    if len(first) != len(second):
        return False
    for s, f in zip(second, reversed(first)):
        if abs(s[0] + f[0]) > 1e-9 or abs(s[1] - f[1]) > 1e-9 \
                or abs(s[2] + f[2]) > 1e-9:
            return False
    return True
