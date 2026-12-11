"""Third-party After Effects plugin integration (WIP, started
2026-12-10): detect installed AE plugins and unlock extra AMVFX
presets/options built as effect stacks on top of them.

Detection uses the official ExtendScript surface: ``app.effects`` is
an array of {displayName, category, matchName, version} for every
effect available in the application (Adobe AE Scripting Guide,
Application object). The CEP panel runs :func:`probe_script` in AE and
hands the result back here; matching is by normalised display/match
name patterns, never by guessed exact match names, and the matched
effect's real matchName (as AE reported it) is what presets apply.

AMVFX never bundles or reproduces third-party plugin code or assets;
a preset that needs a plugin the user does not have says so plainly.
"""
import re

# id -> plugin. "patterns" match against normalised (lowercase,
# alphanumerics only) displayName + matchName from app.effects.
PLUGINS = {
    "optical-flares": {
        "name": "Optical Flares", "vendor": "Video Copilot",
        "patterns": ["opticalflares"],
        "unlocks": ["light-flare"],
    },
    "saber": {
        "name": "Saber", "vendor": "Video Copilot",
        "patterns": ["saber"],
        "unlocks": ["character-aura", "energy-outline"],
    },
    "deep-glow": {
        "name": "Deep Glow", "vendor": "Plugin Everything",
        "patterns": ["deepglow"],
        "unlocks": ["dark-glow", "character-aura"],
    },
    "magic-bullet-looks": {
        "name": "Magic Bullet Looks", "vendor": "Maxon / Red Giant",
        "patterns": ["magicbulletlooks", "mblooks"],
        "unlocks": ["looks-handoff"],
    },
    "red-giant": {
        "name": "Red Giant suite", "vendor": "Maxon / Red Giant",
        "patterns": ["redgiant", "rgmb", "rgbs", "trapcode"],
        "unlocks": ["looks-handoff", "dark-glow"],
    },
    "sapphire": {
        "name": "Sapphire", "vendor": "Boris FX",
        "patterns": ["sapphire", "sglow", "slensflare"],
        "unlocks": ["light-flare", "dark-glow"],
    },
    "bcc": {
        "name": "BCC (Continuum)", "vendor": "Boris FX",
        "patterns": ["bcc"],
        "unlocks": ["light-flare", "dark-glow"],
    },
    "twixtor": {
        "name": "Twixtor", "vendor": "RE:Vision Effects",
        "patterns": ["twixtor"],
        "unlocks": ["smooth-slowmo"],
    },
    "rsmb": {
        "name": "ReelSmart Motion Blur (RSMB)",
        "vendor": "RE:Vision Effects",
        "patterns": ["reelsmartmotionblur", "rsmb"],
        "unlocks": ["motion-blur"],
    },
    "neat-video": {
        "name": "Neat Video (Reduce Noise)", "vendor": "ABSoft",
        "patterns": ["neatvideo", "reducenoise"],
        "unlocks": ["denoise"],
    },
    "element-3d": {
        "name": "Element 3D", "vendor": "Video Copilot",
        "patterns": ["element3d", "videocopilotelement"],
        "unlocks": ["extrude-3d"],
    },
    "trapcode-particular": {
        "name": "Trapcode Particular", "vendor": "Maxon / Red Giant",
        "patterns": ["trapcodeparticular", "particular"],
        "unlocks": ["particle-burst"],
    },
    "red-giant-universe": {
        "name": "Red Giant Universe", "vendor": "Maxon / Red Giant",
        "patterns": ["redgiantuniverse", "rguniverse", "universe",
                     "uniglitch", "unirgbsplit"],
        "unlocks": ["glitch-rgb"],
    },
    "mocha-pro": {
        "name": "Mocha Pro", "vendor": "Boris FX",
        "patterns": ["mochapro", "mocha"],
        "unlocks": ["planar-track"],
    },
    "flicker-free": {
        "name": "Flicker Free", "vendor": "Digital Anarchy",
        "patterns": ["flickerfree", "flicker"],
        "unlocks": ["deflicker"],
    },
    "trapcode-shine": {
        "name": "Trapcode Shine", "vendor": "Maxon / Red Giant",
        "patterns": ["trapcodeshine", "rgshine"],
        "unlocks": ["light-rays"],
    },
    "trapcode-form": {
        "name": "Trapcode Form", "vendor": "Maxon / Red Giant",
        "patterns": ["trapcodeform", "rgform"],
        "unlocks": ["audio-particles"],
    },
    "trapcode-starglow": {
        "name": "Trapcode Starglow", "vendor": "Maxon / Red Giant",
        "patterns": ["trapcodestarglow", "rgstarglow", "starglow"],
        "unlocks": ["star-glow"],
    },
    "plexus": {
        "name": "Plexus", "vendor": "Rowbyte",
        "patterns": ["plexus", "rowbyteplexus"],
        "unlocks": ["plexus-geometry"],
    },
    "bad-tv": {
        "name": "Bad TV", "vendor": "Rowbyte",
        "patterns": ["badtv", "rowbytebadtv"],
        "unlocks": ["bad-tv"],
    },
    "trapcode-3d-stroke": {
        "name": "Trapcode 3D Stroke", "vendor": "Maxon / Red Giant",
        "patterns": ["trapcode3dstroke", "rg3dstroke", "3dstroke"],
        "unlocks": ["3d-stroke"],
    },
    "twitch": {
        "name": "Twitch", "vendor": "Video Copilot",
        "patterns": ["videocopilottwitch", "twitch"],
        "unlocks": ["twitch-glitch"],
    },
    "trapcode-mir": {
        "name": "Trapcode Mir", "vendor": "Maxon / Red Giant",
        "patterns": ["trapcodemir", "rgmir"],
        "unlocks": ["mir-surface"],
    },
    "trapcode-echospace": {
        "name": "Trapcode Echospace", "vendor": "Maxon / Red Giant",
        "patterns": ["trapcodeechospace", "rgechospace"],
        "unlocks": ["echospace-trails"],
    },
    "trapcode-tao": {
        "name": "Trapcode Tao", "vendor": "Maxon / Red Giant",
        "patterns": ["trapcodetao", "rgtao"],
        "unlocks": ["tao-ribbons"],
    },
    "trapcode-lux": {
        "name": "Trapcode Lux", "vendor": "Maxon / Red Giant",
        "patterns": ["trapcodelux", "rglux"],
        "unlocks": ["lux-flare"],
    },
    "trapcode-sound-keys": {
        "name": "Trapcode Sound Keys", "vendor": "Maxon / Red Giant",
        "patterns": ["trapcodesoundkeys", "rgsoundkeys", "soundkeys"],
        "unlocks": ["sound-keys-reactive"],
    },
    "trapcode-horizon": {
        "name": "Trapcode Horizon", "vendor": "Maxon / Red Giant",
        "patterns": ["trapcodehorizon", "rghorizon"],
        "unlocks": ["horizon-backdrop"],
    },
    "heat-distortion": {
        "name": "Heat Distortion", "vendor": "Video Copilot",
        "patterns": ["heatdistortion", "vcheatdistortion"],
        "unlocks": ["heat-shimmer"],
    },
    "stardust": {
        "name": "Stardust", "vendor": "Superluminal",
        "patterns": ["stardust", "superluminal"],
        "unlocks": ["stardust-particles"],
    },
    "orb": {
        "name": "Orb", "vendor": "Video Copilot",
        # "orb" alone would false-positive AE's built-in Color
        # Balance ("colORB..."); the VC matchName is the signal.
        "patterns": ["vcorb", "videocopilorb"],
        "unlocks": ["orb-planet"],
    },
    "supercomp": {
        "name": "VFX Supercomp", "vendor": "Maxon / Red Giant",
        "patterns": ["vfxsupercomp", "supercomp"],
        "unlocks": ["supercomp-finish"],
    },
    "primatte": {
        "name": "Primatte Keyer", "vendor": "Maxon / Red Giant",
        "patterns": ["primattekeyer", "primatte"],
        "unlocks": ["primatte-key"],
    },
    "lockdown": {
        "name": "Lockdown", "vendor": "aescripts + aeplugins",
        "patterns": ["lockdown"],
        "unlocks": ["lockdown-track"],
    },
    "newton": {
        "name": "Newton", "vendor": "Motion Boutique",
        "patterns": ["newton"],
        "unlocks": ["newton-physics"],
    },
    "duik": {
        "name": "Duik", "vendor": "RxLab / Duduf",
        "patterns": ["duik"],
        "unlocks": ["duik-rig"],
    },
    "rubberhose": {
        "name": "RubberHose", "vendor": "BattleAxe",
        "patterns": ["rubberhose"],
        "unlocks": ["rubberhose-limbs"],
    },
    "overlord": {
        "name": "Overlord", "vendor": "BattleAxe",
        "patterns": ["overlord"],
        "unlocks": ["overlord-vector"],
    },
    "limber": {
        "name": "Limber", "vendor": "BattleAxe",
        "patterns": ["limber"],
        "unlocks": ["limber-limbs"],
    },
    "joysticks": {
        "name": "Joysticks 'n Sliders",
        "vendor": "aescripts + aeplugins",
        "patterns": ["joysticks"],
        "unlocks": ["joysticks-face"],
    },
    "animation-composer": {
        "name": "Animation Composer",
        "vendor": "Mister Horse",
        "patterns": ["animationcomposer"],
        "unlocks": ["animation-composer-transitions"],
    },
    "shadow-studio": {
        "name": "Shadow Studio",
        "vendor": "Plugin Everything",
        "patterns": ["shadowstudio"],
        "unlocks": ["shadow-studio-ground"],
    },
    "displacer-pro": {
        "name": "Displacer Pro",
        "vendor": "Plugin Everything",
        "patterns": ["displacerpro"],
        "unlocks": ["depth-displace"],
    },
    "geolayers": {
        "name": "GEOlayers",
        "vendor": "aescripts + aeplugins",
        "patterns": ["geolayers"],
        "unlocks": ["geo-map-backdrop"],
    },
    "cosmo": {
        "name": "Magic Bullet Cosmo",
        "vendor": "Maxon / Red Giant",
        "patterns": ["cosmo"],
        "unlocks": ["cosmo-skin-finish"],
    },
    "mojo": {
        "name": "Magic Bullet Mojo",
        "vendor": "Maxon / Red Giant",
        "patterns": ["mojo"],
        "unlocks": ["mojo-blockbuster-grade"],
    },
    "renoiser": {
        "name": "Magic Bullet Renoiser",
        "vendor": "Maxon / Red Giant",
        "patterns": ["renoiser"],
        "unlocks": ["renoiser-clean-plate"],
    },
    "magic-bullet-film": {
        "name": "Magic Bullet Film",
        "vendor": "Maxon / Red Giant",
        "patterns": ["magicbulletfilm"],
        "unlocks": ["mb-film-stock-grade"],
    },
    "data-glitch": {
        "name": "Data Glitch",
        "vendor": "Rowbyte",
        "patterns": ["dataglitch"],
        "unlocks": ["data-glitch-cut"],
    },
    "filmconvert": {
        "name": "FilmConvert",
        "vendor": "FilmConvert",
        "patterns": ["filmconvert"],
        "unlocks": ["film-stock-grade"],
    },
    "dehancer": {
        "name": "Dehancer",
        "vendor": "Dehancer",
        "patterns": ["dehancer"],
        "unlocks": ["dehancer-film-grade"],
    },
    "beatedit": {
        "name": "BeatEdit",
        "vendor": "aescripts + aeplugins",
        "patterns": ["beatedit"],
        "unlocks": ["beat-sync-markers"],
    },
    "unmult": {
        "name": "Unmult",
        "vendor": "Red Giant (Maxon)",
        "patterns": ["unmult"],
        "unlocks": ["unmult-black-bg"],
    },
    "flow": {
        "name": "Flow",
        "vendor": "aescripts + aeplugins",
        "patterns": ["flow"],
        "unlocks": ["flow-ease-curves"],
    },
    "ray-dynamic-color": {
        "name": "Ray Dynamic Color",
        "vendor": "aescripts + aeplugins",
        "patterns": ["raydynamiccolor", "ray dynamic color"],
        "unlocks": ["ray-palette-grade"],
    },
    "text-anarchy": {
        "name": "Text Anarchy",
        "vendor": "Digital Anarchy",
        "patterns": ["textanarchy"],
        "unlocks": ["text-anarchy-title"],
    },
    "beauty-box": {
        "name": "Beauty Box",
        "vendor": "Digital Anarchy",
        "patterns": ["beautybox"],
        "unlocks": ["beauty-box-pass"],
    },
    "color-vibrance": {
        "name": "Color Vibrance",
        "vendor": "Video Copilot",
        "patterns": ["colorvibrance"],
        "unlocks": ["vibrance-grade"],
    },
    "real-glow": {
        "name": "Real Glow",
        "vendor": "Plugin Everything",
        "patterns": ["realglow"],
        "unlocks": ["real-glow-finish"],
    },
    "quick-chromatic-aberration": {
        "name": "Quick Chromatic Aberration",
        "vendor": "Plugin Everything",
        "patterns": ["quickchromaticaberration",
                     "chromaticaberration"],
        "unlocks": ["chromatic-fringe"],
    },
    "vc-reflect": {
        "name": "VC Reflect",
        "vendor": "Video Copilot",
        "patterns": ["vcreflect", "reflect"],
        "unlocks": ["floor-reflection"],
    },
    "goodbye-greenscreen": {
        "name": "Goodbye Greenscreen",
        "vendor": "Plugin Everything",
        "patterns": ["goodbyegreenscreen"],
        "unlocks": ["clean-key-composite"],
    },
    "keylight": {
        "name": "Keylight",
        "vendor": "The Foundry",
        "patterns": ["keylight"],
        "unlocks": ["keylight-finish"],
    },
    "knoll-light-factory": {
        "name": "Knoll Light Factory",
        "vendor": "Maxon / Red Giant",
        "patterns": ["knolllightfactory", "knoll"],
        "unlocks": ["knoll-flare-finish"],
    },
    "silhouette": {
        "name": "Boris FX Silhouette",
        "vendor": "Boris FX",
        "patterns": ["silhouette"],
        "unlocks": ["silhouette-roto-finish"],
    },
    "particle-illusion": {
        "name": "Boris FX Particle Illusion",
        "vendor": "Boris FX",
        "patterns": ["particleillusion"],
        "unlocks": ["particle-illusion-burst"],
    },
    "lenscare": {
        "name": "Lenscare (FL Depth of Field)", "vendor": "Frischluft",
        "patterns": ["frischluft", "lenscare", "fldepthoffield"],
        "unlocks": ["depth-blur"],
    },
}

