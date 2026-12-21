# AMVFX UI redo — summary (2026-12-21, v0.259.0–v0.283.0)

What changed overnight after John's 2026-12-20 photos ("overlapping
hodgepodge / slider walls"), per surface. Nothing here is verified
on John's machine yet — the checklist at the end is the test.

## Desktop app

### Home
- Before: hero + feature cards only.
- After: hero quick actions (Generate / Relight / Color Correction /
  Stage), feature cards are real actions, Recent jobs (top 5, open
  straight into Relight or Color Correction, unavailable jobs name
  their status and next step), system-status cards (engine, models
  incl. partial downloads, FFmpeg, device, extensions, presets)
  linking to the section that fixes each, first-run three-step
  guide with an empty state that names the next action.

### Generate Passes
- Before: every Format Options field always visible; an Effects &
  Colour panel stacked below.
- After: Format Options is contextual by output mode (sequence /
  video / video+EXR / EXR show only the fields that apply) in
  collapsible Image / Resize & Crop / Video Encode / EXR / Sequence
  sections with changed badges; the effects panel is gone, replaced
  by a slim "Open Color Correction" card sharing the job context.
  Generate / Models / Updates / Customize got the same collapsible
  sections with core actions outside them.

### Anime Relight
- Before: one long scrolling page — looks, lights, ~70 sliders,
  timeline and effects panel competing; centre column could clip.
- After: fixed-height studio (Looks 240 / centre flex / Tools 340,
  internal column scroll), tabbed Tools (Lights / Colour / Effects /
  Matte / Lens / Post / Export) with cross-tab search and
  selective-open collapsible groups, light list + selected-light
  editor with preview handles, overlay layers, AE-style timeline
  (trim/split/duplicate/reorder/blend/opacity/keyframes, Save to
  Library), pass-availability badges, Render persistent in the
  centre toolbar. Effects panel replaced by the Color Correction
  link card, which un-crushes the studio.

### Stage & Looks (heading now matches the nav; was
"Character Stage & AMV Looks")
- Before: 45 stage tools and 70 look sliders as flat walls; XYZ
  light pad inverted vs its behind/front labels.
- After: tools/sliders categorised into collapsible groups
  (first open) with search + changed badges; pad drag/dot/labels
  agree, keyboard-operable with value text; empty character/plate
  refused by name; Reset placement also resets the XYZ light.

### Color Correction (new top-level tab, between Stage & Looks
and Presets)
- Before: "Effects & Colour" panels buried in Generate / Relight /
  Stage — 153 single-slider tools, no layers, no scopes in context.
- After: Magic Bullet Looks-style fixed-height studio. Left: Looks
  browser (categories, search, thumbnails on your own frame,
  stack-preset save/load/delete). Centre: before/after/split
  preview with a scopes dock (histogram / waveform / parade /
  vectorscope, before/after). Right: Tools grid of **62 compound
  effects (342 grouped typed settings)** by category with search,
  click or drag to add; inspector with grouped collapsible
  parameters (slider+number, colour, enum, bool, points editor)
  and target frame/subject/background. Bottom: layer chain with
  stage filter (Subject/Matte/Lens/Camera/Post), drag-drop and
  keyboard reorder, bypass, strength, blend, duplicate, delete,
  lock. Live debounced preview, save/load stack to the job folder
  (`effects_stack.json`), and Render/Export grades every frame to
  an exclusive sequence (`<job>/color/`) or video
  (`<job>/color.<container>`), atomically published.
