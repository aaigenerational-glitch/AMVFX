# AMVFX UI Redo — Step 1: Research, Design Rules, API Contract Audit

Date: 2026-12-25. Repo state audited: v0.312.0 (`e5f55c3`), GitHub live
v0.308.0, **no push**. This document is Step 1 of 3. It changes no UI code.
Step 2 = minimal engine additions named in §4.12 + new shell. Step 3 = proof
against the acceptance checklist in §5 on John's machine.

Trigger (John, 2026-12-25, from photos of the current desktop UI): squished
vertical-letter pass cards; preview says "Pick a job" after loading a `.mov`
and while generating; Color looks/tools show "nothing matches"; the
"start with Balance…" starter does nothing; chain empty; Relight light orbs
on black with no image; Stage empty; timeline strip inside studios shows
only an Audio lane. Directive: redo the whole UI from scratch, Magic Bullet
Looks anatomy instead of the custom squeezing style, spacious like AE/MBL,
Timeline its own section (remove the strip from other sections), good and
simple, research and do it right.

Clean-room rule for all three steps: layout/workflow inspiration only. No
copied code, assets, icons, preset names, or branding from Maxon Magic
Bullet Looks, Adobe After Effects, or Blackmagic DaVinci Resolve. AMVFX
names stay AMVFX names (Generate, Relight, Stage, Color, Timeline, Export,
Library, System).

---

## 1. Research — actual anatomy of the three references

Sources were read 2026-12-25 via web search + page fetch (official help
first). Marketing pages are flagged where used; no marketing performance or
quality claim is relied on anywhere in §2.

### 1.1 Magic Bullet Looks (Maxon) — the primary model

Official Maxon help, "Overview of Looks Interface":
<https://help.maxon.net/rg/en-us/Content/html/03-MBL-overview-of-looks-interface.html>

- The main interface has exactly five named areas on first load:
  **1) Looks Drawer, 2) Info Bar (top), 3) Controls pane, 4) preview
  window (centre), 5) Tool Chain (bottom)**.
- The clip is already in the preview when the interface opens; the workflow
  is: apply to a clip → select/manipulate the look → exit with it applied.
  The preview is never an empty "pick something" state once a clip exists.
- A preset is a bundle of tools. Clicking a preset replaces the Tool Chain
  contents and the Controls pane shows the selected tool's controls:
  "Every preset is comprised of its own tools, and each of those tools has
  its own controls."
- Drawers swap in place: the TOOLS tab (bottom-right) replaces the Controls
  pane with the Tools Drawer; the LOOKS tab (bottom-left) retracts the Looks
  Drawer and reveals SCOPES. One side pane at a time — the preview grows
  when a drawer closes, it is never squeezed by two open drawers.
- Apply/cancel are a check mark / X in the bottom-right corner; global
  Strength sits on the bottom edge. One obvious commit action.

Looks Drawer: <https://help.maxon.net/rg/en-us/Content/html/05-MBL-looks-drawer.html>

- Left drawer, open by default, clip visible in preview beside it, Tool
  Chain showing only Input/Output blocks (both sRGB) before any preset.
- Search field at the top of the drawer; folders/categories down the side;
  thumbnails in one continuous stream; hover a thumbnail = live preview on
  your clip + greyed chain preview; star = favourite; Most Recent and
  Custom Looks sections; Save Look at the bottom of the UI.
- Empty/search-miss states are a search problem, not a dead end: the drawer
  is populated by default (200+ presets — vendor count, unverified and
  irrelevant; the anatomy point is "populated by default, search narrows").

Tools Drawer: <https://help.maxon.net/rg/en-us/Content/html/09-MBL-tools-drawer.html>

- Right side, replaces Controls. Four categories (Selective, Camera, Color
  Correction, Film), expandable, tools drag onto the chain or click to add.
  Category = where in the imaging chain the tool belongs.

Tool Chain: <https://help.maxon.net/rg/en-us/Content/html/14-MBL-tool-chain.html>

- Bottom strip, executes **left → right**, bookended by Input/Output blocks.
- Drag to reorder, drag below to delete (or Delete key / right-click),
  right-click for pin (survives preset change) and bypass; main bypass,
  reset, Save Look, Strength, Cancel/Apply all live on the same bottom edge.
- Chain cards are wide enough to read the tool name horizontally; the chain
  scrolls horizontally, cards never shrink to fit.

Scopes: <https://help.maxon.net/rg/en-us/Content/html/06-MBL-scope-pane.html>
(search-result extract read; page not opened in full)

- Five scopes in a pane that appears when the Looks Drawer is minimised —
  scopes borrow the drawer's space, they do not take preview space.

Colour management / Info Bar:
<https://help.maxon.net/rg/en-us/Content/html/07-MBL-color-management.html>
(search-result extract read)

- Info Bar at top carries preview/project colour-space pull-downs; Input and
  Output blocks appear at both chain ends in Custom mode. AMVFX already
  shipped this slice (v0.311.0 Input/Output blocks, sRGB working space) —
  keep it, restyle it.

Proportions (from the official screenshots described above; measured
visually, not vendor-stated): preview is the dominant area, roughly half or
more of the window width with a drawer open, more with drawers closed;
drawer ≈ 1/5–1/4 of width; Controls pane ≈ 1/4; chain is a shallow bottom
strip (~1/8 of height). Flat dark neutral greys; the image provides the
colour. No saturated theme colour, no gradients on chrome.

Note on vertical text: MBL itself uses vertically-oriented LOOKS/TOOLS/
SCOPES edge tabs. John rejected vertical-letter squeezing in AMVFX, so §2
bans vertical text outright and uses horizontal labelled tabs instead —
anatomy borrowed, that detail deliberately not.

### 1.2 After Effects (Adobe) — Timeline + panel discipline

