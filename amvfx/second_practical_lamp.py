"""Second visible-practical-lamp math for the AMVFX Blender
scene-planning tools.

Pure stdlib (no bpy), so the Gradio app, the CLI and the tests can use
it — the Blender add-on calls the same values through the same
convention as amvfx/practical_lamp.py, amvfx/second_background_animation.py
and the other animation modules (the add-on ships standalone, so it
re-implements the placement inline; the values must match, which
tests/test_second_practical_lamp.py pins down).

The second practical is the nineteenth stone of the camera-rig track:
a lamp the camera can see, standing on the ground plane BEHIND the
plate, motivating the second background wash. The four-point rig got
its second wash in v0.18.0 — a Sun behind the plate, the same
strength as the first wash, the even pair the backdrop guides require
— and the first lamp in v0.16.0 gave the front wash a visible source,
but the back wash was still sourceless: a wash thrown from behind
the plate by an invisible Sun, with nothing in the shot to justify
it. This stone closes that gap the same way, on the other side.

The guides agree on the job (see docs/depth-3d-lighting-guide.md):
a practical is a working fixture visible in frame, and two of them
are better than one at selling a room — Tal Lazar's MZed setup is
lit, to the audience's eye, by two lamps (cined.com), and
StudioBinder's motivated-lighting piece points at Get Out, where
the light on the character seems to come from the practicals of the
two lamps on both sides. One practical gives you a look; two gives
you a place (elabsai). The AMVFX pair follows that split honestly
on both sides: each lamp is the alibi the audience reads, and the
Point light hidden inside its shade is the worker that throws the
warm pool.

Where it sits on the AMVFX stage, and why: the lamp stands ON the
floor (y = -1, the ground plane's height — the plate is 2 units tall,
centred on the origin), at the second wash's azimuth by default
(azimuth 180, directly behind the plate, the other side of the stage
from the first lamp), a short distance behind the plate — so it reads
in the frame as a second floor lamp in the room the plate shows, the
pair straddling the plate front and back. The default distance (2.5)
sits inside the ground plane's default depth (4.0); an editor who
pushes it further out should extend the ground plane to match. The
lamp is the same lamp as the first — same parts, same proportions,
same warm bulb — because the two lamps are a pair, not a main and a
spare: the second wash is the first wash's equal, so its lamp is the
first lamp's equal too.

Defaults: azimuth 180 (directly behind the plate — where the second
wash comes from), distance 2.5 (on the floor behind the plate, inside
the default ground plane), height 0.9 (a lamp against a 2-unit plate),
strength 2.0 W — about an 800 lm LED bulb (Blender manual's "Power of
Lights" table: 800 lm LED = 2.1 W). The bulb is the same warm
tungsten, about 2700 K, as the first lamp: the two lamps are the same
kind of fixture in the same room. The bulb takes a panel gel
(v0.24.0) — ``bulb_color_for_gel`` — so the two lamps can hold
different gels: tungsten + cool is the recommended opposite-
temperature pair, one warm domestic bulb and one cool daylight bulb
in the same room. The wash gels stay planning colours for the Suns,
not the lamps' bulbs — the first lamp stays warm while its wash is
green, so the second lamp stays warm while its wash is magenta,
until an editor gels a lamp on purpose.

``practical2_position`` returns where the second lamp's base sits on
the floor; ``lamp2_parts`` returns the part dimensions for a lamp of
a given height (the same parts as the first lamp, so a taller second
lamp stays in proportion the same way); ``bulb_color`` returns the
warm tungsten RGBA; ``bulb_color_for_gel`` returns the bulb RGBA for
a panel gel id. ``lamp2_motivates_wash2`` pins the pairing: the
second lamp stands at the second wash's centre azimuth, on the floor
behind the plate, while the first lamp stands at the first wash's
centre azimuth in front of it — the two lamps straddle the plate the
way the two washes straddle the backdrop.
"""
import math

