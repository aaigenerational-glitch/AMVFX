"""Visible-practical-lamp math for the AMVFX Blender scene-planning
tools.

Pure stdlib (no bpy), so the Gradio app, the CLI and the tests can use
it — the Blender add-on calls the same values through the same
convention as amvfx/lighting.py, amvfx/background_animation.py and
the other animation modules (the add-on ships standalone, so it
re-implements the placement inline; the values must match, which
tests/test_practical_lamp.py pins down).

The practical is the thirteenth stone of the camera-rig track: a lamp
the camera can actually see, standing on the ground plane in front of
the plate, motivating the background wash. The four-point rig's
background light is a Sun — directional, invisible in frame — so the
wash it throws has no visible source. A practical closes that gap:
the lamp is the alibi the audience reads, and the Point light hidden
inside its shade is the worker that throws the warm pool of light.

The guides agree on the job (see docs/depth-3d-lighting-guide.md):
a practical is a working light fixture that appears in the frame
(LibreTexts ch.13, dfirentals, HSM University CINE-221 lesson 6).
Practicals justify where light comes from, add depth and separation,
and tell the audience what kind of room this is — and the lamp itself
is usually the alibi, not the worker: the practical is dimmed so its
shade glows a stop or two above the face instead of clipping, while
a source from the same direction does the real lighting. The AMVFX
lamp follows that split honestly: the bulb is an emissive mesh that
glows warm without clipping the plate, and the Point light inside
the shade — same warm colour, same position — does the actual
lighting, at a modest power.

Where it sits on the AMVFX stage, and why: the lamp stands ON the
floor (y = -1, the ground plane's height — the plate is 2 units tall,
centred on the origin), at the background light's azimuth by default
(azimuth 0, straight in front, camera side), a short distance in
front of the plate — so it reads in the lower frame as a floor lamp
in the room the plate shows, not as a floating gizmo. The default
distance (2.5) sits inside the ground plane's default depth (4.0);
an editor who pushes it further out should extend the ground plane
to match. The lamp is deliberately small against the 2-unit plate:
0.9 units tall by default, a table/floor lamp, not a streetlight.

Defaults: azimuth 0 (straight in front, camera side — where the
background wash comes from), distance 2.5 (on the floor in front of
the plate, inside the default ground plane), height 0.9 (a lamp
against a 2-unit plate), strength 2.0 W — about an 800 lm LED bulb
(Blender manual's "Power of Lights" table: 800 lm LED = 2.1 W,
1000 lm bulb = 2.9 W, candle = 0.05 W). A Point light's power is
radiant flux in Watts, not the electrical watts on a bulb's box
(manual, same page), so the panel value is a real-world power, not
a planning fudge like the Sun strengths.

Bulb colour: warm tungsten, about 2700 K — the colour the guides
call domestic (dfirentals: 2700 K reads domestic, 3000 K slightly
upscale). The (1.0, 0.65, 0.35) RGB is the usual warm-tungsten
approximation for that temperature, used for both the emissive bulb
material and the Point light so the glow and the light agree.

The bulb takes a panel gel (v0.24.0): ``bulb_color_for_gel`` returns
the bulb colour for a gel id from amvfx/wash_gel.py — "tungsten" is
the warm bulb the lamp already had, so the default look is
unchanged, and any other gel recolours the bulb AND its Point light
together, so the glow and the light never disagree. A gel on a lamp
is a different bulb, not a sheet in front of one: a cool bulb is a
daylight bulb, a red bulb is a red bulb. The recommended pair for
the two lamps is tungsten + cool — opposite colour temperatures —
because the guides' rule for mixed light is that no single white
balance neutralises both, so the editor picks which lamp reads
"right" and the other reads as colour contrast.

``practical_position`` returns where the lamp's base sits on the
floor; ``lamp_parts`` returns the part dimensions for a lamp of a
given height, as fractions of that height, so a taller lamp stays
in proportion; ``bulb_color`` returns the warm tungsten RGBA.
"""
import math

from amvfx import wash_gel

FLOOR_Y = -1.0  # the ground plane's height (plate is 2 units tall)
PRACTICAL_NAME = "AMVFX_Practical"
PRACTICAL_LIGHT_NAME = "AMVFX_PracticalLight"
PRACTICAL_GLOW_MAT_NAME = "AMVFX_PracticalGlow"
PRACTICAL_SHADE_MAT_NAME = "AMVFX_PracticalShade"

