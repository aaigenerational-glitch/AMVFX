# AMVFX UI redesign plan — 2026-12-24

John's direction (2026-12-24): fix the UI of the base app **and** the
extensions; no "AI hodgepodge" look; give every part of the work its
own area; separate into **outside sections and inside sections like
After Effects**; a **top-level Timeline nav directly under Color
Correction** (layers + playhead + preview, AE-style); **Relight and
Color Correction both with the Magic Bullet Looks look**; research
before changes, continuously, as a human would. Clean-room only:
workflow/layout inspiration, no copied code, assets, icons or text
from MBL, AE, DaVinci, EZFrames, Laminar, aescripts tools, or the
zlunyiko Volumetric Relight reel.

Inputs: `docs/UI_RESEARCH_2026-12-20.md` (65 references),
`docs/UI_REDO_SUMMARY_2026-12-21.md`, `docs/RESEARCH_2026-12-19.md`,
code audit at v0.294.0 (local; GitHub live v0.292.0), and the
zlunyiko reel update (Poisson clean-plate + real 3D background depth
for wide shots, DA3 depth, Lotus-D normals, Blender Cycles, convex
extrude, presets Red Key / Window / Stage Spot / Night Rim / Dual
Rim / Cyberpunk; "RTX20+ / ~3.2 GB VRAM" is a creator claim,
unverified; Windows-only tested).

---

## 1. Current-state map (v0.294.0, audited in code)

### 1.1 Desktop renderer — size and shape

| Surface | Size | Note |
|---|---|---|
| `desktop/renderer/app.js` | 20,054 lines | one monolith: every section, player, timeline, CC, relight |
| `desktop/renderer/index.html` | 1,642 lines, ~530 ids, ~449 controls | all 12 sections in one document |
| `desktop/renderer/styles.css` | 2,452 lines | tokens exist; section-specific rules accreted |
| `desktop/renderer/installer.html` | 491 lines | separate, simpler, token-shared |
| CEP `client/main.js` + `index.html` + `styles.css` | 2,515 + 401 + 210 | 6 tabs |
| CEP host `AMVFX_Host.jsx` | 2,888 | ExtendScript, syntax-checked only |
| ScriptUI `AE/AMVFX_Panel.jsx` | 3,196 | single scrolling panel, no tabs |

### 1.2 Navigation today — 12 flat peers, no grouping

Home · Generate Passes · Anime Relight · Stage & Looks · Color
Correction · Presets · Models · Extensions · Updates · Latest Update
· Update Archive · Customize.

Problems this creates, all visible to John as "hodgepodge":

1. **Work and administration are peers.** Generate/Relight/Stage/CC
   (the job) sit at the same level as Latest Update / Update Archive
   (changelog reading). AE never does this: Project / Composition /
   Timeline / Effect Controls are work panels; preferences and
   about-boxes are not panels.
2. **Presets is a stub section** that mostly links into the CC looks
   browser — a nav item that is really a doorway.
3. **No Timeline nav.** The timeline exists only *inside* Relight
   (`relTimeline` in app.js, `#rel-timeline-body`), reachable only
   after opening Relight and loading a job. Timeline editing
   (layers, split, trim, blend, opacity keyframes, markers,
   transitions, library save, AE/Blender/Resolve/Fusion/Nuke export)
   is a first-class capability (`amvfx/timeline.py`, schema 1)
   presented as a sub-widget of one studio. This is the single
   biggest IA mismatch with John's ask.
4. **Stage & Looks conflates two jobs** (character staging vs look
   application) because looks had nowhere else to live before CC.

### 1.3 Relight anatomy today

Fixed-height MBL-ish grid (Looks 240 / centre flex / Tools 340,
internal column scroll, `@media max-width:1100px` collapses to one
scrolling column). Centre: player + transport + work area + scopes
canvas. Tools column: tabbed (Lights/Colour/Effects/Matte/Lens/Post/
Export) with search — but the static HTML still carries long flat
slider runs (key azimuth/elevation/intensity/colour, cel, specular,
shadows, glow, 6 gobo fields, rays ×2, cone, shadow tint ×2, style,
then end-keyframe sliders, mid-keyframe sliders, curve canvas,
output-mode row, format selects, Format Options details, EXR
checkbox). Selective-open groups mitigate; the *density grammar*
still differs from CC: Relight = labelled slider rows, CC =
looks/tools/chain/inspector. Two studios, two visual languages —
exactly what John is rejecting. A "Color Correction" link card sits
below the studio, outside the fixed-height area.

