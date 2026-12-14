"""AMV Looks Pack (WIP, started 2026-12-10): colour looks as
lift/gamma/gain + contrast/saturation/temperature, exportable and
importable as industry-standard .cube 3D LUTs.

Core engine only in this bundle — the film-strip looks browser with
live previews on the user's own clip follows. Pure numpy; images are
float RGB in [0, 1] (uint8 accepted). LUT array convention:
lut[b, g, r] (the .cube file order: red varies fastest).
"""
import math
from dataclasses import asdict, dataclass

import numpy as np


@dataclass
class Look:
    name: str = "Neutral"
    lift: float = 0.0        # shadow lift (-0.5..0.5)
    gamma: float = 1.0       # midtone gamma (0.2..3)
    gain: float = 1.0        # highlight gain (0..3)
    contrast: float = 1.0    # around 0.5 (0..3)
    saturation: float = 1.0  # 0 = mono (0..3)
    temperature: float = 0.0  # -1 cool .. +1 warm
    glow: float = 0.0         # spatial bloom 0..1 (not in .cube LUTs)
    vignette: float = 0.0     # spatial edge falloff 0..1 (not in LUTs)
    rays: float = 0.0         # spatial light rays 0..1 (not in LUTs)
    grain: float = 0.0        # spatial film grain 0..1 (not in LUTs)
    halation: float = 0.0     # spatial red-orange highlight halo 0..1
    aberration: float = 0.0   # spatial chromatic aberration 0..1
    sharpen: float = 0.0      # spatial unsharp mask 0..1 (not in LUTs)
    diffusion: float = 0.0    # spatial soft-focus diffusion 0..1
    tiltshift: float = 0.0    # spatial tilt-shift miniature blur 0..1
    streak: float = 0.0       # spatial anamorphic streaks 0..1
    halftone: float = 0.0     # spatial manga halftone dots 0..1
    outline: float = 0.0      # spatial toon outline 0..1
    mosaic: float = 0.0       # spatial pixel mosaic 0..1
    scanlines: float = 0.0    # spatial CRT scanlines 0..1
    fisheye: float = 0.0      # spatial fisheye bulge 0..1
    speedlines: float = 0.0   # spatial manga speed lines 0..1
    glitch: float = 0.0       # spatial glitch slice shift 0..1
    ripple: float = 0.0       # spatial ripple wave warp 0..1
    swirl: float = 0.0        # spatial vortex swirl warp 0..1
    kaleidoscope: float = 0.0  # spatial mirror-fold kaleidoscope 0..1
    zoomblur: float = 0.0     # spatial radial zoom blur 0..1
    spinblur: float = 0.0     # spatial rotational spin blur 0..1
    motionblur: float = 0.0   # spatial directional motion blur 0..1
    echo: float = 0.0         # spatial ghost-echo copies 0..1
    lightleak: float = 0.0    # spatial warm film light leak 0..1
    letterbox: float = 0.0    # spatial cinematic black bars 0..1
    reflect: float = 0.0      # spatial mirror-floor reflection 0..1
    sparkle: float = 0.0      # spatial shoujo star sparkles 0..1
    petals: float = 0.0       # spatial falling sakura petals 0..1
    snow: float = 0.0         # spatial falling snow 0..1
    rain: float = 0.0         # spatial falling rain streaks 0..1
    leaves: float = 0.0       # spatial falling autumn leaves 0..1
    fireflies: float = 0.0    # spatial glowing fireflies 0..1
    bubbles: float = 0.0      # spatial soap bubbles 0..1
    confetti: float = 0.0     # spatial party confetti 0..1
    hearts: float = 0.0       # spatial floating hearts 0..1
    stars: float = 0.0        # spatial gold stars 0..1
    butterflies: float = 0.0  # spatial butterflies 0..1
    feathers: float = 0.0     # spatial floating feathers 0..1
    embers: float = 0.0       # spatial rising embers 0..1
    dust: float = 0.0         # spatial drifting dust motes 0..1
    pollen: float = 0.0       # spatial drifting pollen 0..1
    mist: float = 0.0         # spatial low mist bands 0..1
    aurora: float = 0.0       # spatial aurora curtains 0..1
    lanterns: float = 0.0     # spatial sky lanterns 0..1
    comets: float = 0.0       # spatial comet shower 0..1
    fireworks: float = 0.0    # spatial firework bursts 0..1
    balloons: float = 0.0     # spatial party balloons 0..1
    kites: float = 0.0        # spatial festival kites 0..1
    pinwheels: float = 0.0    # spatial garden pinwheels 0..1
    paperplanes: float = 0.0  # spatial paper planes 0..1
    dragonflies: float = 0.0  # spatial dragonflies 0..1
    bees: float = 0.0         # spatial honeybees 0..1
    ladybugs: float = 0.0     # spatial ladybugs 0..1
    acorns: float = 0.0       # spatial acorns 0..1
    mushrooms: float = 0.0    # spatial mushrooms 0..1
    pinecones: float = 0.0    # spatial pinecones 0..1
    seashells: float = 0.0    # spatial seashells 0..1
    snowflakes: float = 0.0   # spatial snowflakes 0..1
    icicles: float = 0.0      # spatial icicles 0..1
    frost: float = 0.0        # spatial frost 0..1
    dew: float = 0.0          # spatial dew 0..1
    cobwebs: float = 0.0      # spatial cobwebs 0..1
    moths: float = 0.0        # spatial moths 0..1

    # Clamp notes from validated() ("gamma 99 is outside ...;
    # using 3"), mirroring relight settings.adjustments. Not a
    # dataclass field (no annotation), so to_dict()/asdict and the
    # saved preset format are unchanged; validated() sets an
    # instance list, unvalidated looks read this empty default.
    adjustments = []

    def __post_init__(self):
        # Instance list, never the shared class list: appending to
        # one unvalidated look's adjustments used to pollute every
        # other look's notes.
        self.adjustments = []

    def validated(self):
        adjustments = []

        def num(v, lo, hi, field):
            # np.bool_ is not a bool subclass, so it slipped past
            # this guard and float(np.True_) silently became 1.0
            # (a full-strength field from a boolean flag).
            # Strings/bytes ("0.5") float() would silently coerce;
            # a quoted number in an imported preset is a type error,
            # not a value — refuse it plainly like a bool.
            # A 1-element ndarray float()s only via a deprecated
            # ndim>0-to-scalar conversion (a future NumPy errors),
            # and memoryview/bytearray of b"0.5" silently coerce
            # like bytes — refuse all three plainly. 0-d arrays
            # and np scalars stay valid numbers.
            if isinstance(v, (bool, np.bool_, str, bytes, bytearray,
                              memoryview)) or (
                    isinstance(v, np.ndarray) and v.ndim > 0):
                raise ValueError(f"look {field} must be a number")
            try:
                v = float(v)
            except OverflowError:
                # A huge int (10**400 in a hand-edited/imported
                # preset) overflows float() — it is finite and far
                # outside the range, so clamp by sign like any
                # other out-of-range value instead of crashing.
                out = hi if v > 0 else lo
                adjustments.append(
                    f"{field} is far outside the allowed range "
                    f"{lo:g}..{hi:g}; using {out:g}")
                return out
            except (TypeError, ValueError):
                raise ValueError(f"look {field} must be a number") from None
            if not math.isfinite(v):
                raise ValueError(f"look {field} must be finite")
            out = max(lo, min(hi, v))
            if out != v:
                # Imported/hand-edited values used to clamp
                # silently, so the saved/rendered look differed
                # from the numbers asked for with no explanation.
                adjustments.append(
                    f"{field} {v:g} is outside the allowed range "
                    f"{lo:g}..{hi:g}; using {out:g}")
            return out
        # A null/non-string name (e.g. "name": null in an imported
        # preset) used to become the literal name "None" (bytes
        # became "b'x'"); fall back to the plain default instead.
        # Control characters inside a name (a newline pasted into
        # an imported preset) survived strip() and broke every
        # one-line surface the name lands on — preset lists, the
        # .cube TITLE, log lines. Collapse them to spaces first.
        # Lone surrogates (a "\ud800" escape in an imported
        # preset's JSON) survived too and crashed every UTF-8
        # write the name lands in — .cube TITLE, preset save.
        # Collapse them like control characters; also strip the
        # trailing space an 80-char truncation can leave behind.
        raw = "".join(c if " " <= c != "\x7f"
                      and not "\ud800" <= c <= "\udfff" else " "
                      for c in self.name) \
            if isinstance(self.name, str) else ""
        name = " ".join(raw.split())[:80].rstrip()
        look = Look(name=name or "Look",
                    lift=num(self.lift, -0.5, 0.5, "lift"),
                    gamma=num(self.gamma, 0.2, 3.0, "gamma"),
                    gain=num(self.gain, 0.0, 3.0, "gain"),
                    contrast=num(self.contrast, 0.0, 3.0, "contrast"),
                    saturation=num(self.saturation, 0.0, 3.0, "saturation"),
                    temperature=num(self.temperature, -1.0, 1.0,
                                    "temperature"),
                    glow=num(self.glow, 0.0, 1.0, "glow"),
                    vignette=num(self.vignette, 0.0, 1.0, "vignette"),
                    rays=num(self.rays, 0.0, 1.0, "rays"),
                    grain=num(self.grain, 0.0, 1.0, "grain"),
                    halation=num(self.halation, 0.0, 1.0, "halation"),
                    aberration=num(self.aberration, 0.0, 1.0,
                                   "aberration"),
                    sharpen=num(self.sharpen, 0.0, 1.0, "sharpen"),
                    diffusion=num(self.diffusion, 0.0, 1.0,
                                  "diffusion"),
                    tiltshift=num(self.tiltshift, 0.0, 1.0,
                                  "tiltshift"),
                    streak=num(self.streak, 0.0, 1.0, "streak"),
                    halftone=num(self.halftone, 0.0, 1.0,
                                 "halftone"),
                    outline=num(self.outline, 0.0, 1.0, "outline"),
                    mosaic=num(self.mosaic, 0.0, 1.0, "mosaic"),
                    scanlines=num(self.scanlines, 0.0, 1.0,
                                  "scanlines"),
                    fisheye=num(self.fisheye, 0.0, 1.0, "fisheye"),
                    speedlines=num(self.speedlines, 0.0, 1.0,
                                   "speedlines"),
                    glitch=num(self.glitch, 0.0, 1.0, "glitch"),
                    ripple=num(self.ripple, 0.0, 1.0, "ripple"),
                    swirl=num(self.swirl, 0.0, 1.0, "swirl"),
                    kaleidoscope=num(self.kaleidoscope, 0.0, 1.0,
                                     "kaleidoscope"),
                    zoomblur=num(self.zoomblur, 0.0, 1.0, "zoomblur"),
                    spinblur=num(self.spinblur, 0.0, 1.0, "spinblur"),
                    motionblur=num(self.motionblur, 0.0, 1.0,
                                   "motionblur"),
                    echo=num(self.echo, 0.0, 1.0, "echo"),
                    lightleak=num(self.lightleak, 0.0, 1.0,
                                  "lightleak"),
                    letterbox=num(self.letterbox, 0.0, 1.0,
                                  "letterbox"),
                    reflect=num(self.reflect, 0.0, 1.0, "reflect"),
                    sparkle=num(self.sparkle, 0.0, 1.0, "sparkle"),
                    petals=num(self.petals, 0.0, 1.0, "petals"),
                    snow=num(self.snow, 0.0, 1.0, "snow"),
                    rain=num(self.rain, 0.0, 1.0, "rain"),
                    leaves=num(self.leaves, 0.0, 1.0, "leaves"),
                    fireflies=num(self.fireflies, 0.0, 1.0,
                                  "fireflies"),
                    bubbles=num(self.bubbles, 0.0, 1.0, "bubbles"),
                    confetti=num(self.confetti, 0.0, 1.0,
                                 "confetti"),
                    hearts=num(self.hearts, 0.0, 1.0, "hearts"),
                    stars=num(self.stars, 0.0, 1.0, "stars"),
                    butterflies=num(self.butterflies, 0.0, 1.0,
                                    "butterflies"),
                    feathers=num(self.feathers, 0.0, 1.0,
                                 "feathers"),
                    embers=num(self.embers, 0.0, 1.0, "embers"),
                    dust=num(self.dust, 0.0, 1.0, "dust"),
                    pollen=num(self.pollen, 0.0, 1.0, "pollen"),
                    mist=num(self.mist, 0.0, 1.0, "mist"),
                    aurora=num(self.aurora, 0.0, 1.0, "aurora"),
                    lanterns=num(self.lanterns, 0.0, 1.0, "lanterns"),
                    comets=num(self.comets, 0.0, 1.0, "comets"),
                    fireworks=num(self.fireworks, 0.0, 1.0,
                                  "fireworks"),
                    balloons=num(self.balloons, 0.0, 1.0,
                                 "balloons"),
                    kites=num(self.kites, 0.0, 1.0, "kites"),
                    pinwheels=num(self.pinwheels, 0.0, 1.0,
                                  "pinwheels"),
                    paperplanes=num(self.paperplanes, 0.0, 1.0,
                                    "paperplanes"),
                    dragonflies=num(self.dragonflies, 0.0, 1.0,
                                    "dragonflies"),
                    bees=num(self.bees, 0.0, 1.0, "bees"),
                    ladybugs=num(self.ladybugs, 0.0, 1.0,
                                 "ladybugs"),
                    acorns=num(self.acorns, 0.0, 1.0, "acorns"),
                    mushrooms=num(self.mushrooms, 0.0, 1.0,
                                  "mushrooms"),
                    pinecones=num(self.pinecones, 0.0, 1.0,
                                  "pinecones"),
                    seashells=num(self.seashells, 0.0, 1.0,
                                  "seashells"),
                    snowflakes=num(self.snowflakes, 0.0, 1.0,
                                   "snowflakes"),
                    icicles=num(self.icicles, 0.0, 1.0,
                                "icicles"),
                    frost=num(self.frost, 0.0, 1.0,
                              "frost"),
                    dew=num(self.dew, 0.0, 1.0,
                            "dew"),
                    cobwebs=num(self.cobwebs, 0.0, 1.0,
                                "cobwebs"),
                    moths=num(self.moths, 0.0, 1.0,
                              "moths"))
        look.adjustments = adjustments
        return look

    def to_dict(self):
        return asdict(self.validated())

    @classmethod
    def from_dict(cls, data):
        if not isinstance(data, dict):
            raise ValueError("look must be an object")
        known = {f for f in cls.__dataclass_fields__}
        look = cls(**{k: v for k, v in data.items() if k in known}
                   ).validated()
        # A typo'd field ("gammaa") used to vanish silently, so
        # the imported look differed from the file with no note.
        look.adjustments = [
            f"unknown look field {k!r} ignored"
            for k in data if k not in known] + look.adjustments
        return look


