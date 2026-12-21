---
title: AMVFX
emoji: 🎬
colorFrom: purple
colorTo: blue
sdk: gradio
app_file: app.py
pinned: false
license: mit
---

# AMVFX — Open-Source VFX Passes Generator

**Turn any image or video into a rotoscoped, relightable 2.5D VFX asset.**

AMVFX is a free, open-source alternative to Beeble's VFX Pass Generator
(SwitchLight 3.0). It composes published open-source models from Hugging
Face and GitHub into one pipeline that generates the same pass set:

| Pass | What it is |
|---|---|
| **Alpha** | Foreground matte for background replacement |
| **Depth** | Normalized depth map for compositing & 3D integration |
| **Normal** | Surface normals (OpenGL convention) for relighting |
| **Base Color** | Diffuse albedo with lighting removed |
| **Roughness** | Surface roughness for PBR materials |
| **Metallic** | Metallic surface properties |
| **Specular** | Specular F0, derived the standard PBR way: `mix(0.04, basecolor, metallic)` |
| **AO** | Bonus ambient-occlusion approximation from depth |

Outputs match the pro workflow: **PNG sequence per pass**, **MP4 per
pass**, and **16-bit multi-layer EXR** per frame using the same layer
names (`Source`, `Alpha`, `Normal`, `Basecolor`, `Depth`, `Roughness`,
`Metallic`, `Specular`) — ready for Blender, Unreal, Nuke and After
Effects. A Blender loader script is included in `blender/`.

> AMVFX is an independent clean-room project. It uses no Beeble code,
> weights or assets — only open models (see [MODELS.md](MODELS.md) for
> the full stack and license table) orchestrated by original MIT code.

## Two profiles

- **lite** — CPU-friendly ONNX models, no torch. Depth Anything V2 Small
  (Apache-2.0) for depth, BiRefNet (MIT) for alpha, normals + AO derived
  from depth. Runs in this Space and on a laptop.
- **gpu** — adds Marigold diffusion models for base color / roughness /
  metallic and model normals, completing the full 7-pass set. Needs a
  GPU for practical speeds (works on CPU, slowly).

## Install (app + models + add-ons)

The installer sets up the app, a private Python environment and the
local models, and — each behind its own checkbox — drops the **Blender
add-on** into every detected Blender version's addons folder
(auto-enabled) and the **After Effects panel / CEP extension** into
After Effects:

```bash
installer/install.bat        # Windows
./installer/install.sh       # macOS / Linux
```

Checkbox window with a display, prompts in a terminal, or scripted:
`python installer/install.py --yes`. Details: [installer/README.md](installer/README.md).

**Standalone executables:** GitHub Releases carry `AMVFX-Installer`
builds for Windows (`.exe`), macOS and Linux — the same installer,
frozen with PyInstaller, payload included (the machine still needs
Python 3.10+ for the app's environment step). They're built by the
**Release installers** workflow (`.github/workflows/release.yml`):
push a `v*` tag or run it from the Actions tab. Builds are unsigned —
see the workflow/README notes on SmartScreen/Gatekeeper prompts.

**Updating:** once installed, don't reinstall for new versions — open
the app's **Updates** panel, check, and update in place (venv, models
and settings are kept). The installer can also add a **Desktop
shortcut** that opens the app. Daily improvements land on GitHub from
the backlog in [docs/ROADMAP.md](docs/ROADMAP.md), which also parks
bigger tool ideas (rotobrush, matte refinement, ...) as
consideration-only.

## Quick start (CLI)

```bash
pip install -r requirements-lite.txt        # CPU
# or: pip install -r requirements.txt       # full / GPU profile

python -m amvfx footage.mp4 -o out/ --profile lite
python -m amvfx still.jpg  -o out/ --profile gpu \
    --passes source,alpha,depth,normal,basecolor,roughness,metallic,specular
# green/blue-screen footage: classic chroma key instead of the AI matte
python -m amvfx greenscreen.mp4 -o out/ --alpha-backend chroma --key-color green
# RGBA still: its embedded alpha passes through as the alpha pass
# (--alpha-source auto, the default, does this whenever a still
# carries a non-opaque matte; model/chroma force those instead)
python -m amvfx cutout.png -o out/ --alpha-source input
```

