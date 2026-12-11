"""Subject motion-path math for the AMVFX Blender
scene-planning tools.

Pure stdlib (no bpy), so the Gradio app, the CLI and the tests can use
it — the Blender add-on duplicates nothing here, it calls these
functions through the same convention as amvfx/lighting.py and
amvfx/motion_path.py (the add-on ships standalone, so it re-implements
the sampling inline; the values must match, which
tests/test_subject_path.py pins down).

Convention (matches the add-on's camera-from-plate: the camera sits on
+Z looking down -Z at a plate centred on the origin, plate X = right,
plate Y = up, the plate is 2 units tall):

- A subject path is a list of positions a *subject* (an actor, a
  prop, a point of interest) travels across the plate, so editors can
  plan the subject's move against the camera's move — the actor half
  of blocking. The blocking guides agree on the split: actor blocking
  is the path each person walks and where they stop; camera blocking
  is where the camera starts, moves and ends while the actors move;
  the two are planned together, because a cross that looks clear from
  one angle can hide an actor's face from another (see
  docs/depth-3d-lighting-guide.md sources).
- Every point sits at ``depth`` in front of the plate (default 0.25
  units), so the marker reads in the viewport instead of z-fighting
  the plate — the subject is *on* the plate's picture plane, not
  behind it.
- ``span`` is how far the subject travels across the plate: the walk
  crosses ``span`` units left to right, the rise climbs ``span``
  units bottom to top, the circle turns in place with diameter
  ``span``. The plate is 2 units tall, so the 1.6 default stays
  inside the frame with room at the edges.

Path types (subject travel only):

- ``"walk"``: a lateral cross, left to right at mid-height (y = 0) —
  the standard walk-and-talk / crossing-the-room move.
- ``"rise"``: a vertical climb, bottom to top at centre (x = 0) —
  standing up, rising into frame, a reveal.
- ``"circle"``: a turn in place — the subject orbits a fixed point on
  the plate at radius ``span``/2. The ``steps`` points are evenly
  spaced around the full loop (angles 2*pi*i/steps) with no duplicated
  closing point; the add-on marks the spline cyclic so the curve
  closes visually. One empty per point, all distinct.

``sample_subject_path`` returns ``steps`` points in move order.
``travel_direction`` is the unit vector of travel at step ``i`` —
forward difference to the next point, the last step reusing the
previous segment (and wrapping to points[0] for the closed circle) —
so the add-on can aim each subject marker along the direction the
subject is heading.
"""
import math

SUBJECT_PATH_TYPES = ("walk", "rise", "circle")


def _finite(name, value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) \
            or not math.isfinite(value):
        raise ValueError(f"{name} must be a finite number, got {value!r}")
    return float(value)


def _check(path_type, steps, span, depth):
    if path_type not in SUBJECT_PATH_TYPES:
        raise ValueError(
            f"path_type must be one of {SUBJECT_PATH_TYPES}, "
            f"got {path_type!r}")
    if isinstance(steps, bool) or not isinstance(steps, int) or steps < 2:
        raise ValueError(f"steps must be an integer >= 2, got {steps!r}")
    span = _finite("span", span)
    depth = _finite("depth", depth)
    if path_type == "circle" and steps < 3:
        raise ValueError(
            "a circle needs steps >= 3 (two points cannot turn), "
            f"got {steps}")
    if span <= 0.0:
        raise ValueError(f"span must be > 0, got {span}")
    if depth < 0.0:
        raise ValueError(f"depth must be >= 0, got {depth}")
    return span, depth


def sample_subject_path(path_type, steps=6, span=1.6, depth=0.25):
    """Sampled subject positions for a subject path.

    Returns a list of (x, y, z) tuples, ``steps`` long, in move order,
    all at z = ``depth`` in front of the plate.
    """
    span, depth = _check(path_type, steps, span, depth)
    pts = []
    if path_type == "walk":
        for i in range(steps):
            t = i / (steps - 1)  # 0 at the left edge, 1 at the right
            pts.append((-span / 2.0 + span * t, 0.0, depth))
    elif path_type == "rise":
        for i in range(steps):
            t = i / (steps - 1)  # 0 at the bottom, 1 at the top
            pts.append((0.0, -span / 2.0 + span * t, depth))
    else:  # circle: evenly spaced around the loop, no duplicate close
        r = span / 2.0
        for i in range(steps):
            ang = 2.0 * math.pi * i / steps
            pts.append((r * math.cos(ang), r * math.sin(ang), depth))
    return pts


def travel_direction(points, i, closed=False):
    """Unit vector of travel at step ``i`` of a sampled subject path.

    The direction from point ``i`` toward the next point. On the last
    step of an open path (walk/rise) the previous segment's direction
    is reused; on a closed loop (``closed=True``, the circle) the last
    step wraps around to points[0].
    """
    try:
        n = len(points)
    except TypeError:
        raise ValueError("points must be a sequence of (x, y, z)") from None
    if n < 2:
        raise ValueError("need at least 2 points for a travel direction")
    if isinstance(i, bool) or not isinstance(i, int) or not 0 <= i < n:
        raise ValueError(f"step {i!r} out of range for {n} points")
    if i + 1 < n:
        cur, nxt = points[i], points[i + 1]
    elif closed:
        cur, nxt = points[i], points[0]
    else:
        cur, nxt = points[i - 1], points[i]
    try:
        cx, cy, cz = (_finite("point", v) for v in cur)
        nx, ny, nz = (_finite("point", v) for v in nxt)
    except (TypeError, ValueError) as exc:
        raise ValueError(
            f"points must be finite (x, y, z), got {cur!r} -> "
            f"{nxt!r}") from exc
    dx, dy, dz = nx - cx, ny - cy, nz - cz
    length = math.sqrt(dx * dx + dy * dy + dz * dz)
    if length == 0.0 or not math.isfinite(length):
        raise ValueError("zero-length travel segment — no direction")
    return (dx / length, dy / length, dz / length)
