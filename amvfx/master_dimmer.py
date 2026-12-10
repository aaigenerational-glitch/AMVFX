"""Rig master dimmer math (roadmap camera-rig track, v0.26.0).

One exposure slider for the whole scene-planning rig: it scales all
five Sun lights (key / fill / rim / two washes) and both practical
lamps' Point lights by the same factor, so every ratio the editor
dialled in -- the 2:1 key:fill, the even wash pair, a preset's 15:1
noir -- survives the ride, and gels and positions are untouched.
This is the lighting-console grand master idea (one fader scaling
every fixture's intensity proportionally, colour and position
attributes untouched; at 100% the show plays as built, at 0 it is
dark without changing any programmed level), widened past 100% so
the rig can also be ridden up against a brighter grade.

The dimmer is a multiplier on top of the panel strengths, never a
rewrite of them: returning it to 1.0 restores the exact rig, and a
lighting preset sets the panel strengths without touching the
dimmer (a grand master is not stored in a cue).

Pure math, no Blender import: the add-on ships standalone and carries
its own copy of these constants/formulas;
tests/test_master_dimmer.py pins the two equal.
"""

import math

MASTER_DIMMER_MIN = 0.0
MASTER_DIMMER_MAX = 2.0
MASTER_DIMMER_DEFAULT = 1.0

# The seven rig lights the dimmer scales, by their panel-strength
# role. Order is panel order: five Suns, then the two lamp Points.
RIG_LIGHTS = ("key", "fill", "rim", "bg", "bg2", "lamp", "lamp2")

# Bulb glow emission at dimmer 1.0; the glow scales with the dimmer
# so a blacked-out rig does not leave two bulbs glowing at full.
BULB_EMISSION = 5.0


def _check_dimmer(dimmer):
    if not isinstance(dimmer, (int, float)) or isinstance(dimmer, bool):
        raise ValueError(f"master dimmer must be a number, got {dimmer!r}")
    if not math.isfinite(dimmer):
        raise ValueError(f"master dimmer must be finite, got {dimmer!r}")
    if not MASTER_DIMMER_MIN <= dimmer <= MASTER_DIMMER_MAX:
        raise ValueError(
            f"master dimmer {dimmer} outside "
            f"{MASTER_DIMMER_MIN}-{MASTER_DIMMER_MAX}")
    return float(dimmer)


def scaled_energy(base_strength, dimmer):
    """One light's energy under the dimmer: base strength x dimmer."""
    dimmer = _check_dimmer(dimmer)
    if not isinstance(base_strength, (int, float)) or \
            isinstance(base_strength, bool):
        raise ValueError(
            f"base strength must be a number, got {base_strength!r}")
    if not math.isfinite(base_strength) or base_strength < 0:
        raise ValueError(
            f"base strength must be finite and >= 0, got {base_strength!r}")
    return float(base_strength) * dimmer


def scaled_rig(strengths, dimmer):
    """All seven rig energies under the dimmer, ratios preserved.

    ``strengths`` maps each RIG_LIGHTS role to its panel strength.
    Missing or unknown roles fail loudly rather than silently
    leaving a light unscaled.
    """
    dimmer = _check_dimmer(dimmer)
    unknown = set(strengths) - set(RIG_LIGHTS)
    if unknown:
        raise ValueError(f"unknown rig light(s): {sorted(unknown)}")
    missing = [role for role in RIG_LIGHTS if role not in strengths]
    if missing:
        raise ValueError(f"missing rig light(s): {missing}")
    return {role: scaled_energy(strengths[role], dimmer)
            for role in RIG_LIGHTS}


def bulb_emission(dimmer):
    """Bulb glow emission strength under the dimmer."""
    return BULB_EMISSION * _check_dimmer(dimmer)


def exposure_stops(dimmer):
    """The dimmer as photographic stops: 0.5 = -1 stop, 2.0 = +1.

    Zero is a blackout, not a stop value, so it raises.
    """
    dimmer = _check_dimmer(dimmer)
    if dimmer == 0.0:
        raise ValueError("master dimmer 0 is a blackout, not a stop value")
    return math.log2(dimmer)
