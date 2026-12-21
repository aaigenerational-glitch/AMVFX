# AMVFX UI Research — 2026-12-20

> Purpose: clean-room research for an AMVFX UI redo, centred on a new
> **Color Correction** tab, with whole-app polish. References are catalogued
> for workflow/layout ideas only. Do not copy assets, icons, preset names
> beyond generic tool names, code, screenshots, or text from any source.
> Summaries below are short factual paraphrases written for AMVFX.
> No file other than this one was changed for this research; not committed.

## 0. Executive takeaways

1. **Preview is king, chain is visible, inspector is contextual.** Every
   successful grading/compositing UI (Magic Bullet Looks, Resolve Colour,
   Nuke, Lightroom) keeps a large central viewer, a visible ordered
   processing chain (tool chain / nodes / effect stack / panel order), and
   one inspector that edits only the selected item. AMVFX should not present
   ~150 effects as one endless settings scroll.
2. **Presets first, tools second, parameters third.** Looks/Lightroom win
   onboarding because a thumbnail browser applied to *your own frame*
   precedes deep controls. A preset must decompose into editable tools —
   never a black box.
3. **Stages teach order.** Subject → Matte → Lens → Camera → Post is a
   physical metaphor for processing order. AMVFX needs its own stage
   labels (see §7) so users learn why vignette/grain go late and
   white-balance/exposure go early, without copying Looks branding.
4. **Scopes/histogram are not decoration.** Resolve/Premiere/Looks put
   waveform/parade/vectorscope/histogram one toggle away, docked, live.
   Without them colour work is guesswork, especially for anime line art
   where clipping/crush is easy to miss.
5. **Dense ≠ cramped.** Blender/VS Code/Figma UI3/Resolve achieve density
   via 11–13px type, 24–28px rows, 4/8px spacing, hairline dividers,
   collapsible sections, and resizable panels — not via smaller click
   targets everywhere or unbounded scroll.
6. **Panels, workspaces, persistence.** AE/Nuke/VS Code/Blender all let
   users dock/tab/collapse/resize and save layouts. For AMVFX (HTML/CSS/JS,
   likely Electron/desktop + web), a fixed-but-resizable 3-column shell
   with collapsible rails + saved layout in local storage is the right
   scope; full tear-off docking is a later, optional layer.
7. **Every control needs:** label, numeric field (tabular), slider/drag,
   reset (double-click + button), bypass where applicable, keyboard
   focus, tooltip with range/shortcut, and a modified indicator. That
   single row pattern, repeated, is most of perceived pro quality.

---

## 1. Magic Bullet Looks — workflow & layout

### 1.1 Core workflow
- Host effect is minimal (Edit button + overall Strength); the real work
  happens in a dedicated full-window designer, then returns to host.
  Lesson for AMVFX: a dedicated Color tab/workspace, not a popover.
- Three-step loop: apply → pick/tweak a look → confirm. Preset selection
  populates an editable tool chain; tweaking any tool and saving creates
  a custom preset. Custom single-tool settings can also be saved.
- Preset thumbnails render the *current frame*, so scanning dozens of
  looks is a visual decision, not a name-guessing exercise. A larger
  theatre/slideshow mode exists for browsing.
- Strength acts like opacity for the whole look — essential for anime,
  where a full-strength film emulation usually destroys flat colour.

### 1.2 Layout anatomy
- Centre: large preview. Below it: horizontal **tool chain**, processed
  left → right, each tool a card/chip with name, icon/thumbnail, power
  (bypass) toggle; whole-chain power at one end; `+` to add.
- Left drawer: **Looks** preset browser (categories, favourites, search
  in modern versions), retractable; swapping left rail to **Scopes**.
- Right drawer/pane: **Tools** browser *or* **Controls** for the selected
  tool — the two share space, toggled by vertical edge tabs. This is the
  key space-saving trick: browse vs edit are modes, not two columns.
- Top info bar: colour-management / preview transform, project settings,
  before/after, zoom, confirm/cancel.
- Drag a tool from drawer onto chain; a camera/stage diagram appears
  during drag to show where it may legally land. Some tools are
  stage-locked, some (Exposure) are allowed anywhere.
- Selected tool's controls appear in right pane, in real-world units
  where possible (stops, filter grades, %). Keyboard/trackpad mode lets
  keyboard move between controls and trackball/trackpad edit values.

### 1.3 Tool chain stages (factual taxonomy)
| Stage | Meaning | Representative tools (generic names) |
|---|---|---|
| Subject | Lighting/pre-correction before virtual camera | Exposure, Fill/Spot Fill, Contrast, Curves, 3-way corrector, Hue/Sat, Warm/Cool, Pop, Crush, Saturation, Grad/Spot Exposure |
| Matte | Matte-box filters in front of lens | Diffusion, Colour Filter, Gradient, Star Filter, Lightflex, Sky Filter |
| Lens | Lens behaviour | Vignette, Anamorphic Flare, Haze/Flare, Edge Softness, Swing-Tilt, Chromatic Aberration, Lens Distortion, Deflare |
| Camera | Recording medium/process | Film Negative/Print stocks, 2-/3-Strip, Bleach Bypass (neg), B&W, Colour Reversal, Film Grain, Shutter Streak, Shoulder |
| Post | Finishing correction | Lift/Gamma/Gain, 3-/4-Way, Curves, HSL ranges, LUT, Print Bleach Bypass, Saturation, Duotone, S-Curve, Channel Mixer |

