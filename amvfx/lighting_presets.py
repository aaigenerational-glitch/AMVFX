"""Named lighting presets for the AMVFX Blender scene-planning rig.

Pure stdlib (no bpy), so the Gradio app, the CLI and the tests can use
it — the Blender add-on duplicates the table inline (it ships
standalone) and tests/test_lighting_presets.py pins the two tables
equal so they cannot drift, the same convention as
amvfx/wash_gel.py.

One click, one look: a preset sets all five lights' azimuth,
elevation, strength and gel at once, plus both practical lamps'
gel and strength, so an editor starts from a known look instead
of dialling each light by hand — and the visible sources match
the look: a preset that set the washes green + magenta while
leaving both lamps warm tungsten would leave the alibi and the
worker disagreeing. The preset only ever touches those
twenty-four panel values — arcs and frame counts are the editor's
own, and a preset never touches them. The values are the panel's
values (azimuth 0-360, elevation 5-89, strength 0.1-10.0, a gel id
from amvfx/wash_gel.py; lamp strength 0.05-22.0 W), so a preset
can never hand the panel a value the panel would refuse.

The three presets, and what the guides agree on (see
docs/depth-3d-lighting-guide.md for the sources):

- Interview — the rig's default look, named. The classic
  three-point interview: a soft key 45 deg off the camera axis and
  45 deg up, a fill on the opposite side near camera height at half
  the key (the 2:1 key:fill ratio the interview guides quote), a
  rim behind at half the key, and the two washes at a third of the
  key in the green + magenta split. The warm-key / cool-fill split
  is the same one the gel guides describe. Both practical lamps
  stay warm tungsten at full strength — the domestic room the
  interview look assumes.
- Music video — the same geometry, turned up. The key takes a
  saturated orange gel and the fill a full blue one — the
  complementary pair the music-video guides name (blue on the key
  and orange on the fill reads dark and eerie; orange on the key
  and blue on the fill reads warmer, which is the one used here) —
  the fill drops to a third of the key so the contrast bites, the
  rim runs near the key's strength in magenta so the edge pops off
  the background, and both washes run at 1.5 in the green + magenta
  split so the colour lives behind the subject too. The lamps join
  the colour: the first takes a warm gel, the second a saturated
  magenta — the magenta bulb matches the back wash it motivates,
  so the visible source and the wash agree.
- Noir — low-key, 15:1. The noir guides agree on the recipe: a
  hard key, steep (60 deg up, at the top of the 45-60 deg band the
  guides quote) and off to one side, almost no fill (0.2 against a
  3.0 key — a 15:1 key:fill ratio, the 16:1 end of the 8:1-16:1+
  noir band, so the shadow side goes nearly black), a strong rim
  for separation (the backlight the noir checklist keeps), and the
  background washes dropped to 0.3 so the backdrop falls off into
  darkness. No gels anywhere on the Suns: noir is white hard light
  and shadow, and a gelled key would tint the one face the frame
  has. The lamps are the exception the noir guides themselves
  name: a low-powered practical with a warm bulb, kept dim, is
  the single pool of light in the dark room — so both lamps drop
  to a warm gel at 0.5 W, a quarter of their interview strength.

The preset values are planning values, like every other panel
value: the key's gel is a planning colour, not a measured spectrum,
and the exact hue is finished in the grade.

``preset_settings`` returns a deep copy of one preset's settings,
so a caller can change the copy without touching the table;
``preset_key_fill_ratio`` is the key:fill strength ratio, the
number the guides quote when they describe a look.
"""
from amvfx import wash_gel

# lamp id -> panel prop prefixes (the first lamp's panel props are
# lamp_gel / practical_strength; the second lamp's are lamp2_gel /
# practical2_strength — the gel prefix and the strength prefix do
# not match, so the operator writes the four props explicitly).
LAMPS = ("lamp", "lamp2")

# The panel's lamp-strength range, in watts (the practical_strength
# / practical2_strength FloatProperty range; the builders clamp to
# it as well). A preset must never hand the panel a lamp strength
# outside it.
LAMP_STRENGTH_MIN = 0.05
LAMP_STRENGTH_MAX = 22.0