### 1.4 Color Correction anatomy today

Closest to target: header row (job, frame, load/save stack, preview,
export mode, LUT import/export, Render/Export, Queue), left Looks
browser (search, category chips, 2-col thumbnail grid, preset CRUD),
centre preview (compare modes, split, hold-before, undo/redo,
snapshot, stills, zoom, guides, focus, quality; draft banner,
snapshots, history details, gallery), right Tools grid + inspector,
bottom chain bar (stage filter Subject/Matte/Lens/Camera/Post,
drag/keyboard reorder, bypass/strength/blend/duplicate/delete/lock).
`#content:has(> #section-color.active){overflow:hidden}` — CC is the
only section that owns the viewport; every other section scrolls the
page. That inconsistency is itself a hodgepodge signal: entering CC
changes how the app scrolls.

### 1.5 Duplication / sprawl inventory

- **Three player implementations**: Relight player, CC transport,
  Stage preview — each with own seek/play/zoom/quality/work-area
  controls and ids (`rel-*`, `cc-*`, stage equivalents). Behaviour
  fixes must land 2–3 times (history shows they do: seek re-anchor,
  pause-on-leave, work-area alignment each touched multiple players).
- **Two look browsers**: Relight preset thumbnails + CC looks grid +
  Stage look sliders (70) + Presets section. Same concept, four
  presentations.
- **Format Options rendered per studio** (Generate, Relight; CC has
  export-mode + LUT instead) — same Output Module, different chrome.
- **Job-folder picker repeated** in Generate/Relight/Stage/CC/CEP
  tabs with per-section state; "same job, no slider wall" link cards
  paper over the absence of a shared project context.
- **Settings/Customize vs per-studio controls**: theme/accent/density
  in Customize; preview quality, guides, scopes per studio.
- **CEP mirrors desktop concepts at panel scale** but with different
  names/order (Generate/Import/Library/Relight Studio/CC/Customize);
  ScriptUI has none of the structure (one column, install-folder and
  Python fields first — plumbing before work).

### 1.6 Geometry risks (why photos keep showing overlap)

- Fixed-height studios inside a scrolling `#content`: only CC opts
  out via `:has()`. Relight/Stage can be scrolled half-off; link
  cards below the studio invite exactly the crushed look.
- `minmax(210px,1fr)` slider grids + 240/340 fixed columns: at
  1280×720 or with Windows 125–150% scaling the centre column is
  the shock absorber; long paths/labels wrap into neighbours.
- Absolutely-positioned overlays (light handles, guides, window
  overlay, grade labels) sized against the stage; zoom/pan transforms
  can push handles outside hit areas.
- No screenshot verification exists (Chromium policy-gated on the
  VM): geometry is jsdom + CSS-math audited only. Every redesign
  phase must therefore ship with *measurable* geometry assertions
  (no element exceeds its region; regions sum to viewport; one
  scrollbar per region) and John's photo remains the visual gate.
- CEP panel is narrow by nature (AE docks it ~300–500px); desktop
  grids copied at panel scale will crush. ScriptUI has no layout
  engine worth the name — grouping + collapse is all it can do.

### 1.7 Installer UI

Healthiest surface: brand, 3 cards (App / Extensions / Your data),
options, progress with real stage, log, Install/Check/Restart.
Keep; restyle only to match new tokens. Its one IA flaw: it is also
reachable as an in-app mode, so "installer" and "Updates section"
overlap — merge conceptually under System (below).

---

## 2. Target information architecture

AE's real lesson is not the grey; it is **outside sections = panels
for kinds of work, inside sections = grouped, collapsible property
trees with the core action always visible**. Adopt that grammar
everywhere, one visual language.

### 2.1 Outside sections (nav), grouped

