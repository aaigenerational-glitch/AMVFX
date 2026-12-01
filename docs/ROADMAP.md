# AMVFX Roadmap

How updates flow: since 2026-11-16 (John's direction) the daily
update job ships a **bundle, not a single item** - one anchor item
plus several smaller improvements in the same run, together with a
research pass and extra checks (see "Daily bundle rule" below).
Each bundle is implemented in reviewable increments, tested, given
a version bump, and pushed to GitHub; installed apps pick the
change up from their **Updates** panel, no reinstall.

The north star: AMVFX should become an **essential tool for AMV
editors** - fast, trustworthy VFX passes, a smooth AE/Blender
round-trip, and scene-planning help (camera, lighting, motion)
around the edit, not just a pass generator.

Two pools to pick from:

- **Approved backlog** - the priority queue, worked top-down.
- **Ideas pool** - bigger tools and directions kept in mind as
  references. Since 2026-11-16 the daily job **may also choose from
  this pool at its own discretion**; nothing here needs John's
  explicit say-so anymore. An item that takes longer than a day is
  fine too - it just ships as **WIP** until finished (protocol
  below).

## WIP protocol (multi-day items)

When the daily job takes on something that cannot finish in one
run, it is welcome to - under these rules:

1. The item is marked **WIP (started <date>)** here in the roadmap
   and stays the job's **anchor item** until it is done or
   abandoned; each daily run continues it first - but the rest of
   that day's bundle (smaller finished items, research, checks)
   still ships around it, so a long WIP never freezes all other
   progress.
2. User-facing surfaces carry the notice with them: a "WIP -
   experimental, may not work yet" label in the app/panel, WIP
   comments in the code, and WIP stated plainly in the day's report
   and commit message.
3. A WIP feature must never break the existing app: if it cannot
   run yet, it ships disabled by default or clearly gated, and the
   full test suite still passes.
4. When it is finished and verified, the WIP labels come off and
   the item moves to **Done**.

## Daily bundle rule (John, 2026-11-16)

Each daily run aims for a **release bundle**, in this shape:

1. **Anchor item** - the top backlog item, the continuing WIP, or
   one ideas-pool pick (the day's main feature or fix).
2. **Supporting items** - several smaller finished improvements in
   the same run, spread across the app on purpose: a bug fix, a
   UI/UX polish, an AE or Blender integration improvement, a
   performance tweak, a test or docs improvement. Aim for roughly
   **3-6 shipped pieces total** when the work supports it; quality
   and passing tests beat hitting a count.
3. **Research pass** - check official docs/release notes (Blender,
   After Effects/CEP, Gradio, the models in MODELS.md), license
   pages for any candidate model, and how AMV editors actually
   work (camera moves, lighting setups, popular AE/Blender
   workflows). Cross-check claims against at least two sources and
   flag anything unsupported. Findings land here in the roadmap
   (new backlog/ideas entries with a one-line verdict) - research
   that changes nothing is still reported in one line.
4. **Checks** - the full test suite plus the import check, and
   targeted verification for whatever was touched (node --check
   for ExtendScript, the headless Blender test for the add-on,
   installer dry-run for installer changes). Each bundle piece is
   its own increment: if one piece fails its checks and cannot be
   fixed in the run, drop or revert **that piece** and ship the
   rest - never ship a failing piece to make the bundle look
   bigger, and never let one bad piece sink the whole day.
5. **Report** - grouped: shipped pieces, research findings,
   checks run, WIP state, next bundle's likely anchor.

## Approved backlog (daily updates work from here first)

1. **Integrations polish (standing)** - regularly review the Blender
   add-on and the AE panels for visual and UI improvements: layout,
   labels, icons, grouping, sensible defaults. Small, shippable steps.
2. **Bug-fix sweep: paths with spaces** - audit installer, updater,
   launcher and both add-ons for unquoted paths; fix and add tests.
   (Partial 2026-11-18, v0.4.0: audit found all subprocess calls are
   already list-form; fixed the two real gaps - PowerShell single-quote
   escaping in the installer shortcut, quote-stripping in both JSX
   generate commands - plus a unit test. Re-audit 2026-11-19, v0.5.0:
   clean - every subprocess call is still list-form (ffmpeg encode,
   NormalCrafter shell-out, launcher, installer pip/venv/Blender/
   defaults/PowerShell), both JSX panels still use q() quoting, and
   updater.py / blender/amvfx_loader.py make no subprocess calls at
   all. Item DONE.)
3. **Docs: quickstart GIF/screenshots** for the README and Pages site.
   (DONE 2026-11-20, v0.6.0: a real lite run on
   `examples/test_portrait.jpg` — 5 passes at 640x640 — produced a
   labelled animated GIF cycling source/alpha/depth/normal/AO plus a
   contact-sheet PNG, both in `docs/images/`, and a "Quick start" visual
   section in the README with a chroma-key CLI example. The example
   image is a concert shot, not a portrait — the passes still read
   cleanly, so it stays.)
4. **Tests: pipeline smoke test** - a 2-frame synthetic video through
   the lite profile in CI-style local runs. (DONE 2026-11-19, v0.5.0:
   tests/test_smoke.py runs pipeline.run end-to-end on real cached
   ONNX models and asserts the manifest, PNGs, per-pass MP4s and
   sane pass values. Note: it needs ~3.3 GB free - BiRefNet 512 peaks
   there - and was OOM-killed twice on a busy shared VM before
   passing; single-threaded ORT via OMP_NUM_THREADS=1 in the test.
   A dead end on the way: ORT_ENABLE_BASIC graph optimisation
   measured no better than the default level on the 512 model, so
   backends.py is unchanged.)

## Ideas pool (references the daily job may draw from)

| Tool / direction | What it would do | Candidate open tech | Notes |
|---|---|---|---|
| Rotobrush-style propagation | Paint a mask on one frame, propagate it through the shot | SAM 2 / SAM 3 video segmentation | License VERIFIED 2026-11-18: SAM 2.1 code + checkpoints are Apache-2.0 (Meta paper, PyPI LICENSE) — license-clear. SAM 3 is a separate gated Meta licence — do NOT use. GPU-heavy; needs an interactive UI, not just a pass |
| Video matte refinement | Cleaner, temporally stable alpha for hair/edges | MatAnyone 2 | License VERIFIED 2026-11-18: NTU S-Lab License 1.0 — non-commercial free, commercial use needs author permission (Beeble licenses it directly). NOT a default/commercial-safe backend; research-only, opt-in non-commercial experiment at most |
| Per-object passes | Cryptomatte-style object ID pass + per-object normals | SAM 2 masks + existing passes | Offered 2026-10-30 as a separate build |
| Chroma keyer | Green/blue-screen keying pass as an alpha alternative | Classic keying math (no model) | DONE 2026-11-20 (v0.6.0): `amvfx/keying.py` — RGB-distance key + smoothstep feather ramp + despill (G' = min(G, max(R,B)), weighted by 1-alpha so opaque pixels keep their colour), wired as `--alpha-backend chroma` (+ `--key-color/--key-similarity/--key-smoothness`), Gradio alpha-source radio, `tests/test_keying.py`; verified end-to-end on a synthetic green-screen frame (bg alpha 0, subject 255). Method cross-checked 2026-11-20 against two independent write-ups (nrtechstudio, vectree) — they agree on the distance, ramp and despill formulas |
| Object removal / inpainting | Erase a masked object across frames | ProPainter, LaMa | GPU-heavy; big quality variance |
| Upscaling | 2x/4x pass upscaling for delivery | Real-ESRGAN, SeedVR2 | License + VRAM check needed |
| Sharpening | Detail enhancement pass/tool for soft plates | OpenCV unsharp / Real-ESRGAN-lite | Pairs with upscaling; keep it a tool, not a default |
| Denoising | Clean plates for VFX work | Restormer / NAFNet | Extra pass type, moderate cost |
| Temporal depth smoothing | Flicker-free depth on video | Video Depth Anything | Replaces per-frame depth; evaluate vs current |
| In-app relight preview | Drag-a-light preview using the passes | Three.js / custom shader on the passes | The "3D Relight" story Beeble leads with; UI-sized job |
| AE graph tooling | In-depth graph/easing editor inside the AE integration (Flow-style: curve presets, easing library applied to keyframes) | ExtendScript keyframe APIs + CEP UI | Lives in the AE panel, not the pass pipeline; Flow is the reference UX |
| Motion vectors pass | Optical-flow MVs for post motion blur | RAFT flow | Useful in Nuke/AE; niche audience |
| Frame interpolation | Slow-motion / fps conversion of passes | RIFE | Must interpolate all passes consistently |
| Face / body tracking | Landmarks + segmentation for characters | MediaPipe | Different audience (VTuber/mocap); scope risk |
| Camera rig + scene blocking | A camera matched to the plate (aspect, focal feel, horizon, ground plane) with position/rotation controls, so editors can plan moves against the shot | Depth + plate metadata; Blender camera tools | Stepping stone toward the diorama vision below; bounded pieces only. First stone SHIPPED 2026-11-18 (v0.4.0): camera-from-plate in the Blender add-on (background image + render res + framing). Second stone SHIPPED 2026-11-19 (v0.5.0): ground plane (AMVFX_Ground, plate-width, depth prop, dark rough material, "Scene Planning" panel box). Third stone SHIPPED 2026-11-20 (v0.6.0): depth-layer stage (AMVFX_Layer_00..N, source masked per depth band with soft Map Range ramps, Z-spaced, distance-ratio rescale to hold framing). Fourth stone SHIPPED 2026-11-21 (v0.7.0): light-direction overlay (AMVFX_KeyLight Sun + AMVFX_LightArrow cone, azimuth/elevation/strength panel props, classic three-point defaults 315°/45°; pure math in `amvfx/lighting.py` + `tests/test_lighting.py`, headless test extended). Fifth stone SHIPPED 2026-11-22 (v0.8.0): motion-path overlay (AMVFX_MotionPath curve + AMVFX_Path_NN empties, dolly-in / arc / truck, all aimed at the plate; pure math in `amvfx/motion_path.py` + `tests/test_motion_path.py`, headless test extended). Sixth stone SHIPPED 2026-11-23 (v0.9.0): animate the camera along the path (Follow Path constraint + Locked Track aim at the plate centre + keyframed Evaluation Time, LINEAR, 48 frames from frame 1 by default; pure math in `amvfx/path_animation.py` + `tests/test_path_animation.py`, headless test extended). Seventh stone SHIPPED 2026-11-24 (v0.10.0): subject path (AMVFX_SubjectPath curve + AMVFX_Subject_NN markers in the plate plane, walk / rise / circle, each marker facing its direction of travel; pure math in `amvfx/subject_path.py` + `tests/test_subject_path.py`, headless test extended). Eighth stone SHIPPED 2026-11-25 (v0.11.0): animate the subject along its path (marker `AMVFX_Subject_00` driven along AMVFX_SubjectPath with Follow Path, curve-follow ON so its Y axis rides the travel direction, Evaluation Time keyframed 0 -> frames LINEAR; pure math in `amvfx/subject_animation.py` + `tests/test_subject_animation.py`, headless test extended). Ninth stone SHIPPED 2026-11-26 (v0.12.0): animate the key light along an arc (AMVFX_LightPath curve + AMVFX_LightArc_NN empties, Follow Path curve-follow off + Damped Track -Z aim at the plate centre — Damped Track, not Locked Track, because the arc leaves the y=0 plane — Evaluation Time keyframed 0 -> frames LINEAR, 60° sweep centred on the panel azimuth at the panel elevation by default; pure math in `amvfx/light_animation.py` + `tests/test_light_animation.py`, headless test extended). Tenth stone SHIPPED 2026-11-27 (v0.13.0): a fill light on its own arc (AMVFX_FillLight Sun + cool-blue AMVFX_FillArrow cone, az 45° / el 30° / strength 1.5 — half the key, the 2:1 key:fill ratio — arc sweeps left-to-right against the key's right-to-left, so the ratio travels during the shot; pure math in `amvfx/fill_animation.py` + `tests/test_fill_animation.py`, headless test extended). Eleventh stone SHIPPED 2026-11-28 (v0.14.0): a back/rim light on its own arc (AMVFX_RimLight Sun + warm-orange AMVFX_RimArrow cone, az 225° / el 45° / strength 1.5 — back-left, same side as the 315 key, ~45° behind the subject, above head height, half the key — arc sweeps right-to-left WITH the key, so the edge light stays on the key side while the fill moves against both; pure math in `amvfx/rim_animation.py` + `tests/test_rim_animation.py`, headless test extended). Twelfth stone SHIPPED 2026-11-29 (v0.15.0): a background/practical light on its own arc (AMVFX_BgLight Sun + green AMVFX_BgArrow cone, az 0° / el 20° / strength 1.0 — straight in front, camera side, low, a third of the key — arc sweeps left-to-right AGAINST the key, with the fill, so the backdrop wash travels against the key while the rim stays on the key side; pure math in `amvfx/background_animation.py` + `tests/test_background_animation.py`, headless test extended). The four-point rig is now COMPLETE. Thirteenth stone SHIPPED 2026-11-30 (v0.16.0): a visible practical lamp in frame (AMVFX_Practical parent empty + base/stand/shade/bulb meshes on the floor at the background azimuth, distance 2.5, height 0.9 — a lamp the camera can see — with an emissive warm-tungsten bulb ~2700 K and a 2.0 W Point light inside the shade, about an 800 lm LED bulb, so the backdrop wash has a visible source; pure math in `amvfx/practical_lamp.py` + `tests/test_practical_lamp.py`, headless test extended). Fourteenth stone SHIPPED 2026-12-01 (v0.17.0): animate the lamp along a floor arc with the wash (AMVFX_PracticalPath curve + AMVFX_PracticalArc_NN empties, Follow Path curve-follow off + NO aim constraint — the lamp stays upright and its Point light is omnidirectional — Evaluation Time keyframed 0 -> frames LINEAR, 60° sweep centred on the panel azimuth at the lamp's own distance on the floor, left-to-right WITH the background wash so the visible source travels with the light it motivates; pure math in `amvfx/practical_animation.py` + `tests/test_practical_animation.py`, headless test extended). Next stone: a second wash from the other side |
| 3D diorama / parallax stage | Plate split into depth layers on a mini 3D stage to preview camera moves, parallax and light direction before committing | Existing depth/alpha passes; Blender planes or an in-app 3D preview | Part of the conceptual camera/diorama track (2026-11-16); research + small prototypes first. First stone SHIPPED 2026-11-20 (v0.6.0): Blender depth-layer stage (see camera-rig row). Research 2026-11-20 (mouzeclick, olaf-motion, actionvfx — agree): the standard 2.5D workflow is 3–5 layers spaced on Z, pushed layers rescaled by the distance ratio (twice as far = 200%), camera animated, layers still; depth-map + Displacement Map is the faster alternative but stretches edges when pushed |
| Lighting + motion-path planner | Overlays showing key-light direction, shadow side, and subject/camera motion paths over the plate or stage | Normal/depth passes; vector overlays | Planning aid for AMV editors; starts as research/overlays, not a renderer. First step SHIPPED 2026-11-21 (v0.7.0): key-light direction overlay in the Blender add-on (Sun + arrow, three-point defaults). Second step SHIPPED 2026-11-22 (v0.8.0): motion-path overlay (curve + empties, dolly-in / arc / truck). Third step SHIPPED 2026-11-23 (v0.9.0): animate the camera along the path (Follow Path + Locked Track aim + keyframed Evaluation Time, LINEAR). Fourth step SHIPPED 2026-11-24 (v0.10.0): subject path (curve + markers in the plate plane, walk / rise / circle, markers facing travel direction — the actor half of blocking, planned against the camera path). Fifth step SHIPPED 2026-11-25 (v0.11.0): animate the subject along its path (marker 00 driven along the subject path with Follow Path, curve-follow on, Evaluation Time 0 -> frames LINEAR — the actor's move plays in the timeline against the camera's). Sixth step SHIPPED 2026-11-26 (v0.12.0): animate the key light along an arc (arc curve + step empties, Follow Path + Damped Track aim at the plate — the light's move against the subject's and the camera's, so the key direction travels mid-shot). Seventh step SHIPPED 2026-11-27 (v0.13.0): a fill light on its own arc (fill Sun + cool-blue arrow, arc sweeps left-to-right against the key's right-to-left, so the key-to-fill ratio travels during the shot — the three-point rig is now two-thirds built). Eighth step SHIPPED 2026-11-28 (v0.14.0): a back/rim light on its own arc (rim Sun + warm-orange arrow, az 225° back-left, el 45° above head height, half the key — arc sweeps right-to-left with the key, so the edge light stays on the key side while the fill moves against both; the three-point rig is now COMPLETE). Ninth step SHIPPED 2026-11-29 (v0.15.0): a background/practical light on its own arc (background Sun + green arrow, az 0° straight in front, el 20° low, a third of the key — arc sweeps left-to-right against the key, with the fill, so the backdrop wash travels against the key while the rim stays on the key side; the four-point rig is now COMPLETE). Tenth step SHIPPED 2026-11-30 (v0.16.0): a visible practical lamp in frame (floor lamp on the ground plane at the background azimuth, emissive warm-tungsten bulb + 2.0 W Point light inside the shade — the visible source for the background wash, the alibi/worker split the lighting guides agree on). Eleventh step SHIPPED 2026-12-01 (v0.17.0): animate the practical lamp along a floor arc with the wash (Follow Path curve-follow off, no aim — the Point light is omnidirectional — step empties are unrotated floor markers; the lamp's azimuth at every step equals the wash's, so the source and the light never disagree mid-shot). Next: a second wash from the other side |
| Depth-map 3D lighting guide | Show editors how to turn the depth pass into real 3D geometry (AE displacement / Blender displacement, both already in AMVFX) and throw a point light at it, so a flat clip can be relit in 3D | Existing depth pass + Blender add-on displacement | Research 2026-11-17: AMV tutorials already teach this exact move with generated depth maps ("3D Lighting with Depth Maps in After Effects", amvtutorial.com) and AE 2025+ native 3D camera/spotlight setups; a worked guide + preset fits the scene-planning track — docs-sized, not a new model. DONE 2026-11-19 (v0.5.0): docs/depth-3d-lighting-guide.md (AE Displacement Map + 3D layer + Point light; Blender Z-Depth + light + ground plane; normal-pass light-direction tip). Sources re-verified 2026-11-19: amvtutorial listing + two Adobe helpx pages. |

### Vision / long-term reference (not a build item)

**Video-interactive environment simulation (Blender).** John's
concept, recorded 2026-11-16 as a reference to keep in mind, *not* an
implementation: hidden 3D proxy geometry for body parts (feet first)
is replicated from the video clip and tracked so the proxies move
**1:1 with the person in the footage**; the plate then *interacts*
with a 3D environment as if it were a 3D model - feet pressing into
interactive snow, parting grass, and similar ground/environment
effects - with panel options to hide or unhide each simulated part.
Research-scale (needs reliable body/foot tracking from monocular
video + a simulation step); small stepping stones (e.g. a tracked
ground-contact shadow/deformation plane) may be prototyped from the
ideas pool, but the full vision stays parked until it is feasible in
bounded steps.

**AMV scene-planning stage (camera rig + 3D diorama).** John's
concept, recorded 2026-11-16 as a *concept to keep in mind, not an
implementation directive*: AMVFX grows toward overall 3D
landscapes presented like a **diorama** of the shot, where an
editor can see where their **camera** and **lighting** actually
sit, the **directions** things face, and the **motion paths** of
camera and subject - camera rigging for planning an edit, not
just passes after the fact. Allowed today: research notes,
paper/data-model sketches, and small bounded stepping stones from
the ideas pool (camera-from-plate, ground plane, depth-layer
stage, light-direction arrows, motion-path overlays). The full
landscape/camera-rig suite stays long-term until it can be broken
into bounded, testable steps - and anything partially built ships
under the WIP protocol.

Evaluation rule for the pool: license first (weights must allow the
use), then VRAM/CPU reality on a normal creator machine, then whether
it fits the passes workflow - in that order.

## Done

- **2026-12-01 (v0.17.0)** - **Blender add-on: animate the
  practical lamp along a floor arc with the wash** (camera-rig
  track, fourteenth stone): new
  `amvfx.animate_practical_lamp_on_arc` operator + "Scene
  Planning" panel props (`practical_arc` 60 default,
  `practical_frames` 48 default, `practical_start_frame` 1
  default): an `AMVFX_PracticalPath` curve through the sampled
  floor arc (on the ground plane, y = -1, at the lamp's own
  distance — 2.5 by default, not the lights' 5.0, because a lamp
  is a thing in the room and the floor arc is the only arc it can
  take) plus one `AMVFX_PracticalArc_NN` empty per step, so the
  sweep reads in the viewport before anything plays; the lamp
  sweeps LEFT-to-RIGHT, WITH the background wash, against the
  key — the lamp's azimuth at every step equals the wash's
  azimuth at that step, so the visible source travels with the
  light it motivates and the two never disagree mid-shot; the
  lamp's parent empty is driven along it with a Follow Path
  constraint (curve-follow off — a lamp stays upright, it does
  not lean into its direction of travel) and NO aim constraint —
  the Suns need a Damped Track to keep their -Z aimed at the
  plate, but a lamp has nothing to aim, its Point light is
  omnidirectional, and the base, stand, shade, bulb and Point
  light are all parented to the empty, so the whole lamp rides
  the curve as one; the step empties are deliberately NOT aimed
  at the plate either — they mark floor positions, and a floor
  position has no direction, so they stay unrotated; the curve's
  Evaluation Time is keyframed 0 at the start frame and `frames`
  at the end frame, both LINEAR for constant speed — the same
  ramp as the wash, the key, the fill, the rim, the camera and
  the subject moves, so the seven stay in step at equal frame
  counts; the parent's location is zeroed first (Follow Path
  offset rule — the children sit in local coordinates, so they
  follow it); missing lamp is refused in plain language,
  re-running rebuilds the arc and replaces the constraint and
  keys (no duplicates); add-on version (0, 17, 0); arc sampling
  + keyframe math in pure `amvfx/practical_animation.py`
  (delegates to `amvfx/path_animation.py` so the ramps cannot
  drift; `lamp_travels_with_the_wash` pins the azimuth match
  step for step) + `tests/test_practical_animation.py`, headless
  test extended in `tests/test_blender_addon.py` — not runnable
  on the dev VM, which has no Blender binary. **Bug fix:
  re-placing the lamp after animating it no longer leaves an
  orphaned curve datablock** — `_clear_practical` removed the
  arc's objects by name prefix but the `AMVFX_PracticalPath`
  curve datablock lingered in `bpy.data.curves`; a new
  `_clear_practical_path()` helper (mirroring
  `_clear_background_path`) removes the curve object, the step
  empties AND the datablock, and `build_practical_lamp` calls it
  on every re-place; headless regression check asserts the
  datablock is gone. **UI: app header names the lamp
  animation** alongside the other scene-planning tools; the panel
  groups the lamp animation controls under the "Practical Lamp"
  label. **Docs: practical-lamp-animation section** in
  `docs/depth-3d-lighting-guide.md` (retiring the v0.16.0 "lamp
  does not travel" limit, including the honest limit that the
  lamp's arc shares the wash's azimuth but not its radius) +
  README Scene Planning line + Blender Export README Verification
  line. Research 2026-12-01: moving practicals / moving sources
  cross-checked across four guides (dfirentals, screenweaver,
  premiumbeat, flashboards — agree: a practical anchors the
  lighting, so the visible source and the light it motivates must
  travel together; movement in the light makes it believable;
  sketch start/end positions with a curved arrow and a timing
  note; a light that travels with the move keeps the subject
  separated from the background); Blender 5.3.0 (10 Nov 2026)
  still the current release with no API change affecting the
  add-on; Gradio 6.32.0 (12 Nov) still the latest stable
  (7.0.0.dev0 is a pre-release), so the `gradio>=6.32.0` pin
  stands.
- **2026-11-30 (v0.16.0)** - **Blender add-on: visible practical lamp
  in frame** (camera-rig track, thirteenth stone): new
  `amvfx.add_practical_lamp` operator (an `AMVFX_Practical` parent
  empty on the floor — y = -1, the ground plane's height — with four
  child meshes parented to it so the lamp moves as one: a base disc
  and a stand in dark metal, a shade cone wider at the bottom like a
  real lampshade in warm dark fabric, and a bulb sphere sitting
  mid-shade with an emissive warm-tungsten material
  `AMVFX_PracticalGlow`, about 2700 K, emission strength 5, so the
  bulb glows without clipping the plate) + a Point light
  (`AMVFX_PracticalLight`) inside the shade at the bulb, same warm
  colour, at the panel strength — 2.0 W by default, about an 800 lm
  LED bulb — + "Scene Planning" panel props (`practical_azimuth` 0
  default, `practical_distance` 2.5 default, `practical_height` 0.9
  default, `practical_strength` 2.0 default): the lamp is the
  thirteenth stone and the first visible source on the stage — the
  four-point rig was complete after v0.15.0 but sourceless, the
  background wash being thrown by an invisible Sun; the lamp stands
  where the wash comes from by default (azimuth 0, straight in
  front, camera side, like the background light), a short distance
  in front of the plate on the floor, inside the ground plane's
  default depth (4.0), and the parts all scale with the height, so
  a taller lamp is the same lamp, bigger; re-running replaces the
  whole lamp (no duplicates); add-on version (0, 16, 0); floor
  position + part dimensions + bulb colour in pure
  `amvfx/practical_lamp.py` + `tests/test_practical_lamp.py`,
  headless test extended in `tests/test_blender_addon.py` — not
  runnable on the dev VM, which has no Blender binary. **Bug fix:
  re-placing a static light after animating it no longer orphans
  its arc** — the four `build_*_light` functions cleared the Follow
  Path + aim constraints (v0.13.0 fix) but left the arc curve +
  step empties in the scene as dead objects; each now also calls
  its `_clear_*_path()` helper, so the stale arc goes with the
  constraints; the camera is deliberately untouched — its motion
  path is a user-built planning object, not an animation artifact —
  with headless regression checks for all four lights. **UI: app
  header names the practical lamp** alongside the other
  scene-planning tools. **Docs: practical-lamp section** in
  `docs/depth-3d-lighting-guide.md` (including the alibi/worker
  split, the Blender manual's Point-light watt table, and the honest
  limit that the lamp does not travel with the background arc) +
  README Scene Planning line + Blender Export README Verification
  line. Research 2026-11-30: practicals / motivated lighting
  cross-checked across four guides (LibreTexts ch.13, dfirentals
  ×2, HSM University CINE-221 — agree: a practical is a working
  fixture visible in frame that justifies the light and adds depth;
  the lamp is the alibi, not the worker; shades glow 1–3 stops
  above the face, not clipped; warm tungsten ~2700 K reads
  domestic); Blender Point-light power verified in the official
  manual (Watts of radiant flux, not electrical watts; 800 lm LED
  = 2.1 W); Blender 5.3.0 (10 Nov 2026) still the current release,
  with 5.2.5 LTS + 4.5.17 LTS maintenance releases (23 Nov 2026,
  bug fixes only) and no API change affecting the add-on; Gradio
  6.32.0 (12 Nov) still the latest stable (7.0.0.dev0 is a
  pre-release), so the `gradio>=6.32.0` pin stands. **Push status
  (2026-11-30): the snapshot push did NOT land** — two attempts (the
  v0.13.0–v0.16.0 union, then the one allowed retry) were both killed
  by service restarts with no output; live remote main is still
  720a59ee / VERSION 0.12.0 — the v0.13.0, v0.14.0, v0.15.0 and
  v0.16.0 pushes never landed, and no sync record was written for
  any of them. The union manifest (17 paths,
  `git diff 8336ac2..HEAD`) is saved at
  `~/workspace/amvfx-union-push-manifest-v013-v016.bin` for the
  next run to retry; the local commit is complete and tested.
- **2026-11-29 (v0.15.0)** - **Blender add-on: background/practical
  light on its own arc** (camera-rig track, twelfth stone): new
  `amvfx.add_background_light` operator (an `AMVFX_BgLight` Sun + a
  green `AMVFX_BgArrow` cone, green against the key arrow's yellow,
  the fill arrow's cool blue and the rim arrow's warm orange so the
  four lights read apart in the viewport) + `amvfx.animate_background_light_on_arc`
  operator + "Scene Planning" panel props (`bg_azimuth` 0 default,
  `bg_elevation` 20 default, `bg_strength` 1.0 default,
  `bg_arc` 60 default, `bg_frames` 48 default,
  `bg_start_frame` 1 default): the background light is the fourth
  light of the four-point rig, completing it — azimuth 0 (straight
  in front, camera side), elevation 20 (low, near floor level, so
  it washes the backdrop instead of shaping the subject),
  strength 1.0 (a third of the key's 3.0, a wash that lifts the
  backdrop without competing with the subject lighting); an
  `AMVFX_BgPath` curve through the sampled arc (centred on the
  panel background azimuth at the panel elevation, radius 5.0 —
  where the static background light sits) plus one
  `AMVFX_BgArc_NN` empty per step, each aimed at the plate centre,
  so the sweep reads in the viewport before anything plays; the
  background light sweeps LEFT-to-RIGHT, AGAINST the key, with the
  fill — so the backdrop wash travels against the key while the rim
  stays on the key side — and the default centre azimuth 0 with a
  60° arc starts at 330° and ends at 30°, crossing the 0°/360°
  seam; the `AMVFX_BgLight` Sun is driven along it with a Follow
  Path constraint (curve-follow off) and a Damped Track constraint
  (track -Z) aimed at the shared `AMVFX_PlateTarget` — Damped
  Track, not Locked Track, for the same reason as the key, fill
  and rim (the arc leaves the y=0 plane; at elevation 20 the light
  sits ~1.7 units above it); the curve's Evaluation Time is
  keyframed 0 at the start frame and `frames` at the end frame,
  both LINEAR for constant speed — the same ramp as the key, fill,
  rim, camera and subject moves, so the six stay in step at equal
  frame counts; the light's location is zeroed first (Follow Path
  offset rule); the direction arrow stays where Add Background
  Light put it — it marks the sweep centre, not the light's current
  position; missing background light is refused in plain language,
  re-running rebuilds the arc and replaces the constraints and keys
  (no duplicates); add-on version (0, 15, 0); arc sampling +
  keyframe math in pure `amvfx/background_animation.py`
  (delegates to `amvfx/path_animation.py` so the ramps cannot
  drift; `bg_arc_points` is exactly `fill_arc_points` at the same
  centre, pinned by a test) + `tests/test_background_animation.py`,
  headless test extended in `tests/test_blender_addon.py` — not
  runnable on the dev VM, which has no Blender binary. **Why the
  wash sits in front, low:** a Sun's position does not affect the
  render, only its direction — the backdrop the camera sees is lit
  by light travelling toward it (-Z), so a light placed behind the
  plate would light only the backs of the depth layers, which the
  camera never sees; the panel azimuth stays adjustable. **UI: app
  header names the background light** alongside the other
  scene-planning tools; the panel groups the background controls
  under a "Background Light" label. **Docs: background-light +
  background-animation sections** in
  `docs/depth-3d-lighting-guide.md` (including the four-point
  sources and the front-low reasoning) + README Scene Planning line
  + Blender Export README Verification line. Research 2026-11-29:
  four-point background-light placement cross-checked across four
  guides (Sequence Handbook, HSM University, tutkit,
  tacticalgearguy — agree: the fourth light is aimed at the
  backdrop behind the subject, controlling how bright and how
  separated the background looks; coloured background lights add
  atmosphere); Blender 5.3 (10 Nov 2026) still the current release
  with no API change affecting the add-on; Gradio 6.32.0 (12 Nov)
  still the latest stable (7.0.0.dev0 is a pre-release), so the
  `gradio>=6.32.0` pin stands. **Push status (2026-11-29): the
  snapshot push did NOT land** — two attempts (v0.15.0 alone, then
  the v0.13.0+v0.14.0+v0.15.0 union) were both killed by service
  restarts; live remote main is still 720a59ee / VERSION 0.12.0 —
  the v0.13.0 and v0.14.0 pushes never landed either, and no sync
  record was written for any of them. The union manifest (15
  paths, `git diff 8336ac2..HEAD`) is saved at
  `~/workspace/amvfx-union-push-manifest-v013-v015.bin` for the
  next run to retry; the local commit is complete and tested.