- Adobe Learn, interface overview:
  <https://www.adobe.com/learn/after-effects/web/aftereffects-workflow-terminology>
  Three panels matter: **Project panel** (import/organise assets, upper
  left), **Composition panel** (centre viewport), **Timeline** (bottom,
  the composition's layers). Workspaces are named panel arrangements per
  task; the active panel is highlighted.
- Adobe Help, workspaces/panels/viewers:
  <https://helpx.adobe.com/no/after-effects/using/workspaces-panels-viewers.html>
  Panels are docked in a workspace; Composition/Layer/Footage/Effect
  Controls are viewers. (Norwegian locale URL as returned by search; same
  document.)
- Adobe Help, composition basics:
  <https://helpx.adobe.com/content/help/en/after-effects/desktop/work-with-compositions/composition-settings/composition-basics.html>
  A composition is a stack of layers (video, audio, stills, lights…);
  Timeline left side = layer control columns, right side = time graph with
  **time ruler, markers, keyframes, duration bars**; the Current Time
  Indicator (playhead) shows exactly which frame the Composition panel
  displays; dragging it updates the viewer.
- Adobe Help, compositions how-to:
  <https://helpx.adobe.com/ph_fil/after-effects/how-to/create-composition-animation.html>
  Layers move vertically to change stack order, horizontally to change
  timing; effect settings live in both Timeline and the **Effect Controls**
  panel (selected layer's effects, top→bottom in application order, each
  with an fx on/off switch).

Anatomy taken: viewer top-centre + full-width timeline below it is one
coupled unit (playhead ↔ viewer frame always agree); layer rows have a
fixed left control column (name, eye/enable, lock) and a duration bar in
the time graph; audio is a layer with a waveform, not a separate strip
bolted into other workspaces; Effect Controls is the inspector for the
selected layer — selection drives the inspector, always.

### 1.3 DaVinci Resolve Colour page (Blackmagic) — grading layout

- Blackmagic product page (marketing — layout facts only, superlatives
  ignored): <https://www.blackmagicdesign.com/products/davinciresolve/color>
  Primary correction tools bottom-left (lift/gamma/gain/offset wheels +
  master dials, contrast/saturation/hue/temperature/tint controls); node
  editor top-right, image flows left→right through nodes; first node =
  balance, later nodes = creative.
- Independent walkthrough cross-check (Resolve 21, checked against the
  21.1 reference manual per its author — secondary source, used only for
  placement): <https://pacinghouse.com/guides/color-grading-davinci-resolve/>
  Viewer top-centre; Gallery top-left (stills store grades); Node Editor
  top-right; thumbnail timeline middle strip; left palettes bottom-left
  (Primaries etc.); centre palettes bottom-middle (Curves, Qualifier,
  Window…); scopes bottom-right or floating. Pages (Media/Cut/Edit/Fusion/
  Color/Fairlight/Deliver) switch the whole workspace from a bottom page
  bar — one job per page, no page contains another page's strip.

Anatomy taken: viewer is top-centre and largest; reference stills/gallery
top-left; the processing graph (nodes/chain) is visible but compact;
wheels/primary controls are a fixed palette, not a scrolling form; scopes
bottom-right. AMVFX Color keeps its left-to-right chain (MBL) rather than
nodes — Resolve is the cross-check for "viewer dominant, controls in fixed
palettes, scopes in a corner", and for the page-per-job rule.

### 1.4 What the research does NOT support

- Any speed/quality claim ("hundreds of looks", "Hollywood's most
  advanced", real-time anything). Unverified marketing; not used.
- MBL's vertical edge tabs (rejected by John, §2 R3).
- Resolve's node graph as a requirement (AMVFX chain is linear; a node
  view already exists in the old UI and is secondary, §2 R18).
- Exact vendor pixel sizes. §2 sizes are AMVFX decisions derived from the
  proportions above + John's spaciousness directive, stated as AMVFX rules.

---

## 2. Design rules

Each rule: **observation → exact AMVFX application**. "Banned" items are
acceptance failures in §5, not preferences.

**R1 — One job per section, eight sections, fixed order.**
Resolve pages / AE workspaces: switching section replaces the whole
workspace. → Top section bar, always visible, horizontal text labels:
`Generate | Relight | Stage | Color | Timeline | Export | Library | System`.
No Home cards page, no nested section pages. Secondary features live in
Library (presets, looks, models, history, gallery stills, saved timelines,
projects) or System (extensions/hosts, updates, system check, settings,
workspace cleanup, diagnostics) — never as extra top-level sections and
never as panels inside a studio.

**R2 — Preview is dominant and never empty when media is loaded.**
MBL opens with the clip in the preview; AE Composition panel always shows
the frame at the playhead. → Centre preview ≥55% of window width in every
studio at 1280px window width, and ≥50% at the 900px minimum (inspector
collapses first, R5). Once a clip/job/plate is loaded, the preview area
shows that image/frame in every state — idle, generating (source frame +
progress overlay), error (last good frame + error banner). "Pick a job /
Pick a clip" text may appear **only** when nothing is loaded, and then as a
centred empty-state with one Browse button, not as a status line over
black. A loaded `.mov` that Chromium cannot decode still shows an
engine-extracted still frame (§4.4) — never black, never "pick a job".

**R3 — No vertical text, no squeezed cards, minimum rail widths.**
John's photo defect; MBL cards stay readable and scroll instead of
shrinking. → Banned: `writing-mode: vertical-*`, letter-per-line labels,
cards that shrink below their content. Left rail 260–300px, right
inspector 300–340px, **no rail under 260px ever** (collapse to a 44px icon
strip with horizontal tooltips, or hide — never squeeze). Pass/tool/look
rows are full-width list rows in the rail (name horizontal, one-line
description, toggle/check at right), minimum row height 44px, name ≥13px.
Horizontal scrolling is allowed only for the bottom chain (R7).

**R4 — Flat dark neutral chrome; the image provides the colour.**
MBL/AE/Resolve all use flat neutral greys. → Background `#1e1e1e`, panels
`#262626`, raised `#2e2e2e`, borders `#3a3a3a`, text `#e8e8e8`, muted
`#a8a8a8`. One restrained accent for selection/primary action only
(neutral blue-grey or white-on-dark; final pick in Step 2, must pass
contrast on `#262626`). **Banned: green theme, saturated theme variants,
gradient chrome, coloured glows.** Existing theme/accent settings are
ignored by the new shell (settings keys stay for compatibility, §4.2).

**R5 — Three-column studio grid, inspector collapsible.**
MBL: drawer | preview | controls, one side pane swaps at a time. →
`grid-template-columns: 280px minmax(0,1fr) 320px` (left 260–300, right
300–340, both drag-resizable within those bounds, widths persisted).
Inspector collapses to hidden (preview grows) via a labelled toggle;
below 1100px window width the inspector starts collapsed. Left rail never
collapses below 260px except to the 44px strip (R3) — and only by user
action.

**R6 — Top Info Bar per studio, 44px.**
MBL Info Bar (colour space, zoom) + AE panel headers. → One 44px bar under
the section bar: left = current clip/job name (truncated middle, full path
on hover) + frame/size/fps readout; centre = view controls (fit/100%,
before/after hold, scopes toggle where relevant); right = the studio's
**one primary action** (R9) + overflow menu for secondary actions. No
second toolbar row, no button rows inside panels duplicating it.

**R7 — Bottom chain strip ~110px, Color and Relight only.**
MBL Tool Chain. → Height 104–116px, full width under the three columns,
**only in Color and Relight**. Cards 148px wide × 84px tall, horizontal
scroll, name horizontal ≥13px, bypass eye + strength on the card, drag to
reorder, Delete key / right-click menu to remove, Input/Output blocks
fixed at both ends (Color; Relight chain = light rig cards key/fill/rim/
back + ambient). Empty chain shows Input → [ + Add tool ] → Output with
the starter button beside it — and the starter must work with no job
loaded (R10). **Banned: timeline strip, waveform lane, or layer lanes in
any studio other than Timeline** (R8). A slim transport (play, frame
step, frame number, scrub slider 28px tall) directly under the preview is
transport, not a timeline, and is allowed in Generate/Relight/Color.

**R8 — Timeline is its own AE-like section.**
AE: viewer + full-width Timeline panel, playhead ↔ viewer coupled. →
Timeline section: preview top-centre (≥45% of height), layer panel below
full width: left control column 260px (name, eye, lock, kind chip),
time ruler with frame numbers + scene-cut/marker ticks, duration bars per
layer (top layer = top row, reverse of engine order — display only),
playhead line across all lanes, drag to scrub, preview frame follows.
Video/pass/relight/overlay/light/adjustment layers **and** one Audio lane
(waveform from §4.9, labelled "Audio — reference, renders silent" until
the engine says otherwise) are all visible; an Audio-only lane view is a
defect (§5). Inspector (right, 320px) = selected layer properties
(AE Effect Controls analogue). No other section shows lanes.

**R9 — One primary action per studio.**
MBL check-mark Apply. → Generate: **Generate passes**. Relight: **Render
relight**. Stage: **Save composite** (preview is live/automatic). Color:
**Render grade**. Timeline: **Render timeline**. Export: **Export
pieces** (or the selected export's verb). Exactly one filled primary
button per section, in the Info Bar right (R6); everything else is a
plain button or overflow-menu item. Progress replaces the primary button
area (bar + stage text + Cancel when cancellable, §4.5) — progress is
never only a toast.

**R10 — Nothing is gated on a job folder except rendering.**
MBL tools/looks browse and chain-build before any render; the old UI's
"nothing matches" / dead starter came from registry-or-job gating. →
Looks list, tools list, starter chain, relight presets, stage controls
all populate and respond with **no job loaded**: lists come from
`GET /api/effects` + `GET /api/looks` + `GET /api/status` presets at
startup (§4.7); search filters a populated list and a search miss shows
"No tools match '<query>' — Clear search" with the full list one click
away; the starter button adds its five layers immediately (§4.7 ids) and
selects the first. Preview/render buttons disable with a named reason
("Load a job to preview") — the controls themselves never dead-end.

**R11 — Left rail = browser, right inspector = selection.**
MBL Looks/Tools drawer left-or-right swap + Controls for the selected
tool; Resolve Gallery left, palettes fixed. → Left rail tabs (horizontal,
13px): the studio's browsers (e.g. Color: Looks | Tools; Relight: Presets
| Lights; Generate: Passes | History). Right inspector shows **only the
selected item's** controls (selected chain card, selected light, selected
layer, selected pass) with grouped sliders (label left, slider, numeric
box right, reset per group). No inspector = "Select a tool/layer" empty
state, not a wall of every control. Slider walls are banned: if a control
is not for the selected item, it is not on screen.

**R12 — Type and spacing scale, no exceptions.**
Spacious like AE/MBL = fewer, larger targets. → Base font 13px, section
labels 13px semibold, panel titles 12px uppercase muted, readouts 12px
tabular-nums. Padding: panels 16px, rail rows 10px 12px, gaps 12px
(columns) / 8px (rows). Buttons min-height 32px, primary 36px. Inputs
32px. Nothing interactive under 28px tall. One font stack (system UI);
no display fonts.

**R13 — Empty states name the one next action.**
Resolve/MBL never show a blank panel. → Every empty area: one sentence +
one button ("No job loaded. [Open job folder] [Generate passes first]").
Stage with a character but no plate shows the character on checkerboard
with "Pick a plate" — not an empty black box. Relight with a job shows
the source frame immediately, light handles **on the image**; light orbs
on black with no image is a defect (§5). Light gizmo/orbit pad, if kept,
lives in the inspector under the selected light, never as the preview.

**R14 — Before/after and bypass are always one gesture.**
MBL main bypass + per-tool bypass; Resolve wipe. → Hold `\` or hold the
Before button = before frame; per-card eye = bypass; chain-head eye =
bypass all. Scopes (Color) toggle into the left rail bottom or inspector
bottom (Resolve bottom-right analogue), 220px tall, never over the image.

**R15 — Status is a line, not a flood.**
AE Info panel analogue. → One 28px status line at the window bottom:
current state / last result / named warning, plus running-job indicator
(kind + % + Cancel) when a job runs in another section. Errors also
appear inline where they happened (preview banner, rail note). No toast
stacks; one transient confirmation max.

**R16 — Keyboard: transport + chain, discoverable.**
Space play/pause, ←/→ frame step (Shift = 10), Home/End, Delete removes
selected chain card/layer, Ctrl+Z undo for chain edits. Shortcuts listed
in System → Shortcuts. Typing in a field disables transport keys.

**R17 — Settings the shell persists are layout only.**
Rail widths, inspector collapsed, last section, preview zoom fit mode.
Stored via existing `POST /api/settings` keys where they exist
(`studio_layout`, `last_section` — see gap G6, §4.12). No new settings
file, no localStorage-only state that matters.

**R18 — Secondary depth stays reachable, never primary.**
Node view of the chain, pass tools, clean plate, depth mesh, character
plate, LUT export, shot match, gallery stills, render queue, project
save/open, host transfer: overflow menus, Library, or Export section —
present and working, zero of them in a studio's primary surface. Cutting
a feature to make the UI simple is not allowed; moving it is.

**R19 — Honest labels.**
Audio lane says renders are silent (§4.9); proxy preview says proxy;
derived/missing passes are named in the inspector, not hidden; "GPU"
passes on lite say the job switches profile. The UI never claims a
preview is full-res, a render carried audio, or a look is applied when
the engine has not said so.

**R20 — Window floor.**
Shell must remain usable at 900×600 (current Electron minimum,
`desktop/main.js`): inspector collapsed, left rail 260px, preview ≥50%
width, chain strip scrolls. Design target 1440×900; verify 1280×820
(current default) and 900×600 in Step 3 (§5).


---

## 3. Target layout per section

Common frame (all sections):

```
┌──────────────────────────────────────────────────────────────────┐
│ AMVFX  Generate Relight Stage Color Timeline Export Library System│ 48px section bar
├──────────────────────────────────────────────────────────────────┤
│ clip/job name · 1920×1080 · 24fps · frame 12/240   [view] [PRIMARY]│ 44px Info Bar (R6)
├────────────┬──────────────────────────────────────┬──────────────┤
│ left rail  │ centre preview ≥55%                  │ inspector    │
│ 260–300px  │ (transport 28px under preview where  │ 300–340px    │
│ browser    │  relevant)                           │ collapsible  │
├────────────┴──────────────────────────────────────┴──────────────┤
│ chain strip ~110px — COLOR AND RELIGHT ONLY (R7)                 │
├──────────────────────────────────────────────────────────────────┤
│ status line · running job                                       │ 28px (R15)
└──────────────────────────────────────────────────────────────────┘
```

| Section | Left rail (browser) | Centre | Inspector (selection) | Bottom | Primary |
|---|---|---|---|---|---|
| **Generate** | Passes (9 rows, R3) / History tabs; profile+speed under Passes | Clip preview (video or extracted frame, R2) + transport + waveform lane **inside transport only** | Selected pass description + output options (mode/format/container) + trim | — | Generate passes |
| **Relight** | Presets (thumbnails on user's clip) / Lights list | Job frame, relit live, light handles on image + transport | Selected light (colour, intensity, azimuth/elevation/distance, kind) or selected chain tool | Light-rig chain (key/fill/rim/back/ambient cards) | Render relight |
| **Stage** | Character / Plate pickers + placed-characters list | Composite preview live (checkerboard until plate picked, R13) | Selected character placement (scale, centre X, feet Y, depth order) + shadow/rim | — | Save composite |
| **Color** | Looks / Tools tabs (search on top, populated by default, R10) | Graded frame + before/after + transport | Selected chain layer's params (grouped, R11) + scopes toggle | Tool chain Input→…→Output + starter when empty (R7/R10) | Render grade |
| **Timeline** | Saved timelines / Build from job | Preview top-centre (≥45% height) | Selected layer properties | **Layer lanes full width** (R8) incl. Audio lane | Render timeline |
| **Export** | Export kinds (Pieces / Relit / Grade / Timeline / Host send) | Selected export summary + piece/layer checklist | Format options for selected kind | — | Export pieces (verb follows selection) |
| **Library** | Categories (Looks, Presets, Models, History, Stills, Timelines, Projects) | Selected category list/grid | Selected item detail + actions | — | — (item actions) |
| **System** | Categories (Hosts & extensions, Updates, System check, Settings, Workspace, Shortcuts) | Selected category panel | — (full-width centre) | — | — |

Notes:

- Generate waveform: the measured waveform (§4.9) is a 36px lane inside
  the transport block under the preview — it is not a timeline strip and
  carries no layer lanes. If John reads even that as a strip, Step 2 can
  drop it to a toggle; default on, it is sync information.
- Relight chain cards are the light rig, not effects. Relight's extra
  post tools (saturation, vignette, grain… in `RelightSettings`, §4.6)
  live in the inspector under a "Finish" group for the selected rig —
  they do not get a second chain.
- Color Looks tab = stack presets + looks (§4.7: two different engine
  concepts, one browser, labelled "Starter look" vs "Look" — never merged
  silently). Tools tab = 62 effects by category with stage chip.
- Export section is new as a section but not new engine work: it fronts
  export-pieces, relight render, color render, timeline render, host
  transfer/layouts (§4.9–4.10). Studios keep their own Render primary;
  Export is where pieces/host sends live.

---

## 4. API contract audit

Audited: `amvfx/desktop_api.py` (3663 lines, all routes), engine modules
named per subsection, `desktop/main.js` + `desktop/preload.js`, and
`desktop/renderer/app.js` call shapes only (what the old shell sends —
the new shell must send the same or better). Line numbers are v0.312.0.

### 4.1 Transport, token, /file

- Renderer → engine: `window.amvfx.api(method, route, body)` (preload.js)
  → IPC → `desktop/main.js` `api()` → HTTP to `127.0.0.1:<ephemeral port>`
  with header `X-AMVFX-Token: <per-launch token>`. The shell mints the
  token, passes it to the sidecar via `AMVFX_API_TOKEN`, spawns
  `python -m amvfx.desktop_api --port 0`, reads `AMVFX_API_PORT=<n>`.
- **Errors are JSON, not exceptions**: every route returns
  `{error: "<plain-language reason>"}` with 400 (bad/missing field —
  missing field is named: `missing required field 'input'`), 403 (guard),
  404 (unknown job/route), 409/413/500/502 in named cases. `main.js`
  resolves the parsed JSON regardless of HTTP status, so **the shell must
  check `result.error` on every call** — a resolved promise is not success.
- Guard (`request_rejection`, desktop_api.py:135): Host must be local;
  Origin must be `file://`/`null`/local http(s); token required on every
  request when set. Query-string token is accepted **only for `/file`**
  (media elements cannot set headers); API calls must use the header
  (the IPC proxy does). POST body cap 4 MiB; body must be a JSON object.
  Query values flatten to first value and merge under body values.
