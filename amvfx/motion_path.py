"""Camera / subject motion-path math for the AMVFX Blender
scene-planning tools.

Pure stdlib (no bpy), so the Gradio app, the CLI and the tests can use
it — the Blender add-on duplicates nothing here, it calls these
functions through the same convention as amvfx/lighting.py (the add-on
ships standalone, so it re-implements the sampling inline; the values
must match, which tests/test_motion_path.py pins down).

Convention (matches the add-on's camera-from-plate: the camera sits on
+Z looking down -Z at a plate centred on the origin, plate X = right,
plate Y = up, the plate is 2 units tall):

- A motion path is a list of camera positions the editor can preview a
  move along. Every point is aimed at the plate centre (0, 0, 0), so
  the subject stays framed while the camera travels — the same rule
  the arc/orbit and dolly definitions in the camera-move guides agree
  on (see docs/depth-3d-lighting-guide.md sources).
- ``start_distance`` is where the move starts, on +Z in front of the
  plate (the AMVFX camera's framing distance, ~3 units for a 2-unit
  plate at a default lens).

Path types (travel only — pan/tilt are rotations on the spot, not
paths, and are deliberately not offered here):

- ``"dolly-in"``: straight along -Z toward the plate, ending
  ``length`` units closer (the classic push-in; the guides agree the
  camera physically travels, so near/far parallax changes — a zoom
  would not do that).
- ``"arc"``: a circular arc around the plate at constant
  ``start_distance``, sweeping ``arc_degrees`` (default 60) from
  camera-right toward camera-left, staying aimed at the plate — the
  orbit move, subject centred, background sweeping.
- ``"truck"``: a lateral slide parallel to the plate at fixed Z,
  from -``length``/2 to +``length``/2 in X — the tracking move for
  walking scenes / scanning a place.

``sample_path`` returns ``steps`` points (steps >= 2, endpoints
included); ``aim_direction`` is the unit vector from a path point
toward the plate centre, i.e. the direction the camera looks.
"""
import math

PATH_TYPES = ("dolly-in", "arc", "truck")


def _finite(name, value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) \
            or not math.isfinite(value):
        raise ValueError(f"{name} must be a finite number, got {value!r}")
    return float(value)


def _check(path_type, steps, start_distance, length, arc_degrees):
    if path_type not in PATH_TYPES:
        raise ValueError(
            f"path_type must be one of {PATH_TYPES}, got {path_type!r}")
    if isinstance(steps, bool) or not isinstance(steps, int) or steps < 2:
        raise ValueError(f"steps must be an integer >= 2, got {steps!r}")
    start_distance = _finite("start_distance", start_distance)
    length = _finite("length", length)
    arc_degrees = _finite("arc_degrees", arc_degrees)
    if start_distance <= 0.0:
        raise ValueError(
            f"start_distance must be > 0, got {start_distance}")
    if length <= 0.0:
        raise ValueError(f"length must be > 0, got {length}")
    if path_type == "dolly-in" and length >= start_distance:
        raise ValueError(
            "dolly-in length must be < start_distance "
            f"(would pass through the plate): {length} vs {start_distance}")
    if not 1.0 <= arc_degrees <= 180.0:
        raise ValueError(
            f"arc_degrees must be in [1, 180], got {arc_degrees}")
    return start_distance, length, arc_degrees


def sample_path(path_type, steps=6, start_distance=3.0, length=1.5,
                arc_degrees=60.0):
    """Sampled camera positions for a motion path.

    Returns a list of (x, y, z) tuples, ``steps`` long, endpoints
    included, in move order.
    """
    start_distance, length, arc_degrees = _check(
        path_type, steps, start_distance, length, arc_degrees)
    pts = []
    for i in range(steps):
        t = i / (steps - 1)  # 0 at the start of the move, 1 at the end
        if path_type == "dolly-in":
            pts.append((0.0, 0.0, start_distance - length * t))
        elif path_type == "arc":
            # Start at camera-right (+X side), sweep toward camera-left:
            # angle measured from +Z toward +X, from +arc/2 to -arc/2.
            ang = math.radians(arc_degrees / 2.0 * (1.0 - 2.0 * t))
            pts.append((start_distance * math.sin(ang), 0.0,
                        start_distance * math.cos(ang)))
        else:  # truck
            pts.append((-length / 2.0 + length * t, 0.0, start_distance))
    return pts


def aim_direction(point, target=(0.0, 0.0, 0.0)):
    """Unit vector from ``point`` toward ``target`` (the plate centre).

    This is the direction the camera at ``point`` looks — the add-on
    aims each path empty with ``Vector(aim).to_track_quat('-Z', 'Y')``,
    the same idiom as the key-light arrow.
    """
    try:
        px, py, pz = (_finite("point", v) for v in point)
        tx, ty, tz = (_finite("target", v) for v in target)
    except (TypeError, ValueError) as exc:
        raise ValueError(
            f"point and target must be finite (x, y, z), got "
            f"{point!r} -> {target!r}") from exc
    dx, dy, dz = tx - px, ty - py, tz - pz
    n = math.sqrt(dx * dx + dy * dy + dz * dz)
    if n == 0.0 or not math.isfinite(n):
        raise ValueError("path point is at the target — no aim direction")
    return (dx / n, dy / n, dz / n)