- **2026-11-28 (v0.14.0)** - **Blender add-on: back/rim light on its
  own arc** (camera-rig track, eleventh stone): new
  `amvfx.add_rim_light` operator (an `AMVFX_RimLight` Sun + a
  warm-orange `AMVFX_RimArrow` cone, orange against the key arrow's
  yellow and the fill arrow's cool blue so the three lights read
  apart in the viewport) + `amvfx.animate_rim_light_on_arc`
  operator + "Scene Planning" panel props (`rim_azimuth` 225
  default, `rim_elevation` 45 default, `rim_strength` 1.5 default,
  `rim_arc` 60 default, `rim_frames` 48 default,
  `rim_start_frame` 1 default): the rim is the third light of the
  three-point rig, completing it — azimuth 225 (back-left, on the
  same side as the 315 key, about 45° behind the subject, per Campus
  Technology's explicit angle; the guides disagree on the side and
  the guide records it — MediaGear puts the rim opposite the key,
  azimuth 135, and the panel prop is adjustable), elevation 45
  (above head height, so it traces the hair and shoulders),
  strength 1.5 (half the key's 3.0, the usual back-light starting
  level); an `AMVFX_RimPath` curve through the sampled arc (centred
  on the panel rim azimuth at the panel elevation, radius 5.0 —
  where the static rim sits) plus one `AMVFX_RimArc_NN` empty per
  step, each aimed at the plate centre, so the sweep reads in the
  viewport before anything plays; the rim sweeps RIGHT-to-LEFT,
  WITH the key, against the fill's left-to-right, so the edge light
  stays on the key side while the fill moves against both — the
  key-to-fill ratio still travels, but the separation holds on the
  lit side; the `AMVFX_RimLight` Sun is driven along it with a
  Follow Path constraint (curve-follow off) and a Damped Track
  constraint (track -Z) aimed at the shared `AMVFX_PlateTarget` —
  Damped Track, not Locked Track, for the same reason as the key
  and fill (the arc leaves the y=0 plane; at elevation 45 the light
  sits ~3.5 units above it); the curve's Evaluation Time is
  keyframed 0 at the start frame and `frames` at the end frame,
  both LINEAR for constant speed — the same ramp as the key, fill,
  camera and subject moves, so the five stay in step at equal frame
  counts; the light's location is zeroed first (Follow Path offset
  rule); the direction arrow stays where Add Rim Light put it — it
  marks the sweep centre, not the light's current position; missing
  rim light is refused in plain language, re-running rebuilds the
  arc and replaces the constraints and keys (no duplicates); add-on
  version (0, 14, 0); arc sampling + keyframe math in pure
  `amvfx/rim_animation.py` (delegates to `amvfx/path_animation.py`
  so the ramps cannot drift; `rim_arc_points` is exactly
  `light_arc_points` at the same centre, pinned by a test) +
  `tests/test_rim_animation.py`, headless test extended in
  `tests/test_blender_addon.py` — not runnable on the dev VM, which
  has no Blender binary. **Review catch (fixed before shipping):**
  the new module's seam-wrap comment said a 350°-centre arc "ends
  at 20" — true for the fill's sweep, wrong for the rim's (it
  starts at 20 and ends at 320); corrected, and the installer
  copies whole trees so the new module ships with no wiring change.
  **UI: app header names the rim light** alongside the other
  scene-planning tools; the panel groups the rim controls under a
  "Rim Light" label. **Docs: rim-light + rim-animation sections**
  in `docs/depth-3d-lighting-guide.md` (including the same-side /
  opposite-side disagreement and six rim-placement sources) +
  README Scene Planning line + Blender Export README Verification
  line. Research 2026-11-28: rim/back-light placement cross-checked
  across six guides (aurafocusstudio, expertphotography,
  francalvoactor, filmmakingcentral, campustechnology, mediagear —
  agree: behind, above head height, ~45° behind, about half the
  key; disagree on the side, recorded); Blender 5.3 (10 Nov 2026)
  still the current release with no API change affecting the add-on;
  Gradio 6.32.0 (12 Nov) still the latest stable (7.0.0.dev0 is a
  pre-release), so the `gradio>=6.32.0` pin stands.