# light id -> panel prop prefix (the key light's panel props are
# light_azimuth / light_elevation / light_strength / light_gel).
LIGHTS = ("key", "fill", "rim", "bg", "bg2")
PANEL_PREFIX = {
    "key": "light",
    "fill": "fill",
    "rim": "rim",
    "bg": "bg",
    "bg2": "bg2",
}

# preset id -> (panel label, one-line description, per-light settings,
# per-lamp settings)
# per-light setting: (azimuth, elevation, strength, gel id)
# per-lamp setting: (gel id, strength in watts) — a gel on a lamp is
# a different bulb, not a sheet, so the preset sets the bulb's colour
# and its watts together; the lamp's position is never touched (the
# lamps stay where the editor put them, at the washes' azimuths).
PRESETS = {
    "interview": (
        "Interview",
        "The classic three-point interview — soft 2:1 key:fill, "
        "warm key, cool fill, even green + magenta washes",
        {
            "key": (315.0, 45.0, 3.0, "warm"),
            "fill": (45.0, 30.0, 1.5, "cool"),
            "rim": (225.0, 45.0, 1.5, "orange"),
            "bg": (0.0, 20.0, 1.0, "green"),
            "bg2": (180.0, 20.0, 1.0, "magenta"),
        },
        {
            "lamp": ("tungsten", 2.0),
            "lamp2": ("tungsten", 2.0),
        },
    ),
    "music_video": (
        "Music video",
        "Saturated complementary gels, a strong magenta rim, colour "
        "washes at full strength — the look the music-video guides "
        "describe",
        {
            "key": (315.0, 45.0, 3.0, "orange"),
            "fill": (45.0, 30.0, 1.0, "blue"),
            "rim": (225.0, 45.0, 2.5, "magenta"),
            "bg": (0.0, 20.0, 1.5, "green"),
            "bg2": (180.0, 20.0, 1.5, "magenta"),
        },
        {
            "lamp": ("warm", 2.0),
            "lamp2": ("magenta", 2.0),
        },
    ),
    "noir": (
        "Noir",
        "Low-key 15:1 — a steep hard white key, almost no fill, a "
        "strong rim, and the backdrop dropped into darkness",
        {
            "key": (300.0, 60.0, 3.0, "none"),
            "fill": (45.0, 30.0, 0.2, "none"),
            "rim": (225.0, 45.0, 2.5, "none"),
            "bg": (0.0, 20.0, 0.3, "none"),
            "bg2": (180.0, 20.0, 0.3, "none"),
        },
        {
            "lamp": ("warm", 0.5),
            "lamp2": ("warm", 0.5),
        },
    ),
}

DEFAULT_PRESET = "interview"


def preset_names():
    """Preset ids in panel order."""
    return list(PRESETS.keys())


def preset_label(name):
    """Panel label for a preset id (ValueError on an unknown id)."""
    try:
        return PRESETS[name][0]
    except KeyError:
        raise ValueError(
            f"unknown lighting preset {name!r}; known presets: "
            f"{', '.join(PRESETS)}")


def preset_description(name):
    """One-line description for a preset id (same ValueError
    contract as ``preset_label``)."""
    try:
        return PRESETS[name][1]
    except KeyError:
        raise ValueError(
            f"unknown lighting preset {name!r}; known presets: "
            f"{', '.join(PRESETS)}")


def _check_settings(settings):
    for light, (az, el, strength, gel) in settings.items():
        if light not in LIGHTS:
            raise ValueError(f"unknown light {light!r} in preset")
        if not 0.0 <= az <= 360.0:
            raise ValueError(
                f"{light} azimuth must be in [0, 360], got {az}")
        if not 5.0 <= el <= 89.0:
            raise ValueError(
                f"{light} elevation must be in [5, 89] (the panel's "
                f"range), got {el}")
        if not 0.1 <= strength <= 10.0:
            raise ValueError(
                f"{light} strength must be in [0.1, 10] (the panel's "
                f"range), got {strength}")
        wash_gel.gel_rgb(gel)  # ValueError on an unknown gel id