BUILTIN_LOOKS = [
    Look("Neutral"),
    Look("Anime Pop", lift=0.02, gamma=0.92, gain=1.05, contrast=1.12,
         saturation=1.35),
    Look("Soft Sakura", lift=0.06, gamma=0.95, gain=1.0, contrast=0.92,
         saturation=1.1, temperature=0.25),
    Look("Neon Night", lift=-0.03, gamma=1.05, gain=1.08, contrast=1.25,
         saturation=1.45, temperature=-0.35),
    Look("Golden Hour", lift=0.03, gamma=0.94, gain=1.06, contrast=1.05,
         saturation=1.2, temperature=0.7),
    Look("Cold Steel", lift=-0.02, gamma=1.02, gain=1.0, contrast=1.18,
         saturation=0.8, temperature=-0.6),
    Look("Mono Ink", lift=0.0, gamma=1.0, gain=1.05, contrast=1.3,
         saturation=0.0),
    Look("Faded Film", lift=0.09, gamma=0.97, gain=0.94, contrast=0.85,
         saturation=0.75, temperature=0.15),
    Look("Dream Glow", lift=0.03, gamma=0.96, gain=1.02, contrast=0.98,
         saturation=1.15, temperature=0.1, glow=0.55),
    Look("Spotlight Stage", gamma=0.98, gain=1.04, contrast=1.15,
         saturation=1.1, glow=0.25, vignette=0.7),
    Look("God Rays", lift=0.02, gamma=0.96, gain=1.04, contrast=1.05,
         saturation=1.1, temperature=0.15, glow=0.3, rays=0.65),
    Look("Vintage Grain", lift=0.05, gamma=0.98, gain=0.98,
         contrast=0.95, saturation=0.85, temperature=0.2,
         vignette=0.35, grain=0.6),
    Look("Retro Halation", lift=0.04, gamma=0.97, gain=1.02,
         contrast=0.98, saturation=1.05, temperature=0.3,
         glow=0.2, grain=0.25, halation=0.7),
    Look("Prism Edge", gamma=0.98, gain=1.04, contrast=1.15,
         saturation=1.25, temperature=-0.1, glow=0.15,
         aberration=0.65),
    Look("Crisp Lines", gamma=0.99, gain=1.02, contrast=1.12,
         saturation=1.15, sharpen=0.7),
    Look("Soft Diffusion", lift=0.03, gamma=0.97, gain=1.01,
         contrast=0.96, saturation=1.08, temperature=0.12,
         glow=0.18, diffusion=0.65),
    Look("Miniature Diorama", gamma=0.96, gain=1.04, contrast=1.08,
         saturation=1.4, tiltshift=0.7),
    Look("Anamorphic Streak", gamma=0.97, gain=1.05, contrast=1.14,
         saturation=1.15, temperature=-0.15, glow=0.15, streak=0.7),
    Look("Manga Halftone", gamma=0.98, gain=1.03, contrast=1.18,
         saturation=0.45, halftone=0.75),
    Look("Toon Outline", gamma=0.98, gain=1.03, contrast=1.1,
         saturation=1.2, outline=0.75),
    Look("Pixel Mosaic", gamma=0.98, gain=1.04, contrast=1.12,
         saturation=1.3, mosaic=0.7),
    Look("CRT Scanlines", lift=0.02, gamma=0.97, gain=1.05,
         contrast=1.12, saturation=1.25, temperature=-0.1,
         vignette=0.3, scanlines=0.7),
    Look("Fisheye Pop", gamma=0.97, gain=1.05, contrast=1.14,
         saturation=1.3, vignette=0.25, fisheye=0.65),
    Look("Speed Lines", gamma=0.98, gain=1.04, contrast=1.16,
         saturation=1.2, speedlines=0.7),
    Look("Glitch Cut", gamma=0.98, gain=1.04, contrast=1.18,
         saturation=1.25, temperature=-0.1, glitch=0.7),
    Look("Ripple Wave", gamma=0.97, gain=1.04, contrast=1.1,
         saturation=1.3, temperature=-0.2, ripple=0.65),
    Look("Vortex Swirl", gamma=0.97, gain=1.04, contrast=1.12,
         saturation=1.35, temperature=-0.15, swirl=0.65),
    Look("Kaleidoscope", gamma=0.97, gain=1.04, contrast=1.12,
         saturation=1.4, temperature=-0.1, kaleidoscope=0.8),
    Look("Zoom Rush", gamma=0.97, gain=1.05, contrast=1.14,
         saturation=1.3, temperature=-0.05, zoomblur=0.7),
    Look("Spin Streak", gamma=0.97, gain=1.05, contrast=1.14,
         saturation=1.3, temperature=0.05, spinblur=0.7),
    Look("Motion Rush", gamma=0.97, gain=1.05, contrast=1.14,
         saturation=1.3, temperature=-0.05, motionblur=0.7),
    Look("Ghost Echo", gamma=0.97, gain=1.05, contrast=1.14,
         saturation=1.25, temperature=-0.15, echo=0.7),
    Look("Film Light Leak", lift=0.04, gamma=0.97, gain=1.03,
         contrast=0.98, saturation=1.05, temperature=0.3,
         grain=0.2, lightleak=0.7),
    Look("Cinema Bars", gamma=0.95, gain=1.04, contrast=1.12,
         saturation=1.1, temperature=-0.05, vignette=0.25,
         letterbox=0.8),
    Look("Mirror Floor", gamma=0.96, gain=1.03, contrast=1.1,
         saturation=1.12, temperature=-0.1, vignette=0.2,
         reflect=0.75),
    Look("Shoujo Sparkle", lift=0.03, gamma=0.96, gain=1.03,
         contrast=1.02, saturation=1.18, temperature=0.12,
         glow=0.2, sparkle=0.75),
    Look("Sakura Petals", lift=0.04, gamma=0.96, gain=1.02,
         contrast=1.0, saturation=1.15, temperature=0.18,
         glow=0.15, petals=0.75),
    Look("Winter Snow", lift=0.03, gamma=0.97, gain=1.02,
         contrast=1.03, saturation=0.92, temperature=-0.22,
         glow=0.12, snow=0.75),
    Look("Rainy Day", lift=0.02, gamma=0.98, gain=1.01,
         contrast=1.06, saturation=0.88, temperature=-0.3,
         glow=0.1, rain=0.75),
    Look("Autumn Leaves", lift=0.03, gamma=0.97, gain=1.03,
         contrast=1.05, saturation=1.12, temperature=0.35,
         glow=0.15, leaves=0.75),
    Look("Firefly Night", lift=-0.02, gamma=0.95, gain=0.98,
         contrast=1.08, saturation=1.05, temperature=-0.15,
         glow=0.2, vignette=0.3, fireflies=0.8),
    Look("Dream Bubbles", lift=0.04, gamma=0.96, gain=1.02,
         contrast=0.98, saturation=1.12, temperature=-0.08,
         glow=0.18, bubbles=0.75),
    Look("Party Confetti", lift=0.02, gamma=0.95, gain=1.04,
         contrast=1.08, saturation=1.3, temperature=0.08,
         glow=0.12, confetti=0.8),
    Look("Sweet Hearts", lift=0.05, gamma=0.96, gain=1.02,
         contrast=1.02, saturation=1.22, temperature=0.22,
         glow=0.22, hearts=0.75),
    Look("Golden Stars", lift=0.02, gamma=0.96, gain=1.03,
         contrast=1.06, saturation=1.18, temperature=0.15,
         glow=0.2, stars=0.75),
    Look("Butterfly Garden", lift=0.04, gamma=0.97, gain=1.02,
         contrast=1.02, saturation=1.2, temperature=0.08,
         glow=0.18, butterflies=0.7),
    Look("Floating Feathers", lift=0.05, gamma=0.98, gain=1.01,
         contrast=0.98, saturation=1.05, temperature=0.05,
         glow=0.25, feathers=0.7),
    Look("Rising Embers", lift=-0.02, gamma=1.02, gain=1.0,
         contrast=1.08, saturation=1.15, temperature=0.22,
         glow=0.3, vignette=0.25, embers=0.7),
    Look("Dust Motes", lift=0.04, gamma=0.97, gain=1.02,
         contrast=1.0, saturation=1.02, temperature=0.18,
         glow=0.2, vignette=0.2, dust=0.7),
    Look("Spring Pollen", lift=0.03, gamma=0.98, gain=1.03,
         contrast=1.02, saturation=1.12, temperature=0.12,
         glow=0.25, vignette=0.15, pollen=0.7),
    Look("Morning Mist", lift=0.06, gamma=1.02, gain=0.98,
         contrast=0.94, saturation=0.88, temperature=-0.08,
         glow=0.15, vignette=0.2, mist=0.7),
    Look("Northern Lights", lift=-0.02, gamma=1.0, gain=1.0,
         contrast=1.08, saturation=1.15, temperature=-0.25,
         glow=0.25, vignette=0.3, aurora=0.75),
    Look("Sky Lanterns", lift=-0.02, gamma=1.0, gain=1.0,
         contrast=1.06, saturation=1.12, temperature=0.2,
         glow=0.3, vignette=0.3, lanterns=0.75),
    Look("Comet Shower", lift=-0.02, gamma=1.0, gain=1.0,
         contrast=1.08, saturation=1.1, temperature=-0.2,
         glow=0.25, vignette=0.3, comets=0.75),
    Look("Fireworks Night", lift=-0.02, gamma=1.0, gain=1.0,
         contrast=1.08, saturation=1.18, temperature=0.05,
         glow=0.3, vignette=0.3, fireworks=0.75),
    Look("Balloon Party", lift=0.01, gamma=1.0, gain=1.02,
         contrast=1.05, saturation=1.2, temperature=0.08,
         glow=0.15, vignette=0.18, balloons=0.75),
    Look("Kite Festival", lift=0.01, gamma=1.0, gain=1.03,
         contrast=1.06, saturation=1.22, temperature=0.05,
         glow=0.12, vignette=0.15, kites=0.75),
    Look("Pinwheel Garden", lift=0.01, gamma=1.0, gain=1.02,
         contrast=1.05, saturation=1.2, temperature=0.06,
         glow=0.12, vignette=0.16, pinwheels=0.75),
    Look("Paper Plane Flight", lift=0.02, gamma=1.0, gain=1.03,
         contrast=1.04, saturation=1.12, temperature=0.02,
         glow=0.1, vignette=0.14, paperplanes=0.75),
    Look("Dragonfly Meadow", lift=0.01, gamma=1.0, gain=1.02,
         contrast=1.05, saturation=1.18, temperature=0.04,
         glow=0.12, vignette=0.15, dragonflies=0.75),
    Look("Honeybee Drift", lift=0.02, gamma=1.0, gain=1.03,
         contrast=1.04, saturation=1.16, temperature=0.06,
         glow=0.1, vignette=0.14, bees=0.75),
    Look("Ladybug Meadow", lift=0.01, gamma=1.0, gain=1.02,
         contrast=1.05, saturation=1.2, temperature=0.03,
         glow=0.1, vignette=0.16, ladybugs=0.75),
    Look("Acorn Drop", lift=0.01, gamma=1.0, gain=1.02,
         contrast=1.06, saturation=1.14, temperature=0.08,
         glow=0.08, vignette=0.2, acorns=0.75),
    Look("Toadstool Grove", lift=0.01, gamma=1.0, gain=1.02,
         contrast=1.05, saturation=1.16, temperature=0.02,
         glow=0.1, vignette=0.22, mushrooms=0.75),
    Look("Pinecone Hollow", lift=0.01, gamma=1.0, gain=1.02,
         contrast=1.07, saturation=1.12, temperature=0.14,
         glow=0.07, vignette=0.24, pinecones=0.75),
    Look("Seashell Shore", lift=0.02, gamma=1.0, gain=1.03,
         contrast=1.04, saturation=1.14, temperature=0.08,
         glow=0.12, vignette=0.18, seashells=0.75),
    Look("Snowflake Waltz", lift=0.02, gamma=1.0, gain=1.02,
         contrast=1.05, saturation=1.06, temperature=-0.16,
         glow=0.14, vignette=0.20, snowflakes=0.75),
    Look("Icicle Cathedral", lift=0.01, gamma=1.0, gain=1.02,
         contrast=1.07, saturation=1.04, temperature=-0.20,
         glow=0.16, vignette=0.24, icicles=0.75),
    Look("Frostbite Frame", lift=0.02, gamma=1.0, gain=1.01,
         contrast=1.06, saturation=1.03, temperature=-0.18,
         glow=0.12, vignette=0.22, frost=0.75),
    Look("Dewdrop Dawn", lift=0.01, gamma=1.0, gain=1.03,
         contrast=1.05, saturation=1.08, temperature=0.06,
         glow=0.14, vignette=0.18, dew=0.75),
    Look("Cobweb Corner", lift=-0.01, gamma=1.0, gain=0.99,
         contrast=1.08, saturation=0.92, temperature=-0.06,
         glow=0.06, vignette=0.30, cobwebs=0.75),
    Look("Mothlight", lift=-0.01, gamma=1.0, gain=1.0,
         contrast=1.06, saturation=0.95, temperature=0.08,
         glow=0.20, vignette=0.34, moths=0.75),
]


def look_names():
    return [look.name for look in BUILTIN_LOOKS]


def builtin_look(name):
    # Clean like Look.validated() cleans saved names (control
    # characters / lone surrogates to spaces, whitespace runs
    # collapsed): "Rising  Embers" or a pasted newline used to
    # miss the built-in it plainly names.
    raw = "".join(c if " " <= c != "\x7f"
                  and not "\ud800" <= c <= "\udfff" else " "
                  for c in name) if isinstance(name, str) else ""
    target = " ".join(raw.split()).lower()
    for look in BUILTIN_LOOKS:
        if look.name.lower() == target:
            return look.validated()
    raise ValueError(f"unknown look {name!r}; choices: {look_names()}")


def _as_rgb(img):
    a = np.asarray(img)
    if np.iscomplexobj(a):
        # astype(float) would silently discard the imaginary part
        # (a lone ComplexWarning) and grade the wrong image.
        raise ValueError("image must be real-valued, not complex")
    if a.dtype.kind not in "fiu":
        # astype(float) silently coerced bool masks to 0/1, string
        # arrays ("0.5") to numbers and datetimes to day counts —
        # none of those is an image; refuse them plainly.
        raise ValueError(
            f"image must be numeric pixels, got dtype {a.dtype}")
    if a.dtype == np.uint8:
        a = a.astype(np.float32) / 255.0
    elif a.dtype == np.uint16:
        # 16-bit frames (io_utils writes them) used to fall through
        # to the float clip, so every pixel above 1.0 — i.e. almost
        # the whole frame — graded as clipped white.
        a = a.astype(np.float32) / 65535.0
    elif a.dtype.kind in "iu":
        # Other integer ranges are ambiguous (0..255? 0..1023?
        # signed?) — refuse plainly instead of clipping to white.
        raise ValueError(
            f"image integer dtype {a.dtype} has no known range; "
            "use uint8, uint16 or float pixels in [0, 1]")
    a = np.asarray(a, dtype=np.float32)
    if a.ndim < 2 or a.shape[-1] != 3 or 0 in a.shape:
        raise ValueError(f"image must end in an RGB axis, got {a.shape}")
    if not np.all(np.isfinite(a)):
        raise ValueError("image contains non-finite pixels")
    return np.clip(a, 0.0, 1.0)


def has_spatial(look):
    """True when the look has glow/vignette/rays/grain/halation/aberration/sharpen/diffusion/tiltshift/streak/halftone/outline/mosaic/scanlines/fisheye/speedlines/glitch/ripple/swirl/kaleidoscope/zoomblur/spinblur/motionblur/echo/lightleak/letterbox/reflect/sparkle/petals/snow/rain/leaves/fireflies/bubbles/confetti/hearts/stars/butterflies/feathers/embers/dust/pollen/mist/aurora/lanterns/comets/fireworks/balloons/kites/pinwheels/paperplanes/dragonflies/bees/ladybugs/acorns/mushrooms/pinecones/seashells/snowflakes/icicles/frost/dew/cobwebs/moths — spatial effects a .cube
    LUT (a pure colour mapping) cannot carry; LUT export drops them."""
    look = look.validated() if isinstance(look, Look) else Look.from_dict(look)
    return bool(look.glow or look.vignette or look.rays or look.grain
                or look.halation or look.aberration or look.sharpen
                or look.diffusion or look.tiltshift or look.streak
                or look.halftone or look.outline or look.mosaic
                or look.scanlines or look.fisheye
                or look.speedlines or look.glitch or look.ripple
                or look.swirl or look.kaleidoscope
                or look.zoomblur or look.spinblur
                or look.motionblur or look.echo
                or look.lightleak or look.letterbox or look.reflect
                or look.sparkle or look.petals or look.snow
                or look.rain or look.leaves or look.fireflies
                or look.bubbles or look.confetti
                or look.hearts or look.stars
                or look.butterflies or look.feathers
                or look.embers or look.dust or look.pollen
                or look.mist or look.aurora
                or look.lanterns or look.comets
                or look.fireworks or look.balloons
                or look.kites or look.pinwheels
                or look.paperplanes or look.dragonflies
                or look.bees or look.ladybugs
                or look.acorns or look.mushrooms
                or look.pinecones or look.seashells
                or look.snowflakes or look.icicles
                or look.frost or look.dew or look.cobwebs
                or look.moths)


def _box_blur(img, radius):
    """Separable box blur (edge-replicated), pure numpy."""
    out = img
    for axis in (0, 1):
        pad = [(0, 0)] * out.ndim
        pad[axis] = (radius, radius)
        padded = np.pad(out, pad, mode="edge")
        csum = np.cumsum(padded, axis=axis, dtype=np.float64)
        zero = np.zeros_like(np.take(csum, [0], axis=axis))
        csum = np.concatenate([zero, csum], axis=axis)
        n = out.shape[axis]
        hi = np.take(csum, range(2 * radius + 1, 2 * radius + 1 + n),
                     axis=axis)
        lo = np.take(csum, range(0, n), axis=axis)
        out = (hi - lo) / (2 * radius + 1)
    return out


