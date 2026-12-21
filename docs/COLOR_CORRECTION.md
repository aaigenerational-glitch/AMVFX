# Color Correction tab & effects v2

The desktop app's **Color Correction** tab (between Stage & Looks
and Presets) grades a job folder with a **layer chain**, in a
Magic Bullet Looks-style layout: Looks browser (left), before /
after / split preview + scopes (centre), Tools grid + inspector
(right), layer chain (bottom).

## Effects v2

- **62 compound effects, 342 grouped typed settings** (slider,
  number, colour, enum, bool, points/curves), each tagged with an
  MBL stage: Subject, Matte, Lens, Camera or Post.
- Legacy single-slider effect ids alias-migrate, so stacks saved
  by older versions still load.
- 59/61 effects are previewable in a colour stack; the two
  pass-chain-only effects are refused with the reason shown,
  never silently approximated. Non-post relight layers are noted
  pass approximations.
- Each layer: bypass, strength (opacity), 15 blend modes, target
  (frame / subject / background), lock, duplicate, drag or
  keyboard reorder. Duplicate layers are meaningful.

## Workflow

1. Pick a job folder (shared with Relight) and a frame.
2. Click or drag tools into the chain, or apply a look / stack
   preset (replace or append). Look thumbnails render on your
   own frame.
3. Tune the selected layer in the inspector; the preview renders
   pass-aware, coalescing rapid edits and caching identical
   stacks.
4. Save the stack into the job (`effects_stack.json`) or as a
   named stack preset; load either back later.
5. **Render / Export** grades every frame to an image sequence
   (`<job>/color/frame_0000.png…`) or video (`<job>/color.mp4`),
   validated before rendering and published atomically — a cancel
   or failure leaves the previous colour render untouched.

## Groups + copy/paste grade (v0.275.0)

- **Group** wraps the selected layer in a folder node: drag
  layers/tools onto the folder (card or node), add tools
  while it is selected, collapse, bypass/strengthen/blend
  the whole folder, move layers in/out, ungroup. Children
  render as a sub-stack; the folder composites the result.
  Groups nest (max 4 deep) and ride stacks, presets, drafts
  and undo.
- **Copy grade** / **Paste grade** move a whole chain
  between jobs: copy on one job, switch, paste (append;
  Shift-click replaces). The grade is kept in the app and on
  the system clipboard with its source job named.

## Shot matching (v0.274.0)

- **Match to still** estimates white balance / exposure /
  saturation toward a gallery still from overall colour
  statistics and adds editable **Shot match (estimate)** layers.
  **Match strength** re-estimates in place from the base grade.
  It is an estimate, not a local/object match; clipped or
  near-grey frames are named in the status line.
- **Match frame to reference** (v0.277.0): drop any reference
  image on the gallery drop zone (or click to pick). It joins
  the library as a Reference still and the estimate runs
  toward it; wipe-compare and Match strength work as above.

## Node graph, gallery stills & scopes (v0.273.0)

- **Cards / Nodes** over the layer chain: the node graph runs
  Input → layers → Output left to right; click selects, drag
  reorders (tools drop onto a node to insert), bypass on the
  node. Stage filter dims rather than hides. View persists.
- **Grab still** saves the graded frame to the gallery stills
  library (`~/.amvfx/stills/`; Relight has **Grab still to
  gallery** for relit frames). **Wipe vs live** compares a
  still against the current preview with the **Wipe** slider.
- **Scopes**: Single / 2-up (waveform + vectorscope) / 4-up
  layouts, engine-measured clipping percentages with edge
  ticks, and a vectorscope skin-tone line toggle. Choices
  persist in settings.

## Power windows & LUTs (v0.272.0)

- **Power window**: every layer's inspector has a gradient mask
  (ellipse/rectangle, feather, rotation, invert) composited with
  the layer target in the engine. Drag the outline on the
  preview; **Key position at frame** stores static keyframes
  (interpolated between, held at the ends, applied per frame in
  the full render). Not tracked — keyframe a moving subject.
