# Unified Workspace Plan — 2026-12-24

John's direction (2026-12-24 16:59 EST, 5 photos of v0.300.0): ONE big
workspace like After Effects with built-in relight/staging/CC. Timeline
always present; open Relight → Stage (alpha, replace background) → back
to Relight (lights emulate character shadow by direction) → Color
Correction/Looks finish → back to Timeline, export all layers/overlays/
pieces. Spacious, big preview centre ALWAYS showing, no scrolling, no
feature sprawl, preview never gone. Verdict on v0.295–0.300: "You haven't
changed anything though you've seen the references." Timeline photo is
the one good surface; every other window fails the same way.

## 1. Audit — why the preview collapses (exact causes)

Renderer: `desktop/renderer/index.html` (1,748 lines, 13 sections),
`app.js` (21,036 lines — studios are REARRANGED at runtime by JS moving
existing DOM nodes), `styles.css` (2,690 lines, ~15 appended era blocks;
later blocks override earlier by source order).

### Color Correction — preview height = 0 (photo 1)
Centre column (`.cc-centre`, styles.css:464 `overflow:hidden`) is a flex
column whose children in DOM order (index.html ~1020–1240) are:
toolbar → draft-recovery banner → draft status → snapshots → history
`<details>` → **gallery stills block** → `.cc-stage` (the preview,
styles.css:472 `flex:1;min-height:0`) → scopes dock → status.
Every sibling is content-sized and non-shrinking; the preview is the only
`flex:1;min-height:0` child, so it absorbs ALL leftover space — and with
banner+history+gallery open there is none. The preview is not hidden by a
bug; it is starved by design: auxiliary panels were stacked ABOVE it in
the same column. Photo shows exactly that: banner/history/gallery fill
the centre, no image anywhere.

### Relight — preview squeezed to a strip (photo 5)
`buildMblLayout()` (app.js:8955) moves `#rel-player` into `.mbl-centre`,
then `initBundle22()` (app.js:14447) inserts snapshots+history panel
ABOVE the player ("above the preview, so Focus preview keeps them").
Centre also carries toolbar, scopes wrap, progress, status, result image.
`.mbl-centre .player{flex:1;min-height:190px}` (styles.css:804) with
stage floor 130px, dropping to 140/92px at ≤760px height (styles.css:
1055) — floors designed so nothing clips, which instead guarantee the
preview becomes a ~92–130px strip once history/snapshots/toolbar take
their share. Below the grid, rig chain + mini strip + CC doorway card
push the section into page scroll. Same disease as CC.

### Stage — empty centre (photo 3)
Centre shows placeholder text + scopes dock; composite only exists after
picking character+plate and pressing Composite preview. No source frame
is shown by default, so the biggest region reads as void. Chain cards
carry paragraph-length disabled-reasons — text sprawl where controls
should be.

### Generate — scroll wall (photo 4)
One long `.panel` flow: player, pass cards, format options, tools…
No fixed regions; preview scrolls away. The only section never given
the studio skeleton.

### Timeline — works (photo 2)
`.tl-workspace` grid + `#tl-editor-host` bottom (styles.css Phase 0+1
block): preview `flex:1` with NOTHING stacked above it except transport
below; sources/inspector are side rails; lanes always visible. This is
the proof the grammar works when the centre column contains only
preview+transport. The unified workspace generalises THIS layout.

### Structural causes (all sections)
1. **Centre column is a dumping ground.** Every feature bundle appended
   its panel above/below the preview in the centre (history, snapshots,
   gallery, scopes, status, result). Preview = remainder.
2. **Five studios, five players, five state silos.** Generate/Relight/
   Stage/CC/Timeline each own a preview element (`gen-video`,
   `rel-video`, `stage-img`, `cc-after`, `tl-preview`), transport,
   job field (job-context bar syncs rel/cc only, app.js:20452),
   toolbar, chain strip. Switching sections = leaving the workspace.
3. **Runtime DOM rearrangement.** Layout exists only after JS moves
   nodes; index.html order ≠ visual order; CSS era-blocks fight.
   Geometry tests asserted column widths, never preview AREA — so
   "centre ≥480px wide" passed while preview height was 0.
4. **Rails stack ≤1380px** into page scroll — at John's scaling the
   "no scroll" promise silently lapses.