Modern Looks also groups tools functionally in docs: Colour Correction
(Colorista-style 3-way + HSL + Curves in one tool, 4-Way, Pop,
Hue/Saturation, LUT, Channel Mixer, Duotone, S-Curve), Film (negative,
print, halation, grain/renoiser, bleach bypass, telecine net, shoulder),
Lens/Matte (diffusion, vignette, flare, etc.), plus Input/Output colour-
management tools pinned at chain ends in custom mode.

### 1.4 Per-tool controls — patterns to adopt
- One tool = one inspector card: preset row (load/save), then grouped
  sliders; colour tools add wheels + numeric readouts; spatial tools
  (vignette, spot, gradient) add centre/position control linked to an
  on-preview handle.
- 3-way corrector: shadow/midtone/highlight wheels (= lift/gamma/gain),
  plus temperature, tint, exposure, contrast, HSL, curves, range graph
  showing which tones each wheel affects, matte preview toggle.
- Film tools: stock dropdown, temperature/tint, exposure, contrast,
  saturation, grain, strength — i.e. emulation + trim controls together.
- Every tool: bypass, reset, duplicate, delete, rename/save-as-custom,
  drag to reorder (within legal stages).

### 1.5 What NOT to copy / adapt for anime
- Do not copy preset names, thumbnails, icons, drawer artwork, or the
  exact five stage names as branding — use AMVFX's own stage vocabulary
  (§7.3) with the same underlying order logic.
- Film-stock emulation is secondary for AMV; flat-colour protection
  (skin/flat-fill range protection, line-art preservation, alpha-aware
  grading) must be first-class, which Looks does not prioritise.
- Hover-only drawers are undiscoverable; AMVFX rails should be pinned/
  collapsible with visible labels, hover as enhancement only.

**References — Looks**
- Maxon help, interface overview: https://help.maxon.net/rg/en-us/Content/html/03-MBL-overview-of-looks-interface.html
- Maxon help, colour management: https://help.maxon.net/rg/en-us/Content/html/07-MBL-color-management.html
- Maxon help, film tools: https://help.maxon.net/rg/en-us/Content/html/13-MBL-film-tools.html
- Maxon help, colour-correction tools: https://help.maxon.net/rg/en-us/Content/html/12-MBL-matte-tools.html
- Surfaced Studio walkthrough: https://www.surfacedstudio.com/reviews/vfx-vlog-16-magic-bullet-looks/
- Videomaker review (tool chain/drawers): https://www.videomaker.com/article/c5/13668-red-giant-magic-bullet-looks-video-filter-software-review/
- Mixing Light overview: https://mixinglight.com/color-grading-tutorials/magic-bullet-looks-3-an-overview/
- Designer notes (Prolost): https://prolost.com/?offset=1177193700267
- Legacy Tools Drawer docs mirror: https://adriengontier.com/doc/_PluginAE/red%20giant%20CS6/MBSuite_Mac_Full/User%20Guides%20and%20Extras/Magic%20Bullet%20Looks%202/Source_Files/UI-Tool-Drawer.html
- B&H suite listing (tools/scopes summary): https://www.bhphotovideo.com/c/product/1119910-REG/red_giant_mbt_suite_d_magic_bullet_suite_12.html
- Adorama Looks 4 listing: https://www.adorama.com/rdgmbtld.html?srsltid=AfmBOopCH4C_V6_El3CJXicG2Lc964mtL3A9_HQscWHlka0FEhsBZELB
- Online Tutorials course outline: https://www.onlinetutorials.org/video-design/color-correction-and-film-looks-using-magic-bullet-looks/

---

## 2. DaVinci Resolve Colour page

### 2.1 Layout anatomy (default)
- Top row: **Gallery** (left, stills/grades/albums/memories),
  **Viewer** (centre), **Node Editor** (right).
- Under viewer: thumbnail timeline + ruler (clip navigation).
- Bottom third: palette columns — Primaries wheels, Curves, and a
  switchable right palette (Scopes / Keyframes / Info / etc.). At
  <1920×1080 palettes consolidate from 3 columns to 2 — a responsive
  rule AMVFX should copy explicitly.
- Page tabs along the bottom (Media/Cut/Edit/Fusion/Colour/Fairlight/
  Deliver) make Colour a *room*, not a panel. AMVFX tabs should feel
  the same: switching tab changes the whole workspace, state preserved.

### 2.2 Nodes
- Each node = one non-destructive stage; serial order matters; parallel/
  layer/splitter-combiner for secondaries. Node thumbnails, labels,
  bypass, and a fixed input→output spine make order legible.
- Practical starter structure taught everywhere: 1 Primary balance,
  2 Curves/refinement, 3 Secondary/selective, 4 Look/LUT, 5 Output trim.
  AMVFX chain presets should ship exactly such a labelled starter chain.
- For AMVFX, a linear chain (Looks-style) is friendlier than free nodes
  for most users; offer node view later only if parallel secondaries
  (e.g. skin-only vs background) become a real demand.