```
WORK
  Home            (dashboard: recent jobs, queue, system status)
  Generate        (passes)
  Relight         (MBL-look studio)
  Color Correction(MBL-look studio)
  Timeline        (NEW top-level, directly under CC — John's order)
  Stage           (character staging; looks move to CC)
LIBRARY
  Looks & Presets (one browser: CC looks, relight presets, custom)
  Models
SYSTEM
  Extensions      (AE/Blender/Resolve/Fusion/Nuke status + sync)
  Updates         (check/apply, installer mode, changelog folded in
                   as Latest / Archive sub-views, not nav peers)
  Customize       (theme/accent/density/motion/hero)
```

- Nav shows group headings (WORK / LIBRARY / SYSTEM), small caps,
  non-interactive — AE panel-group grammar, kills the flat peer list.
- Latest Update + Update Archive become tabs inside Updates.
- Presets section is absorbed by Looks & Presets (one browser,
  filter chips: Looks / Relight presets / Stack presets / Custom).
- Stage & Looks → Stage. Look application lives in CC; Stage keeps
  a slim "grade in CC" doorway with shared job context.
- Order inside WORK is the pipeline order an AMV editor actually
  runs: Generate → Relight → Color Correction → Timeline → Stage.
  (John specified Timeline under CC; Stage after Timeline keeps
  compositing last.)

### 2.2 Shared project context (the anti-hodgepodge keystone)

One **job context bar** pinned under the nav header in every WORK
section: current job folder (picker once), source clip name,
frames/fps/resolution, pass badges (alpha/depth/normal/basecolor/
roughness/metallic/specular/AO present-or-missing), work area,
render-queue button. Sections read/write the same context; switching
Relight → CC → Timeline never re-asks for the folder. This deletes
four pickers, the link cards, and most "which job am I in" confusion.

### 2.3 Inside sections (every studio, same grammar)

Each WORK studio is a fixed-height region grid, **no page scroll**,
exactly one scrollbar per region:

- **Left rail** (240px): browsers/lists (looks, lights, layers,
  passes) with search + category chips.
- **Centre** (flex): preview stage + transport + scopes dock.
- **Right rail** (320–340px): inspector — selected thing's grouped,
  collapsible property sections, selective-open, changed badges,
  cross-group search. Never a flat slider wall: groups are
  Light / Shadow / Atmosphere / Cel & Line / Post … with the 3–5
  controls used every time outside the fold.
- **Bottom strip**: chain (CC), timeline mini-strip (Relight light
  keyframes), or layer stack summary — the "what runs in what
  order" answer, always visible.
- **Header row**: section title, job context, primary action
  (Render/Export) right-aligned, queue button, overflow menu for
  rare actions (LUT, diagnostics, copy grade…).

Density, type scale, control height, radius, focus ring: one token
set (exists; enforce). Icons: one stroke-icon set, no emoji glyphs
in nav (◆✦☀◐◑ read as AI-generated decoration — replace with drawn
SVG icons in the icon.svg language).

### 2.4 Responsive / scaling rules

- ≥1280px wide: full grid. 1024–1280: right rail overlays as a
  slide-over inspector (Figma pattern), left rail collapses to icon
  strip. <1024: single column, preview sticky top, rails become
  bottom-sheet tabs. Never crush the centre below 480px.
- Honour Windows display scaling by designing in CSS px and testing
  geometry at 100/125/150% equivalents (1920×1080, 1536×864,
  1280×720 viewports).
- Every region: `min-width:0; min-height:0; overflow` declared;
  geometry test asserts no horizontal scrollbar anywhere, ever.

---

## 3. Timeline — top-level design (new section under CC)

Promote the existing engine (`amvfx/timeline.py`: layers, 15 blend
modes, split/trim/ripple, duplicate, opacity keyframes, markers,
transitions, overlays, library, render with work area, host export)
from Relight sub-widget to its own AE-style workspace. No engine
rewrite; this is presentation + shared context.

Anatomy (AE Composition + Timeline, clean-room):

- **Header**: job context, comp name, fps/resolution/duration,
  Render / Queue / Send to AE / Library save-load.
