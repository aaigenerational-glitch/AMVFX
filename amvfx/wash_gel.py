"""Gel colours for the scene-planning lights in the AMVFX Blender
add-on.

Pure stdlib (no bpy), so the Gradio app, the CLI and the tests can use
it — the Blender add-on calls the same values through the same
convention as amvfx/background_animation.py and
amvfx/second_background_animation.py (the add-on ships standalone,
so it carries its own copy of this table; tests/test_wash_gel.py pins
the two tables equal so they cannot drift).

What a gel is, in one line: a sheet of coloured transparent material
in front of a light that tints the light passing through it. The
studio guides agree on how gels are used on background lights
(see docs/depth-3d-lighting-guide.md):

- two background lights, one on each side of the backdrop at about
  45 degrees off its middle, each gelled its own colour, is the
  colour-split background — the backdrop takes the colour of the
  gels, so one grey backdrop becomes any backdrop;
- the pairs that work are complementary colours on the wheel: blue +
  orange is the most popular, magenta + green is high-energy and
  modern, red + teal reads as cinema. Two cool tones or two warm
  tones together are additive, not contrasting — the split needs one
  of each, or two colours from opposite sides;
- gel the background and secondary lights, not the key: the subject
  stays neutrally lit while the colour lives behind them, which is
  what keeps skin tones believable;
- a saturated gel eats light output, so the colour's strength is
  controlled by the light's power as much as by the gel.

The same guides describe the three-point rig's own split (v0.20.0):
a WARM key and a COOL fill — the tungsten-key + daylight-fill look.
The split only works because the key's gel is kept LIGHT: a quarter
CTO simply warms the key, while a full CTO on the key (with a
daylight white balance) turns the face saturated orange. The fill's
cool gel is pale for the same reason — a saturated blue fill flattens
warm skin and reads sickly — and the warm rim is the kicker that
restores warmth at the edges (the guides' baseline rule: a cool
gelled light wants a warm light at the back, about half the key's
power, and the rim IS that light, at half the key's strength). The
rim lights hair and shoulders, not the face, so it can carry a
fuller warm orange than the key ever should.

The values below are LINEAR RGB planning colours for Blender — a
Sun light's ``color`` and a Principled BSDF's Base Color are both
linear — chosen to read as the named gel in the viewport. They are
NOT measured gel transmission spectra (a real Rosco or Lee gel is a
spectral curve, not one RGB triple), and the guide says so: the gel
is a planning choice, the exact hue is finished in the grade.

The two wash defaults reproduce the washes as they already looked:
the first wash's arrow was green and the second wash's arrow was
magenta, so the default gels are green and magenta — the colour-split
pair the guides name — and the default look of the stage is unchanged,
except that the Suns themselves now carry the colour their arrows
already showed. Picking "None (white)" on both gels gives back the
plain even white backdrop the two washes threw before gels existed.

The key/fill/rim defaults do NOT reproduce the old look, on purpose:
the three Suns were plain white before gels, and the warm-key /
cool-fill / warm-rim split is the feature — a pale warm key, a pale
cool fill, a warm orange rim. The arrows follow the same gels, so
the key arrow lightens from yellow to pale warm and the fill arrow
from deep blue to pale cool, while the rim arrow is the orange it
already was. Picking "None (white)" on all three gels gives back the
plain white rig the three-point lights threw before gels existed.

``gel_rgb`` returns the linear RGB triple for a gel id;
``recommended_pairs`` lists the (first-wash gel, second-wash gel,
why) pairs the guides agree on, starting with the default pair;
``recommended_key_fill_rim`` is the (key, fill, rim, why) split for
the three-point rig; ``recommended_lamp_pair`` is the (first-lamp
gel, second-lamp gel, why) pair for the two practical lamps.

The lamps (v0.24.0) take gels the same way the Suns do, but the gel
means something different on a lamp: there is no sheet in front of
the bulb, the bulb IS the colour — a tungsten bulb, a daylight bulb,
a coloured bulb. The table gains one gel for them, "tungsten", which
is the bulb colour the lamps already had ((1.0, 0.65, 0.35), about
2700 K), so both lamps default to tungsten and the default look of
the stage is unchanged. The recommended lamp pair is tungsten +
cool — opposite colour temperatures, the mixed-temperature room the
guides describe — and unlike the washes and the three-point rig the
lamps do NOT ship on it: a mixed-temperature room is a look an
editor chooses, not a default, because no single white balance
neutralises both lamps at once.
"""
# id -> (linear RGB, panel label, what it reads as)
GELS = {
    "none": ((1.0, 1.0, 1.0), "None (white)",
             "No gel — plain white light, the even white backdrop"),
    "green": ((0.30, 0.85, 0.40), "Green",
              "The first wash's arrow colour; with magenta, the "
              "high-energy modern split"),
    "magenta": ((0.95, 0.35, 0.75), "Magenta",
                "The second wash's arrow colour; with green, the "
                "high-energy modern split"),
    "blue": ((0.15, 0.35, 1.00), "Blue",
             "Full blue; with orange, the most popular complementary "
             "pair, cool on one side and warm on the other"),
    "orange": ((1.00, 0.55, 0.15), "Orange",
               "Warm orange (CTO family); with blue, the most popular "
               "complementary pair, dusk light against a cool backdrop"),
    "red": ((1.00, 0.12, 0.08), "Red",
            "Primary red; with teal, the cinema split"),
    "teal": ((0.10, 0.75, 0.85), "Teal",
             "Teal / cyan; with red, the cinema split"),
    "purple": ((0.55, 0.25, 1.00), "Purple",
               "Purple; with yellow-green it is the dramatic split, "
               "with blue it is the harmonious cool pair"),
    "warm": ((1.00, 0.80, 0.55), "Warm (pale CTO)",
             "Pale warm, about a quarter CTO — the key's default "
             "gel: warms the key without turning skin orange"),
    "cool": ((0.65, 0.82, 1.00), "Cool (pale CTB)",
             "Pale cool, about a quarter CTB — the fill's default "
             "gel: the cool fill that makes the warm key read warm"),
    "tungsten": ((1.00, 0.65, 0.35), "Warm tungsten (~2700 K)",
                 "Domestic warm tungsten — the practical lamps' "
                 "default gel: the bulb colour the lamps already "
                 "had, so the default look of the lamps is "
                 "unchanged; with cool, the opposite-temperature "
                 "pair for the two lamps"),
}