### 2.3 Wheels, bars, curves, qualifiers
- Primaries: Lift (shadows) / Gamma (midtones) / Gain (highlights) /
  Offset (whole image) wheels, each with a master luminance ring/slider
  beneath; numeric YRGB readouts; reset per wheel (double-click).
  Alternative views of same data: Bars (vertical faders per channel),
  Log wheels, HDR wheels — same parameters, different ergonomics.
- Primaries sliders alongside: contrast + pivot, saturation, hue,
  temperature/tint, midtone detail, colour boost, shadows/highlights.
- Curves: Custom YRGB spline curves (drag points, right-click add,
  per-channel toggles, gang), plus Hue-vs-Hue/Sat/Lum, Sat-vs-Sat/Lum
  secondary curves with eyedropper sampling.
- Qualifier (HSL key + matte preview + denoise/blur of key) and Power
  Windows (spatial shapes + tracking) are the secondary-correction pair.
- Gallery stills: grab still+grade together, wipe/compare against live
  viewer, apply grade to another clip, organise in albums. AMVFX
  equivalent: snapshot/compare slots + look library.

### 2.4 Scopes
- Waveform (luma/exposure/clipping), RGB Parade (channel balance/cast),
  Vectorscope (hue/saturation, skin-tone line), Histogram (distribution).
  1/2/4-up layouts, per-scope options, colour/mono, brightness/graticule,
  floating/resizable window, reference levels.
- Rule taught by every source: correct to scopes, confirm on viewer.

**References — Resolve**
- Blackmagic colour-correction guide PDF: https://documents.blackmagicdesign.com/UserManuals/DaVinci-Resolve-15-Color-Correction.pdf
- Blackmagic Colorist Guide PDF: https://documents.blackmagicdesign.com/UserManuals/DaVinci-Resolve-17-Colorist-Guide.pdf?_v=1623808247000
- Hollyland step-by-step (zones): https://store.hollyland.com/blogs/creator-hub/color-correction-in-davinci-resolve
- Ruah Creative tutorial: https://www.ruahcreativehouse.org/blog/davinci-resolve-color-grading/
- Woodsee training transcript: https://library.woodsee.com/videos/davinci-resolve-tutorials/davinci-resolve-17-color-training-introduction-to-color/
- Blackmagic Photo/Colour page: https://www.blackmagicdesign.com/se/products/davinciresolve/photo
- Manual excerpt (7 areas): https://www.manualsdir.com/manuals/862889/blackmagic-design-davinci-resolve-studio-dongle.html?page=324
- Legacy reference manual PDF: https://ltbits.github.io/davinci-resolve-manuals/DR11/DR11-RM-11.pdf
- Scopes compared: https://hardeststories.com/davinci-resolve-waveform-parade-vectorscope-histogram/
- Implementation reference (ranges/UX hints): https://github.com/aofsnorth/artidor/blob/HEAD/docs/davinci-resolve-color-reference.md
- Open colour-grading UI/shader resource: https://github.com/trevorvanhoof/ColorGrading
- Nuke colour panel modelled on Resolve: https://ngt.nelsig.ch/color-panel.html

---

## 3. After Effects — Effect Controls + Timeline

- **Effect Controls** is a viewer panel for the selected layer: effects
  stacked top→bottom in render order, each with enable switch, reset,
  preset menu, and its controls (sliders, point controls with viewer
  crosshair, colour pickers, histograms). Drag effect header to reorder;
  duplicate/delete via keyboard; F3 summons panel.
- **Timeline** shows layers top→bottom in draw order with switches
  (visibility/solo/lock/shy/quality/motion blur/3D), blend mode, track
  matte, parent, in/out/duration; twirl-down property groups
  (Transform, Masks, Effects…) each with stopwatch for keyframes;
  reveal shortcuts (U = animated, UU = modified, SS = selected) and
  property search filter. Graph Editor swaps right side to curves.
- **Effects & Presets**: searchable, categorised browser; drag onto
  layer/viewer; icons encode bit depth/type. Search-first, category
  second — the model for AMVFX's 150-effect library.
- **Workspaces/panels**: dock/group/tab/float with highlighted drop
  zones (edge = dock, centre/tab = group), panels resize neighbours,
  predefined + saved workspaces, workspace bar, reset workspace.
  Solo mode (Alt-click panel) and stacked vs tabbed groups.
- Lessons: (a) modified-properties reveal (UU) is gold — AMVFX needs
  "show only changed controls" filter; (b) render order must be visible
  and draggable in the inspector itself, not hidden in a timeline;
  (c) point/spatial controls need viewer handles; (d) panel focus must
  be obvious (which panel keyboard shortcuts act on).

**References — AE**
- Adobe, layer properties: https://helpx.adobe.com/after-effects/desktop/work-with-layers/layer-properties/layer-properties.html
- Adobe, workspaces/panels/viewers: https://helpx.adobe.com/no/after-effects/using/workspaces-panels-viewers.html
- Adobe Learn, customise workspaces: https://www.adobe.com/learn/after-effects/web/customize-workspaces
- School of Motion, Effect menu/controls: https://schoolofmotion.com/blog/guide-to-after-effects-menus-effect
- Methodox panel catalogue: https://wiki.methodox.io/Editors/DivookaMotionEditor/Panels/index.html
- Adobe Community, panel docking: https://community.adobe.com/questions-529/open-timeline-in-the-effect-control-panel-58972
- James Bushman, workspaces: https://www.jamesbushman.com/intro-to-motion-graphics/customizing-workspaces-in-after-effects/