def _apply_spatial(out, look, seed=0):
    """Glow (bright-pass bloom, screen blend) + vignette on an HxWx3
    float image. Only for real frames — never LUT grids."""
    h, w = out.shape[:2]
    if look.fisheye:
        # Fisheye bulge: a wide lens magnifies the centre and
        # compresses the edges, the classic AMV close-up warp.
        # Each output pixel samples the source pulled toward the
        # centre by a factor strongest in the middle and fading
        # to ~1 at the corners, so centre detail grows, features
        # move outward, the frame edges stay anchored and a flat
        # frame is unchanged. Runs first so every later spatial
        # effect (glow, grain, ...) applies on the warped frame.
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float64)
        cx, cy = (w - 1) / 2.0, (h - 1) / 2.0
        dx = (xx - cx) / max(cx, 1.0)
        dy = (yy - cy) / max(cy, 1.0)
        r2 = dx * dx + dy * dy
        scale = 1.0 - 0.45 * look.fisheye * np.exp(-1.5 * r2)
        sx = cx + (xx - cx) * scale
        sy = cy + (yy - cy) * scale
        x0 = np.clip(np.floor(sx).astype(int), 0, w - 1)
        y0 = np.clip(np.floor(sy).astype(int), 0, h - 1)
        x1, y1 = np.minimum(x0 + 1, w - 1), np.minimum(y0 + 1, h - 1)
        fx = np.clip(sx - x0, 0.0, 1.0)[..., None]
        fy = np.clip(sy - y0, 0.0, 1.0)[..., None]
        out = ((out[y0, x0] * (1 - fx) + out[y0, x1] * fx) * (1 - fy)
               + (out[y1, x0] * (1 - fx) + out[y1, x1] * fx) * fy)
    if look.aberration:
        # Chromatic aberration: a real lens focuses red/blue at
        # slightly different magnifications, so fringing grows with
        # distance from centre and is zero in the middle. Red is
        # sampled radially outward, blue inward, green stays put;
        # bilinear so sub-pixel shifts at low strength stay smooth.
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float64)
        cx, cy = (w - 1) / 2.0, (h - 1) / 2.0
        dx = (xx - cx) / max(cx, 1.0)
        dy = (yy - cy) / max(cy, 1.0)
        max_shift = look.aberration * max(2.0, min(h, w) / 48.0)
        def sample(chan, sx, sy):
            x0 = np.clip(np.floor(sx).astype(int), 0, w - 1)
            y0 = np.clip(np.floor(sy).astype(int), 0, h - 1)
            x1, y1 = np.minimum(x0 + 1, w - 1), np.minimum(y0 + 1, h - 1)
            fx = np.clip(sx - x0, 0.0, 1.0)
            fy = np.clip(sy - y0, 0.0, 1.0)
            return ((chan[y0, x0] * (1 - fx) + chan[y0, x1] * fx)
                    * (1 - fy)
                    + (chan[y1, x0] * (1 - fx) + chan[y1, x1] * fx) * fy)
        out = out.copy()
        out[..., 0] = sample(out[..., 0], xx + dx * max_shift,
                             yy + dy * max_shift)
        out[..., 2] = sample(out[..., 2], xx - dx * max_shift,
                             yy - dy * max_shift)
    if look.glow:
        lum = out @ np.array([0.2126, 0.7152, 0.0722])
        weight = np.clip((lum - 0.55) / 0.45, 0.0, 1.0)[..., None]
        radius = max(2, min(64, round(min(h, w) / 24)))
        bloom = _box_blur(out * weight, radius)
        bloom = _box_blur(bloom, radius)  # two passes ~ gaussian
        out = 1.0 - (1.0 - out) * (1.0 - look.glow * np.clip(bloom, 0, 1))
    if look.rays:
        # Light rays: radial (zoom) blur of the bright pass toward a
        # source just above top-centre, decayed per step, screen-
        # blended — bright areas streak downward like god rays.
        lum = out @ np.array([0.2126, 0.7152, 0.0722])
        weight = np.clip((lum - 0.5) / 0.5, 0.0, 1.0)[..., None]
        bright = out * weight
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float64)
        sx, sy = (w - 1) / 2.0, -0.12 * h
        acc = np.zeros_like(out)
        decay, total = 1.0, 0.0
        for i in range(1, 25):
            t = 1.0 - 0.035 * i  # sample point moves toward source
            ix = np.clip(np.rint(sx + (xx - sx) * t), 0, w - 1).astype(int)
            iy = np.clip(np.rint(sy + (yy - sy) * t), 0, h - 1).astype(int)
            acc += bright[iy, ix] * decay
            total += decay
            decay *= 0.92
        rays_img = np.clip(acc / total, 0.0, 1.0)
        out = 1.0 - (1.0 - out) * (1.0 - look.rays * rays_img)
    if look.halation:
        # Film halation: light bouncing off the film base halos bright
        # areas in red-orange (red travels furthest through the layers).
        # Bright-pass, wide blur, tinted warm, screen-blended; the halo
        # is subtracted at the source so highlights keep their core.
        lum = out @ np.array([0.2126, 0.7152, 0.0722])
        weight = np.clip((lum - 0.6) / 0.4, 0.0, 1.0)[..., None]
        radius = max(3, min(96, round(min(h, w) / 16)))
        halo = _box_blur(out * weight, radius)
        halo = _box_blur(halo, radius)
        halo = np.clip(halo - out * weight * 0.65, 0.0, 1.0)
        tint = np.array([1.0, 0.32, 0.08])
        out = 1.0 - (1.0 - out) * (1.0 - look.halation * halo * tint)
    if look.streak:
        # Anamorphic streaks: an anamorphic lens smears bright points
        # into long horizontal lines (classically blue). Bright-pass,
        # blurred along x ONLY (a 2D blur would just be glow), tinted
        # cool, screen-blended; dark frames gain nothing.
        lum = out @ np.array([0.2126, 0.7152, 0.0722])
        weight = np.clip((lum - 0.6) / 0.4, 0.0, 1.0)[..., None]
        bright = out * weight
        radius = max(6, min(192, round(w / 6)))
        for _ in range(2):  # two horizontal passes ~ gaussian falloff
            padded = np.pad(bright, [(0, 0), (radius, radius), (0, 0)],
                            mode="edge")
            csum = np.cumsum(padded, axis=1, dtype=np.float64)
            csum = np.concatenate(
                [np.zeros_like(csum[:, :1]), csum], axis=1)
            bright = (csum[:, 2 * radius + 1:2 * radius + 1 + w]
                      - csum[:, :w]) / (2 * radius + 1)
        tint = np.array([0.55, 0.75, 1.0])
        streak_img = np.clip(bright * 3.0, 0.0, 1.0) * tint
        out = 1.0 - (1.0 - out) * (1.0 - look.streak * streak_img)
    if look.vignette:
        yy, xx = np.mgrid[0:h, 0:w]
        dx = (xx - (w - 1) / 2) / max(w / 2, 1)
        dy = (yy - (h - 1) / 2) / max(h / 2, 1)
        r2 = dx * dx + dy * dy
        fall = np.clip((r2 - 0.35) / 1.1, 0.0, 1.0)
        fall = fall * fall * (3 - 2 * fall)  # smoothstep
        out = out * (1.0 - look.vignette * 0.8 * fall)[..., None]
    if look.tiltshift:
        # Tilt-shift miniature: a horizontal focus band through the
        # middle stays sharp while top and bottom fall off into blur,
        # so a real scene reads as a tiny model. Band half-height
        # shrinks as strength grows; a flat frame is unchanged.
        radius = max(2, min(48, round(min(h, w) / 24)))
        blurred = _box_blur(_box_blur(out, radius), radius)
        yy = np.arange(h, dtype=np.float64)
        d = np.abs(yy - (h - 1) / 2.0) / max(h / 2.0, 1.0)  # 0 centre..1 edge
        band = 0.45 - 0.3 * look.tiltshift
        fall = np.clip((d - band) / max(1.0 - band, 1e-6), 0.0, 1.0)
        fall = fall * fall * (3 - 2 * fall)  # smoothstep
        a = (look.tiltshift * fall)[:, None, None]
        out = out * (1.0 - a) + blurred * a
    if look.diffusion:
        # Soft-focus diffusion (a diffusion filter on the lens):
        # blend toward a wide blur so edges melt and highlights
        # bloom gently, while a flat frame is unchanged. Runs
        # before sharpen/grain so either can re-bite over the softness.
        radius = max(2, min(48, round(min(h, w) / 32)))
        blurred = _box_blur(_box_blur(out, radius), radius)
        a = look.diffusion * 0.6
        out = out * (1.0 - a) + blurred * a
    if look.sharpen:
        # Unsharp mask: add back the detail a small blur removes, so
        # line art and edges bite without shifting flat colour areas
        # (a flat frame is unchanged — detail there is zero). Runs
        # before grain so the grain itself is never sharpened.
        radius = max(1, min(8, round(min(h, w) / 160)))
        blurred = _box_blur(_box_blur(out, radius), radius)
        out = out + look.sharpen * 1.4 * (out - blurred)
    if look.outline:
        # Toon outline: ink line where luminance steps sharply, the
        # cel-animation edge. Gradient magnitude of a lightly blurred
        # luminance (blur first so sensor noise / grain-scale texture
        # does not ink the whole frame), soft-thresholded so gentle
        # shading gradients stay unlined, then the mask is blurred a
        # touch for line width and multiplied in as ink. A flat
        # frame has zero gradient and is unchanged. Runs before
        # halftone/grain so neither texture gets outlined.
        lum = out @ np.array([0.2126, 0.7152, 0.0722])
        radius = max(1, min(6, round(min(h, w) / 240)))
        smooth = _box_blur(lum[..., None], radius)[..., 0]
        # np.gradient crashes on a 1-row/1-column frame (preview
        # strip); the gradient along a length-1 axis is zero.
        gy = np.gradient(smooth, axis=0) if h > 1 else np.zeros_like(smooth)
        gx = np.gradient(smooth, axis=1) if w > 1 else np.zeros_like(smooth)
        mag = np.sqrt(gx * gx + gy * gy)
        mask = np.clip((mag - 0.03) / 0.18, 0.0, 1.0)
        mask = mask * mask * (3 - 2 * mask)  # smoothstep
        mask = _box_blur(mask[..., None], radius)[..., 0]
        out = out * (1.0 - look.outline * 0.85
                     * np.clip(mask, 0.0, 1.0))[..., None]
    if look.mosaic:
        # Pixel mosaic: average the frame into square blocks and
        # blow them back up nearest-neighbour, the pixel-art /
        # retro-game read. Block size grows with strength (and
        # scales with frame size so previews match exports); a
        # flat frame is unchanged and mean colour is preserved.
        # Runs before halftone/grain so those textures stay crisp
        # over the blocks instead of being averaged away.
        block = max(2, round(2 + look.mosaic
                             * max(2.0, min(h, w) / 20.0)))
        ph = (block - h % block) % block
        pw = (block - w % block) % block
        padded = np.pad(out, [(0, ph), (0, pw), (0, 0)], mode="edge")
        small = padded.reshape((h + ph) // block, block,
                               (w + pw) // block, block, 3
                               ).mean(axis=(1, 3))
        out = np.repeat(np.repeat(small, block, axis=0),
                        block, axis=1)[:h, :w]
    if look.halftone:
        # Manga halftone (screentone): a regular dot grid whose dot
        # radius grows as the local tone darkens, like printed manga
        # shading. Inside a dot the frame darkens toward ink, between
        # dots it lifts slightly toward paper; pure white has no dots
        # and pure black stays black, so flat extremes are unchanged.
        # Runs before grain so grain can still texture over the dots.
        cell = max(4.0, min(16.0, round(min(h, w) / 48.0)))
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float64)
        # Rotate the grid ~15 degrees, the classic screentone angle,
        # so dots do not line up with pixel rows/columns.
        ca, sa = math.cos(math.radians(15.0)), math.sin(math.radians(15.0))
        u = (xx * ca - yy * sa) / cell
        v = (xx * sa + yy * ca) / cell
        du = np.abs(u - np.floor(u) - 0.5)
        dv = np.abs(v - np.floor(v) - 0.5)
        dist = np.sqrt(du * du + dv * dv)  # 0 at dot centre, ~0.71 corner
        lum = out @ np.array([0.2126, 0.7152, 0.0722])
        # Coverage pi*r^2 = 1-lum, so dot area carries the tone.
        radius = np.sqrt(np.clip(1.0 - lum, 0.0, 1.0) / math.pi)
        mask = np.clip((radius - dist) * cell / 1.5 + 0.5, 0.0, 1.0)
        # Fade the mask out as radius -> 0, else the smoothed edge
        # leaves a half-strength dot in pure white.
        mask = mask * np.clip(radius * cell / 1.5, 0.0, 1.0)
        # Ink/paper values chosen so the dot average reproduces the
        # original tone (a screentone must not crush exposure):
        # coverage*ink + (1-coverage)*paper == out.
        cover = np.clip(1.0 - lum, 0.0, 1.0)[..., None]
        ink = out * 0.1
        paper = np.clip((out - cover * ink)
                        / np.maximum(1.0 - cover, 1e-6), 0.0, 1.0)
        dots = mask[..., None] * ink + (1.0 - mask[..., None]) * paper
        out = out * (1.0 - look.halftone) + dots * look.halftone
    if look.scanlines:
        # CRT scanlines: a real tube draws discrete horizontal
        # lines with dark gaps between them. A cosine row profile
        # (period scales with frame height so previews match
        # exports) multiplies the frame — peaks lift slightly and
        # troughs darken by the same amount, so mean exposure is
        # preserved and pure black stays black. Runs before grain
        # so grain textures over the lines, not under them.
        period = max(3.0, min(12.0, round(h / 90.0)))
        rows = np.arange(h, dtype=np.float64)
        profile = 1.0 + look.scanlines * 0.45 * np.cos(
            2.0 * math.pi * rows / period)
        out = out * profile[:, None, None]
    if look.speedlines:
        # Manga speed lines: dark radial streaks rushing in from the
        # frame edges toward a clear centre, the classic action-
        # panel / AMV impact read. Angular sectors get a sharpened
        # cosine profile with a per-sector length jitter (hash of
        # the sector index, so it is deterministic frame to frame),
        # and a radial falloff keeps the middle clean where the
        # character sits. Multiplicative, so pure black stays black.
        # Runs before grain so grain textures over the lines.
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float64)
        dx = (xx - (w - 1) / 2.0) / max(w / 2.0, 1.0)
        dy = (yy - (h - 1) / 2.0) / max(h / 2.0, 1.0)
        r = np.sqrt(dx * dx + dy * dy)
        theta = np.arctan2(dy, dx)
        sectors = 72.0
        prof = 0.5 + 0.5 * np.cos(theta * sectors)
        prof = prof ** 6  # thin lines, wide gaps
        idx = np.floor((theta + math.pi) / (2.0 * math.pi)
                       * sectors).astype(int)
        jitter = ((idx * 2654435761) % 1000) / 1000.0  # 0..1 hash
        reach = 0.35 + 0.45 * jitter  # inner tip radius per sector
        fall = np.clip((r - reach) / 0.35, 0.0, 1.0)
        fall = fall * fall * (3 - 2 * fall)  # smoothstep
        out = out * (1.0 - look.speedlines * 0.6
                     * prof * fall)[..., None]
    if look.glitch:
        # Glitch slices: horizontal bands tear sideways by a
        # hash-chosen offset (only some bands move, so the frame
        # reads torn, not shifted), red tearing a little further
        # for the RGB-split edge. The seed re-rolls the tear per
        # frame in sequences; same seed = same tear, and a flat
        # frame is unchanged. Edge-clamped, never wrapped. Runs
        # before grain so grain textures over the tear.
        band_h = max(2, h // 24)
        bands = (np.arange(h) // band_h).astype(np.int64)
        hashed = ((bands + 1) * 2654435761
                  + (seed + 1) * 40503) % 1000
        active = hashed >= 550  # ~45% of bands tear
        max_off = max(1.0, look.glitch * w * 0.06)
        offs = np.where(active,
                        (hashed / 1000.0 - 0.5) * 2.0 * max_off,
                        0.0).round().astype(int)
        xs = np.arange(w)[None, :]
        src = np.clip(xs - offs[:, None], 0, w - 1)
        rows = np.arange(h)[:, None]
        torn = out[rows, src]
        extra = np.where(active, np.sign(offs), 0) * max(
            1, int(round(look.glitch * w * 0.012)))
        src_r = np.clip(xs - (offs + extra)[:, None], 0, w - 1)
        torn[..., 0] = out[rows, src_r][..., 0]
        out = torn
    if look.ripple:
        # Ripple wave: a sinusoidal warp — rows sway sideways and
        # columns bob gently, like the frame seen through water /
        # heat haze, the classic AMV dream/memory transition. The
        # seed advances the phase so sequences flow; same seed =
        # same wave, a flat frame is unchanged, edges clamp (never
        # wrap). Bilinear so low strengths stay smooth. Runs
        # before grain so grain textures over the warp.
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float64)
        amp_x = look.ripple * max(1.0, w * 0.012)
        amp_y = look.ripple * max(1.0, h * 0.006)
        phase = (seed % 360) * (2.0 * math.pi / 24.0)
        sx = xx + amp_x * np.sin(
            2.0 * math.pi * yy / max(8.0, h / 6.0) + phase)
        sy = yy + amp_y * np.cos(
            2.0 * math.pi * xx / max(8.0, w / 6.0) + phase)
        x0 = np.clip(np.floor(sx).astype(int), 0, w - 1)
        y0 = np.clip(np.floor(sy).astype(int), 0, h - 1)
        x1, y1 = np.minimum(x0 + 1, w - 1), np.minimum(y0 + 1, h - 1)
        fx = np.clip(sx - x0, 0.0, 1.0)[..., None]
        fy = np.clip(sy - y0, 0.0, 1.0)[..., None]
        out = ((out[y0, x0] * (1 - fx) + out[y0, x1] * fx) * (1 - fy)
               + (out[y1, x0] * (1 - fx) + out[y1, x1] * fx) * fy)
    if look.swirl:
        # Vortex swirl: the frame twists around its centre, the
        # rotation strongest in the middle and unwinding to nothing
        # at the corners — the classic AMV portal / transformation
        # warp. The seed advances the twist so sequences keep
        # spinning; same seed = same twist, a flat frame is
        # unchanged, edges clamp (never wrap). Bilinear so low
        # strengths stay smooth. Runs before grain.
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float64)
        cx, cy = (w - 1) / 2.0, (h - 1) / 2.0
        dx, dy = xx - cx, yy - cy
        r2 = (dx / max(cx, 1.0)) ** 2 + (dy / max(cy, 1.0)) ** 2
        angle = (look.swirl * 1.4
                 + (seed % 360) * (2.0 * math.pi / 96.0)) \
            * np.exp(-1.8 * r2)
        cos_a, sin_a = np.cos(angle), np.sin(angle)
        sx = cx + dx * cos_a - dy * sin_a
        sy = cy + dx * sin_a + dy * cos_a
        x0 = np.clip(np.floor(sx).astype(int), 0, w - 1)
        y0 = np.clip(np.floor(sy).astype(int), 0, h - 1)
        x1, y1 = np.minimum(x0 + 1, w - 1), np.minimum(y0 + 1, h - 1)
        fx = np.clip(sx - x0, 0.0, 1.0)[..., None]
        fy = np.clip(sy - y0, 0.0, 1.0)[..., None]
        out = ((out[y0, x0] * (1 - fx) + out[y0, x1] * fx) * (1 - fy)
               + (out[y1, x0] * (1 - fx) + out[y1, x1] * fx) * fy)
    if look.kaleidoscope:
        # Mirror-fold kaleidoscope: every pixel samples its mirror
        # twin across both centre axes, so the frame folds into a
        # four-way symmetric pattern — the classic AMV kaleidoscope
        # / symmetry accent. Strength blends the fold over the
        # graded frame (1.0 = fully symmetric); a flat frame is
        # unchanged and the fold holds still frame to frame.
        # Runs before grain.
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float64)
        cx, cy = (w - 1) / 2.0, (h - 1) / 2.0
        fx = np.clip(np.rint(cx - np.abs(xx - cx)).astype(int),
                     0, w - 1)
        fy = np.clip(np.rint(cy - np.abs(yy - cy)).astype(int),
                     0, h - 1)
        folded = out[fy, fx]
        k = look.kaleidoscope
        out = out * (1.0 - k) + folded * k
    if look.zoomblur:
        # Radial zoom blur: average taps sampled along the line
        # toward the centre, so edges streak outward like a fast
        # punch-in — the classic AMV impact zoom. The centre stays
        # sharp (taps converge there), a flat frame is unchanged,
        # and the streak holds still frame to frame. Bilinear taps,
        # edges clamp (never wrap). Runs before grain.
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float64)
        cx, cy = (w - 1) / 2.0, (h - 1) / 2.0
        acc = out.copy()
        taps = 8
        for i in range(1, taps + 1):
            scale = 1.0 - look.zoomblur * 0.035 * i
            sx = cx + (xx - cx) * scale
            sy = cy + (yy - cy) * scale
            x0 = np.clip(np.floor(sx).astype(int), 0, w - 1)
            y0 = np.clip(np.floor(sy).astype(int), 0, h - 1)
            x1, y1 = np.minimum(x0 + 1, w - 1), np.minimum(y0 + 1, h - 1)
            fx = np.clip(sx - x0, 0.0, 1.0)[..., None]
            fy = np.clip(sy - y0, 0.0, 1.0)[..., None]
            acc = acc + ((out[y0, x0] * (1 - fx) + out[y0, x1] * fx)
                         * (1 - fy)
                         + (out[y1, x0] * (1 - fx) + out[y1, x1] * fx)
                         * fy)
        out = acc / (taps + 1)
    if look.spinblur:
        # Rotational spin blur: average taps rotated around the
        # centre by growing angles, so detail smears along arcs
        # like a camera whipping around the character — the AMV
        # spin-transition accent. The centre stays sharp (rotation
        # moves nothing there), a flat frame is unchanged, and the
        # smear holds still frame to frame. Bilinear taps, edges
        # clamp (never wrap). Runs before grain.
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float64)
        cx, cy = (w - 1) / 2.0, (h - 1) / 2.0
        dx, dy = xx - cx, yy - cy
        acc = out.copy()
        taps = 8
        for i in range(1, taps + 1):
            ang = look.spinblur * 0.018 * i
            ca, sa = np.cos(ang), np.sin(ang)
            sx = cx + dx * ca - dy * sa
            sy = cy + dx * sa + dy * ca
            x0 = np.clip(np.floor(sx).astype(int), 0, w - 1)
            y0 = np.clip(np.floor(sy).astype(int), 0, h - 1)
            x1, y1 = np.minimum(x0 + 1, w - 1), np.minimum(y0 + 1, h - 1)
            fx = np.clip(sx - x0, 0.0, 1.0)[..., None]
            fy = np.clip(sy - y0, 0.0, 1.0)[..., None]
            acc = acc + ((out[y0, x0] * (1 - fx) + out[y0, x1] * fx)
                         * (1 - fy)
                         + (out[y1, x0] * (1 - fx) + out[y1, x1] * fx)
                         * fy)
        out = acc / (taps + 1)
    if look.motionblur:
        # Directional motion blur: average taps shifted along x by
        # growing offsets, so detail smears horizontally like a fast
        # pan or a character dashing across frame — the AMV speed
        # accent. A flat frame is unchanged, vertical detail in a
        # column only spreads sideways, and the smear holds still
        # frame to frame. Edges clamp (never wrap). Before grain.
        acc = out.copy()
        taps = 8
        max_shift = max(1.0, look.motionblur * w * 0.04)
        xs = np.arange(w, dtype=np.float64)
        for i in range(1, taps + 1):
            sx = xs - max_shift * i / taps
            x0 = np.clip(np.floor(sx).astype(int), 0, w - 1)
            x1 = np.minimum(x0 + 1, w - 1)
            fx = np.clip(sx - x0, 0.0, 1.0)[None, :, None]
            acc = acc + (out[:, x0] * (1 - fx) + out[:, x1] * fx)
        out = acc / (taps + 1)
    if look.echo:
        # Ghost echo: fading copies of the frame shifted up-left,
        # brightest-wins (max) so a bright character leaves distinct
        # afterimages trailing behind the move — the classic AMV
        # ghost-trail accent — instead of motion blur's smear. A
        # flat frame is unchanged (every copy is dimmer than the
        # original), dark detail never invents a ghost, edges clamp
        # (never wrap), and it holds still frame to frame.
        # Before grain.
        base = out
        step_x = max(1, round(look.echo * w * 0.02))
        step_y = max(1, round(look.echo * h * 0.012))
        ys = np.clip(np.arange(h) + step_y, 0, h - 1)
        xs = np.clip(np.arange(w) + step_x, 0, w - 1)
        ghost = base
        for i in range(1, 4):
            ghost = ghost[np.ix_(ys, xs)]
            decay = (0.55 * look.echo) ** i
            out = np.maximum(out, ghost * decay)
    if look.lightleak:
        # Film light leak: a warm orange-red wash bleeding in from
        # the top-right corner, screen-blended so it lifts shadows
        # there and barely touches the opposite corner or already
        # bright highlights — the accidental-exposure accent of
        # film AMVs. Deterministic (holds still frame to frame,
        # unlike a flickering real leak). Before grain.
        yy, xx = np.mgrid[0:h, 0:w]
        xn = xx / max(w - 1, 1)
        yn = yy / max(h - 1, 1)
        dist = np.sqrt((1.0 - xn) ** 2 + yn ** 2)
        falloff = np.clip(1.0 - dist / 1.15, 0.0, 1.0) ** 2
        leak = (falloff[..., None] * look.lightleak * 0.55
                * np.array([1.0, 0.45, 0.15]))
        out = 1.0 - (1.0 - out) * (1.0 - leak)
    if look.reflect:
        # Mirror-floor reflection: the bottom band (up to ~28% of
        # frame height at full strength) blends toward the frame
        # flipped about the horizon row, strongest at the horizon
        # and fading with depth like a glossy stage floor — the
        # character stands on their own
        # reflection. A flat frame is unchanged (its flip is
        # itself), the top of frame is untouched, edges clamp
        # (never wrap), and it holds still frame to frame.
        # Before grain; letterbox bars still apply last.
        band = int(round(look.reflect * 0.28 * h))
        if band > 0:
            horizon = h - band
            src = np.clip(2 * horizon - 1 - np.arange(horizon, h),
                          0, h - 1)
            depth = (np.arange(band) + 1) / band
            alpha = (0.65 - 0.5 * depth)[:, None, None]
            mirrored = out[src]
            out[horizon:] = (out[horizon:] * (1.0 - alpha)
                             + mirrored * alpha)
    if look.sparkle:
        # Shoujo sparkles: four-point star glints planted on the
        # brightest highlight in each grid cell — the romance-AMV
        # accent. A highlight must clear both an absolute floor
        # and stand out from the frame mean, so a flat frame (even
        # flat white) and a merely bright frame stay unchanged;
        # arms fade with distance, diagonals shorter and dimmer,
        # edges clamp by bounds-checking (never wrap), and the
        # pattern holds still frame to frame. Before grain;
        # letterbox bars still apply last.
        lum = out @ np.array([0.2126, 0.7152, 0.0722])
        floor = max(0.72, float(lum.mean()) + 0.22)
        cell = max(8, round(min(h, w) / 12))
        arm = max(2, round(look.sparkle * min(h, w) * 0.06))
        for cy in range(0, h, cell):
            for cx in range(0, w, cell):
                block = lum[cy:cy + cell, cx:cx + cell]
                peak = float(block.max())
                if peak <= floor:
                    continue
                py, px = np.unravel_index(int(block.argmax()),
                                          block.shape)
                py, px = cy + int(py), cx + int(px)
                strength = look.sparkle * 0.9 * min(
                    1.0, (peak - floor) / 0.2 + 0.4)
                for d in range(-arm, arm + 1):
                    fade = (1.0 - abs(d) / (arm + 1)) ** 2
                    for dy, dx, scale in ((0, d, 1.0), (d, 0, 1.0),
                                          (d, d, 0.45),
                                          (d, -d, 0.45)):
                        y, x = py + dy, px + dx
                        if 0 <= y < h and 0 <= x < w:
                            out[y, x] += strength * fade * scale
    if look.petals:
        # Falling sakura petals: soft pink ellipses scattered by a
        # seeded RNG — the romance-AMV overlay. Strength scales
        # both petal count and opacity; the seed re-scatters them
        # per frame in sequences (same seed = same fall), petal
        # size scales with the frame, edges clamp by slicing the
        # patch (never wrap), and colour varies petal to petal
        # from pale blush to deep pink. Before grain; letterbox
        # bars still apply last.
        rng = np.random.default_rng(seed ^ 0x5A17)
        count = max(1, round(look.petals * h * w / 900.0))
        base_r = max(2.0, min(h, w) * 0.022)
        for _ in range(count):
            cy = rng.uniform(0, h - 1)
            cx = rng.uniform(0, w - 1)
            r = base_r * rng.uniform(0.6, 1.6)
            ang = rng.uniform(0, math.pi)
            shade = rng.uniform(0.0, 1.0)
            colour = np.array([1.0, 0.78 - 0.28 * shade,
                               0.84 - 0.24 * shade])
            alpha = 0.6 * look.petals
            y0, y1 = max(0, int(cy - r - 1)), min(h, int(cy + r + 2))
            x0, x1 = max(0, int(cx - r - 1)), min(w, int(cx + r + 2))
            if y1 <= y0 or x1 <= x0:
                continue
            yy, xx = np.mgrid[y0:y1, x0:x1].astype(np.float64)
            dx, dy = xx - cx, yy - cy
            u = (dx * math.cos(ang) + dy * math.sin(ang)) / r
            v = (-dx * math.sin(ang) + dy * math.cos(ang)) / (r * 0.55)
            d2 = u * u + v * v
            mask = np.clip(1.0 - d2, 0.0, 1.0) ** 0.7
            a = (alpha * mask)[..., None]
            out[y0:y1, x0:x1] = out[y0:y1, x0:x1] * (1.0 - a) \
                + colour * a
    if look.snow:
        # Falling snow: soft white flakes scattered by a seeded
        # RNG — the winter-AMV overlay. Strength scales flake
        # count and opacity; the seed re-scatters them per frame
        # in sequences (same seed = same fall), flake size scales
        # with the frame and varies flake to flake (near flakes
        # bigger and brighter, far ones small and faint, tinted
        # a touch blue), edges clamp by slicing the patch (never
        # wrap). Before grain; letterbox bars still apply last.
        rng = np.random.default_rng(seed ^ 0x5907)
        count = max(1, round(look.snow * h * w / 700.0))
        base_r = max(1.2, min(h, w) * 0.014)
        for _ in range(count):
            cy = rng.uniform(0, h - 1)
            cx = rng.uniform(0, w - 1)
            depth = rng.uniform(0.0, 1.0)
            r = base_r * (0.5 + 1.3 * depth)
            colour = np.array([0.94 + 0.06 * depth,
                               0.96 + 0.04 * depth, 1.0])
            alpha = look.snow * (0.35 + 0.55 * depth)
            y0, y1 = max(0, int(cy - r - 1)), min(h, int(cy + r + 2))
            x0, x1 = max(0, int(cx - r - 1)), min(w, int(cx + r + 2))
            if y1 <= y0 or x1 <= x0:
                continue
            yy, xx = np.mgrid[y0:y1, x0:x1].astype(np.float64)
            d2 = ((xx - cx) ** 2 + (yy - cy) ** 2) / (r * r)
            mask = np.clip(1.0 - d2, 0.0, 1.0) ** 0.6
            a = (alpha * mask)[..., None]
            out[y0:y1, x0:x1] = out[y0:y1, x0:x1] * (1.0 - a) \
                + colour * a
    if look.rain:
        # Falling rain: thin pale-blue streaks slanted by a light
        # wind, scattered by a seeded RNG — the rainy-AMV overlay.
        # Strength scales streak count and opacity; the seed
        # re-scatters them per frame in sequences (same seed =
        # same fall), streak length scales with the frame and
        # varies drop to drop (near drops longer and brighter),
        # edges clamp by slicing the patch (never wrap). Before
        # grain; letterbox bars still apply last.
        rng = np.random.default_rng(seed ^ 0x9A17)
        count = max(1, round(look.rain * h * w / 500.0))
        colour = np.array([0.72, 0.83, 1.0])
        for _ in range(count):
            cy = rng.uniform(0, h - 1)
            cx = rng.uniform(0, w - 1)
            depth = rng.uniform(0.0, 1.0)
            length = max(4.0, h * (0.05 + 0.09 * depth))
            # Segment endpoints: wind slants the fall rightward.
            y_a, x_a = cy - length / 2.0, cx - length * 0.11
            y_b, x_b = cy + length / 2.0, cx + length * 0.11
            alpha = look.rain * (0.22 + 0.5 * depth)
            y0 = max(0, int(min(y_a, y_b) - 2))
            y1 = min(h, int(max(y_a, y_b) + 3))
            x0 = max(0, int(min(x_a, x_b) - 2))
            x1 = min(w, int(max(x_a, x_b) + 3))
            if y1 <= y0 or x1 <= x0:
                continue
            yy, xx = np.mgrid[y0:y1, x0:x1].astype(np.float64)
            vx, vy = x_b - x_a, y_b - y_a
            t = np.clip(((xx - x_a) * vx + (yy - y_a) * vy)
                        / (vx * vx + vy * vy), 0.0, 1.0)
            dist = np.hypot(xx - (x_a + t * vx),
                            yy - (y_a + t * vy))
            # Fade the tail (t=0) so streaks taper, not chop.
            mask = np.clip(1.0 - dist / 1.4, 0.0, 1.0) \
                * (0.35 + 0.65 * t)
            a = (alpha * mask)[..., None]
            out[y0:y1, x0:x1] = out[y0:y1, x0:x1] * (1.0 - a) \
                + colour * a
    if look.leaves:
        # Falling autumn leaves: warm ellipses (gold to russet)
        # scattered by a seeded RNG, each rotated and with a darker
        # centre vein — the autumn-AMV overlay. Strength scales
        # leaf count and opacity; the seed re-scatters them per
        # frame in sequences (same seed = same fall), leaf size
        # scales with the frame, edges clamp by slicing the patch
        # (never wrap). Before grain; letterbox bars apply last.
        rng = np.random.default_rng(seed ^ 0x1EAF)
        count = max(1, round(look.leaves * h * w / 1100.0))
        base_r = max(2.5, min(h, w) * 0.028)
        for _ in range(count):
            cy = rng.uniform(0, h - 1)
            cx = rng.uniform(0, w - 1)
            r = base_r * rng.uniform(0.6, 1.6)
            ang = rng.uniform(0, math.pi)
            shade = rng.uniform(0.0, 1.0)
            colour = np.array([0.95 - 0.25 * shade,
                               0.62 - 0.34 * shade,
                               0.18 - 0.08 * shade])
            alpha = 0.75 * look.leaves
            y0, y1 = max(0, int(cy - r - 1)), min(h, int(cy + r + 2))
            x0, x1 = max(0, int(cx - r - 1)), min(w, int(cx + r + 2))
            if y1 <= y0 or x1 <= x0:
                continue
            yy, xx = np.mgrid[y0:y1, x0:x1].astype(np.float64)
            dx, dy = xx - cx, yy - cy
            u = (dx * math.cos(ang) + dy * math.sin(ang)) / r
            v = (-dx * math.sin(ang) + dy * math.cos(ang)) / (r * 0.5)
            d2 = u * u + v * v
            mask = np.clip(1.0 - d2, 0.0, 1.0) ** 0.6
            # Centre vein: darken along the leaf's long axis.
            vein = np.clip(1.0 - abs(v) * r / 1.2, 0.0, 1.0) * mask
            patch = colour[None, None, :] * (1.0 - 0.35 * vein[..., None])
            a = (alpha * mask)[..., None]
            out[y0:y1, x0:x1] = out[y0:y1, x0:x1] * (1.0 - a) \
                + patch * a
    if look.fireflies:
        # Glowing fireflies: warm yellow-green cores with a soft
        # halo, scattered by a seeded RNG — the summer-night AMV
        # overlay. Each fly pulses at its own phase (brightness
        # varies per fly), strength scales count and opacity, the
        # seed re-scatters them per frame in sequences (same seed
        # = same swarm), size scales with the frame, edges clamp
        # by slicing the patch (never wrap). Before grain;
        # letterbox bars apply last.
        rng = np.random.default_rng(seed ^ 0xF17E)
        count = max(1, round(look.fireflies * h * w / 1600.0))
        base_r = max(2.0, min(h, w) * 0.02)
        for _ in range(count):
            cy = rng.uniform(0, h - 1)
            cx = rng.uniform(0, w - 1)
            r = base_r * rng.uniform(0.6, 1.5)
            pulse = rng.uniform(0.35, 1.0)
            colour = np.array([0.85, 1.0, 0.45])
            alpha = 0.85 * look.fireflies * pulse
            y0, y1 = max(0, int(cy - r - 1)), min(h, int(cy + r + 2))
            x0, x1 = max(0, int(cx - r - 1)), min(w, int(cx + r + 2))
            if y1 <= y0 or x1 <= x0:
                continue
            yy, xx = np.mgrid[y0:y1, x0:x1].astype(np.float64)
            d = np.hypot(xx - cx, yy - cy) / r
            # Bright core, wide faint halo.
            mask = np.clip(1.0 - d, 0.0, 1.0) ** 2 \
                + 0.35 * np.exp(-2.5 * d * d)
            a = np.clip(alpha * mask, 0.0, 1.0)[..., None]
            out[y0:y1, x0:x1] = out[y0:y1, x0:x1] * (1.0 - a) \
                + colour * a
    if look.bubbles:
        # Soap bubbles: a bright thin rim, faint cyan interior and
        # a small upper-left specular highlight, scattered by a
        # seeded RNG — the dreamy shoujo/underwater AMV overlay.
        # Strength scales count and opacity, size scales with the
        # frame, the seed re-scatters them per frame in sequences
        # (same seed = same bubbles), edges clamp by slicing the
        # patch (never wrap). Before grain; letterbox bars last.
        rng = np.random.default_rng(seed ^ 0xB0BB)
        count = max(1, round(look.bubbles * h * w / 6000.0))
        base_r = max(3.0, min(h, w) * 0.055)
        for _ in range(count):
            cy = rng.uniform(0, h - 1)
            cx = rng.uniform(0, w - 1)
            r = base_r * rng.uniform(0.45, 1.6)
            tint = rng.uniform(0.0, 0.12)
            colour = np.array([0.62 + tint, 0.88, 1.0])
            alpha = 0.8 * look.bubbles * rng.uniform(0.6, 1.0)
            y0, y1 = max(0, int(cy - r - 1)), min(h, int(cy + r + 2))
            x0, x1 = max(0, int(cx - r - 1)), min(w, int(cx + r + 2))
            if y1 <= y0 or x1 <= x0:
                continue
            yy, xx = np.mgrid[y0:y1, x0:x1].astype(np.float64)
            d = np.hypot(xx - cx, yy - cy) / r
            rim = np.exp(-((d - 0.96) / 0.07) ** 2)
            interior = np.where(d < 1.0, 0.10 + 0.18 * d ** 3, 0.0)
            hd = np.hypot(xx - (cx - 0.38 * r),
                          yy - (cy - 0.42 * r)) / (0.22 * r)
            highlight = np.exp(-hd * hd)
            mask = np.clip(rim + interior + 0.8 * highlight,
                           0.0, 1.0)
            a = np.clip(alpha * mask, 0.0, 1.0)[..., None]
            out[y0:y1, x0:x1] = out[y0:y1, x0:x1] * (1.0 - a) \
                + colour * a
    if look.confetti:
        # Party confetti: small rotated paper rectangles in a
        # bright palette, scattered by a seeded RNG — the
        # celebration/birthday AMV overlay. Strength scales count
        # and opacity, size scales with the frame, the seed
        # re-scatters them per frame in sequences (same seed =
        # same confetti), edges clamp by slicing the patch (never
        # wrap). Before grain; letterbox bars last.
        rng = np.random.default_rng(seed ^ 0xC04F)
        palette = np.array([[1.0, 0.35, 0.45], [1.0, 0.8, 0.25],
                            [0.35, 0.85, 1.0], [0.55, 1.0, 0.55],
                            [0.85, 0.55, 1.0], [1.0, 0.6, 0.3]])
        count = max(1, round(look.confetti * h * w / 2500.0))
        base = max(3.0, min(h, w) * 0.03)
        for _ in range(count):
            cy = rng.uniform(0, h - 1)
            cx = rng.uniform(0, w - 1)
            length = base * rng.uniform(0.7, 1.5)
            width = length * rng.uniform(0.35, 0.55)
            ang = rng.uniform(0.0, np.pi)
            colour = palette[rng.integers(len(palette))]
            alpha = 0.9 * look.confetti * rng.uniform(0.65, 1.0)
            r = length * 0.75 + 1
            y0, y1 = max(0, int(cy - r)), min(h, int(cy + r + 1))
            x0, x1 = max(0, int(cx - r)), min(w, int(cx + r + 1))
            if y1 <= y0 or x1 <= x0:
                continue
            yy, xx = np.mgrid[y0:y1, x0:x1].astype(np.float64)
            dx, dy = xx - cx, yy - cy
            u = dx * np.cos(ang) + dy * np.sin(ang)
            v = -dx * np.sin(ang) + dy * np.cos(ang)
            mask = ((np.abs(u) <= length / 2)
                    & (np.abs(v) <= width / 2)).astype(np.float64)
            a = np.clip(alpha * mask, 0.0, 1.0)[..., None]
            out[y0:y1, x0:x1] = out[y0:y1, x0:x1] * (1.0 - a) \
                + colour * a
    if look.hearts:
        # Floating hearts: soft pink/red heart shapes (implicit
        # curve (x^2+y^2-1)^3 <= x^2*y^3, y up) scattered by a
        # seeded RNG — the romance/shoujo AMV overlay. Strength
        # scales count and opacity, size scales with the frame,
        # the seed re-scatters them per frame in sequences (same
        # seed = same hearts), edges clamp by slicing the patch
        # (never wrap). Before grain; letterbox bars last.
        rng = np.random.default_rng(seed ^ 0x4EA7)
        palette = np.array([[1.0, 0.35, 0.55], [1.0, 0.55, 0.7],
                            [0.95, 0.25, 0.4], [1.0, 0.7, 0.8]])
        count = max(1, round(look.hearts * h * w / 9000.0))
        base = max(4.0, min(h, w) * 0.05)
        for _ in range(count):
            cy = rng.uniform(0, h - 1)
            cx = rng.uniform(0, w - 1)
            size = base * rng.uniform(0.6, 1.4)
            colour = palette[rng.integers(len(palette))]
            alpha = 0.85 * look.hearts * rng.uniform(0.6, 1.0)
            r = size * 0.85 + 1
            y0, y1 = max(0, int(cy - r)), min(h, int(cy + r + 1))
            x0, x1 = max(0, int(cx - r)), min(w, int(cx + r + 1))
            if y1 <= y0 or x1 <= x0:
                continue
            yy, xx = np.mgrid[y0:y1, x0:x1].astype(np.float64)
            u = (xx - cx) / size * 1.6
            v = (cy - yy) / size * 1.6 + 0.25
            mask = ((u * u + v * v - 1.0) ** 3
                    <= u * u * v ** 3).astype(np.float64)
            a = np.clip(alpha * mask, 0.0, 1.0)[..., None]
            out[y0:y1, x0:x1] = out[y0:y1, x0:x1] * (1.0 - a) \
                + colour * a
    if look.stars:
        # Gold stars: five-point star polygons (alternating outer/
        # inner vertices, point-in-polygon per patch) scattered by
        # a seeded RNG — the idol/stage AMV overlay, distinct from
        # the four-point shoujo sparkle. Strength scales count and
        # opacity, size scales with the frame, the seed re-scatters
        # them per frame in sequences (same seed = same stars),
        # edges clamp by slicing the patch (never wrap). Before
        # grain; letterbox bars last.
        rng = np.random.default_rng(seed ^ 0x57A2)
        palette = np.array([[1.0, 0.84, 0.25], [1.0, 0.72, 0.2],
                            [1.0, 0.92, 0.55], [0.98, 0.65, 0.15]])
        count = max(1, round(look.stars * h * w / 9000.0))
        base = max(4.0, min(h, w) * 0.05)
        for _ in range(count):
            cy = rng.uniform(0, h - 1)
            cx = rng.uniform(0, w - 1)
            size = base * rng.uniform(0.6, 1.4)
            rot = rng.uniform(-0.3, 0.3)
            colour = palette[rng.integers(len(palette))]
            alpha = 0.9 * look.stars * rng.uniform(0.6, 1.0)
            r = size + 1
            y0, y1 = max(0, int(cy - r)), min(h, int(cy + r + 1))
            x0, x1 = max(0, int(cx - r)), min(w, int(cx + r + 1))
            if y1 <= y0 or x1 <= x0:
                continue
            verts = []
            for k in range(10):
                ang = -np.pi / 2 + rot + k * np.pi / 5
                rad = size if k % 2 == 0 else size * 0.45
                verts.append((cx + rad * np.cos(ang),
                              cy + rad * np.sin(ang)))
            yy, xx = np.mgrid[y0:y1, x0:x1].astype(np.float64)
            mask = np.zeros(xx.shape, dtype=bool)
            for k in range(10):
                xa, ya = verts[k]
                xb, yb = verts[(k + 1) % 10]
                crosses = ((ya > yy) != (yb > yy)) & \
                    (xx < (xb - xa) * (yy - ya) / (yb - ya) + xa)
                mask ^= crosses
            a = np.clip(alpha * mask, 0.0, 1.0)[..., None]
            out[y0:y1, x0:x1] = out[y0:y1, x0:x1] * (1.0 - a) \
                + colour * a
    if look.butterflies:
        # Butterflies: paired ellipse wings either side of a dark
        # body, scattered by a seeded RNG — the garden/spring AMV
        # overlay. Strength scales count and opacity, size scales
        # with the frame, the seed re-scatters them per frame in
        # sequences (same seed = same butterflies), edges clamp by
        # slicing the patch (never wrap). Before grain; letterbox
        # bars last.
        rng = np.random.default_rng(seed ^ 0xB077)
        palette = np.array([[0.35, 0.6, 1.0], [0.65, 0.4, 0.95],
                            [1.0, 0.5, 0.75], [1.0, 0.65, 0.25],
                            [0.4, 0.9, 0.85]])
        count = max(1, round(look.butterflies * h * w / 14000.0))
        base = max(5.0, min(h, w) * 0.055)
        for _ in range(count):
            cy = rng.uniform(0, h - 1)
            cx = rng.uniform(0, w - 1)
            size = base * rng.uniform(0.6, 1.4)
            tilt = rng.uniform(-0.5, 0.5)
            colour = palette[rng.integers(len(palette))]
            alpha = 0.9 * look.butterflies * rng.uniform(0.6, 1.0)
            r = size * 1.3 + 1
            y0, y1 = max(0, int(cy - r)), min(h, int(cy + r + 1))
            x0, x1 = max(0, int(cx - r)), min(w, int(cx + r + 1))
            if y1 <= y0 or x1 <= x0:
                continue
            yy, xx = np.mgrid[y0:y1, x0:x1].astype(np.float64)
            dx, dy = xx - cx, yy - cy
            u = (dx * np.cos(tilt) + dy * np.sin(tilt)) / size
            v = (-dx * np.sin(tilt) + dy * np.cos(tilt)) / size
            # Upper + lower wing ellipses mirrored about the body.
            wing = (((np.abs(u) - 0.55) / 0.55) ** 2
                    + ((v + 0.35) / 0.45) ** 2 <= 1.0) | \
                   (((np.abs(u) - 0.45) / 0.45) ** 2
                    + ((v - 0.4) / 0.38) ** 2 <= 1.0)
            body = (np.abs(u) <= 0.09) & (np.abs(v) <= 0.75)
            patch = out[y0:y1, x0:x1]
            a = np.clip(alpha * wing, 0.0, 1.0)[..., None]
            patch = patch * (1.0 - a) + colour * a
            a = np.clip(alpha * body, 0.0, 1.0)[..., None]
            out[y0:y1, x0:x1] = patch * (1.0 - a) \
                + np.array([0.12, 0.1, 0.14]) * a
    if look.feathers:
        # Feathers: a tapered vane (ellipse narrowing to the tip)
        # either side of a pale central shaft, tilted as if drifting,
        # scattered by a seeded RNG — the soft angel/spring AMV
        # overlay. Strength scales count and opacity, size scales
        # with the frame, the seed re-scatters them per frame in
        # sequences (same seed = same feathers), edges clamp by
        # slicing the patch (never wrap). Before grain; letterbox
        # bars last.
        rng = np.random.default_rng(seed ^ 0xFEA7)
        palette = np.array([[0.98, 0.97, 0.95], [0.95, 0.9, 0.98],
                            [0.9, 0.95, 1.0], [1.0, 0.93, 0.88]])
        count = max(1, round(look.feathers * h * w / 16000.0))
        base = max(6.0, min(h, w) * 0.07)
        for _ in range(count):
            cy = rng.uniform(0, h - 1)
            cx = rng.uniform(0, w - 1)
            size = base * rng.uniform(0.6, 1.4)
            tilt = rng.uniform(-1.1, 1.1)
            colour = palette[rng.integers(len(palette))]
            alpha = 0.85 * look.feathers * rng.uniform(0.6, 1.0)
            r = size * 1.2 + 1
            y0, y1 = max(0, int(cy - r)), min(h, int(cy + r + 1))
            x0, x1 = max(0, int(cx - r)), min(w, int(cx + r + 1))
            if y1 <= y0 or x1 <= x0:
                continue
            yy, xx = np.mgrid[y0:y1, x0:x1].astype(np.float64)
            dx, dy = xx - cx, yy - cy
            u = (dx * np.cos(tilt) + dy * np.sin(tilt)) / size
            v = (-dx * np.sin(tilt) + dy * np.cos(tilt)) / size
            # Vane: width tapers toward both ends of the shaft,
            # widest just above the middle, like a real feather.
            half = 0.34 * np.sqrt(np.clip(1.0 - ((v - 0.1) / 1.05) ** 2,
                                          0.0, None))
            vane = (np.abs(u) <= half) & (np.abs(v) <= 1.0)
            shaft = (np.abs(u) <= 0.035) & (v >= -1.15) & (v <= 1.0)
            patch = out[y0:y1, x0:x1]
            a = np.clip(alpha * vane, 0.0, 1.0)[..., None]
            patch = patch * (1.0 - a) + colour * a
            a = np.clip(alpha * shaft, 0.0, 1.0)[..., None]
            out[y0:y1, x0:x1] = patch * (1.0 - a) \
                + np.array([0.85, 0.8, 0.72]) * a
    if look.embers:
        # Embers: small warm sparks (bright yellow-orange core,
        # soft red halo) scattered by a seeded RNG, denser and
        # brighter toward the bottom as if rising from a fire
        # below frame — the battle/campfire AMV overlay. Strength
        # scales count and opacity, size scales with the frame,
        # the seed re-scatters them per frame in sequences (same
        # seed = same embers), edges clamp by slicing the patch
        # (never wrap). Before grain; letterbox bars last.
        rng = np.random.default_rng(seed ^ 0xE9BE)
        count = max(1, round(look.embers * h * w / 9000.0))
        base = max(2.0, min(h, w) * 0.012)
        for _ in range(count):
            # Bias toward the lower frame (rising sparks thin out
            # as they climb): y from a squared uniform.
            cy = (h - 1) * (1.0 - rng.uniform() ** 2)
            cx = rng.uniform(0, w - 1)
            size = base * rng.uniform(0.6, 1.8)
            heat = rng.uniform(0.5, 1.0)
            alpha = 0.95 * look.embers * heat
            r = size * 3.0 + 1
            y0, y1 = max(0, int(cy - r)), min(h, int(cy + r + 1))
            x0, x1 = max(0, int(cx - r)), min(w, int(cx + r + 1))
            if y1 <= y0 or x1 <= x0:
                continue
            yy, xx = np.mgrid[y0:y1, x0:x1].astype(np.float64)
            d2 = ((xx - cx) ** 2 + (yy - cy) ** 2) / (size * size)
            halo = np.exp(-d2 / 4.0)
            core = np.exp(-d2)
            patch = out[y0:y1, x0:x1]
            a = np.clip(alpha * 0.55 * halo, 0.0, 1.0)[..., None]
            patch = patch * (1.0 - a) \
                + np.array([0.85, 0.25, 0.05]) * a
            a = np.clip(alpha * core, 0.0, 1.0)[..., None]
            out[y0:y1, x0:x1] = patch * (1.0 - a) \
                + np.array([1.0, 0.75 * heat + 0.2, 0.25]) * a
    if look.dust:
        # Dust motes: tiny soft pale specks drifting in a shaft of
        # light — the quiet-room / window-light AMV overlay. Each
        # mote is a faint warm-white gaussian (no hard core, unlike
        # embers/fireflies), sizes and brightness varied by a seeded
        # RNG; strength scales count and opacity, size scales with
        # the frame, the seed re-scatters them per frame in
        # sequences (same seed = same motes), edges clamp by
        # slicing the patch (never wrap). Before grain; letterbox
        # bars last.
        rng = np.random.default_rng(seed ^ 0xD057)
        count = max(1, round(look.dust * h * w / 6000.0))
        base = max(1.5, min(h, w) * 0.008)
        for _ in range(count):
            cy = rng.uniform(0, h - 1)
            cx = rng.uniform(0, w - 1)
            size = base * rng.uniform(0.5, 2.2)
            alpha = 0.55 * look.dust * rng.uniform(0.35, 1.0)
            r = size * 3.0 + 1
            y0, y1 = max(0, int(cy - r)), min(h, int(cy + r + 1))
            x0, x1 = max(0, int(cx - r)), min(w, int(cx + r + 1))
            if y1 <= y0 or x1 <= x0:
                continue
            yy, xx = np.mgrid[y0:y1, x0:x1].astype(np.float64)
            d2 = ((xx - cx) ** 2 + (yy - cy) ** 2) / (size * size)
            a = np.clip(alpha * np.exp(-d2 / 2.0), 0.0, 1.0)[..., None]
            patch = out[y0:y1, x0:x1]
            out[y0:y1, x0:x1] = patch * (1.0 - a) \
                + np.array([0.95, 0.9, 0.8]) * a
    if look.pollen:
        # Spring pollen: soft yellow-green specks drifting through
        # sunlit air — the spring-meadow / golden-hour AMV overlay.
        # Slightly larger and more saturated than dust motes, each
        # grain a faint gaussian with a brighter core, sizes and
        # brightness varied by a seeded RNG; strength scales count
        # and opacity, size scales with the frame, the seed
        # re-scatters them per frame in sequences (same seed = same
        # pollen), edges clamp by slicing the patch (never wrap).
        # Before grain; letterbox bars last.
        rng = np.random.default_rng(seed ^ 0x9011E)
        count = max(1, round(look.pollen * h * w / 9000.0))
        base = max(1.8, min(h, w) * 0.01)
        for _ in range(count):
            cy = rng.uniform(0, h - 1)
            cx = rng.uniform(0, w - 1)
            size = base * rng.uniform(0.5, 2.0)
            alpha = 0.6 * look.pollen * rng.uniform(0.35, 1.0)
            r = size * 3.0 + 1
            y0, y1 = max(0, int(cy - r)), min(h, int(cy + r + 1))
            x0, x1 = max(0, int(cx - r)), min(w, int(cx + r + 1))
            if y1 <= y0 or x1 <= x0:
                continue
            yy, xx = np.mgrid[y0:y1, x0:x1].astype(np.float64)
            d2 = ((xx - cx) ** 2 + (yy - cy) ** 2) / (size * size)
            a = np.clip(alpha * np.exp(-d2 / 2.0), 0.0, 1.0)[..., None]
            patch = out[y0:y1, x0:x1]
            out[y0:y1, x0:x1] = patch * (1.0 - a) \
                + np.array([0.88, 0.92, 0.45]) * a
    if look.mist:
        # Morning mist: soft pale fog bands pooling low in frame —
        # the dawn / lakeside AMV overlay. Density grows toward the
        # bottom and undulates in seeded horizontal bands, so the
        # character's feet sink into fog while the face stays clear;
        # strength scales opacity, the seed shifts the bands per
        # frame in sequences (same seed = same mist). Before grain;
        # letterbox bars last.
        rng = np.random.default_rng(seed ^ 0x9157)
        phase = rng.uniform(0.0, 6.283185307179586)
        freq = rng.uniform(2.0, 4.0)
        yy = np.linspace(0.0, 1.0, h, dtype=np.float64)[:, None]
        xx = np.linspace(0.0, 1.0, w, dtype=np.float64)[None, :]
        bands = 0.65 + 0.35 * np.sin(
            phase + freq * 6.283185307179586 * yy + 1.5 * xx)
        density = (0.08 + 0.92 * yy ** 2.2) * bands
        a = np.clip(0.75 * look.mist * density, 0.0, 1.0)[..., None]
        out = out * (1.0 - a) + np.array([0.84, 0.89, 0.94]) * a
    if look.aurora:
        # Aurora curtains: wavy green-to-violet ribbons across the
        # upper frame — the night-sky AMV overlay. A seeded sine
        # curtain edge undulates across x, brightness falls off
        # below the edge and toward the bottom so the character
        # stays clear; colour grades green at the lower edge to
        # violet higher up. Screen-blended (dark sky gains most),
        # strength scales opacity, the seed shifts the curtain per
        # frame in sequences (same seed = same aurora). Before
        # grain; letterbox bars last.
        rng = np.random.default_rng(seed ^ 0xA020)
        phase = rng.uniform(0.0, 6.283185307179586)
        phase2 = rng.uniform(0.0, 6.283185307179586)
        yy = np.linspace(0.0, 1.0, h, dtype=np.float64)[:, None]
        xx = np.linspace(0.0, 1.0, w, dtype=np.float64)[None, :]
        edge = 0.32 + 0.10 * np.sin(phase + 5.0 * xx) \
            + 0.05 * np.sin(phase2 + 11.0 * xx)
        below = np.clip((yy - edge) / 0.30, 0.0, 1.0)
        curtain = np.exp(-2.2 * below) * (1.0 - yy) ** 1.5
        rays = 0.75 + 0.25 * np.sin(phase + 60.0 * xx + 4.0 * yy)
        a = np.clip(0.85 * look.aurora * curtain * rays,
                    0.0, 1.0)[..., None]
        tint = (np.array([0.15, 0.95, 0.45]) * (1.0 - yy[..., None])
                + np.array([0.45, 0.25, 0.95]) * yy[..., None])
        out = 1.0 - (1.0 - out) * (1.0 - a * tint)
    if look.lanterns:
        # Sky lanterns: warm paper lanterns drifting up into a
        # night sky — the festival AMV overlay. Each lantern is a
        # soft vertical ellipse with a brighter flame core low in
        # the body and a wide faint halo, smaller/higher ones
        # dimmer (distance), scattered by a seeded RNG; strength
        # scales count and opacity, the seed re-scatters them per
        # frame in sequences (same seed = same lanterns).
        # Screen-blended so dark skies gain most. Before grain;
        # letterbox bars last.
        rng = np.random.default_rng(seed ^ 0x1A77)
        count = max(1, int(round(26 * look.lanterns)))
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float64)
        for _ in range(count):
            cx = rng.uniform(0.02, 0.98) * w
            cy = rng.uniform(0.05, 0.85) * h
            depth = cy / max(h, 1)  # lower in frame = nearer
            rx = (0.012 + 0.030 * depth) * max(w, h)
            ry = rx * 1.35
            d = ((xx - cx) / rx) ** 2 + ((yy - cy) / ry) ** 2
            body = np.exp(-1.6 * d)
            flame = np.exp(-6.0 * (((xx - cx) / rx) ** 2
                                    + ((yy - cy - 0.35 * ry)
                                       / ry) ** 2))
            halo = np.exp(-0.35 * d) * 0.25
            a = np.clip(look.lanterns * (0.35 + 0.65 * depth)
                        * (0.75 * body + 0.9 * flame + halo),
                        0.0, 1.0)[..., None]
            tint = np.array([1.0, 0.62, 0.25])
            out = 1.0 - (1.0 - out) * (1.0 - a * tint)
    if look.comets:
        # Comet shower: shooting stars streaking down-right across
        # the upper frame — a bright head with a long fading tail
        # behind it (up-left), cool white-blue, scattered by a
        # seeded RNG; strength scales count and opacity, the seed
        # re-scatters them per frame in sequences (same seed, same
        # comets). Screen-blended so dark skies gain most. Before
        # grain; letterbox bars last.
        rng = np.random.default_rng(seed ^ 0xC04E7)
        count = max(1, int(round(14 * look.comets)))
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float64)
        diag = max(float(np.hypot(w, h)), 1.0)
        for _ in range(count):
            cx = rng.uniform(0.15, 0.95) * w
            cy = rng.uniform(0.05, 0.55) * h
            ang = rng.uniform(0.45, 0.75)  # down-right, radians
            length = rng.uniform(0.18, 0.38) * diag
            width = rng.uniform(0.004, 0.009) * diag
            bright = rng.uniform(0.55, 1.0)
            # s: distance behind the head along the tail; perp:
            # signed distance from the streak line.
            s = -((xx - cx) * np.cos(ang) + (yy - cy) * np.sin(ang))
            perp = -(xx - cx) * np.sin(ang) + (yy - cy) * np.cos(ang)
            along = np.clip(1.0 - s / length, 0.0, 1.0)
            tail = np.where((s >= 0) & (s <= length),
                            along ** 1.6
                            * np.exp(-(perp / width) ** 2), 0.0)
            head = np.exp(-(((xx - cx) / (2.2 * width)) ** 2
                            + ((yy - cy) / (2.2 * width)) ** 2))
            a = np.clip(look.comets * bright
                        * (0.85 * tail + 0.9 * head),
                        0.0, 1.0)[..., None]
            tint = np.array([0.75, 0.87, 1.0])
            out = 1.0 - (1.0 - out) * (1.0 - a * tint)
    if look.fireworks:
        # Fireworks: radial spark bursts in the upper frame — each
        # burst is a bright core with sharp spokes fading outward
        # and a soft halo, tinted from a small palette, scattered
        # by a seeded RNG; strength scales burst count and
        # opacity, the seed re-scatters them per frame in
        # sequences (same seed, same fireworks). Screen-blended so
        # dark skies gain most. Before grain; letterbox bars last.
        rng = np.random.default_rng(seed ^ 0xF12E)
        count = max(1, int(round(6 * look.fireworks)))
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float64)
        diag = max(float(np.hypot(w, h)), 1.0)
        palette = [(1.0, 0.45, 0.35), (1.0, 0.8, 0.3),
                   (0.45, 0.85, 1.0), (0.75, 0.55, 1.0),
                   (0.5, 1.0, 0.65)]
        for _ in range(count):
            cx = rng.uniform(0.12, 0.88) * w
            cy = rng.uniform(0.12, 0.55) * h
            radius = rng.uniform(0.10, 0.20) * diag
            spokes = int(rng.integers(9, 15))
            phase = rng.uniform(0.0, np.pi)
            bright = rng.uniform(0.6, 1.0)
            tint = np.array(palette[int(rng.integers(
                0, len(palette)))])
            dx, dy = xx - cx, yy - cy
            r = np.hypot(dx, dy)
            theta = np.arctan2(dy, dx)
            spoke = np.abs(np.cos((theta + phase) * spokes
                                  / 2.0)) ** 10
            fade = np.clip(1.0 - r / radius, 0.0, 1.0)
            shell = np.exp(-((r - 0.72 * radius)
                             / (0.16 * radius)) ** 2)
            core = np.exp(-(r / (0.10 * radius)) ** 2)
            halo = np.exp(-(r / (0.55 * radius)) ** 2) * 0.18
            a = np.clip(look.fireworks * bright
                        * (0.85 * spoke * fade ** 0.7
                           + 0.55 * shell * spoke
                           + 0.7 * core + halo),
                        0.0, 1.0)[..., None]
            out = 1.0 - (1.0 - out) * (1.0 - a * tint)
    if look.balloons:
        # Balloons: glossy party balloons drifting in the upper
        # frame — each an ellipse body with a soft edge, a bright
        # specular highlight upper-left, a small knot below and a
        # thin wavy string trailing down, tinted from a party
        # palette and scattered by a seeded RNG; strength scales
        # count and opacity, the seed re-scatters them per frame
        # in sequences (same seed, same balloons). Alpha-blended
        # (they are solid objects, not light). Before grain;
        # letterbox bars last.
        rng = np.random.default_rng(seed ^ 0xBA11)
        count = max(1, int(round(7 * look.balloons)))
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float64)
        diag = max(float(np.hypot(w, h)), 1.0)
        palette = [(0.95, 0.30, 0.35), (0.30, 0.60, 0.95),
                   (0.98, 0.75, 0.25), (0.45, 0.85, 0.50),
                   (0.80, 0.45, 0.95), (0.98, 0.55, 0.75)]
        for _ in range(count):
            cx = rng.uniform(0.08, 0.92) * w
            cy = rng.uniform(0.10, 0.45) * h
            rx = rng.uniform(0.035, 0.065) * diag
            ry = rx * rng.uniform(1.15, 1.3)
            tint = np.array(palette[int(rng.integers(
                0, len(palette)))])
            dx, dy = xx - cx, yy - cy
            d = np.sqrt((dx / rx) ** 2 + (dy / ry) ** 2)
            body = np.clip((1.0 - d) / 0.06 + 0.5, 0.0, 1.0)
            shade = np.clip(0.82 + 0.30 * (-dx / rx - dy / ry)
                            / 2.0, 0.55, 1.1)
            hi = np.exp(-(((dx + 0.38 * rx) / (0.30 * rx)) ** 2
                          + ((dy + 0.42 * ry)
                             / (0.34 * ry)) ** 2))
            knot = np.exp(-((dx / (0.16 * rx)) ** 2
                            + ((dy - 1.04 * ry)
                               / (0.12 * ry)) ** 2))
            string_x = cx + np.sin((yy - cy) / max(ry, 1.0)
                                   * 2.2) * 0.22 * rx
            string = (np.exp(-((xx - string_x)
                               / max(0.035 * rx, 0.7)) ** 2)
                      * (yy > cy + ry)
                      * np.clip(1.0 - (yy - cy - ry)
                                / (2.6 * ry), 0.0, 1.0))
            a = np.clip(look.balloons * 0.92 * body, 0.0, 1.0)
            colour = np.clip(tint * shade[..., None]
                             + 0.55 * hi[..., None], 0.0, 1.0)
            out = out * (1.0 - a[..., None]) + colour * a[..., None]
            ka = np.clip(look.balloons * 0.9 * knot, 0.0, 1.0)
            out = (out * (1.0 - ka[..., None])
                   + (tint * 0.8) * ka[..., None])
            sa = np.clip(look.balloons * 0.55 * string, 0.0, 1.0)
            out = out * (1.0 - sa[..., None]) + 0.92 * sa[..., None]
    if look.kites:
        # Kites: diamond festival kites in the upper frame — each
        # a two-tone diamond sail with cross spars and a wavy tail
        # strung with little bows, tinted from a festival palette
        # and scattered by a seeded RNG; strength scales count and
        # opacity, the seed re-scatters them per frame in sequences
        # (same seed, same kites). Alpha-blended (solid objects,
        # not light). Before grain; letterbox bars last.
        rng = np.random.default_rng(seed ^ 0x417E)
        count = max(1, int(round(6 * look.kites)))
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float64)
        diag = max(float(np.hypot(w, h)), 1.0)
        palette = [(0.95, 0.35, 0.30), (0.25, 0.65, 0.95),
                   (0.98, 0.80, 0.25), (0.40, 0.85, 0.55),
                   (0.85, 0.45, 0.95), (0.98, 0.60, 0.30)]
        for _ in range(count):
            cx = rng.uniform(0.10, 0.90) * w
            cy = rng.uniform(0.12, 0.42) * h
            rx = rng.uniform(0.035, 0.060) * diag
            ry = rx * rng.uniform(1.25, 1.5)
            tint = np.array(palette[int(rng.integers(
                0, len(palette)))])
            dx, dy = xx - cx, yy - cy
            d = np.abs(dx) / rx + np.abs(dy) / ry
            sail = np.clip((1.0 - d) / 0.05 + 0.5, 0.0, 1.0)
            # Two-tone: right half deeper, lower half lighter.
            shade = np.where(dx >= 0, 0.78, 1.0) * np.where(
                dy >= 0, 1.08, 0.95)
            spar = np.maximum(
                np.exp(-(dx / max(0.03 * rx, 0.7)) ** 2),
                np.exp(-(dy / max(0.03 * ry, 0.7)) ** 2)) * sail
            tail_x = cx + np.sin((yy - cy) / max(ry, 1.0)
                                 * 2.6) * 0.45 * rx
            tail = (np.exp(-((xx - tail_x)
                             / max(0.03 * rx, 0.7)) ** 2)
                    * (yy > cy + ry)
                    * np.clip(1.0 - (yy - cy - ry)
                              / (3.2 * ry), 0.0, 1.0))
            bows = np.zeros_like(tail)
            for k in range(1, 5):
                by = cy + ry + k * 0.62 * ry
                bx = cx + np.sin((by - cy) / max(ry, 1.0)
                                 * 2.6) * 0.45 * rx
                bd = (np.abs(xx - bx) / (0.30 * rx)
                      + np.abs(yy - by) / (0.16 * ry))
                bows = np.maximum(
                    bows, np.clip((1.0 - bd) / 0.08 + 0.5,
                                  0.0, 1.0))
            a = np.clip(look.kites * 0.92 * sail, 0.0, 1.0)
            colour = np.clip(tint * shade[..., None]
                             * (1.0 - 0.35 * spar[..., None]),
                             0.0, 1.0)
            out = out * (1.0 - a[..., None]) + colour * a[..., None]
            ta = np.clip(look.kites * 0.55 * tail, 0.0, 1.0)
            out = out * (1.0 - ta[..., None]) + 0.92 * ta[..., None]
            ba = np.clip(look.kites * 0.9 * bows, 0.0, 1.0)
            bow_colour = np.clip(1.15 - tint, 0.0, 1.0)
            out = (out * (1.0 - ba[..., None])
                   + bow_colour * ba[..., None])
    if look.pinwheels:
        # Pinwheels: garden pinwheels in the upper frame — each
        # six folded triangular blades alternating two festival
        # tints around a bright hub, on a thin stick, turned to a
        # seeded angle and scattered by a seeded RNG; strength
        # scales count and opacity, the seed re-scatters and
        # re-turns them per frame in sequences (same seed, same
        # pinwheels). Alpha-blended (solid objects, not light).
        # Before grain; letterbox bars last.
        rng = np.random.default_rng(seed ^ 0x91A7)
        count = max(1, int(round(7 * look.pinwheels)))
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float64)
        diag = max(float(np.hypot(w, h)), 1.0)
        palette = [(0.95, 0.35, 0.30), (0.25, 0.65, 0.95),
                   (0.98, 0.80, 0.25), (0.40, 0.85, 0.55),
                   (0.85, 0.45, 0.95), (0.98, 0.60, 0.30)]
        for _ in range(count):
            cx = rng.uniform(0.08, 0.92) * w
            cy = rng.uniform(0.14, 0.40) * h
            r = rng.uniform(0.035, 0.060) * diag
            turn = rng.uniform(0.0, 2.0 * np.pi)
            tint = np.array(palette[int(rng.integers(
                0, len(palette)))])
            tint2 = np.clip(1.15 - tint, 0.0, 1.0)
            dx, dy = xx - cx, yy - cy
            dist = np.hypot(dx, dy)
            ang = np.arctan2(dy, dx) - turn
            # Six blades: angular sectors, radius tapering to a
            # point at each sector edge so blades read folded.
            sector = np.mod(ang, np.pi / 3.0) / (np.pi / 3.0)
            reach = r * (0.35 + 0.65 * np.sin(sector * np.pi))
            blade = np.clip((reach - dist) / max(0.05 * r, 0.7)
                            + 0.5, 0.0, 1.0)
            blade = blade * np.clip(dist / max(0.12 * r, 0.7),
                                    0.0, 1.0)
            even = (np.floor(np.mod(ang, 2.0 * np.pi)
                             / (np.pi / 3.0)) % 2.0) == 0
            fold = 0.75 + 0.35 * sector
            colour = np.where(even[..., None],
                              tint * fold[..., None],
                              tint2 * fold[..., None])
            a = np.clip(look.pinwheels * 0.92 * blade, 0.0, 1.0)
            out = (out * (1.0 - a[..., None])
                   + np.clip(colour, 0.0, 1.0) * a[..., None])
            hub = np.clip((0.16 * r - dist)
                          / max(0.05 * r, 0.7) + 0.5, 0.0, 1.0)
            ha = np.clip(look.pinwheels * 0.95 * hub, 0.0, 1.0)
            out = out * (1.0 - ha[..., None]) + 0.95 * ha[..., None]
            stick = (np.exp(-(dx / max(0.035 * r, 0.7)) ** 2)
                     * (yy > cy)
                     * np.clip(1.0 - (yy - cy) / (2.4 * r),
                               0.0, 1.0))
            sa = np.clip(look.pinwheels * 0.55 * stick, 0.0, 1.0)
            out = out * (1.0 - sa[..., None]) + 0.85 * sa[..., None]
    if look.paperplanes:
        # Paper planes: folded paper darts gliding across the
        # upper frame — two shaded wings either side of a darker
        # centre keel, nose pointing along a seeded heading, a
        # dashed wavy flight trail behind each tail, scattered by
        # a seeded RNG; strength scales count and opacity, the
        # seed re-scatters and re-heads them per frame in
        # sequences (same seed, same planes). Alpha-blended
        # (solid objects, not light). Before grain; bars last.
        rng = np.random.default_rng(seed ^ 0x9A9E)
        count = max(1, int(round(6 * look.paperplanes)))
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float64)
        diag = max(float(np.hypot(w, h)), 1.0)
        for _ in range(count):
            cx = rng.uniform(0.12, 0.88) * w
            cy = rng.uniform(0.12, 0.42) * h
            r = rng.uniform(0.035, 0.060) * diag
            head = rng.uniform(-0.5, 0.5) + (
                0.0 if rng.random() < 0.5 else np.pi)
            dx, dy = xx - cx, yy - cy
            u = dx * np.cos(head) + dy * np.sin(head)
            v = -dx * np.sin(head) + dy * np.cos(head)
            # Dart: nose at u=+r, wings widest at the tail u=-r,
            # half-width tapering linearly to the nose point.
            half = 0.55 * np.clip(r - u, 0.0, None)
            body = (np.clip((half - np.abs(v))
                            / max(0.06 * r, 0.7) + 0.5, 0.0, 1.0)
                    * np.clip((u + r) / max(0.06 * r, 0.7) + 0.5,
                              0.0, 1.0))
            # Wing shading: lit wing, shaded wing, dark keel line.
            shade = np.where(v >= 0, 0.96, 0.78)
            keel = np.exp(-(v / max(0.07 * r, 0.7)) ** 2)
            shade = shade * (1.0 - 0.35 * keel)
            a = np.clip(look.paperplanes * 0.94 * body, 0.0, 1.0)
            out = (out * (1.0 - a[..., None])
                   + shade[..., None] * a[..., None])
            # Dashed trail: dots along a sine wobble behind tail.
            behind = np.clip(-(u + r), 0.0, None)
            wobble = 0.35 * r * np.sin(behind / max(0.8 * r, 1.0))
            dash = (np.mod(behind / max(0.45 * r, 1.0), 1.0)
                    < 0.45).astype(np.float64)
            trail = (np.exp(-((v - wobble)
                               / max(0.06 * r, 0.7)) ** 2)
                     * dash * (u < -r)
                     * np.clip(1.0 - behind / (3.2 * r), 0.0, 1.0))
            ta = np.clip(look.paperplanes * 0.55 * trail, 0.0, 1.0)
            out = out * (1.0 - ta[..., None]) + 0.95 * ta[..., None]
    if look.dragonflies:
        # Dragonflies: slender jewel-toned bodies hovering over
        # the upper frame — a tapered abdomen along a seeded
        # heading, two pairs of translucent wings swept back
        # either side, a bright head — scattered by a seeded
        # RNG; strength scales count and opacity, the seed
        # re-scatters and re-heads them per frame in sequences
        # (same seed, same dragonflies). Alpha-blended (solid
        # creatures, not light). Before grain; bars last.
        rng = np.random.default_rng(seed ^ 0xD9A6)
        count = max(1, int(round(7 * look.dragonflies)))
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float64)
        diag = max(float(np.hypot(w, h)), 1.0)
        palette = [(0.10, 0.65, 0.70), (0.15, 0.45, 0.85),
                   (0.85, 0.55, 0.15), (0.45, 0.75, 0.30)]
        for _ in range(count):
            cx = rng.uniform(0.10, 0.90) * w
            cy = rng.uniform(0.12, 0.45) * h
            r = rng.uniform(0.030, 0.050) * diag
            head = rng.uniform(-0.6, 0.6) + (
                0.0 if rng.random() < 0.5 else np.pi)
            tint = np.array(palette[int(rng.integers(len(palette)))])
            dx, dy = xx - cx, yy - cy
            u = dx * np.cos(head) + dy * np.sin(head)
            v = -dx * np.sin(head) + dy * np.cos(head)
            # Wings first (under the body): two swept ellipse
            # pairs, front pair longer, translucent pale blue.
            for (wu, wlen, wang) in ((0.25, 1.15, 0.55),
                                     (-0.15, 0.95, 0.85)):
                for side in (1.0, -1.0):
                    # Wing centre offset sideways/back from body.
                    wcx = wu * r - 0.35 * wlen * r * np.sin(wang)
                    wcy = side * 0.55 * wlen * r * np.cos(wang)
                    pu, pv = u - wcx, v - wcy
                    ca, sa_ = np.cos(side * wang), np.sin(side * wang)
                    along = pu * ca + pv * sa_
                    across = -pu * sa_ + pv * ca
                    wing = np.exp(-((along / max(0.55 * wlen * r, 0.7)) ** 2
                                    + (across / max(0.16 * r, 0.7)) ** 2))
                    wa = np.clip(look.dragonflies * 0.38 * wing,
                                 0.0, 1.0)
                    pale = np.array([0.82, 0.90, 0.98])
                    out = (out * (1.0 - wa[..., None])
                           + pale[None, None, :] * wa[..., None])
            # Abdomen: tapered capsule, head at u=+r, tail u=-r.
            taper = 0.16 * r * np.clip(1.0 - 0.55 * np.abs(u) / r,
                                       0.25, 1.0)
            body = (np.clip((taper - np.abs(v))
                            / max(0.05 * r, 0.7) + 0.5, 0.0, 1.0)
                    * np.clip((r - np.abs(u))
                              / max(0.08 * r, 0.7) + 0.5, 0.0, 1.0))
            head_dot = np.exp(-(((u - 0.95 * r) / max(0.18 * r, 0.7)) ** 2
                                + (v / max(0.18 * r, 0.7)) ** 2))
            a = np.clip(look.dragonflies * 0.95
                        * np.maximum(body, head_dot), 0.0, 1.0)
            out = (out * (1.0 - a[..., None])
                   + tint[None, None, :] * a[..., None])
    if look.bees:
        # Honeybees: plump striped bodies drifting through the
        # upper frame — a golden oval abdomen banded with dark
        # stripes along a seeded heading, a dark head, and two
        # translucent wings swept up either side — scattered by
        # a seeded RNG; strength scales count and opacity, the
        # seed re-scatters and re-heads them per frame in
        # sequences (same seed, same bees). Alpha-blended (solid
        # creatures, not light). Before grain; bars last.
        rng = np.random.default_rng(seed ^ 0xBEE5)
        count = max(1, int(round(9 * look.bees)))
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float64)
        diag = max(float(np.hypot(w, h)), 1.0)
        gold = np.array([0.95, 0.72, 0.18])
        dark = np.array([0.16, 0.12, 0.08])
        for _ in range(count):
            cx = rng.uniform(0.08, 0.92) * w
            cy = rng.uniform(0.10, 0.55) * h
            r = rng.uniform(0.022, 0.038) * diag
            head = rng.uniform(-0.7, 0.7) + (
                0.0 if rng.random() < 0.5 else np.pi)
            dx, dy = xx - cx, yy - cy
            u = dx * np.cos(head) + dy * np.sin(head)
            v = -dx * np.sin(head) + dy * np.cos(head)
            # Wings first (under the body): two translucent
            # ellipses swept up/back from the thorax.
            for side in (1.0, -1.0):
                wcx, wcy = -0.15 * r, side * 0.62 * r
                pu, pv = u - wcx, v - wcy
                ca, sa_ = np.cos(side * 0.7), np.sin(side * 0.7)
                along = pu * ca + pv * sa_
                across = -pu * sa_ + pv * ca
                wing = np.exp(-((along / max(0.62 * r, 0.7)) ** 2
                                + (across / max(0.24 * r, 0.7)) ** 2))
                wa = np.clip(look.bees * 0.42 * wing, 0.0, 1.0)
                pale = np.array([0.90, 0.94, 0.98])
                out = (out * (1.0 - wa[..., None])
                       + pale[None, None, :] * wa[..., None])
            # Abdomen: plump oval, head at u=+r, tail u=-r, dark
            # bands across the gold (stripes perpendicular to u).
            oval = np.exp(-((u / max(0.95 * r, 0.7)) ** 2
                            + (v / max(0.58 * r, 0.7)) ** 2))
            body = np.clip((oval - 0.35) / 0.3, 0.0, 1.0)
            band = 0.5 + 0.5 * np.cos(
                (u / max(r, 0.7)) * 3.0 * np.pi)
            stripe = np.clip((band - 0.55) / 0.25, 0.0, 1.0)
            tint = (gold[None, None, :] * (1.0 - stripe[..., None])
                    + dark[None, None, :] * stripe[..., None])
            head_dot = np.exp(-(((u - 0.92 * r) / max(0.34 * r, 0.7)) ** 2
                                + (v / max(0.34 * r, 0.7)) ** 2))
            head_m = np.clip((head_dot - 0.3) / 0.35, 0.0, 1.0)
            tint = (tint * (1.0 - head_m[..., None])
                    + dark[None, None, :] * head_m[..., None])
            a = np.clip(look.bees * 0.96
                        * np.maximum(body, head_m), 0.0, 1.0)
            out = out * (1.0 - a[..., None]) + tint * a[..., None]
    if look.ladybugs:
        # Ladybugs: round red shell domes crawling through the
        # lower frame — a seeded heading, black spots scattered on
        # the shell, a dark centre seam and head with two pale
        # cheek dots — scattered by a seeded RNG; strength scales
        # count and opacity, the seed re-scatters and re-heads
        # them per frame in sequences (same seed, same ladybugs).
        # Alpha-blended (solid creatures, not light). Before
        # grain; bars last.
        rng = np.random.default_rng(seed ^ 0x1AD7)
        count = max(1, int(round(8 * look.ladybugs)))
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float64)
        diag = max(float(np.hypot(w, h)), 1.0)
        shell = np.array([0.82, 0.12, 0.10])
        dark = np.array([0.08, 0.06, 0.06])
        for _ in range(count):
            cx = rng.uniform(0.08, 0.92) * w
            cy = rng.uniform(0.45, 0.92) * h
            r = rng.uniform(0.02, 0.034) * diag
            head = rng.uniform(-0.8, 0.8) + (
                0.0 if rng.random() < 0.5 else np.pi)
            dx, dy = xx - cx, yy - cy
            u = dx * np.cos(head) + dy * np.sin(head)
            v = -dx * np.sin(head) + dy * np.cos(head)
            dome = np.exp(-((u / max(0.9 * r, 0.7)) ** 2
                            + (v / max(0.8 * r, 0.7)) ** 2))
            body = np.clip((dome - 0.32) / 0.3, 0.0, 1.0)
            tint = np.broadcast_to(shell, (h, w, 3)).copy()
            # Centre seam along the heading axis.
            seam = np.exp(-((v / max(0.07 * r, 0.6)) ** 2)) * body
            tint = (tint * (1.0 - seam[..., None])
                    + dark[None, None, :] * seam[..., None])
            # Seeded black spots on the shell.
            for _spot in range(7):
                su = rng.uniform(-0.65, 0.55) * r
                sv = rng.uniform(-0.55, 0.55) * r
                if abs(sv) < 0.14 * r:
                    sv += 0.22 * r if sv >= 0 else -0.22 * r
                spot = np.exp(-(((u - su) / max(0.16 * r, 0.6)) ** 2
                                + ((v - sv) / max(0.16 * r, 0.6)) ** 2))
                sm = np.clip((spot - 0.3) / 0.35, 0.0, 1.0) * body
                tint = (tint * (1.0 - sm[..., None])
                        + dark[None, None, :] * sm[..., None])
            head_dot = np.exp(-(((u - 0.88 * r) / max(0.36 * r, 0.7)) ** 2
                                + (v / max(0.42 * r, 0.7)) ** 2))
            head_m = np.clip((head_dot - 0.3) / 0.35, 0.0, 1.0)
            tint = (tint * (1.0 - head_m[..., None])
                    + dark[None, None, :] * head_m[..., None])
            a = np.clip(look.ladybugs * 0.96
                        * np.maximum(body, head_m), 0.0, 1.0)
            out = out * (1.0 - a[..., None]) + tint * a[..., None]
    if look.acorns:
        # Acorns: autumn acorns tumbling through the frame — a
        # tan teardrop nut with a pointed tip under a darker
        # scaly cap and short stem, tilted on a seeded heading,
        # scattered by a seeded RNG; strength scales count and
        # opacity, the seed re-scatters and re-tilts them per
        # frame in sequences (same seed, same acorns).
        # Alpha-blended (solid objects, not light). Before
        # grain; bars last.
        rng = np.random.default_rng(seed ^ 0xAC02)
        count = max(1, int(round(10 * look.acorns)))
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float64)
        diag = max(float(np.hypot(w, h)), 1.0)
        nut = np.array([0.72, 0.48, 0.24])
        cap = np.array([0.38, 0.24, 0.12])
        for _ in range(count):
            cx = rng.uniform(0.06, 0.94) * w
            cy = rng.uniform(0.06, 0.94) * h
            r = rng.uniform(0.016, 0.028) * diag
            tilt = rng.uniform(-0.9, 0.9)
            dx, dy = xx - cx, yy - cy
            u = dx * np.cos(tilt) + dy * np.sin(tilt)
            v = -dx * np.sin(tilt) + dy * np.cos(tilt)
            # Nut: ellipse tapering to a point at +v (down-axis).
            taper = np.clip(1.0 - 0.45 * np.clip(v / max(r, 0.7), 0.0, 1.4), 0.35, 1.0)
            dome = np.exp(-((u / np.maximum(0.62 * r * taper, 0.7)) ** 2
                            + ((v - 0.25 * r) / max(0.95 * r, 0.7)) ** 2))
            body = np.clip((dome - 0.3) / 0.3, 0.0, 1.0)
            tint = np.broadcast_to(nut, (h, w, 3)).copy()
            # Cap: darker dome across the top of the nut.
            capd = np.exp(-((u / max(0.72 * r, 0.7)) ** 2
                            + ((v + 0.62 * r) / max(0.42 * r, 0.7)) ** 2))
            cap_m = np.clip((capd - 0.28) / 0.32, 0.0, 1.0)
            tint = (tint * (1.0 - cap_m[..., None])
                    + cap[None, None, :] * cap_m[..., None])
            # Stem: short dark stroke above the cap.
            stem = np.exp(-((u / max(0.09 * r, 0.6)) ** 2
                            + ((v + 1.15 * r) / max(0.3 * r, 0.6)) ** 2))
            stem_m = np.clip((stem - 0.3) / 0.35, 0.0, 1.0)
            tint = (tint * (1.0 - stem_m[..., None])
                    + cap[None, None, :] * stem_m[..., None])
            a = np.clip(look.acorns * 0.96
                        * np.maximum(np.maximum(body, cap_m), stem_m),
                        0.0, 1.0)
            out = out * (1.0 - a[..., None]) + tint * a[..., None]
    if look.mushrooms:
        # Mushrooms: toadstools sprouting along the lower frame —
        # a cream stem under a red domed cap dotted with pale
        # spots, slight seeded lean, scattered by a seeded RNG;
        # strength scales count and opacity, the seed
        # re-scatters and re-leans them per frame in sequences
        # (same seed, same mushrooms). Alpha-blended (solid
        # objects, not light). Before grain; bars last.
        rng = np.random.default_rng(seed ^ 0x9A57)
        count = max(1, int(round(9 * look.mushrooms)))
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float64)
        diag = max(float(np.hypot(w, h)), 1.0)
        cap_c = np.array([0.78, 0.18, 0.14])
        stem_c = np.array([0.92, 0.86, 0.74])
        spot_c = np.array([0.97, 0.94, 0.86])
        for _ in range(count):
            cx = rng.uniform(0.05, 0.95) * w
            cy = rng.uniform(0.62, 0.96) * h
            r = rng.uniform(0.02, 0.036) * diag
            lean = rng.uniform(-0.18, 0.18)
            dx, dy = xx - cx, yy - cy
            u = dx * np.cos(lean) + dy * np.sin(lean)
            v = -dx * np.sin(lean) + dy * np.cos(lean)
            # Stem: pale tapered column below the cap.
            stem_d = np.exp(-((u / max(0.3 * r, 0.7)) ** 2
                              + ((v - 0.55 * r) / max(0.75 * r, 0.7)) ** 2))
            stem_m = np.clip((stem_d - 0.3) / 0.3, 0.0, 1.0)
            tint = np.broadcast_to(stem_c, (h, w, 3)).copy()
            # Cap: wide red dome, flattened underside.
            cap_d = np.exp(-((u / max(1.05 * r, 0.7)) ** 2
                             + ((v + 0.35 * r) / max(0.62 * r, 0.7)) ** 2))
            cap_m = np.clip((cap_d - 0.3) / 0.3, 0.0, 1.0)
            cap_m = cap_m * np.clip((0.35 * r - v) / max(0.3 * r, 0.7) + 0.5, 0.0, 1.0)
            tint = (tint * (1.0 - cap_m[..., None])
                    + cap_c[None, None, :] * cap_m[..., None])
            # Spots: pale dots seeded across the cap.
            for _s in range(5):
                su = rng.uniform(-0.7, 0.7) * r
                sv = rng.uniform(-0.85, -0.1) * r
                spot = np.exp(-(((u - su) / max(0.16 * r, 0.6)) ** 2
                                + ((v - sv) / max(0.13 * r, 0.6)) ** 2))
                sm = np.clip((spot - 0.3) / 0.35, 0.0, 1.0) * cap_m
                tint = (tint * (1.0 - sm[..., None])
                        + spot_c[None, None, :] * sm[..., None])
            a = np.clip(look.mushrooms * 0.96
                        * np.maximum(stem_m, cap_m), 0.0, 1.0)
            out = out * (1.0 - a[..., None]) + tint * a[..., None]
    if look.pinecones:
        # Pinecones: brown cones tumbling through the frame —
        # a tapered oval body banded with darker scale arcs and
        # a pale tip, tilted on a seeded heading, scattered by
        # a seeded RNG; strength scales count and opacity, the
        # seed re-scatters and re-tilts them per frame in
        # sequences (same seed, same pinecones). Alpha-blended
        # (solid objects, not light). Before grain; bars last.
        rng = np.random.default_rng(seed ^ 0x91EC)
        count = max(1, int(round(9 * look.pinecones)))
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float64)
        diag = max(float(np.hypot(w, h)), 1.0)
        body_c = np.array([0.42, 0.26, 0.13])
        scale_c = np.array([0.24, 0.14, 0.07])
        tip_c = np.array([0.66, 0.48, 0.28])
        for _ in range(count):
            cx = rng.uniform(0.05, 0.95) * w
            cy = rng.uniform(0.08, 0.92) * h
            r = rng.uniform(0.02, 0.034) * diag
            tilt = rng.uniform(-0.7, 0.7)
            dx, dy = xx - cx, yy - cy
            u = dx * np.cos(tilt) + dy * np.sin(tilt)
            v = -dx * np.sin(tilt) + dy * np.cos(tilt)
            # Tapered oval: narrower toward the tip (v < 0).
            taper = np.clip(1.0 + 0.45 * v / max(1.3 * r, 0.7),
                            0.35, 1.15)
            body_d = np.exp(-((u / np.maximum(0.62 * r * taper, 0.7)) ** 2
                              + (v / max(1.3 * r, 0.7)) ** 2))
            body_m = np.clip((body_d - 0.3) / 0.3, 0.0, 1.0)
            tint = np.broadcast_to(body_c, (h, w, 3)).copy()
            # Scale arcs: dark bands stepping down the cone.
            bands = 0.5 + 0.5 * np.sin(
                v / max(0.34 * r, 0.7) * np.pi
                + 1.6 * (u / max(r, 0.7)) ** 2)
            sm = np.clip((bands - 0.55) / 0.3, 0.0, 1.0) * body_m
            tint = (tint * (1.0 - sm[..., None])
                    + scale_c[None, None, :] * sm[..., None])
            # Pale tip cap.
            tip = np.exp(-((u / max(0.3 * r, 0.6)) ** 2
                           + ((v + 1.15 * r) / max(0.35 * r, 0.6)) ** 2))
            tm = np.clip((tip - 0.3) / 0.35, 0.0, 1.0) * body_m
            tint = (tint * (1.0 - tm[..., None])
                    + tip_c[None, None, :] * tm[..., None])
            a = np.clip(look.pinecones * 0.96 * body_m, 0.0, 1.0)
            out = out * (1.0 - a[..., None]) + tint * a[..., None]
    if look.seashells:
        # Seashells: fan shells scattered along the lower frame —
        # a ribbed fan wedge in cream and blush pink with radiating
        # darker ribs and a pale hinge, tilted on a seeded heading,
        # scattered by a seeded RNG; strength scales count and
        # opacity, the seed re-scatters and re-tilts them per frame
        # in sequences (same seed, same seashells). Alpha-blended
        # (solid objects, not light). Before grain; bars last.
        rng = np.random.default_rng(seed ^ 0x5EA5)
        count = max(1, int(round(10 * look.seashells)))
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float64)
        diag = max(float(np.hypot(w, h)), 1.0)
        body_c = np.array([0.94, 0.82, 0.70])
        rib_c = np.array([0.78, 0.55, 0.44])
        hinge_c = np.array([0.98, 0.92, 0.84])
        for _ in range(count):
            cx = rng.uniform(0.05, 0.95) * w
            cy = rng.uniform(0.55, 0.96) * h
            r = rng.uniform(0.02, 0.034) * diag
            tilt = rng.uniform(-0.6, 0.6)
            dx, dy = xx - cx, yy - cy
            u = dx * np.cos(tilt) + dy * np.sin(tilt)
            v = -dx * np.sin(tilt) + dy * np.cos(tilt)
            # Fan wedge: wide at the rim (v < 0), narrowing to
            # the hinge below.
            taper = np.clip(1.0 - 0.55 * v / max(1.2 * r, 0.7),
                            0.3, 1.2)
            body_d = np.exp(-((u / np.maximum(0.95 * r * taper, 0.7)) ** 2
                              + (v / max(1.05 * r, 0.7)) ** 2))
            body_m = np.clip((body_d - 0.3) / 0.3, 0.0, 1.0)
            tint = np.broadcast_to(body_c, (h, w, 3)).copy()
            # Radiating ribs from the hinge point.
            ang = np.arctan2(u, np.maximum(1.1 * r - v, 0.7))
            ribs = 0.5 + 0.5 * np.sin(ang * 14.0)
            rm = np.clip((ribs - 0.55) / 0.3, 0.0, 1.0) * body_m
            tint = (tint * (1.0 - rm[..., None])
                    + rib_c[None, None, :] * rm[..., None])
            # Pale hinge cap.
            hinge = np.exp(-((u / max(0.34 * r, 0.6)) ** 2
                             + ((v - 0.95 * r) / max(0.3 * r, 0.6)) ** 2))
            hm = np.clip((hinge - 0.3) / 0.35, 0.0, 1.0) * body_m
            tint = (tint * (1.0 - hm[..., None])
                    + hinge_c[None, None, :] * hm[..., None])
            a = np.clip(look.seashells * 0.96 * body_m, 0.0, 1.0)
            out = out * (1.0 - a[..., None]) + tint * a[..., None]
    if look.snowflakes:
        # Snowflakes: six-armed crystalline flakes drifting across
        # the frame — each a bright icy core with six radiating
        # arms and chevron branches, rotated on a seeded heading,
        # scattered by a seeded RNG; strength scales count and
        # opacity, the seed re-scatters and re-rotates them per
        # frame in sequences (same seed, same snowflakes).
        # Alpha-blended (solid crystals, not light). Before
        # grain; bars last.
        rng = np.random.default_rng(seed ^ 0x5F1A)
        count = max(1, int(round(12 * look.snowflakes)))
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float64)
        diag = max(float(np.hypot(w, h)), 1.0)
        arm_c = np.array([0.92, 0.96, 1.0])
        core_c = np.array([1.0, 1.0, 1.0])
        for _ in range(count):
            cx = rng.uniform(0.04, 0.96) * w
            cy = rng.uniform(0.04, 0.96) * h
            r = rng.uniform(0.018, 0.032) * diag
            rot = rng.uniform(0.0, np.pi / 3.0)
            dx, dy = xx - cx, yy - cy
            rad = np.hypot(dx, dy)
            theta = np.arctan2(dy, dx) - rot
            # Angular distance to the nearest of six arms.
            dang = np.abs((theta + np.pi / 6.0) % (np.pi / 3.0)
                          - np.pi / 6.0)
            arm_w = np.exp(-((dang * rad)
                             / max(0.055 * r, 0.55)) ** 2)
            radial = np.clip((r - rad) / max(0.18 * r, 0.6),
                             0.0, 1.0)
            arms = arm_w * radial
            # Chevron branches: side spurs near 60% of the arm,
            # offset from the arm axis.
            spur = np.exp(-(((rad - 0.62 * r)
                             / max(0.16 * r, 0.6)) ** 2
                            + ((dang - 0.42)
                               / 0.16) ** 2)) * radial
            core = np.exp(-((rad / max(0.16 * r, 0.55)) ** 2))
            body_m = np.clip(np.maximum(arms, 0.85 * spur)
                             + 0.7 * core, 0.0, 1.0)
            body_m = np.clip((body_m - 0.18) / 0.45, 0.0, 1.0)
            tint = np.broadcast_to(arm_c, (h, w, 3)).copy()
            hm = np.clip((core - 0.3) / 0.4, 0.0, 1.0) * body_m
            tint = (tint * (1.0 - hm[..., None])
                    + core_c[None, None, :] * hm[..., None])
            a = np.clip(look.snowflakes * 0.95 * body_m, 0.0, 1.0)
            out = out * (1.0 - a[..., None]) + tint * a[..., None]
    if look.icicles:
        # Icicles: tapered ice spikes hanging from the top edge —
        # each a seeded-length cone narrowing to a bright tip,
        # with a pale centre ridge and icy blue body, scattered
        # along the top by a seeded RNG; strength scales count
        # and opacity, the seed re-scatters them per frame in
        # sequences (same seed, same icicles). Alpha-blended
        # (solid ice, not light). Before grain; bars last.
        rng = np.random.default_rng(seed ^ 0x1C1C)
        count = max(1, int(round(14 * look.icicles)))
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float64)
        body_c = np.array([0.62, 0.78, 0.94])
        ridge_c = np.array([0.94, 0.98, 1.0])
        for _ in range(count):
            cx = rng.uniform(0.02, 0.98) * w
            length = rng.uniform(0.16, 0.48) * h
            half_w = rng.uniform(0.012, 0.026) * w
            # Half-width tapers linearly from base to tip.
            taper = np.clip(1.0 - yy / max(length, 1.0), 0.0, 1.0)
            local_hw = np.maximum(half_w * taper, 0.35)
            dist = np.abs(xx - cx) / local_hw
            body_m = np.clip((1.0 - dist) / 0.35, 0.0, 1.0)
            body_m = body_m * np.clip(
                (length - yy) / max(0.06 * length, 0.6), 0.0, 1.0)
            ridge = np.exp(-((xx - cx)
                             / max(0.22 * half_w, 0.5)) ** 2) * body_m
            tip = np.exp(-(((yy - length)
                            / max(0.05 * length, 0.6)) ** 2
                           + ((xx - cx)
                              / max(0.3 * half_w, 0.5)) ** 2))
            tint = np.broadcast_to(body_c, (h, w, 3)).copy()
            hm = np.clip(ridge + 0.8 * tip, 0.0, 1.0) * body_m
            tint = (tint * (1.0 - hm[..., None])
                    + ridge_c[None, None, :] * hm[..., None])
            a = np.clip(look.icicles * 0.94 * body_m, 0.0, 1.0)
            out = out * (1.0 - a[..., None]) + tint * a[..., None]
    if look.frost:
        # Frost: crystalline frost creeping in from the frame
        # edges — a seeded noise field thresholded by distance
        # to the nearest edge, so feathery pale-blue crystals
        # reach furthest at the corners and thin toward the
        # centre; strength scales reach and opacity, the seed
        # re-grows the pattern per frame in sequences (same
        # seed, same frost). Alpha-blended (solid ice, not
        # light). Before grain; bars last.
        rng = np.random.default_rng(seed ^ 0xF2057)
        gh, gw = max(2, h // 6), max(2, w // 6)
        noise = rng.random((gh, gw))
        yi = np.linspace(0, gh - 1, h)
        xi = np.linspace(0, gw - 1, w)
        y0 = np.floor(yi).astype(int); x0 = np.floor(xi).astype(int)
        y1 = np.minimum(y0 + 1, gh - 1); x1 = np.minimum(x0 + 1, gw - 1)
        fy = (yi - y0)[:, None]; fx = (xi - x0)[None, :]
        field = (noise[np.ix_(y0, x0)] * (1 - fy) * (1 - fx)
                 + noise[np.ix_(y0, x1)] * (1 - fy) * fx
                 + noise[np.ix_(y1, x0)] * fy * (1 - fx)
                 + noise[np.ix_(y1, x1)] * fy * fx)
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float64)
        edge_d = np.minimum(np.minimum(xx, w - 1 - xx) / max(w, 1),
                            np.minimum(yy, h - 1 - yy) / max(h, 1))
        reach = 0.05 + 0.30 * look.frost
        grow = np.clip(1.0 - edge_d / reach, 0.0, 1.0)
        body_m = np.clip((grow * 0.75 + field * 0.45 - 0.38) / 0.30,
                         0.0, 1.0) * np.clip(grow * 2.2, 0.0, 1.0)
        sparkle = np.clip((field - 0.82) / 0.18, 0.0, 1.0) * body_m
        body_c = np.array([0.78, 0.88, 0.98])
        spark_c = np.array([1.0, 1.0, 1.0])
        tint = np.broadcast_to(body_c, (h, w, 3)).copy()
        tint = (tint * (1.0 - sparkle[..., None])
                + spark_c[None, None, :] * sparkle[..., None])
        a = np.clip(look.frost * 0.92 * body_m, 0.0, 1.0)
        out = out * (1.0 - a[..., None]) + tint * a[..., None]
    if look.dew:
        # Dew: morning dewdrops scattered across the frame —
        # seeded round droplets, each a pale blue-green lens
        # with a bright upper-left highlight and a darker lower
        # rim so they read as water beads, not flat dots;
        # strength scales count and opacity, the seed
        # re-scatters them per frame in sequences (same seed,
        # same dew). Alpha-blended. Before grain; bars last.
        rng = np.random.default_rng(seed ^ 0xDE17)
        scale = max(0.35, min(h, w) / 160.0)
        count = int(round((30 + 170 * look.dew) * scale))
        body_c = np.array([0.72, 0.86, 0.88])
        hi_c = np.array([1.0, 1.0, 1.0])
        rim_c = np.array([0.30, 0.45, 0.48])
        for _ in range(count):
            cx = rng.uniform(0, w - 1); cy = rng.uniform(0, h - 1)
            r = rng.uniform(1.6, 5.5) * scale
            x0 = max(0, int(cx - r - 1)); x1 = min(w, int(cx + r + 2))
            y0 = max(0, int(cy - r - 1)); y1 = min(h, int(cy + r + 2))
            if x1 <= x0 or y1 <= y0:
                continue
            yy, xx = np.mgrid[y0:y1, x0:x1].astype(np.float64)
            d = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2) / r
            body_m = np.clip((1.0 - d) / 0.25, 0.0, 1.0)
            hi = np.clip(1.0 - np.sqrt((xx - (cx - 0.35 * r)) ** 2
                                       + (yy - (cy - 0.35 * r)) ** 2)
                         / (0.38 * r), 0.0, 1.0) ** 2
            rim = np.clip((d - 0.72) / 0.28, 0.0, 1.0) * np.clip(
                (yy - cy) / r + 0.4, 0.0, 1.0)
            tint = np.broadcast_to(body_c, (y1 - y0, x1 - x0, 3)).copy()
            tint = (tint * (1.0 - rim[..., None] * 0.7)
                    + rim_c[None, None, :] * rim[..., None] * 0.7)
            tint = (tint * (1.0 - hi[..., None])
                    + hi_c[None, None, :] * hi[..., None])
            a = np.clip(look.dew * 0.85 * body_m, 0.0, 1.0)
            out[y0:y1, x0:x1] = (out[y0:y1, x0:x1] * (1.0 - a[..., None])
                                 + tint * a[..., None])
    if look.cobwebs:
        # Cobwebs: dusty webs strung in the frame corners —
        # seeded anchor points along the two edges meeting at
        # each corner, straight radial strands from the corner
        # plus sagging concentric arcs between neighbouring
        # radials, drawn as soft pale-grey threads whose
        # opacity fades with distance from the corner;
        # strength scales reach and opacity, the seed
        # re-strings the webs per frame in sequences (same
        # seed, same cobwebs). Alpha-blended. Before grain;
        # bars last.
        rng = np.random.default_rng(seed ^ 0xC0B1)
        thread_c = np.array([0.88, 0.88, 0.86])
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float64)
        reach = (0.22 + 0.38 * look.cobwebs) * min(h, w)
        mask = np.zeros((h, w), dtype=np.float64)
        for cx, cy in ((0.0, 0.0), (w - 1.0, 0.0),
                       (0.0, h - 1.0), (w - 1.0, h - 1.0)):
            # Radial strands at seeded angles fanning into
            # the frame from the corner.
            base = np.arctan2((h / 2.0) - cy, (w / 2.0) - cx)
            n_rad = 7
            angs = np.sort(base + rng.uniform(-0.62, 0.62, n_rad))
            dx = xx - cx; dy = yy - cy
            dist = np.sqrt(dx * dx + dy * dy)
            ang = np.arctan2(dy, dx)
            fade = np.clip(1.0 - dist / max(reach, 1.0), 0.0, 1.0)
            for a0 in angs:
                d_ang = np.abs((ang - a0 + np.pi) % (2 * np.pi)
                               - np.pi)
                thread = np.clip(1.0 - d_ang * np.maximum(dist, 1.0)
                                 / 1.4, 0.0, 1.0)
                mask = np.maximum(mask, thread * fade)
            # Sagging arcs: rings at seeded radii, wobbling
            # with angle so they droop between radials.
            for frac in (0.28, 0.45, 0.62, 0.80, 0.97):
                r0 = reach * frac * rng.uniform(0.92, 1.05)
                wob = 1.0 + 0.05 * np.sin(
                    (ang - base) * n_rad + rng.uniform(0, 6.28))
                ring = np.clip(1.0 - np.abs(dist - r0 * wob) / 1.4,
                               0.0, 1.0)
                in_fan = (np.abs((ang - base + np.pi)
                                 % (2 * np.pi) - np.pi) < 0.72)
                mask = np.maximum(mask, ring * fade * in_fan)
        a = np.clip(look.cobwebs * 0.8 * mask, 0.0, 1.0)
        out = out * (1.0 - a[..., None]) + thread_c[None, None, :] * a[..., None]
    if look.moths:
        # Moths: pale night moths fluttering through the
        # frame — each a seeded pair of cream wing ellipses
        # angled like a shallow V around a dark body, wings
        # semi-translucent so the scene shows through;
        # strength scales count and opacity, the seed
        # re-flutters them per frame in sequences (same
        # seed, same moths). Alpha-blended. Before grain;
        # bars last.
        rng = np.random.default_rng(seed ^ 0x6074)
        wing_c = np.array([0.92, 0.88, 0.76])
        body_c = np.array([0.30, 0.24, 0.18])
        n = max(1, int(round(look.moths * 14)))
        for _ in range(n):
            cx = rng.uniform(0.05, 0.95) * w
            cy = rng.uniform(0.08, 0.92) * h
            span = rng.uniform(0.03, 0.07) * max(w, h)
            flap = rng.uniform(0.25, 0.75)  # wing V angle
            tilt = rng.uniform(-0.5, 0.5)
            rad = int(np.ceil(span * 1.2)) + 1
            x0 = max(0, int(cx) - rad); x1 = min(w, int(cx) + rad + 1)
            y0 = max(0, int(cy) - rad); y1 = min(h, int(cy) + rad + 1)
            if x1 <= x0 or y1 <= y0:
                continue
            yy, xx = np.mgrid[y0:y1, x0:x1].astype(np.float64)
            dx = xx - cx; dy = yy - cy
            # Rotate into the moth's heading.
            ct, st = np.cos(tilt), np.sin(tilt)
            rx = dx * ct + dy * st
            ry = -dx * st + dy * ct
            mask = np.zeros_like(rx)
            for side in (-1.0, 1.0):
                # Wing ellipse centred out to each side,
                # swept back by the flap angle.
                wx = side * span * 0.55
                wy = -np.abs(rx) * flap * 0.35
                ex = (rx - wx) / max(span * 0.55, 1.0)
                ey = (ry - wy) / max(span * 0.34, 1.0)
                wing = np.clip(1.0 - (ex * ex + ey * ey), 0.0, 1.0)
                mask = np.maximum(mask, wing ** 0.6)
            body = np.clip(1.0 - ((rx / max(span * 0.10, 1.0)) ** 2
                                  + (ry / max(span * 0.30, 1.0)) ** 2),
                           0.0, 1.0)
            a_w = np.clip(look.moths * 0.75 * mask, 0.0, 1.0)
            patch = out[y0:y1, x0:x1]
            patch = (patch * (1.0 - a_w[..., None])
                     + wing_c[None, None, :] * a_w[..., None])
            a_b = np.clip(look.moths * 0.9 * body, 0.0, 1.0)
            out[y0:y1, x0:x1] = (patch * (1.0 - a_b[..., None])
                                + body_c[None, None, :]
                                * a_b[..., None])
    if look.grain:
        # Deterministic mono film grain, strongest in the midtones
        # (real grain all but vanishes in clipped black/white). The
        # seed varies per frame in sequences so grain dances instead
        # of freezing; same seed + same frame = same grain, always.
        rng = np.random.default_rng(seed)
        noise = rng.standard_normal((h, w))
        lum = out @ np.array([0.2126, 0.7152, 0.0722])
        weight = 0.35 + 0.65 * (1.0 - np.abs(2.0 * lum - 1.0))
        out = out + (noise * weight * look.grain * 0.18)[..., None]
    if look.letterbox:
        # Cinematic letterbox bars: pure-black bars top and bottom
        # (up to ~14% of frame height each at full strength, the
        # 2.39:1-in-16:9 crop), applied LAST so grain/glow never
        # speckle the bars, with a one-row feather so the edge
        # does not alias. Centre of frame is untouched and the
        # bars hold still frame to frame.
        bar = int(round(look.letterbox * 0.14 * h))
        if bar > 0:
            rows = np.arange(h)
            edge = np.minimum(rows, h - 1 - rows)
            keep = np.clip(edge - bar + 1, 0.0, 1.0)
            out = out * keep[:, None, None]
    return out