def preset_settings(name):
    """A deep copy of one preset's per-light settings:
    ``{light: {"azimuth": .., "elevation": .., "strength": ..,
    "gel": ..}}``. Raises ValueError on an unknown preset id, and
    on any setting outside the panel's own ranges or with an
    unknown gel — a preset must never hand the panel a value the
    panel would refuse."""
    try:
        _label, _desc, settings, _lamps = PRESETS[name]
    except KeyError:
        raise ValueError(
            f"unknown lighting preset {name!r}; known presets: "
            f"{', '.join(PRESETS)}")
    _check_settings(settings)
    return {light: {"azimuth": az, "elevation": el,
                    "strength": strength, "gel": gel}
            for light, (az, el, strength, gel)
            in settings.items()}


def _check_lamp_settings(lamps):
    for lamp, (gel, strength) in lamps.items():
        if lamp not in LAMPS:
            raise ValueError(f"unknown lamp {lamp!r} in preset")
        if not LAMP_STRENGTH_MIN <= strength <= LAMP_STRENGTH_MAX:
            raise ValueError(
                f"{lamp} strength must be in "
                f"[{LAMP_STRENGTH_MIN}, {LAMP_STRENGTH_MAX}] W "
                f"(the panel's range), got {strength}")
        wash_gel.gel_rgb(gel)  # ValueError on an unknown gel id


def preset_lamp_settings(name):
    """A deep copy of one preset's per-lamp settings:
    ``{lamp: {"gel": .., "strength": ..}}`` — the bulb colour and
    its watts, together. Raises ValueError on an unknown preset id,
    and on any setting outside the panel's own ranges or with an
    unknown gel — a preset must never hand the panel a value the
    panel would refuse. The lamps' positions are never in a preset:
    a preset re-colours and re-powers the lamps where they stand."""
    try:
        _label, _desc, _settings, lamps = PRESETS[name]
    except KeyError:
        raise ValueError(
            f"unknown lighting preset {name!r}; known presets: "
            f"{', '.join(PRESETS)}")
    _check_lamp_settings(lamps)
    return {lamp: {"gel": gel, "strength": strength}
            for lamp, (gel, strength) in lamps.items()}


def preset_key_fill_ratio(name):
    """Key:fill strength ratio for a preset — the number the guides
    quote when they describe a look (2:1 interview, 15:1 noir)."""
    settings = preset_settings(name)
    return (settings["key"]["strength"]
            / settings["fill"]["strength"])


def interview_lamps_are_the_panel_defaults():
    """Pin the anchor: the Interview preset's lamps are exactly the
    panel's own lamp defaults — both warm tungsten at 2.0 W — so
    applying Interview to a fresh panel changes nothing about the
    lamps either, and the rig ships as an interview look, named,
    lamps included."""
    lamps = preset_lamp_settings("interview")
    return lamps == {
        "lamp": {"gel": "tungsten", "strength": 2.0},
        "lamp2": {"gel": "tungsten", "strength": 2.0},
    }


def interview_is_the_panel_defaults():
    """Pin the anchor: the Interview preset is exactly the panel's
    own defaults — key 315/45/3.0 warm, fill 45/30/1.5 cool, rim
    225/45/1.5 orange, washes green + magenta at 1.0 — so applying
    Interview to a fresh panel changes nothing, and the rig ships
    as an interview look, named."""
    settings = preset_settings("interview")
    return settings == {
        "key": {"azimuth": 315.0, "elevation": 45.0,
                "strength": 3.0, "gel": "warm"},
        "fill": {"azimuth": 45.0, "elevation": 30.0,
                 "strength": 1.5, "gel": "cool"},
        "rim": {"azimuth": 225.0, "elevation": 45.0,
                "strength": 1.5, "gel": "orange"},
        "bg": {"azimuth": 0.0, "elevation": 20.0,
               "strength": 1.0, "gel": "green"},
        "bg2": {"azimuth": 180.0, "elevation": 20.0,
                "strength": 1.0, "gel": "magenta"},
    }