---

## 4. Adjacent pro tools (pattern mining)

### 4.1 Premiere Lumetri + CapCut Adjust
- Lumetri: stacked collapsible sections in workflow order — Basic
  Correction → Creative (looks/LUT, faded film, vibrance) → Curves
  (RGB + Hue-vs-Sat) → Colour Wheels & Match → HSL Secondary
  (eyedropper + H/S/L ranges + matte preview) → Vignette. Scopes are a
  separate dockable panel. Export grade as .cube LUT.
- CapCut: simplified Adjust panel (basic sliders, HSL per colour range,
  curves, LUT filters, skin-tone protection) proves a *beginner lane*
  can coexist: few big sliders first, pro sections collapsed below.
- AMVFX: ship both lanes in one tab — "Quick" section always open,
  pro sections below, never a separate dumbed-down mode that loses data.

### 4.2 Lightroom Develop
- Left rail: Navigator, Presets, Snapshots, History, Collections.
  Right rail in pipeline order: Histogram (interactive, clipping
  warnings) → Basic → Tone Curve → Colour Mixer (HSL) → Colour Grading
  (shadow/midtone/highlight/global wheels) → Detail → Lens → Transform
  → Effects (vignette/grain) → Calibration. Panels reorderable/hideable;
  solo mode; Tab hides rails; Before/After + Reference 2-up views;
  History panel = clickable undo timeline; targeted adjustment tool
  (drag on image to move the relevant sliders).
- Lessons: history/snapshots rail, histogram-as-control, drag-on-image
  targeted edits (huge for anime flats: drag sky to shift its hue/sat).

### 4.3 Nuke / Fusion-style compositing
- Three panes by default: Viewer top-left, Node Graph bottom-left,
  Properties right; tabbed panels per pane; linked panels come forward
  together; click-focus vs mouse-over focus with coloured panel titles;
  properties bin can hold multiple nodes, lockable, floatable; standard
  node header (name, colour, presets, help, close/float).
- Lesson: inspector follows selection automatically; panel focus
  indicator; limit/lock inspector behaviour for power users.

### 4.4 Blender
- Non-overlapping tiled editors, each with header, resizable/mergeable;
  Properties editor with icon-tab categories + collapsible panels/
  subpanels; dense flat charcoal UI, muted-blue active, orange selection,
  strict semantic colours; Inter typeface; one UI scale factor drives
  all widget sizes; search in menus/preferences.
- Lesson: semantic colour discipline (selection ≠ accent ≠ axis/channel
  colours), single density/scale token, collapsible subpanels inside
  inspector instead of modal dialogs.

### 4.5 Figma UI3
- Resizable floating panels, slim bottom toolbar, properties panel
  reordered by importance (component controls first), merged related
  controls (layout+size in one section), optional property labels
  (icon-forward for experts, labelled for learners), Minimize UI
  (panels hide, inspector reappears on selection), Actions/command
  search (type to find any feature).
- Lessons: don't move controls between versions (muscle memory);
  labels toggle; minimise-UI for preview; command search over menus.

### 4.6 VS Code workbench
- Activity Bar (icon rail) → Primary Side Bar → Editor groups (tabs,
  splits) → Panel (bottom) → Secondary Side Bar → Status Bar. Views
  drag between side bars/panel; layout density (default/compact);
  Zen mode; command palette; layout persists; customise-layout menu.
- Lesson: the exact shell AMVFX should adopt (§7.1) — icon rail +
  left browser + centre stage + right inspector + bottom chain/timeline
  + status bar — with every region collapsible and persisted.

**References — adjacent tools**
- CapCut/Premiere grading guide: https://www.capcut.com/resource/color-grading-in-premiere-pro
- Premiere Lumetri scopes/wheels: https://learnmasterypath.com/adobe-mastery-path/level-4/07-premiere-advanced-color-grading/
- NLE translation guide (where colour lives): https://datafield.dev/video-production/appendices/appendix-e-nle-translation-guide.html
- Adobe Lightroom Develop module: https://helpx.adobe.com/il_he/lightroom/help/develop-module-tools.html
- Phlearn Lightroom walkthrough: https://phlearn.com/tutorial/lightroom-classic-edit-photos/
- Frame & Focal Develop guide: https://frameandfocal.com/post-processing/how-to-use-lightroom-classic-learn-basic-adjustments-and-use-the-develop-module
- Foundry Nuke Studio environments: https://learn.foundry.com/hiero/11.3/content/getting_started/using_interface/nuke_studio_environments.html
- Foundry panes & panels: https://learn.foundry.com/nuke/8.0/content/getting_started/using_interface/panes_panels.html
- Foundry properties panels: https://learn.foundry.com/nuke/content/getting_started/using_interface/properties_panels.html
- Foundry Viewer reference: https://learn.foundry.com/nuke/13.0/content/reference_guide/image_nodes/viewer.html
- Blender Dark Pro theme: https://extensions.Blender.org/themes/dark-pro/
- Blender design analysis: https://designbycurio.com/learn/blender-foundation-2002
- Blender theming/widget system: https://bui.preetham.top/docs/concepts/theming/
- Figma UI3 redesign post: https://www.figma.com/blog/behind-our-redesign-ui3
- Figma UI3 migration guide: https://www.figma.com/blog/making-the-move-to-ui3-a-guide-to-figmas-next-chapter/
- VS Code user interface: https://code.visualstudio.com/docs/editing/getting-started/userinterface
- VS Code custom layout: https://code.visualstudio.com/docs/configure/custom-layout