def apply_look(img, look, seed=0):
    # np.integer accepted: sequence code counting frames with numpy
    # (np.arange / enumerate over an array) hands over np.int64, and
    # rejecting it broke grain on exactly the sequence path.
    if isinstance(seed, bool) or not isinstance(
            seed, (int, np.integer)) or seed < 0:
        raise ValueError("grain seed must be a non-negative integer")
    # Normalise into int32 range: a huge seed (e.g. a timestamp in
    # nanoseconds) overflowed the glitch hash's int64 arithmetic and
    # crashed with a raw TypeError; ordinary frame-count seeds are
    # far below the modulus and unchanged.
    seed = int(seed) % (2 ** 31)
    look = look.validated() if isinstance(look, Look) else Look.from_dict(look)
    rgb = _as_rgb(img).astype(np.float64)
    out = rgb ** look.gamma
    out = out * look.gain + look.lift * (1.0 - out)
    out = (out - 0.5) * look.contrast + 0.5
    if look.temperature:
        t = look.temperature * 0.12
        out[..., 0] += t
        out[..., 2] -= t
    if look.saturation != 1.0:
        lum = (out @ np.array([0.2126, 0.7152, 0.0722]))[..., None]
        out = lum + (out - lum) * look.saturation
    out = np.clip(out, 0.0, 1.0)
    if out.ndim != 3 and has_spatial(look):
        # A batched/stack input (ndim != 3) used to grade colour
        # only and silently drop every spatial field — refuse
        # plainly instead of returning a look that is not the one
        # asked for. Colour-only looks still batch fine (the LUT
        # grid path relies on that).
        raise ValueError(
            "spatial look fields need a single HxWx3 frame, "
            f"got shape {out.shape}")
    if out.ndim == 3 and (look.glow or look.vignette or look.rays
                          or look.grain or look.halation
                          or look.aberration or look.sharpen or look.diffusion
                          or look.tiltshift or look.streak or look.halftone
                          or look.outline or look.mosaic
                          or look.scanlines or look.fisheye
                          or look.speedlines or look.glitch or look.ripple
                          or look.swirl or look.kaleidoscope
                          or look.zoomblur or look.spinblur
                          or look.motionblur or look.echo
                          or look.lightleak or look.letterbox or look.reflect
                          or look.sparkle or look.petals or look.snow
                          or look.rain or look.leaves
                          or look.fireflies or look.bubbles
                          or look.confetti or look.hearts or look.stars
                          or look.butterflies or look.feathers
                          or look.embers or look.dust
                          or look.pollen or look.mist
                          or look.aurora or look.lanterns
                          or look.comets or look.fireworks
                          or look.balloons or look.kites
                          or look.pinwheels
                          or look.paperplanes
                          or look.dragonflies
                          or look.bees
                          or look.ladybugs
                          or look.acorns
                          or look.mushrooms
                          or look.pinecones
                          or look.seashells
                          or look.snowflakes
                          or look.icicles
                          or look.frost
                          or look.dew
                          or look.cobwebs
                          or look.moths):
        out = _apply_spatial(out, look, seed=seed)
    return np.clip(out, 0.0, 1.0).astype(np.float32)