Every job writes `out/manifest.json` recording which model — or which
deterministic derivation — produced each pass, so results are auditable.
It also writes `out/contact_sheet.png`, a pass-monitor sheet (every pass
× up to 3 keyframes, missing/empty passes named in the manifest's
`contact_sheet` report), and records hard scene cuts top-level as
`scene_cuts` (alpha temporal smoothing resets at exactly those frames).

Measure this machine honestly (fixed synthetic clip, cached models
only — never downloads; derived stand-ins are labelled
uncalibrated/no model), and see what AMVFX holds on disk (read-only):

```bash
python -m amvfx benchmark            # per-stage sec/fps + settings,
                                     # ONNX provider + precision
                                     # (--onnx-provider directml
                                     # --onnx-fp16 to measure FP16;
                                     # no speedup is claimed)
python -m amvfx workspace-report     # cache size, orphans, missing jobs
python -m amvfx system-check         # chosen ONNX provider (+ any
                                     # preference/FP16 fallback named),
                                     # driver,
                                     # per-pass models, lite/gpu x
                                     # speed-profile ready/needs-X
                                     # verdicts (exit 1 on warnings)
python -m amvfx diagnostics          # opt-in bug-report bundle JSON:
                                     # version, system check, settings,
                                     # recent job summaries, host sync
                                     # status — no footage/frames,
                                     # paths as basenames, no secrets
python -m amvfx model-licences       # every catalog model's weights
                                     # licence + commercial class +
                                     # wired state (also shipped as
                                     # docs/MODEL_LICENCES.md)
```

What a lite job produces — one real run on `examples/test_portrait.jpg`
(a concert shot), cycled as an animation and as a contact sheet:

![AMVFX lite passes: source, alpha, depth, normal, AO](docs/images/quickstart-passes.gif)

![Contact sheet of the same five passes](docs/images/quickstart-passes.png)

Alpha isolates the crowd from the stage, depth puts the crowd near and
the stage far, and the normal + AO passes are derived from that depth —
the same five passes the Blender add-on and the AE panels consume.

## Desktop app (Electron)

AMVFX is a real installed application, not a browser tab: a
navigation-pane window (Home, Generate Passes, Anime Relight,
Stage & Looks, Color Correction, Presets, Models, Extensions,
Updates, Customize — vertical pane or horizontal tabs) with
themes, accent colours (live-previewed in Customize before they
apply), animations and your own hero edit clip. Home is a
dashboard: quick actions to Generate / Relight / Color Correction
/ Stage, your recent jobs (open straight into Relight or Color
Correction), and system-status cards (engine, models, FFmpeg,
device, extensions, presets) that link to the section that fixes
each one; a first run shows the three steps to a relit scene. Host extensions cover After Effects (ScriptUI +
CEP), Blender, DaVinci Resolve and Fusion/Nuke EXR, and you can add
your own via `~/.amvfx/extensions/*.json`. Auto-updates run on a
schedule with notification + cancellable countdown; updates and the
installer GUI replace only the app and extensions — models, venv,
settings, customization and custom presets are preserved, and a
model is removed only when a release replaces/retires it, with
notice first. See `desktop/README.md`.

Generate is card-driven: toggle the nine passes (schematic
thumbnails, descriptions, Lite/GPU pills; an explicit selection
persists, profile defaults stay defaults), compare the four speed
profiles visually (relative work index, then preflight time
estimates for your clip), and read a preflight checklist
(input/passes/output/disk/device/FFmpeg) before generating.
Relight Studio handles are labelled per light with a synced
selected-light inspector and toolbar chip, looks filter by
category/search, the timeline zooms to 12× with an adaptive
ruler, and scopes carry labelled graticules. Stage previews the
character and plate you picked (image or job frame) and compares
Composite / Before (plate) / Split / Shadow.

## Color Correction — layer-chain grading (effects v2)