---

## 5. Modern HTML/CSS/JS + Electron pro-tool patterns

### 5.1 Panel systems: choose the lightest tier that fits
- **Tier 1 — resizable splitters** (fixed regions, draggable dividers,
  persisted sizes, collapsible): react-resizable-panels / Allotment
  class. Right default for AMVFX; predictable, testable, no lost panels.
- **Tier 2 — full docking** (drag tabs to dock zones, tab-stack, float,
  pop-out, serialise layout): Dockview (framework-agnostic, MIT core),
  FlexLayout (JSON model, popouts), rc-dock. Golden Layout is legacy.
  Adopt only behind a workspace feature flag; hidden panels must not
  unmount and lose state (renderer/always-mount caveat).
- Either tier: drop-zone highlighting, min/max sizes, double-click
  divider to reset, keyboard resize, layout reset command, per-tab
  layout memory.

### 5.2 Drag-and-drop grammar
- Drag sources: preset thumbnail → chain/viewer; tool row → chain slot;
  chain card → reorder; effect row → inspector stack; panel tab → dock
  zone; file → viewer. Each needs: drag ghost (thumbnail+name), legal/
  illegal drop highlighting (stage rules), insertion line, Esc cancel,
  keyboard alternative (select + Enter / arrow-move), and undo.
- HTML5 drag events are enough for in-app; pointer-events custom drag
  gives better ghosts/throttling for sliders, wheels, curves, chain.
  Never rely on drag alone — click-to-add and `+` menus everywhere.

### 5.3 Collapsible inspectors & sections
- Section header = chevron + title + modified dot + bypass eye + reset
  + overflow menu; click toggles, Alt-click solos (close others);
  state persisted per section; search filters sections/controls and
  auto-expands matches; "modified only" toggle (AE UU equivalent).