# Extra presets/options unlocked by detected plugins. Each is an
# effect stack AMVFX builds in AE; "requires" lists plugin ids, any
# one of which satisfies it.
UNLOCKED_PRESETS = {
    "light-flare": {
        "name": "Light flare (plugin)",
        "description": "Lens flare anchored to the relight key light, "
                       "tinted with the light's gel colour.",
        "requires": ["optical-flares", "sapphire", "bcc"],
        "prefer": {"optical-flares": ["opticalflares"],
                   "sapphire": ["lensflare", "flare"],
                   "bcc": ["lensflare", "flare"]},
        "companions": [{"role": "glow finish",
                        "requires": ["deep-glow", "sapphire", "bcc",
                                     "red-giant"],
                        "prefer": {"deep-glow": ["deepglow", "glow"],
                                   "sapphire": ["sglow", "glow"],
                                   "bcc": ["glow"],
                                   "red-giant": ["glow"]}}],
    },
    "character-aura": {
        "name": "Character aura (plugin)",
        "description": "Glowing aura/outline around the alpha-isolated "
                       "character, driven by the alpha pass.",
        "requires": ["saber", "deep-glow"],
        "prefer": {"saber": ["saber"], "deep-glow": ["deepglow", "glow"]},
        "companions": [{"role": "glow finish",
                        "requires": ["deep-glow"],
                        "prefer": {"deep-glow": ["deepglow", "glow"]}}],
    },
    "energy-outline": {
        "name": "Energy outline (plugin)",
        "description": "Animated energy stroke tracing the character "
                       "silhouette.",
        "requires": ["saber"],
        "prefer": {"saber": ["saber"]},
        "companions": [{"role": "glow finish",
                        "requires": ["deep-glow"],
                        "prefer": {"deep-glow": ["deepglow", "glow"]}}],
    },
    "dark-glow": {
        "name": "Dark glow (plugin)",
        "description": "Glow that darkens instead of brightening, for "
                       "moody rim/shadow accents.",
        "requires": ["deep-glow", "red-giant", "sapphire", "bcc"],
        "prefer": {"deep-glow": ["deepglow", "glow"],
                   "red-giant": ["glow"],
                   "sapphire": ["sglow", "glow"],
                   "bcc": ["glow"]},
        "companions": [{"role": "looks finish",
                        "requires": ["magic-bullet-looks", "red-giant"],
                        "prefer": {"magic-bullet-looks":
                                   ["magicbulletlooks", "looks"],
                                   "red-giant": ["magicbulletlooks",
                                                 "mblooks", "looks"]}}],
    },
    "looks-handoff": {
        "name": "Looks handoff (plugin)",
        "description": "Finish the AMVFX look in Magic Bullet Looks / "
                       "Red Giant on the relit comp.",
        "requires": ["magic-bullet-looks", "red-giant"],
        "prefer": {"magic-bullet-looks": ["magicbulletlooks", "looks"],
                   "red-giant": ["magicbulletlooks", "mblooks", "looks"]},
        "companions": [{"role": "glow finish",
                        "requires": ["deep-glow"],
                        "prefer": {"deep-glow": ["deepglow", "glow"]}}],
    },
    "smooth-slowmo": {
        "name": "Smooth slow-mo (plugin)",
        "description": "Optical-flow retiming for AMV slow-motion "
                       "beats on the relit comp, without frame "
                       "blending mush.",
        "requires": ["twixtor"],
        "prefer": {"twixtor": ["twixtor"]},
        "companions": [{"role": "motion-blur finish",
                        "requires": ["rsmb"],
                        "prefer": {"rsmb": ["reelsmartmotionblur",
                                            "rsmb", "motionblur"]}}],
    },
    "motion-blur": {
        "name": "Motion blur (plugin)",
        "description": "Post motion blur so fast relight/camera "
                       "moves streak like a real shutter instead of "
                       "strobing frame to frame.",
        "requires": ["rsmb"],
        "prefer": {"rsmb": ["reelsmartmotionblur", "rsmb",
                            "motionblur"]},
        "companions": [{"role": "glow finish",
                        "requires": ["deep-glow"],
                        "prefer": {"deep-glow": ["deepglow", "glow"]}}],
    },
    "denoise": {
        "name": "Denoise (plugin)",
        "description": "Profile-based noise/grain reduction for "
                       "noisy source clips before the AMVFX grade "
                       "goes on — clean first, look second.",
        "requires": ["neat-video"],
        "prefer": {"neat-video": ["reducenoise", "neatvideo"]},
        "companions": [{"role": "looks finish",
                        "requires": ["magic-bullet-looks",
                                     "red-giant"],
                        "prefer": {"magic-bullet-looks":
                                   ["magicbulletlooks", "looks"],
                                   "red-giant": ["magicbulletlooks",
                                                 "mblooks", "looks"]}}],
    },
    "extrude-3d": {
        "name": "3D extrude (plugin)",
        "description": "Extruded 3D logo/title text lit to match "
                       "the AMVFX relight key — drop it over the "
                       "staged character for a title card.",
        "requires": ["element-3d"],
        "prefer": {"element-3d": ["element3d", "element"]},
        "companions": [{"role": "flare finish",
                        "requires": ["optical-flares"],
                        "prefer": {"optical-flares":
                                   ["opticalflares"]}}],
    },
    "particle-burst": {
        "name": "Particle burst (plugin)",
        "description": "Particles bursting from the character on "
                       "the beat, emitted from the alpha pass and "
                       "tinted with the relight key colour.",
        "requires": ["trapcode-particular"],
        "prefer": {"trapcode-particular": ["particular",
                                           "trapcode"]},
        "companions": [{"role": "glow finish",
                        "requires": ["deep-glow"],
                        "prefer": {"deep-glow": ["deepglow",
                                                 "glow"]}}],
    },
    "glitch-rgb": {
        "name": "Glitch / RGB split (plugin)",
        "description": "Beat-synced glitch and RGB channel split "
                       "over the relit comp — the classic AMV "
                       "transition accent, finished with glow when "
                       "installed.",
        "requires": ["red-giant-universe"],
        "prefer": {"red-giant-universe": ["glitch", "rgbsplit",
                                          "universe"]},
        "companions": [{"role": "glow finish",
                        "requires": ["deep-glow"],
                        "prefer": {"deep-glow": ["deepglow",
                                                 "glow"]}}],
    },
    "planar-track": {
        "name": "Planar track (plugin)",
        "description": "Planar-track the background plate so the "
                       "staged character, shadow and rim stay locked "
                       "to the shot through camera moves.",
        "requires": ["mocha-pro"],
        "prefer": {"mocha-pro": ["mochapro", "mocha"]},
        "companions": [{"role": "looks finish",
                        "requires": ["magic-bullet-looks",
                                     "red-giant"],
                        "prefer": {"magic-bullet-looks":
                                   ["magicbulletlooks", "looks"],
                                   "red-giant": ["magicbulletlooks",
                                                 "mblooks", "looks"]}}],
    },
    "deflicker": {
        "name": "Deflicker (plugin)",
        "description": "Smooth frame-to-frame brightness flicker "
                       "from AI passes / relighting so the grade "
                       "holds steady across the clip.",
        "requires": ["flicker-free"],
        "prefer": {"flicker-free": ["flickerfree", "flicker"]},
        "companions": [{"role": "denoise finish",
                        "requires": ["neat-video"],
                        "prefer": {"neat-video": ["neatvideo",
                                                  "reducenoise"]}}],
    },
    "light-rays": {
        "name": "Light rays (plugin)",
        "description": "Volumetric light rays streaming from the "
                       "relight key light / bright pass, the classic "
                       "AMV shine sweep across the character.",
        "requires": ["trapcode-shine"],
        "prefer": {"trapcode-shine": ["shine", "trapcode"]},
        "companions": [{"role": "glow finish",
                        "requires": ["deep-glow"],
                        "prefer": {"deep-glow": ["deepglow",
                                                 "glow"]}}],
    },
    "audio-particles": {
        "name": "Audio-reactive particles (plugin)",
        "description": "Particle grid displaced by the music / "
                       "alpha pass, pulsing on the beat behind "
                       "the staged character.",
        "requires": ["trapcode-form"],
        "prefer": {"trapcode-form": ["trapcodeform", "form"]},
        "companions": [{"role": "glow finish",
                        "requires": ["deep-glow"],
                        "prefer": {"deep-glow": ["deepglow",
                                                 "glow"]}}],
    },
    "star-glow": {
        "name": "Star glow (plugin)",
        "description": "Star-shaped glow spikes off the brightest "
                       "highlights / relight key, the classic AMV "
                       "sparkle accent.",
        "requires": ["trapcode-starglow"],
        "prefer": {"trapcode-starglow": ["trapcodestarglow",
                                         "starglow"]},
        "companions": [{"role": "glow finish",
                        "requires": ["deep-glow"],
                        "prefer": {"deep-glow": ["deepglow",
                                                 "glow"]}}],
    },
    "plexus-geometry": {
        "name": "Plexus geometry (plugin)",
        "description": "Particle points and connecting lines "
                       "grown from the character alpha / relight "
                       "key — the techy AMV network overlay.",
        "requires": ["plexus"],
        "prefer": {"plexus": ["plexus"]},
        "companions": [{"role": "glow finish",
                        "requires": ["deep-glow"],
                        "prefer": {"deep-glow": ["deepglow",
                                                 "glow"]}}],
    },
    "bad-tv": {
        "name": "Bad TV (plugin)",
        "description": "Analog TV distortion — rolling bars, "
                       "static and signal wobble over the relit "
                       "comp, the retro AMV broadcast accent.",
        "requires": ["bad-tv"],
        "prefer": {"bad-tv": ["badtv"]},
        "companions": [{"role": "glow finish",
                        "requires": ["deep-glow"],
                        "prefer": {"deep-glow": ["deepglow",
                                                 "glow"]}}],
    },
    "3d-stroke": {
        "name": "3D stroke (plugin)",
        "description": "Animated 3D stroke lines tracing the "
                       "character outline / relight key — the "
                       "classic AMV energy-trail accent.",
        "requires": ["trapcode-3d-stroke"],
        "prefer": {"trapcode-3d-stroke": ["3dstroke"]},
        "companions": [{"role": "glow finish",
                        "requires": ["deep-glow"],
                        "prefer": {"deep-glow": ["deepglow",
                                                 "glow"]}}],
    },
    "twitch-glitch": {
        "name": "Twitch glitch (plugin)",
        "description": "Beat-synced twitch glitch — random slide, "
                       "blur, scale and colour bursts on the cut, "
                       "the classic AMV impact accent.",
        "requires": ["twitch"],
        "prefer": {"twitch": ["twitch"]},
        "companions": [{"role": "glow finish",
                        "requires": ["deep-glow"],
                        "prefer": {"deep-glow": ["deepglow",
                                                 "glow"]}}],
    },
    "mir-surface": {
        "name": "Mir surface (plugin)",
        "description": "Animated 3D Mir surface flowing behind the "
                       "character — a rippling wireframe landscape "
                       "for synthwave / digital-world AMV scenes.",
        "requires": ["trapcode-mir"],
        "prefer": {"trapcode-mir": ["trapcodemir", "mir"]},
        "companions": [{"role": "glow finish",
                        "requires": ["deep-glow"],
                        "prefer": {"deep-glow": ["deepglow",
                                                 "glow"]}}],
    },
    "echospace-trails": {
        "name": "Echospace trails (plugin)",
        "description": "Echo clones of the character trailing "
                       "behind the move — layered ghost copies "
                       "fanning out on the beat, the classic AMV "
                       "echo-trail accent.",
        "requires": ["trapcode-echospace"],
        "prefer": {"trapcode-echospace": ["trapcodeechospace",
                                          "echospace"]},
        "companions": [{"role": "glow finish",
                        "requires": ["deep-glow"],
                        "prefer": {"deep-glow": ["deepglow",
                                                 "glow"]}}],
    },
    "tao-ribbons": {
        "name": "Tao ribbons (plugin)",
        "description": "Flowing 3D ribbons of light wrapping "
                       "around the character — elegant energy "
                       "trails for transformations and aura "
                       "reveals.",
        "requires": ["trapcode-tao"],
        "prefer": {"trapcode-tao": ["trapcodetao", "tao"]},
        "companions": [{"role": "glow finish",
                        "requires": ["deep-glow"],
                        "prefer": {"deep-glow": ["deepglow",
                                                 "glow"]}}],
    },
    "lux-flare": {
        "name": "Lux point-light flare (plugin)",
        "description": "Lens flare generated from the AE 3D point "
                       "lights in the relight comp, so the flare "
                       "tracks the key light through the shot.",
        "requires": ["trapcode-lux"],
        "prefer": {"trapcode-lux": ["trapcodelux", "lux"]},
        "companions": [{"role": "glow finish",
                        "requires": ["deep-glow"],
                        "prefer": {"deep-glow": ["deepglow",
                                                 "glow"]}}],
    },
    "sound-keys-reactive": {
        "name": "Sound Keys audio-reactive (plugin)",
        "description": "Audio keyframes from the track driving the "
                       "relight/look intensity, so glow and rim "
                       "pulse on the beat of the AMV's song.",
        "requires": ["trapcode-sound-keys"],
        "prefer": {"trapcode-sound-keys": ["trapcodesoundkeys",
                                           "soundkeys"]},
        "companions": [{"role": "glow finish",
                        "requires": ["deep-glow"],
                        "prefer": {"deep-glow": ["deepglow",
                                                 "glow"]}}],
    },
    "horizon-backdrop": {
        "name": "Horizon sky backdrop (plugin)",
        "description": "A generated sky/environment backdrop "
                       "behind the staged character, so the "
                       "relight has a world to sit in instead "
                       "of a flat plate.",
        "requires": ["trapcode-horizon"],
        "prefer": {"trapcode-horizon": ["trapcodehorizon",
                                        "horizon"]},
    },
    "heat-shimmer": {
        "name": "Heat shimmer (plugin)",
        "description": "Animated heat-haze distortion rising "
                       "through the relit comp — fire, explosion "
                       "and summer-heat AMV accents, with a Deep "
                       "Glow finish when installed.",
        "requires": ["heat-distortion"],
        "prefer": {"heat-distortion": ["heatdistortion"]},
        "companions": [{"role": "glow finish",
                        "requires": ["deep-glow"],
                        "prefer": {"deep-glow": ["deepglow",
                                                 "glow"]}}],
    },
    "stardust-particles": {
        "name": "Stardust particles (plugin)",
        "description": "Node-based 3D particles orbiting the "
                       "staged character — sparkle fields, petal "
                       "and ember drifts for romance/action AMVs, "
                       "with a Deep Glow finish when installed.",
        "requires": ["stardust"],
        "prefer": {"stardust": ["stardust"]},
        "companions": [{"role": "glow finish",
                        "requires": ["deep-glow"],
                        "prefer": {"deep-glow": ["deepglow",
                                                 "glow"]}}],
    },
    "orb-planet": {
        "name": "Orb planet (plugin)",
        "description": "A 3D sphere/planet behind the staged "
                       "character — moon, planet-rise and crystal-"
                       "orb backdrops lit by the relight comp's "
                       "lights, with a Deep Glow finish when "
                       "installed.",
        "requires": ["orb"],
        "prefer": {"orb": ["vcorb", "orb"]},
        "companions": [{"role": "glow finish",
                        "requires": ["deep-glow"],
                        "prefer": {"deep-glow": ["deepglow",
                                                 "glow"]}}],
    },
    "supercomp-finish": {
        "name": "Supercomp finish (plugin)",
        "description": "Composite finish for the staged "
                       "character — light wrap, edge blend and "
                       "atmosphere so the cut-out sits in the "
                       "plate instead of on it, with a Deep Glow "
                       "finish when installed.",
        "requires": ["supercomp"],
        "prefer": {"supercomp": ["vfxsupercomp", "supercomp"]},
        "companions": [{"role": "glow finish",
                        "requires": ["deep-glow"],
                        "prefer": {"deep-glow": ["deepglow",
                                                 "glow"]}}],
    },
    "primatte-key": {
        "name": "Primatte key (plugin)",
        "description": "Clean chroma key for the character plate "
                       "before staging — spill suppression and edge "
                       "refinement so hair and sheer details key "
                       "without fringing, with a Deep Glow finish "
                       "when installed.",
        "requires": ["primatte"],
        "prefer": {"primatte": ["primattekeyer", "primatte"]},
        "companions": [{"role": "glow finish",
                        "requires": ["deep-glow"],
                        "prefer": {"deep-glow": ["deepglow",
                                                 "glow"]}}],
    },
    "lockdown-track": {
        "name": "Lockdown surface track (plugin)",
        "description": "Warp-track a surface in the plate (a sign, "
                       "screen or wall) so a relit character element "
                       "or graphic sticks to it through the camera "
                       "move, with a Deep Glow finish when installed.",
        "requires": ["lockdown"],
        "prefer": {"lockdown": ["lockdown"]},
        "companions": [{"role": "glow finish",
                        "requires": ["deep-glow"],
                        "prefer": {"deep-glow": ["deepglow",
                                                 "glow"]}}],
    },
    "newton-physics": {
        "name": "Newton physics drop (plugin)",
        "description": "Drop relit props, letters or debris with "
                       "real 2D physics — gravity, bounce and "
                       "collisions — so elements land and settle "
                       "on the character's ground plane, with a "
                       "Deep Glow finish when installed.",
        "requires": ["newton"],
        "prefer": {"newton": ["newton"]},
        "companions": [{"role": "glow finish",
                        "requires": ["deep-glow"],
                        "prefer": {"deep-glow": ["deepglow",
                                                 "glow"]}}],
    },
    "duik-rig": {
        "name": "Duik character rig (plugin)",
        "description": "Rig the relit character's separated "
                       "parts with Duik bones, IK and controllers "
                       "so hair, arms and props can be posed and "
                       "animated in AE, with a Deep Glow finish "
                       "when installed.",
        "requires": ["duik"],
        "prefer": {"duik": ["duik"]},
        "companions": [{"role": "glow finish",
                        "requires": ["deep-glow"],
                        "prefer": {"deep-glow": ["deepglow",
                                                 "glow"]}}],
    },
    "rubberhose-limbs": {
        "name": "RubberHose limbs (plugin)",
        "description": "Give the relit character bendy "
                       "RubberHose arms and legs so limbs can "
                       "stretch, swing and pose in AE without "
                       "a full bone rig, with a Deep Glow "
                       "finish when installed.",
        "requires": ["rubberhose"],
        "prefer": {"rubberhose": ["rubberhose"]},
        "companions": [{"role": "glow finish",
                        "requires": ["deep-glow"],
                        "prefer": {"deep-glow": ["deepglow",
                                                 "glow"]}}],
    },
    "overlord-vector": {
        "name": "Overlord vector shapes (plugin)",
        "description": "Bring Illustrator vector art into AE as "
                       "native shape layers with Overlord, so "
                       "hand-drawn hearts, stars and props sit "
                       "over the relit character as editable "
                       "shapes, with a Deep Glow finish when "
                       "installed.",
        "requires": ["overlord"],
        "prefer": {"overlord": ["overlord"]},
        "companions": [{"role": "glow finish",
                        "requires": ["deep-glow"],
                        "prefer": {"deep-glow": ["deepglow",
                                                 "glow"]}}],
    },
    "limber-limbs": {
        "name": "Limber limbs (plugin)",
        "description": "Rig the relit character's arms and legs "
                       "with Limber's IK limb system, so poses "
                       "bend at real joints in AE without a "
                       "full bone rig, with a Deep Glow finish "
                       "when installed.",
        "requires": ["limber"],
        "prefer": {"limber": ["limber"]},
        "companions": [{"role": "glow finish",
                        "requires": ["deep-glow"],
                        "prefer": {"deep-glow": ["deepglow",
                                                 "glow"]}}],
    },
    "joysticks-face": {
        "name": "Joysticks face rig (plugin)",
        "description": "Drive the relit character's face with "
                       "Joysticks 'n Sliders joystick and slider "
                       "controllers, so expressions pose from a "
                       "few controls in AE, with a Deep Glow "
                       "finish when installed.",
        "requires": ["joysticks"],
        "prefer": {"joysticks": ["joysticks"]},
        "companions": [{"role": "glow finish",
                        "requires": ["deep-glow"],
                        "prefer": {"deep-glow": ["deepglow",
                                                 "glow"]}}],
    },
    "animation-composer-transitions": {
        "name": "Animation Composer transitions (plugin)",
        "description": "Cut the relit character in and out with "
                       "Animation Composer's preset transitions "
                       "and text animations, so entrances land "
                       "on the beat, with a Deep Glow finish "
                       "when installed.",
        "requires": ["animation-composer"],
        "prefer": {"animation-composer": ["animationcomposer"]},
        "companions": [{"role": "glow finish",
                        "requires": ["deep-glow"],
                        "prefer": {"deep-glow": ["deepglow",
                                                 "glow"]}}],
    },
    "shadow-studio-ground": {
        "name": "Shadow Studio ground shadow (plugin)",
        "description": "Ground the relit character on the plate "
                       "with Shadow Studio's soft, diffuse cast "
                       "shadow from the character alpha, falling "
                       "away from the relight key light, with a "
                       "Deep Glow finish when installed.",
        "requires": ["shadow-studio"],
        "prefer": {"shadow-studio": ["shadowstudio"]},
        "companions": [{"role": "glow finish",
                        "requires": ["deep-glow"],
                        "prefer": {"deep-glow": ["deepglow",
                                                 "glow"]}}],
    },
    "depth-displace": {
        "name": "Depth displacement (plugin)",
        "description": "Warp the relit character / plate with "
                       "Displacer Pro driven by the AMVFX depth "
                       "pass — heat-haze, water and dream-warp "
                       "distortion that follows scene depth, with "
                       "a Deep Glow finish when installed.",
        "requires": ["displacer-pro"],
        "prefer": {"displacer-pro": ["displacerpro"]},
        "companions": [{"role": "glow finish",
                        "requires": ["deep-glow"],
                        "prefer": {"deep-glow": ["deepglow",
                                                 "glow"]}}],
    },
    "geo-map-backdrop": {
        "name": "Animated map backdrop (plugin)",
        "description": "Build an animated GEOlayers map backdrop "
                       "behind the relit character — routes, pins "
                       "and labels drawing on as the edit travels, "
                       "with a Deep Glow finish when installed.",
        "requires": ["geolayers"],
        "prefer": {"geolayers": ["geolayers"]},
        "companions": [{"role": "glow finish",
                        "requires": ["deep-glow"],
                        "prefer": {"deep-glow": ["deepglow",
                                                 "glow"]}}],
    },
    "data-glitch-cut": {
        "name": "Data-glitch cut (plugin)",
        "description": "Datamosh-style glitch burst on the cut — "
                       "the relit character smears into the next "
                       "shot on the beat, with a Deep Glow finish "
                       "when installed.",
        "requires": ["data-glitch"],
        "prefer": {"data-glitch": ["dataglitch"]},
        "companions": [{"role": "glow finish",
                        "requires": ["deep-glow"],
                        "prefer": {"deep-glow": ["deepglow",
                                                 "glow"]}}],
    },
    "film-stock-grade": {
        "name": "Film-stock grade (plugin)",
        "description": "Real film-stock emulation over the "
                       "relit character — grain, halation and "
                       "stock colour in one pass, with a Deep "
                       "Glow finish when installed.",
        "requires": ["filmconvert"],
        "prefer": {"filmconvert": ["filmconvert"]},
        "companions": [{"role": "glow finish",
                        "requires": ["deep-glow"],
                        "prefer": {"deep-glow": ["deepglow",
                                                 "glow"]}}],
    },
    "dehancer-film-grade": {
        "name": "Dehancer film grade (plugin)",
        "description": "Photochemical film emulation over the "
                       "relit character — halation, bloom, grain "
                       "and print colour in one pass, with a Deep "
                       "Glow finish when installed.",
        "requires": ["dehancer"],
        "prefer": {"dehancer": ["dehancer"]},
        "companions": [{"role": "glow finish",
                        "requires": ["deep-glow"],
                        "prefer": {"deep-glow": ["deepglow",
                                                 "glow"]}}],
    },
    "beat-sync-markers": {
        "name": "Beat-sync markers (plugin)",
        "description": "Detect the song's beats and drop markers "
                       "on them, so relight pulses, look changes "
                       "and cuts land on the beat, with a "
                       "Trapcode Sound Keys audio-reactive "
                       "finish when installed.",
        "requires": ["beatedit"],
        "prefer": {"beatedit": ["beatedit"]},
        "companions": [{"role": "audio-reactive finish",
                        "requires": ["trapcode-sound-keys"],
                        "prefer": {"trapcode-sound-keys":
                                   ["trapcodesoundkeys",
                                    "soundkeys"]}}],
    },
    "unmult-black-bg": {
        "name": "Black-background composite (plugin)",
        "description": "Drop the black background out of a glow, "
                       "fire or light overlay so it composites "
                       "cleanly over the relit character, with a "
                       "Deep Glow finish when installed.",
        "requires": ["unmult"],
        "prefer": {"unmult": ["unmult"]},
        "companions": [{"role": "glow finish",
                        "requires": ["deep-glow"],
                        "prefer": {"deep-glow": ["deepglow",
                                                 "glow"]}}],
    },
    "flow-ease-curves": {
        "name": "Ease-curve keyframes (plugin)",
        "description": "Apply saved Flow ease curves to the "
                       "relight and camera keyframes so light "
                       "moves and pushes ease like hand-tuned "
                       "graph-editor curves, with an Animation "
                       "Composer transition finish when "
                       "installed.",
        "requires": ["flow"],
        "prefer": {"flow": ["flow"]},
        "companions": [{"role": "transition finish",
                        "requires": ["animation-composer"],
                        "prefer": {"animation-composer":
                                   ["animationcomposer",
                                    "animation composer"]}}],
    },
    "ray-palette-grade": {
        "name": "Palette grade (plugin)",
        "description": "Grade the relit character from a Ray "
                       "Dynamic Color palette so the light gels, "
                       "look tint and title colours all pull "
                       "from one saved palette, with a Deep Glow "
                       "finish when installed.",
        "requires": ["ray-dynamic-color"],
        "prefer": {"ray-dynamic-color": ["raydynamiccolor",
                                         "ray dynamic color"]},
        "companions": [{"role": "glow finish",
                        "requires": ["deep-glow"],
                        "prefer": {"deep-glow": ["deepglow",
                                                 "glow"]}}],
    },
    "text-anarchy-title": {
        "name": "Animated title (plugin)",
        "description": "Animate the title over the relit "
                       "character with Text Anarchy so letters "
                       "assemble, scatter and settle on the "
                       "beat, with a Deep Glow finish when "
                       "installed.",
        "requires": ["text-anarchy"],
        "prefer": {"text-anarchy": ["textanarchy"]},
        "companions": [{"role": "glow finish",
                        "requires": ["deep-glow"],
                        "prefer": {"deep-glow": ["deepglow",
                                                 "glow"]}}],
    },
    "beauty-box-pass": {
        "name": "Beauty pass (plugin)",
        "description": "Smooth skin on the relit character "
                       "with Beauty Box while keeping eyes, "
                       "hair and line art crisp, with a Deep "
                       "Glow finish when installed.",
        "requires": ["beauty-box"],
        "prefer": {"beauty-box": ["beautybox"]},
        "companions": [{"role": "glow finish",
                        "requires": ["deep-glow"],
                        "prefer": {"deep-glow": ["deepglow",
                                                 "glow"]}}],
    },
    "vibrance-grade": {
        "name": "Vibrance grade (plugin)",
        "description": "Push muted colours on the relit "
                       "character with Color Vibrance so skin "
                       "and saturated costume tones stay "
                       "protected, with a Deep Glow finish "
                       "when installed.",
        "requires": ["color-vibrance"],
        "prefer": {"color-vibrance": ["colorvibrance"]},
        "companions": [{"role": "glow finish",
                        "requires": ["deep-glow"],
                        "prefer": {"deep-glow": ["deepglow",
                                                 "glow"]}}],
    },
    "real-glow-finish": {
        "name": "Real glow finish (plugin)",
        "description": "Physically-shaped glow falloff on the "
                       "relit character with Real Glow so rim "
                       "lights and highlights bloom like a lens, "
                       "with a Deep Glow finish when installed.",
        "requires": ["real-glow"],
        "prefer": {"real-glow": ["realglow"]},
        "companions": [{"role": "glow finish",
                        "requires": ["deep-glow"],
                        "prefer": {"deep-glow": ["deepglow",
                                                 "glow"]}}],
    },
    "chromatic-fringe": {
        "name": "Chromatic fringe (plugin)",
        "description": "Lens-style colour fringing on the "
                       "relit character with Quick Chromatic "
                       "Aberration so highlights split at the "
                       "frame edges, with a Deep Glow finish "
                       "when installed.",
        "requires": ["quick-chromatic-aberration"],
        "prefer": {"quick-chromatic-aberration": [
            "quickchromaticaberration", "chromaticaberration"]},
        "companions": [{"role": "glow finish",
                        "requires": ["deep-glow"],
                        "prefer": {"deep-glow": ["deepglow",
                                                 "glow"]}}],
    },
    "floor-reflection": {
        "name": "Floor reflection (plugin)",
        "description": "A glossy floor reflection under the "
                       "relit character with VC Reflect so the "
                       "stage plate reads as a polished surface, "
                       "with a Shadow Studio contact shadow when "
                       "installed.",
        "requires": ["vc-reflect"],
        "prefer": {"vc-reflect": ["vcreflect", "reflect"]},
        "companions": [{"role": "contact shadow",
                        "requires": ["shadow-studio"],
                        "prefer": {"shadow-studio": [
                            "shadowstudio", "shadow"]}}],
    },
    "clean-key-composite": {
        "name": "Clean key composite (plugin)",
        "description": "A clean green-screen key with Goodbye "
                       "Greenscreen so the relit character drops "
                       "onto the stage plate without spill or "
                       "chatter, with a Deep Glow finish when "
                       "installed.",
        "requires": ["goodbye-greenscreen"],
        "prefer": {"goodbye-greenscreen": [
            "goodbyegreenscreen"]},
        "companions": [{"role": "glow finish",
                        "requires": ["deep-glow"],
                        "prefer": {"deep-glow": ["deepglow",
                                                 "glow"]}}],
    },
    "knoll-flare-finish": {
        "name": "Knoll flare finish (plugin)",
        "description": "A cinematic lens flare from Knoll "
                       "Light Factory riding the relight's "
                       "brightest highlight, with a Deep Glow "
                       "finish when installed.",
        "requires": ["knoll-light-factory"],
        "prefer": {"knoll-light-factory": [
            "knolllightfactory", "knoll"]},
        "companions": [{"role": "glow finish",
                        "requires": ["deep-glow"],
                        "prefer": {"deep-glow": ["deepglow",
                                                 "glow"]}}],
    },
    "silhouette-roto-finish": {
        "name": "Silhouette roto finish (plugin)",
        "description": "A hand-finished Silhouette roto matte "
                       "tightening the AMVFX alpha edge for the "
                       "relight composite, with a Deep Glow "
                       "finish when installed.",
        "requires": ["silhouette"],
        "prefer": {"silhouette": ["silhouette"]},
        "companions": [{"role": "glow finish",
                        "requires": ["deep-glow"],
                        "prefer": {"deep-glow": ["deepglow",
                                                 "glow"]}}],
    },
    "particle-illusion-burst": {
        "name": "Particle Illusion burst (plugin)",
        "description": "A Particle Illusion emitter burst anchored "
                       "to the alpha-isolated character for impact "
                       "and transformation beats, with a Deep Glow "
                       "finish when installed.",
        "requires": ["particle-illusion"],
        "prefer": {"particle-illusion": ["particleillusion"]},
        "companions": [{"role": "glow finish",
                        "requires": ["deep-glow"],
                        "prefer": {"deep-glow": ["deepglow",
                                                 "glow"]}}],
    },
    "keylight-finish": {
        "name": "Keylight finish (plugin)",
        "description": "A Keylight key with screen-colour "
                       "cleanup for green/blue-screen character "
                       "plates, finished with a Deep Glow pass "
                       "when installed.",
        "requires": ["keylight"],
        "prefer": {"keylight": ["keylight"]},
        "companions": [{"role": "glow finish",
                        "requires": ["deep-glow"],
                        "prefer": {"deep-glow": ["deepglow",
                                                 "glow"]}}],
    },
    "cosmo-skin-finish": {
        "name": "Cosmo skin finish (plugin)",
        "description": "A Magic Bullet Cosmo skin-smoothing "
                       "pass for character close-ups, finished "
                       "with a Deep Glow pass when installed.",
        "requires": ["cosmo"],
        "prefer": {"cosmo": ["cosmo"]},
        "companions": [{"role": "glow finish",
                        "requires": ["deep-glow"],
                        "prefer": {"deep-glow": ["deepglow",
                                                 "glow"]}}],
    },
    "mojo-blockbuster-grade": {
        "name": "Mojo blockbuster grade (plugin)",
        "description": "A Magic Bullet Mojo teal-and-orange "
                       "blockbuster grade for the finished "
                       "composite, finished with a Deep Glow "
                       "pass when installed.",
        "requires": ["mojo"],
        "prefer": {"mojo": ["mojo"]},
        "companions": [{"role": "glow finish",
                        "requires": ["deep-glow"],
                        "prefer": {"deep-glow": ["deepglow",
                                                 "glow"]}}],
    },
    "renoiser-clean-plate": {
        "name": "Renoiser clean plate (plugin)",
        "description": "A Magic Bullet Renoiser denoise pass "
                       "for the finished composite, keeping "
                       "grain character while cleaning noise, "
                       "finished with a Deep Glow pass when "
                       "installed.",
        "requires": ["renoiser"],
        "prefer": {"renoiser": ["renoiser"]},
        "companions": [{"role": "glow finish",
                        "requires": ["deep-glow"],
                        "prefer": {"deep-glow": ["deepglow",
                                                 "glow"]}}],
    },
    "mb-film-stock-grade": {
        "name": "Film stock grade (plugin)",
        "description": "A Magic Bullet Film stock emulation "
                       "pass for the finished composite, "
                       "finished with a Deep Glow pass when "
                       "installed.",
        "requires": ["magic-bullet-film"],
        "prefer": {"magic-bullet-film": ["magicbulletfilm"]},
        "companions": [{"role": "glow finish",
                        "requires": ["deep-glow"],
                        "prefer": {"deep-glow": ["deepglow",
                                                 "glow"]}}],
    },
    "depth-blur": {
        "name": "Depth blur (plugin)",
        "description": "Real depth-of-field blur driven by the AMVFX "
                       "depth pass — background melts, character "
                       "stays sharp.",
        "requires": ["lenscare"],
        "prefer": {"lenscare": ["depthoffield", "lenscare",
                                "frischluft"]},
        "companions": [{"role": "glow finish",
                        "requires": ["deep-glow"],
                        "prefer": {"deep-glow": ["deepglow", "glow"]}}],
    },
}