The **Color Correction** tab is a Magic Bullet Looks-style studio:
a Looks browser (stack presets + AMV Looks, thumbnails rendered on
your own frame), a before/after/split preview with scopes
(histogram, waveform, parade, vectorscope), a Tools grid, a typed
inspector, and a bottom **layer chain** you build by clicking or
dragging tools in — as cards or as a left-to-right **node graph**
(click to select, drag to reorder). **Grab still** saves graded
(or relit) frames to a gallery stills library you can
wipe-compare against the live preview; scopes run single, 2-up
or 4-up with clipping indicators and a skin-tone line. Preview
quality is Proxy 480 / Balanced 960 / Full in both studios
(preview only — renders stay full-resolution), a render work
area (I/O in/out points) renders just that frame range with
original frame numbers, snapshots can split-screen against the
live chain (A vs B, swap included), and Relight lights orbit
on a 3D-ish gizmo pad (front/right/back, hollow = behind). Effects v2 merged the old single-slider entries
into **62 compound effects with 342 grouped, typed settings**,
each tagged with an MBL stage (Subject / Matte / Lens / Camera /
Post). Every layer has bypass, strength, one of 15 blend modes, a
target (frame / subject / background) and a lock; duplicates are
meaningful, saved stacks from older versions migrate through
legacy aliases, and the stack saves into the job folder
(`effects_stack.json`). **Render / Export** grades every frame of
the job pass-aware to an image sequence (`<job>/color/`) or video
(`<job>/color.mp4`) with atomic publish. Two pass-chain-only
effects are honestly refused in a colour stack, with the reason
shown. The After Effects CEP panel's Color tab can apply a saved
stack or stack preset to the active comp as an adjustment layer
(record-only sliders plus mapped built-in effects, with notes for
anything not translated). Production tools: Lift/Gamma/Gain/
Offset colour wheels (puck + master slider, synced with the
numeric params), RGB/R/G/B and hue-vs curve editors with
draggable points, a qualifier eyedropper + show-mask toggle,
undo/redo with chain snapshots (compare/restore), and
categorised starter looks (Anime Clean, Neon Night, Sunset
Film, Horror, Mono Ink…) thumbnailed on your frame.