def make_lut(look, size=33):
    # int(None)/int(object) raise TypeError, not the documented
    # ValueError callers catch — validate the type first.
    # np.integer accepted (sequence code hands over np.int64), and
    # non-finite floats refused plainly: int(inf) leaked a raw
    # OverflowError past the ValueError callers catch.
    if isinstance(size, bool) or not isinstance(
            size, (int, float, np.integer)) \
            or not math.isfinite(size) or int(size) != size \
            or not 2 <= size <= 128:
        raise ValueError("LUT size must be an integer in 2..128")
    size = int(size)
    # A LUT is a pure colour mapping: spatial glow/vignette cannot be
    # represented and must not smear across the LUT grid — strip them.
    look = (look.validated() if isinstance(look, Look)
            else Look.from_dict(look))
    look = Look(**{**look.to_dict(), "glow": 0.0, "vignette": 0.0,
                   "rays": 0.0, "grain": 0.0, "halation": 0.0,
                   "aberration": 0.0, "sharpen": 0.0, "diffusion": 0.0,
                   "tiltshift": 0.0, "streak": 0.0, "halftone": 0.0,
                   "outline": 0.0, "mosaic": 0.0,
                   "scanlines": 0.0, "fisheye": 0.0,
                   "speedlines": 0.0, "glitch": 0.0,
                   "ripple": 0.0, "swirl": 0.0,
                   "kaleidoscope": 0.0,
                   "zoomblur": 0.0, "spinblur": 0.0,
                   "motionblur": 0.0, "echo": 0.0,
                   "lightleak": 0.0, "letterbox": 0.0, "reflect": 0.0, "sparkle": 0.0, "petals": 0.0, "snow": 0.0, "rain": 0.0, "leaves": 0.0, "fireflies": 0.0, "bubbles": 0.0, "confetti": 0.0, "hearts": 0.0, "stars": 0.0, "butterflies": 0.0, "feathers": 0.0, "embers": 0.0, "dust": 0.0, "pollen": 0.0, "mist": 0.0, "aurora": 0.0, "lanterns": 0.0, "comets": 0.0, "fireworks": 0.0, "balloons": 0.0, "kites": 0.0, "pinwheels": 0.0, "paperplanes": 0.0, "dragonflies": 0.0, "bees": 0.0, "ladybugs": 0.0, "acorns": 0.0, "mushrooms": 0.0, "pinecones": 0.0, "seashells": 0.0, "snowflakes": 0.0, "icicles": 0.0, "frost": 0.0, "dew": 0.0, "cobwebs": 0.0, "moths": 0.0})
    axis = np.linspace(0.0, 1.0, size, dtype=np.float32)
    b, g, r = np.meshgrid(axis, axis, axis, indexing="ij")
    grid = np.stack([r, g, b], axis=-1)
    return apply_look(grid, look)