def _normalise(text):
    return re.sub(r"[^a-z0-9]", "", str(text).lower())


def probe_script():
    """ExtendScript (ES3) for the CEP panel to run in AE. Returns a
    JSON string of every installed effect. ExtendScript has no JSON
    object, so the string is built by hand with escaping."""
    return (
        "(function(){"
        "function esc(s){return String(s).replace(/\\\\/g,'\\\\\\\\')"
        ".replace(/\"/g,'\\\\\"').replace(/[\\u0000-\\u001f]/g,' ');}"
        "var out=[];"
        "for(var i=0;i<app.effects.length;i++){var e=app.effects[i];"
        "out.push('{\\\"displayName\\\":\\\"'+esc(e.displayName)"
        "+'\\\",\\\"category\\\":\\\"'+esc(e.category||'')"
        "+'\\\",\\\"matchName\\\":\\\"'+esc(e.matchName)"
        "+'\\\",\\\"version\\\":\\\"'+esc(e.version||'')+'\\\"}');}"
        "return '['+out.join(',')+']';"
        "})()"
    )


def _clean_name(value):
    """An effect name as AE reported it, or "" — only real
    strings count, stripped. A whitespace-only matchName used to
    pass the truthiness checks and reach the CEP host as
    match_name "   " (a dead Apply, same as the empty one), and
    a non-string (123 in hand-edited JSON) was str()-coerced
    into a matchName AE never reported. A name carrying control
    characters or lone surrogates internally ("Deep\nGlow" from
    hand-edited JSON) normalised to a match and reached the CEP
    host as that literal matchName — a dead Apply, and a
    surrogate crashes UTF-8 writes; such a field is not a name
    AE reported, so it reads as absent (never rewritten into a
    fabricated name)."""
    if not isinstance(value, str):
        return ""
    value = value.strip()
    if any(c < " " or c == "\x7f"
           or "\ud800" <= c <= "\udfff" for c in value):
        return ""
    return value


