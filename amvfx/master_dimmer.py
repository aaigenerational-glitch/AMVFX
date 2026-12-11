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


# Animated fade (v0.40.0): keyframe the dimmer itself so the whole
# rig can fade in/out against the edit. Two keyframes only -- start
# and end -- with linear or smooth (smoothstep) easing between them;
# before the start and after the end the dimmer holds its end value,
# exactly how Blender extrapolates a two-keyframe F-curve.
DIMMER_FADE_EASINGS = ("linear", "smooth")
DIMMER_FADE_DEFAULT_FRAMES = 48
DIMMER_FADE_DEFAULT_FROM = 0.0
DIMMER_FADE_DEFAULT_TO = 1.0


def _check_frame(value, name, minimum):
    if not isinstance(value, int) or isinstance(value, bool):
        raise ValueError(f"{name} must be an integer frame, got {value!r}")
    if value < minimum:
        raise ValueError(f"{name} must be >= {minimum}, got {value}")
    return value


def _check_easing(easing):
    if easing not in DIMMER_FADE_EASINGS:
        raise ValueError(
            f"dimmer fade easing must be one of {DIMMER_FADE_EASINGS}, "
            f"got {easing!r}")
    return easing


def dimmer_fade_keyframes(start_frame, frames, from_dimmer, to_dimmer,
                          easing="smooth"):
    """The two (frame, dimmer) keyframes of a rig fade.

    ``frames`` is the fade length: the end keyframe lands at
    ``start_frame + frames``. Easing is validated here even though
    only the two end values are keyframed, so a bad easing fails
    before anything is written into the scene.
    """
    start_frame = _check_frame(start_frame, "start_frame", 1)
    frames = _check_frame(frames, "frames", 1)
    _check_easing(easing)
    return ((start_frame, _check_dimmer(from_dimmer)),
            (start_frame + frames, _check_dimmer(to_dimmer)))


def dimmer_at_frame(frame, start_frame, frames, from_dimmer, to_dimmer,
                    easing="smooth"):
    """Dimmer value at ``frame`` during a fade (holds outside it)."""
    (start, first), (end, last) = dimmer_fade_keyframes(
        start_frame, frames, from_dimmer, to_dimmer, easing)
    if not isinstance(frame, (int, float)) or isinstance(frame, bool) \
            or not math.isfinite(frame):
        raise ValueError(f"frame must be a finite number, got {frame!r}")
    if frame <= start:
        return first
    if frame >= end:
        return last
    t = (frame - start) / (end - start)
    if easing == "smooth":
        t = t * t * (3.0 - 2.0 * t)
    return first + (last - first) * t


# Fade-in / hold / fade-out envelope (v0.41.0): the whole shot in one
# operator -- rig rises from the floor to the peak, holds there, then
# falls back to the floor. Four keyframes (three when the hold is 0,
# where the peak is a single point the two fades meet at).
DIMMER_ENVELOPE_DEFAULT_FADE_IN_FRAMES = 48
DIMMER_ENVELOPE_DEFAULT_HOLD_FRAMES = 96
DIMMER_ENVELOPE_DEFAULT_FADE_OUT_FRAMES = 48
DIMMER_ENVELOPE_DEFAULT_FLOOR = 0.0
DIMMER_ENVELOPE_DEFAULT_PEAK = 1.0


def dimmer_envelope_keyframes(start_frame, fade_in_frames, hold_frames,
                              fade_out_frames, floor_dimmer=0.0,
                              peak_dimmer=1.0, easing="smooth"):
    """The (frame, dimmer) keyframes of a fade-in/hold/fade-out.

    Timeline: ``start`` at the floor, ``start + fade_in`` at the
    peak, ``+ hold`` still at the peak, ``+ fade_out`` back at the
    floor. A zero hold collapses the two peak keys into one point.
    """
    start_frame = _check_frame(start_frame, "start_frame", 1)
    fade_in_frames = _check_frame(fade_in_frames, "fade_in_frames", 1)
    hold_frames = _check_frame(hold_frames, "hold_frames", 0)
    fade_out_frames = _check_frame(
        fade_out_frames, "fade_out_frames", 1)
    _check_easing(easing)
    floor_dimmer = _check_dimmer(floor_dimmer)
    peak_dimmer = _check_dimmer(peak_dimmer)
    peak_start = start_frame + fade_in_frames
    peak_end = peak_start + hold_frames
    end = peak_end + fade_out_frames
    keys = [(start_frame, floor_dimmer), (peak_start, peak_dimmer)]
    if hold_frames:
        keys.append((peak_end, peak_dimmer))
    keys.append((end, floor_dimmer))
    return tuple(keys)


def dimmer_envelope_at_frame(frame, start_frame, fade_in_frames,
                             hold_frames, fade_out_frames,
                             floor_dimmer=0.0, peak_dimmer=1.0,
                             easing="smooth"):
    """Dimmer value at ``frame`` inside an envelope (holds outside)."""
    keys = dimmer_envelope_keyframes(
        start_frame, fade_in_frames, hold_frames, fade_out_frames,
        floor_dimmer, peak_dimmer, easing)
    if not isinstance(frame, (int, float)) or isinstance(frame, bool) \
            or not math.isfinite(frame):
        raise ValueError(f"frame must be a finite number, got {frame!r}")
    if frame <= keys[0][0]:
        return keys[0][1]
    if frame >= keys[-1][0]:
        return keys[-1][1]
    for (f0, v0), (f1, v1) in zip(keys, keys[1:]):
        if f0 <= frame <= f1:
            if v0 == v1:  # the hold segment
                return v0
            t = (frame - f0) / (f1 - f0)
            if easing == "smooth":
                t = t * t * (3.0 - 2.0 * t)
            return v0 + (v1 - v0) * t
    return keys[-1][1]  # unreachable; keeps the contract total