### Engine capabilities already present (reuse, don't rebuild)
- `amvfx/timeline.py`: schema-1 layers, 15 blend modes, split/trim/
  duplicate/reorder, keyframed opacity, markers, work area, overlays
  (clean/render/apply), per-layer effects, relight layers interpolate
  light animation, `render_timeline` sequence export, library
  `~/.amvfx/timelines/`, host export AE/Blender/Resolve/Fusion/Nuke.
  **Gap:** render exports the COMPOSITE only; no "export every layer/
  overlay/pass as separate pieces" (per-layer sequences + manifest).
- `amvfx/character_stage.py`: alpha-isolated character, contact ellipse
  + floor cast, `light_shadow_geometry(light_position)` (line 305) —
  XYZ light → shadow direction/length/softness already computed.
  **Gap:** stage shadow direction is driven by its own XYZ pad, not by
  the Relight rig key light. One light should drive both.
- `amvfx/clean_plate.py` (v0.299): Poisson clean plate + bg depth +
  bg-lit plate tied to rig key azimuth/elevation. Stage "Use clean
  plate" doorway exists.
- Relight all-passes engine, CC effects engine (62 effects/342
  settings), character plate export, Z-Stack/depth-mesh WIP.
- State sharing today: job-context bar (rel/cc fields), shared preset
  browser component, timeline layers reference job passes/relit/CC.
  No single project state object; each studio re-derives from fields.

## 2. Target: one Workspace

Nav becomes: **Workspace** (the app) · Library (Looks & Presets,
Models) · System (Extensions, Updates, Customize). Home folds into
Workspace empty-state + recent projects in left rail. Generate /
Relight / Stage / Color Correction become **modes** inside Workspace —
inspector + left-rail content swap; preview, timeline, transport,
playhead NEVER unmount.

```
┌────────────────────────────────────────────────────────────────┐
│ Job bar: clip/job · pass badges · mode tabs                │
│   [Generate][Relight][Stage][Color]      [Export ▾]        │
├──────────┬──────────────────────────────────┬──────────────┤
│ LEFT     │  PREVIEW (always, ≥55% width,    │ RIGHT        │
│ rail     │  ≥50% height of workspace)       │ inspector    │
│ 240px    │  mode overlay: light handles /   │ 320px        │
│ collaps. │  stage gizmo / CC split / guides │ swaps/mode   │
│ sources/ │                                  │ grouped,     │
│ layers/  ├──────────────────────────────────┤ one deck     │
│ looks    │  transport: play step time zoom  │              │
├──────────┴──────────────────────────────────┴──────────────┤
│ TIMELINE (always, 180–260px, collapsible to 44px strip):   │
│ ruler · work area · markers · layer lanes (eye/lock/solo/  │
│ blend) · playhead · audio lane                             │
└────────────────────────────────────────────────────────────────┘
```

Rules (hard, testable):
- **Preview is the only flex child of the centre column.** Centre =
  preview + transport strip. Nothing else ever appends there.
  History/snapshots/gallery/scopes live in right inspector decks or
  left rail, collapsed by default, overlay drawers if opened.
- Preview ≥55% of workspace width and ≥50% height at 1920×1080;
  ≥480px wide AND ≥320px tall at 1280×720 (rails collapse to icon
  strips before preview shrinks; NO stacking into page scroll —
  rails overlay as drawers at small widths instead).
- Timeline always visible (44px collapsed strip minimum) in every
  mode; playhead is global — scrubbing anywhere moves every mode.
- Spacing scale: 4/8/12/16/24; panel padding 16; control height 32;
  one accent, 1px dividers, flat panels (existing tokens kept).
- Mode switch preserves frame, zoom, selection, undo stacks.

### Mode contents
- **Generate:** left = clip + pass cards (toggle, status); right =
  profile/speed/output-module inspector; preview = source clip /
  selected pass at playhead; Generate button in job bar. No scroll:
  pass grid 3×3 fits rail; format options one deck.
- **Relight:** left = looks browser (thumbnails on own frame);
  right = light inspector (selected light, tabbed) + tools deck;
  preview overlay = draggable light handles; rig chain = a timeline
  lane group (lights as lanes with keyframe diamonds), not a strip
  under the preview. History/snapshots = right-rail deck.