def detect(effects):
    """Match an app.effects list (list of dicts, as probe_script
    returns once JSON-parsed) against the plugin registry.

    Returns {plugin_id: {name, vendor, detected, effects:[...]}} where
    effects are the real AE-reported entries that matched. Junk
    entries are ignored rather than crashing detection."""
    if not isinstance(effects, (list, tuple)):
        raise ValueError("effects must be the list app.effects returns")
    clean = []
    for e in effects:
        if not isinstance(e, dict):
            continue
        display = _clean_name(e.get("displayName"))
        match = _clean_name(e.get("matchName"))
        if not display and not match:
            continue
        clean.append({"displayName": display, "matchName": match,
                      "category": _clean_name(e.get("category")),
                      "version": _clean_name(e.get("version"))})
    result = {}
    for pid, plugin in PLUGINS.items():
        matched = [e for e in clean
                   if any(p in _normalise(e["displayName"])
                          or p in _normalise(e["matchName"])
                          for p in plugin["patterns"])]
        result[pid] = {"name": plugin["name"], "vendor": plugin["vendor"],
                       "detected": bool(matched), "effects": matched}
    return result


def _validate_detection(detection):
    """Normalise a detection mapping (as detect() returns, possibly
    round-tripped through panel JSON) or refuse it plainly.

    A partial detection (older panel, hand-edited JSON) used to
    crash summary()/preset_availability() with a raw
    AttributeError/KeyError, and summary({}) reported nothing
    missing at all. Missing plugins now read as not detected;
    junk shapes raise ValueError naming the problem."""
    if not isinstance(detection, dict):
        raise ValueError(
            "detection must be the mapping detect() returns")
    clean = {}
    for pid, entry in detection.items():
        if pid not in PLUGINS:
            continue  # from a newer registry; not ours to report
        if not isinstance(entry, dict):
            raise ValueError(
                f"detection[{pid!r}] must be an object")
        effects = entry.get("effects", [])
        if not isinstance(effects, (list, tuple)) or not all(
                isinstance(e, dict) for e in effects):
            raise ValueError(
                f"detection[{pid!r}]['effects'] must be a list "
                "of effect objects")
        # detected is derived from the effects actually reported,
        # never trusted from the mapping: a hand-edited/stale
        # "detected": false beside real effects made summary()
        # list the plugin missing while its presets were
        # available, and "detected": true with no effects claimed
        # a plugin nothing could apply. Nameless effects (neither
        # display nor match name — detect() drops these too) are
        # dropped: they could only produce an empty matchName for
        # the CEP host to add.
        kept = [{"displayName": _clean_name(e.get("displayName")),
                 "matchName": _clean_name(e.get("matchName")),
                 "category": _clean_name(e.get("category")),
                 "version": _clean_name(e.get("version"))}
                for e in effects]
        kept = [e for e in kept
                if e["displayName"] or e["matchName"]]
        clean[pid] = {
            "name": PLUGINS[pid]["name"],
            "vendor": PLUGINS[pid]["vendor"],
            "detected": bool(kept),
            "effects": kept,
        }
    for pid, plugin in PLUGINS.items():
        clean.setdefault(pid, {"name": plugin["name"],
                               "vendor": plugin["vendor"],
                               "detected": False, "effects": []})
    return clean