- **Centre-top**: preview (shared player component) with playhead
  frame, safe/guides, layer solo/visibility reflected live.
- **Bottom half — the timeline proper**:
  - Ruler: timecode + frame numbers, work-area bar (draggable
    in/out), markers lane, playhead line spanning all lanes,
    click/drag scrub, zoom slider + fit, snap toggle.
  - Layer lanes (top = front, AE order): each row = visibility,
    solo, lock, colour label, name, kind badge (relight / pass /
    overlay / plate / colour), blend-mode select, opacity with
    keyframe stopwatch, in/out bars draggable, split at playhead,
    duplicate, delete. Selected layer expands to property rows
    (opacity keyframes, transition, relight light keyframes when
    kind=relight) — AE twirl-down grammar.
  - Audio waveform lane pinned at bottom when the job has audio.
  - Keyframe lane: diamonds, drag to retime, easing select
    (linear/smooth/hold) matching engine truth.
- **Right rail inspector**: selected layer's properties grouped
  (Timing / Blend / Effects stack link / Relight settings link),
  "Edit grade in CC" / "Edit lights in Relight" doorways that carry
  layer + frame context.
- **Left rail**: layer sources — passes in job, relit, colour
  render, character plate, clean plate (§6), overlays, library
  timelines; drag or double-click to add as layer.
- Keyboard: Space play, ←/→ frame, I/O work area, S split,
  Ctrl+D duplicate, Delete, Alt+arrows reorder, Home/End.
- Relight keeps only a **mini keyframe strip** for light animation
  (start/mid/end) that deep-links to Timeline; the full layer
  editor leaves Relight, un-crushing it.