DEFAULT_BG_GEL = "green"  # first wash: the green its arrow already was
DEFAULT_BG2_GEL = "magenta"  # second wash: the magenta its arrow was
DEFAULT_KEY_GEL = "warm"  # key: pale warm, kept light for skin tones
DEFAULT_FILL_GEL = "cool"  # fill: pale cool, the warm-key/cool-fill split
DEFAULT_RIM_GEL = "orange"  # rim: warm orange, its arrow's colour already
DEFAULT_LAMP_GEL = "tungsten"  # first lamp: the warm bulb it already had
DEFAULT_LAMP2_GEL = "tungsten"  # second lamp: the same warm bulb

# (key gel, fill gel, rim gel, why) — the warm-key/cool-fill split the
# guides agree on, with the key's gel kept light.
RECOMMENDED_KEY_FILL_RIM = (
    "warm", "cool", "orange",
    "Warm key, cool fill, warm rim — the split the guides describe: "
    "a pale warm key flatters skin, a pale cool fill makes the warm "
    "key read warm by contrast, and a warm rim separates the subject "
    "from the backdrop")

# (first-wash gel, second-wash gel, why) — the complementary pairs
# the guides agree on, default pair first.
RECOMMENDED_PAIRS = (
    ("green", "magenta",
     "High-energy and modern — the default, the two arrows' colours"),
    ("blue", "orange",
     "The most popular complementary pair — cool one side, warm the "
     "other, dusk light against a cool backdrop"),
    ("red", "teal",
     "The cinema split — red and teal evoke film, not the studio"),
    ("none", "none",
     "No gels — the even white backdrop the two washes threw before"),
)


def gel_names():
    """Gel ids in panel order."""
    return list(GELS.keys())


def gel_rgb(name):
    """Linear RGB triple for a gel id.

    Raises ValueError on an unknown id — the panel only ever offers
    the ids in ``GELS``, so an unknown id means a caller passed a
    stale or mistyped name, and failing loudly beats silently
    lighting the backdrop white.
    """
    try:
        return GELS[name][0]
    except (KeyError, TypeError):
        raise ValueError(
            f"unknown gel {name!r}; known gels: {', '.join(GELS)}")


def gel_label(name):
    """Panel label for a gel id (same ValueError contract as
    ``gel_rgb``)."""
    try:
        return GELS[name][1]
    except (KeyError, TypeError):
        raise ValueError(
            f"unknown gel {name!r}; known gels: {', '.join(GELS)}")


def recommended_pairs():
    """The (first-wash gel, second-wash gel, why) pairs the guides
    agree on, default pair first."""
    return RECOMMENDED_PAIRS


def default_pair_is_recommended():
    """Pin the pairing: the default gels are the first recommended
    pair — the stage ships colour-split, not accidentally plain."""
    return RECOMMENDED_PAIRS[0][:2] == (DEFAULT_BG_GEL, DEFAULT_BG2_GEL)


# (first-lamp gel, second-lamp gel, why) — the opposite-temperature
# pair the guides describe for two practicals in one room: one warm
# domestic bulb and one cool daylight bulb, so the two lamps read as
# two different kinds of light in the same room instead of two copies
# of the same fixture. The default pair is tungsten + tungsten (the
# lamps as they already looked); the recommended pair is the
# deliberate mixed-temperature choice, not the default.
RECOMMENDED_LAMP_PAIR = (
    "tungsten", "cool",
    "Opposite colour temperatures — a warm 2700 K lamp in front and "
    "a cool daylight lamp behind, so the two lamps read as two "
    "different kinds of light in the same room; the guides' rule "
    "for mixed light is that no single white balance neutralises "
    "both, so the editor picks which lamp reads 'right' and the "
    "other reads as colour contrast, which is the point")


def recommended_lamp_pair():
    """The (first-lamp gel, second-lamp gel, why) pair for the two
    practical lamps — opposite colour temperatures, tungsten + cool."""
    return RECOMMENDED_LAMP_PAIR


def recommended_key_fill_rim():
    """The (key gel, fill gel, rim gel, why) split the guides agree
    on — a pale warm key, a pale cool fill, a warm rim."""
    return RECOMMENDED_KEY_FILL_RIM


def default_key_fill_rim_is_recommended():
    """Pin the split: the three defaults are the recommended split —
    the rig ships warm-key/cool-fill, not accidentally plain."""
    return RECOMMENDED_KEY_FILL_RIM[:3] == (
        DEFAULT_KEY_GEL, DEFAULT_FILL_GEL, DEFAULT_RIM_GEL)