def _best_from(prefer, pid, detection):
    """The detected effect that actually fits this preset, or None.

    A suite detection alone is not enough: Red Giant detected via a
    Trapcode effect must not unlock "Looks handoff" and then apply
    Trapcode Particular. The preset's preferred name patterns pick
    the right effect out of everything the suite reported; no match
    means this plugin does not satisfy the preset."""
    # An effect with a display name but no matchName (hand-edited
    # or partial panel JSON) cannot be added by the CEP host —
    # picking it handed over match_name "" and a dead Apply.
    # Skip it: the preset reads locked with the detected-but-
    # unfit message instead.
    effects = [e for e in detection.get(pid, {}).get("effects", [])
               if e.get("matchName")]
    if not prefer:
        return effects[0] if effects else None
    best, best_score = None, 0
    for eff in effects:
        hay = _normalise(eff.get("displayName", "")) + "|" + \
            _normalise(eff.get("matchName", ""))
        for i, pat in enumerate(prefer):
            if pat in hay:
                score = len(prefer) - i
                if score > best_score:
                    best, best_score = eff, score
                break
    return best


def _best_effect(preset_id, pid, detection):
    return _best_from(
        UNLOCKED_PRESETS[preset_id].get("prefer", {}).get(pid, []),
        pid, detection)