Keyboard: `?` opens the shortcut help anywhere; `Ctrl+Tab` /
`Alt+1`–`9` switch sections; `/` focuses the section search. In
Color Correction hold `\` to peek at the before frame, `B`
bypasses the selected layer, `Ctrl+D` duplicates, `Delete`
removes, `Alt+←/→` moves it, `←/→` selects in the chain,
`Ctrl+S` saves the stack and `Ctrl+E` renders/exports. Shortcuts
pause while you type in a field. Full guide: [docs/COLOR_CORRECTION.md](docs/COLOR_CORRECTION.md).

## Anime Relight — all passes, not depth alone

Depth-map relighting (the workflow AMV tutorials show with tools like
AvoidAEP Studio's Relight) uses one pass. AMVFX shades with **every**
pass it generates (`amvfx/relight.py`, pure numpy):

- **depth** → 2.5D position per pixel: point-light falloff, depth fog,
  screen-space cast shadows
- **normal** → wrapped diffuse + cel/toon banding (anime terminator),
  GGX specular, fresnel rim
- **basecolor** → the albedo that actually gets lit
- **roughness / metallic / specular** → GGX lobe width, diffuse/specular
  energy split, Schlick F0 (shiny hair vs matte cloth)
- **ao** → crease grounding; **alpha** → relight the subject, keep the
  background plate; **source** → dark line art stays dark

```bash
python -m amvfx relight out/ --preset-previews  # every preset on YOUR clip frame 1
python -m amvfx relight out/ --preset sunset
python -m amvfx relight out/ --preset neon_night --set key.azimuth=290 --set cel_steps=3
# settings exported by the app / AE panel:
python -m amvfx relight out/ --settings out/relight_settings.json
```

Light types: point / spot (cone) / rim, each draggable by x/y offset
plus azimuth/elevation/depth. Style: **Anime** (cel bands + line-art
protection) or **Realistic** (smooth), Look contrast + glow, and depth
cleanup Levels (black/white/gamma) — matching the tabs in the
reference workflow, on top of the full pass set. Presets: Studio
Anime, Sunset, Neon Night, Moonlight, Horror Red,
Golden Hour. Key/fill/rim/back lights each have azimuth, elevation
(negative = under-light), distance, falloff radius, colour, intensity
and wrap; global controls cover ambient, exposure, cel steps/softness,
normal/specular/roughness/metallic/AO/rim/shadow/fog/line-art. Output:
`relit/frame_%04d.png` (+ `relit.mp4`) and `relight_settings.json`
recording exactly which passes were used vs derived — a lite job still
relights (missing PBR passes degrade with provenance), a gpu job gets
the full treatment. The preset picker renders every preset on **your own clip's** first
frame (app gallery + AE panels), so thumbnails preview exactly how
this clip will look - no stock example images. The same settings live
in the web app's **Anime Relight** panel and in both After Effects panels (build a relight comp
with a controls null, or render + import the relit sequence).

## Web app

`app.py` is a Gradio app (this repo doubles as a Hugging Face Space):
upload an image or short clip, pick a profile and passes, download a ZIP
with all sequences, MP4s and EXRs.

## After Effects — `AE/`

Run AMVFX from inside After Effects: a dockable **ScriptUI panel**
(`AE/AMVFX_Panel.jsx`) that generates passes with your local install and
builds a stacked comp from them, plus a full **CEP extension** source
(`AE/cep-extension/`) ready to be signed into a `.zxp`. See
[AE/README.md](AE/README.md) — including why a compiled `.aex` (native
C++ SDK plug-in) is a different deliverable than a script/plugin panel.

## Blender — `Blender Export/`

An installable **Blender add-on** (`Blender Export/amvfx_blender_export/` —
zip it with `Blender Export/build_zip.py` for a one-file install; the
zip itself is not in git): point it at a job folder and it builds a plate whose `AMVFX_PBR` node
group wires every pass into the right Principled sockets — Base Color
(×AO), Roughness, Metallic, Specular, Normal via a Normal Map node,
Alpha, and Depth into a Displacement node (the relit pass, when
present, lands on the group's Relit output; import follows the
manifest's declared mode/format/file exclusively, missing declared
passes are named, and building sets the scene fps + frame range
from the manifest; the panel header shows job/present/missing
passes/fps up front and **Build Everything** builds plate, camera,
ground, the five-light rig, both lamps and the EXR compositor in
one validated click) — with an optional
**Z-Displacement (Z-Depth)** checkbox plus matching Strength/Midlevel
controls on the group node itself. The **Scene Planning** box in the
same panel adds a camera matched to the plate, a ground plane at the
plate's bottom edge, a **depth-layer stage** that splits the plate
into depth bands on separate planes for 2.5D parallax previews, a
**key light with a direction arrow** (azimuth/elevation, classic
three-point defaults) for planning light direction, and a **fill
light with its own cooler arrow** (opposite side, half the key's
strength, the 2:1 key:fill ratio) — the second half of the
three-point rig — and a **motion
path** (dolly-in / arc / truck as a curve with empties aimed at the
plate) for planning camera moves — plus **Animate Camera on Path**,
which drives the camera along that path (Follow Path + Locked Track
aim, keyframed Evaluation Time) over a chosen frame range, and a
**subject path** (walk / rise / circle in the plate plane, markers
facing the direction of travel) for planning the subject's move
against the camera's — plus **Animate Subject on Path**, which drives
marker 00 along that path (Follow Path with Follow Curve, keyframed
Evaluation Time) over a chosen frame range while the other markers
stay as blocking reference — plus **Animate Key Light on Arc**, which
sweeps the key light across the subject on its own arc (Follow Path +
Damped Track aim at the plate, keyframed Evaluation Time) over a
chosen frame range, and **Animate Fill Light on Arc**, which sweeps
the fill light across the subject on its own arc the other way
(Follow Path + Damped Track aim at the plate, keyframed Evaluation
Time) over a chosen frame range, so the two lights move against each
other and the key-to-fill ratio travels during the shot, and a
**back/rim light behind the subject with its own warm arrow**
(back-left, above head height, half the key's strength) — the third
light of the three-point rig — plus **Animate Rim Light on Arc**,
which sweeps the rim light across the subject on its own arc the
same way as the key (Follow Path + Damped Track aim at the plate,
keyframed Evaluation Time) over a chosen frame range, so the edge
light stays on the key side while the fill moves against both, and a
**background light low in front of the plate with its own green arrow**
(centred, near floor level, a third of the key's strength) — the fourth
light of the four-point rig, a wash aimed at the backdrop behind the
subject — plus **Animate Background Light on Arc**, which sweeps the
wash across the backdrop on its own arc the other way to the key
(Follow Path + Damped Track aim at the plate, keyframed Evaluation
Time) over a chosen frame range, so the backdrop wash travels against
the key while the rim stays on the key side, and a **second background
wash low behind the plate with its own magenta arrow** (the other side
of the stage, the same strength as the first wash) — the backdrop's
second head, a back wash — plus **Animate Second Background Wash on
Arc**, which sweeps the back wash across the backdrop on its own arc
the other way to the first wash (Follow Path + Damped Track aim at the
plate, keyframed Evaluation Time) over a chosen frame range, so the
two washes cross each other while the key and the back wash move the
same way, and each wash can take a **gel colour from the panel** — the
Sun and its direction arrow taking the same gel, so the colour-split
background is planned, not fixed (green on the first wash and magenta
on the second by default), and the key, fill and rim lights take
**gels the same way** — the Sun and its direction arrow taking the
same gel, so the warm-key / cool-fill split is planned, not fixed
(pale warm on the key, pale cool on the fill and orange on the rim by
default, the key's gel kept light so skin tones stay believable) —
and the whole rig can be set from one of three **named lighting
presets** in the panel, Interview / Music video / Noir, one click
setting all five lights' azimuth, elevation, strength and gel —
and both practical lamps' gel and strength too, Interview keeping
tungsten + tungsten, Music video taking them warm + saturated,
Noir dropping them to a dim warm bulb, so a preset that sets a
look sets the whole look (the Interview preset is the rig's
default look, named; Music video turns the gels and the rim up;
Noir is low-key 15:1), and a **practical lamp
standing on the ground plane in front of the plate** — a lamp the
camera can see, with a warm Point light inside its shade (about an
800 lm LED bulb) — so the backdrop wash has a visible source in
frame, plus **Animate Practical Lamp on Arc**, which drives the lamp
along a floor arc of its own with the wash (Follow Path,
curve-follow off, no aim — the Point light is omnidirectional)
over a chosen frame range, so the visible source travels with the
light it motivates, and a **second practical lamp standing on the
ground plane behind the plate** — the same lamp, built twice, with
a warm Point light inside its shade — so the back wash has a
visible source in frame too, and the two lamps straddle the plate
the way the two washes straddle the backdrop, plus **Animate Second
Practical Lamp on Arc**, which drives the second lamp along a floor
arc of its own with the back wash — right-to-left with the key and
against the first lamp, so the two lamps cross while the visible
sources travel with the lights they motivate, and each practical
lamp can take a **gel colour from the panel** — the bulb and its
Point light taking the same gel, warm tungsten (~2700 K) by default,
so the two lamps can sit at opposite colour temperatures (tungsten +
cool is the recommended pair) — and a **rig master dimmer** rides
the whole rig's exposure from one slider (all five Suns and both
lamps scaled together, ratios preserved, 1.0 as built, 0 blackout,
2.0 one stop up; presets never touch it) — and the lights, the camera and the
subject all play in the same timeline.
Rebuilding a motion or subject path while the
camera or marker 00 is animated on it now keeps the move (the
constraint is re-pointed at the new curve and the curve re-keyed),
instead of stranding it on a deleted path, and re-adding the key
light or the camera after animating it now clears the stale path
animation first, so the static placement lands back at the panel
position instead of being offset off the curve. See
[Blender Export/README.md](Blender%20Export/README.md). The original
one-shot script remains at `blender/amvfx_loader.py`.

## How it compares to Beeble

See [docs/COMPARISON.md](docs/COMPARISON.md) for an honest feature and
gap table — including where Beeble is still ahead (video-native temporal
models, 4K/1-hour throughput, its 3D Relight editor) and the roadmap to
close those gaps with Video Depth Anything, NormalCrafter, MatAnyone 2
and NVIDIA's open Cosmos DiffusionRenderer.

## Tests

```bash
python -m pytest tests/          # full suite (geometry, updater, installer,
                                 # history, preview, trim, keying, app, smoke)
python tests/test_geometry.py    # one file, standalone
```

## License

AMVFX code: MIT (see `LICENSE`). Model weights keep their own licenses —
Apache-2.0, MIT and CreativeML Open RAIL++-M are all in the stack; check
[MODELS.md](MODELS.md) before commercial use.
