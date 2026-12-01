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
```

Every job writes `out/manifest.json` recording which model — or which
deterministic derivation — produced each pass, so results are auditable.

What a lite job produces — one real run on `examples/test_portrait.jpg`
(a concert shot), cycled as an animation and as a contact sheet:

![AMVFX lite passes: source, alpha, depth, normal, AO](docs/images/quickstart-passes.gif)

![Contact sheet of the same five passes](docs/images/quickstart-passes.png)

Alpha isolates the crowd from the stage, depth puts the crowd near and
the stage far, and the normal + AO passes are derived from that depth —
the same five passes the Blender add-on and the AE panels consume.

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
Alpha, and Depth into a Displacement node — with an optional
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
the key while the rim stays on the key side, and a **practical lamp
standing on the ground plane in front of the plate** — a lamp the
camera can see, with a warm Point light inside its shade (about an
800 lm LED bulb) — so the backdrop wash has a visible source in
frame, plus **Animate Practical Lamp on Arc**, which drives the lamp
along a floor arc of its own with the wash (Follow Path,
curve-follow off, no aim — the Point light is omnidirectional)
over a chosen frame range, so the visible source travels with the
light it motivates, and the lights, the
camera and the subject all play in the same timeline.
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
