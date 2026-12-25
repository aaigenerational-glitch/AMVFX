"""AMVFX Blender Export add-on.

Builds a relightable plate from an AMVFX job folder (the output of
`python -m amvfx <input> --out <job_dir>`):

* a plane with the source image/video aspect, and
* an "AMVFX_PBR" shader node group that loads the source plate and every
  generated pass (PNG/JPEG/TIFF sequences or per-pass movies in any
  Output Module container) and wires them into a
  Principled BSDF the way a compositor expects:

      Source/ BaseColor -> Base Color   (x AO multiply when AO exists)
      Roughness         -> Roughness
      Metallic          -> Metallic
      Specular          -> Specular IOR Level (Blender 4.x) / Specular (3.x)
      Normal            -> Normal Map node -> Normal
      Alpha             -> Alpha
      Depth             -> Displacement node -> group Displacement output
      Relit             -> group Relit output (the finished relight,
                           not fed back into the Principled BSDF)

  Import is manifest-exclusive (v0.224.0, mirroring AE/Resolve):
  a sequence job loads only its declared image format, a video job
  only its declared per-pass movie files/container, and the relit
  pass only what relight_settings.json declares — stale output from
  an earlier export in another mode never substitutes, and a
  declared-but-missing pass is named in the build result. The
  filesystem scan (and the per-pass-movies toggle as a tie-break)
  is legacy/no-declared-mode only. Building the plate also sets
  the scene frame rate from the manifest's effective fps and the
  frame range to the job's frames.

* Z-displacement from the depth pass is controlled three ways that stay
  in sync: the "Z-Displacement (Z-Depth)" checkbox in the AMVFX panel,
  and the "Z-Depth Enable / Strength / Midlevel" inputs on the AMVFX_PBR
  group node itself, inside the same shader node space as the passes.

* Scene planning (camera-from-plate, ground plane, depth-layer stage,
  key light, motion path): the add-on can also build a camera matched
  to the plate, a ground plane at the plate's bottom edge, a 2.5D
  parallax stage — the plate split into depth bands on separate planes
  spaced along Z, so editors can preview camera moves against the shot
  before committing — a Sun key light aimed from a chosen
  azimuth/elevation, with a direction arrow showing where the light
  comes from, and a fill light on the opposite side (the second half
  of the three-point rig, half the key's strength, with its own
  cooler arrow), and a back/rim light behind the subject (the third
  light of the rig, tracing the hair and shoulders so the subject
  lifts off the background, with its own warm arrow), and a motion
  path (dolly-in / arc / truck) as a curve with empties at each step,
  all aimed at the plate, so a move can be planned and previewed
  before any keyframes are set — and the AMVFX camera can then be
  animated along that path (Follow Path constraint + Locked Track aim
  at the plate centre + keyframed Evaluation Time), so the planned
  move becomes a real camera move in the timeline; the subject gets
  its own path (walk / rise / circle) and can be animated along it
  too, and the key light can be animated along an arc of its own
  (Follow Path + Damped Track aim at the plate), so the light sweeps
  across the subject while the camera and subject move — and the fill
  light can be animated along an arc of its own the other way, so the
  two lights move against each other and the key-to-fill ratio travels
  during the shot — and the rim light can be animated along an arc of
  its own the same way as the key, so the edge light stays on the key
  side while the fill moves against both — the three lights of the
  rig, the camera and the subject, moving together — and a
  background light low in front of the plate (the fourth light of
  the four-point rig, a wash aimed at the backdrop behind the
  subject, a third of the key's strength, with its own green
  arrow) that can be animated along an arc of its own the other
  way to the key, so the backdrop wash travels against the key
  while the rim stays on the key side — and a second background
  wash from the other side of the stage (behind the plate, the
  same strength as the first wash, with its own magenta arrow)
  that can be animated along an arc of its own the other way to
  the first wash, so the two washes cross each other while the
  key and the back wash move the same way — and each wash takes
  a gel colour from the panel, the Sun and its arrow coloured
  alike, so the colour-split background is planned, not fixed.

One-step import (v0.237.0, research #20): the panel header shows
the picked job, its present/missing passes and fps before anything
is built, and **Build Everything** runs the whole static setup in
one click — passes/plate, camera, ground, the five-light rig and
both practical lamps, plus the EXR compositor when the job carries
a multi-layer EXR (an EXR-only job builds the compositor alone).
Validation runs before any destructive rebuild: passes are loaded
before the old AMVFX_PBR group is replaced, so a job with no
loadable passes leaves the previous plate untouched. Animation
(paths, arcs, dimmer fades) and the depth-layer stage stay on
their own buttons — they replace or animate the static rig rather
than complete it.

Export pieces import (v0.307.0, WIP - experimental, may not
work yet): the panel's Export section picks the folder Export
layers wrote in the AMVFX Workspace timeline, summarises its
pieces (groups, chain vs guides, fps, frame range) and imports
it directly as a VSE stack or compositor chain in a new scene
-- chain pieces enabled bottom-to-top with blend/opacity,
composite/graded/pass/clean-plate pieces as muted guides
below, timing from each layer window intersected with the
export range. Re-import builds a sibling scene; existing
scenes/strips are never clobbered. Panel sections follow the
desktop mode order at host scale (Generate / Relight / Stage /
Color / Timeline / Export).

Visibility/feedback (v0.311.0): the panel is a parent
(AMVFX_PT_workspace -- a new bl_idname, resetting any persisted
collapsed state from the old monolith) with Generate/Relight/
Stage/Color/Timeline/Export subpanels (Generate and Export
open, the rest closed by default), version + loaded path in the
header, and the last operator result kept at the top of
Generate. Builders reveal where they landed: VSE/compositor
builds switch to the Video Editing/Compositing workspace (or
convert the largest 3D Viewport area when the file has no such
workspace), the plate is selected/framed in Material Preview
with an untouched default Cube intersecting it hidden (never
deleted, named in the result), and empty folder fields are
named with a folder picker on click.

Install (Blender 4.2+/5.x, incl. 5.2.2 LTS): Edit > Preferences >
Add-ons > Install from Disk... -> AMVFX_Blender_Extension.zip
(the extension build with blender_manifest.toml at the zip root),
then tick "AMVFX Blender Export" to enable it. Older Blender:
AMVFX_Blender_Export.zip (legacy add-on layout). Then look for the
"AMVFX" tab in the 3D Viewport sidebar (N).
"""

import json
import os

try:
    import bpy
    from bpy.props import (BoolProperty, EnumProperty, FloatProperty,
                           IntProperty, PointerProperty,
                           StringProperty)
    from bpy.types import Operator, Panel, PropertyGroup
except ImportError:  # outside Blender: pure plan helpers only
    bpy = None

    def _no_bpy_prop(*args, **kwargs):
        return None

    BoolProperty = EnumProperty = FloatProperty = _no_bpy_prop
    IntProperty = PointerProperty = StringProperty = _no_bpy_prop

    class Operator:
        pass

    class Panel:
        pass

    class PropertyGroup:
        pass

_persistent = bpy.app.handlers.persistent if bpy is not None \
    else (lambda fn: fn)

bl_info = {
    "name": "AMVFX Blender Export",
    "author": "AMVFX",
    "version": (0, 318, 0),
    "blender": (3, 6, 0),  # legacy floor; extension manifest requires 4.2+    "location": "3D Viewport > Sidebar > AMVFX",
    "description": "Build a relightable PBR plate (with optional Z-depth "
                   "displacement) from an AMVFX job folder, plus a camera "
                   "matched to the plate, a ground plane, a depth-layer "
                   "parallax stage, a key light with a direction arrow, "
                   "a motion path for planning moves and light "
                   "direction, animating the camera along that path, "
                   "a subject path for planning the subject's move "
                   "against the camera's, with the subject animated "
                   "along that path, and the key light animated along "
                   "an arc of its own, so the light sweeps across the "
                   "subject while the camera and subject move, and a "
                   "fill light on the opposite side — the second half "
                   "of the three-point rig — animated along an arc of "
                   "its own the other way, so the two lights move "
                   "against each other, and a back/rim light behind "
                   "the subject — the third light of the rig — "
                   "animated along an arc of its own the same way as "
                   "the key, so the edge light stays on the key side, "
                   "and a background light low in front of the plate — "
                   "the fourth light of the four-point rig, a wash "
                   "aimed at the backdrop — animated along an arc of "
                   "its own the other way to the key, so the backdrop "
                   "wash travels against the key, and a second "
                   "background wash from the other side of the stage "
                   "— behind the plate, the same strength as the "
                   "first — animated along an arc of its own the "
                   "other way to the first wash, so the two washes "
                   "cross each other, and a visible "
                   "practical lamp standing on the ground plane in "
                   "front of the plate — a lamp the camera can see, "
                   "with a gelled Point light inside its shade "
                   "(warm tungsten by default) — so "
                   "the backdrop wash has a source in frame, and "
                   "the lamp animated along a floor arc of its own "
                   "with the wash, so the visible source travels "
                   "with the light it motivates, and a gel colour "
                   "on each background wash — the Sun and its "
                   "direction arrow take the same gel — so the "
                   "colour-split background is planned, not fixed, "
                   "and a second practical lamp standing on the "
                   "ground plane behind the plate — the same lamp, "
                   "built twice — so the back wash has a visible "
                   "source in frame too, and the two lamps straddle "
                   "the plate the way the two washes straddle the "
                   "backdrop, and a gel colour on each practical "
                   "lamp — the bulb and its Point light take the "
                   "same gel, warm tungsten by default — so the two "
                   "lamps can sit at opposite colour temperatures, "
                   "and a one-step Build Everything that validates "
                   "the job (panel header: job, present/missing "
                   "passes, fps) then builds plate, camera, ground, "
                   "the five-light rig, both lamps and the EXR "
                   "compositor as applicable.",
    "category": "Material",
}

AMVFX_VERSION = ".".join(
    str(part) for part in bl_info["version"])

CAM_NAME = "AMVFX_Camera"
GROUND_NAME = "AMVFX_Ground"
GROUND_MAT_NAME = "AMVFX_Ground"
KEY_LIGHT_NAME = "AMVFX_KeyLight"
ARROW_NAME = "AMVFX_LightArrow"
ARROW_MAT_NAME = "AMVFX_LightArrow"
FILL_LIGHT_NAME = "AMVFX_FillLight"
FILL_ARROW_NAME = "AMVFX_FillArrow"
FILL_ARROW_MAT_NAME = "AMVFX_FillArrow"
RIM_LIGHT_NAME = "AMVFX_RimLight"
RIM_ARROW_NAME = "AMVFX_RimArrow"
RIM_ARROW_MAT_NAME = "AMVFX_RimArrow"
LAYER_PREFIX = "AMVFX_Layer"
LAYER_MAT_PREFIX = "AMVFX_LayerMat"
PATH_NAME = "AMVFX_MotionPath"
PATH_EMPTY_PREFIX = "AMVFX_Path"
SUBJECT_PATH_NAME = "AMVFX_SubjectPath"
SUBJECT_EMPTY_PREFIX = "AMVFX_Subject"
SUBJECT_FOLLOW_CONSTRAINT_NAME = "AMVFX_FollowPath"
LIGHT_PATH_NAME = "AMVFX_LightPath"
LIGHT_ARC_EMPTY_PREFIX = "AMVFX_LightArc"
FILL_PATH_NAME = "AMVFX_FillPath"
FILL_ARC_EMPTY_PREFIX = "AMVFX_FillArc"
RIM_PATH_NAME = "AMVFX_RimPath"
RIM_ARC_EMPTY_PREFIX = "AMVFX_RimArc"
BG_LIGHT_NAME = "AMVFX_BgLight"
BG_ARROW_NAME = "AMVFX_BgArrow"
BG_ARROW_MAT_NAME = "AMVFX_BgArrow"
BG_PATH_NAME = "AMVFX_BgPath"
BG_ARC_EMPTY_PREFIX = "AMVFX_BgArc"
BG2_LIGHT_NAME = "AMVFX_BgLight2"
BG2_ARROW_NAME = "AMVFX_Bg2Arrow"
BG2_ARROW_MAT_NAME = "AMVFX_Bg2Arrow"
BG2_PATH_NAME = "AMVFX_Bg2Path"
BG2_ARC_EMPTY_PREFIX = "AMVFX_Bg2Arc"

# Gel colours for the scene-planning lights (amvfx/wash_gel.py is the
# canonical table; this is the add-on's standalone copy — the add-on
# ships as its own zip, so it cannot import the amvfx package.
# tests/test_wash_gel.py pins the two tables equal, so they cannot
# drift). Linear RGB planning colours, NOT measured gel spectra: a
# real gel is a spectral curve, not one RGB triple. The wash defaults
# reproduce the washes as they already looked — the first wash's
# arrow was green, the second wash's was magenta — so the default
# look of the backdrop is unchanged, except the Suns now carry the
# colour their arrows already showed. The key/fill/rim defaults do
# NOT reproduce the old look, on purpose: the three Suns were plain
# white before gels, and the warm-key / cool-fill / warm-rim split
# is the feature — a pale warm key (kept light so skin tones stay
# believable), a pale cool fill, a warm orange rim. The lamp gels
# (v0.24.0) are different in kind: a gel on a lamp is a different
# bulb, not a sheet in front of one, and "tungsten" is the warm bulb
# the lamps already had — so both lamps default to tungsten and the
# default look of the lamps is unchanged. "None (white)" on any gel
# gives back the plain white light that light threw before gels.
GEL_RGB = {
    "none": (1.0, 1.0, 1.0),
    "green": (0.30, 0.85, 0.40),
    "magenta": (0.95, 0.35, 0.75),
    "blue": (0.15, 0.35, 1.00),
    "orange": (1.00, 0.55, 0.15),
    "red": (1.00, 0.12, 0.08),
    "teal": (0.10, 0.75, 0.85),
    "purple": (0.55, 0.25, 1.00),
    "warm": (1.00, 0.80, 0.55),
    "cool": (0.65, 0.82, 1.00),
    "tungsten": (1.00, 0.65, 0.35),
}
GEL_ITEMS = [
    ("none", "None (white)", "No gel — plain white light"),
    ("green", "Green", "Green gel on the wash"),
    ("magenta", "Magenta", "Magenta gel on the wash"),
    ("blue", "Blue", "Blue gel on the wash"),
    ("orange", "Orange", "Warm orange gel on the wash"),
    ("red", "Red", "Primary red gel on the wash"),
    ("teal", "Teal", "Teal gel on the wash"),
    ("purple", "Purple", "Purple gel on the wash"),
    ("warm", "Warm (pale CTO)", "Pale warm gel on the light"),
    ("cool", "Cool (pale CTB)", "Pale cool gel on the light"),
    ("tungsten", "Warm tungsten (~2700 K)",
     "Warm tungsten bulb — the practical lamps' default gel"),
]
GEL_LABEL = {item[0]: item[1] for item in GEL_ITEMS}
# Named lighting presets (roadmap camera-rig track, v0.21.0): one
# click sets all five lights' azimuth, elevation, strength and gel,
# plus both practical lamps' gel and strength (v0.25.0 — a preset
# that sets a look sets the whole look, lamps included, so the
# visible sources match the washes they motivate; the lamps'
# positions are never touched), so an editor starts from a known
# look instead of dialling each light by hand. The values are the
# panel's own values (azimuth 0-360, elevation 5-89, strength
# 0.1-10, a gel id from GEL_RGB; lamp strength 0.05-22.0 W), so a
# preset can never hand the panel a value it would refuse.
# The table is a standalone copy of amvfx/lighting_presets.py —
# tests/test_lighting_presets.py pins the two equal so they cannot
# drift. Interview is the panel's own defaults, named; Music video
# is the same geometry with saturated complementary gels and a
# strong magenta rim; Noir is low-key 15:1 — a steep hard white key,
# almost no fill, a strong rim, and the washes dropped so the
# backdrop falls into darkness — with the lamps dropped to a dim
# warm bulb, the one pool of light the noir guides name. See
# docs/depth-3d-lighting-guide.md for the guides behind each look.
PRESETS = {
    "interview": {
        "label": "Interview",
        "key": (315.0, 45.0, 3.0, "warm"),
        "fill": (45.0, 30.0, 1.5, "cool"),
        "rim": (225.0, 45.0, 1.5, "orange"),
        "bg": (0.0, 20.0, 1.0, "green"),
        "bg2": (180.0, 20.0, 1.0, "magenta"),
        "lamp": ("tungsten", 2.0),
        "lamp2": ("tungsten", 2.0),
    },
    "music_video": {
        "label": "Music video",
        "key": (315.0, 45.0, 3.0, "orange"),
        "fill": (45.0, 30.0, 1.0, "blue"),
        "rim": (225.0, 45.0, 2.5, "magenta"),
        "bg": (0.0, 20.0, 1.5, "green"),
        "bg2": (180.0, 20.0, 1.5, "magenta"),
        "lamp": ("warm", 2.0),
        "lamp2": ("magenta", 2.0),
    },
    "noir": {
        "label": "Noir",
        "key": (300.0, 60.0, 3.0, "none"),
        "fill": (45.0, 30.0, 0.2, "none"),
        "rim": (225.0, 45.0, 2.5, "none"),
        "bg": (0.0, 20.0, 0.3, "none"),
        "bg2": (180.0, 20.0, 0.3, "none"),
        "lamp": ("warm", 0.5),
        "lamp2": ("warm", 0.5),
    },
}
PRESET_ITEMS = [
    ("interview", "Interview",
     "The classic three-point interview — soft 2:1 key:fill, warm "
     "key, cool fill, even green + magenta washes"),
    ("music_video", "Music video",
     "Saturated complementary gels, a strong magenta rim, colour "
     "washes at full strength"),
    ("noir", "Noir",
     "Low-key 15:1 — a steep hard white key, almost no fill, a "
     "strong rim, and the backdrop dropped into darkness"),
]
# Rig master dimmer (roadmap camera-rig track, v0.26.0): one
# exposure slider scaling all five Suns and both practical lamps'
# Point lights by the same factor, so the ratios an editor dialled
# in (2:1 key:fill, the even wash pair, a preset's 15:1 noir)
# survive the ride and gels/positions are untouched. This is the
# lighting-console grand master (one fader scaling every fixture's
# intensity proportionally; 1.0 = as built, 0 = blackout without
# changing any programmed level), widened to 2.0 so the rig can
# also be ridden up against a brighter grade. The dimmer is a
# multiplier on top of the panel strengths, never a rewrite of
# them, and a preset never touches it (a grand master is not
# stored in a cue). Standalone copy of amvfx/master_dimmer.py --
# tests/test_master_dimmer.py pins the constants equal.
MASTER_DIMMER_MIN = 0.0
MASTER_DIMMER_MAX = 2.0
MASTER_DIMMER_DEFAULT = 1.0
BULB_EMISSION = 5.0
# Animated fade (v0.40.0): two keyframes on the dimmer itself.
DIMMER_FADE_EASINGS = ("linear", "smooth")
DIMMER_FADE_DEFAULT_FRAMES = 48
DIMMER_FADE_DEFAULT_FROM = 0.0
DIMMER_FADE_DEFAULT_TO = 1.0
# Fade-in/hold/fade-out envelope (v0.41.0): four keyframes, three
# when the hold is 0. Standalone copy of the master_dimmer constants.
DIMMER_ENVELOPE_DEFAULT_FADE_IN_FRAMES = 48
DIMMER_ENVELOPE_DEFAULT_HOLD_FRAMES = 96
DIMMER_ENVELOPE_DEFAULT_FADE_OUT_FRAMES = 48
DIMMER_ENVELOPE_DEFAULT_FLOOR = 0.0
DIMMER_ENVELOPE_DEFAULT_PEAK = 1.0


def _scaled_energy(base_strength, dimmer):
    """One rig light's energy under the master dimmer."""
    dimmer = max(MASTER_DIMMER_MIN,
                 min(MASTER_DIMMER_MAX, float(dimmer)))
    return float(base_strength) * dimmer


PRACTICAL_NAME = "AMVFX_Practical"
PRACTICAL_BASE_NAME = "AMVFX_Practical_Base"
PRACTICAL_STAND_NAME = "AMVFX_Practical_Stand"
PRACTICAL_SHADE_NAME = "AMVFX_Practical_Shade"
PRACTICAL_BULB_NAME = "AMVFX_Practical_Bulb"
PRACTICAL_LIGHT_NAME = "AMVFX_PracticalLight"
PRACTICAL_GLOW_MAT_NAME = "AMVFX_PracticalGlow"
PRACTICAL2_GLOW_MAT_NAME = "AMVFX_Practical2Glow"
PRACTICAL_SHADE_MAT_NAME = "AMVFX_PracticalShade"
PRACTICAL_METAL_MAT_NAME = "AMVFX_PracticalMetal"
PRACTICAL_PATH_NAME = "AMVFX_PracticalPath"
PRACTICAL_ARC_EMPTY_PREFIX = "AMVFX_PracticalArc"
PRACTICAL2_NAME = "AMVFX_Practical2"
PRACTICAL2_BASE_NAME = "AMVFX_Practical2_Base"
PRACTICAL2_STAND_NAME = "AMVFX_Practical2_Stand"
PRACTICAL2_SHADE_NAME = "AMVFX_Practical2_Shade"
PRACTICAL2_BULB_NAME = "AMVFX_Practical2_Bulb"
PRACTICAL2_LIGHT_NAME = "AMVFX_Practical2Light"
PRACTICAL2_PATH_NAME = "AMVFX_Practical2Path"
PRACTICAL2_ARC_EMPTY_PREFIX = "AMVFX_Practical2Arc"
TARGET_NAME = "AMVFX_PlateTarget"
FOLLOW_CONSTRAINT_NAME = "AMVFX_FollowPath"
AIM_CONSTRAINT_NAME = "AMVFX_AimPlate"
GROUP_NAME = "AMVFX_PBR"
MAT_NAME = "AMVFX_Plate"
OBJ_NAME = "AMVFX_Plate"
EXR_NODE_NAME = "AMVFX_EXR_Passes"
EXR_VIEWER_NAME = "AMVFX_EXR_Viewer"
EXR_OUTPUT_NAME = "AMVFX_EXR_Composite"

# pass name -> (colorspace, label)
PASS_STYLE = {
    "source": ("sRGB", "Source (original plate)"),
    "relit": ("sRGB", "Relit"),
    "basecolor": ("sRGB", "Base Color"),
    "roughness": ("Non-Color", "Roughness"),
    "metallic": ("Non-Color", "Metallic"),
    "specular": ("Non-Color", "Specular F0"),
    "normal": ("Non-Color", "Normal"),
    "alpha": ("Non-Color", "Alpha"),
    "ao": ("Non-Color", "AO"),
    "depth": ("Non-Color", "Depth (Z)"),
}
VIDEO_EXTS = (".mp4", ".mov", ".mkv", ".webm")
# Sequence formats the Output Module can write (amvfx/io_utils.py
# IMAGE_FORMATS: png/jpeg/tiff -> .png/.jpg/.tif; the long spellings
# are accepted too so a hand-renamed sequence still loads). The
# add-on ships standalone and cannot import amvfx, so this table is
# duplicated here and pinned to the engine's by
# tests/test_blender_job_formats.py.
SEQUENCE_FORMAT_EXTS = {"png": ".png", "jpeg": ".jpg", "tiff": ".tif"}
SEQUENCE_EXTS = (".png", ".jpg", ".jpeg", ".tif", ".tiff")
# Long/short spellings a hand-written manifest may use for the same
# declared format (AE's amvfxSeqExt accepts these too).
SEQUENCE_FORMAT_ALIASES = {"jpg": "jpeg", "tif": "tiff"}
# Every pass the plate builder can load, in node order. "relit" is
# declared by relight_settings.json, not manifest["passes"], so it
# is attempted alongside the declared passes (see build_group).
BUILD_PASSES = ("source", "relit", "basecolor", "roughness",
                "metallic", "specular", "normal", "alpha", "ao",
                "depth")
# Effective-fps ceiling, mirroring amvfx/pipeline.py manifest_fps:
# an absurd manifest rate is capped, never trusted as-is.
MAX_MANIFEST_FPS = 240.0


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------

def _natural_key(name):
    """Sort key where frame_9999 precedes frame_10000 (plain string
    sort puts frame_10000 first, so a >9999-frame sequence loaded
    starting at the wrong frame)."""
    parts, num = [], ""
    for ch in name:
        if ch.isdigit():
            num += ch
        else:
            if num:
                parts.append((1, int(num), ""))
                num = ""
            parts.append((0, 0, ch.lower()))
    if num:
        parts.append((1, int(num), ""))
    return parts


def _job_manifest(job):
    """The job's manifest.json as a dict; {} when absent/corrupt/not
    a dict, so a damaged manifest degrades to filesystem detection
    instead of crashing the operator."""
    try:
        with open(os.path.join(job, "manifest.json")) as f:
            manifest = json.load(f)
    except Exception:
        return {}
    return manifest if isinstance(manifest, dict) else {}


def _manifest_frames(manifest):
    frames = manifest.get("frames")
    if isinstance(frames, bool) or not isinstance(frames, int):
        return 1
    return max(1, frames)


def _manifest_passes(manifest):
    passes = manifest.get("passes")
    if not isinstance(passes, list):
        return []
    return [p for p in passes if p in PASS_STYLE]


def _manifest_exports(manifest):
    exports = manifest.get("exports")
    return exports if isinstance(exports, dict) else {}


def _read_json_dict(path):
    """A JSON file as a dict; {} when absent/corrupt/not a dict."""
    try:
        with open(path) as f:
            data = json.load(f)
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def _relight_record(job):
    """relight_settings.json as a dict ({} when absent/corrupt).

    The relit pass is declared here, not in manifest["passes"]:
    output_mode sequence|video plus image_format/video_container
    name the exact output a relight render published.
    """
    return _read_json_dict(os.path.join(job, "relight_settings.json"))


def _declared_mode(manifest):
    """The manifest's declared output mode, or "" when undeclared.

    Only sequence|video|exr are declarations; anything else (an old
    manifest with no output_mode, a bogus value) is legacy, where
    the filesystem scan decides — mirroring AE/Resolve/host_layout.
    """
    mode = str(_manifest_exports(manifest or {}).get(
        "output_mode") or "").lower()
    return mode if mode in ("sequence", "video", "exr") else ""


def _declared_sequence_ext(exports):
    """Declared sequence extension, or None when undeclared."""
    fmt = str(exports.get("image_format") or "").lower()
    fmt = SEQUENCE_FORMAT_ALIASES.get(fmt, fmt)
    return SEQUENCE_FORMAT_EXTS.get(fmt)


def _declared_video_container(exports):
    """Declared movie extension (".mov"), or None when undeclared."""
    container = str(exports.get("video_container") or "").lower()
    ext = "." + container
    return ext if ext in VIDEO_EXTS else None


def _declared_video_files(exports):
    """exports.video_files as a list ([] when absent/not a list)."""
    files = exports.get("video_files")
    return files if isinstance(files, list) else []


def _sequence_files_in(job, pass_name, ext=None):
    """Sequence frame files for a pass, in frame order.

    ``ext`` restricts to that one extension (the declared format);
    without it the format with the most frames wins, so a stale
    .png left beside a fresh .jpg sequence does not split the
    sequence Blender loads (legacy scan only).
    """
    d = os.path.join(job, pass_name)
    if not os.path.isdir(d):
        return []
    by_ext = {}
    for f in os.listdir(d):
        file_ext = os.path.splitext(f)[1].lower()
        if file_ext in SEQUENCE_EXTS:
            by_ext.setdefault(file_ext, []).append(f)
    if ext is not None:
        names = by_ext.get(ext, [])
    elif by_ext:
        chosen = max(SEQUENCE_EXTS,
                     key=lambda e: (len(by_ext.get(e, ())),
                                    -SEQUENCE_EXTS.index(e)))
        names = by_ext[chosen]
    else:
        names = []
    return [os.path.join(d, f)
            for f in sorted(names, key=_natural_key)]


def _movie_file(job, filename):
    path = os.path.join(job, filename)
    return path if os.path.isfile(path) else None


def _pass_files(job, pass_name, manifest=None):
    """Sequence frame files for a pass, manifest-exclusive.

    A declared mode/format is the only sequence that may load: a
    sequence job loads its declared image_format (PNG when the
    manifest names none, as in AE/host_layout) and nothing else, a
    video/EXR job loads no per-pass sequence at all, and a declared
    format/container without a mode still excludes the other kind.
    The most-frames filesystem scan is legacy/no-declaration only,
    so stale frames from an earlier export never substitute for a
    declared sequence that is missing. "relit" follows
    relight_settings.json the same way.
    """
    if pass_name == "relit":
        record = _relight_record(job)
        rmode = str(record.get("output_mode") or "").lower()
        if rmode == "video":
            return []
        if rmode == "sequence":
            ext = _declared_sequence_ext(record) or ".png"
            return _sequence_files_in(job, "relit", ext)
        return _sequence_files_in(job, "relit")
    manifest = manifest if manifest is not None else _job_manifest(job)
    exports = _manifest_exports(manifest)
    mode = _declared_mode(manifest)
    if mode in ("video", "exr"):
        return []
    if mode == "sequence":
        ext = _declared_sequence_ext(exports) or ".png"
        return _sequence_files_in(job, pass_name, ext)
    declared_ext = _declared_sequence_ext(exports)
    if declared_ext is not None:
        return _sequence_files_in(job, pass_name, declared_ext)
    if _declared_video_files(exports) or \
            _declared_video_container(exports) is not None:
        return []  # a movie was declared; sequences are stale here
    return _sequence_files_in(job, pass_name)


def _pass_movie(job, pass_name, manifest=None):
    """The per-pass movie file for a pass, or None, manifest-exclusive.

    A video job loads only its declared file: exports.video_files
    names the exact container (ProRes .mov, VP9 .webm/.mkv, H.264
    .mp4; only plain filenames inside the job folder are trusted),
    else the declared video_container, else — video declared with
    neither file nor container — any container, which is still the
    declared mode. A sequence/EXR job loads no movie at all, however
    the prefer-movies toggle is set, and a declared-but-missing
    movie is never replaced by a stale container or sequence.
    "relit" follows relight_settings.json the same way. The
    any-container scan is legacy/no-declaration only.
    """
    if pass_name == "relit":
        record = _relight_record(job)
        rmode = str(record.get("output_mode") or "").lower()
        if rmode == "sequence":
            return None
        if rmode == "video":
            ext = _declared_video_container(record)
            return _movie_file(job, "relit" + ext) if ext else None
        for ext in VIDEO_EXTS:
            path = _movie_file(job, "relit" + ext)
            if path:
                return path
        return None
    manifest = manifest if manifest is not None else _job_manifest(job)
    exports = _manifest_exports(manifest)
    mode = _declared_mode(manifest)
    if mode in ("sequence", "exr"):
        return None
    declared_files = _declared_video_files(exports)
    if declared_files:
        for name in declared_files:
            if not isinstance(name, str):
                continue
            if os.path.basename(name) != name:
                continue  # traversal: never leaves the job folder
            stem, ext = os.path.splitext(name)
            if stem == pass_name and ext.lower() in VIDEO_EXTS:
                return _movie_file(job, name)
        return None  # declared list has no usable file for this pass
    declared_ext = _declared_video_container(exports)
    if declared_ext is not None:
        return _movie_file(job, pass_name + declared_ext)
    if mode != "video" and \
            _declared_sequence_ext(exports) is not None:
        return None  # a sequence was declared; movies are stale here
    for ext in VIDEO_EXTS:
        path = _movie_file(job, pass_name + ext)
        if path:
            return path
    return None


def _pass_present(job, pass_name, manifest=None):
    """True when the pass's declared (or legacy-scanned) output exists."""
    return bool(_pass_files(job, pass_name, manifest)) or \
        _pass_movie(job, pass_name, manifest) is not None


def _declared_pass_description(job, pass_name, manifest=None):
    """What the manifest/record declares for a pass, for messages."""
    if pass_name == "relit":
        record = _relight_record(job)
        rmode = str(record.get("output_mode") or "").lower()
        if rmode == "sequence":
            ext = _declared_sequence_ext(record) or ".png"
            return f"relit/ ({ext[1:]} sequence)"
        if rmode == "video":
            ext = _declared_video_container(record)
            return "relit" + (ext or ".<container>")
        return "relit/ sequence or relit movie"
    manifest = manifest if manifest is not None else _job_manifest(job)
    exports = _manifest_exports(manifest)
    mode = _declared_mode(manifest)
    if mode == "sequence":
        ext = _declared_sequence_ext(exports) or ".png"
        return f"{pass_name}/ ({ext[1:]} sequence)"
    if mode == "video":
        for name in _declared_video_files(exports):
            if isinstance(name, str) and \
                    os.path.splitext(name)[0] == pass_name:
                return name
        ext = _declared_video_container(exports)
        return pass_name + (ext or ".<container>")
    if mode == "exr":
        return f"{pass_name} (EXR layer)"
    return pass_name


def _missing_declared_passes(job, manifest=None):
    """Declared passes whose declared output is missing on disk.

    Named, never substituted: the caller reports these instead of
    quietly building from stale other-mode files. EXR-mode passes
    live as layers, so they are missing only when the EXR sequence
    itself is absent. A relit declared by relight_settings.json is
    included; a legacy relit that simply is not there is not.
    """
    manifest = manifest if manifest is not None else _job_manifest(job)
    missing = []
    declared = _manifest_passes(manifest)
    if _declared_mode(manifest) == "exr":
        exr_dir = os.path.join(job, "exr")
        has_exr = os.path.isdir(exr_dir) and any(
            f.lower().endswith(".exr") for f in os.listdir(exr_dir))
        if not has_exr:
            missing.extend(p for p in declared if p != "relit")
            if not declared:
                missing.append("exr")
    else:
        for pass_name in declared:
            if pass_name == "relit":
                continue  # judged by its own record below
            if not _pass_present(job, pass_name, manifest):
                missing.append(pass_name)
    record = _relight_record(job)
    rmode = str(record.get("output_mode") or "").lower()
    if rmode in ("sequence", "video") and \
            not _pass_present(job, "relit", manifest):
        missing.append("relit")
    return missing


def _missing_declared_suffix(job, manifest=None):
    """' (missing declared pass(es): alpha (jpg sequence) — ...)'."""
    manifest = manifest if manifest is not None else _job_manifest(job)
    missing = _missing_declared_passes(job, manifest)
    if not missing:
        return ""
    named = ", ".join(
        _declared_pass_description(job, name, manifest)
        if name != "exr" else "exr/ (.exr sequence)"
        for name in missing)
    return (f" (missing declared pass(es): {named} — re-export "
            "the job; stale other-mode files were not substituted)")


def _manifest_fps(manifest):
    """Effective playback fps declared by the manifest, or None.

    Mirrors amvfx/pipeline.py manifest_fps: exports.fps, else the
    request fingerprint's export_fps (pre-v0.185.0 jobs recorded
    the source rate in fps), else manifest.fps. Bool/NaN/inf/
    non-positive values are skipped and the rate is capped at
    MAX_MANIFEST_FPS. None means undeclared — the scene rate is
    then left alone rather than invented.
    """
    if not isinstance(manifest, dict):
        return None
    exports = _manifest_exports(manifest)
    request = manifest.get("request")
    request = request if isinstance(request, dict) else {}
    for candidate in (exports.get("fps"),
                      request.get("export_fps"),
                      manifest.get("fps")):
        if isinstance(candidate, bool) or \
                not isinstance(candidate, (int, float)):
            continue
        fps = float(candidate)
        if fps > 0 and fps == fps and fps not in (float("inf"),):
            return min(fps, MAX_MANIFEST_FPS)
    return None


def _scene_fps_pair(effective_fps):
    """(render.fps, render.fps_base) for an effective rate.

    Blender stores the rate as fps / fps_base with fps an int, so
    23.976 becomes 24 / 1.001 and 12.5 becomes 12 / 0.96 — the
    effective rate is preserved instead of rounded to 24/12.
    """
    fps = max(1, min(int(round(effective_fps)),
                     int(MAX_MANIFEST_FPS)))
    return fps, fps / float(effective_fps)


def _apply_scene_timing(scene, manifest, frame_count):
    """Set scene fps (when declared) + frame range from the job.

    Returns the effective fps applied, or None when the manifest
    declares none (the user's scene rate is left untouched; the
    frame range still follows the job). Guarded attribute access
    so a partial scene object degrades instead of crashing.
    """
    frames = max(1, int(frame_count))
    fps = _manifest_fps(manifest)
    if fps is not None:
        render = getattr(scene, "render", None)
        if render is not None:
            fps_int, fps_base = _scene_fps_pair(fps)
            try:
                render.fps = fps_int
                render.fps_base = fps_base
            except Exception:
                pass
    for attr, value in (("frame_start", 1),
                        ("frame_end", frames),
                        ("frame_current", 1)):
        try:
            setattr(scene, attr, value)
        except Exception:
            pass
    return fps


def _job_is_exr_only(job, manifest=None):
    """True when the job's passes exist only as multi-layer EXR
    layers. A shader Image Texture cannot pick a named layer out of
    a multi-layer EXR, so the plate/camera/stage builders must say
    so plainly instead of building an empty plate that claims the
    manifest's passes."""
    manifest = manifest if manifest is not None else _job_manifest(job)
    exports = _manifest_exports(manifest)
    exr_dir = os.path.join(job, "exr")
    has_exr = os.path.isdir(exr_dir) and any(
        f.lower().endswith(".exr") for f in os.listdir(exr_dir))
    if not has_exr:
        return False
    if exports.get("output_mode") == "exr":
        return True
    # No declared mode (older/hand-made job): EXR-only when neither a
    # sequence nor a movie exists for the source pass.
    return not _pass_files(job, "source", manifest) and \
        not _pass_movie(job, "source", manifest)


EXR_ONLY_MESSAGE = (
    "This job's passes are multi-layer EXR only, and a shader image "
    "texture cannot pick a named pass layer out of one. Re-export "
    "the job as an image sequence or per-pass movies (Generate tab "
    "Output Module), or use the EXR in the Compositor, where layers "
    "can be selected.")


def _exr_files(job):
    """Multi-layer EXR frame files in <job>/exr, in frame order."""
    exr_dir = os.path.join(job, "exr")
    if not os.path.isdir(exr_dir):
        return []
    return [os.path.join(exr_dir, f) for f in sorted(
        (f for f in os.listdir(exr_dir)
         if f.lower().endswith(".exr")), key=_natural_key)]


def _job_status(job):
    """Panel-header status for a job folder (bpy-free).

    {'job_dir', 'name', 'exists', 'present', 'missing', 'fps',
    'frames', 'mode', 'has_exr', 'exr_only'} — present/missing are
    pass names in BUILD_PASSES order, judged manifest-exclusively
    exactly as the builders judge them (a stale other-mode file
    never counts as present, a declared-but-missing pass is named).
    fps is the manifest's effective rate or None (never invented).
    """
    job = str(job or "")
    status = {"job_dir": job,
              "name": os.path.basename(os.path.normpath(job))
              if job else "",
              "exists": bool(job) and os.path.isdir(job),
              "present": [], "missing": [], "fps": None,
              "frames": 1, "mode": "", "has_exr": False,
              "exr_only": False}
    if not status["exists"]:
        return status
    manifest = _job_manifest(job)
    declared = _manifest_passes(manifest)
    status["mode"] = _declared_mode(manifest)
    status["fps"] = _manifest_fps(manifest)
    status["has_exr"] = bool(_exr_files(job))
    status["exr_only"] = _job_is_exr_only(job, manifest)
    status["missing"] = _missing_declared_passes(job, manifest)
    if status["mode"] == "exr":
        # relit is declared by relight_settings.json, not the
        # manifest pass list — it is judged by its own record below.
        present = [name for name in declared
                   if name != "relit"
                   and name not in status["missing"]]
    else:
        candidates = declared or list(BUILD_PASSES)
        present = [name for name in candidates
                   if _pass_present(job, name, manifest)]
    if "relit" not in present and \
            _pass_present(job, "relit", manifest):
        present.append("relit")
    status["present"] = [name for name in BUILD_PASSES
                         if name in present]
    frames = _manifest_frames(manifest)
    if frames <= 1:
        for name in status["present"]:
            frames = max(frames,
                         len(_pass_files(job, name, manifest)))
        if status["has_exr"]:
            frames = max(frames, len(_exr_files(job)))
    status["frames"] = frames
    return status


def _status_header_lines(status):
    """The panel status header as text lines (pure formatting)."""
    if not status.get("job_dir"):
        return ["Job: none picked yet",
                "Passes: pick a job folder to see what is there"]
    if not status.get("exists"):
        return [f"Job: {status.get('name') or status['job_dir']} "
                "(folder not found)"]
    lines = [f"Job: {status['name']}"]
    present = status.get("present") or []
    lines.append("Passes present: "
                 + (", ".join(present) if present else "none"))
    missing = status.get("missing") or []
    lines.append("Missing: "
                 + (", ".join(missing) if missing else "none"))
    fps = status.get("fps")
    fps_text = f"{fps:g} fps" if fps is not None else "fps not declared"
    lines.append(f"{fps_text} · {status.get('frames', 1)} frame(s)")
    if status.get("exr_only"):
        lines.append("EXR-only job: Build Everything adds the "
                     "compositor (no plate)")
    elif status.get("has_exr"):
        lines.append("Multi-layer EXR present: compositor step "
                     "included")
    return lines


# Build Everything steps, in build order. Animation and the
# depth-layer stage are deliberately absent: they replace/animate
# the static rig instead of completing it.
BUILD_EVERYTHING_STEPS = (
    "plate", "camera", "ground", "key_light", "fill_light",
    "rim_light", "background_light", "second_background_light",
    "practical_lamp", "practical2_lamp", "compositor")
_CAMERA_PASSES = ("source", "relit", "basecolor", "depth")


def _build_everything_plan(status):
    """Step ids Build Everything would run for a job status (pure).

    Validation lives here, before anything destructive: no job, or
    a job with no loadable passes and no EXR, plans nothing. An
    EXR-only job (or passes missing but an EXR companion present)
    plans the compositor alone. The camera step needs a plate
    image pass; the compositor step needs an EXR sequence.
    """
    if not status.get("exists"):
        return []
    if status.get("exr_only") or not status.get("present"):
        return ["compositor"] if status.get("has_exr") else []
    steps = ["plate"]
    if any(name in status["present"] for name in _CAMERA_PASSES):
        steps.append("camera")
    steps += ["ground", "key_light", "fill_light", "rim_light",
              "background_light", "second_background_light",
              "practical_lamp", "practical2_lamp"]
    if status.get("has_exr"):
        steps.append("compositor")
    return steps


def _load_pass_image(job, pass_name, frame_count, prefer_movie,
                     manifest=None):
    """Load a pass as a movie clip or image-sequence datablock.

    Manifest-exclusive via _pass_files/_pass_movie: a sequence job
    never loads a stale movie however ``prefer_movie`` is set, and
    a video job never loads a stale sequence. The toggle only
    breaks the tie for legacy/no-declared-mode jobs that carry
    both. A pass the manifest does not declare is not loaded from
    a stale folder either ("relit" is declared by its own record,
    so it is exempt from the manifest pass list).
    """
    manifest = manifest if manifest is not None else _job_manifest(job)
    declared = _manifest_passes(manifest)
    if declared and pass_name != "relit" and \
            pass_name not in declared:
        return None
    movie = _pass_movie(job, pass_name, manifest)
    files = _pass_files(job, pass_name, manifest)
    if movie and (prefer_movie or not files):
        img = bpy.data.images.load(movie)
        img.source = "MOVIE"
        return img
    if not files:
        return None
    img = bpy.data.images.load(files[0])
    if len(files) > 1:
        img.source = "SEQUENCE"
    return img


def _group_socket(ng, name, in_out, socket_type, default=None):
    """Create a node-group input/output socket (Blender 3.x and 4.x APIs)."""
    if hasattr(ng, "interface"):  # Blender 4.0+
        sock = ng.interface.new_socket(name=name, in_out=in_out,
                                       socket_type=socket_type)
        if default is not None:
            try:
                sock.default_value = default
            except Exception:
                pass
        return sock
    coll = ng.inputs if in_out == "INPUT" else ng.outputs
    sock = coll.new(socket_type, name)
    if default is not None:
        try:
            sock.default_value = default
        except Exception:
            pass
    return sock


def _set_displacement_method(mat, enabled):
    """Displacement method lives on Material in <=3.x and on
    Material.cycles in 4.x - set whichever exists."""
    value = "BOTH" if enabled else "BUMP"
    cycles = getattr(mat, "cycles", None)
    if cycles is not None and hasattr(cycles, "displacement_method"):
        try:
            cycles.displacement_method = value
            return
        except Exception:
            pass
    if hasattr(mat, "displacement_method"):
        try:
            mat.displacement_method = value
        except Exception:
            pass


def _find_group_node(mat):
    if not mat or not mat.use_nodes:
        return None
    for node in mat.node_tree.nodes:
        if node.type == "GROUP" and node.node_tree and \
                node.node_tree.name == GROUP_NAME:
            return node
    return None


def _sync_from_props(context):
    """Push the panel props into the built group node's inputs."""
    props = context.scene.amvfx
    mat = bpy.data.materials.get(MAT_NAME)
    gnode = _find_group_node(mat)
    if gnode:
        def set_in(name, value):
            sock = gnode.inputs.get(name)
            if sock:
                sock.default_value = value
        set_in("Z-Depth Enable", 1.0 if props.z_depth_enabled else 0.0)
        set_in("Z-Depth Strength", props.z_depth_strength)
        set_in("Z-Depth Midlevel", props.z_depth_midlevel)
        set_in("Normal Strength", props.normal_strength)
    if mat:
        _set_displacement_method(mat, props.z_depth_enabled)
    obj = bpy.data.objects.get(OBJ_NAME)
    if obj:
        mod = obj.modifiers.get("AMVFX_Subdiv")
        if mod:
            mod.levels = props.subdiv_levels
            mod.render_levels = props.subdiv_levels
            mod.show_viewport = props.z_depth_enabled
            mod.show_render = props.z_depth_enabled


def _on_zdepth_toggle(self, context):
    _sync_from_props(context)


def _on_prop_change(self, context):
    _sync_from_props(context)


def _apply_master_dimmer(context):
    """Push the master dimmer into every rig light already built.

    Energies are recomputed from the panel strengths (never scaled
    from the current energy), so riding the slider back to 1.0
    restores the exact rig and repeated moves cannot compound.
    Missing lights are skipped -- they take the dimmer when added.
    The bulb glow materials scale too, so a blacked-out rig does
    not leave two bulbs glowing at full.
    """
    props = context.scene.amvfx
    dimmer = props.master_dimmer
    for name, strength in (
            (KEY_LIGHT_NAME, props.light_strength),
            (FILL_LIGHT_NAME, props.fill_strength),
            (RIM_LIGHT_NAME, props.rim_strength),
            (BG_LIGHT_NAME, props.bg_strength),
            (BG2_LIGHT_NAME, props.bg2_strength),
            (PRACTICAL_LIGHT_NAME, props.practical_strength),
            (PRACTICAL2_LIGHT_NAME, props.practical2_strength)):
        light_data = bpy.data.lights.get(name)
        if light_data is not None:
            light_data.energy = _scaled_energy(strength, dimmer)
    for mat_name in (PRACTICAL_GLOW_MAT_NAME,
                     PRACTICAL2_GLOW_MAT_NAME):
        mat = bpy.data.materials.get(mat_name)
        if mat is not None and mat.use_nodes:
            bsdf = mat.node_tree.nodes.get("Principled BSDF")
            if bsdf is not None:
                strength_in = bsdf.inputs.get("Emission Strength")
                if strength_in is not None:
                    strength_in.default_value = \
                        BULB_EMISSION * max(
                            MASTER_DIMMER_MIN,
                            min(MASTER_DIMMER_MAX, float(dimmer)))


def _on_master_dimmer_change(self, context):
    _apply_master_dimmer(context)


def _dimmer_at_frame(frame, start, frames, from_dimmer, to_dimmer,
                     easing):
    """Standalone copy of master_dimmer.dimmer_at_frame (clamped)."""
    end = start + frames
    if frame <= start:
        return float(from_dimmer)
    if frame >= end:
        return float(to_dimmer)
    t = (frame - start) / float(frames)
    if easing == "smooth":
        t = t * t * (3.0 - 2.0 * t)
    return float(from_dimmer) + (float(to_dimmer)
                                 - float(from_dimmer)) * t


def _dimmer_envelope_keys(start, fade_in, hold, fade_out, floor, peak):
    """Standalone copy of master_dimmer.dimmer_envelope_keyframes."""
    peak_start = start + fade_in
    peak_end = peak_start + hold
    keys = [(start, float(floor)), (peak_start, float(peak))]
    if hold:
        keys.append((peak_end, float(peak)))
    keys.append((peak_end + fade_out, float(floor)))
    return keys


def _dimmer_envelope_at_frame(frame, start, fade_in, hold, fade_out,
                              floor, peak, easing):
    """Standalone copy of master_dimmer.dimmer_envelope_at_frame."""
    keys = _dimmer_envelope_keys(start, fade_in, hold, fade_out,
                                 floor, peak)
    if frame <= keys[0][0]:
        return keys[0][1]
    if frame >= keys[-1][0]:
        return keys[-1][1]
    for (f0, v0), (f1, v1) in zip(keys, keys[1:]):
        if f0 <= frame <= f1:
            if v0 == v1:
                return v0
            t = (frame - f0) / float(f1 - f0)
            if easing == "smooth":
                t = t * t * (3.0 - 2.0 * t)
            return v0 + (v1 - v0) * t
    return keys[-1][1]



def _action_fcurve_bags(anim_data):
    """[(fcurves_collection, fcurve)] for an AnimData, any Blender.

    Blender 4.4 slotted actions moved F-curves into per-slot
    channelbags on layer strips (``strip.channelbag(slot)`` is a
    METHOD, ``strip.channelbags`` the collection); the legacy
    ``action.fcurves`` proxy was removed in 5.0, so reading it
    crashes every Animate button on current Blender. Legacy
    (<4.4, no layers) still reads ``action.fcurves``. The owning
    collection is returned so callers can remove curves from the
    bag that actually holds them. Never double-counts: when layers
    exist the legacy proxy (same curves on 4.4/4.5) is not read.
    """
    action = getattr(anim_data, "action", None)
    if action is None:
        return []
    layers = getattr(action, "layers", None)
    bags = []
    if layers:
        slot = getattr(anim_data, "action_slot", None)
        if slot is None:
            slots = getattr(action, "slots", None)
            slot = slots[0] if slots else None
        for layer in layers:
            for strip in getattr(layer, "strips", None) or []:
                channelbags = getattr(strip, "channelbags", None)
                if channelbags:
                    bags.extend(channelbags)
                    continue
                channelbag = getattr(strip, "channelbag", None)
                if callable(channelbag):
                    if slot is not None:
                        try:
                            bag = channelbag(slot)
                        except Exception:
                            bag = None
                        if bag is not None:
                            bags.append(bag)
                elif channelbag is not None:
                    bags.append(channelbag)
    if not bags:
        legacy = getattr(action, "fcurves", None)
        if legacy is not None:
            bags = [type("B", (), {"fcurves": legacy})()]
    out, seen = [], set()
    for bag in bags:
        coll = getattr(bag, "fcurves", None)
        if coll is None:
            continue
        for fc in coll:
            if id(fc) not in seen:
                seen.add(id(fc))
                out.append((coll, fc))
    return out


def _set_eval_time_linear(curve_data):
    """LINEAR interpolation on a path curve's eval_time keys."""
    for _coll, fc in _action_fcurve_bags(
            getattr(curve_data, "animation_data", None)):
        if fc.data_path == "eval_time":
            for kp in fc.keyframe_points:
                kp.interpolation = "LINEAR"


def _sequence_frame_offset(image):
    """ImageUser frame_offset so scene frame 1 shows the FIRST file.

    Blender assumes sequences start at frame 1 (offset 0); AMVFX
    writes frame_0000..., so without offset -1 the first frame is
    never shown, every pass shifts +1 against movie/audio, and the
    last scene frame requests a nonexistent file. Offset is
    (first file number - 1); movies/single images get 0.
    """
    if getattr(image, "source", None) != "SEQUENCE":
        return 0
    stem = os.path.splitext(
        os.path.basename(getattr(image, "filepath", "") or ""))[0]
    digits = ""
    for ch in reversed(stem):
        if ch.isdigit():
            digits = ch + digits
        else:
            break
    return int(digits) - 1 if digits else 0


def _relit_timing(job, frame_count=None):
    """(scene start frame, duration) for the relit pass (v0.284.0).

    A work-area relight render keeps original frame numbers
    (sequence: first file frame_<start>) or is trimmed (video),
    so its ImageUser must start at scene frame 1 + frame_range
    .start -- with _sequence_frame_offset (first file number
    - 1) scene frame S then shows file S - 1, aligned with the
    source passes; a movie (offset 0) shows its first frame at
    1 + start. Duration is the actual relit frame count: the
    record's frames, else the relit sequence files on disk,
    else the frame_range length, else the job count minus the
    offset. Invalid/absent frame_range = whole job (start 1).
    """
    record = _relight_record(job)
    start = 0
    fr = record.get("frame_range")
    if isinstance(fr, dict):
        cand = fr.get("start")
        end = fr.get("end")
        if (isinstance(cand, int) and not isinstance(cand, bool)
                and cand >= 0
                and (end is None
                     or (isinstance(end, int)
                         and not isinstance(end, bool)
                         and end >= cand))):
            start = cand
    frames = record.get("frames")
    if isinstance(frames, int) and not isinstance(frames, bool) \
            and frames > 0:
        duration = frames
    else:
        duration = len(_pass_files(job, "relit"))
    if not duration and isinstance(fr, dict) and start:
        end = fr.get("end")
        if isinstance(end, int) and not isinstance(end, bool) \
                and end >= start:
            duration = end - start + 1
    if not duration:
        job_frames = frame_count if (isinstance(frame_count, int)
                                     and not isinstance(
                                         frame_count, bool)
                                     and frame_count > 0) else 1
        duration = max(1, job_frames - start)
    return 1 + start, max(1, duration)


def _apply_image_user(image_user, image, frame_count, start_frame=1):
    """Duration/start/offset/refresh for a sequence or movie user.

    start_frame is the scene frame the first image frame shows
    at (1 for whole-job passes; 1 + frame_range.start for a
    work-area relit, see _relit_timing)."""
    image_user.frame_duration = max(1, frame_count)
    try:
        image_user.frame_start = max(1, int(start_frame))
    except Exception:
        pass
    try:
        image_user.frame_offset = _sequence_frame_offset(image)
    except Exception:
        pass
    image_user.use_auto_refresh = True


def _camera_distance(angle_x, width, height):
    """Distance framing the 2-unit-tall plate (+10% margin).

    ``cam_data.angle`` follows sensor_fit=AUTO: for a landscape
    plate it is the HORIZONTAL fov, so treating it as vertical
    cropped the plate to ~62% of its height. Derive the vertical
    half-angle from angle_x and the plate aspect instead.
    """
    import math
    if not width or not height:
        return 3.0
    tan_half_y = math.tan(angle_x / 2.0) * (height / float(width))
    if tan_half_y <= 0:
        return 3.0
    return 1.1 / tan_half_y


def _master_dimmer_fcurves(scene):
    """Every F-curve driving master_dimmer (legacy + slotted actions)."""
    return [fc for _coll, fc in _action_fcurve_bags(
                getattr(scene, "animation_data", None))
            if fc.data_path.endswith("master_dimmer")]


def _clear_master_dimmer_keyframes(scene):
    """Remove every existing master-dimmer keyframe.

    Re-running a fade/envelope used to leave the old keys in place,
    so a moved fade silently kept the previous segment too. One
    operator owns the dimmer's animation: it replaces, never stacks.
    """
    for fcurve in _master_dimmer_fcurves(scene):
        for kp in reversed(list(fcurve.keyframe_points)):
            fcurve.keyframe_points.remove(kp)


def _keyframe_master_dimmer(context, keys, easing):
    """Replace the dimmer animation with ``keys`` [(frame, value)]."""
    props = context.scene.amvfx
    _clear_master_dimmer_keyframes(context.scene)
    for frame, value in keys:
        props.master_dimmer = value
        props.keyframe_insert(data_path="master_dimmer", frame=frame)
    interp = "LINEAR" if easing == "linear" else "BEZIER"
    lo, hi = keys[0][0], keys[-1][0]
    for fcurve in _master_dimmer_fcurves(context.scene):
        for kp in fcurve.keyframe_points:
            if lo <= kp.co.x <= hi:
                kp.interpolation = interp


@_persistent
def _on_frame_change_apply_dimmer(scene, depsgraph=None):
    """Re-apply the master dimmer on every frame change.

    Blender does NOT call a property's update callback when animation
    drives the value, so a keyframed dimmer would move the slider
    without moving any light. This handler closes that gap; it is a
    no-op in scenes without AMVFX props or rig lights.
    """
    props = getattr(scene, "amvfx", None)
    if props is None:
        return

    class _Ctx:
        pass
    ctx = _Ctx()
    ctx.scene = scene
    _apply_master_dimmer(ctx)


# --------------------------------------------------------------------------
# properties
# --------------------------------------------------------------------------

class AMVFXProps(PropertyGroup):
    last_result: StringProperty(
        name="Last AMVFX Result",
        description="Result of the last AMVFX operator, kept in "
                    "the panel (Generate section) instead of "
                    "only flashing in the status bar",
        default="")
    job_dir: StringProperty(
        name="AMVFX Job Folder",
        description="Folder produced by an AMVFX run (contains manifest.json "
                    "plus pass sequences or per-pass movies)",
        subtype="DIR_PATH")
    timeline_json_path: StringProperty(
        name="Timeline JSON (WIP)",
        description="amvfx-timeline JSON to build a VSE or "
                    "compositor stack from (WIP). Empty uses the "
                    "job folder's amvfx_timeline.json, else the "
                    "library entry below",
        subtype="FILE_PATH")
    library_entry: StringProperty(
        name="Library Entry (WIP)",
        description="Saved timeline id or path from "
                    "~/.amvfx/timelines to build from when no "
                    "Timeline JSON path is set (WIP)")
    export_pieces_dir: StringProperty(
        name="Export Pieces Folder (WIP)",
        description="Folder written by Export layers in the "
                    "AMVFX Workspace timeline (manifest.json + "
                    "piece sequences/movies) to import directly "
                    "as a VSE or compositor stack (WIP - "
                    "experimental, may not work yet)",
        subtype="DIR_PATH")
    # Attribute name kept as prefer_mp4 so saved .blend files keep
    # their setting; it now means any per-pass movie container.
    prefer_mp4: BoolProperty(
        name="Use per-pass movies (video jobs)",
        description="Legacy jobs only: when a job with no declared "
                    "output mode has both, load the per-pass movies "
                    "(MP4/MOV/WebM/MKV) instead of the image "
                    "sequences (PNG/JPEG/TIFF). A job whose manifest "
                    "declares a mode always loads that mode — a "
                    "sequence job never loads a stale movie",
        default=True)
    z_depth_enabled: BoolProperty(
        name="Z-Displacement (Z-Depth)",
        description="Displace the plate geometry using the depth pass",
        default=False, update=_on_zdepth_toggle)
    z_depth_strength: FloatProperty(
        name="Z-Depth Strength",
        description="Displacement scale for the depth pass",
        default=0.35, min=0.0, max=5.0, update=_on_prop_change)
    z_depth_midlevel: FloatProperty(
        name="Z-Depth Midlevel",
        description="Depth value treated as zero displacement",
        default=0.5, min=0.0, max=1.0, update=_on_prop_change)
    normal_strength: FloatProperty(
        name="Normal Strength",
        default=1.0, min=0.0, max=5.0, update=_on_prop_change)
    subdiv_levels: IntProperty(
        name="Subdivision Levels (for displacement)",
        description="Subdivision applied to the plate so displacement has "
                    "geometry to push. Only used when Z-Depth is enabled",
        default=5, min=0, max=8, update=_on_prop_change)
    ground_depth: FloatProperty(
        name="Ground Plane Depth",
        description="How far the ground plane extends from the plate "
                    "toward the camera (Blender units)",
        default=4.0, min=0.5, max=20.0)
    depth_layers: IntProperty(
        name="Depth Layers",
        description="How many depth bands the parallax stage splits the "
                    "plate into (2-6)",
        default=4, min=2, max=6)
    depth_spread: FloatProperty(
        name="Depth Spread",
        description="Total Z distance between the nearest and farthest "
                    "stage layers (Blender units)",
        default=1.5, min=0.2, max=5.0)
    preset: EnumProperty(
        name="Lighting Preset",
        description="One click sets all five scene-planning lights' "
                    "azimuth, elevation, strength and gel, plus both "
                    "practical lamps' gel and strength, from a "
                    "known look — Interview is the rig's default "
                    "look, named; Music video turns the gels and "
                    "the rim up; Noir is low-key 15:1 with the "
                    "lamps dropped to a dim warm bulb. Pick a "
                    "preset, then press Apply Lighting Preset. "
                    "Arcs and frame counts are yours, and a preset "
                    "never touches them; the lamps' positions are "
                    "yours too, only their gel and watts follow "
                    "the preset",
        items=PRESET_ITEMS,
        default="interview")
    master_dimmer: FloatProperty(
        name="Rig Master Dimmer",
        description="One exposure slider for the whole rig: scales "
                    "all five scene-planning Suns and both "
                    "practical lamps' Point lights (and bulb glow) "
                    "by the same factor, live, so the ratios you "
                    "dialled in survive and gels and positions are "
                    "untouched. 1.0 is the rig as built, 0.5 is "
                    "one stop down, 0 is a blackout that changes "
                    "no panel strength, 2.0 is one stop up. "
                    "Lighting presets never touch it",
        default=MASTER_DIMMER_DEFAULT,
        min=MASTER_DIMMER_MIN, max=MASTER_DIMMER_MAX,
        update=_on_master_dimmer_change)
    dimmer_fade_from: FloatProperty(
        name="Dimmer Fade From",
        description="Master dimmer value at the fade's first frame "
                    "(0 = blackout, 1 = rig as built)",
        default=DIMMER_FADE_DEFAULT_FROM,
        min=MASTER_DIMMER_MIN, max=MASTER_DIMMER_MAX)
    dimmer_fade_to: FloatProperty(
        name="Dimmer Fade To",
        description="Master dimmer value at the fade's last frame",
        default=DIMMER_FADE_DEFAULT_TO,
        min=MASTER_DIMMER_MIN, max=MASTER_DIMMER_MAX)
    dimmer_fade_frames: IntProperty(
        name="Dimmer Fade Frames",
        description="Fade length in frames (48 = 2s at 24fps)",
        default=DIMMER_FADE_DEFAULT_FRAMES, min=1, max=10000)
    dimmer_fade_start_frame: IntProperty(
        name="Dimmer Fade Start Frame",
        description="First frame of the master-dimmer fade",
        default=1, min=1, max=10000)
    dimmer_fade_easing: EnumProperty(
        name="Dimmer Fade Easing",
        description="Linear rides the fader evenly; Smooth eases in "
                    "and out (Bezier keyframes)",
        items=[("smooth", "Smooth", "Ease in and out"),
               ("linear", "Linear", "Even ride")],
        default="smooth")
    dimmer_envelope_floor: FloatProperty(
        name="Envelope Floor",
        description="Master dimmer value before the fade-in and "
                    "after the fade-out (0 = blackout)",
        default=DIMMER_ENVELOPE_DEFAULT_FLOOR,
        min=MASTER_DIMMER_MIN, max=MASTER_DIMMER_MAX)
    dimmer_envelope_peak: FloatProperty(
        name="Envelope Peak",
        description="Master dimmer value held between the fades "
                    "(1 = rig as built)",
        default=DIMMER_ENVELOPE_DEFAULT_PEAK,
        min=MASTER_DIMMER_MIN, max=MASTER_DIMMER_MAX)
    dimmer_envelope_fade_in_frames: IntProperty(
        name="Envelope Fade-In Frames",
        description="Fade-in length in frames (48 = 2s at 24fps)",
        default=DIMMER_ENVELOPE_DEFAULT_FADE_IN_FRAMES,
        min=1, max=10000)
    dimmer_envelope_hold_frames: IntProperty(
        name="Envelope Hold Frames",
        description="Frames held at the peak between the fades "
                    "(0 = the fades meet at one peak point)",
        default=DIMMER_ENVELOPE_DEFAULT_HOLD_FRAMES,
        min=0, max=10000)
    dimmer_envelope_fade_out_frames: IntProperty(
        name="Envelope Fade-Out Frames",
        description="Fade-out length in frames (48 = 2s at 24fps)",
        default=DIMMER_ENVELOPE_DEFAULT_FADE_OUT_FRAMES,
        min=1, max=10000)
    dimmer_envelope_start_frame: IntProperty(
        name="Envelope Start Frame",
        description="First frame of the fade-in/hold/fade-out "
                    "envelope",
        default=1, min=1, max=10000)
    light_azimuth: FloatProperty(
        name="Key Light Azimuth",
        description="Compass angle of the key light around the plate: "
                    "0 = straight in front (camera side), 90 = "
                    "camera-right, 180 = behind, 270/315 = camera-left "
                    "(the classic three-point key is 315)",
        default=315.0, min=0.0, max=360.0)
    light_elevation: FloatProperty(
        name="Key Light Elevation",
        description="How high the key light sits above the plate "
                    "(the classic three-point key is ~45 deg). Capped "
                    "below 90 so the light direction stays well-defined",
        default=45.0, min=5.0, max=89.0)
    light_strength: FloatProperty(
        name="Key Light Strength",
        description="Sun light energy for the key light "
                    "(planning value, not a calibrated sun)",
        default=3.0, min=0.1, max=10.0)
    light_gel: EnumProperty(
        name="Key Light Gel",
        description="Gel colour on the key light: the Sun light and "
                    "its direction arrow both take this gel, so the "
                    "arrow still shows which light is which and the "
                    "face takes the gel's colour in the render. Warm "
                    "(pale CTO) is the default — the warm half of the "
                    "warm-key / cool-fill split the studio guides "
                    "describe — and it is kept pale on purpose: a "
                    "full orange gel on the key turns the face orange, "
                    "a quarter CTO simply warms it. None (white) "
                    "gives back the plain white key",
        items=GEL_ITEMS,
        default="warm")
    light_arc: FloatProperty(
        name="Key Light Arc",
        description="How far the key light sweeps, in degrees: the "
                    "light starts arc/2 to the right of the key "
                    "azimuth and ends arc/2 to the left of it, at "
                    "the same elevation — the move of a passing "
                    "source (car headlights, the sun) across the "
                    "subject",
        default=60.0, min=1.0, max=180.0)
    light_frames: IntProperty(
        name="Light Animation Frames",
        description="How many frames the key-light move takes (48 = "
                    "2 seconds at 24 fps): the light-arc curve's "
                    "Evaluation Time is keyframed 0 at the start "
                    "frame and this many frames at the end frame",
        default=48, min=2, max=1000)
    light_start_frame: IntProperty(
        name="Light Animation Start Frame",
        description="First frame of the key-light move along the arc",
        default=1, min=1, max=10000)
    fill_azimuth: FloatProperty(
        name="Fill Light Azimuth",
        description="Compass angle of the fill light around the plate: "
                    "0 = straight in front (camera side), 90 = "
                    "camera-right, 180 = behind, 270/315 = camera-left. "
                    "The fill sits on the opposite side of the camera "
                    "from the key — the classic three-point fill is 45 "
                    "(camera-right, against the 315 key)",
        default=45.0, min=0.0, max=360.0)
    fill_elevation: FloatProperty(
        name="Fill Light Elevation",
        description="How high the fill light sits above the plate — "
                    "lower than the key, near camera height (the "
                    "classic three-point fill is ~30 deg). Capped "
                    "below 90 so the light direction stays well-defined",
        default=30.0, min=5.0, max=89.0)
    fill_strength: FloatProperty(
        name="Fill Light Strength",
        description="Sun light energy for the fill light — about half "
                    "the key's, the standard 2:1 key:fill ratio "
                    "(planning value, not a calibrated sun)",
        default=1.5, min=0.1, max=10.0)
    fill_gel: EnumProperty(
        name="Fill Light Gel",
        description="Gel colour on the fill light: the Sun light and "
                    "its direction arrow both take this gel, so the "
                    "arrow still shows which light is which and the "
                    "shadow side takes the gel's colour in the "
                    "render. Cool (pale CTB) is the default — the "
                    "cool half of the warm-key / cool-fill split the "
                    "studio guides describe: a pale cool fill makes "
                    "the warm key read warm by contrast, while a "
                    "saturated blue fill would flatten skin. None "
                    "(white) gives back the plain white fill",
        items=GEL_ITEMS,
        default="cool")
    fill_arc: FloatProperty(
        name="Fill Light Arc",
        description="How far the fill light sweeps, in degrees: the "
                    "fill starts arc/2 to the left of the fill azimuth "
                    "and ends arc/2 to the right of it — the opposite "
                    "direction to the key, so the two lights move "
                    "against each other and the key-to-fill ratio "
                    "travels during the shot",
        default=60.0, min=1.0, max=180.0)
    fill_frames: IntProperty(
        name="Fill Animation Frames",
        description="How many frames the fill-light move takes (48 = "
                    "2 seconds at 24 fps): the fill-arc curve's "
                    "Evaluation Time is keyframed 0 at the start "
                    "frame and this many frames at the end frame",
        default=48, min=2, max=1000)
    fill_start_frame: IntProperty(
        name="Fill Animation Start Frame",
        description="First frame of the fill-light move along the arc",
        default=1, min=1, max=10000)
    rim_azimuth: FloatProperty(
        name="Rim Light Azimuth",
        description="Compass angle of the rim light around the plate: "
                    "0 = straight in front (camera side), 90 = "
                    "camera-right, 180 = behind, 270/315 = camera-left. "
                    "The rim sits BEHIND the subject — the classic "
                    "three-point rim is 225 (back-left, on the same "
                    "side as the 315 key, about 45 deg behind it); "
                    "some guides put it opposite the key (135) — the "
                    "azimuth is yours to set",
        default=225.0, min=0.0, max=360.0)
    rim_elevation: FloatProperty(
        name="Rim Light Elevation",
        description="How high the rim light sits above the plate — "
                    "above head height, so it traces the hair and "
                    "shoulders (the classic three-point rim is ~45 "
                    "deg). Capped below 90 so the light direction "
                    "stays well-defined",
        default=45.0, min=5.0, max=89.0)
    rim_strength: FloatProperty(
        name="Rim Light Strength",
        description="Sun light energy for the rim light — about half "
                    "the key's, the usual back-light starting level "
                    "(planning value, not a calibrated sun)",
        default=1.5, min=0.1, max=10.0)
    rim_gel: EnumProperty(
        name="Rim Light Gel",
        description="Gel colour on the rim light: the Sun light and "
                    "its direction arrow both take this gel, so the "
                    "arrow still shows which light is which and the "
                    "edge light takes the gel's colour in the render. "
                    "Orange is the default — the colour the arrow "
                    "already was, and the warm kicker the guides "
                    "pair with a cool fill: it restores warmth at "
                    "the edges. The rim lights hair and shoulders, "
                    "not the face, so it can carry a fuller warm "
                    "than the key. None (white) gives back the plain "
                    "white rim",
        items=GEL_ITEMS,
        default="orange")
    rim_arc: FloatProperty(
        name="Rim Light Arc",
        description="How far the rim light sweeps, in degrees: the "
                    "rim starts arc/2 to the right of the rim azimuth "
                    "and ends arc/2 to the left of it — the SAME "
                    "direction as the key, so the edge light stays on "
                    "the key side while the fill moves against both",
        default=60.0, min=1.0, max=180.0)
    rim_frames: IntProperty(
        name="Rim Animation Frames",
        description="How many frames the rim-light move takes (48 = "
                    "2 seconds at 24 fps): the rim-arc curve's "
                    "Evaluation Time is keyframed 0 at the start "
                    "frame and this many frames at the end frame",
        default=48, min=2, max=1000)
    rim_start_frame: IntProperty(
        name="Rim Animation Start Frame",
        description="First frame of the rim-light move along the arc",
        default=1, min=1, max=10000)
    bg_azimuth: FloatProperty(
        name="Background Light Azimuth",
        description="Compass angle of the background light around the "
                    "plate: 0 = straight in front (camera side), 90 = "
                    "camera-right, 180 = behind, 270/315 = camera-left. "
                    "The background light is a wash aimed at the "
                    "backdrop behind the subject — it sits low in "
                    "front of the plate (the classic four-point "
                    "background light is centred, near floor level)",
        default=0.0, min=0.0, max=360.0)
    bg_elevation: FloatProperty(
        name="Background Light Elevation",
        description="How high the background light sits above the "
                    "plate — low, near floor level, so it washes the "
                    "backdrop instead of shaping the subject (the "
                    "classic background wash is ~20 deg). Capped "
                    "below 90 so the light direction stays well-defined",
        default=20.0, min=5.0, max=89.0)
    bg_strength: FloatProperty(
        name="Background Light Strength",
        description="Sun light energy for the background light — about "
                    "a third of the key's, a wash that lifts the "
                    "backdrop without competing with the subject "
                    "lighting (planning value, not a calibrated sun)",
        default=1.0, min=0.1, max=10.0)
    bg_gel: EnumProperty(
        name="Background Light Gel",
        description="Gel colour on the background wash: the Sun light "
                    "and its direction arrow both take this gel, so the "
                    "backdrop takes the gel's colour and the arrow "
                    "still shows which light is which. Green is the "
                    "default — the colour the arrow already was — and "
                    "with the second wash's magenta it is the "
                    "high-energy modern colour split; blue + orange "
                    "is the most popular complementary pair. None "
                    "(white) gives back the plain even white backdrop",
        items=GEL_ITEMS,
        default="green")
    bg_arc: FloatProperty(
        name="Background Light Arc",
        description="How far the background light sweeps, in degrees: "
                    "the wash starts arc/2 to the left of the "
                    "background azimuth and ends arc/2 to the right "
                    "of it — the opposite direction to the key, so "
                    "the backdrop wash travels against the key while "
                    "the rim stays on the key side",
        default=60.0, min=1.0, max=180.0)
    bg_frames: IntProperty(
        name="Background Animation Frames",
        description="How many frames the background-light move takes "
                    "(48 = 2 seconds at 24 fps): the background-arc "
                    "curve's Evaluation Time is keyframed 0 at the "
                    "start frame and this many frames at the end frame",
        default=48, min=2, max=1000)
    bg_start_frame: IntProperty(
        name="Background Animation Start Frame",
        description="First frame of the background-light move along "
                    "the arc",
        default=1, min=1, max=10000)
    bg2_azimuth: FloatProperty(
        name="Second Wash Azimuth",
        description="Compass angle of the second background wash "
                    "around the plate: 180 = directly behind it (the "
                    "other side of the stage from the first wash), "
                    "90 = camera-right, 270/315 = camera-left. The "
                    "second wash is the second head of the background "
                    "pair — same strength as the first, aimed at the "
                    "plate from behind, so the backdrop gets a wash "
                    "from the other side",
        default=180.0, min=0.0, max=360.0)
    bg2_elevation: FloatProperty(
        name="Second Wash Elevation",
        description="How high the second wash sits above the plate — "
                    "low, near floor level, like the first wash, so "
                    "it washes instead of shaping the subject (the "
                    "classic background wash is ~20 deg). Capped "
                    "below 90 so the light direction stays well-defined",
        default=20.0, min=5.0, max=89.0)
    bg2_strength: FloatProperty(
        name="Second Wash Strength",
        description="Sun light energy for the second wash — the same "
                    "as the first wash's, a third of the key's: an "
                    "evenly lit backdrop needs two heads delivering "
                    "the same light, so the two washes are equals, "
                    "not a main and a spare (planning value, not a "
                    "calibrated sun)",
        default=1.0, min=0.1, max=10.0)
    bg2_gel: EnumProperty(
        name="Second Wash Gel",
        description="Gel colour on the second background wash: the Sun "
                    "light and its direction arrow both take this gel, "
                    "so the backdrop takes the gel's colour from the "
                    "other side and the arrow still shows which light "
                    "is which. Magenta is the default — the colour the "
                    "arrow already was — and with the first wash's "
                    "green it is the high-energy modern colour split; "
                    "orange + blue is the most popular complementary "
                    "pair. None (white) gives back the plain even "
                    "white backdrop",
        items=GEL_ITEMS,
        default="magenta")
    bg2_arc: FloatProperty(
        name="Second Wash Arc",
        description="How far the second wash sweeps, in degrees: "
                    "the wash starts arc/2 to the right of the "
                    "second-wash azimuth and ends arc/2 to the left "
                    "of it — the opposite direction to the first "
                    "wash, so the two washes cross each other while "
                    "the key and the back wash move the same way",
        default=60.0, min=1.0, max=180.0)
    bg2_frames: IntProperty(
        name="Second Wash Animation Frames",
        description="How many frames the second-wash move takes "
                    "(48 = 2 seconds at 24 fps): the second-wash-arc "
                    "curve's Evaluation Time is keyframed 0 at the "
                    "start frame and this many frames at the end frame",
        default=48, min=2, max=1000)
    bg2_start_frame: IntProperty(
        name="Second Wash Animation Start Frame",
        description="First frame of the second-wash move along the arc",
        default=1, min=1, max=10000)
    practical_azimuth: FloatProperty(
        name="Practical Lamp Azimuth",
        description="Compass angle of the practical lamp around the "
                    "plate: 0 = straight in front (camera side), 90 = "
                    "camera-right, 180 = behind, 270/315 = camera-left. "
                    "The lamp stands where the background wash comes "
                    "from by default (0, like the background light), "
                    "so the wash has a visible source in frame",
        default=0.0, min=0.0, max=360.0)
    practical_distance: FloatProperty(
        name="Practical Lamp Distance",
        description="How far in front of the plate the lamp stands, "
                    "on the ground plane (Blender units — the plate "
                    "is 2 units tall). Keep it inside the ground "
                    "plane's depth, or extend the ground plane to "
                    "match",
        default=2.5, min=0.5, max=10.0)
    practical_height: FloatProperty(
        name="Practical Lamp Height",
        description="How tall the lamp is (Blender units — the plate "
                    "is 2 units tall, so 0.9 is a floor lamp against "
                    "it). Base, stand, shade and bulb all scale with "
                    "the height, so the proportions hold",
        default=0.9, min=0.3, max=2.0)
    practical_strength: FloatProperty(
        name="Practical Lamp Strength",
        description="Power of the Point light inside the lampshade, "
                    "in Watts (radiant flux, not the watts on a "
                    "bulb's box — Blender manual: an 800 lm LED bulb "
                    "is about 2.1 W). The bulb takes the lamp gel's "
                    "colour (warm tungsten by default); this is the "
                    "light the lamp actually throws",
        default=2.0, min=0.05, max=22.0)
    lamp_gel: EnumProperty(
        name="Practical Lamp Gel",
        description="Colour of the lamp's bulb — the bulb AND its "
                    "Point light both take this gel, so the glow and "
                    "the light never disagree. Warm tungsten (~2700 K) "
                    "by default, the bulb the lamp already had; a "
                    "cool bulb is a daylight bulb, a red bulb is a "
                    "red bulb. Gel the two lamps at opposite colour "
                    "temperatures (tungsten + cool) for a "
                    "mixed-temperature room — no single white balance "
                    "neutralises both, so pick which lamp reads "
                    "'right' and let the other read as colour "
                    "contrast",
        items=GEL_ITEMS, default="tungsten")
    practical_arc: FloatProperty(
        name="Practical Lamp Arc",
        description="How far the lamp sweeps along the floor, in "
                    "degrees: the lamp starts arc/2 to the left of "
                    "the lamp azimuth and ends arc/2 to the right "
                    "of it — the same direction as the background "
                    "wash, so the visible source travels with the "
                    "light it motivates, against the key",
        default=60.0, min=1.0, max=180.0)
    practical_frames: IntProperty(
        name="Practical Lamp Animation Frames",
        description="How many frames the lamp move takes "
                    "(48 = 2 seconds at 24 fps): the lamp-arc "
                    "curve's Evaluation Time is keyframed 0 at the "
                    "start frame and this many frames at the end frame",
        default=48, min=2, max=1000)
    practical_start_frame: IntProperty(
        name="Practical Lamp Animation Start Frame",
        description="First frame of the lamp move along the floor arc",
        default=1, min=1, max=10000)
    practical2_azimuth: FloatProperty(
        name="Second Practical Lamp Azimuth",
        description="Compass angle of the second practical lamp around "
                    "the plate: 0 = straight in front (camera side), "
                    "90 = camera-right, 180 = behind, 270/315 = "
                    "camera-left. The lamp stands where the second "
                    "background wash comes from by default (180, like "
                    "the second wash), so the back wash has a visible "
                    "source in frame",
        default=180.0, min=0.0, max=360.0)
    practical2_distance: FloatProperty(
        name="Second Practical Lamp Distance",
        description="How far behind the plate the second lamp stands, "
                    "on the ground plane (Blender units — the plate "
                    "is 2 units tall). Keep it inside the ground "
                    "plane's depth, or extend the ground plane to "
                    "match",
        default=2.5, min=0.5, max=10.0)
    practical2_height: FloatProperty(
        name="Second Practical Lamp Height",
        description="How tall the second lamp is (Blender units — the "
                    "plate is 2 units tall, so 0.9 is a floor lamp "
                    "against it). Base, stand, shade and bulb all "
                    "scale with the height, so the proportions hold — "
                    "the same lamp as the first, built twice",
        default=0.9, min=0.3, max=2.0)
    practical2_strength: FloatProperty(
        name="Second Practical Lamp Strength",
        description="Power of the Point light inside the second "
                    "lampshade, in Watts (radiant flux, not the watts "
                    "on a bulb's box — Blender manual: an 800 lm LED "
                    "bulb is about 2.1 W). The bulb takes the second "
                    "lamp gel's colour (warm tungsten by default); "
                    "this is the light the lamp actually throws",
        default=2.0, min=0.05, max=22.0)
    lamp2_gel: EnumProperty(
        name="Second Practical Lamp Gel",
        description="Colour of the second lamp's bulb — the bulb AND "
                    "its Point light both take this gel, so the glow "
                    "and the light never disagree. Warm tungsten "
                    "(~2700 K) by default, the bulb the lamp already "
                    "had. Each lamp has its own glow material, so "
                    "gelling this lamp never recolours the first one: "
                    "tungsten here + cool on the first lamp is the "
                    "opposite-temperature pair for a mixed-temperature "
                    "room",
        items=GEL_ITEMS, default="tungsten")
    practical2_arc: FloatProperty(
        name="Second Practical Lamp Arc",
        description="How far the second lamp sweeps along the floor, "
                    "in degrees: the lamp starts arc/2 to the right "
                    "of the lamp azimuth and ends arc/2 to the left "
                    "of it — the same direction as the second "
                    "background wash, so the visible source travels "
                    "with the light it motivates, with the key and "
                    "against the first wash and the first lamp",
        default=60.0, min=1.0, max=180.0)
    practical2_frames: IntProperty(
        name="Second Practical Lamp Animation Frames",
        description="How many frames the second lamp move takes "
                    "(48 = 2 seconds at 24 fps): the lamp-arc "
                    "curve's Evaluation Time is keyframed 0 at the "
                    "start frame and this many frames at the end frame",
        default=48, min=2, max=1000)
    practical2_start_frame: IntProperty(
        name="Second Practical Lamp Animation Start Frame",
        description="First frame of the second lamp move along the "
                    "floor arc",
        default=1, min=1, max=10000)
    path_type: EnumProperty(
        name="Motion Path Type",
        description="Camera move to preview on the stage: dolly-in "
                    "travels straight toward the plate, arc circles it "
                    "at a constant distance, truck slides sideways "
                    "parallel to it (pan/tilt are rotations on the "
                    "spot, not travel, so they are not path types)",
        items=[("DOLLY_IN", "Dolly-in (push-in)",
                "Straight toward the plate - the classic push-in"),
               ("ARC", "Arc (orbit)",
                "Circle around the plate at a constant distance"),
               ("TRUCK", "Truck (lateral slide)",
                "Slide sideways parallel to the plate")],
        default="DOLLY_IN")
    path_steps: IntProperty(
        name="Motion Path Steps",
        description="How many camera positions the path samples "
                    "(endpoints included - one empty per step)",
        default=6, min=3, max=12)
    path_length: FloatProperty(
        name="Motion Path Length",
        description="How far the camera travels: dolly-in distance "
                    "toward the plate, truck slide width (Blender units)",
        default=1.5, min=0.1, max=5.0)
    path_arc: FloatProperty(
        name="Motion Path Arc",
        description="Arc sweep in degrees (arc paths only): the camera "
                    "starts arc/2 to the right of centre and ends "
                    "arc/2 to the left",
        default=60.0, min=1.0, max=180.0)
    path_frames: IntProperty(
        name="Path Animation Frames",
        description="How many frames the camera move takes (48 = 2 "
                    "seconds at 24 fps): the motion-path curve's "
                    "Evaluation Time is keyframed 0 at the start frame "
                    "and this many frames at the end frame",
        default=48, min=2, max=1000)
    path_start_frame: IntProperty(
        name="Path Animation Start Frame",
        description="First frame of the camera move along the path",
        default=1, min=1, max=10000)
    subject_path_type: EnumProperty(
        name="Subject Path Type",
        description="Subject move to preview on the stage: walk crosses "
                    "the plate left to right, rise climbs bottom to top, "
                    "circle turns in place — the actor half of blocking, "
                    "planned against the camera's motion path",
        items=[("WALK", "Walk (left to right)",
                "Lateral cross at mid-height - walk-and-talk, crossing "
                "the room"),
               ("RISE", "Rise (bottom to top)",
                "Vertical climb at centre - standing up, rising into "
                "frame, a reveal"),
               ("CIRCLE", "Circle (turn in place)",
                "Turn in place around a fixed point on the plate")],
        default="WALK")
    subject_path_steps: IntProperty(
        name="Subject Path Steps",
        description="How many subject positions the path samples "
                    "(one empty per step)",
        default=6, min=3, max=12)
    subject_path_span: FloatProperty(
        name="Subject Path Span",
        description="How far the subject travels across the plate: "
                    "walk width / rise height / circle diameter "
                    "(Blender units - the plate is 2 units tall)",
        default=1.6, min=0.2, max=3.0)
    subject_path_depth: FloatProperty(
        name="Subject Path Depth",
        description="How far in front of the plate the subject path "
                    "sits (Blender units - 0 is exactly on the plate)",
        default=0.25, min=0.0, max=2.0)
    subject_frames: IntProperty(
        name="Subject Animation Frames",
        description="How many frames the subject move takes (48 = 2 "
                    "seconds at 24 fps): the subject-path curve's "
                    "Evaluation Time is keyframed 0 at the start frame "
                    "and this many frames at the end frame",
        default=48, min=2, max=1000)
    subject_start_frame: IntProperty(
        name="Subject Animation Start Frame",
        description="First frame of the subject move along the path",
        default=1, min=1, max=10000)



# --------------------------------------------------------------------------
# visibility / feedback helpers (v0.311.0)
# --------------------------------------------------------------------------
# Audit root causes: builders succeeded invisibly (VSE/compositor
# stacks built in a scene/editor the user was not looking at, the
# plate inside the default Cube in Solid shading), feedback lived
# only in the status bar, and the panel showed no version, so a
# stale copy looked identical to a current one. _reveal switches
# the window to where the build landed, _reveal_plate selects /
# frames the plate in Material Preview and hides an untouched
# default Cube intersecting it, and every operator result is
# kept in props.last_result at the top of Generate.

def _loaded_path():
    try:
        return os.path.abspath(__file__)
    except Exception:
        return "(loaded path unknown)"


def _version_line():
    return f"AMVFX v{AMVFX_VERSION} — {_loaded_path()}"


def _duplicate_addon_copies(context=None):
    """Enabled AMVFX module names when BOTH the legacy add-on and
    the extension copy are enabled in this Blender (they register
    the same operators/panels and fight). [] otherwise."""
    try:
        prefs = (context or bpy.context).preferences
        addons = prefs.addons
        keys = list(addons.keys()) if hasattr(addons, "keys") \
            else [getattr(a, "module", "") for a in addons]
    except Exception:
        return []
    copies = [k for k in keys
              if k == "amvfx_blender_export"
              or str(k).endswith(".amvfx_blender_export")]
    return copies if len(copies) > 1 else []


def _duplicate_warning(context=None):
    copies = _duplicate_addon_copies(context)
    if not copies:
        return ""
    return ("WARNING: both AMVFX copies are enabled in this "
            "Blender (" + ", ".join(copies) + ") — disable one "
            "in Edit > Preferences > Add-ons (keep the extension "
            "copy on Blender 4.2+/5.x), or panels/buttons may "
            "duplicate and the stale copy may win.")


def _set_last_result(context, message, level="INFO"):
    """Persistent panel feedback: the last operator result, drawn
    at the top of Generate (status-bar reports vanish)."""
    try:
        props = context.scene.amvfx
        text = str(message)
        if level and level != "INFO":
            text = f"{level}: {text}"
        props.last_result = text
        return True
    except Exception:
        return False


def _job_dir_or_error(context):
    """(job_dir, None) or (\"\", named error). Empty field and
    not-a-folder are named separately — \"Pick a folder\" alone
    left users guessing which field was wrong."""
    try:
        raw = context.scene.amvfx.job_dir or ""
    except Exception:
        raw = ""
    if not str(raw).strip():
        return "", ("Pick an AMVFX job folder first — the "
                    "AMVFX Job Folder field is empty "
                    "(Generate section).")
    job = bpy.path.abspath(raw) if bpy is not None else raw
    if not job or not os.path.isdir(job):
        return "", ("Pick an AMVFX job folder first — "
                    f"{job or raw!r} is not a folder.")
    return job, None


def _amvfx_poll(context):
    try:
        return bool(context is not None
                    and getattr(context, "scene", None) is not None
                    and getattr(context.scene, "amvfx", None)
                    is not None)
    except Exception:
        return False


def _invoke_folder_picker(operator, context, current):
    """Open Blender's folder picker when the folder field is
    empty/not a folder; None means \"proceed to execute\" (which
    reports the named empty-field error if no picker exists)."""
    try:
        raw = str(current or "")
        path = bpy.path.abspath(raw) if raw and bpy is not None \
            else raw
        if path and os.path.isdir(path):
            return None
        wm = getattr(context, "window_manager", None)
        if wm is not None and hasattr(wm, "fileselect_add"):
            operator.directory = raw
            wm.fileselect_add(operator)
            return {"RUNNING_MODAL"}
    except Exception:
        pass
    return None


def _invoke_file_picker(operator, context, current):
    try:
        raw = str(current or "")
        path = bpy.path.abspath(raw) if raw and bpy is not None \
            else raw
        if path and os.path.isfile(path):
            return None
        wm = getattr(context, "window_manager", None)
        if wm is not None and hasattr(wm, "fileselect_add"):
            operator.filepath = raw
            wm.fileselect_add(operator)
            return {"RUNNING_MODAL"}
    except Exception:
        pass
    return None


def _apply_picked(operator, context, attr, prop_name):
    picked = getattr(operator, attr, "") or ""
    if picked:
        try:
            setattr(context.scene.amvfx, prop_name, picked)
        except Exception:
            pass
    return picked


def _area_size(area):
    try:
        return float(getattr(area, "width", 0) or 0) * \
            float(getattr(area, "height", 0) or 0)
    except Exception:
        return 0.0


def _screen_areas(screen):
    try:
        return list(getattr(screen, "areas", None) or [])
    except Exception:
        return []


def _current_screen(context, window):
    screen = getattr(window, "screen", None) if window else None
    if screen is None:
        screen = getattr(context, "screen", None)
    return screen


def _find_workspace(name):
    try:
        workspaces = bpy.data.workspaces
    except Exception:
        return None
    try:
        found = workspaces.get(name)
        if found is not None:
            return found
    except Exception:
        pass
    try:
        for ws in workspaces:
            if getattr(ws, "name", None) == name:
                return ws
    except Exception:
        pass
    return None


def _set_panel_category():
    """Make AMVFX the active sidebar tab in every 3D Viewport
    (guarded: active_panel_category lives on the UI region in
    some Blender versions, on the space in others)."""
    done = False
    screens = []
    try:
        for ws in bpy.data.workspaces:
            screens.extend(list(getattr(ws, "screens", None)
                                or []))
            screen = getattr(ws, "screen", None)
            if screen is not None:
                screens.append(screen)
    except Exception:
        pass
    try:
        window = bpy.context.window
        if window is not None and getattr(window, "screen", None):
            screens.append(window.screen)
    except Exception:
        pass
    for screen in screens:
        for area in _screen_areas(screen):
            if getattr(area, "type", None) != "VIEW_3D":
                continue
            targets = list(getattr(area, "regions", None) or [])
            space = getattr(getattr(area, "spaces", None),
                            "active", None)
            if space is not None:
                targets.append(space)
            for target in targets:
                if hasattr(target, "active_panel_category"):
                    try:
                        target.active_panel_category = "AMVFX"
                        done = True
                    except Exception:
                        pass
    return done


def _configure_editor_space(area, kind, scene, tree):
    space = getattr(getattr(area, "spaces", None), "active", None)
    if space is None or kind != "compositor":
        return
    for attr, value in (("tree_type", "CompositorNodeTree"),
                        ("show_backdrop", True)):
        try:
            setattr(space, attr, value)
        except Exception:
            pass
    node_tree = tree
    if node_tree is None and scene is not None:
        node_tree = getattr(scene, "compositing_node_group", None) \
            or getattr(scene, "node_tree", None)
    if node_tree is not None:
        try:
            space.node_tree = node_tree
        except Exception:
            pass


def _reveal(context, kind, scene=None, tree=None):
    """Switch the user to where a build landed; return a note
    naming what was switched (or why it could not be). Never
    raises — a reveal failure must not fail the build, but it
    must never be silent either (invisible success was the bug).
    kind: \"vse\" | \"compositor\" | \"viewport\"."""
    notes = []
    window = getattr(context, "window", None)
    if scene is not None:
        scene_name = getattr(scene, "name", scene)
        if window is None:
            notes.append(
                f"built in scene {scene_name!r} but there is no "
                "window to switch to it — pick it in the scene "
                "selector")
        else:
            try:
                if getattr(window, "scene", None) is not scene:
                    window.scene = scene
                notes.append(f"window scene is {scene_name!r}")
            except Exception as exc:
                notes.append(
                    f"could not switch the window to scene "
                    f"{scene_name!r} ({type(exc).__name__}: {exc}) "
                    "— pick it in the scene selector")
    targets = {"vse": ("Video Editing", "SEQUENCE_EDITOR",
                       "Video Sequencer"),
               "compositor": ("Compositing", "NODE_EDITOR",
                              "Compositor"),
               "viewport": ("Layout", "VIEW_3D", "3D Viewport")}
    workspace_name, area_type, editor_name = targets.get(
        kind, targets["viewport"])
    if window is None:
        if scene is None:
            notes.append("no window to reveal the build in "
                         "(headless?)")
    else:
        screen = _current_screen(context, window)
        areas = _screen_areas(screen)
        have_editor = any(getattr(a, "type", None) == area_type
                          for a in areas)
        current_ws = getattr(window, "workspace", None)
        if kind == "viewport" and have_editor:
            notes.append("plate is in the 3D Viewport")
        elif getattr(current_ws, "name", None) == workspace_name \
                and have_editor:
            notes.append(f"already in the {workspace_name} "
                         "workspace")
        else:
            workspace = _find_workspace(workspace_name)
            switched = False
            if workspace is not None:
                try:
                    window.workspace = workspace
                    switched = True
                    notes.append(f"switched to the "
                                 f"{workspace_name} workspace")
                except Exception as exc:
                    notes.append(
                        f"could not switch to the "
                        f"{workspace_name} workspace "
                        f"({type(exc).__name__}: {exc})")
            if not switched:
                screen = _current_screen(context, window)
                areas = _screen_areas(screen)
                candidates = [a for a in areas
                              if getattr(a, "type", None)
                              == "VIEW_3D"] or list(areas)
                candidates = [a for a in candidates
                              if getattr(a, "type", None)
                              != area_type]
                if candidates:
                    area = max(candidates, key=_area_size)
                    try:
                        area.type = area_type
                        notes.append(
                            f"no {workspace_name} workspace in "
                            f"this file, so the largest "
                            f"3D Viewport area was converted to "
                            f"the {editor_name}")
                    except Exception as exc:
                        notes.append(
                            f"could not convert an area to the "
                            f"{editor_name} "
                            f"({type(exc).__name__}: {exc}) — "
                            f"open a {editor_name} editor to "
                            "see the build")
                elif not have_editor:
                    notes.append(
                        f"no {workspace_name} workspace and no "
                        f"area to convert — open a {editor_name} "
                        "editor to see the build")
        # Point the (possibly new) editor at the built tree.
        screen = _current_screen(context, window)
        for area in _screen_areas(screen):
            if getattr(area, "type", None) == area_type:
                _configure_editor_space(area, kind, scene, tree)
                break
    if _set_panel_category():
        notes.append("AMVFX sidebar tab active")
    return "; ".join(notes)


def _vec3(value, default=(0.0, 0.0, 0.0)):
    try:
        items = [float(v) for v in value]
        return tuple((items + list(default))[:3])
    except Exception:
        return default


def _half_extents(obj):
    dims = _vec3(getattr(obj, "dimensions", None))
    if any(abs(d) > 0 for d in dims):
        return tuple(abs(d) / 2.0 for d in dims)
    scale = _vec3(getattr(obj, "scale", None), (1.0, 1.0, 1.0))
    return tuple(abs(s) for s in scale)


def _aabb_intersects(a, b):
    ca, cb = _vec3(getattr(a, "location", None)), \
        _vec3(getattr(b, "location", None))
    ha, hb = _half_extents(a), _half_extents(b)
    return all(abs(ca[i] - cb[i]) <= ha[i] + hb[i]
               for i in range(3))


def _is_untouched_default_cube(obj):
    name = str(getattr(obj, "name", "") or "")
    if name != "Cube" and not name.startswith("Cube."):
        return False
    if getattr(obj, "type", None) != "MESH":
        return False
    if getattr(obj, "parent", None) is not None:
        return False
    loc = _vec3(getattr(obj, "location", None))
    rot = _vec3(getattr(obj, "rotation_euler", None))
    scale = _vec3(getattr(obj, "scale", None), (1.0, 1.0, 1.0))
    if any(abs(v) > 1e-6 for v in loc + rot):
        return False
    if any(abs(v - 1.0) > 1e-6 for v in scale):
        return False
    try:
        if len(list(getattr(obj, "modifiers", None) or [])):
            return False
    except Exception:
        pass
    try:
        materials = [m for m in
                     (getattr(getattr(obj, "data", None),
                              "materials", None) or []) if m]
        if materials:
            return False
    except Exception:
        pass
    return True


def _reveal_plate(context, obj):
    """Select + frame the plate in Material Preview; hide (never
    delete) an untouched default Cube intersecting it. Returns a
    note naming everything done/left alone. Never raises."""
    notes = []
    try:
        view_layer = getattr(context, "view_layer", None)
        if view_layer is not None:
            for other in list(getattr(view_layer, "objects",
                                      None) or []):
                if other is not obj:
                    try:
                        other.select_set(False)
                    except Exception:
                        pass
            try:
                view_layer.objects.active = obj
            except Exception:
                pass
        try:
            obj.select_set(True)
            notes.append(f"{obj.name} selected")
        except Exception:
            pass
    except Exception:
        pass
    # Default Cube intersecting the plate (plate sits at origin,
    # exactly where the factory Cube is).
    try:
        scene = getattr(context, "scene", None)
        objects = list(getattr(scene, "objects", None) or [])
        if not objects and bpy is not None:
            objects = list(bpy.data.objects)
    except Exception:
        objects = []
    for other in objects:
        if other is obj:
            continue
        name = str(getattr(other, "name", "") or "")
        if name != "Cube" and not name.startswith("Cube."):
            continue
        try:
            if not _aabb_intersects(obj, other):
                continue
        except Exception:
            continue
        if not _is_untouched_default_cube(other):
            notes.append(f"left your {name!r} alone (it looks "
                         "modified) even though it intersects "
                         "the plate")
            continue
        was_hidden = bool(getattr(other, "hide_viewport", False))
        try:
            was_hidden = was_hidden or bool(other.hide_get())
        except Exception:
            pass
        if was_hidden:
            continue
        try:
            other.hide_viewport = True
        except Exception:
            pass
        try:
            other.hide_set(True)
        except Exception:
            pass
        try:
            # hide_viewport/hide_set leave the render
            # untouched; F12 still showed the cube.
            other.hide_render = True
        except Exception:
            pass
        notes.append(
            f"hid the untouched default {name!r} intersecting "
            "the plate (not deleted — unhide it in the "
            "Outliner if you want it back)")
    window = getattr(context, "window", None)
    screen = _current_screen(context, window)
    viewport_areas = [a for a in _screen_areas(screen)
                      if getattr(a, "type", None) == "VIEW_3D"]
    shaded = False
    for area in viewport_areas:
        space = getattr(getattr(area, "spaces", None),
                        "active", None)
        shading = getattr(space, "shading", None)
        if shading is not None:
            try:
                shading.type = "MATERIAL"
                shaded = True
            except Exception:
                pass
    if shaded:
        notes.append("Material Preview shading")
    if viewport_areas:
        framed = False
        error = ""
        area = max(viewport_areas, key=_area_size)
        region = next(
            (r for r in (getattr(area, "regions", None) or [])
             if getattr(r, "type", None) == "WINDOW"), None)
        space = getattr(getattr(area, "spaces", None),
                        "active", None)
        try:
            view_selected = bpy.ops.view3d.view_selected
            override = getattr(getattr(bpy, "context", None),
                               "temp_override", None)
            if override is not None and region is not None:
                with override(area=area, region=region,
                              space_data=space):
                    view_selected()
            else:
                view_selected()
            framed = True
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
        notes.append("framed in the viewport" if framed else
                     f"could not frame the plate ({error})")
    return "; ".join(notes)


# --------------------------------------------------------------------------
# node graph construction
# --------------------------------------------------------------------------

def build_group(job, frame_count, props, manifest=None):
    """Create (or replace) the AMVFX_PBR node group for a job folder.

    Returns (node_group, loaded_pass_names) — loaded, not claimed:
    a pass the manifest lists but whose files are missing must not
    be reported as built. Only declared passes are attempted (plus
    "relit", declared by relight_settings.json); a stale folder for
    an undeclared pass is not imported. With no declared pass list
    every known pass is scanned (legacy job).

    Validation before destruction (v0.237.0): every pass image is
    loaded BEFORE the previous AMVFX_PBR group is removed. A job
    with no loadable passes (or a load that raises) leaves the old
    group — and the plate using it — untouched, and returns
    (old_group_or_None, []).
    """
    manifest = manifest if manifest is not None else _job_manifest(job)
    declared = _manifest_passes(manifest)
    wanted = [name for name in BUILD_PASSES
              if not declared or name in declared or name == "relit"]
    preloaded = []
    for pass_name in wanted:
        img = _load_pass_image(job, pass_name, frame_count,
                               props.prefer_mp4, manifest)
        if img is not None:
            preloaded.append((pass_name, img))
    old = bpy.data.node_groups.get(GROUP_NAME)
    if not preloaded:
        return old, []
    if old:
        bpy.data.node_groups.remove(old)
    ng = bpy.data.node_groups.new(GROUP_NAME, "ShaderNodeTree")

    _group_socket(ng, "Z-Depth Enable", "INPUT", "NodeSocketFloat", 0.0)
    _group_socket(ng, "Z-Depth Strength", "INPUT", "NodeSocketFloat",
                  props.z_depth_strength)
    _group_socket(ng, "Z-Depth Midlevel", "INPUT", "NodeSocketFloat",
                  props.z_depth_midlevel)
    _group_socket(ng, "Normal Strength", "INPUT", "NodeSocketFloat",
                  props.normal_strength)
    _group_socket(ng, "Surface", "OUTPUT", "NodeSocketShader")
    _group_socket(ng, "Displacement", "OUTPUT", "NodeSocketVector")
    _group_socket(ng, "Relit", "OUTPUT", "NodeSocketColor")

    nodes, links = ng.nodes, ng.links
    gin = nodes.new("NodeGroupInput")
    gin.location = (-1050, 0)
    gout = nodes.new("NodeGroupOutput")
    gout.location = (650, 0)

    bsdf = nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.location = (350, 120)
    links.new(bsdf.outputs["BSDF"], gout.inputs["Surface"])

    # Texture Coordinate (Generated) so sequences/movies map to the plane UVs
    texcoord = nodes.new("ShaderNodeTexCoord")
    texcoord.location = (-1050, -450)

    y = 420
    tex_nodes = {}
    loaded = []
    for pass_name, img in preloaded:
        loaded.append(pass_name)
        colorspace, label = PASS_STYLE[pass_name]
        try:
            img.colorspace_settings.name = colorspace
        except Exception:
            pass
        node = nodes.new("ShaderNodeTexImage")
        node.image = img
        node.label = label
        node.name = "AMVFX_" + pass_name
        node.location = (-820, y)
        if img.source in ("SEQUENCE", "MOVIE"):
            if pass_name == "relit":
                # Work-area relit lands at 1 + frame_range.start
                # with its actual frame count, not the job count
                # at frame 1 (v0.284.0).
                relit_start, relit_frames = _relit_timing(
                    job, frame_count)
                _apply_image_user(node.image_user, img,
                                  relit_frames,
                                  start_frame=relit_start)
            else:
                _apply_image_user(node.image_user, img, frame_count)
        links.new(texcoord.outputs["Generated"], node.inputs["Vector"])
        tex_nodes[pass_name] = node
        y -= 260

    def link(node, bsdf_input):
        sock = bsdf.inputs.get(bsdf_input)
        if sock:
            links.new(node.outputs["Color"], sock)

    # Base Color: basecolor pass, or the source plate when there is none
    color_src = tex_nodes.get("basecolor") or tex_nodes.get("source")
    if color_src is not None:
        if "ao" in tex_nodes:  # AO multiplies into the base color
            mix = nodes.new("ShaderNodeMixRGB")
            mix.blend_type = "MULTIPLY"
            mix.inputs[0].default_value = 1.0
            mix.location = (40, 330)
            links.new(color_src.outputs["Color"], mix.inputs[1])
            links.new(tex_nodes["ao"].outputs["Color"], mix.inputs[2])
            links.new(mix.outputs["Color"], bsdf.inputs["Base Color"])
        else:
            link(color_src, "Base Color")
    if "roughness" in tex_nodes:
        link(tex_nodes["roughness"], "Roughness")
    if "metallic" in tex_nodes:
        link(tex_nodes["metallic"], "Metallic")
    if "specular" in tex_nodes:
        # Blender 4.x renamed the socket; AMVFX specular is an F0 map, and
        # the Principled socket wants an IOR-level scalar - use luminance.
        spec_sock = bsdf.inputs.get("Specular IOR Level") or \
            bsdf.inputs.get("Specular")
        if spec_sock:
            rgb2bw = nodes.new("ShaderNodeRGBToBW")
            rgb2bw.location = (40, -60)
            links.new(tex_nodes["specular"].outputs["Color"],
                      rgb2bw.inputs["Color"])
            links.new(rgb2bw.outputs["Val"], spec_sock)
    if "normal" in tex_nodes:
        nmap = nodes.new("ShaderNodeNormalMap")
        nmap.location = (40, -300)
        links.new(tex_nodes["normal"].outputs["Color"], nmap.inputs["Color"])
        links.new(gin.outputs["Normal Strength"], nmap.inputs["Strength"])
        links.new(nmap.outputs["Normal"], bsdf.inputs["Normal"])
    if "alpha" in tex_nodes:
        link(tex_nodes["alpha"], "Alpha")
    if "relit" in tex_nodes:
        # The finished relight is exposed on the group output, not
        # fed into the Principled BSDF (that would light it twice).
        # Wire the group node's Relit output to an Emission/Viewer
        # to preview it, or leave it as a reference plate.
        links.new(tex_nodes["relit"].outputs["Color"],
                  gout.inputs["Relit"])

    # ---- Z-depth displacement chain -------------------------------------
    # Depth -> (x Z-Depth Enable) -> Displacement node -> group output.
    # The Displacement node always exists; the Enable input (0/1) turns it
    # off without rewiring, and Strength/Midlevel stay adjustable on the
    # group node in the material tree.
    if "depth" in tex_nodes:
        gate = nodes.new("ShaderNodeMath")
        gate.operation = "MULTIPLY"
        gate.label = "Z-Depth Enable gate"
        gate.location = (40, -560)
        links.new(tex_nodes["depth"].outputs["Color"], gate.inputs[0])
        links.new(gin.outputs["Z-Depth Enable"], gate.inputs[1])

        disp = nodes.new("ShaderNodeDisplacement")
        disp.location = (350, -560)
        links.new(gate.outputs["Value"], disp.inputs["Height"])
        links.new(gin.outputs["Z-Depth Strength"], disp.inputs["Scale"])
        links.new(gin.outputs["Z-Depth Midlevel"], disp.inputs["Midlevel"])
        links.new(disp.outputs["Displacement"], gout.inputs["Displacement"])
    return ng, loaded


def build_plate(context):
    props = context.scene.amvfx
    job, job_error = _job_dir_or_error(context)
    if job_error:
        return None, job_error

    manifest = _job_manifest(job)
    if _job_is_exr_only(job, manifest):
        return None, EXR_ONLY_MESSAGE
    frame_count = _manifest_frames(manifest)
    if frame_count <= 1:
        files = _pass_files(job, "source", manifest) or \
            _pass_files(job, "relit", manifest) or \
            _pass_files(job, "depth", manifest)
        frame_count = max(1, len(files))

    ng, passes = build_group(job, frame_count, props, manifest)
    if not passes:
        return None, ("No AMVFX passes found in that folder — pick a "
                      "job folder with pass sequences (PNG/JPEG/TIFF) "
                      "or per-pass movies (MP4/MOV/WebM/MKV)."
                      + _missing_declared_suffix(job, manifest))

    # material: group node -> material output (surface + displacement)
    mat = bpy.data.materials.get(MAT_NAME) or \
        bpy.data.materials.new(MAT_NAME)
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    gnode = nt.nodes.new("ShaderNodeGroup")
    gnode.node_tree = ng
    gnode.label = "AMVFX passes"
    gnode.location = (-200, 100)
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    out.location = (150, 100)
    nt.links.new(gnode.outputs["Surface"], out.inputs["Surface"])
    if "Displacement" in gnode.outputs:
        nt.links.new(gnode.outputs["Displacement"], out.inputs["Displacement"])
    _set_displacement_method(mat, props.z_depth_enabled)
    if "alpha" in passes:  # transparent plate where alpha exists
        for attr, val in (("blend_method", "BLEND"),
                          ("surface_render_method", "DITHERED")):
            try:
                setattr(mat, attr, val)
            except Exception:
                pass

    # plate object with the source aspect ratio (any sequence format
    # or movie container, not just PNG)
    src_img = None
    for cand in ("source", "relit", "basecolor", "depth"):
        src_img = _load_pass_image(job, cand, frame_count,
                                   props.prefer_mp4, manifest)
        if src_img is not None:
            break
    aspect = 16.0 / 9.0
    if src_img and src_img.size[1]:
        aspect = src_img.size[0] / float(src_img.size[1])

    obj = bpy.data.objects.get(OBJ_NAME)
    if obj is None:
        bpy.ops.mesh.primitive_plane_add(size=2.0,
                                         location=(0.0, 0.0, 0.0))
        obj = context.active_object
        obj.name = OBJ_NAME
    obj.scale = (aspect, 1.0, 1.0)
    if not obj.data.materials:
        obj.data.materials.append(mat)
    else:
        obj.data.materials[0] = mat

    mod = obj.modifiers.get("AMVFX_Subdiv")
    if mod is None:
        mod = obj.modifiers.new("AMVFX_Subdiv", "SUBSURF")
    mod.levels = props.subdiv_levels
    mod.render_levels = props.subdiv_levels
    mod.show_viewport = props.z_depth_enabled
    mod.show_render = props.z_depth_enabled

    _sync_from_props(context)
    fps = _apply_scene_timing(context.scene, manifest, frame_count)
    fps_note = f" at {fps:g} fps" if fps is not None else ""
    msg = (f"Built AMVFX plate: {len(passes)} passes "
           f"({', '.join(passes) if passes else 'none found'}), "
           f"{frame_count} frame(s){fps_note}, Z-Depth "
           f"{'ON' if props.z_depth_enabled else 'off'}."
           + _missing_declared_suffix(job, manifest))
    reveal = "; ".join(note for note in (
        _reveal_plate(context, obj),
        _reveal(context, "viewport")) if note)
    if reveal:
        msg += f" Reveal: {reveal}."
    return obj, msg


def _clear_path_constraints(obj):
    """Remove an object's AMVFX path/aim constraints (Follow Path +
    Damped/Locked Track aimed at the plate) and return how many were
    removed.

    Used when an animated object is re-placed statically (Add Camera
    from Plate, Add Key/Fill/Rim Light): a Follow Path constraint left
    over from an earlier animation would treat the new static
    location as an offset from the curve and shift the object off
    it, so re-placing must clear the animation first — the button
    means "put it back at the panel position, unanimated". Returns 0
    when the object was never animated, so the message stays quiet.
    """
    removed = 0
    for con in list(obj.constraints):
        if con.name in (FOLLOW_CONSTRAINT_NAME, AIM_CONSTRAINT_NAME):
            obj.constraints.remove(con)
            removed += 1
    return removed


def build_camera(context):
    """Camera-from-plate (roadmap backlog #2): a camera matched to the
    source plate, so editors can plan moves against the shot.

    * creates (or reuses) an AMVFX_Camera and makes it the scene camera,
    * sets the render resolution to the plate's pixel size,
    * shows the source plate as the camera's background image
      (FIT frame method, full opacity, behind the scene),
    * frames the 2-unit plate plane from the camera's vertical FOV.
    """
    import math

    props = context.scene.amvfx
    job, job_error = _job_dir_or_error(context)
    if job_error:
        return None, job_error

    manifest = _job_manifest(job)
    if _job_is_exr_only(job, manifest):
        return None, EXR_ONLY_MESSAGE
    frame_count = _manifest_frames(manifest)

    # plate image: the manifest-declared sequence format or movie
    # file only (the toggle breaks ties for legacy jobs only)
    img = None
    for cand in ("source", "relit", "basecolor", "depth"):
        img = _load_pass_image(job, cand, frame_count,
                               props.prefer_mp4, manifest)
        if img is not None:
            break
    if img is None:
        return None, ("No source plate found in the job folder."
                      + _missing_declared_suffix(job, manifest))
    # (frame duration/offset live on each image USER, set below on
    # the background image — the Image datablock has neither.)
    if not img.size[0] or not img.size[1]:
        return None, "Source plate has no size - cannot match a camera."
    width, height = img.size[0], img.size[1]

    cam_data = bpy.data.cameras.get(CAM_NAME) or \
        bpy.data.cameras.new(CAM_NAME)
    cam_data.show_background_images = True
    # replace any earlier AMVFX background image on this camera
    for bg in list(cam_data.background_images):
        if bg.image is not None and bg.image.name == img.name:
            cam_data.background_images.remove(bg)
    bg = cam_data.background_images.new()
    bg.image = img
    bg.frame_method = "FIT"
    if img.source in ("SEQUENCE", "MOVIE") and \
            getattr(bg, "image_user", None) is not None:
        _apply_image_user(bg.image_user, img, frame_count)
    bg.alpha = 1.0
    bg.depth = "BACK"

    obj = bpy.data.objects.get(CAM_NAME)
    if obj is None:
        obj = bpy.data.objects.new(CAM_NAME, cam_data)
        context.collection.objects.link(obj)
    else:
        obj.data = cam_data
    context.scene.camera = obj
    # A stale Follow Path constraint from an earlier camera animation
    # would treat the static placement below as an offset from the
    # curve and shift the camera off it — clear the animation first
    # (see _clear_path_constraints).
    cleared = _clear_path_constraints(obj)

    scene = context.scene
    scene.render.resolution_x = width
    scene.render.resolution_y = height
    scene.render.resolution_percentage = 100
    _apply_scene_timing(scene, manifest, frame_count)

    # frame the plate plane (2 units tall, centred on the origin):
    # distance so the plane height fits the vertical FOV, +10% margin
    dist = _camera_distance(cam_data.angle_x, width, height)
    obj.location = (0.0, 0.0, dist)
    obj.rotation_euler = (0.0, 0.0, 0.0)  # looks down -Z, at the plate
    cam_data.clip_end = max(100.0, dist * 10.0)
    note = " (previous path animation cleared)" if cleared else ""
    return (obj, f"Camera from plate: {width}x{height}, "
                 f"background = {img.name}, distance {dist:.2f}.{note}")


def build_ground_plane(context):
    """Ground plane (roadmap camera-rig track, next stone after
    camera-from-plate): a horizontal floor at the plate's bottom edge,
    so editors can stand the shot on something and judge light
    direction and contact shadows against the plate.

    * creates (or reuses) an AMVFX_Ground object,
    * width matches the plate (2 * aspect), depth from the panel prop,
    * sits at y = -1 (the plate plane is 2 units tall, centred on the
      origin) and extends from the plate toward the camera (+Z),
    * gets a simple dark, fully rough Principled material.
    """
    import math

    props = context.scene.amvfx
    plate = bpy.data.objects.get(OBJ_NAME)
    aspect = 16.0 / 9.0
    if plate is not None and plate.scale[0]:
        aspect = plate.scale[0]  # the plate's X scale is its aspect ratio
    depth = max(0.5, props.ground_depth)

    obj = bpy.data.objects.get(GROUND_NAME)
    if obj is None:
        bpy.ops.mesh.primitive_plane_add(size=2.0,
                                         location=(0.0, -1.0, depth / 2.0))
        obj = context.active_object
        obj.name = GROUND_NAME
    # -90 deg about X: the face normal points up (+Y) and the plane's
    # local Y extent runs along world Z, toward the camera.
    obj.rotation_euler = (-math.pi / 2.0, 0.0, 0.0)
    obj.location = (0.0, -1.0, depth / 2.0)
    obj.scale = (aspect, depth / 2.0, 1.0)

    mat = bpy.data.materials.get(GROUND_MAT_NAME) or \
        bpy.data.materials.new(GROUND_MAT_NAME)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    if bsdf is not None:
        bsdf.inputs["Base Color"].default_value = (0.05, 0.05, 0.05, 1.0)
        rough = bsdf.inputs.get("Roughness")
        if rough is not None:
            rough.default_value = 1.0
    if not obj.data.materials:
        obj.data.materials.append(mat)
    else:
        obj.data.materials[0] = mat
    return (obj, f"Ground plane: {2.0 * aspect:.2f} wide, {depth:.1f} "
                 f"deep, at the plate's bottom edge.")


def _layer_band_mask(nt, depth_node, lo, hi, feather):
    """Alpha mask for one depth band, as shader nodes.

    Ramps up from lo to lo+feather and back down from hi-feather to hi
    (two clamped Map Range nodes multiplied), so neighbouring layers
    overlap softly instead of cutting a hard line through the subject.
    Returns the Math (MULTIPLY) node whose Value output is the mask.
    """
    nodes, links = nt.nodes, nt.links
    up = nodes.new("ShaderNodeMapRange")
    up.label = "Band ramp up"
    up.clamp = True
    up.inputs["Value"].default_value = 0.0
    up.inputs["From Min"].default_value = lo
    up.inputs["From Max"].default_value = lo + feather
    up.inputs["To Min"].default_value = 0.0
    up.inputs["To Max"].default_value = 1.0
    links.new(depth_node.outputs["Color"], up.inputs["Value"])
    down = nodes.new("ShaderNodeMapRange")
    down.label = "Band ramp down"
    down.clamp = True
    down.inputs["Value"].default_value = 0.0
    down.inputs["From Min"].default_value = hi - feather
    down.inputs["From Max"].default_value = hi
    down.inputs["To Min"].default_value = 1.0
    down.inputs["To Max"].default_value = 0.0
    links.new(depth_node.outputs["Color"], down.inputs["Value"])
    mult = nodes.new("ShaderNodeMath")
    mult.operation = "MULTIPLY"
    mult.label = "Band mask"
    links.new(up.outputs["Result"], mult.inputs[0])
    links.new(down.outputs["Result"], mult.inputs[1])
    return mult


def _clear_layers():
    """Remove earlier AMVFX_Layer_* objects and materials (re-run reuse)."""
    for obj in list(bpy.data.objects):
        if obj.name.startswith(LAYER_PREFIX):
            bpy.data.objects.remove(obj, do_unlink=True)
    for mat in list(bpy.data.materials):
        if mat.name.startswith(LAYER_MAT_PREFIX):
            bpy.data.materials.remove(mat)


def build_depth_layers(context):
    """Depth-layer parallax stage (roadmap camera-rig track, next stone
    after the ground plane): split the plate into N depth bands, each
    on its own plane spaced along Z, so a camera move shows real
    parallax — the standard 2.5D photo workflow (3-5 layers, space on
    Z, rescale pushed layers by the distance ratio, animate the camera
    only).

    * each layer's material shows the source plate masked to its depth
      band (soft Map Range ramps on the depth pass, so bands overlap
      instead of cutting hard lines),
    * AMVFX depth is disparity-like (1 = near): near bands sit closer
      to the camera (+Z) and far bands behind the plate,
    * every layer is rescaled by (camera distance - z) / camera
      distance, so the framing matches the original plate — a layer
      pushed back looks the same size, it just moves slower,
    * re-running clears the old layers first (no duplicates),
    * needs the source + depth passes in the job folder (image
      sequence or per-pass movie, any Output Module format; video
      jobs animate with the frame).
    """
    props = context.scene.amvfx
    job, job_error = _job_dir_or_error(context)
    if job_error:
        return None, job_error

    manifest = _job_manifest(job)
    if _job_is_exr_only(job, manifest):
        return None, EXR_ONLY_MESSAGE
    frame_count = _manifest_frames(manifest)

    src_img = _load_pass_image(job, "source", frame_count,
                               props.prefer_mp4, manifest)
    depth_img = _load_pass_image(job, "depth", frame_count,
                                 props.prefer_mp4, manifest)
    if src_img is None:
        return None, "No source plate found in the job folder."
    if depth_img is None:
        return None, ("No depth pass found in the job folder — generate "
                      "the depth pass first.")
    if not src_img.size[0] or not src_img.size[1]:
        return None, "Source plate has no size - cannot build the stage."
    aspect = src_img.size[0] / float(src_img.size[1])

    # Camera distance for the framing rescale: the AMVFX camera's if it
    # exists, else the same framing distance build_camera() computes
    # for a default 50mm lens (~3.0 units for a 2-unit-tall plate).
    cam = bpy.data.objects.get(CAM_NAME)
    dist = float(cam.location.z) if cam is not None and cam.location.z > 0.5 \
        else 3.0

    n = max(2, props.depth_layers)
    spread = max(0.2, props.depth_spread)
    width = 1.0 / n
    feather = width * 0.25

    _clear_layers()
    made = []
    for i in range(n):
        # Band centre: depth 1 = near, so layer 0 is the nearest band.
        centre = 1.0 - (i + 0.5) / n
        lo, hi = centre - width / 2.0, centre + width / 2.0
        z = (centre - 0.5) * spread
        # Rescale so the layer still fills the frame from the camera:
        # nearer layers shrink, farther layers grow (distance ratio).
        factor = max(0.05, (dist - z) / dist)

        mat_name = f"{LAYER_MAT_PREFIX}_{i:02d}"
        mat = bpy.data.materials.new(mat_name)
        mat.use_nodes = True
        nt = mat.node_tree
        nt.nodes.clear()
        texcoord = nt.nodes.new("ShaderNodeTexCoord")
        texcoord.location = (-700, 0)
        src_node = nt.nodes.new("ShaderNodeTexImage")
        src_node.image = src_img
        src_node.label = "Source (original plate)"
        src_node.location = (-450, 200)
        try:
            src_node.image.colorspace_settings.name = "sRGB"
        except Exception:
            pass
        depth_node = nt.nodes.new("ShaderNodeTexImage")
        depth_node.image = depth_img
        depth_node.label = "Depth (Z)"
        depth_node.location = (-450, -200)
        try:
            depth_node.image.colorspace_settings.name = "Non-Color"
        except Exception:
            pass
        for tex_node in (src_node, depth_node):
            nt.links.new(texcoord.outputs["Generated"],
                         tex_node.inputs["Vector"])
            if tex_node.image.source in ("SEQUENCE", "MOVIE"):
                _apply_image_user(tex_node.image_user,
                                  tex_node.image, frame_count)
        mask = _layer_band_mask(nt, depth_node, lo, hi, feather)
        mask.location = (-150, -200)
        bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
        bsdf.location = (150, 100)
        nt.links.new(src_node.outputs["Color"],
                     bsdf.inputs["Base Color"])
        nt.links.new(mask.outputs["Value"], bsdf.inputs["Alpha"])
        out = nt.nodes.new("ShaderNodeOutputMaterial")
        out.location = (450, 100)
        nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
        # Transparent planes: same render method as the plate material.
        for attr, val in (("blend_method", "BLEND"),
                          ("surface_render_method", "DITHERED")):
            try:
                setattr(mat, attr, val)
            except Exception:
                pass

        obj_name = f"{LAYER_PREFIX}_{i:02d}"
        bpy.ops.mesh.primitive_plane_add(size=2.0, location=(0.0, 0.0, z))
        obj = context.active_object
        obj.name = obj_name
        obj.scale = (aspect * factor, factor, 1.0)
        obj.data.materials.append(mat)
        made.append(obj)
    return (made, f"Depth-layer stage: {n} layers, spread {spread:.1f}, "
                  f"camera distance {dist:.2f} (layers rescaled to hold "
                  f"the plate framing).")


def build_key_light(context):
    """Light-direction overlay (roadmap camera-rig track, next stone
    after the depth-layer stage): a Sun key light aimed at the plate
    from the panel's azimuth/elevation, plus a cone arrow showing
    where the light comes from.

    * creates (or reuses) an AMVFX_KeyLight Sun light — a Sun is
      directional, so its location does not affect the render (Blender
      manual); it is placed out on the light side so the viewport gizmo
      sits where the light comes from,
    * the light shines along its local -Z, so it is aimed with
      ``Vector(direction).to_track_quat('-Z', 'Y')``,
    * creates (or reuses) an AMVFX_LightArrow cone between the light
      and the plate, apex pointing along the light-travel direction,
      in the panel gel's colour — pale warm by default, the warm
      half of the warm-key / cool-fill split — so the direction
      reads in the viewport at a glance and the arrow still shows
      which light is which. The Sun takes the same gel, so the
      arrow never lies about the colour the key throws at the face,
    * defaults are the classic three-point key: azimuth 315
      (front-left, 45 deg off the camera axis) and elevation 45
      (see docs/depth-3d-lighting-guide.md for the sources),
    * re-running re-aims the same objects (no duplicates), and removes
      a stale arc curve + step empties left by an earlier animation
      (v0.16.0: re-placing used to orphan them in the scene).

    The direction math is the same as amvfx/lighting.py (the add-on
    ships standalone, so the two formulas are duplicated here):
    position = (sin(az)*cos(el), sin(el), cos(az)*cos(el)) with
    azimuth 0 = straight in front of the plate (camera side, +Z),
    increasing toward camera-right; travel direction = -position.
    """
    import math

    from mathutils import Vector

    props = context.scene.amvfx
    az = math.radians(max(0.0, min(360.0, props.light_azimuth)))
    el = math.radians(max(5.0, min(89.0, props.light_elevation)))
    pos = Vector((math.sin(az) * math.cos(el),
                  math.sin(el),
                  math.cos(az) * math.cos(el)))
    direction = -pos  # the light travels from the light toward the subject

    light_data = bpy.data.lights.get(KEY_LIGHT_NAME) or \
        bpy.data.lights.new(KEY_LIGHT_NAME, "SUN")
    light_data.energy = _scaled_energy(props.light_strength,
                                        props.master_dimmer)
    # The Sun takes the panel gel too, not just its arrow: the key
    # is the light the face actually sees, so a pale-warm arrow over
    # a white Sun would be a lie about the colour in the render.
    # Re-running with a different gel re-colours the same light (no
    # duplicates), and "None (white)" is plain (1, 1, 1).
    light_data.color = GEL_RGB[props.light_gel]
    obj = bpy.data.objects.get(KEY_LIGHT_NAME)
    if obj is None:
        obj = bpy.data.objects.new(KEY_LIGHT_NAME, light_data)
        context.collection.objects.link(obj)
    else:
        obj.data = light_data
    # A stale Follow Path constraint from an earlier arc animation
    # would treat the static placement below as an offset from the
    # curve and shift the light off it — clear the animation first
    # (see _clear_path_constraints).
    cleared = _clear_path_constraints(obj)
    # The arc curve + step empties are animation artifacts too: an
    # earlier "Animate Key Light on Arc" built them, and the static
    # light no longer follows them — leaving them behind would strand
    # a dead curve in the scene. Re-placing the static light removes
    # its stale arc as well as its constraints (v0.16.0).
    _clear_light_path()
    obj.location = pos * 5.0
    obj.rotation_mode = "QUATERNION"
    obj.rotation_quaternion = direction.to_track_quat("-Z", "Y")

    arrow = bpy.data.objects.get(ARROW_NAME)
    if arrow is None:
        bpy.ops.mesh.primitive_cone_add(vertices=16, radius1=0.12,
                                        radius2=0.0, depth=0.7,
                                        location=tuple(pos * 2.2))
        arrow = context.active_object
        arrow.name = ARROW_NAME
    arrow.location = pos * 2.2
    # Planning gizmo: never in the final render.
    try:
        arrow.hide_render = True
    except Exception:
        pass
    arrow.rotation_mode = "QUATERNION"
    # cone apex is +Z: aim +Z along the travel direction
    arrow.rotation_quaternion = direction.to_track_quat("Z", "Y")
    mat = bpy.data.materials.get(ARROW_MAT_NAME) or \
        bpy.data.materials.new(ARROW_MAT_NAME)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    if bsdf is not None:
        # The arrow takes the panel gel, not a fixed yellow: the
        # default gel IS pale warm (the colour the arrow already
        # was, lightened), so the default look is close to before —
        # but the arrow must follow the gel, or it would stop
        # showing which light is which the moment an editor picks
        # another colour.
        bsdf.inputs["Base Color"].default_value = \
            (*GEL_RGB[props.light_gel], 1.0)
        rough = bsdf.inputs.get("Roughness")
        if rough is not None:
            rough.default_value = 0.5
    if not arrow.data.materials:
        arrow.data.materials.append(mat)
    else:
        arrow.data.materials[0] = mat

    az_deg = math.degrees(az)
    el_deg = math.degrees(el)
    label = ("front", "front-right", "right", "back-right",
             "back", "back-left", "left",
             "front-left")[int(round(az_deg / 45.0)) % 8]
    note = " (previous arc animation cleared)" if cleared else ""
    return (obj, f"Key light: {label}, {el_deg:.0f} deg above "
                 f"(az {az_deg:.0f} deg), strength "
                 f"{props.light_strength:.1f}, "
                 f"{GEL_LABEL[props.light_gel]} gel.{note}")


def build_fill_light(context):
    """Fill light (roadmap camera-rig track, next stone after the key
    light's arc animation): the second half of the three-point rig —
    a Sun fill light on the opposite side of the camera from the key,
    plus a cone arrow showing where the fill comes from.

    * creates (or reuses) an AMVFX_FillLight Sun light — a Sun is
      directional, so its location does not affect the render (Blender
      manual); it is placed out on the fill side so the viewport gizmo
      sits where the light comes from,
    * the light shines along its local -Z, so it is aimed with
      ``Vector(direction).to_track_quat('-Z', 'Y')``,
    * creates (or reuses) an AMVFX_FillArrow cone between the light
      and the plate, apex pointing along the light-travel direction,
      in the panel gel's colour — pale cool by default, the cool
      half of the warm-key / cool-fill split — so the two lights
      read apart in the viewport at a glance. The Sun takes the
      same gel, so the arrow never lies about the colour the fill
      throws at the shadow side,
    * defaults are the classic three-point fill: azimuth 45
      (front-right, opposite the 315 key), elevation 30 (lower than
      the key, near camera height) and strength 1.5 — half the key's
      3.0, the standard 2:1 key:fill ratio (see
      docs/depth-3d-lighting-guide.md for the sources),
    * re-running re-aims the same objects (no duplicates), and clears
      any stale arc-animation constraints first, so re-placing the
      static fill after animating it cannot leave it offset off its
      arc (see _clear_path_constraints), and removes the stale arc
      curve + step empties the animation left behind (v0.16.0:
      re-placing used to orphan them in the scene).

    The direction math is the same as amvfx/lighting.py (the add-on
    ships standalone, so the two formulas are duplicated here):
    position = (sin(az)*cos(el), sin(el), cos(az)*cos(el)) with
    azimuth 0 = straight in front of the plate (camera side, +Z),
    increasing toward camera-right; travel direction = -position.
    """
    import math

    from mathutils import Vector

    props = context.scene.amvfx
    az = math.radians(max(0.0, min(360.0, props.fill_azimuth)))
    el = math.radians(max(5.0, min(89.0, props.fill_elevation)))
    pos = Vector((math.sin(az) * math.cos(el),
                  math.sin(el),
                  math.cos(az) * math.cos(el)))
    direction = -pos  # the light travels from the light toward the subject

    light_data = bpy.data.lights.get(FILL_LIGHT_NAME) or \
        bpy.data.lights.new(FILL_LIGHT_NAME, "SUN")
    light_data.energy = _scaled_energy(props.fill_strength,
                                        props.master_dimmer)
    # The Sun takes the panel gel too, not just its arrow: the fill
    # is the light the shadow side actually sees, so a pale-cool
    # arrow over a white Sun would be a lie about the colour in the
    # render. Re-running with a different gel re-colours the same
    # light (no duplicates), and "None (white)" is plain (1, 1, 1).
    light_data.color = GEL_RGB[props.fill_gel]
    obj = bpy.data.objects.get(FILL_LIGHT_NAME)
    if obj is None:
        obj = bpy.data.objects.new(FILL_LIGHT_NAME, light_data)
        context.collection.objects.link(obj)
    else:
        obj.data = light_data
    # A stale Follow Path constraint from an earlier arc animation
    # would treat the static placement below as an offset from the
    # curve and shift the light off it — clear the animation first
    # (see _clear_path_constraints).
    cleared = _clear_path_constraints(obj)
    # The arc curve + step empties are animation artifacts too (see
    # build_key_light): re-placing the static fill removes its stale
    # arc as well as its constraints (v0.16.0).
    _clear_fill_path()
    obj.location = pos * 5.0
    obj.rotation_mode = "QUATERNION"
    obj.rotation_quaternion = direction.to_track_quat("-Z", "Y")

    arrow = bpy.data.objects.get(FILL_ARROW_NAME)
    if arrow is None:
        bpy.ops.mesh.primitive_cone_add(vertices=16, radius1=0.12,
                                        radius2=0.0, depth=0.7,
                                        location=tuple(pos * 2.2))
        arrow = context.active_object
        arrow.name = FILL_ARROW_NAME
    arrow.location = pos * 2.2
    # Planning gizmo: never in the final render.
    try:
        arrow.hide_render = True
    except Exception:
        pass
    arrow.rotation_mode = "QUATERNION"
    # cone apex is +Z: aim +Z along the travel direction
    arrow.rotation_quaternion = direction.to_track_quat("Z", "Y")
    mat = bpy.data.materials.get(FILL_ARROW_MAT_NAME) or \
        bpy.data.materials.new(FILL_ARROW_MAT_NAME)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    if bsdf is not None:
        # The arrow takes the panel gel, not a fixed cool blue: the
        # default gel IS pale cool (the colour the arrow already
        # was, lightened), so the default look is close to before —
        # but the arrow must follow the gel, or it would stop
        # showing which light is which the moment an editor picks
        # another colour.
        bsdf.inputs["Base Color"].default_value = \
            (*GEL_RGB[props.fill_gel], 1.0)
        rough = bsdf.inputs.get("Roughness")
        if rough is not None:
            rough.default_value = 0.5
    if not arrow.data.materials:
        arrow.data.materials.append(mat)
    else:
        arrow.data.materials[0] = mat

    az_deg = math.degrees(az)
    el_deg = math.degrees(el)
    label = ("front", "front-right", "right", "back-right",
             "back", "back-left", "left",
             "front-left")[int(round(az_deg / 45.0)) % 8]
    note = " (previous arc animation cleared)" if cleared else ""
    return (obj, f"Fill light: {label}, {el_deg:.0f} deg above "
                 f"(az {az_deg:.0f} deg), strength "
                 f"{props.fill_strength:.1f} — half the key, the "
                 f"2:1 key:fill ratio, "
                 f"{GEL_LABEL[props.fill_gel]} gel.{note}")


def build_rim_light(context):
    """Back/rim light (roadmap camera-rig track, next stone after the
    fill light's arc animation): the third light of the three-point
    rig — a Sun rim light behind the subject, plus a cone arrow
    showing where the rim comes from.

    * creates (or reuses) an AMVFX_RimLight Sun light — a Sun is
      directional, so its location does not affect the render (Blender
      manual); it is placed out behind the subject so the viewport
      gizmo sits where the light comes from,
    * the light shines along its local -Z, so it is aimed with
      ``Vector(direction).to_track_quat('-Z', 'Y')``,
    * creates (or reuses) an AMVFX_RimArrow cone between the light
      and the plate, apex pointing along the light-travel direction,
      in the panel gel's colour — warm orange by default, the colour
      the arrow already was — so the three lights read apart in the
      viewport at a glance (and a warm rim is the common look). The
      Sun takes the same gel, so the arrow never lies about the
      colour the rim throws at the hair and shoulders,
    * defaults are the classic three-point rim: azimuth 225
      (back-left, on the same side as the 315 key, about 45 degrees
      behind the subject — Campus Technology's explicit angle; some
      guides put the rim opposite the key, see
      docs/depth-3d-lighting-guide.md), elevation 45 (above head
      height, so it traces the hair and shoulders) and strength 1.5
      — half the key's 3.0, the usual back-light starting level,
    * re-running re-aims the same objects (no duplicates), and clears
      any stale arc-animation constraints first, so re-placing the
      static rim after animating it cannot leave it offset off its
      arc (see _clear_path_constraints), and removes the stale arc
      curve + step empties the animation left behind (v0.16.0:
      re-placing used to orphan them in the scene).

    The direction math is the same as amvfx/lighting.py (the add-on
    ships standalone, so the two formulas are duplicated here):
    position = (sin(az)*cos(el), sin(el), cos(az)*cos(el)) with
    azimuth 0 = straight in front of the plate (camera side, +Z),
    increasing toward camera-right; travel direction = -position.
    """
    import math

    from mathutils import Vector

    props = context.scene.amvfx
    az = math.radians(max(0.0, min(360.0, props.rim_azimuth)))
    el = math.radians(max(5.0, min(89.0, props.rim_elevation)))
    pos = Vector((math.sin(az) * math.cos(el),
                  math.sin(el),
                  math.cos(az) * math.cos(el)))
    direction = -pos  # the light travels from the light toward the subject

    light_data = bpy.data.lights.get(RIM_LIGHT_NAME) or \
        bpy.data.lights.new(RIM_LIGHT_NAME, "SUN")
    light_data.energy = _scaled_energy(props.rim_strength,
                                        props.master_dimmer)
    # The Sun takes the panel gel too, not just its arrow: the rim
    # is the light the hair and shoulders actually see, so a warm
    # orange arrow over a white Sun would be a lie about the colour
    # in the render. Re-running with a different gel re-colours the
    # same light (no duplicates), and "None (white)" is plain
    # (1, 1, 1).
    light_data.color = GEL_RGB[props.rim_gel]
    obj = bpy.data.objects.get(RIM_LIGHT_NAME)
    if obj is None:
        obj = bpy.data.objects.new(RIM_LIGHT_NAME, light_data)
        context.collection.objects.link(obj)
    else:
        obj.data = light_data
    # A stale Follow Path constraint from an earlier arc animation
    # would treat the static placement below as an offset from the
    # curve and shift the light off it — clear the animation first
    # (see _clear_path_constraints).
    cleared = _clear_path_constraints(obj)
    # The arc curve + step empties are animation artifacts too (see
    # build_key_light): re-placing the static rim removes its stale
    # arc as well as its constraints (v0.16.0).
    _clear_rim_path()
    obj.location = pos * 5.0
    obj.rotation_mode = "QUATERNION"
    obj.rotation_quaternion = direction.to_track_quat("-Z", "Y")

    arrow = bpy.data.objects.get(RIM_ARROW_NAME)
    if arrow is None:
        bpy.ops.mesh.primitive_cone_add(vertices=16, radius1=0.12,
                                        radius2=0.0, depth=0.7,
                                        location=tuple(pos * 2.2))
        arrow = context.active_object
        arrow.name = RIM_ARROW_NAME
    arrow.location = pos * 2.2
    # Planning gizmo: never in the final render.
    try:
        arrow.hide_render = True
    except Exception:
        pass
    arrow.rotation_mode = "QUATERNION"
    # cone apex is +Z: aim +Z along the travel direction
    arrow.rotation_quaternion = direction.to_track_quat("Z", "Y")
    mat = bpy.data.materials.get(RIM_ARROW_MAT_NAME) or \
        bpy.data.materials.new(RIM_ARROW_MAT_NAME)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    if bsdf is not None:
        # The arrow takes the panel gel, not a fixed warm orange:
        # the default gel IS orange (the colour the arrow already
        # was), so the default look is unchanged — but the arrow
        # must follow the gel, or it would stop showing which light
        # is which the moment an editor picks another colour.
        bsdf.inputs["Base Color"].default_value = \
            (*GEL_RGB[props.rim_gel], 1.0)
        rough = bsdf.inputs.get("Roughness")
        if rough is not None:
            rough.default_value = 0.5
    if not arrow.data.materials:
        arrow.data.materials.append(mat)
    else:
        arrow.data.materials[0] = mat

    az_deg = math.degrees(az)
    el_deg = math.degrees(el)
    label = ("front", "front-right", "right", "back-right",
             "back", "back-left", "left",
             "front-left")[int(round(az_deg / 45.0)) % 8]
    note = " (previous arc animation cleared)" if cleared else ""
    return (obj, f"Rim light: {label}, {el_deg:.0f} deg above "
                 f"(az {az_deg:.0f} deg), strength "
                 f"{props.rim_strength:.1f} — half the key, the "
                 f"back-light starting level, "
                 f"{GEL_LABEL[props.rim_gel]} gel.{note}")


def build_background_light(context):
    """Background light (roadmap camera-rig track, next stone after
    the rim light's arc animation): the fourth light of the
    four-point rig — a Sun background light washing the backdrop
    behind the subject, plus a cone arrow showing where the wash
    comes from.

    * creates (or reuses) an AMVFX_BgLight Sun light — a Sun is
      directional, so its location does not affect the render
      (Blender manual); it is placed out on the background side so
      the viewport gizmo sits where the light comes from,
    * the light shines along its local -Z, so it is aimed with
      ``Vector(direction).to_track_quat('-Z', 'Y')``,
    * creates (or reuses) an AMVFX_BgArrow cone between the light
      and the plate, apex pointing along the light-travel direction,
      in a green material — the key's arrow is yellow, the fill's
      is cool blue and the rim's is warm orange, so the four lights
      read apart in the viewport at a glance,
    * defaults are the classic four-point background wash: azimuth 0
      (straight in front, camera side), elevation 20 (low, near
      floor level, so it washes the backdrop instead of shaping
      the subject) and strength 1.0 — a third of the key's 3.0, a
      wash that lifts the backdrop without competing with the
      subject lighting (see docs/depth-3d-lighting-guide.md for
      the sources),
    * re-running re-aims the same objects (no duplicates), and clears
      any stale arc-animation constraints first, so re-placing the
      static background light after animating it cannot leave it
      offset off its arc (see _clear_path_constraints), and removes
      the stale arc curve + step empties the animation left behind
      (v0.16.0: re-placing used to orphan them in the scene).

    Why the wash sits in front, not behind the plate: a Sun's
    position does not affect the render, only its direction — and
    the backdrop the camera sees is lit by light travelling toward
    it (-Z). A light placed behind the plate would light only the
    backs of the depth layers, which the camera never sees. The
    panel azimuth stays adjustable, so an editor who wants the
    wash to come in from a side just sets it.

    The direction math is the same as amvfx/lighting.py (the add-on
    ships standalone, so the two formulas are duplicated here):
    position = (sin(az)*cos(el), sin(el), cos(az)*cos(el)) with
    azimuth 0 = straight in front of the plate (camera side, +Z),
    increasing toward camera-right; travel direction = -position.
    """
    import math

    from mathutils import Vector

    props = context.scene.amvfx
    az = math.radians(max(0.0, min(360.0, props.bg_azimuth)))
    el = math.radians(max(5.0, min(89.0, props.bg_elevation)))
    pos = Vector((math.sin(az) * math.cos(el),
                  math.sin(el),
                  math.cos(az) * math.cos(el)))
    direction = -pos  # the light travels from the light toward the subject

    light_data = bpy.data.lights.get(BG_LIGHT_NAME) or \
        bpy.data.lights.new(BG_LIGHT_NAME, "SUN")
    light_data.energy = _scaled_energy(props.bg_strength,
                                        props.master_dimmer)
    # The Sun takes the panel gel too, not just its arrow: the wash
    # is the light the backdrop actually sees, so a green arrow over
    # a white Sun would be a lie about the colour in the render.
    # Re-running with a different gel re-colours the same light (no
    # duplicates), and "None (white)" is plain (1, 1, 1).
    light_data.color = GEL_RGB[props.bg_gel]
    obj = bpy.data.objects.get(BG_LIGHT_NAME)
    if obj is None:
        obj = bpy.data.objects.new(BG_LIGHT_NAME, light_data)
        context.collection.objects.link(obj)
    else:
        obj.data = light_data
    # A stale Follow Path constraint from an earlier arc animation
    # would treat the static placement below as an offset from the
    # curve and shift the light off it — clear the animation first
    # (see _clear_path_constraints).
    cleared = _clear_path_constraints(obj)
    # The arc curve + step empties are animation artifacts too (see
    # build_key_light): re-placing the static background light
    # removes its stale arc as well as its constraints (v0.16.0).
    _clear_background_path()
    obj.location = pos * 5.0
    obj.rotation_mode = "QUATERNION"
    obj.rotation_quaternion = direction.to_track_quat("-Z", "Y")

    arrow = bpy.data.objects.get(BG_ARROW_NAME)
    if arrow is None:
        bpy.ops.mesh.primitive_cone_add(vertices=16, radius1=0.12,
                                        radius2=0.0, depth=0.7,
                                        location=tuple(pos * 2.2))
        arrow = context.active_object
        arrow.name = BG_ARROW_NAME
    arrow.location = pos * 2.2
    # Planning gizmo: never in the final render.
    try:
        arrow.hide_render = True
    except Exception:
        pass
    arrow.rotation_mode = "QUATERNION"
    # cone apex is +Z: aim +Z along the travel direction
    arrow.rotation_quaternion = direction.to_track_quat("Z", "Y")
    mat = bpy.data.materials.get(BG_ARROW_MAT_NAME) or \
        bpy.data.materials.new(BG_ARROW_MAT_NAME)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    if bsdf is not None:
        # The arrow takes the panel gel, not a fixed green: the
        # default gel IS green (the colour the arrow already was),
        # so the default look is unchanged — but the arrow must
        # follow the gel, or it would stop showing which light is
        # which the moment an editor picks another colour.
        bsdf.inputs["Base Color"].default_value = \
            (*GEL_RGB[props.bg_gel], 1.0)
        rough = bsdf.inputs.get("Roughness")
        if rough is not None:
            rough.default_value = 0.5
    if not arrow.data.materials:
        arrow.data.materials.append(mat)
    else:
        arrow.data.materials[0] = mat

    az_deg = math.degrees(az)
    el_deg = math.degrees(el)
    label = ("front", "front-right", "right", "back-right",
             "back", "back-left", "left",
             "front-left")[int(round(az_deg / 45.0)) % 8]
    note = " (previous arc animation cleared)" if cleared else ""
    return (obj, f"Background light: {label}, {el_deg:.0f} deg above "
                 f"(az {az_deg:.0f} deg), strength "
                 f"{props.bg_strength:.1f} — a third of the key, the "
                 f"backdrop wash, {GEL_LABEL[props.bg_gel]} gel.{note}")


def build_second_background_light(context):
    """Second background wash (roadmap camera-rig track, next stone
    after the practical lamp's arc animation): the second head of
    the background wash — a Sun background light from the other
    side of the stage, plus a cone arrow showing where the wash
    comes from.

    * creates (or reuses) an AMVFX_BgLight2 Sun light — a Sun is
      directional, so its location does not affect the render
      (Blender manual); it is placed out on the far side so the
      viewport gizmo sits where the wash comes from,
    * the light shines along its local -Z, so it is aimed with
      ``Vector(direction).to_track_quat('-Z', 'Y')``,
    * creates (or reuses) an AMVFX_Bg2Arrow cone between the light
      and the plate, apex pointing along the light-travel direction,
      in the panel gel's colour — magenta by default, the first
      wash's green against it, so the two washes read apart in the
      viewport at a glance, and magenta is the gelled second wash
      of the studio guides (a blue gel on one side and a purple gel
      on the other is the colour-split background). The Sun takes
      the same gel, so the arrow never lies about the colour the
      wash throws,
    * defaults are the second head of the even background pair:
      azimuth 180 (directly behind the plate — the other side of
      the stage from the first wash), elevation 20 (low, near
      floor level, like the first wash) and strength 1.0 — the
      SAME as the first wash, because an evenly lit backdrop needs
      two heads delivering the same amount of light (see
      docs/depth-3d-lighting-guide.md for the sources),
    * re-running re-aims the same objects (no duplicates), and clears
      any stale arc-animation constraints first, so re-placing the
      static second wash after animating it cannot leave it
      offset off its arc (see _clear_path_constraints), and removes
      the stale arc curve + step empties the animation left behind
      — built in from the start, the v0.13.0/v0.16.0/v0.17.0 lesson,
      not fixed later.

    The honest limit, stated here and in the guide: a Sun behind the
    plate cannot light the plate's front faces — the backdrop the
    camera sees is lit by light travelling toward it (-Z), so a wash
    from behind lights only the backs of the depth-layer planes
    (which the camera never sees) and the ground plane in front of
    the plate. Its visible job on the stage is the floor pool in
    front of the plate — light spilling onto the floor from behind
    the subject — plus the separation a second head gives the
    backdrop from the other side. It is a back wash, not a second
    front wash.

    The direction math is the same as amvfx/lighting.py (the add-on
    ships standalone, so the two formulas are duplicated here):
    position = (sin(az)*cos(el), sin(el), cos(az)*cos(el)) with
    azimuth 0 = straight in front of the plate (camera side, +Z),
    increasing toward camera-right; travel direction = -position.
    """
    import math

    from mathutils import Vector

    props = context.scene.amvfx
    az = math.radians(max(0.0, min(360.0, props.bg2_azimuth)))
    el = math.radians(max(5.0, min(89.0, props.bg2_elevation)))
    pos = Vector((math.sin(az) * math.cos(el),
                  math.sin(el),
                  math.cos(az) * math.cos(el)))
    direction = -pos  # the light travels from the light toward the subject

    light_data = bpy.data.lights.get(BG2_LIGHT_NAME) or \
        bpy.data.lights.new(BG2_LIGHT_NAME, "SUN")
    light_data.energy = _scaled_energy(props.bg2_strength,
                                        props.master_dimmer)
    # The Sun takes the panel gel too, like the first wash: the back
    # wash is the light the floor pool actually sees, so a magenta
    # arrow over a white Sun would be a lie about the colour in the
    # render. Re-running with a different gel re-colours the same
    # light (no duplicates), and "None (white)" is plain (1, 1, 1).
    light_data.color = GEL_RGB[props.bg2_gel]
    obj = bpy.data.objects.get(BG2_LIGHT_NAME)
    if obj is None:
        obj = bpy.data.objects.new(BG2_LIGHT_NAME, light_data)
        context.collection.objects.link(obj)
    else:
        obj.data = light_data
    # A stale Follow Path constraint from an earlier arc animation
    # would treat the static placement below as an offset from the
    # curve and shift the light off it — clear the animation first
    # (see _clear_path_constraints).
    cleared = _clear_path_constraints(obj)
    # The arc curve + step empties are animation artifacts too (see
    # build_key_light): re-placing the static second wash removes
    # its stale arc as well as its constraints.
    _clear_second_background_path()
    obj.location = pos * 5.0
    obj.rotation_mode = "QUATERNION"
    obj.rotation_quaternion = direction.to_track_quat("-Z", "Y")

    arrow = bpy.data.objects.get(BG2_ARROW_NAME)
    if arrow is None:
        bpy.ops.mesh.primitive_cone_add(vertices=16, radius1=0.12,
                                        radius2=0.0, depth=0.7,
                                        location=tuple(pos * 2.2))
        arrow = context.active_object
        arrow.name = BG2_ARROW_NAME
    arrow.location = pos * 2.2
    # Planning gizmo: never in the final render.
    try:
        arrow.hide_render = True
    except Exception:
        pass
    arrow.rotation_mode = "QUATERNION"
    # cone apex is +Z: aim +Z along the travel direction
    arrow.rotation_quaternion = direction.to_track_quat("Z", "Y")
    mat = bpy.data.materials.get(BG2_ARROW_MAT_NAME) or \
        bpy.data.materials.new(BG2_ARROW_MAT_NAME)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    if bsdf is not None:
        # The arrow takes the panel gel, not a fixed magenta: the
        # default gel IS magenta (the colour the arrow already was),
        # so the default look is unchanged — but the arrow must
        # follow the gel, or it would stop showing which light is
        # which the moment an editor picks another colour.
        bsdf.inputs["Base Color"].default_value = \
            (*GEL_RGB[props.bg2_gel], 1.0)
        rough = bsdf.inputs.get("Roughness")
        if rough is not None:
            rough.default_value = 0.5
    if not arrow.data.materials:
        arrow.data.materials.append(mat)
    else:
        arrow.data.materials[0] = mat

    az_deg = math.degrees(az)
    el_deg = math.degrees(el)
    label = ("front", "front-right", "right", "back-right",
             "back", "back-left", "left",
             "front-left")[int(round(az_deg / 45.0)) % 8]
    note = " (previous arc animation cleared)" if cleared else ""
    return (obj, f"Second background wash: {label}, {el_deg:.0f} deg "
                 f"above (az {az_deg:.0f} deg), strength "
                 f"{props.bg2_strength:.1f} — the same as the first "
                 f"wash, the backdrop's second head from the other "
                 f"side, {GEL_LABEL[props.bg2_gel]} gel.{note}")


def _motion_path_start_distance(context):
    """Framing distance a rebuilt motion path starts from.

    The AMVFX camera's Z when it is off the path (the normal case:
    build_camera frames the plate from there). But Animate Camera on
    Path zeroes the camera's location — a Follow Path owner's location
    is used as an offset from its position on the curve, so a non-zero
    location would shift the camera off the path — and re-running Add
    Motion Path afterwards used to fall back to 3.0 and silently
    rebuild the move from a different distance than the one just
    animated. So when the camera sits at the origin, prefer the
    existing path curve's greatest Z: exact for a dolly-in (first
    point) and a truck (every point), and within half a percent for an
    arc (its middle step is at angle 0). No camera and no path: 3.0.
    """
    cam = bpy.data.objects.get(CAM_NAME)
    if cam is not None and cam.location.z > 0.5:
        return float(cam.location.z)
    path_obj = bpy.data.objects.get(PATH_NAME)
    if path_obj is not None and path_obj.type == "CURVE" \
            and len(path_obj.data.splines):
        pts = path_obj.data.splines[0].points
        if len(pts):
            return max(float(p.co[2]) for p in pts)
    return 3.0


def _clear_motion_path():
    """Remove an earlier AMVFX motion path (curve + step empties)."""
    for obj in list(bpy.data.objects):
        if obj.name == PATH_NAME or \
                obj.name.startswith(PATH_EMPTY_PREFIX + "_"):
            bpy.data.objects.remove(obj, do_unlink=True)
    for curve in list(bpy.data.curves):
        if curve.name == PATH_NAME:
            bpy.data.curves.remove(curve)


def build_motion_path(context):
    """Motion-path overlay (roadmap camera-rig track, next stone after
    the key light): a camera move drawn on the stage as a curve with
    one empty per sampled step, every empty aimed at the plate centre,
    so editors can preview a dolly-in, arc or truck before setting a
    single keyframe — and later parent the AMVFX camera to the path.

    * start distance is the AMVFX camera's if it exists, else the same
      3.0-unit framing distance build_camera() computes for a default
      lens (the depth-layer stage uses the same fallback),
    * dolly-in travels straight along -Z toward the plate, arc sweeps a
      circle around the plate at a constant radius, truck slides
      sideways parallel to the plate — the three travel moves the
      camera-move guides agree on (see docs/depth-3d-lighting-guide.md);
      pan/tilt are rotations on the spot, not travel, so they are not
      path types,
    * the curve is a 3D POLY spline through the sampled points with a
      thin bevel so it reads in the viewport; the empties are
      PLAIN_AXES, aimed with ``to_track_quat('-Z', 'Y')`` — the same
      idiom as the key-light arrow,
    * re-running clears the old path first (no duplicates).

    The sampling math is the same as amvfx/motion_path.py (the add-on
    ships standalone, so the two formulas are duplicated here, as with
    the key light in amvfx/lighting.py).
    """
    import math

    from mathutils import Vector

    props = context.scene.amvfx
    start = _motion_path_start_distance(context)
    steps = max(3, props.path_steps)
    length = max(0.1, props.path_length)
    arc_deg = max(1.0, min(180.0, props.path_arc))
    ptype = props.path_type

    if ptype == "DOLLY_IN" and length >= start:
        return None, ("Dolly-in length must be less than the camera "
                      f"distance ({length:.1f} vs {start:.1f}) - shorten "
                      "the path or move the camera out first.")
    # A rebuild must not strand a live camera animation: if the camera
    # is animated on the path being replaced, its Follow Path
    # constraint would be left pointing at a deleted object (a red,
    # dead constraint, and a camera that stops following). Capture it
    # now; the new curve is re-pointed and re-keyed below, so the move
    # survives the rebuild on the new path.
    cam_obj = bpy.data.objects.get(CAM_NAME)
    follow_con = None
    if cam_obj is not None:
        follow_con = cam_obj.constraints.get(FOLLOW_CONSTRAINT_NAME)
    old_path_obj = bpy.data.objects.get(PATH_NAME)
    animated = (follow_con is not None
                and old_path_obj is not None
                and follow_con.target is old_path_obj)
    pts = []
    for i in range(steps):
        t = i / (steps - 1)  # 0 at the start of the move, 1 at the end
        if ptype == "DOLLY_IN":
            pts.append((0.0, 0.0, start - length * t))
        elif ptype == "ARC":
            ang = math.radians(arc_deg / 2.0 * (1.0 - 2.0 * t))
            pts.append((start * math.sin(ang), 0.0,
                        start * math.cos(ang)))
        else:  # TRUCK
            pts.append((-length / 2.0 + length * t, 0.0, start))

    _clear_motion_path()
    curve_data = bpy.data.curves.new(PATH_NAME, "CURVE")
    curve_data.dimensions = "3D"
    curve_data.bevel_depth = 0.01
    curve_data.bevel_resolution = 2
    spline = curve_data.splines.new("POLY")
    spline.points.add(len(pts) - 1)
    for i, p in enumerate(pts):
        spline.points[i].co = (p[0], p[1], p[2], 1.0)
    curve_obj = bpy.data.objects.new(PATH_NAME, curve_data)
    context.collection.objects.link(curve_obj)

    made = []
    for i, p in enumerate(pts):
        name = f"{PATH_EMPTY_PREFIX}_{i:02d}"
        empty = bpy.data.objects.new(name, None)
        empty.empty_display_type = "PLAIN_AXES"
        empty.empty_display_size = 0.15
        context.collection.objects.link(empty)
        empty.location = p
        aim = Vector((0.0, 0.0, 0.0)) - Vector(p)
        empty.rotation_mode = "QUATERNION"
        empty.rotation_quaternion = aim.to_track_quat("-Z", "Y")
        made.append(empty)
    if animated:
        # The camera's move survives the rebuild: point its Follow
        # Path constraint at the new curve and re-key the new curve
        # with the same frame count and start frame (the Locked Track
        # aim is untouched — its AMVFX_PlateTarget still exists).
        follow_con.target = curve_obj
        _key_path_animation(curve_data, max(2, props.path_frames),
                            max(1, props.path_start_frame))
    label = {"DOLLY_IN": "dolly-in", "ARC": "arc",
             "TRUCK": "truck"}.get(ptype, ptype)
    return (made, f"Motion path: {label}, {steps} steps from "
                  f"{start:.2f} units out (curve + {steps} empties, "
                  f"all aimed at the plate).")


def _clear_path_keyframes(curve_data):
    """Remove earlier AMVFX Evaluation Time keyframes from a path curve
    (re-run reuse: the new keys replace them, they are not stacked)."""
    for coll, fc in _action_fcurve_bags(
            getattr(curve_data, "animation_data", None)):
        if fc.data_path == "eval_time":
            coll.remove(fc)


def _key_path_animation(curve_data, frames, start):
    """Turn a curve into a path and key its Evaluation Time 0 -> frames.

    The shared ramp for every AMVFX path animation (camera, subject,
    key light): ``use_path`` on, ``path_duration`` = the frame count,
    eval_time 0 at the start frame and ``frames`` at the end frame,
    both keys LINEAR for a constant-speed move — the same values as
    amvfx/path_animation.py, so the three moves stay in step at equal
    frame counts. Also used when a path is rebuilt under a live
    animation, so the move survives the rebuild (see
    build_motion_path / build_subject_path).
    """
    curve_data.use_path = True
    curve_data.path_duration = frames
    _clear_path_keyframes(curve_data)
    end = start + frames - 1
    curve_data.eval_time = 0.0
    curve_data.keyframe_insert(data_path="eval_time", frame=start)
    curve_data.eval_time = float(frames)
    curve_data.keyframe_insert(data_path="eval_time", frame=end)
    _set_eval_time_linear(curve_data)


def build_animate_camera(context):
    """Animate the camera along the motion path (roadmap camera-rig
    track, next stone after the motion-path overlay): the planned move
    becomes a real camera move in the timeline.

    * needs the AMVFX camera and an AMVFX_MotionPath curve — both are
      refused in plain language when missing, nothing half-applied;
    * the curve becomes a path (``use_path = True``) with
      ``path_duration`` = the panel's frame count, and its Evaluation
      Time is keyframed 0 at the start frame and ``frames`` at the end
      frame — eval_time is the parametric position along the curve in
      frames (Blender Python API docs), so those two keys are the path
      start and end; the keys are LINEAR, so the camera travels at a
      constant speed (ease in/out is a Graph Editor edit, not a
      default) — the same values as amvfx/path_animation.py;
    * a Follow Path constraint puts the camera on the curve
      (``use_curve_follow`` off — the aim comes from the Locked Track,
      not the curve tangent) and a Locked Track constraint (track -Z,
      lock Y) keeps it aimed at an AMVFX_PlateTarget empty at the
      plate centre — the manual's flying-camera recipe ("Follow Path
      works well with Locked Track"). Locked Track aims exactly here
      because every AMVFX path lies in the y=0 plane and the target is
      at the origin, in the plane perpendicular to the locked Y axis
      through the camera;
    * the camera's own location is zeroed first: a Follow Path owner's
      location is used as an offset from its position on the path
      (manual), so a non-zero location would shift the camera off the
      curve;
    * re-running replaces the two constraints and re-keys the curve
      (no duplicates, no stacked F-curves).
    """
    props = context.scene.amvfx
    cam = bpy.data.objects.get(CAM_NAME)
    if cam is None:
        return None, ("No AMVFX camera yet — run 'Add Camera from "
                      "Plate' first.")
    path_obj = bpy.data.objects.get(PATH_NAME)
    if path_obj is None:
        return None, ("No motion path yet — run 'Add Motion Path' "
                      "first.")
    frames = max(2, props.path_frames)
    start = max(1, props.path_start_frame)
    end = start + frames - 1

    # Aim target at the plate centre (reused on re-run).
    target = bpy.data.objects.get(TARGET_NAME)
    if target is None:
        target = bpy.data.objects.new(TARGET_NAME, None)
        target.empty_display_type = "PLAIN_AXES"
        target.empty_display_size = 0.1
        context.collection.objects.link(target)
    target.location = (0.0, 0.0, 0.0)

    # Replace any earlier AMVFX path constraints on the camera.
    for con in list(cam.constraints):
        if con.name in (FOLLOW_CONSTRAINT_NAME, AIM_CONSTRAINT_NAME):
            cam.constraints.remove(con)
    follow = cam.constraints.new("FOLLOW_PATH")
    follow.name = FOLLOW_CONSTRAINT_NAME
    follow.target = path_obj
    follow.use_curve_follow = False
    aim = cam.constraints.new("LOCKED_TRACK")
    aim.name = AIM_CONSTRAINT_NAME
    aim.target = target
    aim.track_axis = "TRACK_NEGATIVE_Z"
    aim.lock_axis = "LOCK_Y"
    # Follow Path treats the owner's location as an offset from the
    # path — zero it so the camera sits exactly on the curve.
    cam.location = (0.0, 0.0, 0.0)

    curve_data = path_obj.data
    curve_data.use_path = True
    curve_data.path_duration = frames
    _clear_path_keyframes(curve_data)
    curve_data.eval_time = 0.0
    curve_data.keyframe_insert(data_path="eval_time", frame=start)
    curve_data.eval_time = float(frames)
    curve_data.keyframe_insert(data_path="eval_time", frame=end)
    _set_eval_time_linear(curve_data)

    label = {"DOLLY_IN": "dolly-in", "ARC": "arc",
             "TRUCK": "truck"}.get(props.path_type, props.path_type)
    return (cam, f"Camera animated on path: {label} move, frames "
                 f"{start}-{end} ({frames} frames), Evaluation Time "
                 f"0 -> {frames} (constant speed), camera aimed at the "
                 f"plate centre.")


def _clear_subject_path():
    """Remove an earlier AMVFX subject path (curve + marker empties)."""
    for obj in list(bpy.data.objects):
        if obj.name == SUBJECT_PATH_NAME or \
                obj.name.startswith(SUBJECT_EMPTY_PREFIX + "_"):
            bpy.data.objects.remove(obj, do_unlink=True)
    for curve in list(bpy.data.curves):
        if curve.name == SUBJECT_PATH_NAME:
            bpy.data.curves.remove(curve)


def build_subject_path(context):
    """Subject-path overlay (roadmap camera-rig track, next stone after
    animating the camera): the subject's move drawn on the stage as a
    curve with one marker empty per sampled step, so editors can plan
    the actor's blocking against the camera's motion path — the two
    halves of blocking, planned together, because a cross that looks
    clear from one angle can hide an actor's face from another (see
    docs/depth-3d-lighting-guide.md).

    * the path lives in the plate plane at ``subject_path_depth`` in
      front of it (default 0.25, so the markers read in the viewport
      instead of z-fighting the plate): walk crosses left to right at
      mid-height, rise climbs bottom to top at centre, circle turns
      in place around a fixed point on the plate;
    * the curve is a 3D POLY spline through the sampled points with a
      thin bevel so it reads in the viewport; the circle's spline is
      cyclic (it closes on itself — the sampled points are evenly
      spaced around the loop with no duplicated closing point);
    * the markers are PLAIN_AXES empties, each aimed along the
      direction the subject travels at that step
      (``to_track_quat('-Z', 'Y')`` on the travel vector — the same
      idiom as the camera-path empties, which aim at the plate
      centre; a subject marker faces where it is heading instead);
      the last step of an open path reuses the previous segment's
      direction, the last step of the circle wraps to the first
      point;
    * re-running clears the old path first (no duplicates).

    The sampling math is the same as amvfx/subject_path.py (the add-on
    ships standalone, so the two formulas are duplicated here, as with
    the camera path in amvfx/motion_path.py and the key light in
    amvfx/lighting.py).
    """
    import math

    from mathutils import Vector

    props = context.scene.amvfx
    steps = max(3, props.subject_path_steps)
    span = max(0.2, props.subject_path_span)
    depth = max(0.0, props.subject_path_depth)
    ptype = props.subject_path_type
    closed = ptype == "CIRCLE"

    pts = []
    if ptype == "WALK":
        for i in range(steps):
            t = i / (steps - 1)  # 0 at the left edge, 1 at the right
            pts.append((-span / 2.0 + span * t, 0.0, depth))
    elif ptype == "RISE":
        for i in range(steps):
            t = i / (steps - 1)  # 0 at the bottom, 1 at the top
            pts.append((0.0, -span / 2.0 + span * t, depth))
    else:  # CIRCLE: evenly spaced around the loop, no duplicate close
        r = span / 2.0
        for i in range(steps):
            ang = 2.0 * math.pi * i / steps
            pts.append((r * math.cos(ang), r * math.sin(ang), depth))

    # A rebuild must not strand a live subject animation: if marker 00
    # is animated on the path being replaced, its Follow Path
    # constraint would die with the deleted marker. Capture whether
    # the move is live now; the animation is re-created on the new
    # marker 00 below, so the move survives the rebuild on the new
    # path (same rule as the motion path in build_motion_path, except
    # the marker itself is rebuilt, so the constraint is re-made
    # rather than re-pointed).
    marker_obj = bpy.data.objects.get(f"{SUBJECT_EMPTY_PREFIX}_00")
    follow_con = None
    if marker_obj is not None:
        follow_con = marker_obj.constraints.get(
            SUBJECT_FOLLOW_CONSTRAINT_NAME)
    old_path_obj = bpy.data.objects.get(SUBJECT_PATH_NAME)
    animated = (follow_con is not None
                and old_path_obj is not None
                and follow_con.target is old_path_obj)

    _clear_subject_path()
    curve_data = bpy.data.curves.new(SUBJECT_PATH_NAME, "CURVE")
    curve_data.dimensions = "3D"
    curve_data.bevel_depth = 0.01
    curve_data.bevel_resolution = 2
    spline = curve_data.splines.new("POLY")
    if closed:
        spline.use_cyclic_u = True
    spline.points.add(len(pts) - 1)
    for i, p in enumerate(pts):
        spline.points[i].co = (p[0], p[1], p[2], 1.0)
    curve_obj = bpy.data.objects.new(SUBJECT_PATH_NAME, curve_data)
    context.collection.objects.link(curve_obj)

    made = []
    for i, p in enumerate(pts):
        if i + 1 < len(pts):
            nxt = pts[i + 1]
        elif closed:
            nxt = pts[0]
        else:
            nxt = None
        if nxt is not None:
            direction = Vector(nxt) - Vector(p)
        else:  # open path, last step: previous segment's direction
            direction = Vector(p) - Vector(pts[i - 1])
        name = f"{SUBJECT_EMPTY_PREFIX}_{i:02d}"
        empty = bpy.data.objects.new(name, None)
        empty.empty_display_type = "PLAIN_AXES"
        empty.empty_display_size = 0.12
        context.collection.objects.link(empty)
        empty.location = p
        empty.rotation_mode = "QUATERNION"
        empty.rotation_quaternion = direction.to_track_quat("-Z", "Y")
        made.append(empty)
    if animated:
        # Marker 00 itself was deleted with the old path and recreated
        # above as made[0] — so the animation is re-created on the new
        # marker, not re-pointed: a fresh Follow Path constraint
        # (curve-follow on, as in build_animate_subject), location
        # zeroed and rotation cleared to identity first, targeting the
        # new curve, and the new curve re-keyed with the same frame
        # count and start frame.
        marker = made[0]
        follow = marker.constraints.new("FOLLOW_PATH")
        follow.name = SUBJECT_FOLLOW_CONSTRAINT_NAME
        follow.target = curve_obj
        follow.use_curve_follow = True
        marker.location = (0.0, 0.0, 0.0)
        marker.rotation_mode = "QUATERNION"
        marker.rotation_quaternion = (1.0, 0.0, 0.0, 0.0)
        _key_path_animation(curve_data, max(2, props.subject_frames),
                            max(1, props.subject_start_frame))
    label = {"WALK": "walk", "RISE": "rise",
             "CIRCLE": "circle"}.get(ptype, ptype)
    return (made, f"Subject path: {label}, {steps} steps across "
                  f"{span:.2f} units at {depth:.2f} in front of the "
                  f"plate (curve + {steps} markers, each facing the "
                  f"direction of travel).")


def build_animate_subject(context):
    """Animate the subject along its subject path (roadmap camera-rig
    track, next stone after the subject-path overlay): the planned
    subject move becomes a real move in the timeline, playing against
    the camera's move on the same stage.

    * needs an AMVFX_SubjectPath curve and its first marker
      (``AMVFX_Subject_00``) — both are refused in plain language
      when missing, nothing half-applied;
    * the animated subject is marker 00 only: the other markers stay
      where they were sampled, as blocking reference — one marker
      travels the move, the rest show where the subject stops along
      the way;
    * the curve becomes a path (``use_path = True``) with
      ``path_duration`` = the panel's frame count, and its Evaluation
      Time is keyframed 0 at the start frame and ``frames`` at the end
      frame — eval_time is the parametric position along the curve in
      frames (Blender Python API docs), so those two keys are the path
      start and end; the keys are LINEAR, so the subject travels at a
      constant speed (ease in/out is a Graph Editor edit, not a
      default) — the same values as amvfx/subject_animation.py, which
      shares the ramp with the camera move so the two stay in step;
    * a Follow Path constraint puts the marker on the curve with
      ``use_curve_follow`` ON — the opposite of the camera, which uses
      curve-follow off + a Locked Track aim at the plate. The subject
      has no aim target: it faces where it travels, and curve-follow
      is how the constraint does that. The manual's rule: with Follow
      Curve the owner's Y axis aligns with the curve's direction when
      the owner is in its rest state aligned with the global Y axis —
      so the marker's rotation is cleared to identity first (the
      manual's Alt-R advice). Note the honest difference from the
      static markers: those face travel with their -Z axis
      (``to_track_quat('-Z', 'Y')`` in build_subject_path), while the
      animated marker's Y axis rides the travel direction;
    * the marker's own location is zeroed first: a Follow Path owner's
      location is used as an offset from its position on the path
      (manual), so a non-zero location would shift the subject off the
      curve;
    * re-running replaces the constraint and re-keys the curve (no
      duplicates, no stacked F-curves).
    """
    props = context.scene.amvfx
    path_obj = bpy.data.objects.get(SUBJECT_PATH_NAME)
    if path_obj is None:
        return None, ("No subject path yet — run 'Add Subject Path' "
                      "first.")
    marker = bpy.data.objects.get(f"{SUBJECT_EMPTY_PREFIX}_00")
    if marker is None:
        return None, ("No subject marker yet — run 'Add Subject Path' "
                      "first.")
    frames = max(2, props.subject_frames)
    start = max(1, props.subject_start_frame)
    end = start + frames - 1

    # Replace any earlier AMVFX path constraint on the marker.
    for con in list(marker.constraints):
        if con.name == SUBJECT_FOLLOW_CONSTRAINT_NAME:
            marker.constraints.remove(con)
    follow = marker.constraints.new("FOLLOW_PATH")
    follow.name = SUBJECT_FOLLOW_CONSTRAINT_NAME
    follow.target = path_obj
    follow.use_curve_follow = True
    # Follow Path treats the owner's location as an offset from the
    # path — zero it so the subject sits exactly on the curve. And
    # with Follow Curve the owner's Y axis aligns with the curve
    # direction only from its rest state (manual), so clear the
    # rotation too.
    marker.location = (0.0, 0.0, 0.0)
    marker.rotation_mode = "QUATERNION"
    marker.rotation_quaternion = (1.0, 0.0, 0.0, 0.0)

    curve_data = path_obj.data
    curve_data.use_path = True
    curve_data.path_duration = frames
    _clear_path_keyframes(curve_data)
    curve_data.eval_time = 0.0
    curve_data.keyframe_insert(data_path="eval_time", frame=start)
    curve_data.eval_time = float(frames)
    curve_data.keyframe_insert(data_path="eval_time", frame=end)
    _set_eval_time_linear(curve_data)

    label = {"WALK": "walk", "RISE": "rise",
             "CIRCLE": "circle"}.get(props.subject_path_type,
                                     props.subject_path_type)
    return (marker, f"Subject animated on path: {label} move, frames "
                    f"{start}-{end} ({frames} frames), Evaluation Time "
                    f"0 -> {frames} (constant speed), marker 00 follows "
                    f"the curve — the other markers stay as blocking "
                    f"reference.")


def _clear_light_path():
    """Remove an earlier AMVFX light arc (curve + step empties)."""
    for obj in list(bpy.data.objects):
        if obj.name == LIGHT_PATH_NAME or \
                obj.name.startswith(LIGHT_ARC_EMPTY_PREFIX + "_"):
            bpy.data.objects.remove(obj, do_unlink=True)
    for curve in list(bpy.data.curves):
        if curve.name == LIGHT_PATH_NAME:
            bpy.data.curves.remove(curve)


def build_animate_light(context):
    """Animate the key light along an arc (roadmap camera-rig track,
    next stone after animating the subject): the planned key direction
    becomes a real light move in the timeline, playing against the
    camera's and the subject's moves on the same stage — the third
    half of blocking moving with the other two.

    * needs an AMVFX_KeyLight — refused in plain language when
      missing, nothing half-applied. (Run 'Add Key Light + Direction
      Arrow' first; its azimuth/elevation are the centre of the
      sweep, and its strength is the light that travels.)
    * the arc is built (or rebuilt) here from the panel props — it is
      fully determined by them, so there is no separate planning
      button: an AMVFX_LightPath curve through the sampled arc points
      at a fixed elevation, centred on the panel azimuth, sweeping
      ``light_arc`` degrees from camera-right toward camera-left,
      plus one AMVFX_LightArc_NN empty per sampled step, each aimed
      at the plate centre, so the sweep reads in the viewport before
      anything plays;
    * the curve becomes a path (``use_path = True``) with
      ``path_duration`` = the panel's frame count, and its Evaluation
      Time is keyframed 0 at the start frame and ``frames`` at the end
      frame — the same values as amvfx/light_animation.py, which
      shares the ramp with the camera and subject moves so the three
      stay in step at equal frame counts; the keys are LINEAR, so the
      light travels at a constant speed (ease in/out is a Graph
      Editor edit, not a default);
    * a Follow Path constraint puts the light on the curve
      (``use_curve_follow`` off — the aim comes from the Damped
      Track, not the curve tangent) and a Damped Track constraint
      (track -Z) keeps it aimed at the AMVFX_PlateTarget empty at
      the plate centre — the same target the camera aims at. Damped
      Track, not Locked Track: the manual's Damped Track constrains
      one local axis to point at the target with a pure swing
      rotation, from any position, while Locked Track confines its
      track axis to the plane perpendicular to the locked axis — and
      the light arc leaves the y=0 plane the camera paths live in
      (at elevation 45 the light sits ~3.5 units above it), so a
      lock-Y track could never aim down at the plate. For a Sun
      light the unconstrained roll is irrelevant: only the -Z
      direction reaches the render;
    * the light's own location is zeroed first: a Follow Path owner's
      location is used as an offset from its position on the path
      (manual), so a non-zero location would shift the light off the
      curve. A Sun's location does not affect the render, so zeroing
      it costs nothing;
    * the direction arrow is left where Add Key Light put it: it
      marks the sweep centre (the panel azimuth/elevation), not the
      light's current position — the light itself travels the arc;
    * re-running rebuilds the arc, replaces the two constraints and
      re-keys the curve (no duplicates, no stacked F-curves).

    The sampling math is the same as amvfx/light_animation.py (the
    add-on ships standalone, so the two formulas are duplicated here,
    as with the key light in amvfx/lighting.py and the camera path in
    amvfx/motion_path.py).
    """
    import math

    from mathutils import Vector

    props = context.scene.amvfx
    light = bpy.data.objects.get(KEY_LIGHT_NAME)
    if light is None:
        return None, ("No key light yet — run 'Add Key Light + "
                      "Direction Arrow' first.")
    az = math.radians(max(0.0, min(360.0, props.light_azimuth)))
    el = math.radians(max(5.0, min(89.0, props.light_elevation)))
    arc_deg = max(1.0, min(180.0, props.light_arc))
    radius = 5.0  # where build_key_light places the static light
    steps = 6
    frames = max(2, props.light_frames)
    start = max(1, props.light_start_frame)
    end = start + frames - 1

    pts = []
    for i in range(steps):
        t = i / (steps - 1)  # 0 at the start of the move, 1 at the end
        # Wrap into [0, 360): the sweep can cross the 0/360 seam.
        a = (math.degrees(az) + arc_deg / 2.0 * (1.0 - 2.0 * t)) % 360.0
        a = math.radians(a)
        pts.append((radius * math.sin(a) * math.cos(el),
                    radius * math.sin(el),
                    radius * math.cos(a) * math.cos(el)))

    # Aim target at the plate centre (reused on re-run; shared with
    # the camera animation).
    target = bpy.data.objects.get(TARGET_NAME)
    if target is None:
        target = bpy.data.objects.new(TARGET_NAME, None)
        target.empty_display_type = "PLAIN_AXES"
        target.empty_display_size = 0.1
        context.collection.objects.link(target)
    target.location = (0.0, 0.0, 0.0)

    # Replace any earlier AMVFX constraints on the light, then rebuild
    # the arc curve (the old curve's Follow Path target would dangle
    # otherwise — the constraints are re-added below, targeting the
    # new curve).
    for con in list(light.constraints):
        if con.name in (FOLLOW_CONSTRAINT_NAME, AIM_CONSTRAINT_NAME):
            light.constraints.remove(con)
    _clear_light_path()
    curve_data = bpy.data.curves.new(LIGHT_PATH_NAME, "CURVE")
    curve_data.dimensions = "3D"
    curve_data.bevel_depth = 0.01
    curve_data.bevel_resolution = 2
    spline = curve_data.splines.new("POLY")
    spline.points.add(len(pts) - 1)
    for i, p in enumerate(pts):
        spline.points[i].co = (p[0], p[1], p[2], 1.0)
    curve_obj = bpy.data.objects.new(LIGHT_PATH_NAME, curve_data)
    context.collection.objects.link(curve_obj)

    for i, p in enumerate(pts):
        name = f"{LIGHT_ARC_EMPTY_PREFIX}_{i:02d}"
        empty = bpy.data.objects.new(name, None)
        empty.empty_display_type = "PLAIN_AXES"
        empty.empty_display_size = 0.15
        context.collection.objects.link(empty)
        empty.location = p
        aim = Vector((0.0, 0.0, 0.0)) - Vector(p)
        empty.rotation_mode = "QUATERNION"
        empty.rotation_quaternion = aim.to_track_quat("-Z", "Y")

    follow = light.constraints.new("FOLLOW_PATH")
    follow.name = FOLLOW_CONSTRAINT_NAME
    follow.target = curve_obj
    follow.use_curve_follow = False
    aim_con = light.constraints.new("DAMPED_TRACK")
    aim_con.name = AIM_CONSTRAINT_NAME
    aim_con.target = target
    aim_con.track_axis = "TRACK_NEGATIVE_Z"
    # Follow Path treats the owner's location as an offset from the
    # path — zero it so the light sits exactly on the curve.
    light.location = (0.0, 0.0, 0.0)

    _key_path_animation(curve_data, frames, start)

    az_deg = math.degrees(az)
    el_deg = math.degrees(el)
    label = ("front", "front-right", "right", "back-right",
             "back", "back-left", "left",
             "front-left")[int(round(az_deg / 45.0)) % 8]
    return (light, f"Key light animated on arc: {label} key "
                   f"(az {az_deg:.0f} deg, {el_deg:.0f} deg up) sweeps "
                   f"{arc_deg:.0f} deg, frames {start}-{end} ({frames} "
                   f"frames), Evaluation Time 0 -> {frames} (constant "
                   f"speed), -Z aimed at the plate — the arrow still "
                   f"marks the sweep centre.")


def _clear_fill_path():
    """Remove an earlier AMVFX fill arc (curve + step empties)."""
    for obj in list(bpy.data.objects):
        if obj.name == FILL_PATH_NAME or \
                obj.name.startswith(FILL_ARC_EMPTY_PREFIX + "_"):
            bpy.data.objects.remove(obj, do_unlink=True)
    for curve in list(bpy.data.curves):
        if curve.name == FILL_PATH_NAME:
            bpy.data.curves.remove(curve)


def build_animate_fill_light(context):
    """Animate the fill light along an arc (roadmap camera-rig track,
    next stone after animating the key light): the planned fill
    direction becomes a real light move in the timeline, playing
    against the key's arc on the same stage — the second half of the
    three-point rig, moving against the key.

    * needs an AMVFX_FillLight — refused in plain language when
      missing, nothing half-applied. (Run 'Add Fill Light +
      Direction Arrow' first; its azimuth/elevation are the centre
      of the sweep, and its strength is the light that travels.)
    * the arc is built (or rebuilt) here from the panel props — it is
      fully determined by them, so there is no separate planning
      button: an AMVFX_FillPath curve through the sampled arc points
      at a fixed elevation, centred on the panel fill azimuth,
      sweeping ``fill_arc`` degrees from camera-left toward
      camera-right — the OPPOSITE direction to the key, which sweeps
      right-to-left, so the two lights move against each other and
      the key-to-fill ratio travels during the shot — plus one
      AMVFX_FillArc_NN empty per sampled step, each aimed at the
      plate centre, so the sweep reads in the viewport before
      anything plays;
    * the curve becomes a path (``use_path = True``) with
      ``path_duration`` = the panel's frame count, and its Evaluation
      Time is keyframed 0 at the start frame and ``frames`` at the end
      frame — the same values as amvfx/fill_animation.py, which
      shares the ramp with the key, camera and subject moves so the
      four stay in step at equal frame counts; the keys are LINEAR,
      so the light travels at a constant speed (ease in/out is a
      Graph Editor edit, not a default);
    * a Follow Path constraint puts the light on the curve
      (``use_curve_follow`` off — the aim comes from the Damped
      Track, not the curve tangent) and a Damped Track constraint
      (track -Z) keeps it aimed at the AMVFX_PlateTarget empty at
      the plate centre — the same target the camera and the key aim
      at. Damped Track, not Locked Track: the manual's Damped Track
      constrains one local axis to point at the target with a pure
      swing rotation, from any position, while Locked Track confines
      its track axis to the plane perpendicular to the locked axis —
      and the fill arc leaves the y=0 plane the camera paths live in
      (at elevation 30 the light sits 2.5 units above it), so a
      lock-Y track could never aim down at the plate. For a Sun
      light the unconstrained roll is irrelevant: only the -Z
      direction reaches the render;
    * the light's own location is zeroed first: a Follow Path owner's
      location is used as an offset from its position on the path
      (manual), so a non-zero location would shift the light off the
      curve. A Sun's location does not affect the render, so zeroing
      it costs nothing;
    * the direction arrow is left where Add Fill Light put it: it
      marks the sweep centre (the panel azimuth/elevation), not the
      light's current position — the light itself travels the arc;
    * re-running rebuilds the arc, replaces the two constraints and
      re-keys the curve (no duplicates, no stacked F-curves).

    The sampling math is the same as amvfx/fill_animation.py (the
    add-on ships standalone, so the two formulas are duplicated here,
    as with the key light in amvfx/lighting.py and the camera path in
    amvfx/motion_path.py).
    """
    import math

    from mathutils import Vector

    props = context.scene.amvfx
    light = bpy.data.objects.get(FILL_LIGHT_NAME)
    if light is None:
        return None, ("No fill light yet — run 'Add Fill Light + "
                      "Direction Arrow' first.")
    az = math.radians(max(0.0, min(360.0, props.fill_azimuth)))
    el = math.radians(max(5.0, min(89.0, props.fill_elevation)))
    arc_deg = max(1.0, min(180.0, props.fill_arc))
    radius = 5.0  # where build_fill_light places the static light
    steps = 6
    frames = max(2, props.fill_frames)
    start = max(1, props.fill_start_frame)
    end = start + frames - 1

    pts = []
    for i in range(steps):
        t = i / (steps - 1)  # 0 at the start of the move, 1 at the end
        # Wrap into [0, 360): the sweep can cross the 0/360 seam.
        # NOTE the sign: the fill sweeps LEFT-to-RIGHT (az - arc/2
        # toward az + arc/2), against the key's right-to-left sweep.
        a = (math.degrees(az) - arc_deg / 2.0 * (1.0 - 2.0 * t)) % 360.0
        a = math.radians(a)
        pts.append((radius * math.sin(a) * math.cos(el),
                    radius * math.sin(el),
                    radius * math.cos(a) * math.cos(el)))

    # Aim target at the plate centre (reused on re-run; shared with
    # the camera and key-light animations).
    target = bpy.data.objects.get(TARGET_NAME)
    if target is None:
        target = bpy.data.objects.new(TARGET_NAME, None)
        target.empty_display_type = "PLAIN_AXES"
        target.empty_display_size = 0.1
        context.collection.objects.link(target)
    target.location = (0.0, 0.0, 0.0)

    # Replace any earlier AMVFX constraints on the light, then rebuild
    # the arc curve (the old curve's Follow Path target would dangle
    # otherwise — the constraints are re-added below, targeting the
    # new curve).
    for con in list(light.constraints):
        if con.name in (FOLLOW_CONSTRAINT_NAME, AIM_CONSTRAINT_NAME):
            light.constraints.remove(con)
    _clear_fill_path()
    curve_data = bpy.data.curves.new(FILL_PATH_NAME, "CURVE")
    curve_data.dimensions = "3D"
    curve_data.bevel_depth = 0.01
    curve_data.bevel_resolution = 2
    spline = curve_data.splines.new("POLY")
    spline.points.add(len(pts) - 1)
    for i, p in enumerate(pts):
        spline.points[i].co = (p[0], p[1], p[2], 1.0)
    curve_obj = bpy.data.objects.new(FILL_PATH_NAME, curve_data)
    context.collection.objects.link(curve_obj)

    for i, p in enumerate(pts):
        name = f"{FILL_ARC_EMPTY_PREFIX}_{i:02d}"
        empty = bpy.data.objects.new(name, None)
        empty.empty_display_type = "PLAIN_AXES"
        empty.empty_display_size = 0.15
        context.collection.objects.link(empty)
        empty.location = p
        aim = Vector((0.0, 0.0, 0.0)) - Vector(p)
        empty.rotation_mode = "QUATERNION"
        empty.rotation_quaternion = aim.to_track_quat("-Z", "Y")

    follow = light.constraints.new("FOLLOW_PATH")
    follow.name = FOLLOW_CONSTRAINT_NAME
    follow.target = curve_obj
    follow.use_curve_follow = False
    aim_con = light.constraints.new("DAMPED_TRACK")
    aim_con.name = AIM_CONSTRAINT_NAME
    aim_con.target = target
    aim_con.track_axis = "TRACK_NEGATIVE_Z"
    # Follow Path treats the owner's location as an offset from the
    # path — zero it so the light sits exactly on the curve.
    light.location = (0.0, 0.0, 0.0)

    _key_path_animation(curve_data, frames, start)

    az_deg = math.degrees(az)
    el_deg = math.degrees(el)
    label = ("front", "front-right", "right", "back-right",
             "back", "back-left", "left",
             "front-left")[int(round(az_deg / 45.0)) % 8]
    return (light, f"Fill light animated on arc: {label} fill "
                   f"(az {az_deg:.0f} deg, {el_deg:.0f} deg up) sweeps "
                   f"{arc_deg:.0f} deg the other way to the key, frames "
                   f"{start}-{end} ({frames} frames), Evaluation Time "
                   f"0 -> {frames} (constant speed), -Z aimed at the "
                   f"plate — the arrow still marks the sweep centre.")


def _clear_rim_path():
    """Remove an earlier AMVFX rim arc (curve + step empties)."""
    for obj in list(bpy.data.objects):
        if obj.name == RIM_PATH_NAME or \
                obj.name.startswith(RIM_ARC_EMPTY_PREFIX + "_"):
            bpy.data.objects.remove(obj, do_unlink=True)
    for curve in list(bpy.data.curves):
        if curve.name == RIM_PATH_NAME:
            bpy.data.curves.remove(curve)


def build_animate_rim_light(context):
    """Animate the rim light along an arc (roadmap camera-rig track,
    next stone after animating the fill light): the planned rim
    direction becomes a real light move in the timeline, playing
    with the key's arc on the same stage — the third light of the
    three-point rig, moving with the key.

    * needs an AMVFX_RimLight — refused in plain language when
      missing, nothing half-applied. (Run 'Add Rim Light +
      Direction Arrow' first; its azimuth/elevation are the centre
      of the sweep, and its strength is the light that travels.)
    * the arc is built (or rebuilt) here from the panel props — it is
      fully determined by them, so there is no separate planning
      button: an AMVFX_RimPath curve through the sampled arc points
      at a fixed elevation, centred on the panel rim azimuth,
      sweeping ``rim_arc`` degrees from camera-right toward
      camera-left — the SAME direction as the key, which also sweeps
      right-to-left, so the rim stays on the key side while the fill
      arcs the other way and the key-to-fill ratio travels during
      the shot — plus one AMVFX_RimArc_NN empty per sampled step,
      each aimed at the plate centre, so the sweep reads in the
      viewport before anything plays;
    * the curve becomes a path (``use_path = True``) with
      ``path_duration`` = the panel's frame count, and its Evaluation
      Time is keyframed 0 at the start frame and ``frames`` at the end
      frame — the same values as amvfx/rim_animation.py, which
      shares the ramp with the key, fill, camera and subject moves so
      the five stay in step at equal frame counts; the keys are LINEAR,
      so the light travels at a constant speed (ease in/out is a
      Graph Editor edit, not a default);
    * a Follow Path constraint puts the light on the curve
      (``use_curve_follow`` off — the aim comes from the Damped
      Track, not the curve tangent) and a Damped Track constraint
      (track -Z) keeps it aimed at the AMVFX_PlateTarget empty at
      the plate centre — the same target the camera, the key and the
      fill aim at. Damped Track, not Locked Track: the manual's
      Damped Track constrains one local axis to point at the target
      with a pure swing rotation, from any position, while Locked
      Track confines its track axis to the plane perpendicular to
      the locked axis — and the rim arc leaves the y=0 plane the
      camera paths live in (at elevation 45 the light sits ~3.5
      units above it), so a lock-Y track could never aim down at
      the plate. For a Sun light the unconstrained roll is
      irrelevant: only the -Z direction reaches the render;
    * the light's own location is zeroed first: a Follow Path owner's
      location is used as an offset from its position on the path
      (manual), so a non-zero location would shift the light off the
      curve. A Sun's location does not affect the render, so zeroing
      it costs nothing;
    * the direction arrow is left where Add Rim Light put it: it
      marks the sweep centre (the panel azimuth/elevation), not the
      light's current position — the light itself travels the arc;
    * re-running rebuilds the arc, replaces the two constraints and
      re-keys the curve (no duplicates, no stacked F-curves).

    The sampling math is the same as amvfx/rim_animation.py (the
    add-on ships standalone, so the two formulas are duplicated here,
    as with the key light in amvfx/lighting.py and the camera path in
    amvfx/motion_path.py).
    """
    import math

    from mathutils import Vector

    props = context.scene.amvfx
    light = bpy.data.objects.get(RIM_LIGHT_NAME)
    if light is None:
        return None, ("No rim light yet — run 'Add Rim Light + "
                      "Direction Arrow' first.")
    az = math.radians(max(0.0, min(360.0, props.rim_azimuth)))
    el = math.radians(max(5.0, min(89.0, props.rim_elevation)))
    arc_deg = max(1.0, min(180.0, props.rim_arc))
    radius = 5.0  # where build_rim_light places the static light
    steps = 6
    frames = max(2, props.rim_frames)
    start = max(1, props.rim_start_frame)
    end = start + frames - 1

    pts = []
    for i in range(steps):
        t = i / (steps - 1)  # 0 at the start of the move, 1 at the end
        # Wrap into [0, 360): the sweep can cross the 0/360 seam.
        # NOTE the sign: the rim sweeps RIGHT-to-LEFT (az + arc/2
        # toward az - arc/2), WITH the key and against the fill.
        a = (math.degrees(az) + arc_deg / 2.0 * (1.0 - 2.0 * t)) % 360.0
        a = math.radians(a)
        pts.append((radius * math.sin(a) * math.cos(el),
                    radius * math.sin(el),
                    radius * math.cos(a) * math.cos(el)))

    # Aim target at the plate centre (reused on re-run; shared with
    # the camera, key-light and fill-light animations).
    target = bpy.data.objects.get(TARGET_NAME)
    if target is None:
        target = bpy.data.objects.new(TARGET_NAME, None)
        target.empty_display_type = "PLAIN_AXES"
        target.empty_display_size = 0.1
        context.collection.objects.link(target)
    target.location = (0.0, 0.0, 0.0)

    # Replace any earlier AMVFX constraints on the light, then rebuild
    # the arc curve (the old curve's Follow Path target would dangle
    # otherwise — the constraints are re-added below, targeting the
    # new curve).
    for con in list(light.constraints):
        if con.name in (FOLLOW_CONSTRAINT_NAME, AIM_CONSTRAINT_NAME):
            light.constraints.remove(con)
    _clear_rim_path()
    curve_data = bpy.data.curves.new(RIM_PATH_NAME, "CURVE")
    curve_data.dimensions = "3D"
    curve_data.bevel_depth = 0.01
    curve_data.bevel_resolution = 2
    spline = curve_data.splines.new("POLY")
    spline.points.add(len(pts) - 1)
    for i, p in enumerate(pts):
        spline.points[i].co = (p[0], p[1], p[2], 1.0)
    curve_obj = bpy.data.objects.new(RIM_PATH_NAME, curve_data)
    context.collection.objects.link(curve_obj)

    for i, p in enumerate(pts):
        name = f"{RIM_ARC_EMPTY_PREFIX}_{i:02d}"
        empty = bpy.data.objects.new(name, None)
        empty.empty_display_type = "PLAIN_AXES"
        empty.empty_display_size = 0.15
        context.collection.objects.link(empty)
        empty.location = p
        aim = Vector((0.0, 0.0, 0.0)) - Vector(p)
        empty.rotation_mode = "QUATERNION"
        empty.rotation_quaternion = aim.to_track_quat("-Z", "Y")

    follow = light.constraints.new("FOLLOW_PATH")
    follow.name = FOLLOW_CONSTRAINT_NAME
    follow.target = curve_obj
    follow.use_curve_follow = False
    aim_con = light.constraints.new("DAMPED_TRACK")
    aim_con.name = AIM_CONSTRAINT_NAME
    aim_con.target = target
    aim_con.track_axis = "TRACK_NEGATIVE_Z"
    # Follow Path treats the owner's location as an offset from the
    # path — zero it so the light sits exactly on the curve.
    light.location = (0.0, 0.0, 0.0)

    _key_path_animation(curve_data, frames, start)

    az_deg = math.degrees(az)
    el_deg = math.degrees(el)
    label = ("front", "front-right", "right", "back-right",
             "back", "back-left", "left",
             "front-left")[int(round(az_deg / 45.0)) % 8]
    return (light, f"Rim light animated on arc: {label} rim "
                   f"(az {az_deg:.0f} deg, {el_deg:.0f} deg up) sweeps "
                   f"{arc_deg:.0f} deg with the key, frames "
                   f"{start}-{end} ({frames} frames), Evaluation Time "
                   f"0 -> {frames} (constant speed), -Z aimed at the "
                   f"plate — the arrow still marks the sweep centre.")


def _clear_background_path():
    """Remove an earlier AMVFX background arc (curve + step empties)."""
    for obj in list(bpy.data.objects):
        if obj.name == BG_PATH_NAME or \
                obj.name.startswith(BG_ARC_EMPTY_PREFIX + "_"):
            bpy.data.objects.remove(obj, do_unlink=True)
    for curve in list(bpy.data.curves):
        if curve.name == BG_PATH_NAME:
            bpy.data.curves.remove(curve)


def build_animate_background_light(context):
    """Animate the background light along an arc (roadmap camera-rig
    track, next stone after animating the rim light): the planned
    backdrop wash becomes a real light move in the timeline, playing
    against the key's arc on the same stage — the fourth light of
    the four-point rig, moving against the key.

    * needs an AMVFX_BgLight — refused in plain language when
      missing, nothing half-applied. (Run 'Add Background Light +
      Direction Arrow' first; its azimuth/elevation are the centre
      of the sweep, and its strength is the light that travels.)
    * the arc is built (or rebuilt) here from the panel props — it is
      fully determined by them, so there is no separate planning
      button: an AMVFX_BgPath curve through the sampled arc points
      at a fixed elevation, centred on the panel background azimuth,
      sweeping ``bg_arc`` degrees from camera-left toward
      camera-right — the OPPOSITE direction to the key, which sweeps
      right-to-left, so the backdrop wash travels against the key
      while the rim stays on the key side — plus one
      AMVFX_BgArc_NN empty per sampled step, each aimed at the plate
      centre, so the sweep reads in the viewport before anything
      plays;
    * the curve becomes a path (``use_path = True``) with
      ``path_duration`` = the panel's frame count, and its Evaluation
      Time is keyframed 0 at the start frame and ``frames`` at the end
      frame — the same values as amvfx/background_animation.py,
      which shares the ramp with the key, fill, rim, camera and
      subject moves so the six stay in step at equal frame counts;
      the keys are LINEAR, so the light travels at a constant speed
      (ease in/out is a Graph Editor edit, not a default);
    * a Follow Path constraint puts the light on the curve
      (``use_curve_follow`` off — the aim comes from the Damped
      Track, not the curve tangent) and a Damped Track constraint
      (track -Z) keeps it aimed at the AMVFX_PlateTarget empty at
      the plate centre — the same target the camera, the key, the
      fill and the rim aim at. Damped Track, not Locked Track: the
      manual's Damped Track constrains one local axis to point at
      the target with a pure swing rotation, from any position,
      while Locked Track confines its track axis to the plane
      perpendicular to the locked axis — and the background arc
      leaves the y=0 plane the camera paths live in (at elevation
      20 the light sits ~1.7 units above it), so a lock-Y track
      could never aim down at the plate. For a Sun light the
      unconstrained roll is irrelevant: only the -Z direction
      reaches the render;
    * the light's own location is zeroed first: a Follow Path owner's
      location is used as an offset from its position on the path
      (manual), so a non-zero location would shift the light off the
      curve. A Sun's location does not affect the render, so zeroing
      it costs nothing;
    * the direction arrow is left where Add Background Light put it:
      it marks the sweep centre (the panel azimuth/elevation), not
      the light's current position — the light itself travels the
      arc;
    * re-running rebuilds the arc, replaces the two constraints and
      re-keys the curve (no duplicates, no stacked F-curves).

    The sampling math is the same as
    amvfx/background_animation.py (the add-on ships standalone, so
    the two formulas are duplicated here, as with the key light in
    amvfx/lighting.py and the camera path in amvfx/motion_path.py).
    """
    import math

    from mathutils import Vector

    props = context.scene.amvfx
    light = bpy.data.objects.get(BG_LIGHT_NAME)
    if light is None:
        return None, ("No background light yet — run 'Add Background "
                      "Light + Direction Arrow' first.")
    az = math.radians(max(0.0, min(360.0, props.bg_azimuth)))
    el = math.radians(max(5.0, min(89.0, props.bg_elevation)))
    arc_deg = max(1.0, min(180.0, props.bg_arc))
    radius = 5.0  # where build_background_light places the static light
    steps = 6
    frames = max(2, props.bg_frames)
    start = max(1, props.bg_start_frame)
    end = start + frames - 1

    pts = []
    for i in range(steps):
        t = i / (steps - 1)  # 0 at the start of the move, 1 at the end
        # Wrap into [0, 360): the sweep can cross the 0/360 seam.
        # NOTE the sign: the background light sweeps LEFT-to-RIGHT
        # (az - arc/2 toward az + arc/2), WITH the fill and against
        # the key. The default centre azimuth 0 with a 60-degree arc
        # starts at 330 and ends at 30.
        a = (math.degrees(az) - arc_deg / 2.0 * (1.0 - 2.0 * t)) % 360.0
        a = math.radians(a)
        pts.append((radius * math.sin(a) * math.cos(el),
                    radius * math.sin(el),
                    radius * math.cos(a) * math.cos(el)))

    # Aim target at the plate centre (reused on re-run; shared with
    # the camera, key-light, fill-light and rim-light animations).
    target = bpy.data.objects.get(TARGET_NAME)
    if target is None:
        target = bpy.data.objects.new(TARGET_NAME, None)
        target.empty_display_type = "PLAIN_AXES"
        target.empty_display_size = 0.1
        context.collection.objects.link(target)
    target.location = (0.0, 0.0, 0.0)

    # Replace any earlier AMVFX constraints on the light, then rebuild
    # the arc curve (the old curve's Follow Path target would dangle
    # otherwise — the constraints are re-added below, targeting the
    # new curve).
    for con in list(light.constraints):
        if con.name in (FOLLOW_CONSTRAINT_NAME, AIM_CONSTRAINT_NAME):
            light.constraints.remove(con)
    _clear_background_path()
    curve_data = bpy.data.curves.new(BG_PATH_NAME, "CURVE")
    curve_data.dimensions = "3D"
    curve_data.bevel_depth = 0.01
    curve_data.bevel_resolution = 2
    spline = curve_data.splines.new("POLY")
    spline.points.add(len(pts) - 1)
    for i, p in enumerate(pts):
        spline.points[i].co = (p[0], p[1], p[2], 1.0)
    curve_obj = bpy.data.objects.new(BG_PATH_NAME, curve_data)
    context.collection.objects.link(curve_obj)

    for i, p in enumerate(pts):
        name = f"{BG_ARC_EMPTY_PREFIX}_{i:02d}"
        empty = bpy.data.objects.new(name, None)
        empty.empty_display_type = "PLAIN_AXES"
        empty.empty_display_size = 0.15
        context.collection.objects.link(empty)
        empty.location = p
        aim = Vector((0.0, 0.0, 0.0)) - Vector(p)
        empty.rotation_mode = "QUATERNION"
        empty.rotation_quaternion = aim.to_track_quat("-Z", "Y")

    follow = light.constraints.new("FOLLOW_PATH")
    follow.name = FOLLOW_CONSTRAINT_NAME
    follow.target = curve_obj
    follow.use_curve_follow = False
    aim_con = light.constraints.new("DAMPED_TRACK")
    aim_con.name = AIM_CONSTRAINT_NAME
    aim_con.target = target
    aim_con.track_axis = "TRACK_NEGATIVE_Z"
    # Follow Path treats the owner's location as an offset from the
    # path — zero it so the light sits exactly on the curve.
    light.location = (0.0, 0.0, 0.0)

    _key_path_animation(curve_data, frames, start)

    az_deg = math.degrees(az)
    el_deg = math.degrees(el)
    label = ("front", "front-right", "right", "back-right",
             "back", "back-left", "left",
             "front-left")[int(round(az_deg / 45.0)) % 8]
    return (light, f"Background light animated on arc: {label} wash "
                   f"(az {az_deg:.0f} deg, {el_deg:.0f} deg up) sweeps "
                   f"{arc_deg:.0f} deg against the key, frames "
                   f"{start}-{end} ({frames} frames), Evaluation Time "
                   f"0 -> {frames} (constant speed), -Z aimed at the "
                   f"plate — the arrow still marks the sweep centre.")


def _clear_second_background_path():
    """Remove an earlier AMVFX second-wash arc (curve + step empties)."""
    for obj in list(bpy.data.objects):
        if obj.name == BG2_PATH_NAME or \
                obj.name.startswith(BG2_ARC_EMPTY_PREFIX + "_"):
            bpy.data.objects.remove(obj, do_unlink=True)
    for curve in list(bpy.data.curves):
        if curve.name == BG2_PATH_NAME:
            bpy.data.curves.remove(curve)


def build_animate_second_background_light(context):
    """Animate the second background wash along an arc (roadmap
    camera-rig track, next stone after animating the practical
    lamp): the second wash becomes a real light move in the
    timeline, playing against the first wash's arc on the same
    stage — the second head of the background pair, moving against
    the first.

    * needs an AMVFX_BgLight2 — refused in plain language when
      missing, nothing half-applied. (Run 'Add Second Background
      Wash + Direction Arrow' first; its azimuth/elevation are the
      centre of the sweep, and its strength is the light that
      travels.)
    * the arc is built (or rebuilt) here from the panel props — it is
      fully determined by them, so there is no separate planning
      button: an AMVFX_Bg2Path curve through the sampled arc points
      at a fixed elevation, centred on the panel second-wash
      azimuth, sweeping ``bg2_arc`` degrees from camera-right
      toward camera-left — the OPPOSITE direction to the first
      wash, which sweeps left-to-right, so the two washes cross
      each other while the key sweeps the same way as the second
      wash — plus one AMVFX_Bg2Arc_NN empty per sampled step, each
      aimed at the plate centre, so the sweep reads in the
      viewport before anything plays;
    * the curve becomes a path (``use_path = True``) with
      ``path_duration`` = the panel's frame count, and its Evaluation
      Time is keyframed 0 at the start frame and ``frames`` at the end
      frame — the same values as
      amvfx/second_background_animation.py, which shares the ramp
      with the first wash, the key, the fill, the rim, the camera
      and the subject moves so the seven stay in step at equal
      frame counts; the keys are LINEAR, so the light travels at a
      constant speed (ease in/out is a Graph Editor edit, not a
      default);
    * a Follow Path constraint puts the light on the curve
      (``use_curve_follow`` off — the aim comes from the Damped
      Track, not the curve tangent) and a Damped Track constraint
      (track -Z) keeps it aimed at the AMVFX_PlateTarget empty at
      the plate centre — the same target the camera, the key, the
      fill, the rim and the first wash aim at. Damped Track, not
      Locked Track: the manual's Damped Track constrains one local
      axis to point at the target with a pure swing rotation, from
      any position, while Locked Track confines its track axis to
      the plane perpendicular to the locked axis — and the second-
      wash arc leaves the y=0 plane the camera paths live in (at
      elevation 20 the light sits ~1.7 units above it), so a
      lock-Y track could never aim down at the plate. For a Sun
      light the unconstrained roll is irrelevant: only the -Z
      direction reaches the render;
    * the light's own location is zeroed first: a Follow Path owner's
      location is used as an offset from its position on the path
      (manual), so a non-zero location would shift the light off the
      curve. A Sun's location does not affect the render, so zeroing
      it costs nothing;
    * the direction arrow is left where Add Second Background Wash
      put it: it marks the sweep centre (the panel azimuth/
      elevation), not the light's current position — the light
      itself travels the arc;
    * re-running rebuilds the arc, replaces the two constraints and
      re-keys the curve (no duplicates, no stacked F-curves).

    The sampling math is the same as
    amvfx/second_background_animation.py (the add-on ships
    standalone, so the two formulas are duplicated here, as with
    the first wash in amvfx/background_animation.py).
    """
    import math

    from mathutils import Vector

    props = context.scene.amvfx
    light = bpy.data.objects.get(BG2_LIGHT_NAME)
    if light is None:
        return None, ("No second background wash yet — run 'Add "
                      "Second Background Wash + Direction Arrow' first.")
    az = math.radians(max(0.0, min(360.0, props.bg2_azimuth)))
    el = math.radians(max(5.0, min(89.0, props.bg2_elevation)))
    arc_deg = max(1.0, min(180.0, props.bg2_arc))
    radius = 5.0  # where build_second_background_light places the light
    steps = 6
    frames = max(2, props.bg2_frames)
    start = max(1, props.bg2_start_frame)
    end = start + frames - 1

    pts = []
    for i in range(steps):
        t = i / (steps - 1)  # 0 at the start of the move, 1 at the end
        # Wrap into [0, 360): the sweep can cross the 0/360 seam.
        # NOTE the sign: the second wash sweeps RIGHT-to-LEFT
        # (az + arc/2 toward az - arc/2), WITH the key and against
        # the first wash. The default centre azimuth 180 with a
        # 60-degree arc starts at 210 and ends at 150.
        a = (math.degrees(az) + arc_deg / 2.0 * (1.0 - 2.0 * t)) % 360.0
        a = math.radians(a)
        pts.append((radius * math.sin(a) * math.cos(el),
                    radius * math.sin(el),
                    radius * math.cos(a) * math.cos(el)))

    # Aim target at the plate centre (reused on re-run; shared with
    # the camera, key-light, fill-light, rim-light and first-wash
    # animations).
    target = bpy.data.objects.get(TARGET_NAME)
    if target is None:
        target = bpy.data.objects.new(TARGET_NAME, None)
        target.empty_display_type = "PLAIN_AXES"
        target.empty_display_size = 0.1
        context.collection.objects.link(target)
    target.location = (0.0, 0.0, 0.0)

    # Replace any earlier AMVFX constraints on the light, then rebuild
    # the arc curve (the old curve's Follow Path target would dangle
    # otherwise — the constraints are re-added below, targeting the
    # new curve).
    for con in list(light.constraints):
        if con.name in (FOLLOW_CONSTRAINT_NAME, AIM_CONSTRAINT_NAME):
            light.constraints.remove(con)
    _clear_second_background_path()
    curve_data = bpy.data.curves.new(BG2_PATH_NAME, "CURVE")
    curve_data.dimensions = "3D"
    curve_data.bevel_depth = 0.01
    curve_data.bevel_resolution = 2
    spline = curve_data.splines.new("POLY")
    spline.points.add(len(pts) - 1)
    for i, p in enumerate(pts):
        spline.points[i].co = (p[0], p[1], p[2], 1.0)
    curve_obj = bpy.data.objects.new(BG2_PATH_NAME, curve_data)
    context.collection.objects.link(curve_obj)

    for i, p in enumerate(pts):
        name = f"{BG2_ARC_EMPTY_PREFIX}_{i:02d}"
        empty = bpy.data.objects.new(name, None)
        empty.empty_display_type = "PLAIN_AXES"
        empty.empty_display_size = 0.15
        context.collection.objects.link(empty)
        empty.location = p
        aim = Vector((0.0, 0.0, 0.0)) - Vector(p)
        empty.rotation_mode = "QUATERNION"
        empty.rotation_quaternion = aim.to_track_quat("-Z", "Y")

    follow = light.constraints.new("FOLLOW_PATH")
    follow.name = FOLLOW_CONSTRAINT_NAME
    follow.target = curve_obj
    follow.use_curve_follow = False
    aim_con = light.constraints.new("DAMPED_TRACK")
    aim_con.name = AIM_CONSTRAINT_NAME
    aim_con.target = target
    aim_con.track_axis = "TRACK_NEGATIVE_Z"
    # Follow Path treats the owner's location as an offset from the
    # path — zero it so the light sits exactly on the curve.
    light.location = (0.0, 0.0, 0.0)

    _key_path_animation(curve_data, frames, start)

    az_deg = math.degrees(az)
    el_deg = math.degrees(el)
    label = ("front", "front-right", "right", "back-right",
             "back", "back-left", "left",
             "front-left")[int(round(az_deg / 45.0)) % 8]
    return (light, f"Second background wash animated on arc: {label} "
                   f"wash (az {az_deg:.0f} deg, {el_deg:.0f} deg up) "
                   f"sweeps {arc_deg:.0f} deg with the key, against "
                   f"the first wash, frames {start}-{end} ({frames} "
                   f"frames), Evaluation Time 0 -> {frames} "
                   f"(constant speed), -Z aimed at the plate — the "
                   f"arrow still marks the sweep centre.")


def _clear_practical():
    """Remove an earlier AMVFX practical lamp (parent + parts + light).

    Matches exact part names, or the "AMVFX_Practical_" prefix for
    any part built under the parent — but NOT the bare
    "AMVFX_Practical" prefix: that also matches the second lamp
    ("AMVFX_Practical2...") and the lamp arc's step empties
    ("AMVFX_PracticalArc_NN"), and re-placing the first lamp used
    to delete the second lamp with it (v0.22.0 fix). The arc
    empties belong to _clear_practical_path, which
    build_practical_lamp calls right after this one.
    """
    names = (PRACTICAL_NAME, PRACTICAL_BASE_NAME, PRACTICAL_STAND_NAME,
             PRACTICAL_SHADE_NAME, PRACTICAL_BULB_NAME,
             PRACTICAL_LIGHT_NAME)
    for obj in list(bpy.data.objects):
        if obj.name in names or \
                obj.name.startswith(PRACTICAL_NAME + "_"):
            bpy.data.objects.remove(obj, do_unlink=True)


def build_practical_lamp(context):
    """Visible practical lamp (roadmap camera-rig track, thirteenth
    stone): a lamp the camera can see, standing on the ground plane
    in front of the plate, so the background wash has a source in
    frame — the next stone after the background light's arc
    animation, which left the four-point rig complete but sourceless.

    * creates (or reuses) an ``AMVFX_Practical`` parent empty on the
      floor (y = -1, the ground plane's height) at the panel azimuth
      and distance — azimuth 0, straight in front, by default, the
      same side the background wash comes from — with four child
      meshes parented to it: a base disc, a stand, a shade cone
      (wider at the bottom, like a real lampshade) and a bulb sphere
      sitting mid-shade;
    * the bulb gets an emissive material (``AMVFX_PracticalGlow``,
      emission strength 5) in the panel lamp gel's colour — warm
      tungsten, about 2700 K, by default — so it glows without
      clipping the plate, and a Point light
      (``AMVFX_PracticalLight``) sits inside the shade at the bulb,
      the SAME gel colour, at the panel strength — about an 800 lm
      LED bulb by default (2.0 W; Blender manual's "Power of Lights"
      table: 800 lm LED = 2.1 W). The lamp is the alibi the audience
      reads; the Point light is the worker that throws the warm
      pool — the split the lighting guides agree on (see
      docs/depth-3d-lighting-guide.md). A gel on a lamp is a
      different bulb, not a sheet in front of one: a cool bulb is a
      daylight bulb, a red bulb is a red bulb — and re-running with
      a different gel re-colours the same bulb and the same Point
      light (no duplicates);
    * the parts are built at local coordinates (parent empty has
      identity rotation, so local Y is world up) and scaled from the
      panel height — base, stand, shade and bulb all stay in
      proportion, so a taller lamp is the same lamp, bigger;
    * re-running replaces the whole lamp (no duplicates).

    The placement math is the same as amvfx/practical_lamp.py (the
    add-on ships standalone, so the two formulas are duplicated
    here): position = (sin(az) * distance, -1, cos(az) * distance)
    with azimuth 0 = straight in front of the plate (camera side,
    +Z), the same compass as amvfx/lighting.py. The lamp stands ON
    the floor, not at the background light's height: a Sun's position
    does not affect the render, but a lamp is a thing in the room,
    and things in rooms stand on the floor. The default distance
    (2.5) sits inside the ground plane's default depth (4.0); an
    editor who pushes the lamp further out should extend the ground
    plane to match.
    """
    import math

    from mathutils import Vector

    props = context.scene.amvfx
    az = math.radians(max(0.0, min(360.0, props.practical_azimuth)))
    dist = max(0.5, min(10.0, props.practical_distance))
    height = max(0.3, min(2.0, props.practical_height))
    strength = max(0.05, min(22.0, props.practical_strength))
    # Floor position: sin(az) across, cos(az) toward the camera, on
    # the ground plane (y = -1). Same compass as the lights.
    base_pos = Vector((math.sin(az) * dist, -1.0, math.cos(az) * dist))
    # Part dimensions as fractions of the height (same ratios as
    # amvfx/practical_lamp.py lamp_parts).
    base_h = 0.035 * height
    shade_h = 0.25 * height
    stand_top = height - shade_h
    parts = {
        "base_radius": 0.14 * height,
        "base_height": base_h,
        "base_y": base_h / 2.0,
        "stand_radius": 0.022 * height,
        "stand_height": stand_top - base_h,
        "stand_y": base_h + (stand_top - base_h) / 2.0,
        "shade_height": shade_h,
        "shade_bottom_radius": 0.20 * height,
        "shade_top_radius": 0.11 * height,
        "shade_y": height - shade_h / 2.0,
        "bulb_radius": 0.06 * height,
        "bulb_y": height - shade_h / 2.0,
    }
    gel = (*GEL_RGB[props.lamp_gel], 1.0)  # the panel lamp gel as
    # an RGBA bulb colour: warm tungsten (~2700 K) by default, the
    # bulb the lamp already had, so the default look is unchanged.
    # The bulb material AND the Point light both take this gel, so
    # the glow and the light never disagree.

    _clear_practical()
    # Also drop a stale lamp arc (curve object + datablock): the
    # name-prefix clear above removes the arc's objects, but the
    # curve datablock would linger orphaned in bpy.data.curves —
    # the same stale-arc class of bug the four lights fixed in
    # v0.16.0, now for the lamp too.
    _clear_practical_path()
    parent = bpy.data.objects.new(PRACTICAL_NAME, None)
    parent.empty_display_type = "PLAIN_AXES"
    parent.empty_display_size = 0.15
    context.collection.objects.link(parent)
    parent.location = base_pos

    def _metal_mat():
        mat = bpy.data.materials.get(PRACTICAL_METAL_MAT_NAME) or \
            bpy.data.materials.new(PRACTICAL_METAL_MAT_NAME)
        mat.use_nodes = True
        bsdf = mat.node_tree.nodes.get("Principled BSDF")
        if bsdf is not None:
            bsdf.inputs["Base Color"].default_value = (0.12, 0.09, 0.06, 1.0)
            rough = bsdf.inputs.get("Roughness")
            if rough is not None:
                rough.default_value = 0.4
            metal = bsdf.inputs.get("Metallic")
            if metal is not None:
                metal.default_value = 0.8
        return mat

    def _shade_mat():
        mat = bpy.data.materials.get(PRACTICAL_SHADE_MAT_NAME) or \
            bpy.data.materials.new(PRACTICAL_SHADE_MAT_NAME)
        mat.use_nodes = True
        bsdf = mat.node_tree.nodes.get("Principled BSDF")
        if bsdf is not None:
            # Warm dark fabric, like a linen shade.
            bsdf.inputs["Base Color"].default_value = (0.35, 0.22, 0.12, 1.0)
            rough = bsdf.inputs.get("Roughness")
            if rough is not None:
                rough.default_value = 0.9
        return mat

    def _glow_mat():
        mat = bpy.data.materials.get(PRACTICAL_GLOW_MAT_NAME) or \
            bpy.data.materials.new(PRACTICAL_GLOW_MAT_NAME)
        mat.use_nodes = True
        bsdf = mat.node_tree.nodes.get("Principled BSDF")
        if bsdf is not None:
            bsdf.inputs["Base Color"].default_value = gel
            emission = bsdf.inputs.get("Emission Color")
            if emission is not None:
                emission.default_value = gel
            strength_in = bsdf.inputs.get("Emission Strength")
            if strength_in is not None:
                strength_in.default_value = BULB_EMISSION * max(
                    MASTER_DIMMER_MIN,
                    min(MASTER_DIMMER_MAX,
                        float(props.master_dimmer)))
        return mat

    # Cylinder/cone primitives point along local Z; -90 deg about X
    # stands them on local Y (up). For the shade cone the apex
    # (radius2, +Z) ends up on top, so the wide end sits at the
    # bottom — a lampshade, not a funnel.
    metal = _metal_mat()
    bpy.ops.mesh.primitive_cylinder_add(
        vertices=32, radius=parts["base_radius"],
        depth=parts["base_height"],
        location=(0.0, parts["base_y"], 0.0))
    base = context.active_object
    base.name = PRACTICAL_BASE_NAME
    base.rotation_euler = (-math.pi / 2.0, 0.0, 0.0)
    base.parent = parent
    base.data.materials.append(metal)
    bpy.ops.mesh.primitive_cylinder_add(
        vertices=16, radius=parts["stand_radius"],
        depth=parts["stand_height"],
        location=(0.0, parts["stand_y"], 0.0))
    stand = context.active_object
    stand.name = PRACTICAL_STAND_NAME
    stand.rotation_euler = (-math.pi / 2.0, 0.0, 0.0)
    stand.parent = parent
    stand.data.materials.append(metal)
    shade_mat = _shade_mat()
    bpy.ops.mesh.primitive_cone_add(
        vertices=32, radius1=parts["shade_bottom_radius"],
        radius2=parts["shade_top_radius"],
        depth=parts["shade_height"],
        location=(0.0, parts["shade_y"], 0.0))
    shade = context.active_object
    shade.name = PRACTICAL_SHADE_NAME
    shade.rotation_euler = (-math.pi / 2.0, 0.0, 0.0)
    shade.parent = parent
    shade.data.materials.append(shade_mat)
    bpy.ops.mesh.primitive_uv_sphere_add(
        radius=parts["bulb_radius"],
        location=(0.0, parts["bulb_y"], 0.0))
    bulb = context.active_object
    bulb.name = PRACTICAL_BULB_NAME
    bulb.parent = parent
    bulb.data.materials.append(_glow_mat())

    light_data = bpy.data.lights.get(PRACTICAL_LIGHT_NAME) or \
        bpy.data.lights.new(PRACTICAL_LIGHT_NAME, "POINT")
    light_data.energy = _scaled_energy(strength,
                                       props.master_dimmer)
    light_data.color = GEL_RGB[props.lamp_gel]
    light_obj = bpy.data.objects.new(PRACTICAL_LIGHT_NAME, light_data)
    context.collection.objects.link(light_obj)
    light_obj.location = (0.0, parts["bulb_y"], 0.0)
    light_obj.parent = parent

    az_deg = math.degrees(az)
    label = ("front", "front-right", "right", "back-right",
             "back", "back-left", "left",
             "front-left")[int(round(az_deg / 45.0)) % 8]
    return (parent, f"Practical lamp: floor lamp at {label} "
                    f"(az {az_deg:.0f} deg), {dist:.1f} out, "
                    f"{height:.2f} tall, "
                    f"{GEL_LABEL[props.lamp_gel]} {strength:.1f} W "
                    f"Point light inside the shade — the visible "
                    f"source for the background wash.")


def _clear_practical_path():
    """Remove an earlier AMVFX lamp arc (curve + step empties).

    Mirrors _clear_background_path: the curve object AND its
    datablock go, so re-placing the lamp after animating it leaves
    no orphaned curve behind. (The plain _clear_practical name
    clear removes the arc's objects by prefix, but the datablock
    would linger in bpy.data.curves.)
    """
    for obj in list(bpy.data.objects):
        if obj.name == PRACTICAL_PATH_NAME or \
                obj.name.startswith(PRACTICAL_ARC_EMPTY_PREFIX + "_"):
            bpy.data.objects.remove(obj, do_unlink=True)
    for curve in list(bpy.data.curves):
        if curve.name == PRACTICAL_PATH_NAME:
            bpy.data.curves.remove(curve)


def build_animate_practical_lamp(context):
    """Animate the practical lamp along a floor arc (roadmap
    camera-rig track, fourteenth stone): the visible source for the
    background wash becomes a real move in the timeline, travelling
    WITH the wash — the next stone after the lamp itself (v0.16.0),
    which left the lamp standing still at the sweep centre while
    the wash arced across the backdrop.

    * needs an AMVFX_Practical lamp — refused in plain language
      when missing, nothing half-applied. (Run 'Add Practical Lamp
      (Visible Source)' first; its azimuth and distance are the
      centre of the sweep, and its Point light rides inside the
      shade.)
    * the arc is built (or rebuilt) here from the panel props — it
      is fully determined by them, so there is no separate planning
      button: an AMVFX_PracticalPath curve through the sampled arc
      points on the floor (y = -1, the ground plane's height) at
      the lamp's own distance — the radius is the panel distance
      (2.5 by default), not the lights' 5.0, because a lamp is a
      thing in the room and the floor arc is the only arc it can
      take — centred on the panel lamp azimuth, sweeping
      ``practical_arc`` degrees from camera-left toward
      camera-right — the SAME direction as the background wash,
      against the key, so the visible source travels with the light
      it motivates and the two never disagree mid-shot — plus one
      AMVFX_PracticalArc_NN empty per sampled step, so the sweep
      reads in the viewport before anything plays. Unlike the
      lights' step empties, these are NOT aimed at the plate: they
      mark floor positions, and a floor position has no direction,
      so they stay unrotated;
    * the curve becomes a path (``use_path = True``) with
      ``path_duration`` = the panel's frame count, and its
      Evaluation Time is keyframed 0 at the start frame and
      ``frames`` at the end frame — the same values as
      amvfx/practical_animation.py, which shares the ramp with the
      background light, the key, the fill, the rim, the camera and
      the subject moves so the seven stay in step at equal frame
      counts; the keys are LINEAR, so the lamp travels at a
      constant speed (ease in/out is a Graph Editor edit, not a
      default);
    * a Follow Path constraint puts the lamp's parent empty on the
      curve (``use_curve_follow`` off — a lamp stays upright, it
      does not lean into its direction of travel the way a camera
      or a subject marker does) and there is NO aim constraint:
      the Suns need a Damped Track to keep their -Z aimed at the
      plate, but a lamp has nothing to aim — its Point light is
      omnidirectional, and the child meshes and the Point light
      are parented to the empty, so the whole lamp rides the curve
      as one;
    * the parent's own location is zeroed first: a Follow Path
      owner's location is used as an offset from its position on
      the path (manual), so a non-zero location would shift the
      lamp off the curve. The children sit in local coordinates
      relative to the parent, so zeroing the parent costs them
      nothing — they follow it;
    * re-running rebuilds the arc, replaces the constraint and
      re-keys the curve (no duplicates, no stacked F-curves).

    The sampling math is the same as
    amvfx/practical_animation.py (the add-on ships standalone, so
    the two formulas are duplicated here, as with the background
    light in amvfx/background_animation.py).
    """
    import math

    props = context.scene.amvfx
    lamp = bpy.data.objects.get(PRACTICAL_NAME)
    if lamp is None:
        return None, ("No practical lamp yet — run 'Add Practical "
                      "Lamp (Visible Source)' first.")
    az = math.radians(max(0.0, min(360.0, props.practical_azimuth)))
    dist = max(0.5, min(10.0, props.practical_distance))
    arc_deg = max(1.0, min(180.0, props.practical_arc))
    steps = 6
    frames = max(2, props.practical_frames)
    start = max(1, props.practical_start_frame)
    end = start + frames - 1

    pts = []
    for i in range(steps):
        t = i / (steps - 1)  # 0 at the start of the move, 1 at the end
        # Wrap into [0, 360): the sweep can cross the 0/360 seam.
        # NOTE the sign: the lamp sweeps LEFT-to-RIGHT (az - arc/2
        # toward az + arc/2), WITH the background wash and against
        # the key. The default centre azimuth 0 with a 60-degree
        # arc starts at 330 and ends at 30.
        a = (math.degrees(az) - arc_deg / 2.0 * (1.0 - 2.0 * t)) % 360.0
        a = math.radians(a)
        pts.append((dist * math.sin(a), -1.0, dist * math.cos(a)))

    # Replace any earlier AMVFX Follow Path constraint on the lamp
    # parent, then rebuild the arc curve (the old curve's Follow
    # Path target would dangle otherwise — the constraint is
    # re-added below, targeting the new curve).
    for con in list(lamp.constraints):
        if con.name == FOLLOW_CONSTRAINT_NAME:
            lamp.constraints.remove(con)
    _clear_practical_path()
    curve_data = bpy.data.curves.new(PRACTICAL_PATH_NAME, "CURVE")
    curve_data.dimensions = "3D"
    curve_data.bevel_depth = 0.01
    curve_data.bevel_resolution = 2
    spline = curve_data.splines.new("POLY")
    spline.points.add(len(pts) - 1)
    for i, p in enumerate(pts):
        spline.points[i].co = (p[0], p[1], p[2], 1.0)
    curve_obj = bpy.data.objects.new(PRACTICAL_PATH_NAME, curve_data)
    context.collection.objects.link(curve_obj)

    for i, p in enumerate(pts):
        name = f"{PRACTICAL_ARC_EMPTY_PREFIX}_{i:02d}"
        empty = bpy.data.objects.new(name, None)
        empty.empty_display_type = "PLAIN_AXES"
        empty.empty_display_size = 0.15
        context.collection.objects.link(empty)
        empty.location = p
        # Deliberately NOT aimed at the plate: these mark floor
        # positions, and a floor position has no direction.

    follow = lamp.constraints.new("FOLLOW_PATH")
    follow.name = FOLLOW_CONSTRAINT_NAME
    follow.target = curve_obj
    follow.use_curve_follow = False
    # Follow Path treats the owner's location as an offset from the
    # path — zero it so the lamp sits exactly on the curve. The
    # children are in local coordinates, so they follow the parent.
    lamp.location = (0.0, 0.0, 0.0)

    _key_path_animation(curve_data, frames, start)

    az_deg = math.degrees(az)
    label = ("front", "front-right", "right", "back-right",
             "back", "back-left", "left",
             "front-left")[int(round(az_deg / 45.0)) % 8]
    return (lamp, f"Practical lamp animated on floor arc: {label} "
                  f"lamp (az {az_deg:.0f} deg, {dist:.1f} out) sweeps "
                  f"{arc_deg:.0f} deg with the background wash, "
                  f"frames {start}-{end} ({frames} frames), "
                  f"Evaluation Time 0 -> {frames} (constant speed) "
                  f"— the visible source travels with the wash, "
                  f"upright, no aim needed.")


def _clear_practical2():
    """Remove an earlier AMVFX second practical lamp (parent + parts
    + light).

    The mirror of _clear_practical for the second lamp: exact part
    names, or the "AMVFX_Practical2_" prefix. The bare
    "AMVFX_Practical2" prefix would also match the second lamp's
    arc step empties ("AMVFX_Practical2Arc_NN") — those belong to
    _clear_practical2_path, called right after this one — and it
    must never match the first lamp: "AMVFX_Practical..." does not
    start with "AMVFX_Practical2", so the two clears cannot delete
    each other's lamp.
    """
    names = (PRACTICAL2_NAME, PRACTICAL2_BASE_NAME,
             PRACTICAL2_STAND_NAME, PRACTICAL2_SHADE_NAME,
             PRACTICAL2_BULB_NAME, PRACTICAL2_LIGHT_NAME)
    for obj in list(bpy.data.objects):
        if obj.name in names or \
                obj.name.startswith(PRACTICAL2_NAME + "_"):
            bpy.data.objects.remove(obj, do_unlink=True)


def _clear_practical2_path():
    """Remove an earlier AMVFX second-lamp arc (curve + step empties).

    Mirrors _clear_practical_path: the curve object AND its
    datablock go, so re-placing the second lamp after animating it
    leaves no orphaned curve behind — the same class of bug the
    first lamp fixed in v0.17.0, wired in here in v0.22.0 ahead of
    the animation stone, and exercised by the headless test from
    v0.23.0.
    """
    for obj in list(bpy.data.objects):
        if obj.name == PRACTICAL2_PATH_NAME or \
                obj.name.startswith(PRACTICAL2_ARC_EMPTY_PREFIX + "_"):
            bpy.data.objects.remove(obj, do_unlink=True)
    for curve in list(bpy.data.curves):
        if curve.name == PRACTICAL2_PATH_NAME:
            bpy.data.curves.remove(curve)


def build_practical2_lamp(context):
    """Second visible practical lamp (roadmap camera-rig track,
    nineteenth stone): a lamp the camera can see, standing on the
    ground plane BEHIND the plate, so the second background wash
    has a source in frame — the next stone after the lighting
    presets (v0.21.0), which left the four-point rig complete but
    the back wash sourceless: the second wash is a Sun behind the
    plate, directional and invisible in frame, so the wash it
    throws has nothing in the shot to justify it. The first lamp
    (v0.16.0) did this for the front wash; this is the same lamp,
    built twice, on the other side.

    * creates (or reuses) an ``AMVFX_Practical2`` parent empty on
      the floor (y = -1, the ground plane's height) at the panel
      azimuth and distance — azimuth 180, directly behind the
      plate, by default, the same side the second background wash
      comes from — with four child meshes parented to it: a base
      disc, a stand, a shade cone (wider at the bottom, like a real
      lampshade) and a bulb sphere sitting mid-shade;
    * the bulb gets its own emissive material
      (``AMVFX_Practical2Glow``, emission strength 5) in the panel
      second-lamp gel's colour — warm tungsten, about 2700 K, by
      default, the same bulb as the first lamp — so it glows without
      clipping the plate, and a Point light
      (``AMVFX_Practical2Light``) sits inside the shade at the bulb,
      the SAME gel colour, at the panel strength — about an 800 lm
      LED bulb by default (2.0 W; Blender manual's "Power of Lights"
      table: 800 lm LED = 2.1 W). The lamp is the alibi the audience
      reads; the Point light is the worker that throws the warm
      pool — the split the lighting guides agree on (see
      docs/depth-3d-lighting-guide.md). The two lamps share the
      shade and metal materials — they are the same kind of fixture
      in the same room — but NOT the glow material: each lamp has
      its own, so gelling one lamp never recolours the other's bulb
      (v0.24.0). The wash gels are planning colours for the Suns,
      not the lamps' bulbs — the first lamp stays warm while its
      wash is green, so the second lamp stays warm while its wash
      is magenta, until an editor gels a lamp on purpose;
    * the parts are built at local coordinates (parent empty has
      identity rotation, so local Y is world up) and scaled from the
      panel height — base, stand, shade and bulb all stay in
      proportion, so a taller lamp is the same lamp, bigger;
    * re-running replaces the whole lamp (no duplicates) and never
      touches the first lamp: _clear_practical2 matches only
      "AMVFX_Practical2" names, and the v0.22.0 _clear_practical
      fix means re-placing the first lamp no longer deletes this
      one either.

    The placement math is the same as
    amvfx/second_practical_lamp.py (the add-on ships standalone, so
    the two formulas are duplicated here): position = (sin(az) *
    distance, -1, cos(az) * distance) with azimuth 180 = directly
    behind the plate (-Z), the same compass as amvfx/lighting.py.
    The lamp stands ON the floor, not at the second wash's height:
    a Sun's position does not affect the render, but a lamp is a
    thing in the room, and things in rooms stand on the floor. The
    default distance (2.5) sits inside the ground plane's default
    depth (4.0); an editor who pushes the lamp further out should
    extend the ground plane to match.
    """
    import math

    from mathutils import Vector

    props = context.scene.amvfx
    az = math.radians(max(0.0, min(360.0, props.practical2_azimuth)))
    dist = max(0.5, min(10.0, props.practical2_distance))
    height = max(0.3, min(2.0, props.practical2_height))
    strength = max(0.05, min(22.0, props.practical2_strength))
    # Floor position: sin(az) across, cos(az) toward the camera, on
    # the ground plane (y = -1). Same compass as the lights.
    base_pos = Vector((math.sin(az) * dist, -1.0, math.cos(az) * dist))
    # Part dimensions as fractions of the height (same ratios as
    # amvfx/practical_lamp.py lamp_parts — the two lamps are the
    # same lamp, built twice).
    base_h = 0.035 * height
    shade_h = 0.25 * height
    stand_top = height - shade_h
    parts = {
        "base_radius": 0.14 * height,
        "base_height": base_h,
        "base_y": base_h / 2.0,
        "stand_radius": 0.022 * height,
        "stand_height": stand_top - base_h,
        "stand_y": base_h + (stand_top - base_h) / 2.0,
        "shade_height": shade_h,
        "shade_bottom_radius": 0.20 * height,
        "shade_top_radius": 0.11 * height,
        "shade_y": height - shade_h / 2.0,
        "bulb_radius": 0.06 * height,
        "bulb_y": height - shade_h / 2.0,
    }
    gel = (*GEL_RGB[props.lamp2_gel], 1.0)  # the panel second-lamp
    # gel as an RGBA bulb colour: warm tungsten (~2700 K) by
    # default, the bulb the lamp already had, so the default look is
    # unchanged. The bulb material AND the Point light both take
    # this gel, so the glow and the light never disagree.

    _clear_practical2()
    # Also drop a stale second-lamp arc (curve object + datablock),
    # wired in ahead of the animation stone: nothing builds one
    # yet, so this is a no-op today.
    _clear_practical2_path()
    parent = bpy.data.objects.new(PRACTICAL2_NAME, None)
    parent.empty_display_type = "PLAIN_AXES"
    parent.empty_display_size = 0.15
    context.collection.objects.link(parent)
    parent.location = base_pos

    def _metal_mat():
        mat = bpy.data.materials.get(PRACTICAL_METAL_MAT_NAME) or \
            bpy.data.materials.new(PRACTICAL_METAL_MAT_NAME)
        mat.use_nodes = True
        bsdf = mat.node_tree.nodes.get("Principled BSDF")
        if bsdf is not None:
            bsdf.inputs["Base Color"].default_value = (0.12, 0.09, 0.06, 1.0)
            rough = bsdf.inputs.get("Roughness")
            if rough is not None:
                rough.default_value = 0.4
            metal = bsdf.inputs.get("Metallic")
            if metal is not None:
                metal.default_value = 0.8
        return mat

    def _shade_mat():
        mat = bpy.data.materials.get(PRACTICAL_SHADE_MAT_NAME) or \
            bpy.data.materials.new(PRACTICAL_SHADE_MAT_NAME)
        mat.use_nodes = True
        bsdf = mat.node_tree.nodes.get("Principled BSDF")
        if bsdf is not None:
            # Warm dark fabric, like a linen shade.
            bsdf.inputs["Base Color"].default_value = (0.35, 0.22, 0.12, 1.0)
            rough = bsdf.inputs.get("Roughness")
            if rough is not None:
                rough.default_value = 0.9
        return mat

    def _glow_mat():
        # The second lamp has its OWN glow material
        # (AMVFX_Practical2Glow), not the first lamp's: the two
        # lamps share the shade and metal materials — they are the
        # same kind of fixture — but a gel is per-fixture, and a
        # shared glow material would mean gelling one lamp
        # re-colours the other's bulb too. Splitting it here is the
        # fix for that latent bug (v0.24.0).
        mat = bpy.data.materials.get(PRACTICAL2_GLOW_MAT_NAME) or \
            bpy.data.materials.new(PRACTICAL2_GLOW_MAT_NAME)
        mat.use_nodes = True
        bsdf = mat.node_tree.nodes.get("Principled BSDF")
        if bsdf is not None:
            bsdf.inputs["Base Color"].default_value = gel
            emission = bsdf.inputs.get("Emission Color")
            if emission is not None:
                emission.default_value = gel
            strength_in = bsdf.inputs.get("Emission Strength")
            if strength_in is not None:
                strength_in.default_value = BULB_EMISSION * max(
                    MASTER_DIMMER_MIN,
                    min(MASTER_DIMMER_MAX,
                        float(props.master_dimmer)))
        return mat

    # Cylinder/cone primitives point along local Z; -90 deg about X
    # stands them on local Y (up). For the shade cone the apex
    # (radius2, +Z) ends up on top, so the wide end sits at the
    # bottom — a lampshade, not a funnel.
    metal = _metal_mat()
    bpy.ops.mesh.primitive_cylinder_add(
        vertices=32, radius=parts["base_radius"],
        depth=parts["base_height"],
        location=(0.0, parts["base_y"], 0.0))
    base = context.active_object
    base.name = PRACTICAL2_BASE_NAME
    base.rotation_euler = (-math.pi / 2.0, 0.0, 0.0)
    base.parent = parent
    base.data.materials.append(metal)
    bpy.ops.mesh.primitive_cylinder_add(
        vertices=16, radius=parts["stand_radius"],
        depth=parts["stand_height"],
        location=(0.0, parts["stand_y"], 0.0))
    stand = context.active_object
    stand.name = PRACTICAL2_STAND_NAME
    stand.rotation_euler = (-math.pi / 2.0, 0.0, 0.0)
    stand.parent = parent
    stand.data.materials.append(metal)
    shade_mat = _shade_mat()
    bpy.ops.mesh.primitive_cone_add(
        vertices=32, radius1=parts["shade_bottom_radius"],
        radius2=parts["shade_top_radius"],
        depth=parts["shade_height"],
        location=(0.0, parts["shade_y"], 0.0))
    shade = context.active_object
    shade.name = PRACTICAL2_SHADE_NAME
    shade.rotation_euler = (-math.pi / 2.0, 0.0, 0.0)
    shade.parent = parent
    shade.data.materials.append(shade_mat)
    bpy.ops.mesh.primitive_uv_sphere_add(
        radius=parts["bulb_radius"],
        location=(0.0, parts["bulb_y"], 0.0))
    bulb = context.active_object
    bulb.name = PRACTICAL2_BULB_NAME
    bulb.parent = parent
    bulb.data.materials.append(_glow_mat())

    light_data = bpy.data.lights.get(PRACTICAL2_LIGHT_NAME) or \
        bpy.data.lights.new(PRACTICAL2_LIGHT_NAME, "POINT")
    light_data.energy = _scaled_energy(strength,
                                       props.master_dimmer)
    light_data.color = GEL_RGB[props.lamp2_gel]
    light_obj = bpy.data.objects.new(PRACTICAL2_LIGHT_NAME, light_data)
    context.collection.objects.link(light_obj)
    light_obj.location = (0.0, parts["bulb_y"], 0.0)
    light_obj.parent = parent

    az_deg = math.degrees(az)
    label = ("front", "front-right", "right", "back-right",
             "back", "back-left", "left",
             "front-left")[int(round(az_deg / 45.0)) % 8]
    return (parent, f"Second practical lamp: floor lamp at {label} "
                    f"(az {az_deg:.0f} deg), {dist:.1f} out, "
                    f"{height:.2f} tall, "
                    f"{GEL_LABEL[props.lamp2_gel]} {strength:.1f} W "
                    f"Point light inside the shade — the visible "
                    f"source for the second background wash.")


def build_animate_practical2_lamp(context):
    """Animate the second practical lamp along a floor arc (roadmap
    camera-rig track, twentieth stone): the visible source for the
    second background wash becomes a real move in the timeline,
    travelling WITH the back wash — the next stone after the second
    lamp itself (v0.22.0), which left the lamp standing still at
    the sweep centre while the wash arced across the backdrop, the
    same standing start the first lamp had in v0.16.0 before its
    animation landed in v0.17.0.

    * needs an AMVFX_Practical2 lamp — refused in plain language
      when missing, nothing half-applied. (Run 'Add Second
      Practical Lamp (Back Wash Source)' first; its azimuth and
      distance are the centre of the sweep, and its Point light
      rides inside the shade.)
    * the arc is built (or rebuilt) here from the panel props — it
      is fully determined by them, so there is no separate planning
      button: an AMVFX_Practical2Path curve through the sampled arc
      points on the floor (y = -1, the ground plane's height) at
      the lamp's own distance — the radius is the panel distance
      (2.5 by default), not the lights' 5.0, because a lamp is a
      thing in the room and the floor arc is the only arc it can
      take — centred on the panel lamp azimuth, sweeping
      ``practical2_arc`` degrees from camera-right toward
      camera-left — the OPPOSITE direction to the first lamp, the
      SAME direction as the second background wash, so the visible
      source travels with the light it motivates and the two never
      disagree mid-shot, WITH the key and against the first wash
      and the first lamp, so the two lamps cross each other while
      the key and the back wash move the same way — plus one
      AMVFX_Practical2Arc_NN empty per sampled step, so the sweep
      reads in the viewport before anything plays. Unlike the
      lights' step empties, these are NOT aimed at the plate: they
      mark floor positions, and a floor position has no direction,
      so they stay unrotated;
    * the curve becomes a path (``use_path = True``) with
      ``path_duration`` = the panel's frame count, and its
      Evaluation Time is keyframed 0 at the start frame and
      ``frames`` at the end frame — the same values as
      amvfx/second_practical_animation.py, which shares the ramp
      with the second wash, the first lamp, the first wash, the
      key, the fill, the rim, the camera and the subject moves so
      the nine stay in step at equal frame counts; the keys are
      LINEAR, so the lamp travels at a constant speed (ease in/out
      is a Graph Editor edit, not a default);
    * a Follow Path constraint puts the lamp's parent empty on the
      curve (``use_curve_follow`` off — a lamp stays upright, it
      does not lean into its direction of travel the way a camera
      or a subject marker does) and there is NO aim constraint:
      the Suns need a Damped Track to keep their -Z aimed at the
      plate, but a lamp has nothing to aim — its Point light is
      omnidirectional, and the child meshes and the Point light
      are parented to the empty, so the whole lamp rides the curve
      as one;
    * the parent's own location is zeroed first: a Follow Path
      owner's location is used as an offset from its position on
      the path (manual), so a non-zero location would shift the
      lamp off the curve. The children sit in local coordinates
      relative to the parent, so zeroing the parent costs them
      nothing — they follow it;
    * re-running rebuilds the arc, replaces the constraint and
      re-keys the curve (no duplicates, no stacked F-curves).

    The sampling math is the same as
    amvfx/second_practical_animation.py (the add-on ships
    standalone, so the two formulas are duplicated here, as with
    the first lamp in amvfx/practical_animation.py).
    """
    import math

    props = context.scene.amvfx
    lamp = bpy.data.objects.get(PRACTICAL2_NAME)
    if lamp is None:
        return None, ("No second practical lamp yet — run 'Add "
                      "Second Practical Lamp (Back Wash Source)' "
                      "first.")
    az = math.radians(max(0.0, min(360.0, props.practical2_azimuth)))
    dist = max(0.5, min(10.0, props.practical2_distance))
    arc_deg = max(1.0, min(180.0, props.practical2_arc))
    steps = 6
    frames = max(2, props.practical2_frames)
    start = max(1, props.practical2_start_frame)
    end = start + frames - 1

    pts = []
    for i in range(steps):
        t = i / (steps - 1)  # 0 at the start of the move, 1 at the end
        # Wrap into [0, 360): the sweep can cross the 0/360 seam.
        # NOTE the sign: the second lamp sweeps RIGHT-to-LEFT
        # (az + arc/2 toward az - arc/2), WITH the second
        # background wash and the key, against the first wash and
        # the first lamp. The default centre azimuth 180 with a
        # 60-degree arc starts at 210 and ends at 150.
        a = (math.degrees(az) + arc_deg / 2.0 * (1.0 - 2.0 * t)) % 360.0
        a = math.radians(a)
        pts.append((dist * math.sin(a), -1.0, dist * math.cos(a)))

    # Replace any earlier AMVFX Follow Path constraint on the lamp
    # parent, then rebuild the arc curve (the old curve's Follow
    # Path target would dangle otherwise — the constraint is
    # re-added below, targeting the new curve).
    for con in list(lamp.constraints):
        if con.name == FOLLOW_CONSTRAINT_NAME:
            lamp.constraints.remove(con)
    _clear_practical2_path()
    curve_data = bpy.data.curves.new(PRACTICAL2_PATH_NAME, "CURVE")
    curve_data.dimensions = "3D"
    curve_data.bevel_depth = 0.01
    curve_data.bevel_resolution = 2
    spline = curve_data.splines.new("POLY")
    spline.points.add(len(pts) - 1)
    for i, p in enumerate(pts):
        spline.points[i].co = (p[0], p[1], p[2], 1.0)
    curve_obj = bpy.data.objects.new(PRACTICAL2_PATH_NAME, curve_data)
    context.collection.objects.link(curve_obj)

    for i, p in enumerate(pts):
        name = f"{PRACTICAL2_ARC_EMPTY_PREFIX}_{i:02d}"
        empty = bpy.data.objects.new(name, None)
        empty.empty_display_type = "PLAIN_AXES"
        empty.empty_display_size = 0.15
        context.collection.objects.link(empty)
        empty.location = p
        # Deliberately NOT aimed at the plate: these mark floor
        # positions, and a floor position has no direction.

    follow = lamp.constraints.new("FOLLOW_PATH")
    follow.name = FOLLOW_CONSTRAINT_NAME
    follow.target = curve_obj
    follow.use_curve_follow = False
    # Follow Path treats the owner's location as an offset from the
    # path — zero it so the lamp sits exactly on the curve. The
    # children are in local coordinates, so they follow the parent.
    lamp.location = (0.0, 0.0, 0.0)

    _key_path_animation(curve_data, frames, start)

    az_deg = math.degrees(az)
    label = ("front", "front-right", "right", "back-right",
             "back", "back-left", "left",
             "front-left")[int(round(az_deg / 45.0)) % 8]
    return (lamp, f"Second practical lamp animated on floor arc: "
                  f"{label} lamp (az {az_deg:.0f} deg, {dist:.1f} out) "
                  f"sweeps {arc_deg:.0f} deg with the second "
                  f"background wash, frames {start}-{end} "
                  f"({frames} frames), Evaluation Time 0 -> {frames} "
                  f"(constant speed) — the visible source travels "
                  f"with the back wash, upright, no aim needed.")


# --------------------------------------------------------------------------
# operators + panel
# --------------------------------------------------------------------------

def _timeline_picker_invoke(operator, context):
    """File picker for Timeline Stacks when nothing resolvable is
    picked yet; None = proceed to execute (named error there)."""
    try:
        if getattr(operator, "entry_path", ""):
            return None
        props = context.scene.amvfx
        job = bpy.path.abspath(props.job_dir) if props.job_dir \
            else ""
        explicit = getattr(props, "timeline_json_path", "") or \
            getattr(props, "library_entry", "")
        if find_timeline_path(job, explicit):
            return None
        return _invoke_file_picker(
            operator, context,
            getattr(props, "timeline_json_path", ""))
    except Exception:
        return None


def _run_build_operator(operator, builder, context):
    """Run a (result, message[, level]) builder as an operator.

    A builder that raises reports ERROR and cancels instead of
    dumping a traceback into the panel; a builder returning None
    reports its message as ERROR; a three-tuple's level (Build
    Everything's partial WARNING) is reported as-is. Every
    outcome also lands in props.last_result (top of Generate) —
    status-bar-only feedback was invisible-success root cause.
    """
    try:
        outcome = builder(context)
    except Exception as exc:
        msg = (f"{operator.bl_label} failed: "
               f"{type(exc).__name__}: {exc}")
        operator.report({"ERROR"}, msg)
        _set_last_result(context, msg, "ERROR")
        return {"CANCELLED"}
    result, msg = outcome[0], outcome[1]
    level = outcome[2] if len(outcome) > 2 else (
        "INFO" if result is not None else "ERROR")
    operator.report({level}, msg)
    _set_last_result(context, msg, level)
    return {"FINISHED"} if result is not None else {"CANCELLED"}


class AMVFX_OT_build_everything(Operator):
    bl_idname = "amvfx.build_everything"
    bl_label = "Build Everything"
    bl_description = ("Validate the job, then build plate, camera, "
                      "ground, the five-light rig, both practical "
                      "lamps and the EXR compositor as applicable "
                      "(EXR-only jobs build the compositor alone). "
                      "Animation and the depth-layer stage stay on "
                      "their own buttons")
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return _amvfx_poll(context)

    directory: StringProperty(
        subtype="DIR_PATH", options={"HIDDEN"})

    def invoke(self, context, event):
        picked = _invoke_folder_picker(
            self, context,
            getattr(context.scene.amvfx, "job_dir", ""))
        return picked if picked else self.execute(context)

    def execute(self, context):
        _apply_picked(self, context, "directory", "job_dir")
        return _run_build_operator(self, build_everything, context)


class AMVFX_OT_build(Operator):
    bl_idname = "amvfx.build_plate"
    bl_label = "Build AMVFX Plate"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return _amvfx_poll(context)

    directory: StringProperty(
        subtype="DIR_PATH", options={"HIDDEN"})

    def invoke(self, context, event):
        picked = _invoke_folder_picker(
            self, context,
            getattr(context.scene.amvfx, "job_dir", ""))
        return picked if picked else self.execute(context)

    def execute(self, context):
        _apply_picked(self, context, "directory", "job_dir")
        return _run_build_operator(self, build_plate, context)


class AMVFX_OT_camera(Operator):
    bl_idname = "amvfx.add_camera"
    bl_label = "Add Camera from Plate"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        return _run_build_operator(self, build_camera, context)


class AMVFX_OT_ground_plane(Operator):
    bl_idname = "amvfx.add_ground_plane"
    bl_label = "Add Ground Plane"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        return _run_build_operator(self, build_ground_plane, context)


class AMVFX_OT_depth_layers(Operator):
    bl_idname = "amvfx.add_depth_layers"
    bl_label = "Add Z-Stack (Depth-Layer Stage)"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        return _run_build_operator(self, build_depth_layers, context)


class AMVFX_OT_apply_preset(Operator):
    bl_idname = "amvfx.apply_lighting_preset"
    bl_label = "Apply Lighting Preset"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        props = context.scene.amvfx
        preset = PRESETS.get(props.preset)
        if preset is None:
            self.report({"ERROR"},
                        f"Unknown lighting preset: {props.preset}")
            return {"CANCELLED"}
        # Set all twenty panel values (azimuth, elevation, strength
        # and gel for each of the five lights) from the preset.
        for light, prefix in (("key", "light"), ("fill", "fill"),
                              ("rim", "rim"), ("bg", "bg"),
                              ("bg2", "bg2")):
            az, el, strength, gel = preset[light]
            setattr(props, f"{prefix}_azimuth", az)
            setattr(props, f"{prefix}_elevation", el)
            setattr(props, f"{prefix}_strength", strength)
            setattr(props, f"{prefix}_gel", gel)
        # Set both practical lamps' gel and strength from the preset
        # as well (v0.25.0): a preset that sets a look sets the
        # whole look, lamps included, so the visible sources match
        # the washes they motivate — Interview keeps the lamps warm
        # tungsten at full strength, Music video takes them warm +
        # saturated, Noir drops them to a dim warm bulb. The lamps'
        # positions are never touched: they stay where the editor
        # put them, at the washes' azimuths. The gel and strength
        # props have different prefixes (lamp_gel /
        # practical_strength), so the four props are written
        # explicitly, not through the lights' loop above.
        lamp_gel, lamp_strength = preset["lamp"]
        lamp2_gel, lamp2_strength = preset["lamp2"]
        props.lamp_gel = lamp_gel
        props.practical_strength = lamp_strength
        props.lamp2_gel = lamp2_gel
        props.practical2_strength = lamp2_strength
        # Re-place any of the five lights and either lamp already in
        # the scene, so the rig updates in place instead of waiting
        # for the next Add press. A light or lamp that is not in the
        # scene yet simply takes the preset when it is added.
        # Re-placing a light or a lamp is the same as pressing its
        # Add button again, so it also clears that light's or lamp's
        # arc animation, if it had one — the preset sets a look, not
        # a move.
        rebuilt = []
        for name, builder, label in (
                (KEY_LIGHT_NAME, build_key_light, "key"),
                (FILL_LIGHT_NAME, build_fill_light, "fill"),
                (RIM_LIGHT_NAME, build_rim_light, "rim"),
                (BG_LIGHT_NAME, build_background_light, "background"),
                (BG2_LIGHT_NAME, build_second_background_light,
                 "second wash"),
                (PRACTICAL_NAME, build_practical_lamp,
                 "practical lamp"),
                (PRACTICAL2_NAME, build_practical2_lamp,
                 "second practical lamp")):
            if bpy.data.objects.get(name) is not None:
                builder(context)
                rebuilt.append(label)
        if rebuilt:
            note = (" — re-placed " + ", ".join(rebuilt))
        else:
            note = (" — no lights or lamps in the scene yet, they "
                    "will use the preset when added")
        self.report({"INFO"},
                    f"Lighting preset applied: "
                    f"{preset['label']}{note}")
        return {"FINISHED"}


class AMVFX_OT_animate_dimmer(Operator):
    bl_idname = "amvfx.animate_master_dimmer"
    bl_label = "Animate Master Dimmer (Fade)"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        props = context.scene.amvfx
        start = int(props.dimmer_fade_start_frame)
        frames = int(props.dimmer_fade_frames)
        end = start + frames
        _keyframe_master_dimmer(
            context,
            [(start, props.dimmer_fade_from),
             (end, props.dimmer_fade_to)],
            props.dimmer_fade_easing)
        # Leave the slider where the playhead is, not at the end value.
        props.master_dimmer = _dimmer_at_frame(
            context.scene.frame_current, start, frames,
            props.dimmer_fade_from, props.dimmer_fade_to,
            props.dimmer_fade_easing)
        self.report({"INFO"},
                    f"Master dimmer fade keyframed: "
                    f"{props.dimmer_fade_from:.2f} -> "
                    f"{props.dimmer_fade_to:.2f}, frames {start}-{end} "
                    f"({props.dimmer_fade_easing})")
        return {"FINISHED"}


class AMVFX_OT_animate_dimmer_envelope(Operator):
    bl_idname = "amvfx.animate_master_dimmer_envelope"
    bl_label = "Animate Master Dimmer (Fade In / Hold / Fade Out)"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        props = context.scene.amvfx
        start = int(props.dimmer_envelope_start_frame)
        fade_in = int(props.dimmer_envelope_fade_in_frames)
        hold = int(props.dimmer_envelope_hold_frames)
        fade_out = int(props.dimmer_envelope_fade_out_frames)
        keys = _dimmer_envelope_keys(
            start, fade_in, hold, fade_out,
            props.dimmer_envelope_floor, props.dimmer_envelope_peak)
        _keyframe_master_dimmer(context, keys,
                                props.dimmer_fade_easing)
        props.master_dimmer = _dimmer_envelope_at_frame(
            context.scene.frame_current, start, fade_in, hold,
            fade_out, props.dimmer_envelope_floor,
            props.dimmer_envelope_peak, props.dimmer_fade_easing)
        self.report({"INFO"},
                    f"Master dimmer envelope keyframed: "
                    f"{props.dimmer_envelope_floor:.2f} -> "
                    f"{props.dimmer_envelope_peak:.2f} -> "
                    f"{props.dimmer_envelope_floor:.2f}, frames "
                    f"{keys[0][0]}-{keys[-1][0]} "
                    f"({props.dimmer_fade_easing})")
        return {"FINISHED"}

class AMVFX_OT_key_light(Operator):
    bl_idname = "amvfx.add_key_light"
    bl_label = "Add Key Light + Direction Arrow"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        return _run_build_operator(self, build_key_light, context)


class AMVFX_OT_motion_path(Operator):
    bl_idname = "amvfx.add_motion_path"
    bl_label = "Add Motion Path"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        return _run_build_operator(self, build_motion_path, context)


class AMVFX_OT_animate_camera(Operator):
    bl_idname = "amvfx.animate_camera_on_path"
    bl_label = "Animate Camera on Path"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        return _run_build_operator(self, build_animate_camera, context)


class AMVFX_OT_subject_path(Operator):
    bl_idname = "amvfx.add_subject_path"
    bl_label = "Add Subject Path"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        return _run_build_operator(self, build_subject_path, context)


class AMVFX_OT_animate_subject(Operator):
    bl_idname = "amvfx.animate_subject_on_path"
    bl_label = "Animate Subject on Path"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        return _run_build_operator(self, build_animate_subject, context)


class AMVFX_OT_animate_light(Operator):
    bl_idname = "amvfx.animate_key_light_on_arc"
    bl_label = "Animate Key Light on Arc"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        return _run_build_operator(self, build_animate_light, context)


class AMVFX_OT_fill_light(Operator):
    bl_idname = "amvfx.add_fill_light"
    bl_label = "Add Fill Light + Direction Arrow"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        return _run_build_operator(self, build_fill_light, context)


class AMVFX_OT_animate_fill_light(Operator):
    bl_idname = "amvfx.animate_fill_light_on_arc"
    bl_label = "Animate Fill Light on Arc"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        return _run_build_operator(self, build_animate_fill_light, context)


class AMVFX_OT_rim_light(Operator):
    bl_idname = "amvfx.add_rim_light"
    bl_label = "Add Rim Light + Direction Arrow"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        return _run_build_operator(self, build_rim_light, context)


class AMVFX_OT_animate_rim_light(Operator):
    bl_idname = "amvfx.animate_rim_light_on_arc"
    bl_label = "Animate Rim Light on Arc"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        return _run_build_operator(self, build_animate_rim_light, context)


class AMVFX_OT_background_light(Operator):
    bl_idname = "amvfx.add_background_light"
    bl_label = "Add Background Light + Direction Arrow"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        return _run_build_operator(self, build_background_light, context)


class AMVFX_OT_animate_background_light(Operator):
    bl_idname = "amvfx.animate_background_light_on_arc"
    bl_label = "Animate Background Light on Arc"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        return _run_build_operator(self, build_animate_background_light, context)


class AMVFX_OT_second_background_light(Operator):
    bl_idname = "amvfx.add_second_background_light"
    bl_label = "Add Second Background Wash + Direction Arrow"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        return _run_build_operator(self, build_second_background_light, context)


class AMVFX_OT_animate_second_background_light(Operator):
    bl_idname = "amvfx.animate_second_background_light_on_arc"
    bl_label = "Animate Second Background Wash on Arc"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        return _run_build_operator(self, build_animate_second_background_light, context)


class AMVFX_OT_practical_lamp(Operator):
    bl_idname = "amvfx.add_practical_lamp"
    bl_label = "Add Practical Lamp (Visible Source)"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        return _run_build_operator(self, build_practical_lamp, context)


class AMVFX_OT_animate_practical_lamp(Operator):
    bl_idname = "amvfx.animate_practical_lamp_on_arc"
    bl_label = "Animate Practical Lamp on Arc"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        return _run_build_operator(self, build_animate_practical_lamp, context)


class AMVFX_OT_practical2_lamp(Operator):
    bl_idname = "amvfx.add_practical2_lamp"
    bl_label = "Add Second Practical Lamp (Back Wash Source)"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        return _run_build_operator(self, build_practical2_lamp, context)


class AMVFX_OT_animate_practical2_lamp(Operator):
    bl_idname = "amvfx.animate_practical2_lamp_on_arc"
    bl_label = "Animate Second Practical Lamp on Arc"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        return _run_build_operator(self, build_animate_practical2_lamp, context)


def _socket_by_name(collection, names):
    """First socket matching ``names``, else the first socket."""
    get = getattr(collection, "get", None)
    if callable(get):
        for name in names:
            sock = get(name)
            if sock is not None:
                return sock
    try:
        for sock in collection:
            if getattr(sock, "name", None) in names:
                return sock
    except Exception:
        pass
    try:
        return collection[0]
    except Exception:
        return None


def _link_image_output(tree, from_node, to_node):
    """Wire an image node's Image output into another node."""
    out_sock = _socket_by_name(from_node.outputs, ("Image",))
    in_sock = _socket_by_name(to_node.inputs, ("Image",))
    if out_sock is None or in_sock is None:
        return False
    try:
        tree.links.new(out_sock, in_sock)
    except Exception:
        return False
    return True


def _build_exr_compositor(tree, image_path, frame_count):
    """(Re)build the AMVFX EXR nodes in a compositor tree.

    Repeat clicks replace the AMVFX_EXR_* nodes instead of stacking
    orphan duplicates, and the multi-layer image node is wired to
    a Viewer (so its layer sockets preview immediately) and, when
    the tree has no Composite output of the user's own, to a
    Composite node. A user's existing Composite is never rewired
    or displaced. Returns (image_node, [wired target labels]).
    """
    for node in list(tree.nodes):
        if getattr(node, "name", "").startswith("AMVFX_EXR_"):
            try:
                tree.nodes.remove(node)
            except Exception:
                pass
    node = tree.nodes.new("CompositorNodeImage")
    node.name = EXR_NODE_NAME
    node.label = "AMVFX Passes (multi-layer EXR)"
    try:
        node.location = (-400, 0)
    except Exception:
        pass
    node.image = bpy.data.images.load(image_path)
    if frame_count > 1:
        node.image.source = "SEQUENCE"
    for attr, value in (("frame_duration", max(1, frame_count)),
                        ("frame_start", 1),
                        ("frame_offset",
                         _sequence_frame_offset(node.image))):
        try:
            setattr(node, attr, value)
        except Exception:
            pass
    wired = []
    try:
        viewer = tree.nodes.new("CompositorNodeViewer")
    except Exception:
        viewer = None
    if viewer is not None:
        viewer.name = EXR_VIEWER_NAME
        viewer.label = "AMVFX EXR Viewer"
        try:
            viewer.location = (0, 200)
        except Exception:
            pass
        if _link_image_output(tree, node, viewer):
            wired.append("Viewer")
    has_own_composite = any(
        getattr(n, "type", None) == "COMPOSITE"
        and getattr(n, "name", "") != EXR_OUTPUT_NAME
        for n in tree.nodes)
    if not has_own_composite:
        try:
            composite = tree.nodes.new("CompositorNodeComposite")
        except Exception:
            composite = None  # Blender 5.x group-output compositor
        if composite is not None:
            composite.name = EXR_OUTPUT_NAME
            composite.label = "AMVFX EXR Output"
            try:
                composite.location = (0, -100)
            except Exception:
                pass
            if _link_image_output(tree, node, composite):
                wired.append("Composite")
    return node, wired


def build_compositor(context):
    """Add the job's multi-layer EXR sequence to the compositor.

    Returns (image_node, message) or (None, message) — the same
    builder contract as build_plate/build_camera, so Build
    Everything and the operator wrapper can drive it.
    """
    job, job_error = _job_dir_or_error(context)
    if job_error:
        return None, job_error
    files = _exr_files(job)
    if not files:
        return None, "No EXR sequence in <job>/exr."
    scene = context.scene
    # Blender 5.0 removed scene.use_nodes/scene.node_tree; the
    # compositor is a node-group datablock now.
    tree = getattr(scene, "compositing_node_group", None)
    if tree is None and hasattr(scene, "compositing_node_group"):
        tree = bpy.data.node_groups.new(
            "AMVFX Compositor", "CompositorNodeTree")
        scene.compositing_node_group = tree
    if tree is None:
        scene.use_nodes = True
        tree = scene.node_tree
    node, wired = _build_exr_compositor(tree, files[0], len(files))
    fps = _apply_scene_timing(scene, _job_manifest(job), len(files))
    fps_note = f" at {fps:g} fps" if fps is not None else ""
    wired_note = ("wired to " + " + ".join(wired)
                  if wired else
                  "wire its layer sockets to a Viewer/output")
    msg = (f"EXR sequence added ({len(files)} frames"
           f"{fps_note}, {wired_note}; repeat clicks "
           "replace the AMVFX EXR nodes).")
    reveal = _reveal(context, "compositor", scene=scene,
                     tree=tree)
    if reveal:
        msg += f" Reveal: {reveal}."
    return node, msg


def build_everything(context):
    """One-step import (research #20): validate, then build all.

    Runs _build_everything_plan's steps in order — plate (passes),
    camera, ground, the five-light rig, both practical lamps and
    the EXR compositor, as applicable to the job. The plan is
    computed from _job_status before any builder runs, and
    build_group loads passes before replacing the old group, so a
    job that cannot build leaves the previous setup untouched.
    Stops at the first failed step (later steps would build
    against a stale plate): nothing built -> (None, message);
    partial -> (last_object, message, "WARNING") naming what was
    built and where it stopped; complete -> (last_object, message).
    """
    props = context.scene.amvfx
    job, job_error = _job_dir_or_error(context)
    if job_error:
        return None, job_error
    status = _job_status(job)
    plan = _build_everything_plan(status)
    if not plan:
        return None, ("Build Everything: nothing to build in that "
                      "folder — no loadable passes and no EXR "
                      "sequence. The previous setup was left "
                      "untouched."
                      + _missing_declared_suffix(job))
    builders = {
        "plate": ("plate", build_plate),
        "camera": ("camera", build_camera),
        "ground": ("ground plane", build_ground_plane),
        "key_light": ("key light", build_key_light),
        "fill_light": ("fill light", build_fill_light),
        "rim_light": ("rim light", build_rim_light),
        "background_light": ("background light",
                             build_background_light),
        "second_background_light": ("second background wash",
                                    build_second_background_light),
        "practical_lamp": ("practical lamp", build_practical_lamp),
        "practical2_lamp": ("second practical lamp",
                            build_practical2_lamp),
        "compositor": ("EXR compositor", build_compositor),
    }
    done, last = [], None
    for step in plan:
        label, builder = builders[step]
        try:
            result, msg = builder(context)
        except Exception as exc:
            result, msg = None, f"{type(exc).__name__}: {exc}"
        if result is None:
            if not done:
                return None, (f"Build Everything stopped at the "
                              f"{label}: {msg} No later steps ran.")
            reveal = _reveal(
                context,
                "compositor" if done == ["EXR compositor"]
                else "viewport",
                scene=getattr(context, "scene", None))
            return (last,
                    f"Build Everything built {', '.join(done)}; "
                    f"stopped at the {label}: {msg} "
                    "Later steps did not run."
                    + (f" Reveal: {reveal}." if reveal else ""),
                    "WARNING")
        done.append(label)
        last = result
    msg = (f"Build Everything: {', '.join(done)}."
           + _missing_declared_suffix(job))
    reveal = _reveal(
        context,
        "compositor" if done == ["EXR compositor"] else "viewport",
        scene=getattr(context, "scene", None))
    if reveal:
        msg += f" Reveal: {reveal}."
    return last, msg


class AMVFX_OT_compositor(Operator):
    bl_idname = "amvfx.add_exr_compositor"
    bl_label = "Add Multi-Layer EXR to Compositor"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return _amvfx_poll(context)

    directory: StringProperty(
        subtype="DIR_PATH", options={"HIDDEN"})

    def invoke(self, context, event):
        picked = _invoke_folder_picker(
            self, context,
            getattr(context.scene.amvfx, "job_dir", ""))
        return picked if picked else self.execute(context)

    def execute(self, context):
        _apply_picked(self, context, "directory", "job_dir")
        return _run_build_operator(self, build_compositor, context)


def _draw_wrapped(layout, text, width=54):
    """Word-wrapped labels (Blender labels do not wrap; a long
    last-result/diagnostic must stay readable in the sidebar)."""
    words, line = str(text).split(), ""
    for word in words:
        if line and len(line) + 1 + len(word) > width:
            layout.label(text=line)
            line = word
        else:
            line = f"{line} {word}".strip()
    if line:
        layout.label(text=line)


class AMVFX_PT_panel(Panel):
    """Parent panel. bl_idname is NEW in v0.311.0
    (AMVFX_PT_workspace, was AMVFX_PT_panel): Blender persists
    collapsed state by bl_idname, so the old monolith could stay
    collapsed/invisible forever; a new id resets that state.
    Sections are subpanels below (Generate/Export open, the
    rest DEFAULT_CLOSED) instead of one endless scroll."""
    bl_label = "AMVFX Blender Export"
    bl_idname = "AMVFX_PT_workspace"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "AMVFX"
    bl_options = set()

    def draw_header(self, context):
        try:
            self.layout.label(text=f"v{AMVFX_VERSION}")
            props = context.scene.amvfx
            job = getattr(props, "job_dir", "") or ""
            self.layout.label(
                text=os.path.basename(job.rstrip("/\\"))
                if job else "no job picked")
        except Exception:
            pass

    def draw(self, context):
        layout = self.layout
        try:
            layout.label(text=_version_line(), icon="INFO")
            warning = _duplicate_warning(context)
            if warning:
                _draw_wrapped(layout, warning)
        except Exception as exc:
            layout.label(
                text=f"AMVFX header failed to draw: "
                     f"{type(exc).__name__}: {exc}",
                icon="ERROR")


def _draw_generate(layout, context):
    props = context.scene.amvfx
    layout.label(text="Generate", icon="RENDERLAYERS")
    last_result = getattr(props, "last_result", "")
    if last_result:
        result_box = layout.box()
        result_box.label(text="Last result", icon="INFO")
        _draw_wrapped(result_box, last_result)
    layout.prop(props, "job_dir")
    layout.prop(props, "prefer_mp4")
    status_box = layout.box()
    status_box.label(text="Job Status", icon="INFO")
    try:
        header = _status_header_lines(
            _job_status(bpy.path.abspath(props.job_dir)))
    except Exception:
        header = ["Job status unavailable"]
    for line in header:
        status_box.label(text=line)
    layout.operator("amvfx.build_everything", icon="PLAY")


class AMVFX_PT_generate(Panel):
    bl_label = "Generate"
    bl_idname = "AMVFX_PT_generate"
    bl_parent_id = "AMVFX_PT_workspace"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "AMVFX"
    bl_order = 0
    bl_options = set()

    def draw(self, context):
        layout = self.layout
        try:
            _draw_generate(layout, context)
        except Exception as exc:
            layout.label(
                text="Generate section failed to draw: "
                     f"{type(exc).__name__}: {exc}",
                icon="ERROR")


def _draw_relight(layout, context):
    props = context.scene.amvfx
    plan_box = layout.box()
    plan_box.label(text="Relight — Scene Planning Lights", icon="LIGHT")
    plan_box.prop(props, "preset")
    plan_box.operator("amvfx.apply_lighting_preset", icon="LIGHT")
    plan_box.prop(props, "master_dimmer", slider=True)
    plan_box.operator("amvfx.animate_master_dimmer", icon="PLAY")
    plan_box.prop(props, "dimmer_fade_from")
    plan_box.prop(props, "dimmer_fade_to")
    plan_box.prop(props, "dimmer_fade_frames")
    plan_box.prop(props, "dimmer_fade_start_frame")
    plan_box.prop(props, "dimmer_fade_easing")
    plan_box.operator("amvfx.animate_master_dimmer_envelope",
                      icon="PLAY")
    plan_box.prop(props, "dimmer_envelope_floor")
    plan_box.prop(props, "dimmer_envelope_peak")
    plan_box.prop(props, "dimmer_envelope_fade_in_frames")
    plan_box.prop(props, "dimmer_envelope_hold_frames")
    plan_box.prop(props, "dimmer_envelope_fade_out_frames")
    plan_box.prop(props, "dimmer_envelope_start_frame")
    plan_box.operator("amvfx.add_camera", icon="CAMERA_DATA")
    plan_box.operator("amvfx.add_ground_plane", icon="MESH_PLANE")
    plan_box.prop(props, "ground_depth")
    plan_box.operator("amvfx.add_depth_layers", icon="RENDERLAYERS")
    plan_box.operator("amvfx.build_depth_mesh_scene",
                      icon="MESH_GRID")
    plan_box.label(text="WIP - experimental, may not work yet")
    plan_box.prop(props, "depth_layers")
    plan_box.prop(props, "depth_spread")
    plan_box.operator("amvfx.add_key_light", icon="LIGHT_SUN")
    plan_box.prop(props, "light_azimuth")
    plan_box.prop(props, "light_elevation")
    plan_box.prop(props, "light_strength")
    plan_box.prop(props, "light_gel")
    plan_box.operator("amvfx.animate_key_light_on_arc", icon="PLAY")
    plan_box.prop(props, "light_arc")
    plan_box.prop(props, "light_frames")
    plan_box.prop(props, "light_start_frame")
    plan_box.label(text="Fill Light", icon="LIGHT_SUN")
    plan_box.operator("amvfx.add_fill_light", icon="LIGHT_SUN")
    plan_box.prop(props, "fill_azimuth")
    plan_box.prop(props, "fill_elevation")
    plan_box.prop(props, "fill_strength")
    plan_box.prop(props, "fill_gel")
    plan_box.operator("amvfx.animate_fill_light_on_arc", icon="PLAY")
    plan_box.prop(props, "fill_arc")
    plan_box.prop(props, "fill_frames")
    plan_box.prop(props, "fill_start_frame")
    plan_box.label(text="Rim Light", icon="LIGHT_SUN")
    plan_box.operator("amvfx.add_rim_light", icon="LIGHT_SUN")
    plan_box.prop(props, "rim_azimuth")
    plan_box.prop(props, "rim_elevation")
    plan_box.prop(props, "rim_strength")
    plan_box.prop(props, "rim_gel")
    plan_box.operator("amvfx.animate_rim_light_on_arc", icon="PLAY")
    plan_box.prop(props, "rim_arc")
    plan_box.prop(props, "rim_frames")
    plan_box.prop(props, "rim_start_frame")
    plan_box.label(text="Background Light", icon="LIGHT_SUN")
    plan_box.operator("amvfx.add_background_light", icon="LIGHT_SUN")
    plan_box.prop(props, "bg_azimuth")
    plan_box.prop(props, "bg_elevation")
    plan_box.prop(props, "bg_strength")
    plan_box.prop(props, "bg_gel")
    plan_box.operator("amvfx.animate_background_light_on_arc",
                      icon="PLAY")
    plan_box.prop(props, "bg_arc")
    plan_box.prop(props, "bg_frames")
    plan_box.prop(props, "bg_start_frame")
    plan_box.label(text="Second Background Wash", icon="LIGHT_SUN")
    plan_box.operator("amvfx.add_second_background_light",
                      icon="LIGHT_SUN")
    plan_box.prop(props, "bg2_azimuth")
    plan_box.prop(props, "bg2_elevation")
    plan_box.prop(props, "bg2_strength")
    plan_box.prop(props, "bg2_gel")
    plan_box.operator("amvfx.animate_second_background_light_on_arc",
                      icon="PLAY")
    plan_box.prop(props, "bg2_arc")
    plan_box.prop(props, "bg2_frames")
    plan_box.prop(props, "bg2_start_frame")
    plan_box.label(text="Practical Lamp", icon="LIGHT_AREA")
    plan_box.operator("amvfx.add_practical_lamp", icon="LIGHT_AREA")
    plan_box.prop(props, "practical_azimuth")
    plan_box.prop(props, "practical_distance")
    plan_box.prop(props, "practical_height")
    plan_box.prop(props, "practical_strength")
    plan_box.prop(props, "lamp_gel")
    plan_box.operator("amvfx.animate_practical_lamp_on_arc",
                      icon="PLAY")
    plan_box.prop(props, "practical_arc")
    plan_box.prop(props, "practical_frames")
    plan_box.prop(props, "practical_start_frame")
    plan_box.label(text="Second Practical Lamp", icon="LIGHT_AREA")
    plan_box.operator("amvfx.add_practical2_lamp", icon="LIGHT_AREA")
    plan_box.prop(props, "practical2_azimuth")
    plan_box.prop(props, "practical2_distance")
    plan_box.prop(props, "practical2_height")
    plan_box.prop(props, "practical2_strength")
    plan_box.prop(props, "lamp2_gel")
    plan_box.operator("amvfx.animate_practical2_lamp_on_arc",
                      icon="PLAY")
    plan_box.prop(props, "practical2_arc")
    plan_box.prop(props, "practical2_frames")
    plan_box.prop(props, "practical2_start_frame")
    plan_box.operator("amvfx.add_motion_path", icon="CURVE_PATH")
    plan_box.prop(props, "path_type")
    plan_box.prop(props, "path_steps")
    plan_box.prop(props, "path_length")
    plan_box.prop(props, "path_arc")
    plan_box.operator("amvfx.animate_camera_on_path", icon="PLAY")
    plan_box.prop(props, "path_frames")
    plan_box.prop(props, "path_start_frame")
    plan_box.label(text="Subject Path", icon="ARMATURE_DATA")
    plan_box.operator("amvfx.add_subject_path", icon="CURVE_PATH")
    plan_box.prop(props, "subject_path_type")
    plan_box.prop(props, "subject_path_steps")
    plan_box.prop(props, "subject_path_span")
    plan_box.prop(props, "subject_path_depth")
    plan_box.operator("amvfx.animate_subject_on_path", icon="PLAY")
    plan_box.prop(props, "subject_frames")
    plan_box.prop(props, "subject_start_frame")


class AMVFX_PT_relight(Panel):
    bl_label = "Relight"
    bl_idname = "AMVFX_PT_relight"
    bl_parent_id = "AMVFX_PT_workspace"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "AMVFX"
    bl_order = 1
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        layout = self.layout
        try:
            _draw_relight(layout, context)
        except Exception as exc:
            layout.label(
                text="Relight section failed to draw: "
                     f"{type(exc).__name__}: {exc}",
                icon="ERROR")


def _draw_stage(layout, context):
    props = context.scene.amvfx
    # Desktop mode order at host scale: Generate / Relight /
    # Stage / Color / Timeline / Export (Library entries live
    # in the Timeline box; no Customize box in Blender).
    stage_box = layout.box()
    stage_box.label(text="Stage", icon="MATERIAL")
    stage_box.operator("amvfx.build_plate", icon="MATERIAL")


class AMVFX_PT_stage(Panel):
    bl_label = "Stage"
    bl_idname = "AMVFX_PT_stage"
    bl_parent_id = "AMVFX_PT_workspace"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "AMVFX"
    bl_order = 2
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        layout = self.layout
        try:
            _draw_stage(layout, context)
        except Exception as exc:
            layout.label(
                text="Stage section failed to draw: "
                     f"{type(exc).__name__}: {exc}",
                icon="ERROR")


def _draw_color(layout, context):
    props = context.scene.amvfx
    box = layout.box()
    box.label(text="Color — Z-Depth Displacement", icon="MOD_DISPLACE")
    box.prop(props, "z_depth_enabled")
    col = box.column()
    col.enabled = props.z_depth_enabled
    col.prop(props, "z_depth_strength")
    col.prop(props, "z_depth_midlevel")
    col.prop(props, "subdiv_levels")
    layout.prop(props, "normal_strength")
    layout.operator("amvfx.add_exr_compositor", icon="NODE_COMPOSITING")


class AMVFX_PT_color(Panel):
    bl_label = "Color"
    bl_idname = "AMVFX_PT_color"
    bl_parent_id = "AMVFX_PT_workspace"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "AMVFX"
    bl_order = 3
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        layout = self.layout
        try:
            _draw_color(layout, context)
        except Exception as exc:
            layout.label(
                text="Color section failed to draw: "
                     f"{type(exc).__name__}: {exc}",
                icon="ERROR")


def _draw_timeline(layout, context):
    props = context.scene.amvfx
    tl_box = layout.box()
    tl_box.label(text="Timeline — Stacks (WIP)", icon="SEQUENCE")
    tl_box.label(text="WIP: not yet verified in real Blender.")
    tl_box.prop(props, "timeline_json_path")
    tl_box.prop(props, "library_entry")
    tl_box.operator("amvfx.build_vse_stack", icon="SEQUENCE")
    tl_box.operator("amvfx.build_compositor_stack",
                    icon="NODE_COMPOSITING")
    tl_box.label(text="Sequencer overrides compositor "
                      "rendering in its scene.")
    tl_box.operator("amvfx.list_timeline_library",
                    icon="FILE_FOLDER")
    try:
        entries = timeline_library_entries()[:12]
    except Exception:
        entries = []
    for entry in entries:
        if entry["error"]:
            tl_box.label(text=f"{entry['id']}: corrupt "
                              "(see List report)")
            continue
        row = tl_box.row(align=True)
        row.label(text=f"{entry['name']} "
                       f"({entry['layer_count']} layers)")
        op = row.operator("amvfx.build_vse_stack",
                          text="VSE")
        op.entry_path = entry["path"]
        op = row.operator("amvfx.build_compositor_stack",
                          text="Comp")
        op.entry_path = entry["path"]


class AMVFX_PT_timeline(Panel):
    bl_label = "Timeline"
    bl_idname = "AMVFX_PT_timeline"
    bl_parent_id = "AMVFX_PT_workspace"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "AMVFX"
    bl_order = 4
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        layout = self.layout
        try:
            _draw_timeline(layout, context)
        except Exception as exc:
            layout.label(
                text="Timeline section failed to draw: "
                     f"{type(exc).__name__}: {exc}",
                icon="ERROR")


def _draw_export(layout, context):
    props = context.scene.amvfx
    export_box = layout.box()
    export_box.label(text="Export — Pieces Import (WIP)",
                     icon="EXPORT")
    export_box.label(
        text="WIP - experimental, may not work yet")
    export_box.prop(props, "export_pieces_dir")
    pieces_dir = getattr(props, "export_pieces_dir", "")
    if pieces_dir:
        try:
            summary = export_pieces_summary(
                bpy.path.abspath(pieces_dir))
            summary_lines = summary["lines"]
        except Exception as exc:
            summary_lines = [str(exc)]
        for line in summary_lines:
            export_box.label(text=line)
    else:
        export_box.label(
            text="Pick the folder Export layers wrote "
                 "(manifest.json).")
    export_box.operator("amvfx.import_export_pieces_vse",
                        icon="SEQUENCE")
    export_box.operator(
        "amvfx.import_export_pieces_compositor",
        icon="NODE_COMPOSITING")
    export_box.label(
        text="Chain pieces enabled bottom-to-top; "
             "composite/passes are muted guides below.")
    export_box.label(
        text="New scene each import; existing scenes kept.")
    layout.label(text="Tip: the same Z-Depth controls also live on")
    layout.label(text="the AMVFX_PBR group node in the Shader Editor.")


class AMVFX_PT_export(Panel):
    bl_label = "Export"
    bl_idname = "AMVFX_PT_export"
    bl_parent_id = "AMVFX_PT_workspace"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "AMVFX"
    bl_order = 5
    bl_options = set()

    def draw(self, context):
        layout = self.layout
        try:
            _draw_export(layout, context)
        except Exception as exc:
            layout.label(
                text="Export section failed to draw: "
                     f"{type(exc).__name__}: {exc}",
                icon="ERROR")


# --------------------------------------------------------------------------
# Timeline parity (v0.255.0, WIP): amvfx-timeline -> VSE / Compositor
# --------------------------------------------------------------------------
# The plan functions below are pure (no bpy): they map an
# amvfx-timeline document (schema 1, layers bottom->top, 0-based
# frames, opacity 0..100, 15 blend modes) onto Blender's terms so
# the mapping can be unit-tested outside Blender. Blender scene
# frames are 1-based, so timeline frame f is scene frame f + 1
# everywhere below. The bpy builders then execute a plan; they have
# not yet run inside a real Blender (WIP labels in the panel).

TIMELINE_BLEND_MODES = ("normal", "multiply", "screen", "overlay",
                        "add", "subtract", "divide", "soft_light",
                        "hard_light", "color_dodge", "color_burn",
                        "linear_dodge", "darken", "lighten",
                        "difference")
# VSE Strip.blend_type. divide has no VSE equivalent (named
# fallback to ALPHA_OVER); linear_dodge IS add in VSE terms
# (named approximation). Every other mode maps 1:1.
VSE_BLEND_MAP = {
    "normal": "ALPHA_OVER", "multiply": "MULTIPLY",
    "screen": "SCREEN", "overlay": "OVERLAY", "add": "ADD",
    "subtract": "SUBTRACT", "divide": "ALPHA_OVER",
    "soft_light": "SOFT_LIGHT", "hard_light": "HARD_LIGHT",
    "color_dodge": "DODGE", "color_burn": "BURN",
    "linear_dodge": "ADD", "darken": "DARKEN",
    "lighten": "LIGHTEN", "difference": "DIFFERENCE",
}
VSE_BLEND_FALLBACKS = {
    "divide": "no Divide blend in the VSE; ALPHA_OVER used",
    "linear_dodge": "Linear Dodge approximated as ADD in the VSE",
}
# Compositor Mix node blend_type; normal uses an AlphaOver node
# (None here). hard_light has no compositor Mix equivalent (named
# fallback to LINEAR_LIGHT); linear_dodge is ADD (named).
COMPOSITOR_BLEND_MAP = {
    "normal": None, "multiply": "MULTIPLY", "screen": "SCREEN",
    "overlay": "OVERLAY", "add": "ADD", "subtract": "SUBTRACT",
    "divide": "DIVIDE", "soft_light": "SOFT_LIGHT",
    "hard_light": "LINEAR_LIGHT", "color_dodge": "DODGE",
    "color_burn": "BURN", "linear_dodge": "ADD",
    "darken": "DARKEN", "lighten": "LIGHTEN",
    "difference": "DIFFERENCE",
}
COMPOSITOR_BLEND_FALLBACKS = {
    "hard_light": "no Hard Light in the compositor Mix node; "
                  "LINEAR_LIGHT used",
    "linear_dodge": "Linear Dodge approximated as ADD in the "
                    "compositor",
}
_TIMELINE_MOVIE_EXTS = (".mp4", ".mov", ".mkv", ".webm", ".avi",
                        ".m4v")
_TIMELINE_IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".tif", ".tiff",
                        ".exr", ".bmp", ".webp")


def _tl_int(value, default=0):
    if isinstance(value, bool):
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _tl_slug(text, fallback="timeline"):
    slug = "".join(c if c.isalnum() or c in "_-" else "_"
                   for c in str(text or "").strip()).strip("_-")
    return slug or fallback


def _tl_hex_rgb(value):
    s = str(value or "").strip().lstrip("#")
    if len(s) == 3:
        s = "".join(c * 2 for c in s)
    if len(s) != 6:
        return (1.0, 1.0, 1.0)
    try:
        return tuple(int(s[i:i + 2], 16) / 255.0
                     for i in (0, 2, 4))
    except ValueError:
        return (1.0, 1.0, 1.0)


def timeline_library_dir(env=None):
    """~/.amvfx/timelines (AMVFX_USER_DIR respected)."""
    env = os.environ if env is None else env
    base = env.get("AMVFX_USER_DIR") or os.path.join(
        os.path.expanduser("~"), ".amvfx")
    return os.path.join(base, "timelines")


def load_timeline_document(path):
    """amvfx-timeline dict from a file (library entries unwrapped).

    Raises ValueError naming the file on anything unreadable or
    not a timeline -- a corrupt library entry must never build a
    silent empty stack."""
    try:
        with open(path, "rb") as f:
            data = json.loads(f.read())
    except Exception as exc:
        raise ValueError(f"{path} is unreadable/corrupt: {exc}") \
            from None
    if isinstance(data, dict) and isinstance(
            data.get("timeline"), dict) and \
            data.get("kind") != "amvfx-timeline":
        data = data["timeline"]
    if not isinstance(data, dict) or \
            data.get("kind") != "amvfx-timeline":
        raise ValueError(
            f"{path} is not an amvfx-timeline document "
            f"(kind={data.get('kind')!r})" if isinstance(data, dict)
            else f"{path} is not an amvfx-timeline document")
    return data


def timeline_library_entries(folder=None):
    """[{id, name, path, job_dir, frames, fps, layer_count}] for
    ~/.amvfx/timelines; corrupt entries carry an 'error' instead
    of vanishing. Pure filesystem read, newest name order kept
    stable (sorted by file name)."""
    folder = folder or timeline_library_dir()
    entries = []
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return entries
    for name in names:
        if not name.lower().endswith(".json"):
            continue
        path = os.path.join(folder, name)
        if not os.path.isfile(path):
            continue
        entry = {"id": os.path.splitext(name)[0], "name": name,
                 "path": path, "job_dir": None, "frames": None,
                 "fps": None, "layer_count": 0, "error": None}
        try:
            tl = load_timeline_document(path)
        except ValueError as exc:
            entry["error"] = str(exc)
            entries.append(entry)
            continue
        entry.update({
            "name": str(tl.get("name") or entry["id"]),
            "job_dir": tl.get("job_dir"),
            "frames": tl.get("frames"), "fps": tl.get("fps"),
            "layer_count": len(tl.get("layers") or [])})
        entries.append(entry)
    return entries


def find_timeline_path(job_dir="", explicit=""):
    """Timeline JSON to build from, or '' when none is found.

    explicit may be a timeline/library-entry file, a folder
    holding amvfx_timeline.json, or a bare library entry id
    (looked up in ~/.amvfx/timelines). Without explicit, the job
    folder's amvfx_timeline.json is the route."""
    explicit = str(explicit or "").strip()
    if explicit:
        if os.path.isdir(explicit):
            cand = os.path.join(explicit, "amvfx_timeline.json")
            return cand if os.path.isfile(cand) else ""
        if os.path.isfile(explicit):
            return explicit
        if "/" not in explicit and "\\" not in explicit:
            cand = os.path.join(timeline_library_dir(),
                                explicit if explicit.lower()
                                .endswith(".json")
                                else explicit + ".json")
            return cand if os.path.isfile(cand) else ""
        return ""
    if job_dir:
        cand = os.path.join(str(job_dir), "amvfx_timeline.json")
        return cand if os.path.isfile(cand) else ""
    return ""


def _timeline_media(job_dir, layer):
    """Resolve one layer's media against the job folder (pure).

    Returns {media, path, media_kind, files, exists, color,
    notes}. media_kind: movie|sequence|image|color|adjustment.
    Media escaping the job folder is refused by name (exists
    False) -- a timeline must not pull arbitrary files in."""
    notes = []
    kind = str(layer.get("kind") or "")
    overlay = layer.get("overlay") \
        if isinstance(layer.get("overlay"), dict) else {}
    media = layer.get("media")
    if kind == "overlay":
        source = str(overlay.get("source") or "solid")
        if source in ("solid", "gradient"):
            if source == "gradient":
                notes.append(
                    "gradient overlay approximated as a solid "
                    "colour (gradient stops not translated)")
            return {"media": media, "path": None,
                    "media_kind": "color", "files": [],
                    "exists": True,
                    "color": _tl_hex_rgb(overlay.get("color")),
                    "notes": notes}
        media = media or overlay.get("path")
    if not media:
        if kind in ("effect", "adjustment", "light", "relight"):
            if kind == "relight":
                notes.append(
                    "relight layer has no rendered media; built "
                    "as a record-only adjustment (render the "
                    "timeline in AMVFX for the relit frames)")
            elif kind == "light":
                notes.append(
                    "light layer built as a muted adjustment "
                    "placeholder (rig lights are not translated)")
            return {"media": None, "path": None,
                    "media_kind": "adjustment", "files": [],
                    "exists": True, "color": None, "notes": notes}
        notes.append(f"{kind or 'layer'} layer has no media; "
                     "built as an adjustment placeholder")
        return {"media": None, "path": None,
                "media_kind": "adjustment", "files": [],
                "exists": True, "color": None, "notes": notes}
    media = str(media)
    root = os.path.realpath(str(job_dir)) if job_dir else ""
    path = media if os.path.isabs(media) else os.path.join(
        str(job_dir or ""), media)
    if root:
        real = os.path.realpath(path)
        if real != root and not real.startswith(root + os.sep):
            notes.append(
                f"media {media!r} escapes the job folder; "
                "skipped")
            return {"media": media, "path": path,
                    "media_kind": "missing", "files": [],
                    "exists": False, "color": None,
                    "notes": notes}
    if os.path.isdir(path):
        try:
            files = [os.path.join(path, f) for f in sorted(
                os.listdir(path), key=_natural_key)
                if f.lower().endswith(_TIMELINE_IMAGE_EXTS)]
        except OSError:
            files = []
        if not files:
            notes.append(
                f"media folder {media!r} holds no image frames; "
                "skipped")
            return {"media": media, "path": path,
                    "media_kind": "missing", "files": [],
                    "exists": False, "color": None,
                    "notes": notes}
        return {"media": media, "path": files[0],
                "media_kind": "sequence", "files": files,
                "exists": True, "color": None, "notes": notes}
    ext = os.path.splitext(path)[1].lower()
    if os.path.isfile(path):
        media_kind = "movie" if ext in _TIMELINE_MOVIE_EXTS \
            else "image"
        return {"media": media, "path": path,
                "media_kind": media_kind, "files": [path],
                "exists": True, "color": None, "notes": notes}
    notes.append(f"media {media!r} not found in the job folder; "
                 "skipped")
    return {"media": media, "path": path, "media_kind": "missing",
            "files": [], "exists": False, "color": None,
            "notes": notes}


def _timeline_plan_layers(tl, blend_map, fallbacks, blend_key):
    """Shared per-layer plan rows for VSE + compositor (pure)."""
    if not isinstance(tl, dict) or \
            tl.get("kind") != "amvfx-timeline":
        raise ValueError("not an amvfx-timeline document")
    job_dir = str(tl.get("job_dir") or "")
    rows, warnings = [], []
    for index, layer in enumerate(tl.get("layers") or []):
        if not isinstance(layer, dict):
            warnings.append(f"layer {index + 1} is not an object; "
                            "skipped")
            continue
        name = str(layer.get("name") or layer.get("id")
                   or f"layer-{index + 1}")
        blend = str(layer.get("blend") or "normal")
        notes = []
        if blend not in blend_map:
            notes.append(f"unknown blend mode {blend!r}; "
                         "normal used")
            blend = "normal"
        elif blend in fallbacks:
            notes.append(f"{blend}: {fallbacks[blend]}")
        try:
            opacity_pct = float(layer.get("opacity", 100))
        except (TypeError, ValueError):
            opacity_pct = 100.0
        opacity_pct = max(0.0, min(100.0, opacity_pct))
        if layer.get("keyframes"):
            notes.append(
                "opacity keyframes not translated (WIP); static "
                "opacity used")
        if layer.get("effects"):
            notes.append(
                "layer effects not translated (WIP): "
                + ", ".join(str(e.get("type"))
                            for e in layer["effects"]
                            if isinstance(e, dict)))
        start = max(0, _tl_int(layer.get("start_frame"), 0))
        duration = max(1, _tl_int(layer.get("duration_frames"), 1))
        guide = bool(layer.get("guide"))
        enabled = bool(layer.get("enabled", True))
        media = _timeline_media(job_dir, layer)
        notes.extend(media["notes"])
        row = {
            "index": index,
            "id": str(layer.get("id") or f"layer-{index + 1}"),
            "name": name,
            "kind": str(layer.get("kind") or ""),
            "channel": index + 1,  # bottom layer = channel 1
            "start_frame": start,
            "blender_start": start + 1,  # scene frames are 1-based
            "in_frame": max(0, _tl_int(layer.get("in_frame"), 0)),
            "duration_frames": duration,
            "blender_end": start + duration + 1,  # exclusive
            "blend": blend,
            blend_key: blend_map[blend],
            "opacity": opacity_pct / 100.0,
            "opacity_percent": opacity_pct,
            "guide": guide,
            "enabled": enabled,
            "mute": guide or not enabled,
            "media": media["media"],
            "path": media["path"],
            "media_kind": media["media_kind"],
            "files": media["files"],
            "exists": media["exists"],
            "color": media["color"],
            "notes": notes,
        }
        rows.append(row)
        warnings.extend(f"{name}: {n}" for n in notes)
    return rows, warnings


def _timeline_scene_fields(tl):
    frames = max(1, _tl_int(tl.get("frames"), 1))
    try:
        fps = float(tl.get("fps") or 0) or None
    except (TypeError, ValueError):
        fps = None
    return {
        "name": str(tl.get("name") or "timeline"),
        "job_dir": str(tl.get("job_dir") or ""),
        "fps": fps,
        "frames": frames,
        "width": _tl_int(tl.get("width"), 0),
        "height": _tl_int(tl.get("height"), 0),
        "frame_start": 1,
        "frame_end": frames,
        "scene_cuts": [c for c in (tl.get("scene_cuts") or [])
                       if isinstance(c, int)],
    }


def timeline_to_vse_plan(tl):
    """Pure plan: amvfx-timeline -> VSE strips (bottom->top).

    One channel per layer (channel 1 = bottom), blend_type +
    blend_alpha from blend/opacity, guides/disabled muted,
    adjustment strips for effect/adjustment/light/relight
    layers, colour strips for solid/gradient overlays."""
    rows, warnings = _timeline_plan_layers(
        tl, VSE_BLEND_MAP, VSE_BLEND_FALLBACKS, "vse_blend")
    plan = _timeline_scene_fields(tl)
    plan.update({
        "scene_name": f"AMVFX_{_tl_slug(plan['name'])}_VSE",
        "strips": rows,
        "warnings": warnings + [
            "the Video Sequencer overrides the Compositor for "
            "rendering in this scene (Blender renders the "
            "sequencer when strips exist); build the compositor "
            "stack in its own scene if you need node output"],
    })
    return plan


def timeline_to_compositor_plan(tl):
    """Pure plan: amvfx-timeline -> compositor node chain.

    Image/movie/colour/adjustment source per layer in track
    order (bottom first); each enabled non-guide layer above the
    first merges over the accumulated chain (AlphaOver for
    normal, Mix node otherwise, Fac = opacity). Guides and
    disabled layers are created muted/labelled and pass through
    (not wired into the chain)."""
    rows, warnings = _timeline_plan_layers(
        tl, COMPOSITOR_BLEND_MAP, COMPOSITOR_BLEND_FALLBACKS,
        "compositor_blend")
    for row in rows:
        row["node_name"] = f"AMVFX_TL_{row['index'] + 1:02d}_" \
                           f"{_tl_slug(row['name'])}"
        row["label"] = ("GUIDE (muted): " if row["guide"]
                        else "") + row["name"]
        row["passthrough"] = row["mute"] or not row["exists"]
        row["frame_start"] = row["blender_start"]
        row["frame_duration"] = row["duration_frames"]
        # ImageUser offset so blender_start shows in_frame:
        # scene frame f shows media index f-1+offset (sequence
        # files are frame_0000-based), hence offset below.
        row["frame_offset"] = row["in_frame"] - row["start_frame"]
    chain = [r for r in rows if not r["passthrough"]]
    merges = []
    for pos, row in enumerate(chain):
        if pos == 0:
            merges.append({"layer": row["id"], "merge": "base",
                           "blend": row["blend"],
                           "fac": row["opacity"]})
        else:
            merges.append({
                "layer": row["id"],
                "merge": "alpha_over"
                if row["compositor_blend"] is None else "mix",
                "blend_type": row["compositor_blend"],
                "blend": row["blend"], "fac": row["opacity"]})
    plan = _timeline_scene_fields(tl)
    plan.update({
        "scene_name": f"AMVFX_{_tl_slug(plan['name'])}_Comp",
        "nodes": rows,
        "chain": [r["id"] for r in chain],
        "merges": merges,
        "viewer": "AMVFX_TL_Viewer",
        "output": "AMVFX_TL_Output",
        "warnings": warnings,
    })
    return plan


def _unique_scene_name(base):
    if bpy.data.scenes.get(base) is None:
        return base
    n = 2
    while bpy.data.scenes.get(f"{base}_{n}") is not None:
        n += 1
    return f"{base}_{n}"


def _apply_timeline_scene(scene, plan):
    if plan.get("fps"):
        fps_int, fps_base = _scene_fps_pair(plan["fps"])
        try:
            scene.render.fps = fps_int
            scene.render.fps_base = fps_base
        except Exception:
            pass
    if plan.get("width") and plan.get("height"):
        try:
            scene.render.resolution_x = plan["width"]
            scene.render.resolution_y = plan["height"]
            scene.render.resolution_percentage = 100
        except Exception:
            pass
    for attr, value in (("frame_start", plan["frame_start"]),
                        ("frame_end", plan["frame_end"]),
                        ("frame_current", plan["frame_start"])):
        try:
            setattr(scene, attr, value)
        except Exception:
            pass


def _resolve_timeline_for_build(context, entry_path=""):
    """(timeline_dict, path) or raise ValueError with the reason."""
    props = context.scene.amvfx
    job = bpy.path.abspath(props.job_dir) if props.job_dir else ""
    explicit = entry_path or getattr(props, "timeline_json_path",
                                     "") or getattr(
        props, "library_entry", "")
    explicit = bpy.path.abspath(explicit) \
        if explicit and ("/" in explicit or "\\" in explicit) \
        else explicit
    path = find_timeline_path(job, explicit)
    if not path:
        raise ValueError(
            "No timeline JSON found: pick a job folder holding "
            "amvfx_timeline.json, set the Timeline JSON path, or "
            "pick a library entry below (~/.amvfx/timelines).")
    return load_timeline_document(path), path


def build_vse_stack(context, entry_path=""):
    """Build the timeline as a VSE stack in a NEW scene (WIP).

    Never clobbers: an existing AMVFX_<name>_VSE scene gets a
    _2/_3 sibling. Returns (scene, message) / (None, message)."""
    try:
        tl, _path = _resolve_timeline_for_build(context, entry_path)
    except ValueError as exc:
        return None, str(exc)
    return _build_vse_from_timeline(context, tl, "VSE stack (WIP)")


def _build_vse_from_timeline(context, tl, headline,
                             extra_warnings=()):
    """Shared VSE builder: Timeline Stacks and Export pieces
    import build identical strips from the same timeline
    document (new scene, never clobbers an existing one)."""
    extra_warnings = list(extra_warnings)
    try:
        plan = timeline_to_vse_plan(tl)
    except ValueError as exc:
        return None, str(exc)
    scene = bpy.data.scenes.new(_unique_scene_name(
        plan["scene_name"]))
    _apply_timeline_scene(scene, plan)
    if not scene.sequence_editor:
        scene.sequence_editor_create()
    sequences = scene.sequence_editor.sequences
    built, skipped = [], []
    for row in plan["strips"]:
        if not row["exists"]:
            skipped.append(row["name"])
            continue
        strip = None
        try:
            if row["media_kind"] == "movie":
                strip = sequences.new_movie(
                    row["name"], row["path"], row["channel"],
                    row["blender_start"])
            elif row["media_kind"] in ("sequence", "image"):
                strip = sequences.new_image(
                    row["name"], row["path"], row["channel"],
                    row["blender_start"])
                if row["media_kind"] == "sequence" \
                        and len(row["files"]) > 1:
                    if not _extend_image_strip(strip, row):
                        extra_warnings.append(
                            f"{row['name']}: this Blender would "
                            "not extend the image strip to its "
                            f"{len(row['files'])} sequence "
                            "frames -- the strip holds frame 1; "
                            "use the compositor stack for "
                            "animated sequences")
                if row["media_kind"] == "movie":
                    extra_warnings.append(
                        f"{row['name']}: movie strip is "
                        "video-only (no sound strip added) -- "
                        "add audio by hand if the clip has "
                        "sound")
            elif row["media_kind"] == "color":
                strip = sequences.new_effect(
                    row["name"], "COLOR", row["channel"],
                    row["blender_start"],
                    frame_end=row["blender_end"])
                try:
                    strip.color = row["color"]
                except Exception:
                    pass
            else:  # adjustment placeholder
                strip = sequences.new_effect(
                    row["name"], "ADJUSTMENT", row["channel"],
                    row["blender_start"],
                    frame_end=row["blender_end"])
        except Exception as exc:
            skipped.append(f"{row['name']} ({exc})")
            continue
        if strip is None:
            skipped.append(row["name"])
            continue
        # Trim: in_frame is the media offset, duration the
        # visible length -- splits/duplicates survive as trimmed
        # strips on their own channels.
        for attr, value in (
                ("frame_offset_start", row["in_frame"]),
                ("frame_final_duration", row["duration_frames"]),
                ("blend_type", row["vse_blend"]),
                ("blend_alpha", row["opacity"]),
                ("mute", row["mute"])):
            try:
                setattr(strip, attr, value)
            except Exception:
                pass
        built.append(row["name"])
    reveal = _reveal(context, "vse", scene=scene)
    msg = (f"{headline} built in new scene {scene.name!r}: "
           f"{len(built)} strip(s), channels bottom->top"
           + (f"; skipped {', '.join(skipped)}" if skipped else "")
           + (f"; existing {plan['scene_name']!r} scene kept, "
              "built as a sibling (re-import never clobbers)"
              if scene.name != plan["scene_name"] else "")
           + ". Note: the sequencer overrides the compositor "
             "for rendering in this scene."
           + (f" Reveal: {reveal}." if reveal else ""))
    warnings = list(extra_warnings) + plan["warnings"]
    if warnings:
        msg += " Warnings: " + "; ".join(warnings[:6])
        if len(warnings) > 6:
            msg += f" (+{len(warnings) - 6} more)"
    return scene, msg


def _extend_image_strip(strip, row):
    """Best-effort: give an image strip its sequence elements.

    Blender's direct API creates a one-element image strip; the
    elements collection is extended when the running Blender
    allows it, otherwise the strip shows the first frame and the
    plan warning already names sequences as WIP."""
    files = row["files"]
    elements = getattr(strip, "elements", None)
    if elements is None:
        return False
    try:
        for path in files[1:]:
            base = os.path.basename(path)
            if hasattr(elements, "append"):
                elements.append(base)
            elif hasattr(elements, "new"):
                elements.new(base)
            else:
                return False
        return len(elements) >= len(files)
    except Exception:
        return False


def build_compositor_stack(context, entry_path=""):
    """Build the timeline as a compositor chain (WIP).

    New scene (never clobbers), Image/MovieClip/RGB source per
    layer, AlphaOver/Mix merge chain in track order, guides
    muted/labelled and unwired, Viewer + output wired. Blender
    5.x compositing_node_group vs <=4.5 scene.node_tree follows
    build_compositor's branch."""
    try:
        tl, _path = _resolve_timeline_for_build(context, entry_path)
    except ValueError as exc:
        return None, str(exc)
    return _build_compositor_from_timeline(
        context, tl, "Compositor stack (WIP)")


def _build_compositor_from_timeline(context, tl, headline,
                                    extra_warnings=()):
    """Shared compositor builder (Timeline Stacks + Export
    pieces): new scene, never clobbers an existing one."""
    try:
        plan = timeline_to_compositor_plan(tl)
    except ValueError as exc:
        return None, str(exc)
    scene = bpy.data.scenes.new(_unique_scene_name(
        plan["scene_name"]))
    _apply_timeline_scene(scene, plan)
    tree = getattr(scene, "compositing_node_group", None)
    if tree is None and hasattr(scene, "compositing_node_group"):
        tree = bpy.data.node_groups.new(
            f"AMVFX {plan['name']} Compositor",
            "CompositorNodeTree")
        scene.compositing_node_group = tree
    if tree is None:
        scene.use_nodes = True
        tree = scene.node_tree
    sources = {}
    for row in plan["nodes"]:
        node = None
        try:
            if row["media_kind"] in ("sequence", "image") \
                    and row["exists"]:
                node = tree.nodes.new("CompositorNodeImage")
                node.image = bpy.data.images.load(row["path"])
                if row["media_kind"] == "sequence":
                    node.image.source = "SEQUENCE"
            elif row["media_kind"] == "movie" and row["exists"]:
                try:
                    clip = bpy.data.movieclips.load(row["path"])
                    node = tree.nodes.new(
                        "CompositorNodeMovieClip")
                    node.clip = clip
                except Exception:
                    node = tree.nodes.new("CompositorNodeImage")
                    node.image = bpy.data.images.load(row["path"])
                    node.image.source = "MOVIE"
            elif row["media_kind"] == "color":
                node = tree.nodes.new("CompositorNodeRGB")
                sock = _socket_by_name(node.outputs, ("Image",))
                if sock is not None:
                    sock.default_value = (*row["color"], 1.0)
            else:
                # Adjustment/light/relight/missing: an RGB black
                # placeholder, muted when guide/disabled/missing
                # so it can never darken the chain by accident.
                node = tree.nodes.new("CompositorNodeRGB")
                sock = _socket_by_name(node.outputs, ("Image",))
                if sock is not None:
                    sock.default_value = (0.0, 0.0, 0.0, 1.0)
                if row["media_kind"] == "adjustment" \
                        and not row["mute"]:
                    node.mute = True
        except Exception:
            node = None
        if node is None:
            continue
        node.name = row["node_name"]
        node.label = row["label"]
        try:
            node.location = (-600, -row["index"] * 220)
        except Exception:
            pass
        if row["mute"] or not row["exists"]:
            try:
                node.mute = True
            except Exception:
                pass
        # CompositorNodeImage/MovieClip carry frame timing on
        # the NODE (frame_duration/start/offset/auto-refresh);
        # image_user is the ShaderNodeTexImage API, so writing
        # only there was a silent no-op in real Blender and
        # trimmed/offset layers played from host defaults.
        # Write both targets when present.
        for target in (node, getattr(node, "image_user", None)):
            if target is None:
                continue
            for attr, value in (
                    ("frame_duration", row["frame_duration"]),
                    ("frame_start", row["frame_start"]),
                    ("frame_offset", row["frame_offset"]),
                    ("use_auto_refresh", True)):
                try:
                    setattr(target, attr, value)
                except Exception:
                    pass
        sources[row["id"]] = node
    # Merge chain in track order (bottom = base).
    current = None
    merge_x = -200
    rows_by_id = {r["id"]: r for r in plan["nodes"]}
    for merge in plan["merges"]:
        row = rows_by_id[merge["layer"]]
        source = sources.get(row["id"])
        if source is None:
            continue
        if current is None:
            if merge["merge"] == "base" and (
                    merge["fac"] < 0.999
                    or merge["blend"] not in ("normal", "")):
                # Base opacity/blend was recorded in the plan
                # then dropped: bottom layer rendered opaque
                # normal. Composite it over transparent black
                # so fac/blend mean what VSE/Resolve mean.
                bg_node = tree.nodes.new("CompositorNodeRGB")
                bg_node.name = "AMVFX_TL_BaseTransparent"
                bg_node.label = "Transparent (base blend)"
                sock = _socket_by_name(
                    bg_node.outputs, ("Image",))
                if sock is not None:
                    sock.default_value = (0.0, 0.0, 0.0, 0.0)
                current = bg_node
                merge = dict(merge)
                merge["merge"] = (
                    "alpha_over"
                    if row.get("compositor_blend") is None
                    else "mix")
                merge["blend_type"] = row.get(
                    "compositor_blend")
            else:
                current = source
                continue
        if merge["merge"] == "alpha_over":
            node = tree.nodes.new("CompositorNodeAlphaOver")
            bg_name, fg_name = "Background", "Foreground"
        else:
            node = tree.nodes.new("CompositorNodeMixRGB")
            try:
                node.blend_type = merge["blend_type"]
            except Exception:
                pass
            bg_name, fg_name = "Image", "Image_001"
        node.name = f"AMVFX_TL_Merge_{row['index'] + 1:02d}"
        node.label = f"{row['name']} ({row['blend']})"
        try:
            node.location = (merge_x, -row["index"] * 110)
        except Exception:
            pass
        merge_x += 220
        fac = _socket_by_name(node.inputs, ("Fac",))
        if fac is not None:
            try:
                fac.default_value = merge["fac"]
            except Exception:
                pass
        # Mix inputs are both named Image (second may be
        # Image_001); fall back to positional sockets.
        inputs = list(node.inputs)
        bg = _socket_by_name(node.inputs, (bg_name,)) \
            if merge["merge"] == "alpha_over" else \
            (inputs[1] if len(inputs) > 1 else None)
        fg = _socket_by_name(node.inputs, (fg_name,)) \
            if merge["merge"] == "alpha_over" else \
            (inputs[2] if len(inputs) > 2 else None)
        cur_out = _socket_by_name(current.outputs, ("Image",))
        src_out = _socket_by_name(source.outputs, ("Image",))
        try:
            if cur_out is not None and bg is not None:
                tree.links.new(cur_out, bg)
            if src_out is not None and fg is not None:
                tree.links.new(src_out, fg)
        except Exception:
            pass
        current = node
    wired = []
    if current is not None:
        for node_type, node_name, label in (
                ("CompositorNodeViewer", plan["viewer"],
                 "AMVFX Timeline Viewer"),
                ("CompositorNodeComposite", plan["output"],
                 "AMVFX Timeline Output")):
            try:
                sink = tree.nodes.new(node_type)
            except Exception:
                sink = None  # 5.x group-output compositor
            if sink is None:
                continue
            sink.name = node_name
            sink.label = label
            if _link_image_output(tree, current, sink):
                wired.append(label.rsplit(" ", 1)[-1])
    reveal = _reveal(context, "compositor", scene=scene,
                     tree=tree)
    msg = (f"{headline} built in new scene "
           f"{scene.name!r}: {len(sources)} source node(s), "
           f"{len(plan['merges'])}-layer merge chain"
           + (f", wired to {' + '.join(wired)}" if wired
              else ", wire the chain end to an output")
           + (f"; existing {plan['scene_name']!r} scene kept, "
              "built as a sibling (re-import never clobbers)"
              if scene.name != plan["scene_name"] else "")
           + "; guides muted/labelled."
           + (f" Reveal: {reveal}." if reveal else ""))
    warnings = list(extra_warnings) + plan["warnings"]
    if warnings:
        msg += " Warnings: " + "; ".join(warnings[:6])
        if len(warnings) > 6:
            msg += f" (+{len(warnings) - 6} more)"
    return scene, msg


# --------------------------------------------------------------------------
# Export pieces import (v0.307.0, WIP): export folder -> stack
# --------------------------------------------------------------------------
# The add-on is standalone inside Blender (it cannot import the
# amvfx package), so the export-pieces conversion is embedded
# here bpy-free, mirroring amvfx/host_layout.pieces_to_timeline
# exactly and parity-tested against it: chain pieces enabled
# bottom->top in manifest order with blend/opacity,
# composite/graded/pass/clean-plate pieces as muted guides
# below, layer-window timing intersected with the export range
# with in_frame offset into the piece media (piece frame 1 =
# frame_range.start), piece paths escaping the export folder
# refused by name, unknown blend -> normal named. The converted
# document feeds the same VSE/compositor builders as Timeline
# Stacks, so no CLI convert-then-import detour is needed.
# WIP - experimental, may not work yet: not yet verified in a
# real Blender.

EXPORT_CHAIN_KINDS = ("source", "pass", "relight", "overlay",
                      "light", "stage")


def read_export_pieces_manifest(export_dir):
    """Validated amvfx-export-pieces manifest dict, or ValueError."""
    path = os.path.join(str(export_dir), "manifest.json")
    try:
        with open(path) as f:
            data = json.load(f)
    except (OSError, ValueError):
        data = None
    if not isinstance(data, dict) or \
            data.get("kind") != "amvfx-export-pieces":
        raise ValueError(
            f"{path} is not an AMVFX export-pieces manifest; "
            "run Export layers from the Workspace timeline first")
    if not isinstance(data.get("pieces"), list) or \
            not data["pieces"]:
        raise ValueError(f"{path} lists no pieces")
    return data


def _export_piece_range(manifest):
    """(start, end_inclusive) timeline frames the export covers."""
    rng = manifest.get("frame_range") or {}
    try:
        start = int(rng.get("start") or 0)
    except (TypeError, ValueError):
        start = 0
    try:
        end = int(rng.get("end"))
    except (TypeError, ValueError):
        count = max([int(p.get("frames") or 0)
                     for p in manifest.get("pieces") or []
                     if isinstance(p, dict)] or [1])
        end = start + max(count, 1) - 1
    return start, max(end, start)


def _export_piece_window(piece, frame_start, frame_end):
    """Layer window [start, end) intersected with the export
    range; full range for pieces without a layer window
    (composite/passes/clean plate/graded/stage)."""
    if piece.get("group") not in ("layers", "overlays", "relit"):
        return frame_start, frame_end + 1
    try:
        start = int(piece.get("start_frame") or 0)
        duration = int(piece.get("duration_frames") or 0)
    except (TypeError, ValueError):
        return frame_start, frame_end + 1
    if duration <= 0:
        return frame_start, frame_end + 1
    return (max(frame_start, start),
            min(frame_end + 1, start + duration))


def _export_piece_pattern(export_dir, piece, notes):
    """Absolute piece path, or None (named) when the manifest
    path escapes the export folder -- a crafted manifest must
    not point a host import at arbitrary files."""
    root = os.path.realpath(str(export_dir))
    cand = os.path.realpath(os.path.join(
        root, str(piece.get("path") or "")))
    if cand != root and not cand.startswith(root + os.sep):
        notes.append(
            f"piece path {piece.get('path')!r} escapes the "
            "export folder; skipped")
        return None
    return cand.replace(os.sep, "/")


def export_pieces_to_timeline(export_dir):
    """amvfx-timeline document from an export-pieces folder.

    Mirror of amvfx/host_layout.pieces_to_timeline (see the
    section header); raises ValueError for a non-pieces folder."""
    export_dir = str(export_dir)
    manifest = read_export_pieces_manifest(export_dir)
    pieces = [p for p in manifest["pieces"]
              if isinstance(p, dict) and p.get("path")]
    chain = [p for p in pieces
             if p.get("kind") in EXPORT_CHAIN_KINDS
             and p.get("group") in ("layers", "overlays",
                                    "relit", "stage")]
    if not chain and pieces:
        base = next((p for p in pieces
                     if p.get("kind") == "composite"), pieces[0])
        chain = [base]
    chain_ids = set(id(p) for p in chain)
    frame_start, frame_end = _export_piece_range(manifest)
    warnings = list(manifest.get("warnings") or [])
    for skipped in manifest.get("skipped") or []:
        if isinstance(skipped, dict):
            warnings.append(
                f"skipped {skipped.get('piece')}: "
                f"{skipped.get('reason')}")
    audio = manifest.get("audio") or {}
    if audio.get("note"):
        warnings.append(str(audio["note"]))
    layers, used = [], set()
    ordered = [p for p in pieces if id(p) not in chain_ids] + chain
    for piece in ordered:
        pid = str(piece.get("id") or "piece")
        lid, n = pid, 2
        while lid in used:
            lid = f"{pid}-{n}"
            n += 1
        used.add(lid)
        notes = list(piece.get("notes") or [])
        pattern = _export_piece_pattern(export_dir, piece, notes)
        if pattern is None:
            warnings.extend(f"{pid}: {note}" for note in notes)
            continue
        media = str(piece["path"]).replace("\\", "/")
        if media.endswith("/frame_%04d.png"):
            media = media[: -len("/frame_%04d.png")]
        in_chain = id(piece) in chain_ids
        win_start, win_end = _export_piece_window(
            piece, frame_start, frame_end)
        if win_end <= win_start:
            win_start, win_end = frame_start, frame_end + 1
            in_chain = False
            notes.append(
                "layer window lies outside the export range; "
                "guide layer")
        blend = str(piece.get("blend") or "normal")
        if blend not in TIMELINE_BLEND_MODES:
            notes.append(f"unknown blend {blend!r}; normal")
            blend = "normal"
        try:
            opacity = max(0.0, min(
                100.0, float(piece.get("opacity", 100))))
        except (TypeError, ValueError):
            opacity = 100.0
        # Piece media is rendered pixels: every chain piece is
        # a plain media ("source") layer in the host.
        kind = "source" if in_chain else "pass"
        warnings.extend(f"{pid}: {note}" for note in notes)
        layers.append({
            "id": lid,
            "name": str(piece.get("name") or pid),
            "kind": kind, "media": media, "pass": None,
            "start_frame": win_start,
            "in_frame": win_start - frame_start,
            "duration_frames": win_end - win_start,
            "enabled": in_chain, "guide": not in_chain,
            "blend": blend, "opacity": opacity,
            "effects": [], "relight_settings": None,
            "keyframes": [], "transition_in": None})
    if not layers:
        raise ValueError(
            f"no usable pieces in {export_dir} (every piece "
            "path escaped the export folder)")
    first = pieces[0] if pieces else {}
    return {
        "kind": "amvfx-timeline", "schema": 1,
        "name": str(manifest.get("timeline")
                    or os.path.basename(
                        os.path.abspath(export_dir))
                    or "export pieces"),
        "job_dir": os.path.abspath(export_dir),
        "fps": float(manifest.get("fps") or 24.0),
        "frames": frame_end + 1,
        "width": int(manifest.get("width")
                     or first.get("width") or 0),
        "height": int(manifest.get("height")
                      or first.get("height") or 0),
        "scene_cuts": [], "markers": [], "layers": layers,
        "lights": [],
        "ambient": {"color": "#8899bb", "intensity": 0.0},
        "relight_settings": None,
        "warnings": warnings, "missing": []}


def export_pieces_summary(export_dir):
    """Piece-list summary for the Export section (pure read).

    Built from the converted timeline so chain/guide counts
    already reflect escape refusals and out-of-range windows.
    Raises ValueError naming why the folder is not importable."""
    export_dir = str(export_dir)
    manifest = read_export_pieces_manifest(export_dir)
    tl = export_pieces_to_timeline(export_dir)
    groups = {}
    for piece in manifest["pieces"]:
        if isinstance(piece, dict) and piece.get("path"):
            group = str(piece.get("group") or "pieces")
            groups[group] = groups.get(group, 0) + 1
    chain = [layer for layer in tl["layers"] if layer["enabled"]]
    guides = [layer for layer in tl["layers"] if layer["guide"]]
    frame_start, frame_end = _export_piece_range(manifest)
    lines = [
        f"{tl['name']}: {len(tl['layers'])} piece(s) "
        f"({len(chain)} chain, {len(guides)} guide)",
        f"{tl['fps']:g} fps, frames {frame_start}-{frame_end}"
        + (f", {tl['width']}x{tl['height']}"
           if tl["width"] and tl["height"] else ""),
        "Groups: " + ", ".join(
            f"{group} {count}"
            for group, count in groups.items()),
    ]
    warnings = tl["warnings"]
    for warning in warnings[:3]:
        lines.append(f"Warning: {warning}")
    if len(warnings) > 3:
        lines.append(
            f"(+{len(warnings) - 3} more warnings; "
            "see the import report)")
    return {"name": tl["name"], "fps": tl["fps"],
            "frame_start": frame_start, "frame_end": frame_end,
            "width": tl["width"], "height": tl["height"],
            "groups": groups, "chain": len(chain),
            "guides": len(guides), "warnings": warnings,
            "lines": lines}


def _resolve_export_pieces_dir(context, export_dir=""):
    props = context.scene.amvfx
    folder = export_dir or getattr(
        props, "export_pieces_dir", "") or ""
    folder = bpy.path.abspath(folder) if folder else ""
    if not folder:
        raise ValueError(
            "No export pieces folder picked — the Export Pieces "
            "Folder field is empty: choose the folder Export "
            "layers wrote in the AMVFX Workspace timeline "
            "(it holds manifest.json + piece folders).")
    return folder


def build_export_pieces_vse(context, export_dir=""):
    """Import export pieces as a VSE stack in a NEW scene (WIP).

    Same builder as Timeline Stacks on the converted document;
    re-import builds a _2/_3 sibling scene and never touches
    existing strips. Returns (scene, message) / (None, message)."""
    try:
        folder = _resolve_export_pieces_dir(context, export_dir)
        tl = export_pieces_to_timeline(folder)
    except ValueError as exc:
        return None, str(exc)
    return _build_vse_from_timeline(
        context, tl,
        "Export pieces VSE stack (WIP - experimental, "
        "may not work yet)",
        extra_warnings=tl["warnings"])


def build_export_pieces_compositor(context, export_dir=""):
    """Import export pieces as a compositor chain in a NEW
    scene (WIP). Same builder as Timeline Stacks; re-import
    builds a sibling scene, existing nodes untouched."""
    try:
        folder = _resolve_export_pieces_dir(context, export_dir)
        tl = export_pieces_to_timeline(folder)
    except ValueError as exc:
        return None, str(exc)
    return _build_compositor_from_timeline(
        context, tl,
        "Export pieces compositor stack (WIP - experimental, "
        "may not work yet)",
        extra_warnings=tl["warnings"])


def depth_mesh_export_dir(job):
    """Locate a depth-mesh export for a job (or the export dir
    itself).  Returns (dir, error)."""
    import os as _os
    for cand in (job, _os.path.join(job, "depth_mesh_export")):
        if _os.path.isfile(_os.path.join(cand, "depth_mesh.json")) \
                and _os.path.isfile(_os.path.join(
                    cand, "build_blender_scene.py")):
            return cand, None
    return None, ("no depth-mesh export found in " + str(job) +
                  " — run python -m amvfx depth-mesh JOB first "
                  "(WIP - experimental, may not work yet)")


def build_depth_mesh_scene(context):
    """WIP: run the generated build_blender_scene.py beside
    depth_mesh.json (bg mesh + clean plate + character + camera
    from plate FOV + Cycles rig lights).  Mock-tested only; real
    Cycles verification is the user's Blender."""
    import os as _os
    job, job_error = _job_dir_or_error(context)
    if job_error:
        raise ValueError(job_error)
    export_dir, error = depth_mesh_export_dir(job)
    if error:
        raise ValueError(error)
    script = _os.path.join(export_dir, "build_blender_scene.py")
    with open(script, encoding="utf-8") as fh:
        code = fh.read()
    namespace = {"__file__": script, "__name__": "amvfx_depth_mesh_build"}
    exec(compile(code, script, "exec"), namespace)
    meta = namespace["build"]()
    return (meta, "Depth-mesh Cycles scene built (WIP - experimental, "
            "may not work yet): background mesh "
            + str(meta["background_mesh"]["vertices"]) + " verts, "
            "character " + str(meta["character_mesh"]["vertices"])
            + " verts, lights "
            + ", ".join(s["name"] for s in meta["lights"])
            + "; render with Cycles and check the plate alignment")



class AMVFX_OT_build_depth_mesh(Operator):
    bl_idname = "amvfx.build_depth_mesh_scene"
    bl_label = "Build Depth Mesh + Cycles Scene (WIP)"
    bl_description = ("WIP - experimental, may not work yet: "
                      "background depth mesh + clean plate + "
                      "character extrude + camera + Cycles rig "
                      "lights from the job's depth-mesh export")
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return _amvfx_poll(context)

    directory: StringProperty(
        subtype="DIR_PATH", options={"HIDDEN"})

    def invoke(self, context, event):
        picked = _invoke_folder_picker(
            self, context,
            getattr(context.scene.amvfx, "job_dir", ""))
        return picked if picked else self.execute(context)

    def execute(self, context):
        _apply_picked(self, context, "directory", "job_dir")
        return _run_build_operator(self, build_depth_mesh_scene,
                                   context)


class AMVFX_OT_build_vse_stack(Operator):
    bl_idname = "amvfx.build_vse_stack"
    bl_label = "Build VSE Stack from Timeline (WIP)"
    bl_description = ("Build the amvfx-timeline (job folder's "
                      "amvfx_timeline.json, the Timeline JSON "
                      "path, or a library entry) as a Video "
                      "Sequencer stack in a new scene. WIP: not "
                      "yet verified in a real Blender")
    bl_options = {"REGISTER", "UNDO"}
    entry_path: StringProperty(options={"HIDDEN"})

    @classmethod
    def poll(cls, context):
        return _amvfx_poll(context)

    filepath: StringProperty(
        subtype="FILE_PATH", options={"HIDDEN"})
    filter_glob: StringProperty(
        default="*.json", options={"HIDDEN"})

    def invoke(self, context, event):
        picked = _timeline_picker_invoke(self, context)
        return picked if picked else self.execute(context)

    def execute(self, context):
        _apply_picked(self, context, "filepath",
                      "timeline_json_path")
        return _run_build_operator(
            self,
            lambda ctx: build_vse_stack(ctx, self.entry_path),
            context)


class AMVFX_OT_build_compositor_stack(Operator):
    bl_idname = "amvfx.build_compositor_stack"
    bl_label = "Build Compositor Stack from Timeline (WIP)"
    bl_description = ("Build the amvfx-timeline as a compositor "
                      "AlphaOver/Mix chain in a new scene. WIP: "
                      "not yet verified in a real Blender")
    bl_options = {"REGISTER", "UNDO"}
    entry_path: StringProperty(options={"HIDDEN"})

    @classmethod
    def poll(cls, context):
        return _amvfx_poll(context)

    filepath: StringProperty(
        subtype="FILE_PATH", options={"HIDDEN"})
    filter_glob: StringProperty(
        default="*.json", options={"HIDDEN"})

    def invoke(self, context, event):
        picked = _timeline_picker_invoke(self, context)
        return picked if picked else self.execute(context)

    def execute(self, context):
        _apply_picked(self, context, "filepath",
                      "timeline_json_path")
        return _run_build_operator(
            self,
            lambda ctx: build_compositor_stack(
                ctx, self.entry_path),
            context)


class AMVFX_OT_import_export_pieces_vse(Operator):
    bl_idname = "amvfx.import_export_pieces_vse"
    bl_label = "Import Export Pieces (VSE) (WIP)"
    bl_description = ("WIP - experimental, may not work yet: "
                      "build the picked Export layers folder "
                      "directly as a Video Sequencer stack in "
                      "a new scene (chain pieces enabled "
                      "bottom-to-top with blend/opacity, "
                      "composite/passes as muted guides below; "
                      "existing scenes are never clobbered)")
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return _amvfx_poll(context)

    directory: StringProperty(
        subtype="DIR_PATH", options={"HIDDEN"})

    def invoke(self, context, event):
        picked = _invoke_folder_picker(
            self, context,
            getattr(context.scene.amvfx, "export_pieces_dir", ""))
        return picked if picked else self.execute(context)

    def execute(self, context):
        _apply_picked(self, context, "directory", "export_pieces_dir")
        return _run_build_operator(
            self, build_export_pieces_vse, context)


class AMVFX_OT_import_export_pieces_compositor(Operator):
    bl_idname = "amvfx.import_export_pieces_compositor"
    bl_label = "Import Export Pieces (Compositor) (WIP)"
    bl_description = ("WIP - experimental, may not work yet: "
                      "build the picked Export layers folder "
                      "directly as a compositor AlphaOver/Mix "
                      "chain in a new scene (guides muted/"
                      "labelled; existing scenes are never "
                      "clobbered)")
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return _amvfx_poll(context)

    directory: StringProperty(
        subtype="DIR_PATH", options={"HIDDEN"})

    def invoke(self, context, event):
        picked = _invoke_folder_picker(
            self, context,
            getattr(context.scene.amvfx, "export_pieces_dir", ""))
        return picked if picked else self.execute(context)

    def execute(self, context):
        _apply_picked(self, context, "directory", "export_pieces_dir")
        return _run_build_operator(
            self, build_export_pieces_compositor, context)


class AMVFX_OT_list_timeline_library(Operator):
    bl_idname = "amvfx.list_timeline_library"
    bl_label = "List Timeline Library (WIP)"
    bl_description = ("List saved timelines in "
                      "~/.amvfx/timelines (corrupt entries "
                      "named); build one with the per-entry "
                      "buttons below")
    bl_options = {"REGISTER"}

    @classmethod
    def poll(cls, context):
        return _amvfx_poll(context)

    def execute(self, context):
        entries = timeline_library_entries()
        if not entries:
            msg = (f"No saved timelines in "
                   f"{timeline_library_dir()} yet — save one "
                   "from the AMVFX desktop Library first.")
            self.report({"WARNING"}, msg)
            _set_last_result(context, msg, "WARNING")
            return {"CANCELLED"}
        parts = []
        for entry in entries:
            if entry["error"]:
                parts.append(f"{entry['id']} (corrupt: "
                             f"{entry['error']})")
            else:
                parts.append(
                    f"{entry['id']} ({entry['layer_count']} "
                    f"layers)")
        msg = "Timeline library: " + "; ".join(parts)
        self.report({"INFO"}, msg)
        _set_last_result(context, msg)
        return {"FINISHED"}


classes = (AMVFXProps, AMVFX_OT_build_everything, AMVFX_OT_build, AMVFX_OT_camera,
           AMVFX_OT_ground_plane, AMVFX_OT_depth_layers,
           AMVFX_OT_apply_preset, AMVFX_OT_animate_dimmer,
           AMVFX_OT_animate_dimmer_envelope,
           AMVFX_OT_key_light, AMVFX_OT_motion_path,
           AMVFX_OT_animate_camera, AMVFX_OT_subject_path,
           AMVFX_OT_animate_subject, AMVFX_OT_animate_light,
           AMVFX_OT_fill_light, AMVFX_OT_animate_fill_light,
           AMVFX_OT_rim_light, AMVFX_OT_animate_rim_light,
           AMVFX_OT_background_light, AMVFX_OT_animate_background_light,
           AMVFX_OT_second_background_light,
           AMVFX_OT_animate_second_background_light,
           AMVFX_OT_practical_lamp, AMVFX_OT_animate_practical_lamp,
           AMVFX_OT_practical2_lamp, AMVFX_OT_animate_practical2_lamp,
           AMVFX_OT_compositor, AMVFX_OT_build_depth_mesh,
           AMVFX_OT_build_vse_stack,
           AMVFX_OT_build_compositor_stack,
           AMVFX_OT_import_export_pieces_vse,
           AMVFX_OT_import_export_pieces_compositor,
           AMVFX_OT_list_timeline_library,
           AMVFX_PT_panel, AMVFX_PT_generate,
           AMVFX_PT_relight, AMVFX_PT_stage,
           AMVFX_PT_color, AMVFX_PT_timeline,
           AMVFX_PT_export)


def register():
    """Register everything, or nothing: a failure part-way used
    to leave a half-registered add-on (some operators/panels
    live, Scene.amvfx missing) that then failed cryptically.
    Roll back in reverse and re-raise the original error."""
    registered = []
    scene_prop_set = False
    handler_added = False
    try:
        for cls in classes:
            bpy.utils.register_class(cls)
            registered.append(cls)
        bpy.types.Scene.amvfx = PointerProperty(type=AMVFXProps)
        scene_prop_set = True
        if _on_frame_change_apply_dimmer not in \
                bpy.app.handlers.frame_change_post:
            bpy.app.handlers.frame_change_post.append(
                _on_frame_change_apply_dimmer)
            handler_added = True
    except Exception:
        if handler_added:
            try:
                bpy.app.handlers.frame_change_post.remove(
                    _on_frame_change_apply_dimmer)
            except Exception:
                pass
        if scene_prop_set:
            try:
                del bpy.types.Scene.amvfx
            except Exception:
                pass
        for cls in reversed(registered):
            try:
                bpy.utils.unregister_class(cls)
            except Exception:
                pass
        raise
    warning = _duplicate_warning()
    if warning:
        print(warning)


def unregister():
    """Guarded: every step is attempted even if an earlier one
    fails (partial registration, double-disable), and the list
    of failures is returned instead of aborting half-way."""
    failures = []
    try:
        if _on_frame_change_apply_dimmer in \
                bpy.app.handlers.frame_change_post:
            bpy.app.handlers.frame_change_post.remove(
                _on_frame_change_apply_dimmer)
    except Exception as exc:
        failures.append(f"frame-change handler: {exc}")
    try:
        if hasattr(bpy.types.Scene, "amvfx"):
            del bpy.types.Scene.amvfx
    except Exception as exc:
        failures.append(f"Scene.amvfx: {exc}")
    for cls in reversed(classes):
        try:
            bpy.utils.unregister_class(cls)
        except Exception as exc:
            failures.append(
                f"{getattr(cls, '__name__', cls)}: {exc}")
    return failures


if __name__ == "__main__":
    register()