def _as_lut(lut):
    a = np.asarray(lut)
    if np.iscomplexobj(a):
        raise ValueError("LUT must be real-valued, not complex")
    if a.dtype.kind not in "fiu":
        # astype(float) silently coerced a bool LUT to 0/1, a string
        # LUT ("0.5") to numbers and datetimes to day counts — the
        # same silent-coercion trap _as_rgb refuses for images.
        raise ValueError(
            f"LUT must be numeric values, got dtype {a.dtype}")
    if a.dtype == np.uint8:
        # An 8-bit LUT (e.g. exported from an image editor) used to
        # fall through to the float clip, so every entry above 1
        # applied as clipped white — the same trap _as_rgb fixes
        # for uint8/uint16 images.
        return a.astype(np.float64) / 255.0
    if a.dtype == np.uint16:
        return a.astype(np.float64) / 65535.0
    if a.dtype.kind in "iu":
        raise ValueError(
            f"LUT integer dtype {a.dtype} has no known range; "
            "use uint8, uint16 or float values in [0, 1]")
    return a.astype(np.float64)


def write_cube(path, lut, title="AMVFX Look"):
    lut = _as_lut(lut)
    if lut.ndim != 4 or lut.shape[3] != 3 or len(set(lut.shape[:3])) != 1:
        raise ValueError(f"LUT must be NxNxNx3, got {lut.shape}")
    if not np.all(np.isfinite(lut)):
        raise ValueError("LUT contains non-finite values")
    size = lut.shape[0]
    if not 2 <= size <= 128:
        raise ValueError(f"LUT size must be in 2..128, got {size} "
                         "(a size-1 .cube cannot be read back)")
    # Strip every control character, not just \n: a \r in the title
    # (e.g. pasted from Windows) split the TITLE line on read-back
    # and the file AMVFX just wrote failed as a bad .cube row.
    # Lone surrogates (a "\ud800" escape in an imported preset's
    # JSON, handed over as the title) passed the control-char
    # strip and crashed the UTF-8 write with UnicodeEncodeError;
    # DEL (\x7f) passed too. Collapse both to spaces, and strip
    # the trailing space a 120-char truncation can leave behind.
    # A non-string title (None from a missing preset name, bytes
    # from a form body) used to be written literally as "None" /
    # "b'Hi'"; fall back to the plain default instead.
    if not isinstance(title, str) or not title.strip():
        title = "AMVFX Look"
    title = "".join(c if " " <= c != "\x7f"
                    and not "\ud800" <= c <= "\udfff" else " "
                    for c in title)
    title = title.replace('"', "'")[:120].rstrip() or "AMVFX Look"
    lines = [f'TITLE "{title}"', f"LUT_3D_SIZE {size}",
             "DOMAIN_MIN 0.0 0.0 0.0", "DOMAIN_MAX 1.0 1.0 1.0"]
    flat = np.clip(lut, 0.0, 1.0).reshape(-1, 3)  # r fastest: b,g,r axes
    lines += [f"{r:.6f} {g:.6f} {b:.6f}" for r, g, b in flat]
    # Atomic publish: writing in place truncated the previous
    # .cube first, so a failure mid-write (disk full, cancel)
    # destroyed a good LUT and left a partial one in its place.
    import os
    import tempfile
    folder = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(prefix=".cube_", suffix=".tmp",
                               dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(lines) + "\n")
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise
    return path