- Keyboard: `?` help overlay, Ctrl+Tab / Alt+1–9 sections, `/`
  search, hold `\` (or Hold button) for Before, B bypass, Ctrl+D
  duplicate, Delete, Alt+arrows reorder, arrows select, Ctrl+S
  save stack, Ctrl+E render/export. Player keys unchanged.

### Presets / Models / Extensions / Updates / Customize
- Presets links into the Color Correction looks browser. Models
  heading now matches the nav (was "Model Library"). Customize:
  theme gradient swatches and a scoped live preview (hover/focus a
  theme, accent or density to preview nav/button/slider/stage
  colours without applying; click applies and saves; leaving
  restores the saved appearance — clicking the preview itself no
  longer applies it). Installer GUI uses the same tokens, grouped
  What updates / Preferences / Progress, truthful stage + percent.

### Whole app
- One spacing/radius/control-height/type token set, heading
  hierarchy, slider label/value layout, scrollbars, focus rings,
  empty states that name the next action, aria-current/labelled
  sections, contrast-checked themes, forced-colors and
  reduced-motion honoured, 1280×720 layout audited (nav fits,
  Relight centre unclipped, long paths wrap).
- Copy sweep (v0.266.0): headings match nav labels, buttons are
  sentence case everywhere ("Generate passes", not "Generate
  Passes"), empty states say what to do next, status lines use one
  wording, and no user-facing copy still says "153 tools" (that
  count is history in the changelog only; current truth is 62
  compound effects / 342 settings (LUT import v0.272.0,
  Soft clip v0.276.0)).

## After Effects CEP panel (v0.266.0 parity)
- Before: whole panel scrolled as one page; Relight Studio tab was
  preview + lights + look + plugin wall + Character Stage + render
  in a single column; "Color" tab name didn't match the desktop.
- After: fixed chrome (header, tabs, status, progress never scroll
  away), the active tab owns the only scrollbar, desktop spacing/
  typography/control-height tokens at panel scale, tabs are a real
  tablist (`aria-selected`), and walls fold into collapsible
  groups with the core action outside: Engine setup and Batch
  queue (Generate), Scene & timeline tools (Import), Lights / Look
  (open) and Third-party plugins / Character Stage (closed) in
  Relight Studio with Render always reachable below, "How the
  bridge works" in Color Correction (tab renamed from "Color").
  Library gets Saved timelines / Generated jobs headings; empty
  states for queue, libraries, plugin check and open stack name
  the next step. All control ids and behaviour unchanged.

## Gradio fallback (`app.py`, v0.266.0)
- Color Correction is **desktop-app only** and now says so: a note
  in the intro and a "Color Correction - desktop app only"
  accordion explaining the 62-effect studio, that the same job
  folder opens in the desktop app, that saved stacks apply from
  the CEP panel, and pointing at `docs/COLOR_CORRECTION.md`.
- Controls organised into accordions: Generate → Pass options
  (open) / Output format; Relight → Lights (open) / Look & style /
  Relight output. Generate/Preview/Render buttons stay outside.

## How to test on John's machine

Desktop (update, then open the app):
- [ ] Home: quick actions jump to the right sections; Recent jobs
      open into Relight/Color Correction; system cards link to the
      fixing section; first-run guide shows on a fresh profile.
- [ ] Generate: switch output mode (sequence/video/video+EXR/EXR)
      — only relevant Format Options fields show; changed badges
      appear; generate a short clip end to end.
- [ ] Relight: no page scroll — Looks/centre/Tools scroll
      internally; Tools tabs + search; add/edit/align lights;
      timeline split/duplicate/delete; Send to AE/Blender/Resolve
      (WIP) names what it did; Render relit clip.
- [ ] Stage & Looks: tool/look groups fold, search filters; XYZ
      pad: drag to "behind" and confirm the shadow falls toward
      camera; arrow keys move the pad; Reset resets the light.
- [ ] Color Correction: pick a job; looks thumbnails are your
      frame; add effects by click and drag; reorder/bypass/
      duplicate/delete layers; inspector sliders/colour/points;
      hold `\` for Before; scopes update; Save stack to job, close
      and reopen the tab, stack reloads; Render/Export sequence
      and video, check `<job>/color/` frames are graded.
- [ ] Customize: hover themes/accents/density — preview changes,
      nothing saves until click; clicking the preview panel does
      not apply; saved appearance survives restart.
- [ ] Resize to 1280×720: nav fits, Relight centre not clipped,
      Color Correction preview stage keeps usable size.
- [ ] Keyboard: `?` overlay, Ctrl+Tab, Alt+1–9, `/` search,
      Space still plays/pauses in players.

After Effects CEP panel (reinstall/refresh the extension):
- [ ] Header/tabs/status stay fixed while each tab scrolls
      internally; no endless page scroll in Relight Studio.
- [ ] Generate: Engine setup and Batch queue fold; Generate
      passes still runs; queue empty state shows, then queue a
      clip and run it.
- [ ] Import: scene/timeline tools fold; import + build comp and
      build timeline comp still work.
- [ ] Relight Studio: Lights/Look open, plugins/Character Stage
      folded; Render relight + import to AE reachable without
      scrolling past the walls; stage a character from the folded
      group.
- [ ] Color Correction tab: open a saved stack from a job folder,
      load a preset, apply to comp — status names mapped and
      untranslated layers honestly.
- [ ] Library headings + empty states; Customize theme/density/
      background still apply and persist.

Gradio fallback (`python app.py`):
- [ ] Pass options / Output format accordions; generate passes.
- [ ] Relight Lights / Look & style / Relight output accordions;
      preview and render still work.
- [ ] Color Correction accordion says desktop-only and points to
      the guide.

Known limits (unchanged): Blender/Resolve/Fusion/Nuke timeline
builders and AE transfer are WIP until run inside the real hosts;
CEP Color apply is record-only + mapped AE defaults, not a
translated grade — the desktop Render/Export is the exact grade.

## Bundles 9–14 (v0.267.0–v0.272.0, overnight)

- Bundle 9 (v0.267.0) Color Correction production grade: colour
  wheels, curves editor, qualifier eyedropper + show-mask,
  undo/redo, snapshots, categorised starter looks.
- Bundle 10 (v0.268.0): Relight light handles/inspector sync,
  preset category cards, timeline zoom, scope graticules,
  Generate pass cards + speed compare + preflight checklist,
  Stage picker previews + compare modes.
- Bundle 11 (v0.269.0): Models / Extensions / Updates / Presets
  card browsers with filters, counts and per-card actions.
- Bundle 12 (v0.270.0): Ctrl+K command palette, toast system
  (last `alert()`s removed), player timecode/zoom-pan polish.
- Bundle 13 (v0.271.0): workspace layouts persist, CC chain
  autosave draft + recovery banner, first-run guided tour,
  engine-offline banner, job failure detail + diagnostics.
- Bundle 14 (v0.272.0): per-layer power windows (ellipse/
  rectangle masks, keyframed), .cube LUT import (61st effect)
  + colour-stack LUT bake, Relight light curve editor.
- Test on John's machine: wheels/curves drag + undo; Ctrl+K
  jump to an effect; restart mid-grade and recover the draft;
  mask a layer with a feathered ellipse; import a .cube LUT.

## Bundle 15 (v0.273.0, overnight)

- Color Correction chain: Cards/Nodes toggle — node graph
  left → right (Input → layers → Output), click select, drag
  reorder, tool drop inserts, node bypass, stage filter dims.
- Gallery stills: Grab still (CC) / Grab still to gallery
  (Relight) render fresh and copy into `~/.amvfx/stills/`;
  wipe-compare a still vs the live preview, delete stills.
- Scopes: Single/2-up/4-up layouts, clipping % + edge ticks
  (CC + Relight histogram), skin-tone line toggle; view/layout
  prefs persist in settings.
- Test on John's machine: toggle Nodes and drag a node across
  two others (preview re-renders in the new order); grab a
  still, change the grade, Wipe vs live; set scopes 4-up and
  confirm clipping readout moves when exposure blows highlights.

## Bundle 16 (v0.274.0, overnight)

- Shot matching: Match to still (gallery) estimates WB /
  exposure / saturation as editable "Shot match (estimate)"
  layers; Match strength re-estimates in place, never compounds.
- Relight: every light keyframes independently (end + optional
  mid per light, summary + curve follow the selected light);
  Solo previews one light alone, preview-only.
- Generate: batch queue with per-clip settings snapshots,
  edit/update, reorder, per-clip + overall progress, failures
  named while the queue carries on.
- Test on John's machine: grab a warm still, cool the grade,
  Match to still at 80% then drag Match strength; animate fill
  opposite the key and scrub; Solo the rim; queue two clips
  with different speed profiles and Run queue.

## Bundle 17 (v0.275.0, overnight)

- Timeline: cross dissolve / dip to black / dip to white into
  a selected layer (outgoing clip extended under it, named),
  named markers at the playhead (ruler ◆ + chips, prev/next),
  ripple trim head/tail (inspector or Alt-drag handle) shifting
  downstream layers/keyframes/markers/cuts/total together.
- Color Correction: group folder nodes (drag layers/tools in,
  collapse, folder bypass/strength/blend, move in/out,
  ungroup; nested) + Copy grade / Paste grade between jobs
  (append, Shift-click replace, source job named).
- Stage: Add character for 2+ characters on one plate, each
  with placement + depth order (smaller = farther back);
  status names the back-to-front draw order.
- Test on John's machine: split a relight layer, apply a 12f
  cross dissolve to the second segment and render the timeline
  across the join; drop markers and ripple-trim the first
  segment; group two CC layers, bypass the folder, copy the
  grade to another job; stage two characters and swap their
  depth order.

## Bundle 18 (v0.276.0, overnight)

- Audio: measured waveform lanes in Generate + Relight players
  (click-seek, playhead, no-audio named), volume slider beside
  mute, timeline Audio lane; audio passthrough truth — source
  movie / Relight / CC video renders carry the original audio
  (stream-copy or named re-encode), pass/sequence/EXR/timeline
  silent by design, `audio {ok, mode, note}` in records.
- Color Correction: Soft clip HDR roll-off (62nd effect / 342
  settings), gamut warning scope, HDR/wide-gamut notes panel.
- Relight: volumetric light cones per light + light linking
  (both / subject / background, no-alpha named fallback).
- Test on John's machine: play a clip with audio, click the
  waveform to seek, drag volume; render Relight to video and
  confirm the audio track; blow highlights and watch the gamut
  scope; enable a cone and link a light to background only.

## Bundle 19 (v0.277.0, overnight)

- Render queue: Queue render beside Relight / CC / timeline
  Render; sequential engine worker, per-item progress/stage,
  cancel queued or running, reorder, pause/resume, persisted
  history; queued renders never auto-resume after a restart.
- Project file (.amvfxproj): Save/Open whole workspace from
  Home; engine-validated, unknowns dropped by name, queued
  renders restore paused, locked layers still ask.
- Match frame to reference: drop a reference image on the CC
  gallery; decode-validated Reference still + shot-match runs
  immediately; Match strength and wipe work against it.
- Test on John's machine: queue two renders and cancel the
  first mid-run; save a project, change the grade, reopen it;
  drop a warm reference still onto a cool grade.

## Bundle 20 (v0.278.0, overnight) — final sweep

- Human-simulation sweep of all 12 tabs in jsdom (real
  status/effects/looks payloads): every nav tab, 441 button
  clicks, 389 input edits, keyboard/palette; duplicate-id,
  unnamed-button and unlabelled-input audits clean.
- Bug found and fixed: adding any Relight overlay layer
  (gradient/solid/image) crashed the overlay list with
  `light is not defined` — the light Solo button had been
  copy-pasted into the overlay row renderer. Overlay rows now
  render eye/chip/label; Solo stays on light rows only.
- Version-truth fixes: bundle 13–18 headings/comments in the
  docs and stylesheet named the wrong release; corrected.
- Union push manifest refreshed for the full local queue
  v0.259.0–v0.278.0 vs GitHub v0.258.0 (text-only, no
  marketplace/FUNDING); nothing pushed — John's exact-range
  tap still gates the push.
- Test on John's machine (final checklist additions):
  - [ ] Relight: Add gradient / Add solid / Add image overlay
        — row appears, editor opens, duplicate/delete/up/down
        work, preview composites the overlay.
  - [ ] Relight: Solo a light, confirm preview-only (render
        keeps the full rig); clear Solo.
  - [ ] Home: render queue + project panels (bundle 19) and
        Recent jobs / system cards still behave.
  - [ ] Every tab once through at 1280×720: no page scroll
        walls, no clipped centre column, forced-colors /
        reduced-motion honoured if enabled in Windows.

## Bundle 21 (v0.279.0, overnight) — panels, guides, reference

- Resizable studio panels: drag splitters between Looks |
  preview | Tools in Color Correction and Relight (arrow keys
  nudge, Home/End min/max, double-click resets). Widths and
  the guides mode persist in settings `studio_layout`
  (engine-clamped, partial patches compose, workspace reset
  clears); stacked narrow layout hides the splitters.
- Focus preview in both studios: side columns + chain/timeline
  hide, centre toolbar (with Exit focus) stays, Esc exits.
  Session-only — a restart never reopens with panels hidden.
- Preview guides: safe margins (action 3.5% / graphics 5%),
  rule of thirds, centre cross, or all — drawn over the
  letterboxed image box (not the stage) and following preview
  zoom, shared across both studios.
- Relight reference frame: Set reference freezes the current
  relit frame (source frame named as such when no live overlay
  is up) or pick a reference image; wipe slider + Hold for
  Reference compare against the live relight. Session-only,
  never rendered into output.
- Bug caught by the jsdom harness before it shipped: the
  guides overlay and guides select shared the id `rel-guides`,
  so the select (and the whole Relight toolbar addition) never
  built. Overlay renamed `rel-guides-overlay`, pinned.
- Test on John's machine:
  - [ ] Drag both dividers in Relight and Color Correction,
        restart, confirm widths remembered; double-click a
        divider to reset it.
  - [ ] Focus preview in both studios, Esc to exit; confirm
        Render / Live stay reachable while focused.
  - [ ] Guides = All guides on a portrait clip: safe margins
        hug the picture, not the black bars; zoom and confirm
        guides track the image.
  - [ ] Relight: Set reference, change a light, wipe between
        reference and live; Hold for Reference; clear it.

## Bundle 22 (v0.280.0, overnight) — history, snapshots, favourites, export presets

- History panel in both studios: labelled clickable undo
  steps (Add/Remove/Strength/Edit…), jump without losing
  redoable steps, drag = one step. Relight gains undo/redo
  itself (buttons + Ctrl+Z/Y); preset/snapshot loads are
  their own steps.
- Relight Snapshot / Compare (reference wipe, renders the
  snapshot when no relit frame was frozen) / Restore
  (undoable), mirroring Color Correction snapshots.
- ★ Favourites + Recent (last 12) pin above the Tools
  categories, persisted in settings, search-filtered.
- Chain-card strength is a typeable percent field synced
  with slider + inspector.
- Export presets YouTube / TikTok / Archive in Generate and
  Relight Output Modules: complete engine-validated states,
  fit-inside boxes that never upscale (new `resize_fit_only`
  Format Option), stale Format Options reset, saved via the
  normal settings patch; video preset on a still is forced
  and named.
- Bug caught by the jsdom harness: snapshot restore
  coalesced into the preceding slider drag, so Undo skipped
  the pre-restore rig. Discrete loads force their own step.
- Test on John's machine:
  - [ ] Color Correction: add/edit/bypass layers, open
        History, click an early step, then Redo back.
  - [ ] Relight: drag a light, Ctrl+Z, Ctrl+Y; click a
        preset, Undo returns the previous rig.
  - [ ] Relight Snapshot, change a light, Compare wipe,
        Restore, Undo.
  - [ ] Star a tool, restart, confirm it pins under
        Favourites; Recent shows the last tools added.
  - [ ] Type 42 into a chain card's strength %; confirm the
        slider, inspector and preview agree.
  - [ ] Generate: TikTok preset on a landscape clip —
        fitted inside 1080×1920, not cropped/upscaled;
        Archive gives TIFF + EXR; YouTube on a still says
        it needs a video input.

## Bundle 23 (v0.281.0, overnight) — CC transport, frame sync, drop anywhere, recent projects

- Color Correction transport under the graded preview:
  play/pause, −10/prev/next/+10, seek slider, loop, speed,
  timecode readout from the job's real count/fps
  (`/api/job-frames`). Space/arrows/Home/End in CC (chain
  arrows still select layers). Playback is deadline-based
  and renders each frame through the engine coalesced
  latest-wins — heavy chains skip display frames, named in
  the transport note. Frame moves bypass undo/draft
  autosave; leaving the section/hiding the window pauses,
  place kept; no frame count is named, not faked.
- Relight ↔ CC frame sync (default on, toggle both studios,
  persisted `studio_frame_sync`): step/scrub/play in one
  studio moves the other's playhead on the same job; CC-
  synced moves do not fire live-relight renders per graded
  frame (entering Relight renders the synced frame).
- Drop anywhere with a routing overlay: clip/image →
  Generate (several clips batch-queue behind the first),
  job folder → Relight + CC, `.amvfxproj` → open project,
  `.cube` → LUT layer, image in CC → match reference.
  JSON refused by name (no guessing preset/look/settings/
  project); specific zones unchanged; internal drags
  untouched.
- Recent projects on Home: save/open pins a snapshot
  (newest first, max 8, engine-validated + size-capped in
  settings `recent_projects`, deduped, no nested recents/
  draft), one-click reopen re-validates through the engine,
  queued renders restore paused, remove/clear leave files
  untouched. Palette entries for play/pause, sync and each
  recent project.
- Bug caught by the jsdom harness: settings-apply
  re-aligned frame sync on every save, clobbering a just-
  opened project's frame back to the Relight playhead.
  Alignment now happens only on a user toggle, pinned.
- Test on John's machine:
  - [ ] Color Correction on a multi-frame job: Play, watch
        the grade move; step/scrub; Space and arrows;
        leave the tab mid-play and come back.
  - [ ] Scrub Relight to a frame, open Color Correction —
        same frame; step in CC, open Relight — same frame,
        relit. Toggle Sync off and confirm they drift.
  - [ ] Drop a clip on Home, several clips at once, a job
        folder on Relight, a .cube on Home, an image in
        Color Correction, and a .json anywhere (named
        refusal, session intact).
  - [ ] Save a project, restart, reopen it from Recent
        projects; remove it and confirm the file still
        opens via Open project….

## Bundle 24 (v0.282.0, overnight) — proxy preview, work area, split two grades, light gizmo

- Proxy preview quality (Proxy 480 / Balanced 960 / Full,
  both studios, persisted `preview_quality`, default
  Balanced): Relight was hard-capped 720 and CC graded
  previews at full source width. CC downscales frame +
  passes together (registered, named approximate); drag
  caps 480 (720 on Full), release re-renders chosen width;
  CC cache keyed by quality. Renders always full-res.
- Render work area in both studios (Set in/out, I/O keys,
  typed 1-based frames): direct + queued renders cover
  only in–out, sequence names keep original numbers,
  animation/power windows key to original frames, video
  audio trims to match, range belongs to its job (other
  job renders whole, named), end clamps with warning,
  reversed/past-end refused, one-frame area forces
  sequence. `frame_range` in records + queue history.
- Split two grades: snapshot Split button puts that chain
  right (B) vs live chain left (A), same frame/quality,
  draggable divide, labels, Swap A/B (undoable), Clear B;
  A edits never touch B, stepping re-renders both.
- Light gizmo orbit pad (light editor Position tab): all
  lights projected around the character (0° front, 90°
  right, 180° back, hollow = behind), drag orbits,
  click-dot selects, Shift-drag/wheel distance, arrows,
  double-click front-top; same light objects as sliders/
  handles, readout names front/beside/behind.
- Palette entries + shortcuts help for all four; walls
  wrap, forced-colors restates the new surfaces.
- Test on John's machine:
  - [ ] Big job: Preview Proxy in Relight + CC — previews
        get faster, status names proxy; Full is sharp;
        Render output is full-resolution either way.
  - [ ] Set I/O around a short move, Render + Queue in
        both studios — only those frames, sequence names
        keep original numbers, video audio starts at the
        in point; Clear renders the whole job.
  - [ ] CC: grade, Snapshot, change the grade, Split —
        A left / B right; drag divide, Swap A/B, Undo,
        Clear B; step frames and watch both follow.
  - [ ] Relight Lights tab: drag on the orbit pad —
        preview light, sliders and handle agree; drag a
        rim light behind (hollow dot); click another dot
        to select it; Shift-drag changes distance.

## Bundle 25 (v0.283.0, overnight) — final sweep, summary complete

- Full human-simulation sweep in jsdom (real status/effects/
  looks payloads regenerated at v0.282.0, stubbed settings/
  job routes, full preload bridge stubbed): all 12 tabs,
  624 button clicks (each distinct control at most twice,
  so re-rendered rows cannot loop the sweep), 297 input
  edits, 138 keyboard events including command-palette
  open/search/Escape and the shortcuts help; duplicate-id,
  unnamed-button, unlabelled-input and img-alt audits
  clean; zero uncaught errors and zero unhandled
  rejections after the fix below. The bundle-24 harness
  also re-ran 56/56 against the current code.
- Bug found by the sweep and fixed: Save timeline to
  library crashed with an unhandled rejection when the
  engine reply carried neither an error nor a saved record
  (the success path dereferenced `r.saved` unguarded). A
  reply that does not confirm a saved timeline now names
  the failure instead. Pinned in
  `tests/test_polish_bundle25.py`.
- This summary is now complete for the whole overnight
  queue v0.259.0–v0.283.0 (bundles 9–25): before/after per
  tab above, per-bundle sections with their own on-machine
  checklists, and the master checklist under "How to test
  on John's machine". Nothing in the queue is pushed —
  GitHub is still v0.258.0 and the union manifest
  (`amvfx-push-manifest-union-v259-v283.bin`, copied to
  `amvfx-push-manifest-union.bin`) is refreshed against it,
  text-only, no marketplace/FUNDING. The push still needs
  John's exact-range tap: v0.259.0–v0.283.0.
- Test on John's machine (final pass, after the per-bundle
  checklists):
  - [ ] Relight timeline: Save to Library names the saved
        timeline and layer count; it appears in the library.
  - [ ] Click through every tab once at 1280×720 and at
        full size — no overlapping panels, no endless
        scroll, every button does something named.
  - [ ] Ctrl+K palette: search "proxy", "work area",
        "orbit" — each entry lands where it says.