- Empty state names the next action ("Generate passes or pick a
  job — layers appear here"), never a blank grid.

Verification: layer ops round-trip through `timeline.py` schema
unchanged; jsdom human-sim drives split/trim/drag/keyframe; geometry
assertions at three viewports; John's AE comparison photo is gate.

---

## 4. Relight + Color Correction — one MBL look, two studios

MBL grammar (from UI research §1): looks browser → preview →
tools grid → bottom chain → inspector. CC already speaks it;
**Relight must be re-skinned to speak the identical grammar** so
moving between them feels like one app:

| Region | Color Correction | Relight (target) |
|---|---|---|
| Left rail | Looks browser (thumbnails on own frame, categories, search) | **Preset browser** — same component: Studio Anime / Sunset / Neon Night / Moonlight / Horror Red / Golden Hour / Anime Window + new reel-inspired presets (§6.4), thumbnails rendered on user's frame, categories (Day / Night / Stage / Neon), search, custom save |
| Centre | Preview + compare + scopes dock | Preview + drag-light handles + before/after (source vs relit) + scopes dock (same component) |
| Right rail top | Tools grid (62 compound effects) | **Light tools grid**: add Point / Spot / Rim / Area-ish (wrap) / Gobo / God rays / Overlay layer — click/drag to add to rig |
| Right rail | Inspector (grouped params) | Inspector: selected light (Position pad + azimuth/elevation/distance, Colour, Intensity, Cone/Wrap, Shadow, Gobo, Animation) then global groups (Ambient & Exposure, Cel & Line, Material response, Atmosphere/Fog, Post) — selective-open |
| Bottom strip | Effect chain (stage-filtered) | **Light rig chain**: light cards in order, bypass/solo/strength(=intensity)/blend for overlays, drag reorder, duplicate/delete/lock — same card component as CC chain |
| Header | Job, frame, load/save stack, Render/Export, Queue | Job context, load/save preset, Render, Queue — same positions |

Rules that make it read "production" not "AI":

- Same card, chip, slider+number, colour-well, group-header
  components in both studios (extract shared renderer components;
  app.js monolith splits by section as phases land — no big-bang
  rewrite, extract-on-touch).
- Numbers always editable beside sliders; drag on preview for
  spatial things (lights, power windows), sliders for scalars.
- Bypass everything: per-light, per-effect, whole-rig, whole-chain
  (hold-`\` before/after in both).
- Dirty/changed badges on groups; reset per group and per control
  (Alt-click, AE grammar).
- No control without a visible effect on preview or a named reason
  (the v0.259 no-silent-no-op rule extends to UI).

Stage gets the same shell (left: characters/plates; centre:
composite preview with XYZ light pad; right: placement/shadow/rim
inspector groups; bottom: layer order) so all four WORK studios
share one skeleton. Generate keeps a form layout (it is a job
setup, not a studio) but inside the same header/context/token
grammar, pass cards left, output module right.

---

## 5. Extension parity plan

Principle: **extensions are the same IA at host scale**, not a
second product. Same names, same order, same grouping; depth
differs, vocabulary doesn't.

### 5.1 CEP panel (AE) — primary extension

- Tabs mirror WORK order: Generate · Import · Relight · Color
  Correction · Timeline · Library · Customize. (Import/Library are
  AE-specific: bringing passes/timelines into the comp.)
- Timeline tab: layer list of the saved timeline + Build in AE
  (existing builder), work-area offset truth, Send/refresh —
  not a full lane editor in a 400px dock; editing stays in desktop,
  building/refreshing in AE. Name that split in the UI.
- Relight tab: preset browser (compact), light list + selected-light
  inspector groups, Render reachable without scroll (fixed chrome
  already). CC tab: stack summary + grade doorway + apply-to-comp
  notes (exact math renders in engine; AE gets controls null —
  say so plainly, as now).
- Match-AE-panel-colour (v0.292 opt-in) becomes default-on with
  opt-out; accents stay AMVFX.
- Geometry: panel min width 320px; rails stack, never crush;
  one scrollbar (active tab) — keep v0.266 fixed chrome.

### 5.2 ScriptUI panel — honest minimal

ScriptUI cannot do studios. Re-scope it as the **quick panel**:
job context (install folder/Python collapsed into "Engine setup"
group, closed by default — plumbing last, not first), Generate,
Import passes, Build relight comp, Build timeline comp, Open
desktop app. Grouped, collapsible, same names. Anything deeper
deep-links to CEP/desktop instead of growing slider walls.

### 5.3 Blender / Resolve / Fusion / Nuke

- Same vocabulary in importer UIs: job context, passes, relight,
  colour, timeline, plate/clean-plate; manifest-exclusive loading
  (exists); version stamp + sync status visible (exists).
- Blender: N-panel categories mirror WORK (Generate/Relight/
  Timeline/Stage) instead of one panel list; compositor/VSE stack
  builders keep names from desktop Timeline.
- Resolve: script menu entries grouped; Fusion/Nuke layouts keep
  layer names/blends identical to desktop timeline (exists; pin by
  test).

### 5.4 Installer / updater

Keep structure; adopt new tokens/icons; Extensions card lists each
host with version + sync state (one labelled row per host, no
Errno 13 raw text — per-user fallback named). Updates section in
app and installer mode share copy.

---

## 6. Poisson clean-plate + 3D background (reel feature plan)

Reel claim, restated cleanly: remove the character, inpaint the
background as a **clean plate** (Poisson blending so the fill
matches surrounding gradients), estimate **real background depth**
so wide shots get parallax/relightable 3D background instead of a
flat card, render in Cycles with convex-extruded geometry. Creator
claims (VRAM, speed) unverified; Windows-only tested. We build the
workflow from our own passes, clean-room.

### 6.1 What exists today

- Character plate (`character_plate.py`): alpha-isolated character +
  passes, staging-ready, provenance. (Foreground half of the reel
  workflow — done.)
- Character Stage (`character_stage.py`): contact ellipse + floor
  cast shadow, XYZ light, rim matched to plate, depth placement,
  multi-character. (Compositing half — done, 2.5D.)
- Z-Stack (`zstack.py`): depth-sliced layers + AE comp. (Parallax
  stepping stone — flat slices, not a mesh, background still
  contains the character.)
- Depth/normal/alpha passes; DA3 + Lotus-D catalogued unwired with
  licence notes (DA3 Mono/Base Apache-2.0, Large/Giant CC-BY-NC;
  Lotus-D Apache-2.0, Lotus-2 FLUX trap). RAFT BSD-3 catalogued for
  temporal consistency, unwired.
- Relight: gobo, god rays, shadow tint, alpha bypass (whole-scene
  relight), overlays, presets incl. Anime Window.

### 6.2 What's missing

1. **Clean plate generation**: character-removed background.
   Poisson inpainting (solve Laplace/Poisson over alpha hole with
   boundary gradients from surrounding pixels; multi-scale/pyramid
   for large holes; temporal fill from neighbouring frames where
   the background is revealed — anime pans make this powerful).
   Pure NumPy/SciPy-free implementation (conjugate-gradient or
   multigrid on CPU; GPU optional later). Quality gate: hole-size
   warning, edge-bleed check, before/after wipe in UI.
2. **Background depth**: run depth model on the *clean plate*
   (not the character frame) → background depth/normal passes;
   wide-shot mode keeps full frame instead of character crop.
3. **Convex extrude / mesh**: depth → displaced mesh (grid mesh,
   convex-hull-ish skirt at silhouettes to hide stretching),
   exported for Blender (Cycles relight WIP-labelled today) and as
   AE 3D layers / Z-Stack v2. Mesh simplification + UV = screen
   space; provenance in manifest.
4. **Wide-shot staging**: Stage gains Background layer (clean plate
   + depth) behind character plate; camera pan = parallax preview;
   relight applies to background mesh shading (normal-based) so
   gobo/rays fall on the room, not just the character.
5. **Temporal stability**: clean plate per frame flickers; options
   — single hero-frame plate + tracking offset, RAFT-flow-warped
   fill, or per-frame with temporal smoothing. Ship hero-frame +
   offset first (anime backgrounds are often static/panning).

### 6.3 UI placement

- Generate: pass option "Clean plate + background depth" (needs
  alpha; warns on hole size).
- Timeline: Clean Plate and Background 3D as layer kinds.
- Stage: Background section (plate picker, depth strength, camera
  pan preview, extrude export to Blender).
- Relight: "Relight background" toggle (alpha-bypass already
  relights whole scene; background-depth mode shades the room
  behind the character separately from the character rig).

### 6.4 Presets from the reel (clean-room equivalents)

Red Key, Window (have Anime Window — refine), Stage Spot, Night
Rim, Dual Rim, Cyberpunk: implement as relight preset data
(lights/gobo/tint/post) rendered on user's frame in the preset
browser. Names are generic lighting terms; no copied values —
tune on our own test clip, label as AMVFX presets.

### 6.5 Honesty rules

- No VRAM/speed claims until benchmarked on John's GPU; label
  Cycles path WIP until verified in his Blender.
- DA3/Lotus wiring only after licence re-verified + benchmark vs
  incumbents on John's clip (standing model rule).
- Clean plate is inpainting, not recovery: UI says "filled
  background — check edges on wide moves".

---

## 7. Phased implementation queue

Continuous schedule (John, 2026-12-24): research → implement →
verify loops through the day, not four small bundles. Each phase
lands as its own version(s), local until John's exact-range tap.
Research note appended per phase (sources + verdicts) in
`docs/UI_RESEARCH_2026-12-20.md` addenda or dated research docs.

**Phase 0 — Design tokens + shell (foundation).**
Grouped nav (WORK/LIBRARY/SYSTEM), drawn SVG nav icons, job context
bar, header grammar, Updates absorbs Latest/Archive, Presets →
Looks & Presets shell, Stage rename. No studio internals move.
Verify: jsdom nav/context sim, geometry at 3 viewports, human-sim
click sweep, suite green. John gate: nav screenshot/photo.

**Phase 1 — Timeline top-level.**
New section under CC; move timeline editor out of Relight into
§3 anatomy; shared player component extracted (Relight/CC/Timeline
use it); Relight mini keyframe strip + deep link; library +
host-send in header. Engine/schema unchanged.
Verify: timeline round-trip tests unchanged, human-sim layer ops,
geometry, keyboard map test. John gate: compare vs AE timeline.

**Phase 2 — Relight MBL re-skin.**
Preset browser component shared with CC looks; light tools grid;
rig chain bottom strip (shared chain card); inspector groups;
before/after hold; scopes dock shared. All existing settings
reachable, none duplicated; preset-click regression test stays.
Verify: settings round-trip (every control maps to engine key),
human-sim, geometry. John gate: Relight + CC side-by-side photos.

**Phase 3 — CC polish to match + Stage shell.**
CC header/overflow tidy, inspector group badges, chain card = rig
card; Stage onto studio skeleton; Generate header/context grammar.
Verify as above. John gate: four-studio tour photos.

**Phase 4 — Extension parity.**
CEP tab order/names + Timeline tab + match-AE default; ScriptUI
quick-panel regroup; Blender N-panel categories; installer tokens.
Verify: node --check, CEP jsdom sim, host-manifest tests; real
AE/Blender = John's machine. John gate: AE panel + Blender photos.

**Phase 5 — Clean plate + background depth.**
Poisson inpaint module + tests (synthetic holes, gradient-boundary
assertions), Generate option, manifest/provenance, Stage background
layer + pan preview, Timeline layer kinds, reel presets.
Verify: unit + visual wipe on test clip (VM-rendered frames sent to
John), suite. John gate: his clip, wide shot.

**Phase 6 — Background mesh / Cycles path.**
Depth→mesh export, Blender build (mesh + character + lights),
AE 3D/Z-Stack v2, WIP labels until John's Blender verifies.
Verify: mesh stats tests, mock-Blender; real Cycles = John.

**Standing per phase:** research first (official docs + reference
images/video; flag creator claims), core-first (fix wiring before
adding), no new looks/effects count-chasing, batch report at day
end with one push tap, marketplace/FUNDING never in manifest.

---

## 8. Out-of-the-box opportunities (beyond John's list)

1. **Shot-based project model**: a job is one clip; AMV work is
   many shots. Project = shot list (scene-cut detection exists),
   each shot inherits rig/grade/timeline, render-all queue. This
   is the difference between a pass tool and an AMV tool.
2. **Grade/rig continuity across cuts**: match-shot (exists as CC
   gallery match) promoted to "apply rig+grade to all shots,
   per-shot trim" — the feature editors actually pay for.
3. **Preview render cache with hash invalidation**: relight/CC
   preview frames cached by settings hash; scrubbing a graded
   timeline becomes playback, not re-render. (Drag preview already
   ~25× faster via cache; formalise it.)
4. **Pass-health diagnostics view**: alpha edge quality, depth
   polarity/range, normal convention, flicker metric per pass —
   "why does my relight look wrong" answered before render.
5. **Temporal consistency tools**: RAFT-warped alpha/depth
   smoothing toggle with before/after flicker meter; anime line
   boil is the #1 pass artifact.
6. **One-click AE round-trip**: Send to AE → edit → "Refresh from
   AE" reads comp layer order/opacity back into timeline schema.
   Bridge exists one-way; close the loop.
7. **Render farm at home, honestly**: queue across idle LAN
   machines is a known proposal — defer until shot model lands;
   single-machine queue + resume exists.
8. **Accessibility as feature**: full keyboard operation of
   timeline/chain (partially exists), focus-visible everywhere,
   reduced-motion/forced-colors (exists) — market it; pro tools
   are bad at this.
9. **Preset/look interchange**: `.amvfxlook` / rig files with
   thumbnails + version + licence note, importable in CEP —
   community sharing without a server.
10. **Guided first job**: 3-step wizard (clip → passes → relight
    preset) using the user's own clip end-to-end in under a
    minute; empty states already name next actions — connect them.

---

## 9. Verification doctrine (every phase)

- jsdom human-simulation: click/edit/key sweep, zero uncaught
  errors (624-click precedent).
- Geometry assertions: regions sum to viewport, one scrollbar per
  region, no horizontal overflow, centre ≥480px, at 1920×1080 /
  1536×864 / 1280×720.
- Settings truth: every visible control round-trips to an engine
  key; no silent no-ops; dirty badges accurate.
- Full suite excl. bpy + node --check (desktop/CEP/ScriptUI).
- **John's machine is the visual/GPU/host gate.** Nothing is
  "done" from VM evidence; reports say built / pushed / awaiting
  his test, with exact checks and photo asks.