- `GET /file?path=<abs path>&token=<token>`: serves image/video files by
  extension allowlist (`.png .jpg .jpeg .gif .webp .bmp .avif .mp4 .webm
  .mov .mkv .m4v .avi .tif .tiff`), HTTP Range supported (206, suffix
  ranges, 416 on bad range), HEAD supported, `Access-Control-Allow-Origin:
  null`. 404 JSON otherwise. Renderer builds URLs exactly as old
  `fileUrl()`: `http://127.0.0.1:<port>/file?path=<enc>&token=<enc>` via
  `window.amvfx.apiPort()` / `apiToken()`. Append `&t=<ts>` to bust cache
  for rewritten preview files. **The token must never be logged, shown,
  or put in an API URL.**
- Pickers (preload): `pickFile(kind?)` — default filter clips+images
  (`mp4 mov mkv webm m4v avi png jpg jpeg gif webp bmp tif tiff`),
  `kind:"hero"` swaps avi/tif for avif; returns path or `""`.
  `pickFolder()`, `saveFile(defaultName)` (PNG filter only — gap G5),
  `openPath(p)` (returns `""` or error string), `pathForFile(file)` for
  drag-drop paths, `relaunch()`, `openInstaller()`, `userDataDir()`,
  `onShowSection(fn)`, `onUpdateCountdown(fn)`.
- Sync-route timeouts in main.js: 120s default; 300s for
  stage/looks-apply/looks-previews/relight-frame/system-check/benchmark/
  extensions-sync; 900s update-apply/ffmpeg-install. Long work must use
  async jobs (§4.5), never sync routes.

### 4.2 Status and settings

`GET /api/status` → `status_payload()` (desktop_api.py:1515):

```jsonc
{
  "version": "0.312.0", "app_dir": "...",
  "settings": { /* full settings dict, see below */ },
  "settings_warnings": ["..."],
  "export_presets": [ { "id","label","description","output_mode",
      "image_format","video_container","video_codec","video_crf",
      "exr_companion","options":{...},"warnings":[...] } ],  // YouTube/TikTok/Archive…
  "presets": [ { "id","label","category","description",
      "settings": { /* RelightSettings dict §4.6 */ } } ],   // 12 relight presets
  "custom_presets": ["name", ...],
  "custom_preset_settings": { "name": { /* RelightSettings */ } },
  "extensions": [ { "id","name","host","version","description","entry",
      "install_hint","builtin","enabled","present" } ],      // 5 built-ins
  "extension_sync": [ /* host copy sync rows */ ],
  "extension_sync_error": "",
  "models": [ { "id","pass","name","repo","profile","license","wired",
      "media","notes","commercial", /* + model_state fields */ } ],
  "model_profiles": { "lite": {"ready","missing":[],"partial":[],
      "required":[],"installed":[],"total"},
      "gpu": { ..., "deps_missing": [...] } },
  "gpu_deps_missing": [...],
  "devices": { "requested","provider_preference","onnx_fp16",
      "onnx": {"provider","device","is_gpu","available_providers",
               "fallback_reason","precision", ...},
      "torch": {"device","is_gpu","cuda_available","mps_available",
                "fallback_reason"} },
  "ffmpeg": { "available": bool, "path": "...", "source": "...",
              "needed_for": "..." },
  "history": [ /* annotated history rows, §4.10 */ ],
  "running_jobs": [ { "id","kind","target","percent","stage",
      "cancellable","cancel_requested","started_at",
      "elapsed_seconds" } ],
  "api_security": { "bind": "127.0.0.1", "token_required": bool,
                    "host_origin_guard": true }
}
```

Settings (`amvfx/settings.py` `DEFAULT_SETTINGS`, cleaned/validated on
load and save; unknown/invalid values fall back with warnings):
`theme, accent, accent2, nav_layout, density, animations, motion,
hero_media` (old-shell cosmetics — new shell ignores, R4),
`auto_update, update_interval_hours, update_countdown_seconds,
last_update_check, extensions_enabled, last_job_dir, profile
(lite|gpu), device (auto|gpu|cpu), onnx_provider, onnx_fp16,
alpha_quality, speed_profile (ultra|speed|balanced|quality), alpha_size,
depth_size, depth_polarity (near-white|near-black), alpha_source
(auto|input|model|chroma), marigold_steps, encode_preset, keep_blinks,
settings_in_output_name, temporal_deflicker, collision_policy
(overwrite|version|fail), resume, output_mode (sequence|video|exr),
exr_companion, image_format, video_container, video_codec, video_crf,
export_fps, max_width, relight_output_mode, relight_image_format,
relight_video_container, relight_video_codec, relight_video_crf,
output_options {gen:{},rel:{}}, also_exr, passes ([] = profile
defaults), last_section, panel_states, onboarding_done, cc_draft,
cc_draft_parked, cc_chain_view (cards|nodes), cc_scope_layout,
cc_scope_skin_tone, studio_layout, cc_tool_favourites, cc_tool_recents,
studio_frame_sync, recent_projects, preview_quality
(proxy|balanced|full → widths 480|960|0)`.

- `POST /api/settings` body = partial patch → `{settings: <full cleaned>}`.
  Patches merge; `output_options`/`panel_states`/`studio_layout` merge
  one level deep (`{}` clears panel_states/studio_layout).
- `GET /api/settings/export` → user-data export dict;
  `POST /api/settings/import` body = that dict → import report.
- `studio_layout` width bounds currently `cc_left/rel_left (180,460)`,
  `cc_right/rel_right (260,560)` — the 180px floor is how rails got
  squeezed; new shell clamps to R3/R5 regardless, and Step 2 should
  tighten the engine bounds (gap G6).

### 4.3 Pass list source (Generate rows)

There is **no API route** for the pass catalogue. Truth lives in
`amvfx/pipeline.py`: `ALL_PASSES = [source, alpha, depth, normal,
basecolor, roughness, metallic, specular, ao]`;
`LITE_PASSES = [source, alpha, depth, normal, ao]`;
`GPU_PASSES = ALL_PASSES`; `GPU_ONLY_PASSES = [basecolor, roughness,
metallic, specular]`; `PROFILES = (lite, gpu)`. Names/descriptions exist
only in the old renderer (`PASS_CARDS`, app.js:2748) — Step 2 must move
them into the shell as data (or add them to `/api/status`, gap G3):

| id | Label | Profile | Description (old renderer, keep wording) |
|---|---|---|---|
| source | Source | lite | Your original frames, copied into the job. |
| alpha | Alpha | lite | Character matte — white is subject, black is not. |
| depth | Depth | lite | Near/far map that drives shadows, fog and focus. |
| normal | Normal | lite | Surface direction as RGB — the main relight input. |
| basecolor | Base colour | gpu | Flat colour with the shading removed (Marigold). |
| roughness | Roughness | gpu | How rough each surface is — sharp vs soft specular. |
| metallic | Metallic | gpu | Metal vs non-metal, for tinted reflections. |
| specular | Specular | gpu | Highlight strength map for glossy relighting. |
| ao | Ambient occlusion | lite | Contact shading in creases and under the chin/hair. |

Selection semantics: omit `passes` (or settings `passes: []`) = profile
defaults, so a lite→gpu switch widens the set; explicit list = exactly
those (deduplicated, unknown names refused, empty list refused).
GPU-only passes requested on lite: desktop API coerces that job to gpu
(`_cohere_profile`) with a progress note; standing profile unchanged.

### 4.4 Picking a clip and previewing it — THE GAP

What exists today:

- Video preview = `<video src=/file?path=…>` (Range-served). Works only
  for codecs Chromium decodes. A `.mov` with ProRes/HEVC/alpha (normal
  AE exports) shows black / fires MediaError code 4 — this is John's
  "Pick a job after loading a .mov" defect class. The old shell names it
  in the status line but the preview area itself stays empty/black.
- Still preview = `<img src=/file?path=…>` (sequence of one).
- `POST /api/preflight` (§4.5) probes the input and returns
  `info {kind: video|image, fps, source_frames, resolution,
  output_resolution, frames_estimate, input_fidelity, …}` — metadata,
  **no frame image**.