from amvfx import practical_lamp, second_background_animation

PRACTICAL2_NAME = "AMVFX_Practical2"
PRACTICAL2_BASE_NAME = "AMVFX_Practical2_Base"
PRACTICAL2_STAND_NAME = "AMVFX_Practical2_Stand"
PRACTICAL2_SHADE_NAME = "AMVFX_Practical2_Shade"
PRACTICAL2_BULB_NAME = "AMVFX_Practical2_Bulb"
PRACTICAL2_LIGHT_NAME = "AMVFX_Practical2Light"

DEFAULT_AZIMUTH = 180.0  # directly behind the plate — the wash side
DEFAULT_DISTANCE = 2.5  # on the floor behind the plate
DEFAULT_HEIGHT = 0.9  # a lamp against a 2-unit plate
DEFAULT_STRENGTH = 2.0  # watts — about an 800 lm LED bulb (manual)


def practical2_position(azimuth_deg=DEFAULT_AZIMUTH,
                        distance=DEFAULT_DISTANCE,
                        floor_y=practical_lamp.FLOOR_Y):
    """Where the second lamp's base sits on the floor.

    Returns (x, floor_y, z): the azimuth direction from the plate
    centre, in the floor plane — sin(az) across, cos(az) toward the
    camera — at the given distance. Azimuth 180 is directly behind
    the plate (-Z), the same compass as amvfx/lighting.py, so the
    lamp stands where the second background wash comes from by
    default. The lamp stands on the floor, not at the second wash's
    height: a Sun's position does not affect the render, but a lamp
    is a thing in the room, and things in rooms stand on the floor.
    """
    return practical_lamp.practical_position(azimuth_deg, distance,
                                            floor_y=floor_y)


def lamp2_parts(height=DEFAULT_HEIGHT):
    """Part dimensions for a second lamp of ``height``.

    The same parts as the first lamp — base disc, stand, shade cone
    (wider at the bottom, like a real lampshade) and bulb sphere
    sitting mid-shade — all in Blender units, all measured from the
    floor (local Y up from the lamp's base), all scaling with the
    height, so the proportions hold for any lamp size in the panel's
    range. The two lamps are the same lamp, built twice.
    """
    return practical_lamp.lamp_parts(height)


def bulb_color():
    """Warm tungsten RGBA (~2700 K) for the bulb and the Point light.

    The same warm tungsten as the first lamp: the two lamps are the
    same kind of fixture in the same room.
    """
    return practical_lamp.bulb_color()


def bulb_color_for_gel(gel="tungsten"):
    """Bulb RGBA for a panel gel id — the same gel table as the
    first lamp, so the two lamps can hold different gels."""
    return practical_lamp.bulb_color_for_gel(gel)


def lamp2_motivates_wash2(azimuth_deg=DEFAULT_AZIMUTH,
                          distance=DEFAULT_DISTANCE):
    """True when the second lamp motivates the second wash.

    The lamp stands at the second wash's centre azimuth — the
    azimuth the second wash's arc is centred on — on the floor
    behind the plate (z < 0), while the first lamp stands at the
    first wash's centre azimuth in front of it (z > 0): the two
    lamps straddle the plate the way the two washes straddle the
    backdrop, each lamp on the side its wash comes from.
    """
    if abs((azimuth_deg - second_background_animation.DEFAULT_AZIMUTH
            + 180.0) % 360.0 - 180.0) > 1e-9:
        return False
    x, _, z = practical2_position(azimuth_deg, distance)
    if z >= 0.0:
        return False  # behind the plate, not in front of it
    fx, _, fz = practical_lamp.practical_position()
    if fz <= 0.0:
        return False  # the first lamp must be in front
    # Same distance out, opposite sides: the pair is symmetric
    # about the plate, the way the two washes are.
    return abs(math.hypot(x, z) - math.hypot(fx, fz)) < 1e-9