def read_cube(path):
    size = None
    rows = []
    seen_keywords = set()
    # utf-8-sig: Windows editors save .cube files with a BOM, which
    # otherwise glued itself to the first keyword and failed the file.
    with open(path, encoding="utf-8-sig", errors="strict") as f:
        for raw in f:
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            # Inline comments ("0 0 0 # black", "LUT_3D_SIZE 33 # x")
            # are legal .cube and some exporters write them; without
            # stripping, the row failed as a bad row / bad size. TITLE
            # is exempt: a # inside its quoted text is part of it.
            if not line.upper().startswith("TITLE") and "#" in line:
                line = line.split("#", 1)[0].strip()
                if not line:
                    continue
            upper = line.upper()
            # Keyword = first token exactly: prefix matching let a
            # bogus "LUT_3D_SIZES 33" / "TITLEX ..." line be read as
            # the real keyword and silently reinterpret the file.
            keyword = upper.split(None, 1)[0]
            if keyword in ("TITLE", "DOMAIN_MIN", "DOMAIN_MAX",
                           "LUT_3D_INPUT_RANGE"):
                if keyword in seen_keywords:
                    # A second DOMAIN_MIN/TITLE silently replaced
                    # the first in effect; which one a reader
                    # honours is undefined, so refuse the file.
                    raise ValueError(
                        f"duplicate {keyword} in .cube file")
                seen_keywords.add(keyword)
                if rows:
                    raise ValueError(
                        f"{keyword} after LUT data rows in .cube "
                        "file; header keywords must come first")
            if keyword == "LUT_3D_SIZE":
                if size is not None:
                    # A second size line would silently re-interpret
                    # every row already read at the wrong grid size.
                    raise ValueError(
                        "duplicate LUT_3D_SIZE in .cube file")
                parts = line.split()
                if len(parts) != 2:
                    # "LUT_3D_SIZE 33 44" used to take the last token
                    # and silently read the file at the wrong grid.
                    raise ValueError(
                        f"bad LUT_3D_SIZE in .cube file: {line!r}")
                try:
                    size = int(parts[1])
                except ValueError:
                    raise ValueError(
                        f"bad LUT_3D_SIZE in .cube file: {line!r}"
                    ) from None
            elif keyword == "LUT_3D_INPUT_RANGE":
                # Same trap as DOMAIN_: a non-0..1 input range
                # rescales what the LUT sees; ignoring it would
                # silently shift every colour, so refuse instead.
                parts = line.split()[1:]
                try:
                    vals = [float(v) for v in parts]
                except ValueError:
                    vals = []
                if vals != [0.0, 1.0]:
                    raise ValueError(
                        f"unsupported .cube input range {line!r} — "
                        "only LUT_3D_INPUT_RANGE 0 1")
                continue
            elif keyword in ("TITLE", "DOMAIN_MIN", "DOMAIN_MAX",
                             "LUT_1D_SIZE"):
                if keyword == "LUT_1D_SIZE":
                    raise ValueError("1D .cube LUTs are not supported")
                if keyword.startswith("DOMAIN_"):
                    # A non-default domain rescales the LUT input;
                    # applying it as 0..1 would silently shift every
                    # colour, so refuse instead of guessing.
                    parts = line.split()[1:]
                    try:
                        vals = [float(v) for v in parts]
                    except ValueError:
                        vals = []
                    want = [0.0, 0.0, 0.0] if keyword == "DOMAIN_MIN" else [1.0] * 3
                    if vals != want:
                        raise ValueError(
                            f"unsupported .cube domain {line!r} — only "
                            "DOMAIN_MIN 0 0 0 / DOMAIN_MAX 1 1 1")
                continue
            else:
                if size is None:
                    # Data before LUT_3D_SIZE: the grid the rows
                    # belong to is undefined until the size line,
                    # and a size line after the data used to
                    # reinterpret them silently.
                    raise ValueError(
                        "LUT data row before LUT_3D_SIZE in "
                        f".cube file: {line!r}")
                parts = line.split()
                if len(parts) != 3:
                    raise ValueError(f"bad .cube row: {line!r}")
                try:
                    rows.append([float(p) for p in parts])
                except ValueError:
                    raise ValueError(
                        f"bad .cube row: {line!r}") from None
                if len(rows) > size ** 3:
                    # Fail at the first excess row instead of
                    # reading a whole oversized/corrupt file into
                    # memory before the count check at the end.
                    raise ValueError(
                        f".cube has more than {size ** 3} rows "
                        f"for LUT_3D_SIZE {size}")
    if size is None or not 2 <= size <= 128:
        raise ValueError("missing/invalid LUT_3D_SIZE in .cube file")
    if len(rows) != size ** 3:
        raise ValueError(f".cube has {len(rows)} rows, expected {size ** 3}")
    lut = np.asarray(rows, dtype=np.float32).reshape(size, size, size, 3)
    if not np.all(np.isfinite(lut)):
        raise ValueError(".cube contains non-finite values")
    return np.clip(lut, 0.0, 1.0)