- `GET /api/job-frames?job_dir=…&pass=source` → generated-job frames only:
  `{job_dir, pass, fps, frames: [abs paths], count, video: path|null,
  kind: sequence|video|exr|none, format, warning, passes: [...]|null,
  output_mode}`. Manifest-strict (declared format only, stale formats
  named in `warning`). Not usable for an arbitrary picked clip.
- Engine capability exists but is unexposed: `io_utils.extract_frames`
  (OpenCV decode, trim-aware), `io_utils.load_image/load_image_rgba`
  (stills incl. 16/32-bit TIFF), `preflight` already decodes frame 1 to
  probe. `amvfx/preview.py` is an unrelated Gradio gallery helper.

**Gap G1 (blocking): no endpoint extracts a frame from an arbitrary
mov/mp4/image path.** Minimal new endpoint for Step 2:

```
POST /api/clip-frame
  body: { "path": "/abs/clip.mov",        // required, existing file
          "frame": 0,                      // optional, default 0
          "max_width": 960 }               // optional, 160–3840, 0 = full
  200:  { "path": "/abs/clip.mov",
          "frame_path": "<user_dir>/previews/clip_frame_<digest>.png",
          "frame": <clamped index>, "requested_frame": <asked>,
          "frame_count": <int|null>, "fps": <float|null>,
          "width": <source px>, "height": <source px>,
          "kind": "video"|"image", "has_alpha": bool,
          "warnings": ["frame index … clamped", ...] }
  400:  { "error": "could not decode … — <fix>" }   // named, never black
```

Rules: decode with the same OpenCV path Generate uses (so preview truth =
generate truth); sequential decode to `frame` (exact on keyframe-seek
codecs, like `extract_frames`); downscale to `max_width`; write PNG under
the existing previews dir (`_preview_dir()`, as looks/stage previews do);
digest-keyed filename (path+mtime+size+frame+width) so re-picks cache and
a changed file never serves a stale frame; refuse directories and
job-folder pass paths with named errors. Shell behaviour: on pick, show
extracted frame immediately; try `<video>` playback in parallel and only
swap to video on `canplay`; on video error keep the still + transport
frame-stepping via repeated `/api/clip-frame` (debounced). Preview is
therefore never empty for a decodable clip (R2), and an undecodable clip
says so in the preview area with the fix.

Related small gap **G2**: no `GET /api/job-info?job_dir=…` summary
(manifest passes/frames/fps/resolution + which studios can use it).
Today the shell must combine `/api/job-frames` + history annotation +
manifest guessing. Step 2 should add it (read manifest.json + pass
presence, return `{job_dir, name, passes, missing_passes, frames, fps,
width, height, output_mode, scene_cuts, source_kind, warnings}`) so
Relight/Stage/Color/Timeline open a job with one call and honest badges.

### 4.5 Generate, preflight, job lifecycle

Async jobs are the only long-work path:

- `POST /api/job/start` body `{kind, ...payload}` →
  `202 {job_id, kind, cancellable}`. Kinds: `generate, preset-previews,
  relight, update-apply, install-model, prune-model-incomplete,
  remove-model, install-profile, workspace-cleanup, ffmpeg-install,
  timeline-render, export-pieces, color-render`. Unknown kind → 400
  naming the choices. Conflict guard: a second job that would fight the
  running one (same job folder, model cache vs generate, update vs
  anything…) is refused at registration with a plain reason naming the
  running job, its elapsed time and stage — shell shows it verbatim.