- **Stage:** left = character/plate sources (alpha plate, clean
  plate, custom bg); right = placement/shadow/rim/XYZ inspector;
  preview = composite ALWAYS (source frame shown until composite
  exists — never void); shadow direction bound to rig key (below).
- **Color:** left = looks browser; right = Tools XOR Inspector deck;
  chain = timeline lane group (effect layers as lanes, bypass eyes);
  scopes = small dock INSIDE preview corner, toggleable, never
  layout-affecting; gallery/history = left-rail decks collapsed.

### Flow wiring (John's loop, one state)
Single project state: `{job, frame, playhead, passes, rig, stage,
grade, timeline}` — modes read/write it; no field re-derivation.
1. Generate passes → alpha/depth/normal/PBR appear as timeline
   source layers + pass badges.
2. Stage: character = alpha plate; background = clean plate
   (Poisson) / original / custom; replace-bg is one click.
3. Relight: rig key light azimuth/elevation/colour drives BOTH
   character relight AND stage floor-shadow geometry
   (`light_shadow_geometry` fed from rig key; stage XYZ pad becomes
   a view of the same light, editable from either mode) + bg-lit
   plate. Shadow direction/length/softness update live together.
4. Color: grade applies over composite preview; look chain lanes.
5. Timeline: layers = plate, character (relit), shadow, overlays,
   grade; Export menu: composite video/sequence/EXR **or Export
   all pieces** — per-layer sequences (plate/character/shadow/
   overlays/passes) + manifest.json with blend/opacity/timing, and
   host sends (AE comp, Blender, Resolve) from the same manifest.

## 3. Migration (preserve everything)
- Move, never rebuild: existing DOM subtrees reparent into workspace
  regions per mode; all ids/handlers/settings/custom data untouched.
  Runtime rearrangement (`buildMblLayout` etc.) replaced by static
  workspace skeleton in index.html — layout readable in markup.
- Old section ids kept as mode panels (`data-mode`), nav buttons
  become mode tabs; deep links/shortcuts/command palette updated.
- Settings migration: workspace layout (rail widths, timeline height,
  mode) added to settings.json with defaults; old keys ignored safely.
- CEP/ScriptUI/Blender parity follows after desktop proves out
  (mode order Generate/Relight/Stage/Color/Timeline-export).

## 4. Phases with geometry gates
Each phase: human-sim + geometry assertions + John's photo gate.
Gate assertions (jsdom/CSS-math + computed layout where possible):
preview visible in every mode; preview area ≥55%×50% @1920,
≥480×320 @1280; centre column children == [preview, transport];
no page scroll (content scrollHeight ≤ clientHeight) every mode;
timeline present every mode; mode switch keeps frame/playhead.
- **P1 Skeleton:** Workspace section, grid, mode tabs, ONE preview
  + transport + timeline host; modes show existing panels in rails.
  Kill centre-column appends (history/gallery/scopes → decks).
- **P2 Generate+Relight modes** on skeleton; rig lanes in timeline.
- **P3 Stage+Color modes;** composite-always preview; chain lanes;
  scopes overlay dock.
- **P4 Flow wiring:** project state object; rig-key→stage-shadow
  binding; clean-plate bg one-click; grade over composite.
- **P5 Export all pieces:** per-layer/overlay/pass export + manifest;
  host sends from manifest; AE round-trip check.
- **P6 Extension parity + polish:** CEP modes, spacing/typography
  pass, John's four-mode photo tour as acceptance.

## 5. Risks
- app.js 21k lines of node-moving: reparenting can break handler
  assumptions — migrate mode by mode behind geometry gates, keep
  ids stable, human-sim every control after each move.
- Preview unification: five preview elements → one surface with
  mode renderers (video/img/canvas layers). Keep per-mode render
  functions; swap only the surface. Drag-light/stage gizmo overlays
  must rebind per mode.
- Performance: composite preview (stage+relight+grade) per frame —
  proxy resolution + cached pass frames (existing preview cache).
- John's scaling (photos suggest >100%): gates must include
  1280×720 AND 150% scaling equivalent (effective 1280×720).
- Do not ship another "grammar" claim: acceptance = John's photos
  showing big preview in every mode, timeline under it, no scroll.