- **2026-11-27 (v0.13.0)** - **Blender add-on: fill light on its own
  arc** (camera-rig track, tenth stone): new `amvfx.add_fill_light`
  operator (an `AMVFX_FillLight` Sun + a cool-blue
  `AMVFX_FillArrow` cone, blue against the key arrow's yellow so the
  two lights read apart in the viewport) + `amvfx.animate_fill_light_on_arc`
  operator + "Scene Planning" panel props (`fill_azimuth` 45 default,
  `fill_elevation` 30 default, `fill_strength` 1.5 default,
  `fill_arc` 60 default, `fill_frames` 48 default,
  `fill_start_frame` 1 default): the fill is the second half of the
  three-point rig — azimuth 45 (camera-right, opposite the 315 key),
  elevation 30 (lower than the key, near camera height), strength
  1.5 (half the key's 3.0, the standard 2:1 key:fill ratio); an
  `AMVFX_FillPath` curve through the sampled arc (centred on the
  panel fill azimuth at the panel elevation, radius 5.0 — where the
  static fill sits) plus one `AMVFX_FillArc_NN` empty per step, each
  aimed at the plate centre, so the sweep reads in the viewport
  before anything plays; the fill sweeps LEFT-to-RIGHT, against the
  key's right-to-left, so the key-to-fill ratio — and the shadow
  side — travels during the shot instead of both lights sliding the
  same way together; the `AMVFX_FillLight` Sun is driven along it
  with a Follow Path constraint (curve-follow off) and a Damped
  Track constraint (track -Z) aimed at the shared
  `AMVFX_PlateTarget` — Damped Track, not Locked Track, for the same
  reason as the key (the arc leaves the y=0 plane; at elevation 30
  the light sits 2.5 units above it); the curve's Evaluation Time is
  keyframed 0 at the start frame and `frames` at the end frame, both
  LINEAR for constant speed — the same ramp as the key, camera and
  subject moves, so the four stay in step at equal frame counts; the
  light's location is zeroed first (Follow Path offset rule); the
  direction arrow stays where Add Fill Light put it — it marks the
  sweep centre, not the light's current position; missing fill light
  is refused in plain language, re-running rebuilds the arc and
  replaces the constraints and keys (no duplicates); add-on version
  (0, 13, 0); arc sampling + keyframe math in pure
  `amvfx/fill_animation.py` (delegates to `amvfx/path_animation.py`
  so the ramps cannot drift; `fill_arc_points` is the exact reverse
  of `light_arc_points` at the same centre, pinned by a test) +
  `tests/test_fill_animation.py`, headless test extended in
  `tests/test_blender_addon.py` — not runnable on the dev VM, which
  has no Blender binary. **Bug fix: re-adding the key light or the
  camera after animating it no longer strands a live animation** —
  the static placement used to keep the Follow Path + aim
  constraints, so the panel position was treated as an offset from
  the curve and the object ended up shifted off it; re-placing now
  strips the AMVFX path/aim constraints first (new shared
  `_clear_path_constraints` helper) and says so in its report, and
  the fill light is built with the same guard from the start; headless
  regression checks for the camera, the key light and the fill light.
  **UI: app header names the fill-light animation** alongside the
  other scene-planning tools; the panel groups the fill controls
  under a "Fill Light" label. **Docs: fill-light + fill-animation
  sections** in `docs/depth-3d-lighting-guide.md` (including the
  five-guide fill-placement sources) + README Scene Planning line +
  Blender Export README Verification line. Research 2026-11-27:
  Blender 5.3 released 10 Nov 2026 (official release notes +
  cgpress/alternativeto/indietooling/Linux Journal agree — Gaussian
  Splats, DLSS 4.5 denoiser, Principled dispersion, EEVEE Material
  Lighting nodes, Vulkan default; 5.2.4 LTS alongside) with no API
  change affecting the add-on; Gradio 6.32.0 (12 Nov) still the
  latest stable (7.0.0.dev0 is a pre-release), so the
  `gradio>=6.32.0` pin stands; fill-light placement cross-checked
  across five guides (LibreTexts ch.12, Wikipedia, LibreTexts 9.6,
  StudioBinder, Artlist — agree: opposite side, 30–45° off-axis,
  lower than the key, about half the key's brightness, 2:1 ratio).
- **2026-11-26 (v0.12.0)** - **Blender add-on: animate the key light
  along an arc** (camera-rig track, ninth stone): new
  `amvfx.animate_key_light_on_arc` operator + "Scene Planning" panel
  props (`light_arc` 60 default, `light_frames` 48 default,
  `light_start_frame` 1 default): an `AMVFX_LightPath` curve through
  the sampled arc (centred on the panel azimuth at the panel
  elevation, radius 5.0 — where the static key sits — sweeping from
  camera-right toward camera-left) plus one `AMVFX_LightArc_NN`
  empty per step, each aimed at the plate centre, so the sweep reads
  in the viewport before anything plays; the `AMVFX_KeyLight` Sun is
  driven along it with a Follow Path constraint (curve-follow off)
  and a Damped Track constraint (track -Z) aimed at the shared
  `AMVFX_PlateTarget` — Damped Track, not Locked Track, because the
  arc leaves the y=0 plane the camera paths live in and a lock-Y
  track could never aim down at the plate (verified in the official
  Blender manual: Damped Track points one local axis at the target
  with a pure swing rotation, from any position; a Sun's roll is
  irrelevant); the curve's Evaluation Time is keyframed 0 at the
  start frame and `frames` at the end frame, both LINEAR for
  constant speed — the same ramp as the camera and subject moves, so
  the three stay in step at equal frame counts; the light's location
  is zeroed first (Follow Path offset rule); the direction arrow
  stays where Add Key Light put it — it marks the sweep centre, not
  the light's current position; missing key light is refused in
  plain language, re-running rebuilds the arc and replaces the
  constraints and keys (no duplicates); add-on version (0, 12, 0);
  arc sampling + keyframe math in pure `amvfx/light_animation.py`
  (delegates to `amvfx/path_animation.py` so the ramps cannot drift)
  + `tests/test_light_animation.py`, headless test extended in
  `tests/test_blender_addon.py` — not runnable on the dev VM, which
  has no Blender binary. **Bug fix: rebuilding a motion or subject
  path no longer strands a live animation** — the camera's Follow
  Path constraint used to be left pointing at the deleted curve
  (red, dead) and marker 00's constraint died with the deleted
  marker; a rebuild now re-points the camera's constraint at the new
  curve (or re-makes marker 00's constraint on the new marker) and
  re-keys the new curve with the same frame count and start frame
  (new shared `_key_path_animation` helper), with headless
  regression checks for both. **UI: app header names the key-light
  animation** alongside the other scene-planning tools. **Docs:
  key-light-animation section** in
  `docs/depth-3d-lighting-guide.md` (retires the "light direction is
  static" limit) + README Scene Planning line. Research 2026-11-26:
  Blender 5.3 released 10 Nov 2026 (official release notes +
  alternativeto/Linux Journal/3DArt agree — Gaussian Splats, DLSS
  4.5 denoiser, Principled dispersion, EEVEE Material Lighting
  nodes, Vulkan default) with no API change affecting the add-on;
  Gradio 6.32.0 (12 Nov) still the latest stable (7.0.0.dev0 is a
  pre-release), so the `gradio>=6.32.0` pin stands; Damped Track
  semantics verified in the official Blender 4.4 manual (page
  fetched and read); moving-key motivation cross-checked across
  three guides (screenweaver, dfirentals, filmdaft — agree: light
  that changes mid-scene, e.g. passing headlights sweeping a face,
  is motivated lighting).
- **2026-11-25 (v0.11.0)** - **Blender add-on: animate the subject
  along its subject path** (camera-rig track, eighth stone): new
  `amvfx.animate_subject_on_path` operator + "Scene Planning" panel
  props (`subject_frames` 48 default, `subject_start_frame` 1
  default): the first marker `AMVFX_Subject_00` is driven along the
  `AMVFX_SubjectPath` curve with a Follow Path constraint — the
  subject's cross now plays in the timeline against the camera's move
  on the same stage, while the other markers stay where they were
  sampled as blocking reference; the constraint uses Follow Curve ON
  (the subject has no aim target — it faces where it travels, unlike
  the camera, which uses curve-follow off + a Locked Track aim at the
  plate) and the marker's rotation is cleared to identity first, so
  its Y axis rides the travel direction per the manual's rule; the
  marker's location is zeroed first (Follow Path offset rule); the
  curve becomes a path (`use_path`, `path_duration` = frames) and its
  Evaluation Time is keyframed 0 at the start frame and `frames` at
  the end frame, both LINEAR for constant speed — the same ramp as
  the camera move, so the two stay in step with equal frame counts;
  missing path or marker are refused in plain language, re-running
  replaces the constraint and re-keys (no duplicates); add-on version
  (0, 11, 0); keyframe math in pure `amvfx/subject_animation.py`
  (delegates to `amvfx/path_animation.py` so the ramps cannot drift)
  + `tests/test_subject_animation.py`, headless test extended in
  `tests/test_blender_addon.py` — not runnable on the dev VM, which
  has no Blender binary. **Bug fix: Blender Export zip shipped a
  stale `__pycache__`** — the distributed zip contained
  `amvfx_blender_export/__pycache__/__init__.cpython-312.pyc`; new
  `Blender Export/build_zip.py` rebuilds it from source files only
  and the zip is rebuilt clean (verified byte-identical to the
  current add-on source). Note: the zip is gitignored by design
  (`*.zip`) and the snapshot push is text-only, so the zip is a local
  distribution artifact — the tracked source folder is the GitHub
  copy, and the root README no longer links the zip as if it were in
  git. **UI: app header names the subject animation** alongside the
  other scene-planning tools. **Docs: subject-animation section** in
  `docs/depth-3d-lighting-guide.md` (retires the "marker does not move
  yet" limit) + README Scene Planning line + Blender Export README
  verification line. Research 2026-11-25: Blender 5.3 released 10
  Nov 2026 (Gaussian Splats, DLSS denoiser, Principled dispersion,
  EEVEE Material Lighting nodes, Vulkan default — regular release,
  not LTS) with no API change affecting the add-on; Gradio 6.32.0
  (12 Nov) still the latest stable (7.0.0.dev0 is a pre-release), so
  the `gradio>=6.32.0` pin stands; Follow Path curve-follow semantics
  verified in the official Blender manual (owner location is an
  offset — clear it; with Follow Curve the Y axis aligns with the
  curve direction from the rest state — clear the rotation).
- **2026-11-24 (v0.10.0)** - **Blender add-on: subject path overlay**
  (camera-rig track, seventh stone): new `amvfx.add_subject_path`
  operator + "Scene Planning" panel props (`subject_path_type`
  walk / rise / circle, `subject_path_steps` 3–12, `subject_path_span`
  1.6 default, `subject_path_depth` 0.25 default): an
  `AMVFX_SubjectPath` curve in the plate plane with one
  `AMVFX_Subject_NN` marker empty per step, each marker aimed along
  the direction the subject travels at that step (walk crosses left
  to right, rise climbs bottom to top, circle turns in place with a
  cyclic spline and no duplicated closing point); re-run replaces the
  path (no duplicates); add-on version (0, 10, 0); sampling + travel
  math in pure `amvfx/subject_path.py` + `tests/test_subject_path.py`,
  headless test extended in `tests/test_blender_addon.py` — not
  runnable on the dev VM, which has no Blender binary. **Bug fix:
  motion-path start distance reset after camera animation** — Animate
  Camera zeroes the camera location (Follow Path offset rule), and
  Add Motion Path then fell back to 3.0, silently rebuilding the move
  from a different distance than the one just animated; it now prefers
  the existing path curve's greatest Z when the camera sits at the
  origin (exact for dolly-in/truck, within ~0.5% for arc), with a
  headless regression test. **Docs: Blender Export README
  Verification section** rewritten — it was a 2026-10-30 snapshot
  naming only the original plate checks; it now lists the full
  headless coverage. **UI: app header names the subject path**;
  **Docs: subject-path section** in
  `docs/depth-3d-lighting-guide.md` + README Scene Planning line.
  Research 2026-11-24: blocking cross-checked across four guides
  (FilmDaft, academy.filmfreebies, storyboardart, toolsforfilm —
  agree: blocking is actor + camera positions and movements planned
  together before shooting; actor blocking is the path each person
  walks and where they stop; light placement ties to blocking) —
  this grounds the subject path as the actor half of blocking;
  Blender 5.3 released 10 Nov 2026 (Gaussian Splats, DLSS denoiser,
  Principled dispersion, EEVEE Material Lighting nodes, Vulkan
  default) with no API change affecting the add-on; Gradio 6.32.0
  (12 Nov) still the latest stable (7.0.0.dev0 is a pre-release), so
  the `gradio>=6.32.0` pin stands.
- **2026-11-23 (v0.9.0)** - **Blender add-on: animate the camera
  along the motion path** (camera-rig track, sixth stone): new
  `amvfx.animate_camera_on_path` operator + "Scene Planning" panel
  props (`path_frames` 48 default, `path_start_frame` 1 default): a
  Follow Path constraint puts the AMVFX camera on the
  `AMVFX_MotionPath` curve (curve-follow off) and a Locked Track
  constraint (track -Z, lock Y) aims it at a new `AMVFX_PlateTarget`
  empty at the plate centre — the manual's flying-camera recipe; the
  curve becomes a path (`use_path`, `path_duration` = frames) and its
  Evaluation Time is keyframed 0 at the start frame and `frames` at
  the end frame, both LINEAR for constant speed; the camera's own
  location is zeroed first (Follow Path treats it as an offset);
  missing camera/path are refused in plain language, re-running
  replaces the constraints and re-keys (no duplicates); add-on
  version (0, 9, 0); keyframe math in pure `amvfx/path_animation.py`
  + `tests/test_path_animation.py`, headless test extended in
  `tests/test_blender_addon.py` — not runnable on the dev VM, which
  has no Blender binary. **Security fix: Gradio >= 6.32.0** —
  CVE-2026-134825 (auth bypass in gradio/history.py, forged Host:
  localhost, affects <=6.31.99, disclosed 2026-11-22) is fixed in
  6.32.0; pinned `gradio>=6.32.0` in both requirements files and the
  repo venv upgraded 6.31.0 -> 6.32.0 (app import check + full suite
  re-run against 6.32.0). **UI: app header names the camera
  animation** alongside the other scene-planning tools. **Docs:
  camera-animation section** in `docs/depth-3d-lighting-guide.md` +
  README Scene Planning line. Research 2026-11-23: Follow Path /
  Locked Track semantics and `Curve.eval_time` / `path_duration` /
  `use_path` verified in the official Blender manual and Python API
  docs (eval_time is the parametric position in frames, max =
  path_duration; use_path must be set); Gradio 6.32.0 (12 Nov) still
  the latest stable, now a security requirement, not a nice-to-have;
  Blender 5.3 manual is the current dev docs — no API change
  affecting the add-on.
- **2026-11-22 (v0.8.0)** - **Blender add-on: motion-path overlay**
  (camera-rig track, fifth stone): new `amvfx.add_motion_path` operator +
  "Scene Planning" panel props (`path_type` dolly-in / arc / truck,
  `path_steps` 3–12, `path_length`, `path_arc`): an `AMVFX_MotionPath`
  3D POLY curve through the sampled camera positions (thin bevel so it
  reads in the viewport) plus one `AMVFX_Path_NN` PLAIN_AXES empty per
  step, every empty aimed at the plate centre with
  `to_track_quat('-Z', 'Y')`; start distance is the AMVFX camera's
  when built, else the same 3.0-unit framing fallback as the depth
  layers; a dolly-in longer than the camera distance is refused with
  an error, not silently clamped; re-run replaces the path (no
  duplicates); add-on version (0, 8, 0); sampling math in pure
  `amvfx/motion_path.py` + `tests/test_motion_path.py`, headless test
  extended in `tests/test_blender_addon.py` — not runnable on the dev
  VM, which has no Blender binary. **Bug fix: add-on version was stale**
  — `bl_info` still said (0, 6, 0) after the v0.7.0 release; now
  (0, 8, 0), matching the app. **UI: app header names the Blender
  scene-planning tools** (camera / ground / layers / key light /
  motion path) so a new user finds them. **Docs: motion-path section**
  in `docs/depth-3d-lighting-guide.md` + README Scene Planning line.
  Research 2026-11-22: camera-move definitions cross-checked across
  four guides (invideo, vidpros, Quiet Bands, Visual AI Club — agree:
  dolly-in is physical travel with parallax, not a zoom; arc is a
  constant-distance circle, subject centred; truck is a lateral slide;
  pan/tilt are rotations on the spot; one move per shot); Blender 5.2
  LTS (13 Jul 2026, latest 5.2.4) adds Curves-geometry API only — the
  legacy curve-datablock API the path uses is unchanged; Gradio 6.32.0
  (12 Nov) still latest stable — installed 6.31.0, no AMVFX-relevant
  change, no bump.
- **2026-11-21 (v0.7.0)** - **Blender add-on: light-direction overlay**
  (camera-rig track, fourth stone): new `amvfx.add_key_light` operator +
  "Scene Planning" panel props (`light_azimuth` 0–360, `light_elevation`
  5–89, `light_strength`): an `AMVFX_KeyLight` Sun light aimed from the
  chosen direction (shines along local -Z, oriented with
  `to_track_quat('-Z', 'Y')`) plus a yellow `AMVFX_LightArrow` cone
  floating between the light and the plate, apex along the light-travel
  direction; defaults are the classic three-point key (315° front-left,
  45° up); re-run re-aims the same objects; add-on version (0, 6, 0);
  direction math in pure `amvfx/lighting.py` + `tests/test_lighting.py`,
  headless test extended in `tests/test_blender_addon.py` — not runnable
  on the dev VM, which has no Blender binary. **Bug fix: installer no
  longer wipes Blender user preferences** — the headless auto-enable
  ran `blender -b --factory-startup ... save_userpref()`, which loads
  factory defaults and then saves them over the user's real preferences
  (keymap, theme, other add-ons); the flag is dropped so the user's own
  preferences load and are preserved; regression test
  `test_blender_auto_enable_keeps_user_prefs` (fake `blender` on PATH
  records argv). **UI: job summary names the alpha backend** for chroma
  jobs (`Alpha: chroma key (green/blue screen, no model)` in
  `app.format_job_note` + `tests/test_app.py`). **Docs: key-light
  section** in `docs/depth-3d-lighting-guide.md` + README Scene Planning
  line. Research 2026-11-21: Blender Sun-light semantics re-verified
  (directional, rotation sets direction, location irrelevant — Blender
  manual); three-point key placement (45° off-axis, ~45° up, camera-left)
  cross-checked across three guides (Fiat Lux, JML Tech Studios,
  Videomaker — agree); `mathutils.Vector.to_track_quat` confirmed in the
  Blender Python API docs; Gradio 6.32.0 (Nov 12) still the latest stable
  — installed 6.31.0, no AMVFX-relevant change, no bump; Blender 5.0
  release notes show no Sun-light API change affecting the add-on.
- **2026-11-20 (v0.6.0)** - **Chroma keyer** (ideas pool, anchor):
  `amvfx/keying.py` — classic green/blue-screen alpha without a model
  (normalised RGB distance to the key colour, smoothstep feather ramp,
  despill clamped to the larger other channel, weighted by 1-alpha);
  `--alpha-backend chroma` + `--key-color/--key-similarity/--key-smoothness`
  in the CLI and pipeline, alpha-source radio + key-colour dropdown in
  the Gradio app, provenance + `alpha_backend` in the manifest,
  `tests/test_keying.py` (6 tests), verified end-to-end on a synthetic
  green-screen frame. **Blender add-on: depth-layer stage** (camera-rig
  track, third stone): new `amvfx.add_depth_layers` operator + "Scene
  Planning" panel button and props (`depth_layers` 2–6, `depth_spread`):
  the plate split into depth bands on separate planes, each masked by
  soft Map Range ramps on the depth pass, Z-spaced, rescaled by the
  distance ratio to hold the plate framing; add-on version (0, 5, 0);
  headless test extended in `tests/test_blender_addon.py` — not runnable
  on the dev VM, which has no Blender binary. **UI: gallery Download All**
  (`buttons=["download", "download_all"]` on the pass gallery — Gradio
  6.20+ feature, installed 6.31.0; `tests/test_app.py`). **Docs:
  quickstart GIF/screenshots** (backlog #3 DONE): real lite run on
  `examples/test_portrait.jpg` → labelled animated GIF + contact sheet
  in `docs/images/`, README quickstart section. NOTE: the two
  quickstart images are binary, and the snapshot push flow is UTF-8
  text only, so they are in the local commit but NOT on GitHub yet —
  the README image links 404 there until the files are uploaded via
  the GitHub web UI (or a binary-capable push). Research 2026-11-20:
  Blender 5.0 released 18 Nov 2025 (5.2 LTS 14 Jul 2026; adaptive
  subdivision no longer experimental — relevant to our Subdiv levels);
  Gradio 6.32.0 latest; 2.5D parallax workflow cross-checked across
  three tutorials; chroma-key math cross-checked across two write-ups.
- **2026-11-19 (v0.5.0)** - **Tests: pipeline smoke test** (backlog #4
  DONE): `tests/test_smoke.py` — a 2-frame synthetic video through
  the lite profile end-to-end on the real cached ONNX models; asserts
  the manifest (frames/profile/passes/provenance), PNGs for every
  pass, per-pass MP4s when ffmpeg exists, and sane pass values
  (alpha/depth means strictly inside 0..255). Single-threaded ORT
  (`OMP_NUM_THREADS=1` in the test); measured peak ~3.3 GB (BiRefNet
  512) and OOM-killed twice on the busy shared VM before passing.
  **Blender add-on: ground plane** (camera-rig track, second stone):
  new `amvfx.add_ground_plane` operator + "Scene Planning" panel box
  (camera + ground plane + depth prop): an `AMVFX_Ground` plane at
  the plate's bottom edge, plate-width, extending toward the camera,
  dark fully-rough Principled material, reused on re-run; add-on
  version (0, 4, 0); headless test extended in
  `tests/test_blender_addon.py` — not runnable on the dev VM, which
  has no Blender binary. **Bug-fix sweep (paths with spaces, DONE)**:
  full re-audit found no gaps — all subprocess calls list-form, both
  JSX panels use q() quoting. **Docs: depth-map 3D lighting guide**
  (`docs/depth-3d-lighting-guide.md`): AE native route (Displacement
  Map + 3D layer + Point light) and Blender route (Z-Depth + light +
  ground plane), normal-pass light-direction tip. **UI: job summary
  shows the output folder** (`app.format_job_note` + `tests/test_app.py`;
  test_app sanitizes no_proxy first, same httpx trap as the app
  import check). Research 2026-11-19: Blender
  `primitive_plane_add` confirmed in official API docs; amvtutorial
  depth-lighting article + two Adobe helpx pages re-verified;
  low-quality search hits claiming Blender 5.1/5.2 were flagged
  unverified and not used.
- **2026-11-18 (v0.4.0)** - **Installer: repair mode** (`--repair`
  flag + GUI checkbox): refreshes app files and add-ons, keeps the
  existing venv (no recreate, no pip reinstall) and local models;
  errors clearly on a fresh target, and a plain re-run over an
  existing install now hints at `--repair` (`installer/install.py` +
  `tests/test_installer.py`). **Blender add-on: camera-from-plate**
  (new `amvfx.add_camera` operator + panel button): creates/reuses
  `AMVFX_Camera`, sets it as scene camera, render resolution from the
  plate pixels, source plate as camera background image (FIT, behind
  the scene), camera framed on the plate from its vertical FOV
  (headless test extended in `tests/test_blender_addon.py` — not
  runnable on the dev VM, which has no Blender binary). **AE selected
  clip: respect layer in/out**: CLI `--start-frame/--end-frame`
  (end exclusive), `pipeline.run` + `extract_frames` support,
  `frame_range` in the manifest; both AE panels map the selected
  layer's in/out points (comp time -> source frames via startTime and
  stretch; reversed layers fall back to whole file) — `tests/test_trim.py`
  plus a real 12-frame lite run trimmed 3..8 verified by hand.
  **Performance: model session cache** — ONNX sessions cached
  process-wide in `backends.py` (`clear_session_cache()` for tests);
  measured on this VM: repeat-job construction 1.86s -> 0.20s (Depth)
  and 9.43s -> 0.71s (BiRefNet), ~10.4s saved per repeat lite job.
  **Bug-fix sweep (partial)**: PowerShell single-quote escaping in the
  installer shortcut + quote-stripping `q()` in both JSX generate
  commands; audit found all subprocess calls already list-form.
  Research 2026-11-18: SAM 2.1 Apache-2.0 verified (SAM 3 gated, avoid);
  MatAnyone 2 S-Lab 1.0 non-commercial-only verified; Blender camera
  background images and AE `inPoint`/`outPoint` confirmed in official
  docs.
- **2026-11-17 (v0.3.0)** - UI: **per-pass preview zoom**. Clicking a
  gallery thumbnail now shows that pass full-size in a persistent
  "Selected pass" viewer under the gallery (new `amvfx/preview.py` +
  `tests/test_preview.py`); the gallery also keeps its built-in
  lightbox (`allow_preview`, on by default in Gradio 6.31 — verified
  against the installed version's docs and signature, so this item
  was really about the persistent viewer, not the lightbox). Same
  bundle: **updater shows what changed** (latest commit subjects
  from the GitHub commits API, unauthenticated 60/hr, degrades to
  silence offline — `updater.recent_commits()` + tests) and **AE
  comp naming** (both panels now build `AMVFX_<source-stem>` instead
  of `AMVFX_AMVFX_source`; JSX syntax-checked only, never run in AE).
- **2026-11-16 (v0.2.2)** - UI: **job history**. The app remembers
  recent generation jobs (input, profile, passes, frames, resolution,
  output folder) in `~/.amvfx/history.json` and lists them in a
  "Recent jobs" accordion under the generator, with Refresh and Clear
  buttons. New `amvfx/history.py` module + `tests/test_history.py`
  (record/load, 20-entry cap, corrupt-file recovery, best-effort
  writes that never break a job).
- **2026-11-16 (v0.2.1)** - AE integration: **selected timeline clip
  as the source**. Both the ScriptUI panel and the CEP extension can
  now take the layer selected in the active comp: footage resolves to
  its file on disk; a composition/precomp is rendered to a temp movie
  via the render queue first; anything else errors in plain language.
  (Whole-file generation for now; layer in/out trim is backlog #6.)
- **2026-11-15 (v0.2.0)** - in-app updater, desktop-shortcut
  installer option, this roadmap, daily update job created.