- `GET /api/job?id=<job_id>` → `{id, kind, status:
  running|done|error|cancelled, percent, stage, result, error, target,
  cancellable, cancel_requested, started_at}`. Poll ~350ms (old shell).
  `percent` is monotonic, stage text is human ("Decoding input — frame
  40/240"). Done → `result` (kind-specific, below); error/cancelled →
  `error` + `stage`. Unknown id → 404 `{error:"unknown job"}` (note:
  `error` present **and** no `status` — distinguish from a failed job).
- `POST /api/job/cancel` body `{id}` → `{id, status, cancelling,
  already_requested?, reason?, note?}`. Cancellable kinds: `generate,
  relight, preset-previews, color-render, timeline-render,
  export-pieces, install-model, install-profile` (stop at next
  checkpoint). Non-cancellable (update-apply, remove/prune-model,
  workspace-cleanup, ffmpeg-install) return `cancelling:false` + reason
  — shell shows no Cancel button for them (use `cancellable` from start
  response). Cancel of a finished job: `cancelling:false, reason:"job
  already <status>"`.
- Sync twins exist (`POST /api/generate`, `/api/relight`,
  `/api/preset-previews`, `/api/effects/render`, `/api/update/apply`)
  running the identical `_run_job` and returning result +
  `progress_log: [{stage, percent}]`. **New shell must not use them for
  user-facing work** (no progress, no cancel, timeout risk); they remain
  for API clients/tests.

Generate payload (job kind `generate`, also preflight):

```jsonc
{ "input": "/abs/clip.mov",            // required
  "out": "/abs/job_folder",            // optional, default beside source
  "profile": "lite"|"gpu", "passes": ["source","alpha",...], // omit = defaults
  "device": "auto"|"gpu"|"cpu", "onnx_provider": "auto"|"cuda"|"directml"|"coreml"|"cpu",
  "onnx_fp16": false, "speed_profile": "ultra"|"speed"|"balanced"|"quality",
  "alpha_quality": false,              // true = force 1024 alpha (bool only)
  "alpha_size": 0, "depth_size": 0, "marigold_steps": 0,  // 0 = speed profile
  "alpha_source": "auto"|"input"|"model"|"chroma",
  "depth_polarity": "near-white"|"near-black",
  "keep_blinks": true, "encode_preset": ""|"ultrafast"|...|"veryslow",
  "start_frame": 0, "end_frame": 0,   // end exclusive, 0 = to end
  "max_frames": 0, "max_width": 0,     // 0 = no limit / source width
  "output_mode": "sequence"|"video"|"exr", "exr_companion": false,
  "image_format": "png"|"jpeg"|"tiff",
  "video_container": "mp4"|"mov"|"mkv"|"webm",
  "video_codec": "h264"|"h265"|"prores"|"vp9", "video_crf": 18, // 0–51
  "export_fps": 0,                     // 0 = source fps, max 240
  "collision_policy": "overwrite"|"version"|"fail", "resume": true,
  "settings_in_output_name": false,
  "output_options": { /* Output Module options object */ } }
```

Numeric fields are strictly validated (bools/strings/NaN refused by
name). Accepted generate persists these as standing settings (requested
profile, not a coerced one) and sets `last_job_dir`.

Generate result: `{job_dir, manifest, hold_report, depth_convention,
alpha_source_effective, settings_in_output_name, settings_suffix,
contact_sheet, scene_cuts, scene_cut_count, effective_settings,
settings, history_entry, history, preset_previews: [...], warnings?}`.
Shell then loads the job into Relight/Stage/Color/Timeline state and
shows the source frame — preview never returns to "pick a job" (R2).

`POST /api/preflight` body = generate payload →
`{ok, errors: [...], warnings: [...], info: {input, out_dir, profile,
passes, kind, fps, source_frames, resolution, output_resolution,
frames_estimate, alpha_source {requested, effective}, effective_settings,
suggestion, output_preview {output_dir, job_folder, ...}, ...},
effective_settings, suggestion, alpha_source, output_preview,
settings_suffix}`. Shell probes on pick and on any payload-affecting
change (debounced); `ok:false` disables Generate with the first error
named inline. Preflight never downloads models.

### 4.6 Relight: presets, settings, frame preview, render

- Presets ride in `/api/status.presets` (12 built-ins: `studio_anime,
  sunset, neon_night, moonlight, horror_red, anime_window, golden_hour,
  crimson_key, stage_spot, night_rim, dual_rim, neon_stage`, each
  `{id,label,category,description,settings}`) + `custom_presets` /
  `custom_preset_settings`. There is no separate presets route.
- `RelightSettings` dict (the `settings` object everywhere):
  `lights: [{name: key|fill|rim|back, enabled, azimuth, elevation,
  distance, radius, color "#rrggbb", intensity, wrap,
  kind: point|spot|…, x, y, cone_angle, cone_softness, link}]`,
  `ambient_color, ambient_intensity, exposure, cel_steps, cel_softness,
  normal_strength, diffuse_mix, specular_strength, roughness_scale,
  metallic_scale, ao_strength, rim_strength, rim_power, depth_strength,
  shadow_strength, fog_strength, fog_color, lineart_preserve,
  composite_alpha, style, contrast, glow_strength, glow_threshold,
  depth_black, depth_white, depth_gamma, gobo_pattern, gobo_strength,
  gobo_angle, gobo_scale, gobo_softness, gobo_image, god_rays_strength,
  god_rays_falloff, volumetric_cone_strength, shadow_tint,
  shadow_tint_strength, saturation, vibrance, temperature, tint,
  highlights, shadows_lift, whites, blacks, gamma, lift, gain,
  hue_shift, split_shadow_strength, split_highlight_strength,
  vignette_strength, vignette_size, vignette_protect_subject,
  grain_amount, sharpen, blur_amount, chromatic_aberration, halation,
  diffusion, depth_blur, focal_depth, light_wrap, edge_glow,
  outline_strength, posterize_mix, duotone_strength, sepia,
  bleach_bypass, clarity, dehaze, teal_orange, cross_process,
  overlays: [...], animation: {...}`. Out-of-range values clamp and are
  reported as `adjustments`/`settings_warnings` — shell surfaces them,
  never silently renders different numbers.
- Live preview: `POST /api/relight-frame` body `{job_dir, frame?,
  settings? | preset?, preview_width? (default 720, 0 = full, else
  160–3840), solo_light?}` → `{frame, requested_frame, frame_count,
  path: "<job>/relit_preview.png", used_passes, derived, warnings,
  preview_width, preview_scale, elapsed_ms, settings_warnings}`.
  Display `path` via /file with cache-bust. Refused (named) while a
  generate is republishing that folder. Debounce slider drags; one
  in-flight preview, latest wins.
- Preset thumbnails on the user's clip: job kind `preset-previews`
  `{job_dir}` → result `{preset_previews: [{preset, label, path,
  used_passes, derived, warnings}]}` (frame 1, 384px, written to
  `<job>/preset_previews/`). Generate already runs this best-effort.
- Render: job kind `relight` body `{job_dir, preset? | settings?,
  output_mode: sequence|video, image_format, video_container,
  video_codec, video_crf, export_fps, encode_preset, also_exr,
  output_options, frame_range?: {start,end} | [start,end],
  save_custom_preset?: "name"}`. `preset`+`settings` merges (built-in
  preset as base); custom preset names resolve from stored presets.
  Result record: `{preset, settings, audio {ok,mode,note}, adjustments,
  animated, used_passes, derived, frames, fps, output_mode, frame_range,
  image_format, video_container, video_codec, video_crf,
  output_options, also_exr, also_exr_written, relit_exr_dir,
  skipped_frames, skipped_rejected, output_published,
  previous_output_replaced, previous_snapshot, warnings, integrity,
  relit_dir, first_frame, relit_video, relit_mp4, saved_custom_preset?,
  replaced_custom_preset?}`. Sequence → `<job>/relit/frame_%04d.<ext>`;
  video → `<job>/relit.<container>` with source audio carried when
  present (named in `audio.note` either way).
- Custom presets: `POST /api/custom-preset` — `{name, settings}` save,
  `{name, delete:true}`, `{duplicate: name}`, `{import: {...}}`,
  `{export: name}` → `{custom_presets, custom_preset_settings, saved,
  replaced, adjustments}` or `{export: {...}}`.

Relight empty-state contract for the shell: job loaded → source frame
shown immediately (job-frames), then relit preview replaces it; light
handles drawn over the image at azimuth/elevation-projected positions,
drag = azimuth/elevation, inspector sliders mirror. No job → R13 empty
state. Orbs-on-black is impossible if R2 is honoured.


### 4.7 Color: effects registry, stack, looks, starter chain

`GET /api/effects` → `{schema:2, categories, stages, blend_modes,
targets, effects:[62], aliases, presets, preset_colour_mgmt,
colour_spaces, preset_categories}`.

- categories: `Colour, Blur/Sharpen, Glow/Bloom, Shadow, Cleaning,
  Distortion, Stylize`; stages: `Subject, Matte, Lens, Camera, Post`;
  targets: `frame, subject, background`; colour_spaces:
  `srgb, linear, rec709`.
- blend_modes: `normal, multiply, screen, overlay, add, subtract,
  divide, soft_light, hard_light, color_dodge, color_burn,
  linear_dodge, darken, lighten, difference`.
- Registry entry: `{id, legacy_id, source, label, category, stage,
  params:{name:{type, default, neutral, group, preview, min, max,
  step, integer, ...}}, needs:[pass...], aliases, ui_element_id,
  previewable, preview_note, geometry, neutral_identity}`. The
  inspector renders controls FROM param specs (float/int/colour/
  choice/points/window/lut types exist) — never a hardcoded slider
  wall. `needs` drives the honest badge on a tool card (e.g. Bloom
  needs specular; on a lite job it is derived/approximated and the
  preview notes say so).
- All 62 ids (verified against `effects.registry()` at v0.312.0):
  colour.balance, colour.exposure, colour.tone,
  colour.lift_gamma_gain, colour.curves, colour.hue_vs,
  colour.qualifier, colour.lut, colour.soft_clip,
  colour.split_toning, colour.look, colour.channels, pass.levels,
  pass.contrast_stretch, pass.invert, fx.blur, fx.detail,
  fx.depth_blur, fx.bloom, fx.halation, fx.diffusion, fx.edge_glow,
  fx.light_wrap, relight.rim, relight.god_rays, fx.drop_shadow,
  relight.shadow, relight.fog, relight.ao, relight.gobo,
  clean.denoise, clean.deband, clean.morphology, clean.edge_clean,
  pass.matte_from_luma, relight.depth_cleanup, relight.lineart,
  relight.cel, relight.specular, relight.diffuse, relight.ambient,
  relight.style, relight.key_light, relight.fill_light,
  relight.rim_light, relight.back_light, fx.vignette, fx.grain,
  fx.chromatic_aberration, fx.posterize, fx.outline, fx.stylize,
  pass.geometry, stage.transform, stage.matte, stage.outline_glow,
  stage.shadow, stage.reflection, stage.match,
  stage.character_colour, stage.backdrop, stage.finish.
- Built-in stack presets (`presets`): Clean Anime, Window Light,
  Night Grade, Anime Clean, Neon Night, Sunset Film, Horror,
  Mono Ink, Pastel Dream, Golden Hour, Teal Blockbuster — compound
  stacks, distinct from Looks below. Categories map Clean/Film/
  Night/Genre/Mono in `preset_categories`.

Stack layer schema v2 (`effects.validate_stack`): entry
`{uid, effect_id, name, enabled, opacity, blend, params, target,
locked}` (+ optional window/lut); group `{uid, group:true, name,
enabled, opacity, blend, locked, collapsed, children:[...]}`.
Legacy `{id, mix, params:{value}}` migrates via `aliases`. Unknown
id/param, duplicate uid, bad blend/target refused with a named
error; numeric params clamp. Chain cards = these entries in order,
Input (colour_mgmt.input) and Output bookends per R7.

**Starter chain — exact effect ids (the "start with Balance..."
button):**

| # | id | label | needs |
|---|---|---|---|
| 1 | `colour.balance` | Colour balance | — |
| 2 | `colour.exposure` | Exposure / contrast | — |
| 3 | `fx.bloom` | Bloom | specular |
| 4 | `fx.vignette` | Vignette | alpha |
| 5 | `fx.grain` | Film grain | — |

Root cause of John's dead starter: old renderer built layers via a
helper that returned null when the descriptor was absent from the
loaded registry, so an empty/failed `GET /api/effects` made the
click a silent no-op; a stage filter could also hide the added
cards, and preview was job-gated. New shell contract: starter
works with NO job loaded; registry load failure is a named error
with Retry in the browser pane (never silent); clicking starter
resets stage/category filter to All, appends the five cards in
order, selects `colour.balance`, populates the inspector, and the
chain strip is visible immediately.

- `POST /api/effects/apply {job_dir, frame?, pass?="source", stack,
  preview_width?, colour_mgmt?, save_to_job?, name?}` OR
  `{image, stack, ...}` (still mode, capped 1280 unless
  preview_width) → `{path, before_path, notes, preview_width,
  stack, scopes, before_scopes, compiled, saved?}`. Job mode loads
  passes alpha/depth/normal/specular/ao/roughness/metallic/
  basecolor. `notes` carries derived-pass honesty — surface it.
  Scopes: histogram/waveform/parade/vectorscope data + clipping/
  gamut fields from `effects.scopes` — render on canvas in the
  inspector/scopes drawer (Resolve placement, §1.3).
- `POST /api/effects/stack {action:"load", job_dir}` →
  `{path, name, colour_mgmt, stack}`; save `{job_dir, stack, name?,
  colour_mgmt?}` → `{path, stack, colour_mgmt, name}`, writes
  `<job>/effects_stack.json` `{kind:"amvfx-effects-stack",
  schema:2, name, layers, colour_mgmt}`.
- `POST /api/effects/preset {name, stack, colour_mgmt?}` →
  `{name, stack, colour_mgmt}`; `{action:"delete", name}` →
  `{name, deleted:true}`.
- `POST /api/effects/lut {action:"parse", text, name?}` → `{lut}`;
  `{action:"export", stack, size?=33, title?, colour_mgmt?}` →
  cube + `filename`; `{action:"check", stack}` → `{problems}`.
- Render = job kind `color-render` via `/api/job/start` (sync twin
  `POST /api/effects/render` exists; shell must not use it for user
  work). Body `{job_dir, stack, out_dir?|out?, output_mode,
  image_format, video_container, video_codec, video_crf,
  export_fps, source_pass?="source"|"relit"|"basecolor",
  frame_range?, colour_mgmt?}` → record `{frames, fps,
  output_mode, frame_range, audio, image_format, video_container,
  video_codec, video_crf, source_pass, source_offset, layers,
  colour_mgmt, stack, notes, warnings, color_dir, first_frame,
  color_video, stack_path, record_path}`. Sequence
  `<out>/color/frame_%04d.<ext>`, video `<out>/color.<container>`
  (audio carried/named). Refuses an all-disabled stack unless a
  colour-management conversion is requested — show that refusal
  verbatim, it is good copy.

Looks (one-click grades, separate from stack presets):
`GET /api/looks` → `{looks:[{...fields, custom:bool}]}` — 72
built-ins at v0.312.0 (Neutral, Anime Pop, Soft Sakura, Neon
Night, Golden Hour, Cold Steel, Mono Ink, Faded Film, Dream Glow,
Spotlight Stage, God Rays, Vintage Grain, … Mothlight; full list
from `looks.BUILTIN_LOOKS`). Look fields: name, lift, gamma, gain,
contrast, saturation, temperature, glow, vignette, rays, grain,
halation, aberration, sharpen, diffusion, tiltshift, streak,
halftone, outline, mosaic, scanlines, fisheye, speedlines,
glitch, ripple, swirl, kaleidoscope, zoomblur, spinblur,
motionblur, echo, lightleak, letterbox, reflect, sparkle, plus
particle fields (petals, snow, rain, leaves, fireflies, bubbles,
confetti, hearts, stars, butterflies, feathers, embers, dust,
pollen, mist, aurora, lanterns, comets, fireworks, balloons,
kites, pinwheels, paperplanes, dragonflies, bees, ladybugs,
acorns, mushrooms, pinecones, seashells, snowflakes, icicles,
frost, dew, cobwebs, moths).

- `POST /api/looks/previews {job_dir|image, frame?}` → `{image,
  previews:[{name, custom, path, look}], frame_info, warnings,
  preview_count, custom_count, pruned_previews}` — every look
  rendered on the current frame at ≤480px. This is the Looks
  Drawer thumbnail grid (MBL anatomy §1.1): thumbnails of the
  USER'S frame, hover = live preview, click = apply. Long-running
  (300s sync timeout class) — shell shows progress state in the
  drawer, never blocks the preview.
- `POST /api/looks/apply {look:"name", job_dir?|image, frame?,
  out?, export_cube?:true|path}` → `{out, look, frame_info,
  warnings, exported_cube?}`. Job default
  `<job>/look_frame_%04d.png`; refuses pass folders / same file.
- `POST /api/custom-look`: save `{look:{...}}`, delete
  `{name, delete:true}`, import/export variants →
  `{custom_looks, looks, deleted, saved, replaced, warnings}` or
  `{export}`.

"Nothing matches" contract: browser populates from
`/api/effects` + `/api/looks` at startup, before any job; default
filter All; a search miss shows the query, a Clear button, and the
full count it is hiding. An empty browser on open is a defect.

### 4.8 Stage

Only route: `POST /api/stage` → `stage_preview(body)`. There is no
separate stage-apply/render job: the preview composite is written
to `out` when given, else the previews dir. Primary action "Save
composite" = same call with a chosen `out` (see G5: save dialog
is PNG-only today, which happens to match, but the shell needs a
format-aware picker for Export).

