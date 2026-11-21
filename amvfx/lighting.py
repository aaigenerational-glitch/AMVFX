"""Key-light direction math for the AMVFX Blender scene-planning tools.

Pure stdlib (no bpy), so the Gradio app, the CLI and the tests can use
it — the Blender add-on duplicates the two formulas inline (it ships
standalone) and the headless Blender test checks the same values.

Convention (matches the add-on's camera-from-plate: the camera sits on
+Z looking down -Z at a plate centred on the origin, plate X = right,
plate Y = up):

- azimuth_deg: compass angle of the light around the plate, 0 = straight
  in front of the plate (camera side, +Z), increasing toward camera-right
  (+X) at 90, behind the plate at 180, camera-left at 270. The classic
  three-point key sits at 315 (front-left) — 45 degrees off the camera
  axis, which three independent lighting guides agree is the standard
  key position (see docs/depth-3d-lighting-guide.md sources).
- elevation_deg: 0 = level with the plate, 90 = directly overhead. The
  classic key is also about 45 degrees above eye level.

``light_position`` is the unit vector from the subject toward the light;
``light_direction`` is the unit vector the light travels (the opposite).
"""
import math

_COMPASS = ("front", "front-right", "right", "back-right",
            "back", "back-left", "left", "front-left")


def _check(azimuth_deg, elevation_deg):
    if not 0.0 <= azimuth_deg <= 360.0:
        raise ValueError(f"azimuth must be in [0, 360], got {azimuth_deg}")
    if not 0.0 <= elevation_deg <= 90.0:
        raise ValueError(
            f"elevation must be in [0, 90], got {elevation_deg}")


def light_position(azimuth_deg: float, elevation_deg: float):
    """Unit vector from the subject toward the key light."""
    _check(azimuth_deg, elevation_deg)
    az = math.radians(azimuth_deg)
    el = math.radians(elevation_deg)
    return (math.sin(az) * math.cos(el),
            math.sin(el),
            math.cos(az) * math.cos(el))


def light_direction(azimuth_deg: float, elevation_deg: float):
    """Unit vector the light travels (from the light toward the subject)."""
    px, py, pz = light_position(azimuth_deg, elevation_deg)
    return (-px, -py, -pz)


def describe(azimuth_deg: float, elevation_deg: float) -> str:
    """Plain-language position, e.g. 'front-left, 45° above'."""
    _check(azimuth_deg, elevation_deg)
    label = _COMPASS[int(round(azimuth_deg / 45.0)) % 8]
    return f"{label}, {elevation_deg:.0f}° above"