- Inspector edits selection only; empty state teaches ("Select a tool
  in the chain, or add one +") with quick-add buttons, never blank.

### 5.4 Density, typography, dark UI
- Base font 12–13px UI, 11px labels/metadata, 14–15px panel titles;
  Inter or system sans; tabular numbers (`font-variant-numeric:
  tabular-nums`) for every value/timecode; mono only for paths/code.
- Row height 24–28px (compact) / 32px (comfortable) as a user density
  setting; control height 24–26px in inspectors; 4px spacing base,
  8px section padding, 12–16px panel padding; radius 4–6px controls,
  8px cards; 1px hairline borders, no heavy shadows inside shell.
- Dark palette: near-black neutral greys, not pure black/white
  (e.g. bg #16181c, panel #1e2126, raised #262a31, hover #2e333b,
  text #e6e9ee, muted #9aa3af, faint #6b7480); one accent (AMVFX brand)
  reserved for selection/focus/primary action; semantic colours fixed
  (R/G/B channels, success/warn/error, bypass amber/grey).
- Contrast: ≥4.5:1 body text, ≥3:1 large text/icons/focus; visible
  focus ring (2px accent offset) on every interactive element;
  `prefers-reduced-motion` and forced-colors support; never encode
  state by colour alone (icons/labels too).
- Viewer surround must be neutral mid-dark grey and optionally
  switchable (black/grey/white/checker for alpha) — surround biases
  colour judgement.

### 5.5 Electron/desktop chrome
- Prefer `titleBarStyle:'hidden'` + `titleBarOverlay` (native window
  controls, snap layouts, traffic lights) over fully frameless;
  `-webkit-app-region: drag` on titlebar only, `no-drag` on every
  interactive child; reserve insets via Window Controls Overlay API;
  `user-select:none` on chrome, selectable text in fields/logs.
- Native menus + in-app command palette (Ctrl/Cmd+K) indexing every
  action, tool, preset, and setting, showing shortcuts; every palette
  action also visible in UI. Status bar: project, clip/frame, zoom,
  preview quality, GPU/render state, save state, errors.
- Performance: preview renders off main thread where possible,
  slider drag throttled to animation frame with lower-res proxy,
  final-quality render on release; scopes computed from downscaled
  frame; virtualise long preset/effect lists; lazy-load thumbnails.

### 5.6 DCC-specific component vocabulary
- Combo slider+number field (drag label to scrub, click to type,
  arrows nudge, Shift = fine, Alt = coarse, double-click reset),
  bipolar sliders with centre detent, knobs only where space demands,
  colour wheels with master ring, curve editor (canvas/SVG, draggable
  points, histogram backdrop), HSL range sliders with rainbow track,
  segmented controls for mode switches, toggle switches for bypass,
  checkboxes for additive options, radios for exclusive choices —
  three picker types, never interchangeably.

**References — web/Electron/dark UI**
- decius.css DCC framework: https://decius.dev/
- DeskMVC design tokens/density: https://deskmvc.com/docs/themes-and-design-tokens
- LeanUI docking/themes/density: https://wieslawsoltes.github.io/LeanUI/docs/06-docking-ide-and-themes.html
- Dockview: https://github.com/dockview/dockview
- Docking libraries compared: https://laoujin.github.io/Atlas/research/2026-07-16-which-react-resizable-splitter-and-dockable-pane-libraries-to-adopt-in-2026/dockable-layout-managers-dockview-vs-rc-dock-vs-flexlayout-vs-react-mosaic/
- Dockview alternatives: https://hypr-tiling.n-uf.com/blog/dockview-react-alternatives
- Electron desktop UI patterns: https://skillmd.com/skills/agents-inc/desktop-ui-electron
- Electron frameless titlebars: https://www.deskifier.com/blog/electron-frameless-window-custom-titlebar
- Dark UI design guide: https://github.com/jony100200/-kalponic-studio-toolbox-/blob/HEAD/Docs/Dark%20Ui%20Design.md
- Dark mode beyond inversion: https://www.layoutscene.com/dark-mode-beyond-color-inversion/
- Dark mode best practices: https://inkbotdesign.com/dark-mode/
- Typography/contrast in UI: https://courses.interlab.app/en/lessons/tipografika-i-cvet
- Inter typography system: https://lopifi.com/docs/foundations/typography
- Command palette pattern: https://statecraftux.com/patterns/command-palette
- Command palette for keyboard-first apps: https://sigmastudioo.com/blog/command-palettes-keyboard-first-saas
- Command palette UX atlas: https://www.uxatlas.in/patterns/command-palette
- Electron design-system example: https://cdn.jsdelivr.net/npm/@hybridlabor-api/bdb-os-agent-workspace@1.0.2/DESIGN.md

---

## 6. Synthesis — principles for AMVFX

1. **Organise by workflow, not alphabet.** Effects & Colour grouped:
   Correct → Grade → Lens/Matte → Film/Texture → Finish. Search +
   favourites + recent on top; categories below; no random settings.
2. **Chain is the document.** What renders is exactly what the chain
   shows, left→right, bypassable, reorderable, labelled by stage.
   Presets, snapshots, history, and export (.cube/JSON) all derive
   from the chain.
3. **Anime-first safeguards:** alpha-aware preview (checker, alpha
   channel view), line/flat protection toggles, before/after wipe,
   clipping/crush warnings, skin/flat range indicator on vectorscope,
   strength/mix on every look and tool.
4. **No-scroll default.** At 1440×900 the Color tab's primary controls
   (quick correct, wheels, chain, scopes toggle) fit without scrolling;
   scrolling is confined to browser/inspector columns, each with
   sticky headers. This directly addresses endless-scroll complaints.
5. **State truthfulness:** every toggle/slider visibly changes preview
   or is disabled with a reason; modified dots; undo/redo with labels;
   autosave + explicit save; render/export shows exactly chain state.
6. **Keyboard-first, mouse-friendly:** shortcuts for bypass, before/
   after, scopes, add tool, next/prev tool, reset, compare; palette
   for everything else; focus visible; shortcuts shown in tooltips.

---

## 7. Concrete layout spec — “Color Correction” tab

### 7.1 Shell (whole app, all tabs)
```
┌ Titlebar (40px, drag region): logo · project name · undo/redo ·
│   command search (Ctrl+K) · preview quality · Export · window controls
├────┬──────────────┬──────────────────────────────┬──────────────┐
│Rail│ Left browser │ Centre stage (viewer)        │ Inspector    │
│48px│ 260–320px    │ flex, min 480px              │ 300–360px    │
│    │ collapsible  │                              │ collapsible  │
├────┴──────────────┴──────────────────────────────┴──────────────┤
│ Bottom strip: tool chain (Color) / timeline (other tabs) 96–140px│
├─────────────────────────────────────────────────────────────────┤
│ Status bar (24px): clip · frame/timecode · zoom · render state │
│   · modified/save state · warnings                              │
└─────────────────────────────────────────────────────────────────┘
```
- Icon rail = app sections (Passes, Relight, Effects & Colour,
  Color Correction, Export, Library, Settings) with labels on hover/
  expanded mode; active = accent bar + filled icon.
- Left/right/bottom regions: drag-resize (4px hit area, hover accent),
  double-click reset, collapse buttons + shortcuts (Ctrl+B / Ctrl+Alt+B
  / Ctrl+J equivalents), sizes+collapsed state persisted per tab.
- Breakpoints: ≥1600px all regions; 1200–1599 left browser overlays or
  narrows to 220px; <1200 inspector becomes bottom sheet over chain,
  scopes 1-up; never horizontal page scroll.

### 7.2 Color tab regions
**Left browser — tabs: Looks | Tools | Snapshots**
- Search field (sticky) + category chips + favourites/recent filters.
- Looks: 2-column thumbnail grid rendered on current frame (lazy,
  cached), name + strength-on-hover slider, click = preview-apply,
  double-click/Enter = apply, heart = favourite, context menu =
  apply/replace/append/save-as. Categories: Clean, Anime, Cinematic,
  Vintage/Film, Mono/Duotone, Stylised, User.
- Tools: grouped list by stage (§7.3), each row icon+name+`+`, drag to
  chain, click `+` appends at legal stage position; search filters.
- Snapshots: still+chain thumbnails, wipe-compare, apply, rename,
  delete; History list below (clickable undo steps) — Lightroom model.

**Centre stage — viewer**
- Toolbar (32px): Before/After (hold `\` or toggle, wipe slider),
  compare snapshot, zoom fit/50/100/200 + pan, channel view
  (RGB/R/G/B/Alpha/Luma), surround (grey/black/white/checker),
  clipping warnings, safe margins/grid, fullscreen/minimise-UI.
- Canvas: letterboxed on neutral surround; spatial handles for
  selected tool (vignette centre, gradient line, spot ellipse,
  qualifier eyedropper); drag-on-image targeted adjustment when HSL/
  curves targeted tool active; pixel readout (RGB/HSV + scope marker)
  on hover in status bar.
- Under viewer, compact transport if clip: play/pause, frame step,
  scrub bar with in/out, frame number — colour work needs motion check
  (flicker/grain), not stills only.

**Right inspector — selected tool (or Quick Correct if none)**
- Header: tool name (rename), stage chip, bypass switch, reset,
  duplicate, delete, save-as-custom, overflow (copy/paste settings).
- Strength/mix slider pinned at top of every tool.
- Grouped collapsible sections per tool (see §7.4); combo
  slider+number rows; wheels/curves/HSL editors inline at full
  inspector width; modified dots; “Modified only” + section search.
- Footer: chain position (“3 of 7 · Lens”), prev/next tool buttons.

**Bottom strip — tool chain**
- Horizontal cards 112×76px: thumbnail (live mini-preview), name,
  stage colour stripe, bypass power, modified dot; connector arrows;
  input card (source/colour-space) pinned left, output card pinned
  right; `+` between cards opens tool picker at that position;
  drag to reorder with legal-stage highlighting + insertion line;
  whole-look Strength slider + bypass-all at left; overflow scroll
  with fade edges, never wraps to second row.
- Empty chain state: starter-chain button (“Primary → Curves →
  Look → Vignette → Grain”), “Browse Looks”, “Add tool”.

**Scopes — dockable panel** (toggle `S`, default right-bottom or
overlay bottom-right of viewer; resizable, 1/2/4-up)
- Waveform, Parade, Vectorscope (+skin/flat indicator), Histogram;
  per-scope menu; live during slider drag (downscaled source);
  click scope to enlarge; persist layout.

### 7.3 AMVFX stage vocabulary (clean-room, order-teaching)
1. **Correct** — input transform, white balance, exposure, contrast,
   lift/gamma/gain, curves, saturation (fix first).
2. **Grade** — 3-/4-way, HSL ranges, colour remap/duotone, LUT,
   channel mixer (the look's colour).
3. **Lens & Light** — diffusion/glow, vignette, gradient, flare,
   chromatic aberration, edge softness, relight tint (optics).
4. **Film & Texture** — grain, halation, bleach/fade, print curve,
   sharpen/soften, denoise (medium).
5. **Finish** — final trim (exposure/sat), limiter/clip guard,
   output transform, dither (deliver).
Stage stripe colours fixed app-wide; tool picker and chain both use
them; illegal reorder shows why (“Grain belongs in Film & Texture”)
with “move anyway” only for Correct/Grade/Finish trims.

### 7.4 Inspector content per tool family
- **Quick Correct** (default/no selection): temperature, tint,
  exposure (stops), contrast+pivot, highlights/shadows/whites/blacks,
  saturation/vibrance, lift/gamma/gain mini-wheels, auto-balance +
  eyedropper white-balance, reset-all.
- **3-/4-Way:** shadow/midtone/highlight(+master) wheels with master
  rings + YRGB numbers, range graph, temperature/tint/exposure/
  contrast, matte preview.
- **Curves:** Y/R/G/B channel toggles, spline editor with histogram
  backdrop, point numeric readout, preset curve shapes, reset;
  Hue-vs-Sat / Hue-vs-Hue / Sat-vs-Lum as sub-tabs with eyedropper.
- **HSL Ranges:** 8 colour ranges × hue/sat/lum sliders with rainbow
  tracks, targeted drag-on-image, range falloff, matte preview.
- **LUT / Look:** file picker, intensity, interpolation, input/output
  space labels, export current chain as .cube.
- **Lens tools:** amount, size/radius, centre (viewer handle),
  colour, threshold/softness, quality note if preview is proxied.
- **Film tools:** stock/preset dropdown, temperature/tint, exposure,
  contrast, saturation, grain amount/size, halation amount/size/colour,
  strength.
- **Vignette/Gradient/Spot:** amount, midpoint/size, feather/roundness,
  centre/angle handles on viewer, colour.
- Every numeric: range, step, unit, default in tooltip; Shift=fine,
  Alt=coarse; typing accepts expressions (`+0.2`, `50%`) where sane.

### 7.5 Interactions & shortcuts (minimum)
- `Ctrl/Cmd+K` palette · `Ctrl/Cmd+Z/Shift+Z` undo/redo (labelled) ·
  `\` hold before/after · `S` scopes · `B` bypass selected tool ·
  `Shift+B` bypass chain · `[`/`]` prev/next tool · `Delete` remove
  tool · `Ctrl/Cmd+D` duplicate · `R` reset selected control/tool
  (confirm if tool) · `F` fit viewer · `1/2/3` zoom · `Tab` minimise
  UI · `?` shortcut sheet. All shown in tooltips/palette.
- Drag preview target: immediate (<16ms UI response, proxy render),
  full quality on release; stale-preset bug class prevented by single
  source of truth — chain state drives thumbnails, inspector, viewer,
  export; no cached preview without invalidation on any param change.

### 7.6 Visual tokens (starting point, tune on real screens)
- Colours: `--bg:#14161a; --panel:#1c1f24; --raised:#24282f;
  --hover:#2c313a; --border:#333842; --text:#e7eaef; --muted:#9aa3af;
  --faint:#6d7582; --accent:` AMVFX brand (one hue only);
  stage stripes muted/desaturated so viewer colour dominates.
- Type: Inter/system, 12px base, 11px labels, 13px panel titles
  semibold, tabular numbers; line-height 1.35 UI / 1.5 prose.
- Spacing 4/8/12/16; radius 6 controls / 8 cards; row 26px compact,
  32px comfortable (user setting); focus ring 2px accent + offset;
  scrollbars thin, overlay-style, visible on hover/focus.

---

## 8. Whole-app polish checklist

**Shell & navigation**
- [ ] One shell (rail+browser+stage+inspector+bottom+status) for all
      tabs; tab switch preserves per-tab layout/selection/scroll.
- [ ] Resizable/collapsible regions, persisted; layout reset command;
      minimise-UI; no endless page scroll anywhere (scroll only inside
      browser/inspector/list regions with sticky headers).
- [ ] Command palette + visible search; every action reachable by
      menu, palette, and (where sensible) shortcut; shortcut sheet.
- [ ] Titlebar drag/no-drag correct; native window controls; status
      bar always truthful (save/render/error/quality).

**Controls (apply everywhere, not just Colour)**
- [ ] Single combo-slider component: label, slider, numeric field,
      unit, reset, modified dot, tooltip (range/default/shortcut),
      fine/coarse modifiers, keyboard operable, ARIA labelled.
- [ ] Segmented/switch/checkbox/radio used by the §5.6 rules; disabled
      controls explain why; destructive actions confirm/undo.
- [ ] Search + “modified only” + favourites/recent in every large
      library (effects, presets, passes); virtualised lists; lazy
      thumbnails rendered on user's own frame where applicable.
- [ ] Collapsible sections with solo (Alt-click), persisted state,
      auto-expand on search match; inspector empty states teach.

**Preview & feedback**
- [ ] Before/after, wipe, channel/alpha views, zoom/pan, surround
      options, clipping warnings in every visual tab.
- [ ] Drag = instant proxy, release = full quality; progress for long
      renders with cancel; errors inline with recovery, never silent
      stale preview; settings truthfully govern what runs (quality/
      resolution labels match actual render).
- [ ] Undo/redo labelled + history panel; autosave; snapshot/compare.

**Visual system**
- [ ] Tokens for colour/type/spacing/radius/density; one accent;
      semantic colours fixed (channels, stages, states); dark palette
      §7.6; contrast ≥4.5:1 text / ≥3:1 icons+focus; forced-colors and
      reduced-motion support; labels toggle for icon-forward mode.
- [ ] Consistent icon set (one stroke weight, 16/20px grid), no emoji
      as UI icons; tooltips on every icon-only button.
- [ ] Empty/loading/error states designed per panel; skeleton or
      progress, never layout jump; thumbnails keep aspect, no stretch.

**Host integration (AE/Blender/Resolve)**
- [ ] Export/transfer panels show exactly what will be sent (chain,
      passes, settings), version/coherence check, one-click transfer
      with success/failure proof; host-side panels reuse same section
      names/order as desktop inspector.
- [ ] Presets/looks portable (JSON + .cube), import/export, user
      library folder; no paid/marketplace assets in public repo.

**QA gates before calling UI done**
- [ ] Test at 1280×720, 1440×900, 1920×1080, 2560×1440 + 125%/150%
      scaling; keyboard-only pass; screen-reader labels pass.
- [ ] Verify on John's machine/GPU/host apps: preset click changes
      preview, drag preview immediate, no scroll trap, scopes live,
      chain reorder/bypass truthful, export matches preview.
- [ ] Screenshot-diff key states (empty, starter chain, full chain,
      scopes 4-up, collapsed rails) in CI to catch layout regressions.

---

## 9. Recommended build order

1. Shell + tokens + combo-slider/section/inspector components.
2. Color tab: viewer + chain + Quick Correct + 3-way + curves + scopes.
3. Looks/Tools browser with own-frame thumbnails + starter presets.
4. HSL, LUT, lens/film tools; snapshots/history; .cube/JSON export.
5. Palette, shortcuts, density/labels settings, layout persistence.
6. Roll shell/components to Relight/Effects & Colour/Passes tabs;
   host-panel parity; polish checklist pass (§8) with on-machine QA.