def _stack_steps(preset_id, detection):
    """Ordered effect-stack steps for an available preset: the
    primary effect plus each companion whose plugin is detected
    with a fitting effect. A companion that would re-add the exact
    effect already in the stack is skipped (Deep Glow alone
    unlocking Character aura must not stack Deep Glow on itself)."""
    preset = UNLOCKED_PRESETS[preset_id]
    have = [pid for pid in preset["requires"]
            if _best_effect(preset_id, pid, detection) is not None]
    if not have:
        return []
    steps, seen = [], set()

    def add(role, pid, eff, optional):
        if eff["matchName"] in seen:
            return
        seen.add(eff["matchName"])
        steps.append({"role": role, "plugin": pid,
                      "plugin_name": PLUGINS[pid]["name"],
                      "match_name": eff["matchName"],
                      "display_name": eff["displayName"],
                      "optional": optional})

    add("primary", have[0], _best_effect(preset_id, have[0], detection),
        False)
    for comp in preset.get("companions", []):
        for pid in comp["requires"]:
            eff = _best_from(comp.get("prefer", {}).get(pid, []), pid,
                             detection)
            if eff is not None and eff["matchName"] not in seen:
                add(comp["role"], pid, eff, True)
                break
    return steps


def preset_availability(detection):
    """For every unlockable preset: available or not, and if not,
    exactly which plugin(s) would unlock it (shown in the UI instead
    of a dead button)."""
    detection = _validate_detection(detection)
    out = {}
    for preset_id, preset in UNLOCKED_PRESETS.items():
        have = [pid for pid in preset["requires"]
                if _best_effect(preset_id, pid, detection) is not None]
        steps = _stack_steps(preset_id, detection)
        apply = None
        if steps:
            apply = {k: steps[0][k] for k in
                     ("plugin", "plugin_name", "match_name",
                      "display_name")}
        detected_but_unfit = [pid for pid in preset["requires"]
                              if detection.get(pid, {}).get("detected")
                              and pid not in have]
        out[preset_id] = {
            "name": preset["name"],
            "description": preset["description"],
            "available": bool(have),
            "via": have,
            "requires": list(preset["requires"]),
            "apply": apply,
            "steps": steps,
            "needs_message": "" if have else (
                ("Detected " + ", ".join(
                    PLUGINS[pid]["name"] for pid in detected_but_unfit)
                 + " but no effect that fits this preset was reported — "
                 if detected_but_unfit else "")
                + "Needs " + " or ".join(
                    f"{PLUGINS[pid]['name']} ({PLUGINS[pid]['vendor']})"
                    for pid in preset["requires"]) + " installed in "
                "After Effects."),
        }
    return out