DEFAULT_AZIMUTH = 0.0  # straight in front (camera side), the wash side
DEFAULT_DISTANCE = 2.5  # on the floor in front of the plate
DEFAULT_HEIGHT = 0.9  # a lamp against a 2-unit plate
DEFAULT_STRENGTH = 2.0  # watts — about an 800 lm LED bulb (manual)
BULB_COLOR = (1.0, 0.65, 0.35, 1.0)  # warm tungsten, ~2700 K
BULB_EMISSION_STRENGTH = 5.0  # glows without clipping the plate

# Part sizes as fractions of the lamp height, so a taller lamp stays
# in proportion. For the 0.9 default: base radius 0.13, base 0.03
# tall, stand 0.02 thick, shade 0.23 tall (0.18 wide at the bottom,
# 0.10 at the top), bulb 0.05 in radius, mid-shade.
BASE_RADIUS_FRACTION = 0.14
BASE_HEIGHT_FRACTION = 0.035
STAND_RADIUS_FRACTION = 0.022
SHADE_HEIGHT_FRACTION = 0.25
SHADE_BOTTOM_RADIUS_FRACTION = 0.20
SHADE_TOP_RADIUS_FRACTION = 0.11
BULB_RADIUS_FRACTION = 0.06


def _check(azimuth_deg, distance, height):
    if not 0.0 <= azimuth_deg <= 360.0:
        raise ValueError(f"azimuth must be in [0, 360], got {azimuth_deg}")
    if not 0.0 < distance <= 10.0:
        raise ValueError(f"distance must be in (0, 10], got {distance}")
    if not 0.3 <= height <= 2.0:
        raise ValueError(f"height must be in [0.3, 2.0], got {height}")


def practical_position(azimuth_deg=DEFAULT_AZIMUTH,
                       distance=DEFAULT_DISTANCE, floor_y=FLOOR_Y):
    """Where the lamp's base sits on the floor.

    Returns (x, floor_y, z): the azimuth direction from the plate
    centre, in the floor plane — sin(az) across, cos(az) toward the
    camera — at the given distance. Azimuth 0 is straight in front
    of the plate (camera side, +Z), the same compass as
    amvfx/lighting.py, so the lamp stands where the background wash
    comes from by default. The lamp stands on the floor, not at the
    background light's height: a Sun's position does not affect the
    render, but a lamp is a thing in the room, and things in rooms
    stand on the floor.
    """
    _check(azimuth_deg, distance, DEFAULT_HEIGHT)
    az = math.radians(azimuth_deg)
    return (math.sin(az) * distance, floor_y, math.cos(az) * distance)


def lamp_parts(height=DEFAULT_HEIGHT):
    """Part dimensions for a lamp of ``height``.

    Returns a dict of (radius / height / centre-height) values, all
    in Blender units, all measured from the floor (local Y up from
    the lamp's base): the base disc, the stand, the shade cone
    (wider at the bottom, like a real lampshade) and the bulb sphere
    sitting mid-shade. Everything scales with the height, so the
    proportions hold for any lamp size in the panel's range.
    """
    if not 0.3 <= height <= 2.0:
        raise ValueError(f"height must be in [0.3, 2.0], got {height}")
    base_height = BASE_HEIGHT_FRACTION * height
    shade_height = SHADE_HEIGHT_FRACTION * height
    stand_top = height - shade_height
    return {
        "base_radius": BASE_RADIUS_FRACTION * height,
        "base_height": base_height,
        "base_y": base_height / 2.0,
        "stand_radius": STAND_RADIUS_FRACTION * height,
        "stand_height": stand_top - base_height,
        "stand_y": base_height + (stand_top - base_height) / 2.0,
        "shade_height": shade_height,
        "shade_bottom_radius": SHADE_BOTTOM_RADIUS_FRACTION * height,
        "shade_top_radius": SHADE_TOP_RADIUS_FRACTION * height,
        "shade_y": height - shade_height / 2.0,
        "bulb_radius": BULB_RADIUS_FRACTION * height,
        "bulb_y": height - shade_height / 2.0,
    }


def bulb_color():
    """Warm tungsten RGBA (~2700 K) for the bulb and the Point light."""
    return BULB_COLOR


def bulb_color_for_gel(gel="tungsten"):
    """Bulb RGBA for a panel gel id (wash_gel table).

    "tungsten" is the warm bulb the lamp already had, so the default
    look is unchanged; any other gel recolours the bulb AND its
    Point light together — the glow and the light never disagree.
    An unknown gel id fails loudly through wash_gel.gel_rgb, the
    same contract as the wash/key/fill/rim gels.
    """
    r, g, b = wash_gel.gel_rgb(gel)
    return (r, g, b, 1.0)
