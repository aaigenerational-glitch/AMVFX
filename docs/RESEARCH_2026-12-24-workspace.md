# Research log — 2026-12-24 (unified workspace, Phase 1)

Clean-room only: workflow and layout patterns were studied, and
no code, assets, icons, screenshots or text were copied from any
reference below. Vendor and creator marketing claims (speed,
quality, ease, feature superiority) are unverified and were not
used as evidence; only the observable workspace geometry and
interaction grammar informed these verdicts.

## Why this exists — John's photos, 2026-12-24 16:59 EST

John's five photos of v0.300.0 and his verdict on v0.295–v0.300
("You haven't changed anything though you've seen the
references") define the failure this phase must fix. Per the
audit in `docs/UNIFIED_WORKSPACE_PLAN_2026-12-24.md`:

- **Color Correction:** the centre preview collapses to zero
  height — banner, history and gallery stack above it in the
  same column and starve the one flexible child.
- **Relight:** the preview is squeezed to a thin strip by
  snapshots/history inserted above the player, with more
  controls below the grid pushing the section into page scroll.
- **Stage:** the centre reads as empty placeholder text until a
  composite is manually built; no source frame shows by default.
- **Generate:** one long scrolling panel flow; the preview
  scrolls away. It never received fixed regions.
- **Timeline:** the one good surface — preview dominant, side
  rails, lanes always visible. This is the model to generalise,
  not replace.

Common disease: page replacement per mode, auxiliary panels
competing with the preview for the same column, and page-level
scroll. The verdicts below remove all three structurally rather
than restyling them.

## Verdict — the fixed frame

One workspace, fixed regions, no rooms. The layout is a frame
that never reflows into a different page:

- **Fixed `100dvh` frame.** The app occupies exactly the
  viewport height. The page itself never scrolls; there is no
  document flow to fall into.
- **Top bar, 48px, shallow mode tabs only.** Mode tabs in the
  top bar swap the right inspector deck and nothing else — they
  do not replace the page, move the preview, or reset the
  timeline. Shallow means one level: no nested room navigation.
- **Left sources/layers rail, 248–288px, collapsible to a 48px
  rail.** Sources and layers live here permanently. Collapsing
  gives the width to the preview; it never removes the region
  from the frame.
- **Centre: a single programme preview, protected minimum,
  letterboxed, thin transport.** One preview only, always
  showing the current frame, with a protected minimum size that
  auxiliary panels cannot starve — the direct fix for the
  Color Correction / Relight collapse in John's photos. The
  image letterboxes inside its region instead of distorting or
  pushing siblings. Transport is a thin strip under the
  preview, not a panel.
- **Right inspector, 320–368px, tabs in place:
  Relight | Stage | Color | Generate | Export.** Switching
  mode swaps this deck in place; centre and bottom do not
  move. This is the properties-panel pattern (see References):
  one inspector, context swapped, workspace stable.
- **Bottom timeline, full width, 208–280px, resizable
  160–360px, never disappears.** The timeline spans the whole
  frame width under left rail, preview and inspector alike.
  It can be resized within its bounds but has no hidden state
  and no mode in which it is absent — John's direction that
  the timeline is always present, and the one surface his
  photos already approved.
- **Internal scroll only.** Any region whose content exceeds
  its box scrolls inside itself. No region grows the frame,
  pushes the preview, or creates page scroll.
- **8px grid; control rows 28–36px; region headers 32–36px.**
  One spacing scale and capped row/header heights, so density
  comes from alignment, not from shrinking targets or stacking
  extra chrome above the preview.

## Rejected patterns

- **Rooms / page replacement.** A mode that swaps the whole
  page (the current Generate/Relight/Stage behaviour) loses
  the preview, the timeline, or both, and is what John's
  photos show failing. Modes swap the inspector deck only.
- **Dual monitors / dual preview.** No source-plus-programme
  pair competing for centre width. One programme preview,
  protected; comparison belongs inside it (before/after),
  not beside it.
- **Free docking drift.** Freely draggable/dockable panels
  drift into overlapping, unrecoverable arrangements — the
  hodgepodge failure mode. Regions are fixed; the only
  adjustments are the left-rail collapse and the bounded
  timeline resize. A layout lock/reset (Kdenlive pattern,
  below) is the escape hatch, not free docking.
- **Node graph in the bottom region.** The bottom is the
  timeline, permanently. A node graph there would displace
  the one always-present surface John directed; node-style
  views, if ever added, do not take the timeline's region.
- **Colour wheels in a lower-third.** Wheels belong in the
  right Color inspector deck, sized to that column. A
  lower-third wheel deck would steal timeline height and
  reintroduce region competition.

## References — what was taken, what was not

Patterns only, clean-room; no code or assets copied from any
of these, including the open-source ones.

- **After Effects workspaces/panels** —
  https://helpx.adobe.com/after-effects/desktop/get-started/get-familiar-with-the-interface/workspaces-panels-viewers.html
  Taken: the overall frame grammar John asked for — sources/
  project left, viewer centre, docked inspector right,
  timeline full width at the bottom, workspaces as arrangements
  of one frame rather than separate pages. Not taken: free
  panel docking and column sprawl (see Rejected).
- **DaVinci Resolve, Color page** —
  https://www.blackmagicdesign.com/products/davinciresolve/color
  Taken: fixed regions with one deck at a time and a dominant
  viewer; discipline about what is always on screen. Not
  taken: page-per-task room switching, node graph as a
  primary/bottom surface, lower-third wheels. Resolve's own
  capability and performance claims on that page are vendor
  marketing, unverified.
- **Magic Bullet Looks** — https://help.maxon.net/mb/en-us/
  Taken: inspector-deck grammar for the Color tab — a tool
  chain whose selection swaps the inspector in place beside a
  dominant preview. Not taken: modal apply/cancel behaviour;
  AMVFX stays live and non-destructive. Product claims in the
  help/marketing material are unverified.
- **Nuke Properties panel** —
  https://learn.foundry.com/nuke/content/comp_environment/properties_panel/properties_panel.html
  Taken: the single properties/inspector panel whose contents
  swap with selection while the viewer and timeline stay put —
  the direct model for the right-hand
  Relight | Stage | Color | Generate | Export deck.
- **CapCut** (no URL supplied with the verdicts; pattern
  reference only). Taken: shallow top-level mode tabs that
  swap the side panel without replacing the editing surface,
  and a preview that never leaves the screen. Not taken:
  consumer-template sprawl. Any CapCut feature/speed claims
  are marketing, unverified.
- **darktable module reference** —
  https://docs.darktable.org/usermanual/4.6/en/module-reference/
  Taken: a stacked module list in a fixed side column beside
  a dominant centre image, each module expanding in place —
  the density model for inspector sections. Not taken: its
  room/view switching.
- **Shotcut** — https://shotcut.org/
  Taken: preview dominance — the player is the largest,
  always-visible element and panels arrange around it, never
  over or instead of it. (Site claims unverified; geometry
  only.)
- **Blender editor areas** —
  https://docs.blender.org/manual/en/latest/interface/window_system/areas.html
  Taken: editor-type swap in place — a region keeps its
  bounds and swaps its contents, which is exactly the right
  inspector's behaviour. Not taken: arbitrary area splitting/
  joining, which is free docking drift by another name.
- **Kdenlive** — https://docs.kde.org/stable5/en/kdenlive/kdenlive/
  Taken: layout lock and reset — a known-good arrangement the
  user can lock and restore in one action, instead of
  recovering from drifted panels by hand.
- **Olive** — https://github.com/olive-editor/olive
  Taken: confirmation that a hybrid timeline-plus-inspector
  frame is a workable open-source editor shape. Patterns
  only; no code copied.
- **Natron** — https://github.com/NatronGitHub/Natron
  Taken: viewer-plus-properties discipline from a node-based
  compositor, as evidence the inspector-swap pattern survives
  even where the graph is primary elsewhere. Not taken: the
  node graph as a bottom/primary region. No code copied.

## Phase 1 acceptance shape

The frame above is the spec Phase 1 builds to: `100dvh`, 48px
top bar with inspector-swap mode tabs, 248–288px left rail
(48px collapsed), protected letterboxed centre preview with
thin transport, 320–368px right inspector
(Rilight | Stage | Color | Generate | Export), full-width
208–280px timeline (resizable 160–360px, never hidden),
internal scroll only, 8px grid with 28–36px rows and 32–36px
headers. It is verified against John's 2026-12-24 photos by
negation: in every mode the preview is present and dominant,
the timeline is present, and nothing scrolls the page. Until
John sees it on his machine, this is a research verdict, not
a shipped fix.

## Phase 5 extension parity — research verdicts (2026-12-24 evening)

Clean-room patterns only; vendor/aescripts ease claims are
marketing and unverified.

- **Adopt: same five mode names/order everywhere** (Generate/
  Relight/Stage/Color/Export), same section names, same primary
  action per mode; preview/timeline only on desktop, host-native
  preview/timeline in AE/Blender. Resolve's left-to-right page
  order over shared state validates the ordering
  (https://www.blackmagicdesign.com/products/davinciresolve);
  reject Resolve's full page-swap for desktop, where preview+
  timeline staying mounted is the differentiator.
- **Adopt: CEP sticky mode header + collapsible sections**,
  theme-aware via host sync, framework-light markup for a later
  UXP port (Adobe is retiring CEP for UXP/Spectrum:
  https://developer.adobe.com/uxp/migration-center/uxp-for-cep-devs/technical-migration-guide).
  aescripts norm is resizable dockable panels with collapsible
  sections (e.g. https://aescripts.com/pathprep/, vendor claim
  unverified). **Reject** embedding a second preview/timeline in
  the AE panel (host already provides both; playhead desync
  risk) and hover-only drawers from Magic Bullet Looks
  (undiscoverable in narrow panels); adopt Looks' tool-chain +
  inspector grammar only
  (https://help.maxon.net/rg/en-us/Content/html/03-MBL-overview-of-looks-interface.html).
- **Adopt: ScriptUI reduced parity, same vocabulary** — mode/
  section names identical, single column, no fake CEP drawers.
- **Adopt (Phase 6): Blender one AMVFX tab, modes as panels**
  with non-active DEFAULT_CLOSED, native layout rows inheriting
  theming (https://docs.blender.org/manual/en/3.0/interface/window_system/tabs_panels.html);
  reject custom-drawn UI and embedded preview/timeline.
- Audit finding driving Phase 5: the Phase 4 export-pieces
  manifest was write-only for AE/Blender/Resolve (only
  Fusion/Nuke consumed it) despite docs claiming otherwise;
  Phase 5 wires AE + Resolve conversion and corrects the claim,
  Blender Export section is Phase 6.

## Phase 6 Blender Export section — research verdicts (2026-12-24 evening)

Clean-room patterns only; vendor ease claims are marketing
and unverified.

- **Adopt: VSE strips as the export-pieces stack, no effect
  strips.** Blender Python API 4.5:
  `StripsTopLevel.new_image/new_movie(name, filepath, channel
  1–128, frame_start)`
  (https://docs.blender.org/api/4.5/bpy.types.StripsTopLevel.html)
  and `Strip.blend_type` (REPLACE/MULTIPLY/SCREEN/ADD/OVERLAY/
  SOFT_LIGHT/HARD_LIGHT/DIFFERENCE/ALPHA_OVER etc.) +
  `blend_alpha` 0–1
  (https://docs.blender.org/api/4.5/bpy.types.Strip.html).
  Verdict: VSE strips natively carry blend+opacity, so export
  pieces map 1:1 to strips (one channel per piece, guides
  muted below the chain) without effect strips; the existing
  Timeline Stacks builder already does exactly this, so Phase
  6 feeds it the converted document instead of building a
  second stack builder. Compositor chain likewise reuses the
  Timeline Stacks AlphaOver/Mix builder.
- **Adopt now: one AMVFX tab, mode sections as native layout
  boxes in desktop order** (Generate/Relight/Stage/Color/
  Timeline/Export), native rows inheriting theming; reject
  custom-drawn UI and embedded preview/timeline (Phase 5
  verdict stands). Stage box moved ahead of Color to match
  desktop order; Library entries stay inside the Timeline
  box and no empty Customize box is invented.
- **Defer: subpanel split with DEFAULT_CLOSED.** Official
  Panel docs confirm `bl_parent_id` makes a sub-panel and
  `bl_options = {'DEFAULT_CLOSED'}` starts it collapsed
  (https://docs.blender.org/api/3.1/bpy.types.Panel.html).
  Splitting the single 7k-line panel into per-mode subpanels
  changes draw/poll/registration behaviour that cannot be
  verified without a real Blender, so it waits for John's
  Blender check of the box layout first; the section order
  and names already match what subpanels would carry.
- Audit finding driving Phase 6: Blender was the last host
  whose export-pieces route was a CLI detour
  (`timeline import-pieces` convert, then Timeline Stacks);
  Phase 6 removes it. WIP - experimental, may not work yet
  until John imports in real Blender.

## Production-ready audit — research verdicts (2026-12-25 overnight)

Clean-room; vendor/creator claims unverified, official docs only.

- **Adopt: one render, multiple named outputs with status**
  (Adobe render basics: one comp, one or more output modules,
  Queued/Needs Output/Failed —
  https://helpx.adobe.com/pl/after-effects/using/basics-rendering-exporting.html).
  Applied this cycle as staged export-pieces publish: a cancel
  or failure must never leave a manifest describing a
  half-overwritten mix; mode/group switches remove stale
  managed pieces, user files untouched.
- **Adopt (plan): CEP→UXP migration seam.** Adobe UXP OutputModule
  API is AE 27.0+ (https://developer.adobe.com/after-effects/uxp/after-effects-api/outputmodule);
  CEP disabled-by-default Dec 2028, removal Dec 2029, ScriptUI
  expected to keep working
  (https://blog.developer.adobe.com/en/publish/2026/11/uxp-plugin-support-comes-to-after-effects-public-beta-now-open).
  Keep CEP working, no new CEP-only features without a seam.
- **Adopt: modifier-vs-strip timeline semantics** (Blender 5.2
  compositor strips vs modifiers,
  https://docs.blender.org/manual/en/5.2/compositing/usage.html;
  selection-driven strip creation, 0–1 Effect Fader,
  https://docs.blender.org/manual/en/5.2/video_editing/edit/montage/strips/compositor.html).
  Reject free-form node graph in AMVFX.
- **Adopt: Looks anatomy already the CC bar** — preset drawer,
  hover preview on the user's clip, tool chain, Strength
  (https://help.maxon.net/rg/en-us/Content/html/03-MBL-overview-of-looks-interface.html,
  https://help.maxon.net/rg/en-us/Content/html/05-MBL-looks-drawer.html);
  explicit Input/Output colour blocks
  (https://help.maxon.net/rg/en-us/Content/html/07-MBL-color-management.html)
  queued. "300+ presets work perfectly on any footage" is
  marketing, unverified.
- **Verified already matching: Beeble pass/EXR naming**
  (Source/Alpha/Normal/Basecolor/Roughness/Specular/Metallic/
  Depth, 16-bit float linear —
  https://docs.beeble.ai/beeble-studio/vfx-pass-generator,
  updated 2026-12-08). "Pixel-perfect / artifact-free" claims
  unverified, no benchmark on John's clip. Reject cloud/credit
  model; AMVFX stays local/free.
- **Reject for core: Laminar optical-flow retiming**
  (https://laminarfx.com/free-after-effects-plugins); depth+
  normals host effect only confirms pre-wired host import is
  the acceptance test. Speed multipliers unverified.
- Audit gaps named, not hidden: CEP/ScriptUI parity, Blender/
  Resolve defaults, updater/installer preservation and
  CLI-vs-desktop parity slices were not completed this cycle;
  suspected stale relight preview on depth-polarity-only change
  queued. John's AE/Blender/Resolve retest remains the gate.

## Production-ready audit — research verdicts (2026-12-25 early)

Clean-room; vendor/creator claims unverified, official docs only.

- **Verified: near-white is the relight depth convention.**
  Maxon Scene Light (official): custom Depth Pass "Near areas
  should be white and far areas black. If your pass is the other
  way round, apply an Invert effect"; Normal pass camera-space,
  x=red/y=green/z=blue, z inverted toward camera
  (https://help.maxon.net/rg/en-us/Content/html/02-Scene-Light_passes.html).
  AMVFX internal depth (1=near) and near-white default already
  match; near-black export stays the opt-in for hosts expecting
  0=near (e.g. Blender Z/Defocus treat larger as farther).
  Applied this cycle: the live-preview cache now keys on the
  manifest polarity, so the preview can never silently show the
  opposite convention after a polarity-only change.
- **Queued, not adopted yet: explicit Input/Output colour
  blocks in CC.** Magic Bullet Looks Custom colour management
  adds Input/Output blocks at both ends of the Tool Chain with
  input/output/display transforms; inside another colour-managed
  host, input and output should match ("Same as Input")
  (https://help.maxon.net/rg/en-us/Content/html/07-MBL-color-management.html,
  https://help.maxon.net/rg/en-us/Content/html/15-MBL-framework-and-tutorial.html).
  AMVFX CC is sRGB in/out today; an honest Input/Output block
  pair naming that (no fake ACES) is the adoptable slice.
  "300+ presets work perfectly on any footage" remains
  marketing, unverified.
- Audit finding driving this cycle: two preview caches keyed on
  less than what decides their output (preview passes without
  manifest polarity; stage alpha-1024 without character
  content). Both fixed + regression-tested. CEP/ScriptUI,
  Blender/Resolve defaults, updater/installer preservation and
  CLI-vs-desktop parity slices remain uncovered, named not
  clean. John's AE/Blender/Resolve retest remains the gate.

## Morning cycle — model discovery + Input/Output blocks (2026-12-25)

Clean-room; vendor/creator claims unverified, licence pages and
official docs only.

- **Adopted (queued slice, now built): MBL Input/Output colour
  blocks.** Maxon Custom colour management adds Input/Output
  blocks at both ends of the Tool Chain; inside a colour-managed
  host input and output should match
  (https://help.maxon.net/rg/en-us/Content/html/07-MBL-color-management.html).
  AMVFX v0.311.0 ships fixed Input/Output blocks declaring the
  frame-value transfer (sRGB / Linear / Rec.709); the chain
  grades in sRGB working values, default sRGB->sRGB identity.
  Transfer only — Rec.709 shares sRGB primaries, so no gamut
  mapping or ACES is claimed. "300+ presets work perfectly on
  any footage" remains marketing, unverified.
- **Depth: no change.** Depth Anything 3 Small/Base/Mono-Large/
  Metric-Large Apache-2.0 vs Large/Giant/Nested CC-BY-NC-4.0
  re-verified across the official repo table summaries and HF
  cards; DA3-LARGE-1.1 labels still conflict (repo CC-BY-NC,
  HF card Apache-2.0) so it stays excluded
  (https://huggingface.co/fastforks/depth-anything-3,
  https://www.ultralytics.com/blog/best-depth-estimation-models).
  Already catalogued; wiring still needs a user-clip benchmark
  vs DA2-Small, not a licence re-check.
- **PBR: Comfy Tatami already catalogued; normal-convention
  conflict flagged.** Apache-2.0 five texture LoRAs (no
  metallic) re-verified in secondary coverage
  (https://framesfield.com/wire/2026-12-20-comfy-tatami-apache-2-pbr-materials);
  one hands-on test reports the normal map is OpenGL green-up
  despite DirectX wording in the announcement
  (https://ai-game.dev/blog/comfy-tatami-pbr-material-maps) —
  unverified conflict, must be settled on a known-slope texture
  before any wiring, or AMVFX normals would light inverted.
- **Alpha: reject new BRIA video matting.** VRMBG-3.0
  (autoregressive BiRefNet-based video alpha) and RMBG-3.0 are
  non-commercial/gated; MatAnyone 2 remains S-Lab
  non-commercial (https://www.raydance.ai/blog/background-removal-models-compared).
  BiRefNet MIT remains the commercial-safe incumbent; no new
  permissive video-matting model found this scan.
- Audit slice touched: updater/installer preservation read
  (user data in ~/.amvfx outside payload, node_modules/icons
  restored, zip-slip/core-item guards present) — no defect
  reproduced, so no change claimed. CEP/ScriptUI, Blender/
  Resolve defaults and CLI-parity slices remain uncovered,
  named not clean. John's AE/Blender/Resolve retest and CC
  visual check remain the gate.

## Anchor cycle — host defaults + CLI parity (2026-12-25)

Clean-room; vendor/creator claims unverified, official docs
only.

- **Blender VSE defaults verified:** strip `blend_type`
  default is `ALPHA_OVER`, `blend_alpha` 1.0 (official API
  docs, https://docs.blender.org/api/4.5/bpy.types.Strip.html).
  AMVFX VSE builder already sets both explicitly — clean.
  The audit instead found compositor timing written to the
  wrong API surface (`image_user`), base-layer fac/blend
  dropped, viewport-only hiding of the default Cube/gizmos,
  and silent VSE sequence/audio fallbacks — all fixed
  v0.312.0, mock/static verified only.
- **Fusion Loader timing:** Global In/Out (placement) and
  Trim (source portion) are separate decisions; extending
  Global past available frames auto-holds first/last frame
  (https://jayaretv.com/fusion/loader-node/,
  https://tryuncle.com/learn/davinci-resolve/davinci-resolve-fusion-mediain-vs-loader).
  AMVFX already sets both explicitly — clean. Audit found
  Resolve timeline resolution never applied, colour overlays
  vanishing silently, Fusion base blend dropped — fixed
  v0.312.0.
- **CLI parity:** relight record output settings and
  lite/GPU-pass coherence fixed v0.312.0. Remaining named
  gaps (not clean): pass-tool params unreachable from CLI,
  no CLI colour-stack render, CLI ignores saved app settings
  and custom relight presets, stage alpha-quality 512 no-op.
- **CEP/ScriptUI defaults read:** gpu profile default is
  deliberate (all passes on) with remembered-settings
  restore — no defect reproduced this cycle.