def summary(detection):
    """Compact report for the panel/CLI: detected plugins + which
    extra presets they unlock."""
    detection = _validate_detection(detection)
    presets = preset_availability(detection)
    return {
        "detected": [pid for pid in PLUGINS
                     if detection[pid]["detected"]],
        "missing": [pid for pid in PLUGINS
                    if not detection[pid]["detected"]],
        "presets_available": [pid for pid, p in presets.items()
                              if p["available"]],
        "presets_locked": {pid: p["needs_message"]
                           for pid, p in presets.items()
                           if not p["available"]},
    }


def effect_stack(preset_id, detection):
    """Plan for applying an unlocked preset in AE as an effect
    stack: which detected
    plugin satisfies it and the real AE-reported matchName the CEP
    host adds to the selected layer. Raises ValueError naming the
    needed plugin(s) when locked, so no surface can offer a dead
    Apply button. Only the effect itself is added — AMVFX never
    guesses third-party parameter indices, which differ per plugin
    version; the user tunes the effect in AE."""
    if preset_id not in UNLOCKED_PRESETS:
        raise ValueError(f"unknown plugin preset: {preset_id!r} "
                         f"(known: {', '.join(sorted(UNLOCKED_PRESETS))})")
    avail = preset_availability(detection)[preset_id]
    if not avail["available"]:
        raise ValueError(avail["needs_message"])
    steps = avail["steps"]
    first = steps[0]
    return {"preset": preset_id, "name": avail["name"],
            "plugin": first["plugin"],
            "plugin_name": first["plugin_name"],
            "match_name": first["match_name"],
            "display_name": first["display_name"],
            "steps": steps}