- **LUT (.cube)**: **Import LUT (.cube)** adds a LUT layer with
  the table on the layer (self-contained in stacks/presets);
  **Export .cube** bakes a colour-only chain at 17/25/33 through
  the preview engine and refuses spatial/masked layers by name.

## Production tools (v0.269.0)

- **Colour wheels**: Lift / Gamma / Gain / Offset wheels in the
  inspector for the Lift/Gamma/Gain/Offset layer (`colour.wheels`
  is an alias id for it). Drag the puck (arrow keys nudge,
  double-click resets), use the per-wheel **Master** slider, or
  edit the grouped numeric sliders — all three stay in sync.
- **Curves**: one editor with **RGB / R / G / B** channel tabs
  (other channels drawn faint), draggable points, click empty
  space to add, double-click a point to remove, **Reset curve**
  per channel, numeric point rows kept. Hue-vs-Sat / Hue-vs-Lum
  get the same editor with their own tabs.
- **Qualifier**: **Eyedropper from preview** — click a pixel in
  the preview to set the hue centre from the sampled colour
  (letterbox clicks and near-grey samples say so), plus a
  prominent **Show mask** toggle synced with the grade params.
- **Undo/redo + snapshots**: every chain edit is undoable
  (**Ctrl+Z** / **Ctrl+Y**, toolbar buttons; a slider drag is
  one step). **Snapshot** freezes the chain (with the current
  preview as its thumbnail); **Compare** renders a snapshot on
  the preview without touching the chain, **Restore** brings it
  back as an undoable edit.
- **Starter looks**: categorised built-in stacks — Clean (Clean
  Anime, Anime Clean), Film (Window Light, Sunset Film, Golden
  Hour, Teal Blockbuster), Night (Night Grade, Neon Night),
  Genre (Horror, Pastel Dream), Mono (Mono Ink) — filterable by
  the category chips in the Looks browser, thumbnails rendered
  on your own frame like every other look.

## Keyboard

`?` help · `Ctrl+Tab` / `Alt+1`–`9` sections · `/` search ·
hold `\` before-peek · `Ctrl+Z`/`Ctrl+Y` undo/redo ·
`B` bypass · `Ctrl+D` duplicate ·
`Delete` remove · `Alt+←/→` move layer · `←/→` select in chain ·
`Ctrl+S` save stack · `Ctrl+E` render/export. Shortcuts pause
while typing in a field.

## After Effects

The CEP panel's Color tab opens a job's saved stack or applies a
stack preset (built-ins + `~/.amvfx/effect_stacks.json`) to the
active comp as one adjustment layer: record-only opacity sliders
plus the closest built-in AE effect at defaults where one exists,
with per-layer notes for everything not translated. The ScriptUI
panel has no Color tab.

## Bundle 18 (v0.276.0): HDR / wide gamut, soft clip, gamut scope

AMVFX grades in 8-bit SDR sRGB/BT.709. HDR input (PQ/HLG,
10-bit) converts to 8-bit SDR on decode — highlight range
above SDR white clips in every pass; it is not tone-mapped
and no HDR metadata is written (exports tag BT.709 SDR).
Wide-gamut input (Rec.2020 / Display P3 primaries, probed in
preflight) converts to sRGB, so out-of-sRGB colours clip to
the gamut edge and can shift hue.

Tools: **Soft clip (HDR roll-off)** (`colour.soft_clip`, the
62nd compound effect; 342 settings total) as the last layer
rolls highlights/shadows toward the rail through a tanh knee
(strength, highlight/shadow knees, mode; identity below the
knee; colour-only, so it LUT-bakes). The **Gamut warning**
scope plots per-column density of saturated pixels with a
channel on the rail, and the clipping readout adds the
gamut-edge percentage with the R/G/B split. The same notes
live in the app under the scopes ("HDR / wide gamut — what
AMVFX does").