Body: character `character` (image path) OR `job_dir`; plate
`plate` (image) OR `plate_job_dir`; `frame`, `plate_frame`,
`alpha` path, `depth` path, `depth_value`,
`alpha_quality:512|1024` (default 1024), `scale`, `center_x=0.5`,
`bottom_y=1.0`, `depth_order`, `name`, extras
`characters:[{character|job_dir, name, scale, center_x, bottom_y,
depth_order}]` (max 12 total), `shadow_opacity=0.55`,
`shadow_softness=6`, `rim_strength=0.8`, `stage_options`,
`light_position:[x,y,z]` or `light_x/light_y/light_z`,
`look:"name"`, `out`.

Job character uses source+alpha+depth at the same frame; missing
alpha → opaque + warning; alpha/depth size mismatch resampled +
warning; plate-job frame capped 1280 wide. Response: `{path,
shadow_path, plate_path, plate_sample, placement, light,
frame_info, warnings, characters, look}`; `frame_info` may carry
job_dir/frame/frame_count/alpha_from/alpha_quality{requested,
used, upgraded}/depth_from/plate_job_dir/plate_frame/
plate_frame_count; `placement` carries visible_fraction/box/
scale/center_x/bottom_y/adjustments.

Empty-Stage fix: character alone renders on checkerboard, plate
alone is shown full-frame, both → live composite on every control
change (debounced). Off-plate/clipped placement = named warning
in the status line, not a blank canvas. Honesty (R19): Stage
saves a still composite; there is no stage video render — label
it "Save composite (still)", never imply a sequence (G8).

### 4.9 Timeline, audio waveform, export-pieces

Timeline document (`amvfx/timeline.py`): `{kind:"amvfx-timeline",
schema:1, name, job_dir, fps, frames, width, height,
scene_cuts:[], markers:[{id, frame, name, color}], layers:[...
bottom→top], lights:[], ambient:{color, intensity},
relight_settings:{}, warnings:[], missing:[{pass, reason}]}`.

Layer: `{id, name, kind, media, pass, start_frame, in_frame,
duration_frames, enabled, guide, blend, opacity 0..100,
effects:[{type, params} | compound stack layer],
relight_settings, keyframes:[{frame, property, value, easing}],
transition_in:{type:cross_dissolve|dip_to_black|dip_to_white,
duration_frames, easing}|null, overlay?, light?}`.
`LAYER_KINDS = (source, pass, relight, effect, overlay, light,
adjustment)` — **there is no audio layer kind**. Audio is a
waveform reference lane only; timeline render is a silent PNG
sequence by design; export-pieces is silent. The UI labels the
Audio lane "reference — renders are silent" (R19). This also
explains John's Audio-only strip: the old strip showed the
waveform lane without the video layers. The new Timeline section
shows every layer lane plus the audio reference lane.

Active frame: `start_frame <= f < start_frame+duration_frames`;
media frame `in_frame + (f - start_frame)`; keyframes absolute;
guide pass layers never render.

- `POST /api/timeline/build {job_dir|job, settings?|
  relight_settings?|preset?, name?}` → `{timeline}`.
  Manifest-exclusive: guide layer per generated pass except
  source, source hero layer, relight layer; missing passes named
  in `missing[]`.
- `POST /api/timeline/validate {timeline}` (or bare timeline) →
  `{ok, errors, warnings}`. Validate on every structural edit;
  errors listed by layer name in the inspector.
- `POST /api/timeline/render {timeline, job_dir?, out_dir?|out?,
  frame_range?}` → async `202 {job_id, kind:"timeline-render",
  cancellable:true}` (also `/api/job/start` kind). Default out
  `<job>_timeline`, refuses inside the job dir. Result
  `{out_dir, frames, files, stale_frames_removed, start_frame,
  end_frame, frame_range:{start, end inclusive}, fps,
  audio:{ok:false, mode:"none", note}, warnings}`; PNG
  `frame_%04d.png` 1-based.
- Saved library: `GET /api/timelines` → `{timelines:[metadata
  newest first], errors:[{file, error}], library_dir}`;
  `GET /api/timelines/<id>` or `?id=` → `{metadata, timeline}`;
  `POST /api/timelines/save {timeline, name?}` →
  `{saved:metadata, ...list}`; `POST /api/timelines/delete {id}` →
  `{deleted:metadata, ...list}`.
- **No single-frame composite preview route exists.** The engine
  has `timeline.render_timeline_frame` internally but no route
  exposes it, so a truthful AE-coupled preview (playhead frame =
  layer composite) is impossible today. Gap G4 specifies the
  route. Interim shell behaviour: preview shows the topmost
  enabled non-guide layer's frame via job-frames and labels it
  "layer preview — composite pending G4"; never fake a composite.
- `POST /api/audio/waveform {path|job_dir, buckets?=240}` →
  `{has_audio, note, duration, sample_rate, buckets, min[], max[],
  rms[], peak, path}`; job without audio → `{has_audio:false,
  note, buckets:0, min:[], max:[], rms:[], peak:0,
  duration:null}`. Only `<job>/source.<container>` counts as job
  audio. Draw min/max columns on canvas; no library needed (§5).
- Export pieces: `POST /api/timeline/export-pieces {timeline,
  job_dir?, out_dir?|out?, groups?, output_mode?,
  video_container?, video_codec?, frame_range?}` →
  `202 {job_id, kind:"export-pieces", cancellable:true}`.
  Default out `<job>_pieces`, refuses inside job, staged publish
  (cancel leaves previous export intact — v0.309.0).
  `PIECE_GROUPS = (composite, layers, overlays, passes,
  clean_plate, relit, graded, stage)`. Result manifest
  `{kind:"amvfx-export-pieces", schema:1, timeline, job_dir, fps,
  width, height, frame_range, output_mode, groups, pieces:[...],
  skipped, warnings, audio:{ok:false, mode:"none", note},
  out_dir, manifest_path, host_layouts}`. Export section presents
  groups as checkboxes with the silent-audio note attached.

### 4.10 Library / System endpoints

Models: `GET /api/models` → `{models, model_profiles,
gpu_deps_missing}`; catalog entry `{id, pass, name, repo,
profile, license, wired, media, notes, commercial, +model_state}`;
`PROFILE_MODELS lite=[depth, alpha], gpu=[depth, alpha,
alpha-quality, normals, iid]`; readiness `{ready, missing,
partial, required, installed, total}`. Discover:
`GET /api/models/discover?q=&limit=20` (1–100) → `{results}`.
Jobs: install-model `{model, force?}`, install-profile
`{profile}`, remove-model / prune-model-incomplete `{model}`
(non-cancellable, reason named).

Hosts/extensions: status `extensions` = 5 built-ins (ae-scriptui,
ae-cep, blender, davinci, fusion) `{id, name, host, version,
description, entry, install_hint, builtin, enabled, present}`;
`POST /api/extension/toggle {id, enabled}` → `{extensions}`;
`POST /api/extensions/sync {host?}` → `{extension_sync,
extension_sync_status}`; `GET /api/hosts` → `{installed, running,
chosen, chosen_running, reason, platform}` (AE-focused);
`POST /api/transfer/ae {timeline|job_dir}` (honest sent/fallback),
`POST /api/layouts {job_dir, out_dir?}`,
`POST /api/transfer/file {host, job_dir, timeline?}` (sent always
false — label as file export, never "sent to host").

Update/system: `GET /api/update/check` → `{current, latest,
update_available, error, model_changes, preserves, packaged,
apply_blocked, recent_commits}`; job update-apply
`{update_extensions?}` → `{updated, version?,
extensions_updated, extension_sync, model_changes?}` (packaged
builds cannot payload-swap — named in `apply_blocked`).
`GET /api/system-check` → readiness rows `{name,
status:ok|warn|error, detail, fix}` + workspace report.
`GET|POST /api/diagnostics` opt-in redacted bundle.
`GET /api/workspace-report`; `POST /api/workspace-cleanup`
(dry-run default, `confirm:true` strict, older_than_days/dirs) —
also job kind workspace-cleanup. `POST /api/benchmark {frames,
width, height, speed_profile, device, alpha_size, depth_size,
keep_blinks, onnx_provider, onnx_fp16}` → report + markdown.
`GET /api/ffmpeg/status`; job ffmpeg-install (non-cancellable).
`GET /api/changelog`; `GET /api/ae-plugins/probe`;
`POST /api/ae-plugins/detect`.

History/queue/gallery/project: `GET /api/history` →
`{history:[annotated rows]}` (annotation adds output_exists,
manifest_exists, manifest_valid, source_present, missing_passes,
scene_cuts, contact_sheet, status); `POST /api/history/clear` →
`{cleared, already_empty, cleared_count, history:[]}`.
Render queue: `GET /api/render-queue?payloads=` snapshot;
`POST /api/render-queue/add {kind:relight|color-render|
timeline-render, label?, payload}` → 202 `{item, ...snapshot}`;
cancel / move (delta ±1) / pause / clear-history.
Gallery: `GET|POST /api/gallery/stills {action:list|grab|delete,
source:cc|relight, job_dir, frame, stack|settings, name?, id?}` →
`{stills, warnings, still?, deleted?}`;
`POST /api/gallery/shot-match {still_id, job_dir, frame, stack,
strength}`; `POST /api/gallery/reference {path|data_url, name?}` →
`{still, stills, warnings}`. `POST /api/project/validate
{project}|{text}` → cleaned workspace + warnings.
Pass tools: `GET /api/pass-tools` → `{tools}`;
`POST /api/pass-tool {job_dir, pass, op, params?, out?}`;
`POST /api/character-plate {job_dir, out?, decontaminate?,
premultiplied?}` (strict bools); `POST /api/clean-plate` (mode,
hero_frame, alpha_threshold, dilate_px, feather, iterations,
bg_light_amount, bg_azimuth, bg_elevation, bg_color, out);
`POST /api/depth-mesh` (hero_frame, step, near, far, fov_deg,
character_mode, thickness, bulge, lights, samples, out).
All of these live in Library/System or an inspector "More"
disclosure — never as extra studio primaries (R9/R18).

### 4.11 Routes the new shell must NOT use for user work

Sync twins `/api/generate`, `/api/relight`, `/api/preset-previews`,
`/api/effects/render`, `/api/update/apply` run the same `_run_job`
but block the request (120–900s timeout classes). The shell uses
`/api/job/start` + poll + cancel for every long operation, so
progress, stage text and Cancel are always visible (R15). Sync
routes remain for API clients/hosts only.

### 4.12 Consolidated gaps — exact Step 2 additions

- **G1 (BLOCKING, R2): arbitrary-clip frame extraction.**
  `POST /api/clip-frame {path, frame?=0, max_width?=960}` →
  `{path, frame_path, frame, requested_frame, frame_count, fps,
  width, height, kind:"video"|"image", has_alpha, warnings}`;
  400 with a named decode error for undecodable codecs. Same
  OpenCV decode path as Generate, sequential decode, downscale,
  PNG in the previews dir, digest-keyed by path+mtime+size+frame+
  width; refuse directories and pass-folder paths. Shell: show
  extracted still immediately, try `<video src=/file>` in
  parallel, swap only on `canplay`; video error keeps the still
  and frame-stepping goes through clip-frame. Without G1 a
  ProRes/HEVC/alpha `.mov` previews black — John's defect #2.