def apply_lut(img, lut):
    """Trilinear LUT application."""
    rgb = _as_rgb(img).astype(np.float64)
    lut = _as_lut(lut)
    if lut.ndim != 4 or lut.shape[3] != 3 or len(set(lut.shape[:3])) != 1:
        raise ValueError(f"LUT must be NxNxNx3, got {lut.shape}")
    size = lut.shape[0]
    if size < 2:
        # A 1x1x1 LUT passed the shape check and silently applied
        # as a constant colour (negative-index wraparound) —
        # refuse it plainly, like make_lut/write_cube/read_cube.
        raise ValueError(f"LUT size must be at least 2, got {size}")
    if not np.all(np.isfinite(lut)):
        raise ValueError("LUT contains non-finite values")
    pos = rgb * (size - 1)
    lo = np.floor(pos).astype(int)
    lo = np.clip(lo, 0, size - 2)
    frac = np.clip(pos - lo, 0.0, 1.0)
    r0, g0, b0 = lo[..., 0], lo[..., 1], lo[..., 2]
    fr, fg, fb = frac[..., 0:1], frac[..., 1:2], frac[..., 2:3]
    c000 = lut[b0, g0, r0]
    c001 = lut[b0, g0, r0 + 1]
    c010 = lut[b0, g0 + 1, r0]
    c011 = lut[b0, g0 + 1, r0 + 1]
    c100 = lut[b0 + 1, g0, r0]
    c101 = lut[b0 + 1, g0, r0 + 1]
    c110 = lut[b0 + 1, g0 + 1, r0]
    c111 = lut[b0 + 1, g0 + 1, r0 + 1]
    out = (((c000 * (1 - fr) + c001 * fr) * (1 - fg)
            + (c010 * (1 - fr) + c011 * fr) * fg) * (1 - fb)
           + ((c100 * (1 - fr) + c101 * fr) * (1 - fg)
              + (c110 * (1 - fr) + c111 * fr) * fg) * fb)
    return np.clip(out, 0.0, 1.0).astype(np.float32)