- **G2: one-call job summary.** `GET /api/job-info?job_dir=` →
  `{job_dir, name, passes, missing_passes, frames, fps, width,
  height, output_mode, scene_cuts, source_kind, warnings}` so
  opening a job does not need status+history+job-frames stitching.
- **G3: pass catalogue in the API.** Add to `/api/status`:
  `passes:[{id, label, profile, description}]` (truth:
  `pipeline.ALL_PASSES/LITE_PASSES/GPU_ONLY_PASSES`; labels today
  exist only in old renderer `PASS_CARDS`). Shell and hosts then
  share one source; Generate rows render from it.
- **G4: Timeline composite frame preview.**
  `POST /api/timeline/frame {timeline, frame, preview_width?}` →
  `{path, frame, frame_count, warnings}` wrapping the existing
  `timeline.render_timeline_frame`. Without it the Timeline
  preview cannot truthfully show the layer composite at the
  playhead.
- **G5: format-aware save dialog.** `saveFile` in
  `desktop/main.js`/`preload.js` is PNG-filter only. Extend to
  `saveFile(defaultName, filters?)`, old call compatible. Needed
  by Export (video/sequence names) and Stage. Note: Step 2
  therefore touches main/preload, not renderer only.
- **G6: settings enums/bounds.** Add `export|library|system` to
  the `last_section` enum (keep old values for migration);
  tighten `studio_layout` bounds to left 260–300 / right 300–340
  (or new keys) — today's 180px floor is what allowed the squeeze.
  Old cosmetic theme/accent keys are ignored by the new shell.
- **G7 (behaviour, no new route):** Color preview with no job but
  a clip loaded works via `effects/apply {image}` /
  `looks/previews {image}` once G1 supplies the frame.
  `relight-frame` correctly requires job passes — the shell must
  not fake relighting on a raw clip; it shows the R13 empty state
  with Generate as the action.
- **G8 (labelling, no new route):** Stage save is a still
  composite via `POST /api/stage {out}`; no stage sequence render
  exists. Label honestly; a stage-render job is future work, not
  Step 2 scope.

Step 2 order: G1 first (unblocks R2 everywhere), then shell
skeleton + browsers/chain against existing effects/looks/status,
G6+G5 (small), G3, G2, G4. Nothing blocks building the skeleton,
lists, chain and inspector today; G1 blocks the never-empty
preview promise and G4 blocks truthful Timeline compositing.

## 5. Identity tokens — AMVFX's own professional look

John, 2026-12-25 13:29 EST: "It doesn't have to only look and work
like MBL/AE we still want our own style and look but it has to be
something professional." So: MBL/AE anatomy and spaciousness
(§1–§3), AMVFX identity on the surface. The identity source is the
existing app icon (`desktop/assets/icon.svg`, generated by
`desktop/make_icons.py`): deep violet `#2B1055`, violet
`#7B2FF7`, gel pink `#FF2E63`, gel cyan `#08D9D6`, gold sparkle
`#FFD166`, navy `#0B2A4A`, speedlines, crescent moon, gel-gradient
"A" with play-triangle counter. The UI takes ONE signature accent
from that palette — gel pink — on a dark neutral base. Violet is
the supporting tint (selection wash, focus ring); cyan and gold
are reserved for data semantics only (cyan = informational/
derived-pass badge, gold = warning), never decoration. No green
theme, no gradient walls: the icon's gradient appears only in the
logo mark itself and, at most, a 2px accent rule under the active
section tab. Anime touches that read premium: the A-mark, a
single speedline motif in empty states (three thin horizontal
rules, low opacity), gel-light naming in Relight (Key/Fill/Rim
already), look names as-is. Banned: snowflakes/particles in chrome,
mascots, toy radii, rainbow category colours, decoration walls.

Contrast (computed WCAG ratios): text `#F2F3F5` on base
`#16171B` = 16.13:1; muted `#B8BCC6` = 9.42:1; faint `#8E94A3` =
5.90:1 (≥4.5 body floor); accent pink `#FF2E63` on base = 4.97:1
(large text / UI components ≥3:1, and body-size accent text uses
`--accent-text #FF6B96` = 6.65:1); violet `#7B2FF7` on base =
3.06:1 — fills/rings only, never text; `--violet-text #A78BFA` =
6.58:1 for violet text; white on pink = 3.61:1, so primary-button
labels on pink are large/bold only, or use ink `#1A0A12` on
`#FF6B96` = 7.11:1. Cyan `#08D9D6` = 10.15:1, gold `#FFD166` =
12.42:1 (badges/warnings legible at small size).

Step 2 uses these custom properties verbatim (values may be tuned
only with a contrast recomputation recorded in the commit):

```css
:root{
  /* base — dark neutral, slightly violet-tinted, flat */
  --bg:#16171B; --panel:#1E2026; --panel-raised:#262932;
  --panel-sunken:#101116; --border:#33363F; --border-strong:#454A57;
  --text:#F2F3F5; --text-muted:#B8BCC6; --text-faint:#8E94A3;
  /* identity — one signature accent (icon gel pink) */
  --accent:#FF2E63; --accent-text:#FF6B96; --accent-ink:#1A0A12;
  --violet:#7B2FF7; --violet-text:#A78BFA; --violet-wash:rgba(123,47,247,.16);
  --info:#08D9D6; --warn:#FFD166; --danger:#FF5A5A; --ok:#4ADE80;
  /* type — system stack, no webfont download (offline) */
  --font:"Segoe UI",system-ui,-apple-system,"Helvetica Neue",Arial,sans-serif;
  --font-mono:"Cascadia Mono",Consolas,"SF Mono",Menlo,monospace;
  --fs-title:20px; --fs-section:15px; --fs-body:13.5px;
  --fs-small:12.5px; --fs-micro:11.5px; --lh:1.45;
  /* spacing / radius / elevation */
  --sp-1:4px; --sp-2:8px; --sp-3:12px; --sp-4:16px; --sp-5:24px; --sp-6:32px;
  --radius-s:6px; --radius-m:10px; --radius-l:14px;
  --shadow-1:0 1px 2px rgba(0,0,0,.35);
  --shadow-2:0 8px 28px rgba(0,0,0,.45);
  /* layout (R3/R5/R7) */
  --rail-left:280px; --rail-right:320px; --infobar-h:44px;
  --chain-h:110px; --status-h:28px;
  --focus-ring:0 0 0 2px var(--bg),0 0 0 4px var(--violet-text);
}
```

Application: accent = primary action per studio (R9), active tab
rule, selected chain card border, playhead. Violet wash =
selected row/card background. Everything else neutral. Icons:
Lucide (§6), 18px, 1.75 stroke, `currentColor`, always paired
with a text label in rails/toolbars (icon-only only in transport
with aria-label + tooltip). Numbers/timecode/paths in
`--font-mono`. Later, feasibly: CEP panel and Blender panel reuse
the same token values (CEP is HTML/CSS so the custom properties
port directly; Blender is Python UI — map accent/selection colours
only, no layout promise).

## 6. Library scavenge — licence-clean JS for the redo

John, 2026-12-25 13:27–13:28 EST: use the JavaScript/Electron
ecosystem — anime.js, three.js, "find more APIs and libraries and
other components". Rules for every adoption: MIT/Apache/BSD/ISC
only (verified from the project's own repo/site, cited); vendored
as local files under `desktop/renderer/vendor/` with the licence
file beside them; **no runtime CDN, works offline**; no build
step (UMD or native ESM file dropped in — anything needing a
bundler is reject/defer); motion/polish serves the MBL-simple
spacious layout, never squeeze or decoration; respect
`prefers-reduced-motion` (all animation durations → 0 / instant
state change); three.js must never block the preview — WebGL
unavailable ⇒ 2D fallback, preview unaffected. Electron is
`^33.0.0` (`desktop/package.json`), i.e. Chromium 130-class:
CSS grid, container queries, `:has()`, popover, dialog and
same-document View Transitions are native — use them before
reaching for a library. Sizes are min+gzip approximations from
project pages/registries at research time; Step 2 records exact
vendored file sizes.

### Adopt

| Library | Licence (verified) | Version/activity | Size | Visible AMVFX use |
|---|---|---|---|---|
| anime.js | MIT — project site/repo; v5.1.0 current Dec 2026, v4 modular ESM | 5.1.0 (2026-12-16) | core modules ~11–18 KB gz; full ~24.5 KB gz (v4 figures, animejs.com) | Panel/section transitions, chain-card add/remove/reorder settle, drawer slide, preview crossfade on frame swap, micro-interactions (button press, toggle). `createDraggable` candidate for relight handles/chain drag if Sortable not used there. Reduced-motion: skip to end state. |
| three.js | MIT — mrdoob/three.js LICENSE | r188 / npm 0.188.0 (2026-12-21), monthly cadence | ~150–170 KB gz core module (lazy-loaded only) | ONLY: (a) Relight 3D light gizmos — orbit ring + light orbs in true 3D over/around the preview, drag = azimuth/elevation; (b) Stage depth-mesh preview (existing `/api/depth-mesh` output); (c) nothing else. Lazy `import()` on first Relight/Stage-3D open; WebGL fail ⇒ existing 2D handles. NOT for timeline scrub (native canvas/rAF is smoother and honest) and NOT as preview renderer. |
| Lucide icons | ISC (portions MIT from Feather) — lucide-icons/lucide repo LICENSE | active, 2000+ icons | ~0.3–0.6 KB per icon inline SVG; vendor only used icons (~40 ⇒ <25 KB) | All chrome icons: sections, transport, chain card actions, layer eye/lock, status. Inline SVG sprite vendored locally; no icon font, no CDN. |
| SortableJS | MIT — SortableJS/Sortable | 1.15.7 (2026-02-11), maintained | ~17.9 KB gz, zero deps, UMD+ESM | Chain reorder (Color/Relight), timeline layer reorder, render-queue reorder. Drag ghost + insertion line; keyboard alternative (Alt+↑/↓) wired by shell. |
| Floating UI (`@floating-ui/dom`) | MIT — floating-ui/floating-ui | 1.8.0 line, active | ~6–8 KB gz (core+dom, ESM) | Menus, tooltips, popovers (effect-card menu, look actions, inspector help) — collision-aware positioning instead of hand-rolled clipping bugs. Native popover API for the top-layer; Floating UI only positions. |
| Split.js / Split Grid | MIT — nathancahill/split | 1.6.x, stable/slow | 1–2 KB gz | Rail/inspector resize gutters with min/max clamps enforcing R3/R5 (260–300 / 300–340). Shell adds keyboard resize (gutter is pointer-only upstream). |
| vanilla-colorful | MIT (web components, ~2.7 KB gz) | maintained | ~2.7 KB gz | Colour params in inspector (light colour, balance tint): `<hex-color-picker>` drop-in, `::part()` themed to tokens. Native `<input type=color>` remains the fallback. |
| wavesurfer.js | BSD-3-Clause — katspaugh/wavesurfer.js | 8.x (8.1.x Dec 2026), active; UMD global available | ~30–45 KB gz core | DEFER-adopt: only if canvas min/max drawing from `/api/audio/waveform` proves insufficient (zoom/regions). Default: draw buckets natively (§4.9) — engine already computes peaks, no decode in renderer. Listed so Step 2 does not hand-roll a worse player; adopt only with a named need. |

Adopted total (excluding lazy three.js and deferred wavesurfer):
≈ 60–75 KB gz — sane against an Electron shell, and every piece
replaces hand-rolled squeeze/clipping/drag code.

### Reject / defer, with reason

| Library | Licence | Verdict |
|---|---|---|
| GSAP | Proprietary "no charge" standard licence (Webflow), not MIT/Apache — free incl. plugins since 2025, but revocation/competitor clauses | Reject: licence not in the clean set; anime.js covers the need under MIT. |
| iro.js (colour wheel) | MPL-2.0; project on hiatus | Reject: copyleft file-level obligations + hiatus; vanilla-colorful + native input cover it. A true lift/gamma/gain wheel is drawn on canvas by the shell (Resolve anatomy) — no lib needed. |
| Pickr | MIT, ~8.2 KB gz, maintenance mode/feature-frozen | Defer: fine licence, but overlaps vanilla-colorful; one picker only. |
| noUiSlider | MIT (refreshless.com) | Reject: native `<input type=range>` styled with tokens + number field is the MBL/AE pattern (slider+value); a slider lib adds a second visual language. Range inputs also give keyboard/ARIA free. |
| Video.js / Plyr / Vidstack / Media Chrome | Apache-2.0 / MIT | Reject: player chrome for web video; AMVFX preview is a frame-accurate studio viewer (transport owned by shell, frame-step via G1/job-frames, codec honesty). A player skin would fight R2/R15. Native `<video>` + extracted still is correct. |
| vis-timeline | Apache-2.0 OR MIT dual | Reject: calendar/Gantt item model, heavy CSS, fights AE lane anatomy (guide layers, keyframes, blend). Timeline lanes are shell canvas/DOM (§3). |
| Konva / Fabric.js | MIT; ~55 / ~92 KB gz | Defer: canvas scene graphs. Stage placement handles + relight 2D fallback are a handful of draggable points — DOM/SVG overlay suffices. Revisit only if Stage grows freeform masking. |
| PixiJS | MIT; ~430 KB gz core class | Reject: game-scale WebGL renderer; preview must stay a truthful `<img>/<video>`/canvas, three.js already covers the one 3D need. |
| TanStack Virtual / react-window etc. | MIT | Reject/defer: framework-oriented, bundler assumed; lists here are ≤72 looks / 62 effects / history rows — CSS `content-visibility:auto` native virtualisation is enough. |
| Tippy.js | MIT but last release 6.3.7 (2021) | Reject: stale; Floating UI is its successor line. |
| Toastify / react-toastify | MIT | Reject: status line (R15) is the single feedback surface; toasts would reintroduce report-flood in UI form. Errors/warnings live in status + inspector, persistent until dismissed. |
| Tabler Icons | MIT, 7000+ icons | Defer: excellent set, but one icon language only — Lucide chosen; do not mix. |
| Shoelace / Web Awesome, Radix, MUI, Bootstrap | MIT/Apache | Reject: full design systems needing bundler/framework or imposing a foreign visual language; AMVFX tokens (§5) + native elements are the system. |
| uPlot / Chart.js (scopes) | MIT | Reject: scopes are image data (histogram/waveform/parade/vectorscope arrays from `/api/effects/apply`) drawn on canvas directly; a chart lib's axes/legends are decoration here. |
| tldraw | Paid production licence | Reject: licence. Excalidraw MIT but a whole whiteboard — wrong tool. |
| Shepherd.js / Intro.js (tours) | AGPL-3.0 | Reject: copyleft. No tour overlay in scope anyway. |

Native-first list (no library): CSS grid shell, container queries
for card density, View Transitions for section change (guarded by
`document.startViewTransition` existence + reduced-motion),
`<dialog>`/popover for modals/menus, Pointer Events + rAF for
scrub/playhead, Canvas 2D for scopes/waveform/curves/wheels,
`content-visibility` for long lists, WAAPI/`element.animate` for
one-off micro-motion where anime.js is overkill.

Vendoring route (Step 2): download release files once, commit
under `desktop/renderer/vendor/<lib>-<version>/` with `LICENSE`
and a `VENDOR.md` line (name, version, licence, source URL,
sha256, size). Import map or relative ESM imports; no npm install
at runtime, no CDN `<script src=https://…>`, CSP stays
self-only. Update = replace folder + re-verify licence, never
auto-update.

## 7. Acceptance checklist — John's photo defects → Step 3 proof

Step 3 proves each row with a screenshot/photo of the running app
plus the state assertion, at 1440×900, 1280×820 (default) and
900×600 (floor). A row without visible proof is not done.

| # | Defect (2026-12-25 photos) | Proof required |
|---|---|---|
| 1 | Squished vertical-letter pass cards | Generate at all three sizes: 9 pass rows, horizontal readable name+description, rail ≥260px, lite/gpu badges, no vertical text anywhere (grep renderer CSS for `writing-mode:vertical` = 0 hits). |
| 2 | Preview "Pick a job" after loading a `.mov`, and while generating | Load a ProRes/HEVC `.mov`: extracted frame (G1) visible immediately with filename/fps/size readout; during generate the source frame + progress + Cancel stay visible; an undecodable file shows a named codec error in the preview area with the fix — never black, never "Pick a job" once a clip is loaded. |
| 3 | Color looks/tools "nothing matches" | Open Color with no job, no search: Looks grid and Tools list populated (72 looks / 62 effects counts shown); search a nonsense string ⇒ query + Clear + hidden count; Clear restores full list. |
| 4 | "start with Balance..." starter does nothing | Click starter with no job: five chain cards appear in order `colour.balance → colour.exposure → fx.bloom → fx.vignette → fx.grain`, first selected, inspector populated. Simulate registry failure: named error + Retry, not silence. |
| 5 | Chain empty | Color and Relight show Input → (starter/Add) → Output in a ~110px bottom strip, cards ~148×84, horizontal scroll; strip absent in Generate/Stage/Timeline/Export/Library/System. |
| 6 | Relight light orbs on black, no image | Job loaded: source frame fills preview, then relit frame; handles sit ON the image, drag changes azimuth/elevation and the preview updates; inspector sliders mirror. No job: R13 empty state with Open/Generate. WebGL off ⇒ 2D handles, preview intact. |
| 7 | Stage empty | Character only ⇒ checkerboard composite; plate only ⇒ plate full-frame; both ⇒ live composite; scale/position/shadow/rim controls visibly change it; Save composite writes the chosen PNG and confirms the path. |
| 8 | Timeline strip in studios shows only Audio lane | No lanes/waveform strip in Generate/Relight/Stage/Color (transport only). Timeline section: preview top-centre, ruler+playhead, ALL layer lanes (source/pass guides/relight/effect/overlay/light/adjustment) + Audio lane labelled reference/silent; scrub moves playhead and preview frame together; eye/lock/select/inspector work; validate errors named by layer; render + export-pieces show progress/Cancel/result paths. |
| 9 | Squeezing / hodgepodge generally | Preview ≥55% width at 1280, ≥50% at 900 with inspector collapsed; rails within 260–300 / 300–340; flat neutral tokens (§5), one pink primary per studio, no green, no gradient walls; single status line; keyboard: Space transport, ←/→ frame step, Delete layer, Ctrl+Z undo. |
| 10 | Honesty | API errors shown verbatim/named; warnings + settings adjustments surfaced; derived-pass, silent-audio and still-only-Stage labels present; token never visible in UI or logs; reduced-motion disables animation; offline launch (no network) fully functional with vendored libs. |

## 8. Sources

Reference anatomy (read 2026-12-25; marketing claims flagged in
§1.4 and not relied on):

- Magic Bullet Looks overview — https://help.maxon.net/rg/en-us/Content/html/03-MBL-overview-of-looks-interface.html
- MBL Looks Drawer — https://help.maxon.net/rg/en-us/Content/html/05-MBL-looks-drawer.html
- MBL Tools Drawer — https://help.maxon.net/rg/en-us/Content/html/09-MBL-tools-drawer.html
- MBL Tool Chain — https://help.maxon.net/rg/en-us/Content/html/14-MBL-tool-chain.html
- MBL Scopes — https://help.maxon.net/rg/en-us/Content/html/06-MBL-scope-pane.html
- MBL Colour Management — https://help.maxon.net/rg/en-us/Content/html/07-MBL-color-management.html
- After Effects workflow/terminology — https://www.adobe.com/learn/after-effects/web/aftereffects-workflow-terminology
- AE workspaces/panels/viewers — https://helpx.adobe.com/no/after-effects/using/workspaces-panels-viewers.html
- AE composition basics — https://helpx.adobe.com/content/help/en/after-effects/desktop/work-with-compositions/composition-settings/composition-basics.html
- AE create composition — https://helpx.adobe.com/ph_fil/after-effects/how-to/create-composition-animation.html
- Resolve Colour page (layout only) — https://www.blackmagicdesign.com/products/davinciresolve/color
- Resolve walkthrough cross-check — https://pacinghouse.com/guides/color-grading-davinci-resolve/

Library licence/version checks (project repos/sites and registry
data returned by search, 2026-12-25):

- anime.js — https://animejs.com/
- three.js r188 — https://JavaScriptlibraries.com/package/three/v/0.188.0
- Lucide — https://github.com/lucide-icons/lucide
- SortableJS — https://JavaScriptlibraries.com/package/sortablejs
- Floating UI — https://github.com/floating-ui/floating-ui
- Split.js — https://github.com/nathancahill/split
- wavesurfer.js — https://github.com/katspaugh/wavesurfer.js/
- noUiSlider (MIT, rejected on fit) — https://refreshless.com/nouislider/download/
- GSAP free-but-proprietary licence — https://webflow.com/blog/gsap-becomes-free
- Video.js v10 sizes/Apache — https://videojs.org/blog/videojs-v10-beta-hello-world-again
- Tabler Icons — https://github.com/tabler/tabler-icons

Repo state audited: `~/workspace/amvfx` v0.312.0 commit `e5f55c3`
(GitHub live v0.308.0; no push made or requested by this step).
Engine sources: `amvfx/desktop_api.py`, `amvfx/effects.py`,
`amvfx/looks.py`, `amvfx/timeline.py`, `amvfx/pipeline.py`,
`amvfx/settings.py`, `desktop/main.js`, `desktop/preload.js`,
`desktop/package.json`, `desktop/make_icons.py`,
`desktop/assets/icon.svg`.
