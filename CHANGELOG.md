# AMVFX Changelog

## v0.321.0 — onnxruntime-directml install failure / "Lost track"

- **Root causes**: (1) the engine process had onnxruntime DLLs
  loaded while pip tried to replace the CPU `onnxruntime` package
  with `onnxruntime-directml` — Windows locks loaded DLLs
  (WinError 5/32, pip exit 1); the three ONNX variants install the
  same module and must never co-exist, yet the old sequence
  `--force-reinstall`ed DirectML over CPU ORT without uninstalling
  first, unpinned. (2) UI bug: `api()` threw on a failed job
  record's own `error` field, so a known install failure rendered
  as "Lost track of Install CUDA runtime".
- **Isolated install**: Electron main stops the engine, runs
  `amvfx.cuda_install_helper` (never imports torch/ORT itself;
  JSON-line progress forwarded to the renderer, Cancel kills the
  tree), then restarts the engine whatever happened. The install
  path no longer imports torch/ORT in-process before pip, and
  refuses with a plain named fix if asked to run inside a loaded
  Windows engine.
- **Variant swap**: uninstall all three variants first, then one
  pinned variant — Windows DirectML `==1.24.4`, falling back to
  CUDA ORT pinned to the torch CUDA major (`[cuda,cudnn]==1.26.0`
  for CUDA 12; unpinned onnxruntime-gpu is CUDA 13 since 1.27),
  and vice versa off-Windows. Each attempt verifies the provider
  runs a tiny model in a fresh interpreter (DirectML sequential /
  no-mem-pattern options; `preload_dlls()` for CUDA DLLs).
- **Partial truth**: if every GPU variant fails, CPU
  `onnxruntime==<previous>` is restored so alpha/depth keep
  working, and the error names the partial state ("Torch CUDA
  verified and kept; ONNX still on CPU"). Headline says CUDA
  ready only when torch + ONNX GPU both verify. Retry skips
  verified torch and reuses the pip cache.
- **Errors**: pip tail captured raw (not filtered to progress
  lines) and classified locked/conflict/incompatible/network
  with plain cause + fix + tail; known job failures render as
  failures with Retry/log, transient poll failures reconnect
  (8 tries) before "lost track".
- **Requirements**: Windows GPU profile now installs pinned
  DirectML instead of CPU ORT, so a requirements reinstall can no
  longer flip alpha/depth back to CPU.

## v0.320.0 — CUDA install log garbage + stuck-at-9/10 blindness

- **Root cause**: pip's rich install bar redraws
  `------ --- 9/10 [torch]` many times a second while unpacking
  the last (biggest) wheel; v0.319.0 only filtered byte bars, so
  the log tail became 40 copies of the redraw and the percent
  froze at 58% with no phase/elapsed context.
- **Clean log**: progress redraws (byte bars, package-count bars,
  bare bar glyphs) are parsed into the stage label, never logged;
  log tail shows meaningful events only (Collecting / Downloading
  / Installing collected packages / Successfully installed /
  errors), deduped.
- **Phase truth**: stage label names downloading bytes vs
  installing/unpacking (disk activity, no download), package
  count `9/10 [torch]` (last package), bytes downloaded; percent
  paced by bytes, then package count for the unpack slice.
- **Elapsed + shimmer**: UI shows phase, elapsed, last-output age;
  bar shimmers indeterminate during unpack instead of freezing.
- **Stall guidance**: progress frozen >90s (even while redraws
  stream) shows wait-vs-cancel guidance — unpacking/antivirus can
  legitimately take minutes; Cancel then Retry resumes from pip
  cache, finished pieces stay installed (torch and ONNX are
  separate pip runs, partial success persists; cache never
  disabled).

## v0.319.0 — CUDA install live progress + already-installed check

- **Root cause (stuck at 10%)**: `_pip_install` looped on
  `communicate(timeout=0.5)`, reporting a fixed 10% while pip's
  stdout/stderr pipes went unread until exit (buffered output,
  possible pipe-fill deadlock) — a 2–3 GB torch wheel sat at 10%
  for the whole download with no MB/speed/ETA.
- **Streaming pip**: `python -u -m pip install --progress-bar on`,
  `PYTHONUNBUFFERED=1`, stderr merged into stdout, read chunk-wise
  in a reader thread. pip's rich bar only live-renders to a
  terminal, so `FORCE_COLOR=1` makes it stream `\r` updates
  (ANSI stripped) that are parsed: Collecting / Downloading
  (size) / `612 MB/2.50 GB · 45.2 MB/s · ETA 0:00:42` / Installing
  / Successfully installed. Overall % is monotonic and truthful
  (torch 5–65%, ONNX 65–85%, verify 90–100%; unknown sizes use a
  stage floor + elapsed, never fake-complete).
- **Heartbeat + stall truth**: progress at least every second
  with elapsed and last-output age; >90 s with no output and no
  byte movement flags "no output for Ns — network/antivirus/lock
  may be stalling; Cancel then Retry resumes from pip cache"
  (warns, never auto-kills before the named 45 min hard cap).
  System Check (and Generate) show the job area: bar, stage,
  Cancel + Retry during/after a stall or failure, and the last
  ~40 pip log lines. Cancel kills the process tree
  (Windows `taskkill /T` fallback); Retry reuses the pip cache.
- **Already installed? Checked first** (John 2026-12-25): a
  fresh-interpreter probe verifies torch CUDA build + a tiny
  device op and that the ONNX GPU provider actually runs, plus
  driver/arch match. Already installed + verified reports
  "Already installed — CUDA ready" with versions and downloads
  nothing (engine restart/refresh only). Only missing/broken
  pieces install (torch ok + ONNX missing = ONNX only, and vice
  versa). Force reinstall is a separate explicit button, never
  the default. Tests: test_v0319_cuda_install_progress 9 (fake
  pip slow/stall/fail/cancel, already-installed skip, partials).

## v0.318.0 — CUDA runtime install persistence + Torch switch

- **Root cause**: "Install CUDA torch" only replaced torch (cu128
  hardcoded, `--upgrade` could no-op against a newer CPU wheel,
  `installed: true` even when unverified); ONNX stayed a CPU build so
  the warning correctly remained, and the running engine kept the old
  torch imported after install.
- **Install CUDA runtime**: driver-matched wheel family for any
  NVIDIA card (cu118–cu128 by driver), `--force-reinstall` into the
  exact engine interpreter, also installs GPU ONNX
  (DirectML on Windows / onnxruntime-gpu elsewhere), verifies in a
  fresh interpreter with a tiny CUDA tensor op, fails loudly if
  unverified, then auto-restarts the engine so the new torch is used.
- **Torch switch** (Generate + System > Settings): Auto/CUDA/CPU,
  persisted, applies next Generate, selected-vs-actual named;
  installed builds list (python/torch/onnxruntime/diffusers…);
  Restart engine button; spawn env strips PYTHONPATH/PYTHONHOME.
- Generic GPU: all nvidia-smi cards listed, arch PTX/minor
  compatibility, CUDA_VISIBLE_DEVICES hiding named, CPU pin removes
  the torch blocker. Tests test_v0318_cuda_torch_switch 7.

## v0.317.2 — QoL audit: shortcuts, undo/redo, toasts, recent, drop

- **Shortcuts**: `?` overlay listing all keys; new Ctrl+O open
  clip, Ctrl+Shift+O open job, Ctrl+S save chain to job,
  `,`/`.` frame step, Esc closes menu/list; existing Space,
  arrows, Home/End, L, 1–8, Delete, Alt+arrows, hold-\\ kept.
  Ctrl combos work while typing in a field.
- **Undo/redo**: Color chain redo (Ctrl+Shift+Z / Ctrl+Y) with
  toasts; Timeline undo/redo snapshots on add/split/duplicate/
  delete, Ctrl+Z routes by section.
- **Toasts**: error/warning status also toasts (click dismiss,
  max 4 stacked); undo/redo/LUT-drop confirm by toast.
- **Recent**: newest-first clips/jobs (settings `recent_media`,
  validated, max 12) in Generate with one-click reopen and an
  empty state naming the next action.
- **Drag-drop everywhere**: drop hint names the outcome;
  .cube dropped anywhere imports into the LUT folder and opens
  Color with the LUT tool; media into Timeline bins all files;
  multi-file drop elsewhere names what was ignored.
- **Empty states**: media bin, recent, LUT folder, export
  pieces and looks search all carry the next action button.
  Tests: test_v0317_qol 2 + jsdom human-sim 42/42.

## v0.317.1 — Export piece sections + looks/preset frame previews

- **Export pieces sections**: Composite / Layers / Overlays /
  Passes / Clean plate / Relit / Graded / Stage sections, each
  piece with a preview thumbnail rendered by the exact export
  renderer at the current frame (aspect kept, alpha on checker),
  per-piece toggle plus the group toggles, will-export count,
  skipped reasons named (clean-plate preview never triggers the
  solve; export does). Toggled-off pieces are excluded via
  `exclude_pieces` and named in the manifest skipped list.
  Previews auto-load on entering Export; Refresh re-renders.
- **Looks + starter presets on your frame**: auto-rendered when
  entering Color / the Looks tab (once per frame, cached),
  starter-preset stack thumbnails included; the button forces a
  refresh. New `POST /api/effects/preset-previews` and
  `POST /api/timeline/piece-previews`.
- Fixes: double DOMContentLoaded no longer double-inits
  (duplicate listeners/intervals); Generate banner tolerates a
  clip without warnings. Tests: test_v0317_export 4 + jsdom
  human-sim 30/30.

## v0.317.0 — Color: Levels/Curves/LUT interactive, live preview

- **Levels (AE-style)**: histogram of the ungraded frame with
  draggable black / midpoint(gamma) / white arrows plus output
  black/white arrows and a numeric readout.
- **Curves**: RGB/R/G/B channel tabs, white/red/green/blue lines
  all visible, draggable points, click to add, right-click /
  double-click to remove, per-channel reset. Hue-vs-Sat/Lum uses
  the same editor. Points params no longer render as a text box.
- **LUT folder**: Find LUT… (.cube picker, validated, copied in)
  and Open LUT Folder for `~/.amvfx/luts`; the list auto-syncs
  (3s header poll while the LUT tool is selected), bad .cube
  files are named, and every LUT gets an applied-frame preview
  thumbnail on the current frame (cached). Click applies the
  table to the layer; Clear returns to identity.
- **62-tool control audit**: Lift/Gamma/Gain/Offset colour
  wheels with master sliders, qualifier hue-window bar (drag
  centre/edges), XY pads for vignette centre (with ellipse),
  chromatic-aberration centre, god-ray source, drop-shadow
  offset and temperature/tint, grain swatch; integer params get
  integer slider steps; the rest keep sliders/colour/choice/
  toggle controls matched to their param type.
- **Live preview on drag**: 384px fast preview, 40ms debounce,
  latest-wins coalescing (one in flight + one pending), result
  cache, full 960px on release, latency + mode named in the
  transport. Scopes sampling/bincount fix cut scope cost
  ~95ms→~10ms at 480px. Synthetic (960×540 source, 5-tool
  starter chain, this VM): fast 384px median **74ms** end-to-end
  via /api/effects/apply, full 960px median **335ms** (was
  ~169ms/~376ms before the scopes fix at 384/960).
  Tests: test_v0317_color 5 + jsdom human-sim 23/23.

## v0.316.2 — Stage: richer shadow, rig-driven, colour match

- **Shadow settings**: opacity, softness, **length**,
  **direction offset**, **contact** strength, **floor
  offset**, and **shadow colour** (explicit, or Auto derived
  from the rig key + plate). Same keys in stage_options.
- **Relight rig drives Stage**: the role=key light's
  direction sets shadow geometry, its colour tints rim +
  shadow, its intensity scales shadow opacity (toggleable;
  off keeps direction-only). Preview and save share one
  stageBody() so they cannot drift.
- **Character/bg colour match**: colour/temperature/
  brightness/saturation match sliders plus screen/multiply/
  overlay character blend; match stats are now alpha-masked
  (transparent matte surround no longer skews the mean), and
  `match_character_to_plate` reports measured means/gain.
  Tests: test_v0316_stage 4.

## v0.316.1 — Relight: light types/roles, per-light gobos, fast drag

- **Blender-style light types**: point, spot (cone angle/
  softness), **sun** (directional, no distance falloff, sun
  angle softens the terminator), **area** (softbox size widens
  falloff + wrap), plus legacy rim. **Roles** key/fill/rim/
  back/custom per light — the key role drives gobos, god rays
  and the Stage shadow. Add-light buttons (sun/area/spot/
  point), delete for added lights, type/role/gobo in the
  inspector. AE parallel lights read as sun; kind round-trips
  in the AE layer comment.
- **Per-light gobos**: blinds / **window** / foliage /
  caustics / **grid** / custom on any light, each with
  strength/angle/scale/softness; the settings-level gobo
  remains the legacy key-light gobo for old presets.
- **Taller Input–Output chain** (110→152px, cards 84→118px,
  wrapping card text) in Relight and Color (height only).
- **Fast drag preview**: handle/slider drags render a
  downscaled (384px) diffuse-only preview — measured
  **58.7ms median** synthetic at 384×216 with sun+blinds gobo
  + area + rim (full frame ~730ms at 640px) — and the full
  render replaces it on release; mode + ms named in the
  Lights tab. Tests: test_v0316_relight 6.

## v0.316.0 — Timeline: media bin, blend/unmult/key, transform

- **Media bin (CapCut/AE-style)**: Import media… (multi-pick,
  audio included) or drag video/image/audio files onto the
  Timeline — files probe into bin entries (kind, size, frames,
  waveform peaks, filmstrip thumb) and Add / drag onto the
  lanes at a chosen frame. Video/image become media layers,
  audio becomes a waveform lane layer (renders silent, named).
  Fixes From-clip layers failing validation (absolute path in
  an overlay payload escaping the job folder).
- **Per-layer tools**: all 15 blend modes in the inspector,
  opacity, transform (position/scale/rotation, contain-fit,
  never squeezed), **Unmult** (alpha recovered from a solid
  background — glow/fire on black), and **green-screen
  removal**: chroma key + despill, or **AI alpha model**
  keying (job alpha pass for job layers; BiRefNet local-only
  for bin media, named unkeyed fallback when the model is not
  downloaded — never a silent chroma substitution).
- Lane bars drag to move, edge handles trim (head trim keeps
  media sync), split/duplicate/delete keep the new payloads,
  locked layers refuse split/delete. Playhead follows Phase A
  playback in place; composite preview refresh tightened to
  90ms with latest-frame-wins. Tests: test_v0316_timeline 7.

## v0.315.3 — GPU detection truth

- A GTX 1660 Super Ti 6GB with CUDA installed no longer reads as
  generic "needs a CUDA/MPS GPU visible". `amvfx/gpu_probe.py`
  probes nvidia-smi (card/VRAM/driver/compute capability),
  torch (version, CUDA build vs CPU-only wheel, device,
  arch list, tiny CUDA op), and onnxruntime (providers present
  vs tiny-inference usable, DirectML/CoreML included), then
  diagnoses the exact blocker: CPU-only torch build, driver too
  old, `CUDA_VISIBLE_DEVICES` hiding the card, missing sm_XX
  kernels, ONNX CPU build, or provider present-but-broken
  (cuDNN/DLL) — each with the fix step and exact pip command
  for this venv.
- System Check and the Generate inspector show
  "GTX 1660 Super Ti 6GB — CUDA ready" or the blocker+fix;
  verdict needs carry the same. CPU-only torch gets a one-click
  **Install CUDA torch** (cu128 index, cancellable, verified in
  a fresh interpreter before claiming success).
- 6GB-aware defaults named and applied: ONNX FP16 defaults on
  for ≤6.5GB VRAM with a GPU provider, Marigold attention/VAE
  slicing (tiling), alpha 512 unless Quality. requirements.txt
  now warns plain PyPI torch/onnxruntime are CPU builds on
  Windows. Tests: test_v0315_gpu_truth 10 (mock probe matrix).

## v0.315.2 — Model download manager (Library)

- Library > Models is a real manager: cache disk usage header
  (installed/partial bytes, free disk, cache path), per-model
  licence/commercial/profile/size/state/detail, and
  Download/Repair, Verify, Re-download, Uninstall (confirm,
  freed bytes named) and stale-partial cleanup per model.
- Downloads are file-by-file with byte progress
  (downloaded/total from the HF API, watcher-polled so one large
  weight file still moves the bar) and cancel between files;
  the expected file list is recorded before downloading, so a
  cancelled/crashed download reads **partial, never installed**,
  and Repair resumes it.
- Verify (cancellable job, online file-list comparison) checks
  completeness and SHA-256 of hash-named HF blobs, naming
  mismatches and counting completeness-only files honestly.
  Tests: test_v0315_model_manager 5 (mock downloads).

## v0.315.1 — Pass model choice

- Clicking a pass in Generate shows **Model for this pass** in the
  inspector: every wired model for that pass with licence,
  commercial class, profile, on-disk size and state. Only
  downloaded, wired models are selectable; not-downloaded models
  name that and offer Download (downloaded models auto-select);
  catalogue candidates not wired into Generate are listed as
  unavailable with the reason, never silently substituted.
  Derived passes (AO, specular, lite normal, source) say so.
- The choice governs Generate (alpha 512/1024, Marigold vs
  depth-derived vs NormalCrafter normal, GPU profile coercion
  named), persists in settings, is part of the resume
  fingerprint, chosen models auto-install like profile models,
  and the manifest records `model_choices` provenance (id, repo,
  licence, profile, size). Backend validation refuses unknown /
  wrong-pass / unwired models by name. Tests:
  test_v0315_pass_models 6.

## v0.315.0 — Preview playback (proxy + transport)

- **Duplicated-band bug fixed:** the preview rendered a "hidden"
  `<video>` and the still in the same stage, and
  `.preview-media{display:block}` overrode `[hidden]`, so both
  showed stacked (image duplicated below a black band). One media
  element now, `[hidden]` wins in CSS, and the stage hugs the
  frame aspect ratio (container-query sized, no squeeze; relight
  handles stay over the image).
- **Playback proxy backend** (`amvfx/playback.py`): cached
  H.264 MP4 at 1280px with AAC audio when the source has a track,
  keyed by path+mtime+size, built by a cancellable
  `playback-proxy` job with progress; partial encodes are deleted,
  never served. Labelled honestly in the transport ("Playback
  proxy … preview only; Generate/export use the original");
  no-ffmpeg / silent / undecodable cases name the
  frame-stepping-stills fallback. Works for a raw clip (incl.
  codecs Chromium cannot decode) and a job's source sequence or
  movie (audio only from the job's source movie).
- **Transport:** play/pause, frame step, first/last, scrub,
  loop toggle (L), speed 0.25–2×, frame + timecode readout.
  rAF clock at fps×speed; frame-accurate seek to mid-frame;
  proxy video carries audio in Generate, a synced hidden audio
  element carries it in Relight/Stage/Color/Timeline while the
  studio preview follows playback with throttled in-place engine
  previews (no DOM rebuild killing the media). Job frames
  preload ahead. Tests: test_v0315_playback 8.

## v0.314.0 — AE Quality RAM / traceback fix

- **Root cause:** whole clip + every pass of every frame held
  float32 at once, ONNX sessions cached process-wide (stage
  `del` freed nothing), RAM preflight warning dead on Windows
  (sysconf//proc only), and `MemoryError` uncaught in the CLI —
  so Quality (alpha 1024) died allocating ~1 MB with the heap
  already full and dumped a raw traceback into the AE panel.
- **Memory-frugal Quality:** stage outputs held float16
  (assembly converts per frame and frees slots), held frames
  shared not copied, in-place frame normalise, ONNX sessions
  freed between stages, Marigold attention/VAE slicing and
  fp16 on MPS. CEP spawns the engine with thread caps
  (OMP/MKL/OpenBLAS 4) + unbuffered output.
- **Checkpoint resume:** completed stages save to
  `<job>/.amvfx_checkpoint/` keyed by the request fingerprint;
  a retry resumes finished stages (named in progress +
  provenance `resumed_stages`) instead of restarting from
  frame zero. Deleted on successful publish.
- **Preflight:** Windows (`GlobalMemoryStatusEx`) and macOS
  RAM probes, activation-aware estimate (alpha/depth size,
  Marigold), warning names the suggested downgrade (Balanced /
  trim / max width / fewer passes) — never applied silently.
- **Plain errors:** `amvfx/errors.py` cause+fix+log path for
  OOM/missing-dep/IO failures across CLI, desktop jobs
  (`error_detail`) and the CEP panel (queue detail keeps the
  cause, not just "exit N"); full traceback appended to
  `~/.amvfx/logs/amvfx-error.log`. CEP also shows a "Will run"
  effective-settings line and refreshes a queued job's snapshot
  when Generate is clicked after changing Quality/Balanced.

## v0.313.1 — UI redo Step 3: verify + geometry fixes

- **Independent verification** of the Step 2 shell against the
  real engine sidecar (jsdom human-sim, every tab clicked,
  synthetic ProRes .mov / H.264 .mp4 / PNG / fabricated job):
  preview truth, starter chain order, looks/tools counts,
  search-miss Clear, chain add/remove/bypass, relight presets +
  handles, stage composite, timeline lanes/scrub/split/
  duplicate/delete, export/library/system — all passing, zero
  window errors. Headless Chromium screenshots were not
  possible in the build VM (browser policy block), so visual
  proof remains John's retest.
- **Geometry defect fixed:** at 1280px wide the default rails
  (280 + 320) left the centre preview at 53.1%, below the 55%
  design floor. `applyLayout()` now caps effective rail widths
  (inspector first, then rail, never below 300/260) so centre
  is 704px = 55.0% at 1280, 57.5% at 1440, 68.8% at 1920.
- **Rail drag defect fixed:** Split.js set percentage widths
  that the fixed flex-basis overrode — dragging did nothing,
  persisted widths were ignored, and a fresh Split instance
  leaked listeners on every render. Replaced with native
  grid-variable gutters (pointer drag + arrow keys, clamped
  260–300 / 300–340, persisted). Split.js stays vendored but
  is no longer loaded.
- **Resize defect fixed:** shrinking the window below 1100px
  after launch now auto-collapses the inspector (centre 67.6%
  at 900px) and restores it on growing back, unless the user
  collapsed it themselves.

## v0.313.0 — UI redo Step 2: new shell + API gaps

- **New desktop shell from scratch** (design:
  `docs/UI_REDO_MBL_2026-12-25.md`). Eight sections —
  Generate | Relight | Stage | Color | Timeline | Export |
  Library | System — MBL anatomy (left browser rail 280px,
  dominant centre preview, right inspector 320px collapsible,
  ~110px chain strip in Color/Relight only, 44px info bar, one
  primary action per studio) with AMVFX identity tokens (gel pink
  `#FF2E63` on `#16171B`, flat dark neutral, 14px base). No
  timeline strip inside studios; no vertical text; rails never
  squeeze below 260px.
- **Preview truth.** Picking/dropping any clip (including .mov
  files Chromium cannot decode) shows an engine-extracted frame
  immediately via new `POST /api/clip-frame`; the source frame
  carries into Relight/Stage/Color before any job exists;
  generating keeps the source frame + progress visible and
  auto-selects the finished job. Relight lights sit on the actual
  image (never faked on a raw clip — labelled as needing passes);
  Stage shows character-on-checkerboard / plate / live composite.
- **Color populated by default:** 72 looks + starter stack looks,
  62 tools by category, search-miss names the query + Clear; the
  Balance → Exposure → Bloom → Vignette → Grain starter builds the
  chain with no job loaded. Chain add/remove/drag-reorder/bypass/
  amount, Input/Output colour blocks, grouped inspector, scopes.
- **Timeline is its own AE-like section:** composite preview at
  the playhead (new `POST /api/timeline/frame`), all layer lanes
  plus the Audio reference lane labelled "renders silent",
  split/duplicate/delete, add layer, library save/load, render.
- **API gaps closed:** G1 clip-frame, G2 `GET /api/job-info`,
  G3 pass catalogue in `/api/status`, G4 timeline/frame,
  G5 format-aware `saveFile(name, filters)`, G6 `last_section`
  export/library/system + studio_layout rail bounds tightened
  (260–300 / 300–340). Existing endpoints unchanged for CEP/hosts.
- **Vendored licence-clean libraries** under
  `desktop/renderer/vendor/` (no CDN, offline): anime.js 4.2.2
  MIT, three.js 0.180.0 MIT (lazy, Relight 3D rig only, 2D
  fallback), Lucide 0.545.0 ISC (54 used icons), SortableJS
  1.15.7 MIT, Floating UI 1.7.4 MIT, Split.js 1.6.5 MIT,
  vanilla-colorful 0.7.2 MIT — licences + hashes in
  `vendor/README.md`.
- Old-shell string-pin tests removed (329 functions + 5 files,
  each named in `docs/UI_REDO_OLD_PINS.md`); new contract pinned
  in `tests/test_v0313_ui_redo_shell.py`.
- Local only, no push. Step 3 = proof on John's machine
  (acceptance checklist §7 of the design doc). WIP — experimental,
  may not work yet.

## v0.312.0 — Host-defaults + CLI-parity audit fixes

- **Blender compositor timing actually applies.** Frame
  duration/start/offset/auto-refresh were written to
  `node.image_user` (the shader-node API); compositor image/
  movie nodes carry timing on the node, so trimmed/offset
  layers played from host defaults. Now written to both.
- **Base-layer opacity/blend honoured** in the Blender
  compositor and Resolve Fusion chains (composited over
  transparent instead of dropped to opaque normal).
- **Resolve timeline resolution is set** from the plan
  (vertical jobs no longer land in a landscape timeline);
  solid/gradient overlays are named as not placed instead of
  vanishing silently.
- **Default Cube and light-arrow gizmos no longer render**
  (`hide_render`, not just viewport hiding). VSE sequence
  strips that cannot be extended and video-only movie strips
  are named in warnings instead of silently holding frame 1 /
  dropping audio.
- **CLI relight `--settings` recovers the record's output**
  (mode/formats/codec/CRF/also-EXR/output options; explicit
  flags win) instead of silently re-rendering a video render
  as a PNG sequence; new `--also-exr` flag. CLI generate
  auto-switches lite -> gpu for GPU-only passes with a note,
  matching desktop/AE.
- Research verdicts in `docs/RESEARCH_2026-12-24-workspace.md`
  (2026-12-25 anchor): Blender VSE default blend is
  ALPHA_OVER (official API docs); Fusion Loader Global vs
  Trim are separate decisions and extending Global auto-holds.
  CEP/ScriptUI defaults read clean this cycle (gpu default
  deliberate, remembered settings restore). Real
  AE/Blender/Resolve retest remains John's gate;
  WIP - experimental, may not work yet for host builders.

## v0.311.0 — Input/Output colour blocks (MBL anatomy)

- **Fixed Input and Output blocks at both ends of the Color
  Correction chain** (card chain and node terminals), declaring
  the frame-value transfer: sRGB, Linear or Rec.709. The chain
  grades in sRGB working values between them; the default
  sRGB → sRGB is byte-identical to before. Transfer only —
  Rec.709 shares sRGB primaries, so no gamut mapping or ACES
  is claimed.
- The declaration travels everywhere the chain does: preview
  (and its cache key), full-job render, saved job stack, stack
  presets, projects, autosave drafts, snapshots, grade A/B,
  undo history and .cube LUT export. A conversion-only chain
  (no layers, non-default blocks) can render and bake.
  Unknown spaces are refused by name, never silently sRGB.
- Research verdicts in `docs/RESEARCH_2026-12-24-workspace.md`
  (2026-12-25 morning): DA3 licence split re-verified
  (DA3-LARGE-1.1 conflict stays excluded), Comfy Tatami
  normal-convention conflict flagged before any wiring, BRIA
  VRMBG-3.0 rejected non-commercial. Updater/installer
  preservation slice read with no defect reproduced;
  CEP/ScriptUI, Blender/Resolve and CLI-parity slices remain
  uncovered, named not clean. John's visual/AE/Blender/Resolve
  retest remains the gate.

## v0.310.0 — Preview-cache truth (production-ready audit)

- **Relight preview follows a depth-polarity-only change.** The
  live-preview pass cache keyed on pass-file mtime/size only, but
  the cached depth is flipped per the manifest's
  `depth_polarity` — so flipping polarity in the manifest (depth
  file untouched) previewed the wrongly-oriented depth forever.
  The cache key now carries the manifest polarity and each pass
  file's path. This closes the suspected item queued by the
  v0.309.0 audit; it was real.
- **Stage alpha-1024 cache is content-keyed.** It keyed on job
  folder + frame + shape only, so regenerating a job in the same
  folder with a different character of the same dimensions staged
  the previous clip's upgraded alpha. The cache now digests the
  character pixels themselves; identical characters still hit.
- Research verdicts in `docs/RESEARCH_2026-12-24-workspace.md`
  (2026-12-25 early section): near-white depth is the relight
  convention (Maxon Scene Light official docs), Magic Bullet
  Looks Input/Output colour blocks stay queued. CEP/ScriptUI,
  Blender/Resolve, updater/installer and CLI-parity audit slices
  remain uncovered and named, not claimed clean. Real
  AE/Blender/Resolve on John's machine remains the gate.

## v0.309.0 — Export-pieces staged publish (production-ready audit)

- **Cancelled/failed re-export no longer corrupts the previous
  export.** Pieces rendered in place into the reused destination
  and `manifest.json` was replaced only at the end, so a cancel
  left the old manifest describing a half-overwritten mix that
  host import would silently composite. Pieces now render into
  a hidden staging folder inside the destination and swap in
  only when every piece, the manifest and the host layouts are
  complete; cancel/failure leaves the previous export
  byte-for-byte intact, and a successful re-export removes the
  previous export's managed pieces the new mode/group selection
  no longer produces (sequence↔video and deselected groups no
  longer leak stale outputs). User files in the destination
  are never touched.
- **Workspace/Timeline restore on restart.** The settings
  `last_section` enum predated both sections, so leaving the
  app in the Unified Workspace always reopened on Home.
- **EXR companion labels name their own folders** — Generate
  said `relit_exr/` (Relight's folder; Generate writes `exr/`),
  Relight named none.
- **Legacy `export_png`/`export_mp4` reject string flags**
  (`"false"` counted as true, opposite of the caller), matching
  the existing `exr_companion`/`export_exr` strict-bool guard.
- Research verdicts in `docs/RESEARCH_2026-12-24-workspace.md`
  (2026-12-25 section); CEP/ScriptUI, Blender/Resolve,
  updater/installer and CLI-parity audit slices remain
  uncovered and are named there, not claimed clean. Real
  AE/Blender/Resolve on John's machine remains the gate.

## v0.308.0 — AE precomp render fix + Blender visibility

- **AE selected-precomp render fixed (CEP + ScriptUI).** Root
  cause: `applyTemplate("H.264")` named no stock template
  (stock is "H.264 – Match Render Settings – 15 Mbps"), the
  throw was swallowed, the Lossless fallback on Windows writes
  AVI, the temp name was guessed `.mov`, `om.file` was never
  read back, and the freshness gate checked the guessed path —
  so a good `.avi` was rejected as "did not produce a fresh
  movie file" and orphaned. Both hosts now share one render
  core (parity-tested): enumerate `om.templates` and pick a
  real H.264 template (15, then 40, then 5 Mbps; custom H.264;
  Lossless with Alpha / Lossless / default), re-fetch the
  output module after `applyTemplate`, derive the extension
  from the actual `Format` setting, read `om.file` back as the
  actual path, pre-delete and clean up `.mp4`/`.mov`/`.avi`
  siblings of the unique temp stem, and accept a fresh
  non-empty actual file whatever its extension. Every failure
  names templates tried/applied, output module, Format,
  expected vs actual path, queue status and caught errors —
  error code 6662 is undocumented officially and was
  unattributable while errors were swallowed; no meaning is
  invented for it. CEP preview/`VID_EXTS` accept `.avi`.
- **Blender panel split + builders reveal where they landed.**
  The monolith panel (whose collapsed state persisted by
  bl_idname) is now a parent panel with a NEW bl_idname
  (`AMVFX_PT_workspace`, resetting persisted state) and
  Generate/Relight/Stage/Color/Timeline/Export subpanels
  (Generate and Export open, the rest closed by default),
  version + loaded path in the header, guarded draw per
  section, and the last operator result kept at the top of
  Generate instead of only flashing in the status bar.
  VSE/compositor/export/Build Everything switch the window to
  the built scene and the Video Editing/Compositing workspace
  (or convert the largest 3D Viewport area when the file has
  no such workspace, naming it); the plate is selected and
  framed in Material Preview, with an untouched default Cube
  intersecting it hidden — never deleted, named in the result.
  Empty folder fields are named and open a folder picker;
  entry operators have `poll`; registration rolls back on
  failure and unregister is guarded; both legacy+extension
  copies enabled in one Blender now warn in the panel, and the
  installer enables exactly one copy (extension on 4.2+/5.x).
- **Manual zips can no longer go stale silently.** The CEP and
  Blender zip builders fail when their manifest/bl_info
  version disagrees with `VERSION` (the in-tree zips sat at
  v0.288), and tests build the zips and assert the version
  inside. Zips remain gitignored; rebuild with
  `python3 AE/build_cep.py` and
  `python3 "Blender Export/build_zip.py"`.
- Mock/static verified only; real After Effects and Blender
  on John's machine are the gate.

## v0.307.0 — Unified Workspace Phase 6: Blender Export section

- **Blender imports export pieces directly** — no more CLI
  convert-then-Timeline-Stacks detour. The panel gains an
  **Export — Pieces Import (WIP)** section in desktop mode
  order (Generate / Relight / Stage / Color / Timeline /
  Export at host scale; Stage box moved ahead of Color to
  match): pick the Export layers folder, see the piece-list
  summary (groups, chain vs guides, fps, frame range,
  warnings), one click builds the VSE stack or compositor
  chain in a new scene.
- The conversion is embedded bpy-free in the standalone
  add-on, mirroring `host_layout.pieces_to_timeline` exactly
  and parity-tested against it: chain pieces enabled
  bottom-to-top with blend/opacity, composite/graded/pass/
  clean-plate pieces as muted guides below, layer-window
  timing intersected with the export range with in_frame
  offset, path-escape refusal, unknown blend named to normal,
  composite fallback base. It feeds the same VSE/compositor
  builders as Timeline Stacks (now shared cores); re-import
  builds a sibling scene and never clobbers existing strips.
- WIP - experimental, may not work yet: mock-bpy/static
  verified only; real Blender import + John's photo tour is
  the gate. Research verdicts in
  `docs/RESEARCH_2026-12-24-workspace.md` Phase 6 section
  (VSE strips carry blend+opacity natively; subpanel split
  deferred until John verifies in real Blender).

## v0.306.0 — Unified Workspace Phase 5: export pieces import in AE + Resolve

- **The export-pieces manifest now imports.** Phase 4 wrote it
  but only Fusion/Nuke read it; AE and Resolve had no doorway
  (docs claiming otherwise corrected). One conversion
  (`host_layout.pieces_to_timeline`, mirrored in the CEP
  client, ScriptUI panel and Resolve script, parity-tested)
  turns pieces into the timeline document every host builder
  already reads: chain pieces enabled bottom-to-top with
  blend/opacity, composite/graded/passes/clean plate as guide
  layers below (nothing composites twice), timing from the
  layer window intersected with the export range.
- **CEP Export tab** in desktop mode order (Generate / Relight /
  Stage / Color Correction / Timeline / Export / Library /
  Customize): pick the export folder, see the piece list with
  blend/opacity/frame windows, import into a comp. Pointing
  the Timeline tab at an export folder now names it and
  redirects instead of scanning it as an empty job.
- **ScriptUI Export panel** (same conversion) and **Resolve
  `--export-pieces DIR [--fusion]`**; Resolve job import
  refuses an export folder by name instead of spuriously
  importing a piece folder named like a pass.
- **Fusion/Nuke piece timing fixed:** loaders/Reads now trim
  to each layer's window (Global/Trim, Read range + frame
  expression) instead of spanning the whole export; piece
  paths escaping the export folder are refused by name.
- Blender route: `python -m amvfx timeline import-pieces
  <export> -o <export>/amvfx_timeline.json`, then Timeline
  Stacks — WIP - experimental, may not work yet (native
  Blender Export section is Phase 6; real AE/Resolve/Blender
  import is John's machine gate).

## v0.305.0 — Unified Workspace Phase 4: export all pieces

- **Export mode in the Workspace** (top tab + Export layers…):
  piece-group checkboxes (composite / layers / overlays & lights /
  passes / clean plate + bg depth / relit / graded / stage
  character + shadow), exclusive sequence-or-video format,
  destination, progress in the timeline status strip. Preview +
  timeline never unmount; centre stays [preview, transport].
- **`amvfx/export_pieces.py`:** each enabled layer renders solo
  RGBA (job alpha for source/relight, overlay alpha; blend/
  opacity/transition live in the manifest, never double-baked),
  passes as stored, clean plate + background depth solved into
  the export when absent, graded composite carrying effect/
  adjustment layers (named-skipped when no grade), stage
  character straight-alpha + cast-shadow piece from the rig key.
  Effect/adjustment layers cannot solo — named in `skipped`.
  Video is exclusive per piece (temp sequence removed; alpha
  flattening named for codecs without alpha).
- **`manifest.json`** lists every piece: path/kind/layer/blend/
  opacity/start/in/duration/trim/fps/dimensions/alpha/notes.
  Fusion/Nuke layouts are written beside it from the manifest
  (`host_layout.manifest_chain_plan`); AE/Blender/Resolve read
  the same pieces preserving order/blends/timing.
- CLI `python -m amvfx timeline export-pieces`, async API
  `POST /api/timeline/export-pieces` (cancellable job kind).

## v0.304.0 — AE panel: relight drag fix + timeline-synced Stage/Relight

- **Drag fix (root cause):** the relative drag applied
  `dAz = dx/width*360` while handle x = `50 + 42*sin(azimuth)`%,
  so circles moved ~2.64*cos(azimuth) times the mouse — racing
  away at the front, backwards for back lights. Now absolute
  1:1 tracking: grab offset preserved (no jump), target handle
  centre = pointer percent minus grab offset, azimuth inverted
  by continuity branch so back lights drag correctly. Tested
  handle-centre == pointer at 4 panel sizes, front/back lights.
- **Comp layer sync:** Stage + Relight tabs list the active
  comp's layers (video/comp/shape/text/light/camera/solid/
  adjustment/null, mask/rotobrush/3D/selected badges), polled
  every 3s while the tab is open and panel visible, selections
  preserved, defaults from AE selection (character, plate).
- **Stage from timeline:** pick character + background plate,
  Create shadow layer duplicates the character (masks/rotobrush
  carry), black Fill + blur, inserted between character and
  plate, cast away from either an AE 3D light layer (live
  expressions — move the light/character and the shadow
  follows) or the Relight rig key (direction baked, named).
- **Relight selected layer:** video/comp layers resolve to a
  source (precomp rendered to temp movie, alpha baked named;
  shape/text/solid name the precompose step), passes generate,
  and Render relight imports directly above that layer keeping
  its timing. Stale index/name/comp mismatches fall back with
  the reason named. Mock-AE tested only — John's AE is the gate.

## v0.303.0 — Unified Workspace Phase 3: Stage + Color modes + flow wiring

- **Stage mode**: sources (character/plate/clean-plate) left,
  placement/shadow/rim/XYZ inspector right, stage chain as a
  timeline lane group. Composite is always in the programme
  preview; before it exists the plate/source frame shows by
  default — never a void. Job alpha auto-offered as the
  character; clean-plate background replace stays one click.
- **Color mode**: looks browser left, Tools/Inspector right,
  CC chain as a timeline lane group, scopes in a collapsed
  dock, history/gallery/snapshots/draft-recovery as collapsed
  left-rail decks — never stacked in the centre again.
  Hold-before in the inspector head; grade previews over the
  composite/relit frame.
- **Flow wiring**: the Relight rig key light azimuth/elevation
  drives stage shadow geometry (`rig_key_light_position` ->
  `light_shadow_geometry`): right key = shadow left, back key
  = shadow toward camera, higher key = shorter shadow. The
  XYZ pad is the named override (Follow rig key toggle).
- Mode tour preserves playhead/selection/job; centre children
  remain [preview, transport].

## v0.302.0 — Unified Workspace Phase 2: Generate + Relight modes

- **Generate mode splits rails**: source clip + pass cards left,
  profile/speed/output-module inspector right, primary Generate
  action in the top bar, progress in the timeline status area.
  Internal generate player hidden; programme preview is the only
  preview. No page scroll; rails scroll internally.
- **Relight mode**: looks browser left, light/tools inspector
  right, rig chain as a timeline lane group above the lanes
  (lanes never evicted), drag-light handles overlay the
  programme preview (drag math reads its rect), hold-before in
  inspector head, scopes in a collapsed dock.
- Programme preview mirrors preset/look/stage renders immediately
  (MutationObserver); centre children remain [preview, transport].

## v0.301.0 — Unified Workspace Phase 1: one AE-like frame

- **Workspace is the Work home** (John 2026-12-24 photos: CC
  preview zero-height, Relight strip, Stage void, Generate
  scroll, Timeline good). One fixed frame: mode tabs
  Generate/Relight/Stage/Color swap rail panels only; big centre
  programme preview + transport and full-width bottom timeline
  mount once and never unmount, so playhead/selection survive
  mode switches. Old studio links route into Workspace modes.
- **Centre column children are exactly [preview, transport]** —
  history/gallery/snapshots/scopes can never stack above the
  preview again; internal studio centres are hidden so there is
  one preview. Preview area asserted >=55% width / >=50% height
  at 1920x1080, 1440x900 and 1280x720 (150% scaling equivalent);
  left rail collapses to 48px instead of stacking into scroll.
- Existing studio subtrees moved, never rebuilt: ids, handlers,
  settings and custom data preserved. Research log
  docs/RESEARCH_2026-12-24-workspace.md; plan
  docs/UNIFIED_WORKSPACE_PLAN_2026-12-24.md. John's photos are
  the visual gate — not claimed polished.

## v0.300.0 — UI redesign Phase 6: background depth mesh + Blender Cycles + AE Z-Stack v2 (WIP)

- **WIP - experimental, may not work yet** until verified in
  John's real Blender / After Effects.
- **Depth mesh engine** (`amvfx/depth_mesh.py`): clean-plate
  background depth (character hole inpainted) becomes a
  pinhole-projected OBJ/PLY grid mesh with UVs + vertex normals;
  step decimation (1–64px, edges kept), near/far/FOV controls,
  geometry validation (vertex/face counts, UV 0–1, finite,
  degenerate count, face normals toward camera). Character =
  depth plane or convex-bulge silhouette extrude (front + back
  shell + boundary sides). Manifest provenance + solver info.
- **Blender Cycles build**: generated `build_blender_scene.py`
  beside `depth_mesh.json` imports background mesh + clean-plate
  texture, character mesh + alpha texture, camera from plate
  FOV, Cycles render settings (samples/denoise/resolution/film),
  key/fill/rim point lights mirroring the rig
  (azimuth/elevation/colour/intensity). Blender add-on operator
  "Build Depth Mesh + Cycles Scene (WIP)". Mock-bpy tested only —
  real Cycles is John's Blender.
- **AE Z-Stack v2**: CEP comp builder — clean plate (far 3D) +
  depth bands + character (source matted by alpha, near) +
  camera + rig lights. Honest limit named in panel, manifest
  and status: AE cannot displace a plate into a true mesh;
  layered 3D parallax only. ScriptUI doorway exports mesh+bands
  and names the CEP comp step (also fixes its Z-Stack button
  calling an undefined builder).
- **Surfaces**: CLI `python -m amvfx depth-mesh`, desktop
  `POST /api/depth-mesh`, Relight grouped mesh section
  (step/FOV/character mode, rig lights carried), Stage
  "Depth mesh / Cycles (WIP)" doorway.

## v0.299.0 — UI redesign Phase 5: Poisson clean plate + background depth

- **Clean plate engine** (`amvfx/clean_plate.py`): removes the
  character (alpha hole, threshold + mask-grow + feather
  controls) and fills the background by solving the Poisson
  equation over the hole — gradient-domain harmonic inpainting,
  clean-room NumPy conjugate-gradient with pyramid init,
  iterations/tolerance controls, residual + convergence in the
  provenance, named fallback when alpha covers the whole frame
  or the iteration cap is hit. No inpainting model weights
  bundled (LaMa weights provenance unverified — not used).
  Honest label everywhere: filled background, not recovered
  detail; large holes (>35%) warn.
- **Background depth**: job depth with the same hole inpainted,
  exported beside the plate; optional background-lit plate
  shades the room by that depth with the rig key's
  azimuth/elevation (flat wall stays neutral).
- **Hero-frame mode first** (one solved plate across the range,
  limitation named: static/slow-pan backgrounds), per-frame
  mode optional at named cost/flicker risk.
- **Surfaces**: CLI `python -m amvfx clean-plate`, desktop
  `POST /api/clean-plate`, Relight grouped "Clean plate +
  background depth (wide shots)" inspector section with
  before/after compare, Stage "Use clean plate" background
  doorway.
- **Wide-shot relight presets** (original AMVFX tunings,
  descriptive names): Crimson Key, Stage Spot, Night Rim,
  Dual Rim, Neon Stage — beside the existing Anime Window.
- Validated on a synthetic wide-shot fixture: character colour
  gone, fill tracks true background (mean err <0.02), boundary
  gradient continuous, depth hole filled, background light
  flips with rig direction, no alpha-edge halo. John's
  wide-shot clip is the real gate. Next: Phase 6 background
  mesh / Cycles path (WIP-labelled until his Blender verifies).

## v0.298.0 — UI redesign Phase 4: extension parity

- **AE CEP tabs mirror the desktop WORK order**: Generate /
  Relight / Color Correction / **Timeline** / **Stage** /
  Library / Customize, same names and grammar at host scale
  (single column, preview top, inspector below, flat panels,
  1px dividers, single accent — gradients/glass/neon gone).
  The Timeline tab surfaces the existing timeline-comp builder,
  scene tools and a Library doorway for saved-timeline import;
  Character Stage moved out of Relight into its own Stage tab
  (preview first, stage + import last). Every host function,
  id and setting preserved.
- **Match After Effects panel colour now defaults ON**; an
  explicit untick is stored and preserved as the opt-out.
- **ScriptUI is an honest quick panel**: job, generate, import,
  relight preset, plus a doorway naming the full CEP/desktop
  studios; install-folder/Python plumbing collapsed last
  behind an Engine setup toggle, not first.
- **Blender N-panel sections follow WORK order** (Generate /
  Relight / Color / Timeline / Stage, plate build under Stage);
  Resolve/Fusion/Nuke naming parity noted, names unchanged.
- **Installer** progress/log use flat studio tokens.
- ExtendScript/CEP syntax-checked only; real AE/Blender is
  John's machine (panel photos are the visual gate).

## v0.297.0 — UI redesign Phase 3: CC polish + Stage shell

- **Color Correction now matches Relight's exact grammar**:
  header keeps job/frame + primary **Render / Export** + Queue
  visible, stack/LUT/preview actions move into one **More**
  overflow; right rail is **Tools XOR Inspector** — one deck at
  a time, chain-card click or adding a tool swaps to Inspector
  like a Relight rig card; tools categories open one at a time
  (search still opens matches); inspector groups carry a
  **changed** badge count; chain cards match rig-card geometry;
  **Bypass all** reports its pressed state; studio surfaces are
  flat panels with 1px dividers — no gradients/glass/neon.
  All 62 compound effects, looks, custom data and numeric
  fields preserved.
- **Stage is on the same studio shell**: left browser rail
  (**Sources** character/plate/multi-character XOR **Looks**
  film-strip + 70-slider maker), centre composite preview
  dominant with compare modes, **Hold: before**, and a scope
  dock (histogram / luma waveform); right grouped inspector
  (Placement / Shadow & rim incl. alpha-1024 upgrade / XYZ
  light / Finish grade / Stage tools 45); bottom **Stage
  chain** — Character / Plate / Shadow / Finish grade cards,
  click to edit. Shadow bypass/amount map to real shadow
  opacity, grade bypass to the finish look, character amount
  to scale; character/plate bypass and plate/grade amount are
  honestly disabled with the engine reason on the card.
- Geometry: centre never below 480px while rails sit beside
  it (1920/1440), rails stack at 1280, CC and Stage own the
  viewport with no page scroll. Multi-character/compare,
  contact + floor shadow and XYZ direction preserved.

## v0.296.0 — UI redesign Phase 2: Relight Magic Bullet Looks re-skin

- **Relight now speaks Color Correction's exact MBL grammar**:
  preset thumbnail rail left, preview centre, light tools grid +
  grouped inspector right, **rig chain along the bottom** —
  lights as chain cards (icon, name, bypass eye, amount), click
  a card to edit it in the inspector, **+ Add light** inserts.
  Chain reorder is honestly disabled with the reason on the
  strip: lights sum in the engine, so card order cannot change
  the render.
- **One shared preset browser** builds both the Relight preset
  rail and the CC looks browser (category chips + cards, click
  applies instantly, sliders move, active card ringed) — same
  anatomy, no duplicated browser code. Preset thumbnails still
  render on your own job frame; CC Append semantics unchanged.
- **Hold: before** in the centre toolbar — press and hold to see
  the source frame, release returns to the relit preview (a live
  render landing mid-hold no longer un-hides the overlay).
- **Shared scope dock**: histogram or luma waveform from the
  same sampled preview frame, clipping indicators retained.
- Light tools grid (Lights / Key / Fill-rim / Gobo & rays /
  Animation / Colour / Effects / Overlays / Matte / Plate /
  Lens / Post / Export / Preset) swaps the inspector deck and
  opens the matching group — one deck at a time, no slider wall.
- Geometry: centre never below 480px while rails sit beside it
  (1920/1440), rails stack at 1280 instead of crushing; Relight
  owns the viewport with no page scroll like CC/Timeline.
  Alpha bypass, character plate, drag-light immediacy, mini
  light-keyframe strip + Open Timeline doorway all preserved.
  John's side-by-side Relight/CC photo is the visual gate.

## v0.295.0 — UI redesign Phase 0+1: grouped nav, shared job bar, Timeline top-level

- **Navigation is grouped like a pro tool**: Work (Home,
  Generate, Relight, Color Correction, Timeline, Stage),
  Library (Looks & Presets, Models), System (Extensions,
  Updates, Customize) — drawn SVG icons instead of emoji
  glyphs. Latest Update / Update Archive are sub-views inside
  Updates, not nav peers. Stage & Looks is now Stage; Presets
  is Looks & Presets.
- **Timeline is its own workspace directly under Color
  Correction** (AE-style: sources rail, preview + transport,
  layer inspector rail, full-width lanes with ruler, playhead,
  work area, markers, audio lane, blend/opacity keyframes).
  Same engine and editor Relight used to host — Relight keeps a
  mini light-keyframe strip with an Open Timeline doorway.
  Preview mirrors the Relight frame at the playhead and is
  labelled WIP until composite preview is live; Render timeline
  composites every layer as before.
- **One shared job bar** across every Work studio: pick the job
  once, Relight/Color Correction/Timeline/Stage all read the
  same folder, with pass badges. No more re-picking per studio.
- Studio skeleton tokens (rails 240/320, centre never crushed
  below 480px — rails stack instead), Timeline owns the
  viewport with no page scroll. Research log:
  docs/RESEARCH_2026-12-24.md. Next phase: Relight re-skinned
  to the same Magic Bullet Looks grammar as Color Correction.

## v0.294.0 — Anchor bundle: deep codec profiles really encode deep, CC fog un-inverted, timeline/Nuke/stale-frame truth

- **High10/High422/High444/Main10/Main12 encode what they claim.**
  They used to write plain 8-bit 4:2:0 under a deep-profile
  label (the profile flag alone never changed the pixel format).
  Each now encodes its matching pixel format
  (yuv420p10le/yuv422p10le/yuv444p10le/yuv420p12le, verified
  with ffprobe); an explicit hardware encoder with a deep
  profile is refused with the fix named, Auto falls back to
  software with a note, and tiny Main10/12 frames pad to the
  64px width libx265 needs instead of crashing the encode.
- **Colour Correction depth tools run the right way on
  near-black jobs.** Fog/depth-blur/dehaze in CC preview and
  render fed on the raw exported depth, so on a near-black job
  fog landed on the subject instead of the background — the
  opposite of Relight/Stage/Timeline on the same job. Both now
  flip to internal near-white first.
- **Timeline renders keyframed light animation** (it held the
  start look for every frame), **re-renders remove stale frames**
  outside the new range instead of compositing two looks, and
  **the Nuke layout places trimmed/offset timeline layers**
  (trimmed Read range + frame expression, matching Fusion)
  instead of merging the full sequence from frame 0.
- **Generate honesty:** an EXR companion that could not be
  written (no OpenEXR) no longer appears in the manifest file
  list and its warning is recorded, not just flashed; a
  Generate overwrite now removes the previous job's
  `relit_exr/` companion; an impossible crop or absurd resize
  is refused after decode, before model work, instead of
  failing/OOMing at export after the whole generate.
- **Installer auto-update toggle acts live** (reschedules like
  the main Updates tab instead of waiting for relaunch).

## v0.293.0 — Morning model discovery: Mike0021 PBR LoRA licence verified, OmniSAM + PP-MattingV2 catalogued

- **Mike0021 PBR LoRA** (albedo/roughness/metallic on
  Qwen-Image-Edit-2511) moves from unverified lead to catalogued:
  its official card now verifies Apache-2.0 (base and Lightning
  LoRA also Apache-2.0), and its author benchmark on 42 glTF
  views beats the wired Marigold IID on metallic (MAE 0.255 vs
  0.444) and albedo, loses on roughness. Still unwired — object
  views are not your footage; it needs a user-clip benchmark.
- **OmniSAM Alpha Fusion Head** catalogued as a licence warning:
  the head is Apache-2.0, but it only runs over BEN3 (DINOv3
  encoder) + SAM 3.1 (SAM License, gated) with GPL-3.0 pipeline
  code, so it is not a permissive alpha backend.
- **PP-MattingV2 human ONNX** catalogued as a lite soft-alpha
  candidate (Apache-2.0, CPU, person-only) — unwired until
  benchmarked against BiRefNet-matting.
- Licence manifest regenerated: 45 models, 6 wired; the IID
  acknowledgement now names both Apache candidates.

## v0.292.0 — Evening bundle: window chrome follows your theme, AE panel can match After Effects, icons get names

- **Chrome matches the theme you picked.** The title/address-bar
  tint and the Electron window's first-paint background were
  hardcoded to Midnight, so Sakura/Neon/Forest users got a
  midnight frame and a midnight flash on every launch. Both now
  follow the saved theme (a test pins the colour maps to the
  stylesheet so they cannot drift), and desktop + AE panel
  declare `color-scheme: dark` so native scrollbars and controls
  stop rendering light around dark themes.
- **AE panel: optional "Match After Effects panel colour"**
  (Customize tab, off by default). On, the panel background
  follows After Effects' own brightness from `appSkinInfo` and
  updates live when you change AE's interface brightness;
  panels/text step and flip for readability at either end, and
  your accent colours stay yours. Off keeps the AMVFX themes
  exactly as before.
- **Icon SVGs carry an accessible name** (`<title>AMVFX</title>`)
  standalone, in the app, and as the site favicon.

## v0.291.0 — Afternoon bundle: auto-update toggle works live, seeks stop snapping back, timeline render bar tells the truth, installer names its stage

- **Auto-update on/off takes effect now.** Turning it on after
  booting with it off scheduled no checks until relaunch;
  turning it off left an already-armed countdown to apply the
  update you just declined. Both now act immediately (the main
  process re-arms from saved settings), and a countdown waiting
  on a running job keeps saying so instead of reverting to a
  plain "auto-update in 29s".
- **Waveform, timeline-ruler and Colour-Correction-sync seeks
  stick during playback.** They moved the frame without
  re-anchoring deadline playback, so the next tick snapped the
  playhead back to the pre-seek position.
- **Timeline render progress bar is honest.** It kept the
  previous job's done/error styling and live Cancel button,
  painted unclamped percents, reported failed renders as poll
  failures, abandoned tracking on one transient poll error
  while the render kept running, and never hid on completion.
  All fixed to match the other job bars.
- **Installer shows the engine's real stage** instead of generic
  "Downloading / applying…" during extension-sync-only or
  already-current runs.

## v0.290.0 — Anchor bundle: EXR companion gets its own folder, colour-grading a relit render respects the work area, timeline renders honour it too

- **Also-EXR companion moves to `relit_exr/`.** It used to merge
  into Generate's `exr/` folder — overwriting that companion
  frame-for-frame and leaving stale frames outside a work area
  mixed into one sequence. Now it publishes exclusively into its
  own folder, a render without it removes the previous companion
  (kept in the revert snapshot, which now carries it), and
  Generate's `exr/` is never touched by a relight.
- **Colour Correction grading the relit pass speaks job frames.**
  A work-area relight (say frames 49-60) stored from slot 0 made
  a matching CC work area error ("only 12 frames") or slice the
  wrong frames with misaligned passes. The grade now validates
  against the job, keeps original frame numbers, advances passes
  to the same job frame, grades the overlap with a warning, and
  refuses a work area that does not overlap the relit render.
- **Timeline renders honour the work area.** Direct and queued
  timeline renders dropped `frame_range`, silently rendering the
  whole timeline; both now pass it, the engine validates it, and
  the status names the work-area frames rendered.

## v0.289.0 — Morning model discovery: an Apache-2.0 roughness+metallic candidate, and a gated video matte, both catalogued unwired

- **PRISM-Flux joins the Models catalog (unwired).** A Dec 22
  open-source adaptation of PRISM on the Apache-2.0
  FLUX.2-klein-base-4B decomposes a photo into albedo, normal,
  depth, irradiance, roughness and metallic in one 4B model —
  the first catalogued Apache-2.0 model with the
  roughness+metallic head Marigold V2 and Comfy Tatami lack
  (yesterday's trio was all non-commercial). Its card publishes
  no training data or benchmark, so it stays unwired until it
  beats Marigold IID on your own clip.
- **LTX-2.5 Alpha Gen joins the catalog (unwired, gated).**
  Lightricks' beta IC-LoRA makes a frame-aligned soft alpha
  matte from ordinary RGB video — no green screen, mask or
  prompt — on a 22B base. Weights are gated under the LTX-2.x
  Community License (revenue cap), so the catalog names that
  before anyone reaches for it.
- Licence manifest regenerated: 42 models, 6 wired. The wired
  Marigold IID acknowledgement now names PRISM-Flux as the
  unbenchmarked permissive candidate.

## v0.288.0 — Evening bundle: manual-install zips stay current, Customize survives an OS motion toggle, AE hold keys hold their own segment

- **Manual-install extension zips rebuild on sync.** The CEP and
  Blender zips are gitignored (text-only update channel), so no
  update refreshed them — CEP sat at v0.263.0 and Blender at
  v0.44.0 against current source, while the installer tells you
  to Install from Disk with that zip. Extension sync (update,
  install, startup) now rebuilds all three zips from the payload,
  leaving byte-identical ones untouched.
- **Customize controls survive an OS reduced-motion toggle.**
  A duplicate unguarded listener applied empty settings before
  first status arrived, consuming the one-time restore so accent,
  animations, motion and hero controls stayed at defaults over
  your saved values — and Save customization would write those
  defaults back. One guarded listener remains.
- **AE opacity hold keyframes hold only their own segment.**
  Hold keys set HOLD incoming and outgoing, freezing the previous
  segment too and turning a fade-in into a pop. Incoming type now
  comes from the previous key, outgoing from the hold key, in
  both the ScriptUI panel and CEP host.

## v0.287.0 — Afternoon bundle: preset loads stop leaking, drafts can wait, packaged updates tell the truth

- **Applying a relight look no longer leaks the previous one.**
  Extra tools are dirty-only, and applying a preset/snapshot/
  history step/project only set the tools it specified — so
  preset A's fog/grain stayed dirty and rendered inside preset
  B. Unspecified extra tools now reset to their defaults and
  un-dirty, and main controls a partial import omits (gobo,
  cone, cel, colours…) return to startup defaults instead of
  keeping the old look's values.
- **Color Correction draft recovery gains Keep for later.**
  The banner was Restore-or-Discard, and autosave stayed paused
  until you chose — declining meant new work went unprotected,
  and one misclick on Discard destroyed the only copy with no
  confirm. Keep for later parks the draft in its own slot
  (up to four, oldest offered first), autosave resumes beside
  it, restoring a parked draft swaps the current autosave into
  its place, and Discard now confirms by name.
- **Packaged builds stop promising auto-update.** The main
  process armed the auto-update countdown even when
  `apply_blocked` said the packaged shell cannot self-update;
  it fired, synced only host extensions, and the app and
  installer both reported "Already up to date" over a waiting
  update. The notification now names the packaged-release
  route with no countdown, and the desktop apply result and
  installer check/install paths name the blocked update and
  the extension-sync outcome instead.

## v0.286.0 — Anchor bundle: work area survives everywhere, packaged update honesty

- **Project files keep the render work area.** The renderer has
  collected `rel-wa-use/in/out` since v0.282.0, but the engine's
  project field list never got them, so every save dropped all
  three as "unknown" and a reopened project silently rendered
  the whole job. They ride the project now, along with which
  job the range belongs to (Relight and Color Correction can
  point at different jobs; restore used to guess).
- **Resolve no longer flags whole-job relits.** Real records
  carry `"frame_range": null` for whole-job renders; the
  importer treated present-but-null as invalid and reported a
  problem on every normal import.
- **Fusion/Nuke layouts align trimmed relit movies.** Placement
  was inferred from filenames alone, so a work-area relit movie
  (frames 0-11 belonging at 48-59) and a `starting_frame`
  sequence (1049-1060 at 48-59) landed misaligned. Layouts now
  read the recorded `frame_range`: Fusion Global = timeline
  frames, Trim = source frames; Nuke keeps first/last as the
  source range and adds a Read frame expression shifting it
  onto the timeline.
- **Packaged builds refuse in-app payload updates.** In a
  packaged Electron build the shell/renderer load from the asar
  archive while the updater swapped the resources copy nothing
  loads — VERSION and engine moved, the UI never did (or the
  swap failed on read-only layouts). The shell now tells the
  engine it is packaged; update check names the real route
  (install the new packaged release) and apply refuses before
  downloading, while host-extension sync still runs.
- **`desktop/node_modules` survives update and install.** The
  wholesale `desktop/` swap deleted the locally installed
  Electron every time, so the next launch fell back to an npx
  network download.
- **Reverting to the oldest relight snapshot no longer destroys
  it.** With a full snapshot shelf, revert snapshotted the
  current look first, pruning the target, then failed. The
  target is staged before any prune can run.
- **CLI relight honours the work area.** New `--frame-range
  START-END` (1-based, as shown in the app; `whole` forces the
  full job), and a `frame_range` recorded in `--settings` is
  honoured instead of silently discarded — re-running an
  exported work-area render no longer overwrites it with a
  whole-job render.

## v0.285.1 — Morning model discovery: the metallic-gap models are all non-commercial

- **Three catalogued licence warnings (40 models, 6 wired).**
  Morning discovery targeted the metallic head Marigold V2 and
  Comfy Tatami lack. The three models that fill it are all
  non-commercial on their official cards, so they are listed
  unwired so the licence is seen first: Spellcast3D
  roughness+metallic (Dec 2026, Qwen-Image 2.1 LoRA; Qwen
  Research License — the card says it cannot be plugged into a
  commercial tool), Ubisoft CHORD (texture
  basecolor/normal/roughness/metalness; research-only copyleft,
  gated checkpoint), and Adobe RGB-to-X (albedo/normal/
  roughness/metallicity/irradiance, interior scenes; Adobe
  Research License, noncommercial research only, and the
  released metallicity checkpoint differs from the paper's).
  None is wired; the wired Marigold IID Appearance model stays
  the metallic source until a permissive rival is benchmarked
  on a user clip.
- **Lead, not catalogued:** Mike0021/qwen-image-edit-2511-pbr-lora
  (albedo/roughness/metallic LoRA on the Apache-2.0
  Qwen-Image-Edit-2511) — repo verified to exist, but its
  Apache-2.0 licence claim is secondary-source only so far
  (the official card README fetch was rate-limited), so it
  stays a lead until the card itself is read, same rule that
  rejected ShadeNet.

## v0.285.0 — Evening bundle: CEP theme/rollover icons, macOS icon inset, hero particle truth

- **AE CEP panel icons are theme- and state-aware.** IconLight and
  IconDark were byte-identical dark squares and RollOver reused
  the Normal file, so the light AE UI got a dark tile and hovering
  the panel tab changed nothing. Eight generated marks now:
  light/dark x normal/rollover at 23px + 46px @2X, transparent
  ground with a punched counter, rollover brightens the A and
  adds an accent ring. Manifest, CEP zip builder, updater icon
  restore and the completeness check all name the full set.
- **macOS icon sits at native Dock size.** electron-builder
  pointed at the full-bleed master; native macOS icons occupy an
  ~824/1024 body with transparent margin, so AMVFX rendered
  oversized beside its neighbours. `icon-mac.png` (generated,
  completeness-checked, updater-restored) carries the inset
  artwork; Windows/Linux keep their full-bleed sources.
- **Hero particles stay on-canvas.** Wrapped particles respawned
  at `Math.random() * canvas.width` — device pixels, up to 2x the
  CSS width — so half respawned off-canvas on scaled displays and
  the field thinned out. Respawn is in CSS pixels now, and a
  window resize/DPR change scales the existing particles instead
  of reseeding (reshuffling) the whole field every event.

## v0.284.1 — Afternoon: desktop shell hardening, honest timers

- **Renderer sandbox pinned + CSP added.** Both windows now set
  `sandbox: true` explicitly (it defaulted on since Electron 20;
  the preload only uses sandboxed-safe `contextBridge` /
  `ipcRenderer` / `webUtils`), and both renderer pages carry a
  restrictive Content-Security-Policy (`script-src 'self'` on the
  app page; the installer names `'unsafe-inline'` for its inline
  script) that still allows engine `127.0.0.1` previews and
  data/blob stills — no remote or eval sources.
- **Countdown/polling timers stay honest minimized.**
  `backgroundThrottling: false` on both windows: Chromium
  throttles timers in background windows by default, so a
  minimized AMVFX showed a stale auto-update countdown and
  applied late; job polling and the installer elapsed ticker
  were throttled the same way.
- **Clipboard-only renderer permissions.** A session permission
  handler now allows only clipboard read/write (copy/paste of
  payloads and paths) and denies camera/microphone/geolocation/
  notifications — without a handler those requests are granted
  by default. Update notifications remain main-process.

## v0.284.0 — Anchor bundle: work-area relit alignment in hosts

- **Work-area relit lands at the right time in every host.**
  Bundle 24's work-area render keeps original frame numbers
  (sequence) / trims the movie and records `frame_range`
  {start, end} in `relight_settings.json`, but no host read it,
  so the relit landed at time 0 against the wrong source
  frames. Now: AE ScriptUI conforms the relit sequence fps
  (record fps, else manifest fps — AE otherwise assumes the
  Sequence Footage preference rate, default 30) and starts the
  layer at source in-point + `frame_range.start`/fps, named in
  the status; the CEP host adds the same offset to its
  source-in-point alignment; Resolve's timeline stack puts the
  relit track at `record_frame = frame_range.start` (validated,
  invalid named and ignored; duration accounts offset+frames;
  the synthesised Fusion timeline starts the relit layer
  there too); the Blender add-on sets the relit ImageUser
  `frame_start = 1 + start` with the actual relit frame count
  instead of the job count; the Fusion pass stack emits
  GlobalIn/GlobalOut/TrimIn/TrimOut at the relit's original
  frame numbers (whole-job rows unchanged; a trimmed relit
  movie still reports first 0 and is not offset there).
- **Standalone Blender plate loader animates**: material
  texture nodes load PNG/JPEG/TIFF sequences (most-frame
  extension wins, natural sort) as SEQUENCE with ImageUser
  duration/start/offset/auto-refresh instead of a frozen first
  PNG; a single file stays a still.
- Research verdicts: Adobe official docs — AE sequence import
  assumes the Sequence Footage preference fps (default 30)
  unless conformed (helpx.adobe.com importing/interpreting
  footage; developer.adobe.com FileSource `conformFrameRate`,
  which errors on stills, so only sequences are conformed);
  Blender official API — ImageUser `frame_start`/`frame_offset`
  semantics (docs.blender.org), scene frame S shows file
  (S - frame_start) + frame_offset + 1; Blackmagic Fusion
  Reference Manual (documents.blackmagicdesign.com) + Loader
  node write-ups agree Global In/Out place a clip in the comp
  range, Trim selects source frames, and the node produces no
  image outside its Global range.
- Real AE/Blender/Resolve/Fusion execution still needs John's
  machine (JSX syntax-checked, bpy stubbed, plans pure).
  Local only, no push; queue v0.283.1–v0.284.0 awaits John's
  exact-range tap (GitHub live v0.283.0).

## v0.283.1 — Morning model discovery: TIPSv2 ONNX + BiRefNet-matting catalogued

- **TIPSv2 L/14 DPT ONNX** (`depth-normal-tipsv2-onnx`,
  `christianengel/tipsv2-l14-dpt-ONNX`, Apache-2.0):
  depth + normals in one 448x448 pass with no
  `trust_remote_code` and no separate backbone fetch,
  removing the two loading caveats on the catalogued
  Google entry. Exporter-reported parity vs PyTorch
  FP32; NYU-only head training and fixed 448px input
  still apply. Discoverable, not wired.
- **BiRefNet-matting 1024** (`alpha-birefnet-matting`,
  `ZhengPeng7/BiRefNet-matting`, MIT): the soft-alpha
  sibling of the wired BiRefNet 1024. An independent
  Dec 2026 AIM-500 comparison measured lower soft-edge
  error on animals/mixed-opacity objects but worse
  portraits, so it complements rather than replaces
  the wired alpha. Discoverable, not wired.
- Discovery rejects, not catalogued: ShadeNet
  (`singam96/ShadeNet`, no licence stated on the
  official card; newer ShadeNet-5 Apache-2.0 claims
  are secondary-source only so far) and Molmo 3
  (4B/8B VLM, not a dense pass model).
- Licence manifest regenerated (37 models, 6 wired).
  Local only, no push; queue now v0.259.0–v0.283.1
  awaits John's exact-range tap.

## v0.283.0 — Overnight bundle 25: final human-simulation sweep, timeline-save guard, summary complete

- **Final sweep** (jsdom, real status/effects/looks
  payloads, stubbed settings/job routes): all 12 tabs,
  624 button clicks, 297 input edits, 138 keyboard events
  including command palette and shortcuts help;
  duplicate-id / unnamed-button / unlabelled-input /
  img-alt audits clean; zero uncaught errors and zero
  unhandled rejections after the fix below. The bundle-24
  harness re-ran 56/56.
- **Bug found and fixed**: Save timeline to library
  crashed with an unhandled rejection when the engine
  reply carried neither an error nor a saved record (the
  success path dereferenced `r.saved` unguarded). A reply
  that does not confirm a saved timeline now names the
  failure instead.
- `docs/UI_REDO_SUMMARY_2026-12-21.md` completed for the
  whole overnight queue v0.259.0–v0.283.0 (bundles 9–25,
  before/after per tab, per-bundle and master on-machine
  checklists); union push manifest refreshed against
  GitHub v0.258.0, text-only, no marketplace/FUNDING.
  Local only, no push.

## v0.282.0 — Overnight bundle 24: proxy preview quality, render work area, split two grades, light gizmo

- **Proxy preview quality** (Proxy 480 / Balanced 960 / Full,
  in both studios, persisted as `preview_quality`, default
  Balanced): Relight preview was hard-capped at 720px and
  Color Correction graded every preview at full source
  width with no choice. Both now render previews at the
  chosen width — CC downscales frame and passes together so
  pass-aware tools stay registered, and a proxy paint names
  itself approximate. Dragging a light caps at 480 (720 on
  Full) and release re-renders at the chosen width. The CC
  preview cache is keyed by quality, so a proxy frame never
  answers a Full request. Renders are always
  full-resolution.
- **Render work area**: set in/out points in Relight or
  Color Correction (Set in/out buttons, **I**/**O** keys,
  or typed 1-based frames) and renders cover only that
  range — direct and queued, both studios. Sequence names
  keep original frame numbers so a partial render aligns
  with the job; light animation and power-window keyframes
  still key to the original frame, so work-area frames
  match a full render; video audio trims to the same
  range. The range belongs to its job (another job renders
  whole, named), an end past the clip clamps with a
  warning, reversed/past-end ranges are refused by name,
  and a one-frame work area forces sequence like a
  one-frame job. Records and queue history carry
  `frame_range`.
- **Split two grades** in Color Correction: Snapshot a
  chain, then its **Split** button puts it on the right
  (B) against the live chain on the left (A) — same frame,
  same preview quality, draggable divide, A/B labels,
  **Swap A/B** (undoable) and **Clear B**. Editing A never
  touches B; stepping/playing re-renders both. Before/Split
  compare is unchanged.
- **Relight light gizmo**: an orbit pad in the light
  editor's Position tab — every light projected around the
  character (azimuth 0° front/camera, 90° right, 180°
  back; hollow dashed dots are behind). Drag orbits the
  selected light, click a dot selects it, Shift-drag/wheel
  sets distance, arrows nudge, double-click resets to
  front-top. It drives the same light objects as the
  sliders and preview handles, so undo, presets and
  renders all agree; the readout names azimuth/elevation/
  distance and front/beside/behind in words.
- Command-palette entries for preview quality, work-area
  in/out/clear, split two grades and the orbit pad;
  shortcuts help updated. Walls: work-area/proxy rows wrap
  at narrow widths; forced-colors restates work area,
  grade labels and the gizmo in system colours. Local
  only, no push.

## v0.281.0 — Overnight bundle 23: Color Correction transport, Relight↔CC frame sync, drop anywhere, recent projects

- **Color Correction transport**: play/pause, −10/⏮/⏭/+10
  frame stepping, a seek slider, loop and playback speed
  under the graded preview, with a timecode readout
  (HH:MM:SS:FF · frame x/y · fps) from the job's real frame
  count and rate. Space/arrows/Home/End work in Color
  Correction too (arrows inside the chain still select
  layers). Playback renders each frame through the engine
  with your chain, coalesced latest-wins: a heavy chain may
  skip display frames rather than fall behind, and the
  transport note says so. Scrubbing/stepping never touches
  undo history or the draft autosave; leaving the section
  or hiding the window pauses playback, place kept. A job
  with no frame count names that instead of faking a seek
  bar — stepping and Preview still work.
- **Relight ↔ Color Correction frame sync** (on by default,
  toggle in both studios, persisted as
  `studio_frame_sync`): stepping, scrubbing or playing in
  one studio moves the other studio's playhead to the same
  frame of the same job. A move synced from Color
  Correction does not also fire a live-relight render per
  graded frame — entering Relight renders the synced frame.
  Turning sync on aligns immediately; turning it off lets
  the studios drift independently again.
- **Drop anywhere**: dropping a file on any part of the app
  now routes it instead of navigating the window away from
  the session — clip/image to Generate (several clips: first
  is the input, the rest batch-queue), job folder to
  Relight + Color Correction, `.amvfxproj` opens the
  project, `.cube` adds a LUT layer, an image dropped in
  Color Correction matches the frame to it as a reference.
  A drop overlay names the routes while you drag; JSON is
  refused by name (preset, look, settings or project —
  AMVFX will not guess), unsupported files are named, and
  the existing specific drop zones keep their behaviour.
- **Recent projects on Home**: saving or opening a project
  pins it under Recent projects (newest first, up to 8) for
  one-click reopen — name, saved date, job and layer count
  shown, queued renders still restore paused, and reopening
  re-validates through the engine exactly like a file on
  disk. Snapshots are engine-validated in settings
  (`recent_projects`, size-capped, deduped by name; a
  project too large for recents is named, its file still
  opens normally) and never carry recents/draft inside
  themselves. Remove one or clear the list; the files on
  disk are untouched. Command-palette entries for CC
  play/pause, frame sync and each recent project.
- Walls: transport/recent rows wrap at narrow widths;
  forced-colors restates transport, drop overlay and
  recent rows in system colours. Local only, no push.

## v0.280.0 — Overnight bundle 22: history panels, Relight snapshots, favourite/recent tools, numeric chain strength, export presets

- **History panel in both studios** (research §8): every
  Color Correction chain edit and every Relight lighting edit
  is a labelled, clickable step (Add/Remove/Reorder/Strength/
  Bypass/Edit…, oldest first, current marked, later steps
  dimmed). Clicking a step jumps there without destroying
  the steps after it — they stay redoable until the next
  edit. A slider drag is one step in both studios.
- **Relight undo/redo**: Relight had no undo at all — a stray
  drag or preset click destroyed the rig. Undo/Redo buttons
  in the centre toolbar plus Ctrl+Z / Ctrl+Y in the Relight
  tab; preset, timeline, project and snapshot loads are
  their own undoable steps, never coalesced into the drag
  before them.
- **Relight snapshot compare**: **Snapshot** freezes the rig
  (plus the relit frame when one is up); **Compare** wipes it
  against the live relight via the reference frame (rendering
  the snapshot first when no relit frame was frozen),
  **Restore** brings the rig back undoably. Session-only,
  like Color Correction snapshots.
- **Favourite / recent tools**: star any of the 62 effects
  and it pins under ★ Favourites at the top of Tools; the
  last 12 tools you added pin under Recent. Both persist in
  settings (`cc_tool_favourites` / `cc_tool_recents`,
  engine-validated id lists) and filter with search.
- **Numeric strength on chain cards**: the read-only % beside
  each layer/group strength slider is now a typeable percent
  field (clamped 0–100, invalid input reverts), synced with
  the slider and the inspector both ways.
- **Export presets in the Output Module**: **YouTube** (MP4
  H.264 High, CRF 16, fitted inside 3840×2160), **TikTok**
  (MP4 H.264 High, CRF 18, fitted inside 1080×1920, landscape
  stays landscape) and **Archive** (16-bit TIFF sequence +
  multi-layer EXR companion) in both Generate and Relight.
  A preset is a complete, engine-validated Output Module
  state — mode, container/codec/CRF, EXR companion and every
  Format Option — so no stale crop/resize survives a click,
  and it saves through the normal settings patch. New
  Format Option **Fit inside resize box (never upscale)**
  (`resize_fit_only`) powers the preset boxes: smaller
  sources keep their size instead of becoming fake 4K.
  YouTube/TikTok on a still input is forced to a sequence
  and named as such, with the video settings saved for when
  a clip is picked. Command-palette actions for history,
  Relight undo/snapshot and all six preset buttons.
- Walls: history/export rows wrap at narrow widths;
  forced-colors restates history steps, stars and preset
  buttons in system colours. Local only, no push.

## v0.279.0 — Overnight bundle 21: resizable studio panels, focus preview, preview guides, Relight reference frame

- **Resizable panels with splitters**: drag the dividers
  between Looks | preview | Tools in Color Correction and
  Relight (arrow keys nudge, Shift for coarse, Home/End for
  min/max, double-click resets to the default width). Widths
  persist across restarts in settings `studio_layout` —
  engine-validated and clamped per column, partial saves
  compose (one divider never wipes the other), and Reset
  workspace layout clears them. The stacked narrow layout
  hides the splitters instead of squeezing columns.
- **Focus preview**: one button in each studio hides the side
  columns plus the layer chain / timeline for a preview-first
  room; the centre toolbar (Live, Render, Exit focus) stays,
  and Esc brings the panels back. Session-only by design — a
  restart never reopens with panels hidden.
- **Preview guides**: Off / Safe margins / Rule of thirds /
  Centre cross / All guides, shared by both studios and
  remembered. Safe margins draw action-safe (3.5%) and
  graphics-safe (5%) rectangles over the letterboxed image
  box — the picture's margins, not the stage's black bars —
  and the overlay follows preview zoom/pan with the media.
- **Relight reference frame**: **Set reference** freezes the
  current relit frame (or the source frame, named as such
  when no live relight overlay is up; video jobs freeze the
  video frame), or **Reference image…** picks an image file
  (decode-checked). A wipe slider and **Hold for Reference**
  compare it against the live relight while you keep lighting;
  the reference is session-only and never rendered into
  output. Command-palette actions for focus, reference and
  guides; shortcut help names divider/Esc keys.
- Walls: reference bar and guides labels wrap/shrink at
  narrow widths; forced-colors restates splitters, guides and
  the reference surfaces in system colours (final stylesheet
  block). Local only, no push.

## v0.278.0 — Overnight bundle 20: final human-simulation sweep, overlay crash fix, redo summary complete

- **Final sweep**: all 12 tabs driven in a jsdom human-input
  simulation with real status/effects/looks payloads — 441
  button clicks, 389 input edits, keyboard + command palette,
  duplicate-id / unnamed-button / unlabelled-input audits
  clean, zero uncaught errors after the fix below.
- **Bug fix**: adding any Relight overlay layer (gradient /
  solid / image) crashed the overlay list with
  `light is not defined` — the light **Solo** button had been
  copy-pasted into the overlay row renderer. Overlay rows now
  render eye/chip/label and the editor opens; Solo stays on
  light rows only.
- **Docs truth**: `docs/UI_REDO_SUMMARY_2026-12-21.md` now
  covers the whole redo v0.259.0–v0.278.0 (bundles 9–20
  sections, complete before/after per tab, final on-machine
  test checklist); bundle 13–18 headings/comments in the docs
  and stylesheet that named the wrong release are corrected,
  and the effect count reads 62 compound effects / 342
  settings throughout.
- Union push manifest refreshed for the full local queue
  v0.259.0–v0.278.0 vs GitHub v0.258.0 (text-only, no
  marketplace/FUNDING). Local only, no push.

## v0.277.0 — Overnight bundle 19: render queue, project file, match frame to reference

- **Render queue**: **Queue render** beside Relight Render,
  Color Correction Render / Export and timeline Render
  snapshots the current settings/stack/timeline and queues it.
  Queued renders run one at a time, in order, through the same
  engine jobs as the direct buttons (same conflict guard — a
  queued render that would write a folder a manual job is
  using fails by name and the queue carries on). The **Render
  queue** panel on Home shows per-render progress, stage and
  job folder, with **Cancel** (queued: removed before starting;
  running: stops at the next frame checkpoint — timeline
  renders are now cancellable too), reorder ↑/↓, **Pause /
  Resume queue**, and a **History** of finished renders
  (frames, output path, audio truth, warnings, errors) that
  persists across restarts in `~/.amvfx/render_queue.json`.
  Queued/running renders are session-only; a restart never
  silently resumes them.
- **Project file (.amvfxproj)**: **Save project** on Home
  writes the whole workspace to one JSON file — jobs, Generate
  fields, Relight settings, Color Correction stack, timeline,
  app settings and any queued renders. **Open project…** (or
  drop the file on the Project panel) restores it. The engine
  validates/cleans the file on save and open alike (kind/
  schema checked, stack and timeline validated, unknown
  fields/settings dropped by name, missing job folders named
  as warnings). Opening never starts a render: queued renders
  come back into a **paused** queue for you to resume, and
  locked CC layers still ask before being replaced.
- **Match frame to reference image**: drop a reference image
  onto the new drop zone in the Color Correction gallery (or
  click to pick one). It is decode-validated, copied into the
  stills library as a **Reference** still, and the shot-match
  estimate (white balance / exposure / saturation, editable
  “Shot match (estimate)” layers, Match strength re-estimates)
  runs toward it immediately. Wipe-compare works against the
  reference too.
- Command-palette actions for queueing, project save/open and
  reference match. Walls: queue/project/reference surfaces
  wrap at narrow widths; forced-colors restates them in system
  colours (final stylesheet block).

## v0.276.0 — Overnight bundle 18: audio waveform/volume + passthrough, CC HDR/soft clip/gamut scope, Relight volumetric cones + light linking

- **Audio waveform + volume (Generate + Relight players)**:
  measured peaks (ffmpeg mono decode, min/max buckets) draw
  under the scrubber with a playhead line; click the waveform
  to seek. A clip/job with no audio says so instead of drawing
  fake silence. **Volume** slider beside mute (persisted,
  readout syncs with mute); sequence previews name that they
  are silent and the waveform is a sync reference.
- **Timeline audio lane**: the Relight timeline gets an Audio
  row with the job's waveform aligned to the timeline, click
  to seek, playhead drawn on the lane.
- **Audio passthrough truth in exports**: the Generate source
  movie now carries the original audio (trimmed to the job
  range), and Relight/CC video renders carry the job source
  movie's audio — stream copy (bit-identical) when the
  container allows, else a named AAC/Opus re-encode. Pass
  movies, image sequences, EXR and timeline PNG renders are
  silent by design and say so. Every render record/manifest
  carries `audio: {ok, mode: copy|reencode|none, note}` and
  the status line names it; a failed mux never destroys a
  finished render.
- **CC Soft clip (HDR roll-off)** — 62nd compound effect
  (342 settings): knee roll-off for highlights/shadows
  (strength, highlight/shadow knees, mode) that compresses
  toward the rail instead of hard-clipping, identity below
  the knee, LUT-bakeable.
- **CC gamut warning scope + HDR notes**: new **Gamut
  warning** scope marks saturated pixels with a channel on
  the sRGB rail (per-column density + edge % in the clipping
  readout, per-channel split). **HDR / wide gamut — what
  AMVFX does** notes under the scopes state the truth:
  PQ/HLG/10-bit decode to 8-bit SDR (clipped, not
  tone-mapped), Rec.2020/P3 converts to sRGB, exports are
  BT.709 SDR with no HDR metadata; preflight now probes
  wide-gamut primaries and warns by name.
- **Relight volumetric light cones**: **Volumetric cone**
  slider draws a visible cone volume from every enabled
  light toward the plate centre, shaped by each light's cone
  angle/softness, depth/alpha occluded, tinted by the light
  colour (also a cone control on the CC God rays effect).
- **Relight light linking**: each light links to **Both /
  Subject only / Background only** (light editor Beam tab,
  CC light effects too). The split uses the alpha matte;
  background-linked lights wash the plate without touching
  the subject, subject-linked lights leave the plate alone,
  and without an alpha pass the light links to both and the
  render says so.
- Walls: waveform/volume/timeline-audio/HDR-notes wrap at
  narrow widths; forced-colors restates them in system
  colours (final stylesheet block).

## v0.275.0 — Overnight bundle 17: timeline transitions/markers/ripple, CC groups + grade copy/paste, multi-character Stage

- **Timeline transitions (Relight)**: select a layer, pick
  **Cross dissolve**, **Dip to black** or **Dip to white** in
  the timeline inspector, set the length in frames and
  **Apply transition**. The transition lives on the incoming
  clip; the clip ending where it starts is extended under it
  so there is an outgoing clip to blend from (named in the
  status line — with nothing below, it fades from black).
  The bar shows the transition span; split segments do not
  inherit it. Renders through the same timeline compositor.
- **Timeline markers**: **Add marker** drops a named marker
  at the playhead; markers show as ◆ ticks on the ruler and
  as chips under the tracks (click to seek, ✕ to delete),
  with previous/next marker buttons. Markers save/load with
  the timeline and shift with ripple trims.
- **Ripple trim**: inspector **Ripple trim** (head/tail, by
  frames — negative trims, positive extends) or Alt-drag a
  trim handle. Downstream layers, their keyframes, markers,
  scene cuts and the total length shift together so following
  clips keep sync instead of leaving a gap.
- **CC group layers**: **Group** wraps the selected layer in
  a folder node. Drag layers (or tools) onto the folder card
  or node to add them, add tools while the group is selected
  to land inside it, collapse/expand, bypass or strengthen
  the whole folder at once, rename in the inspector, move a
  layer in/out by button, ungroup back to the chain. Groups
  nest, ride stacks/presets/drafts/undo, and render as a
  sub-stack composited at the folder strength/blend.
- **Copy/paste grade between jobs**: **Copy grade** copies
  the whole chain (kept in the app and on the system
  clipboard, source job named); switch jobs and **Paste
  grade** appends it with fresh layer ids — Shift-click
  replaces the chain instead.
- **Stage multi-character**: **Add character** stages 2+
  characters (image or job folder each, own placement) on
  one plate. **Depth order** decides front/back — smaller =
  farther back (drawn first), larger = nearer (drawn over,
  its shadow falls on characters behind). One plate light
  drives every character's rim/shadow; the status line names
  the back-to-front draw order.
- Walls: marker chips, group children, inspector controls
  and extra-character rows wrap at narrow widths;
  forced-colors restates them in system colours (final
  stylesheet block).

## v0.274.0 — Overnight bundle 16: shot matching, multi-light animation, batch queue

- **Shot matching (Color Correction)**: **Match to still** on any
  gallery still estimates the white-balance / exposure /
  saturation correction toward that still from overall colour
  statistics (trimmed means over unclipped pixels) and adds it
  as two ordinary editable layers — **Shot match (estimate) ·
  exposure/balance** — named an estimate everywhere, because it
  matches statistics, not objects. **Match strength** (0–100%)
  re-estimates in place from the base grade (previous match
  layers are stripped before measuring, so it never compounds);
  clipped/near-black/near-grey frames and clamped values are
  named in the status line.
- **Relight multi-light animation + solo**: every rig light —
  key, fill, rim, back and user-added lights — keyframes on its
  own. Pick the light, tick **Animate this light**, set its
  end (and optional mid) azimuth/elevation/intensity/colour;
  each light remembers its values, the summary names who is
  animating, and the curve follows the selected light. Presets
  seed/clear all per-light keyframes. **Solo** in the light
  list previews one light's contribution alone (ambient off);
  it is preview-only — renders and saved presets keep the full
  rig, and the status line says so.
- **Generate batch queue**: **Add clip to batch queue**
  snapshots the clip with its current settings (passes,
  profile, speed, trim, output). Queue several clips, reorder,
  **Edit** loads a queued clip back into the form and
  **Update queued clip** re-snapshots it; identical duplicates
  are refused by name. **Run queue** generates sequentially
  with per-clip progress bars, an overall queue bar, failures
  named on their row while the queue carries on, and cancelling
  the running clip stops the queue with the rest still queued.
  The queue lives for the session.
- Walls: queue rows, animation head and match-strength label
  wrap at narrow widths; forced-colors restates queue/solo
  surfaces in system colours (final stylesheet block).

## v0.273.0 — Overnight bundle 15: node graph, gallery stills, scope layouts

- **Node-graph chain view (Color Correction)**: **Cards / Nodes**
  toggle over the layer chain. Nodes run left → right
  (Input → layers → Output) with ports and links; click a node
  to select it (inspector follows), drag nodes to reorder, drag
  a tool onto a node to insert there, bypass from the node.
  The stage filter dims non-matching nodes instead of hiding
  them, so the signal path never lies. The chosen view is
  remembered across restarts.
- **Gallery stills**: **Grab still** in Color Correction (and
  **Grab still to gallery** in Relight) renders the current
  frame fresh through the same preview engine and copies it
  into a stills library (`~/.amvfx/stills/`, survives updates
  and restarts, 60-still cap with the eviction named). The
  gallery strip under the preview wipe-compares any still
  against the live grade (drag **Wipe**; zoom stays registered;
  chain untouched), and stills can be deleted with their files.
  A corrupt library index drops bad entries by name instead of
  breaking the studio.
- **Scopes**: **Single / 2-up / 4-up** layouts (2-up =
  waveform + vectorscope, 4-up = all four, labelled panels),
  **clipping indicators** measured by the engine (shadow /
  highlight percentages under the scopes, warning at ≥1%, red
  edge ticks on level scopes, same readout on the Relight
  histogram), and a **skin-tone line** toggle drawing the
  vectorscope skin line through the same colour projection as
  the targets. Layout and skin-tone choices persist.
- Walls: node graph and gallery strip scroll sideways inside
  their bars, scope/gallery heads wrap at narrow widths,
  forced-colors restates nodes/stills/labels in system colours
  (final stylesheet block).

## v0.272.0 — Overnight bundle 14: power windows, LUT import/export, light curve editor

- **Power windows / masks (Color Correction)**: every layer gets
  a gradient mask in the inspector — ellipse or rectangle,
  centre/size/feather/rotation sliders, invert — composited in
  the engine with the layer target (frame/subject/background),
  so a windowed subject grade only lands where both masks agree.
  The window outline rides the preview (drag to move, arrow keys
  nudge, exact through zoom/pan and letterbox). Position/size
  keyframe by frame (**Key position at frame**, chips to delete;
  frames between keyframes interpolate, ends hold, and the full
  render applies the window per frame). It is static-keyframed,
  **not tracked** — there is no tracker, and the panel says so.
  Windows ride saved stacks, presets, undo and the autosave
  draft; compile notes name that flat engine settings cannot
  carry them.
- **LUT import/export (.cube)**: **Import LUT (.cube)** adds a
  LUT layer (the 61st compound effect, 332 settings) with the
  table carried on the layer, so stacks/presets/drafts stay
  self-contained; strength, trilinear/nearest interpolation,
  window, target and blend apply as for any layer, and an empty
  LUT layer renders identity with a named note. 1D/short/junk
  .cube files are named errors. **Export .cube** bakes a
  colour-only chain (17/25/33) into a .cube through the same
  engine as the preview; spatial/pass-aware/masked layers are
  refused by name instead of baking a wrong grade.
- **Relight light-animation curve editor (mini)**: the Animation
  group now draws key intensity over the clip with the chosen
  easing (start → optional mid → end, ping-pong return leg
  shown), markers labelled with values, and an honest readout
  (animation off says so). Drag the mid marker — or focus the
  curve and use arrow keys — to retime the mid keyframe; the
  slider, live preview and render all follow.
- Walls: window/LUT/curve surfaces wrap at narrow widths,
  forced-colors restates them in system colours (final
  stylesheet block). The CC draft autosave cap rises to 4 MB so
  a chain carrying an imported 33³ table is not dropped.

## v0.271.0 — Overnight bundle 13: workspace layouts, onboarding tour, error recovery

- **Workspace layouts**: AMVFX remembers where you left it —
  the last section reopens on restart, and every collapsible
  panel (Generate/Relight/Stage/Color Correction groups,
  Format Options, Customize, scopes…) keeps the open/collapsed
  state you chose. Only your own summary clicks count as layout
  intent: searches and palette jumps that open groups for you
  never overwrite it, and clearing a search restores your
  layout instead of a first-group-open wall. Customize →
  Workspace & tour resets panels + start section (draft,
  presets and settings kept). Layout rides `settings.json`, so
  it survives updates and exports/imports with your settings.
- **Color Correction draft autosave**: every chain edit
  autosaves a named draft ("Autosave — <job> — N layer(s) —
  <date time>", with job folder and frame). After a restart the
  draft is offered in Color Correction — Restore or Discard —
  and autosave pauses until you choose, so it cannot be
  overwritten. Clearing the chain removes the draft. Corrupt
  drafts are dropped with a warning, never restored half-way.
- **Onboarding tour**: first run walks Generate → Relight →
  Color Correction → Stage with the nav and heading
  highlighted, Back/Next/Skip and Esc to dismiss. Returning
  users are never toured on upgrade (job history marks it
  done silently); replay any time from Customize or Ctrl+K.
- **Error recovery**: if the local engine stops answering, a
  banner says so with restart guidance — Retry connection,
  Restart AMVFX (with a running-job warning), Copy diagnostics,
  Dismiss — instead of scattered status-line failures. Every
  failed/cancelled/lost-contact job keeps a Failure details
  expander on its progress bar (kind, job id, stage, progress,
  error, version) with Copy diagnostics; the text warns that
  error messages can contain file paths before you share it.
- Walls: banner/tour/draft surfaces wrap at narrow widths,
  forced-colors restates them in system colours (final
  stylesheet block).

## v0.270.0 — Overnight bundle 12: command palette, toasts, player polish

- **Command palette (Ctrl+K / Cmd+K, or the ⌕ button by the
  logo — reachable in horizontal-nav mode too)**: fuzzy search
  across every tab, action (generate/render/save/export/install/
  sync…), Color Correction effect (adds the layer), Relight and
  Stage tool (jumps to its slider, opening its tab/group and
  clearing any search hiding it) and preset/look/stack preset
  (relight presets apply live, looks open in Color Correction,
  stack presets apply) — rebuilt from live state on every open,
  so custom presets appear immediately. Keyboard-first:
  ↑/↓/PgUp/PgDn/Home/End, Enter runs, Esc closes and restores
  focus, matched letters highlight, honest match counts with a
  40-row cap. The palette is modal: section/layer shortcuts no
  longer act on the app behind it.
- **Toast notifications**: one non-blocking system for saves,
  renders and errors — every job (generate, relight, Color
  Correction render, preset previews, FFmpeg, models, update)
  toasts finished/cancelled/failed with a View action to its
  tab, explicit saves (custom preset/look, stack, stack preset,
  customization, Stage composite, settings export/import) toast
  with Open Presets / Render actions where useful, and the last
  blocking `alert()`s are gone. Errors stay longer and announce
  assertively, identical repeats collapse with a ×N badge, the
  stack caps at four, and hovering/focusing pauses dismissal so
  actions stay clickable. Section status lines still carry the
  detail in place.
- **Player polish**: timecode readout (HH:MM:SS:FF at the
  nominal rate — 23.976 counts at 24, non-drop — with ~ when the
  rate is estimated, elapsed time on hover, frame n/N and fps)
  in Generate and Relight; −10/+10 frame buttons, and
  Shift-click on prev/next now really steps 10 as its title
  always promised.
- **Preview zoom/pan in Color Correction and Relight**: mouse
  wheel zooms to the cursor, drag pans when zoomed (the trailing
  click no longer toggles playback or samples a colour),
  double-click toggles fit/200%, and −/+/Fit/100% controls with
  a live zoom readout (100% = one image pixel per screen pixel,
  named as unavailable until a frame loads). Relight light
  handles ride the zoomed image and handle dragging inverts the
  zoom exactly; the CC eyedropper stays exact at any zoom; a new
  Relight clip starts fitted instead of inheriting the last
  clip's crop.
- Walls: palette/toast/zoom surfaces wrap at narrow widths,
  forced-colors restates palette/toast/flash meaning in system
  colours (final stylesheet block), player controls wrap
  without a fixed-width timecode wall.

## v0.269.0 — Overnight bundle 11: Models, Extensions, Updates, Presets card browsers

- **Models tab**: Lite/GPU profile readiness cards with a
  whole-models-only bar (partial never paints as ready),
  per-model state badges, GPU deps row and Install/Verify
  button; model cards carry pass/profile/media badges, licence
  + commercial-use badges (commercial OK / restrictions /
  non-commercial / not stated, colour-coded from the engine's
  licence class), labelled Size-on-disk (with relative size
  bar; not-downloaded says so instead of inventing a download
  size) and Repo rows; quick-filter chips (Installed / Missing
  / Partial / Lite / GPU / Commercial OK / Non-commercial /
  Wired, with counts) combine with text search, and the grid
  caps at 24 cards with a Show-all button. Discovery results
  are cards too: licence/commercial/gated badges, labelled
  Downloads/Likes/Repo rows, gated installs stay disabled
  with the reason.
- **Extensions tab**: one card per host — After Effects,
  Blender, DaVinci Resolve, Fusion, Nuke (plus custom-manifest
  hosts) — with sync summary pill, app/payload versions,
  install paths (payload in the app folder, host copy
  destination per detected install), per-copy status rows and
  a per-host Sync button (new `hosts` filter in
  `sync_host_extensions` + `POST /api/extensions/sync {host}`;
  naming fusion/nuke is a named error, not a silent no-op).
  Fusion/Nuke cards say layouts generate per job
  (`AMVFX_Fusion.setting` / `AMVFX_Nuke.nk`) with Sync disabled
  and the reason. Read-only host sync status now rides
  `/api/status` (guarded: a detection failure reports itself
  instead of painting hosts as synced).
- **Updates tab**: version journey visual (you are on →
  latest, with model-change/commit counts and what is
  preserved; unchecked/failed/up-to-date states are truthful),
  changelog cards (latest with its changes, recent versions
  with date + change count, links to Latest/Archive),
  extension sync as labelled rows (name, status, destination),
  and update notes as labelled rows (model changes and commits
  badged) instead of a bare list.
- **Presets tab**: one unified browser for relight presets,
  custom presets, AMV looks, custom looks and Color Correction
  stack presets (starter-look categories included) — category
  chips (incl. relight engine categories), search across name/
  kind/category/description, honest counts, 24-card cap with
  Show-all (72 built-in looks are not a wall), and per-kind
  actions: Use in Relight (+ Duplicate/Export/Delete for
  custom), Open in Color Correction / Use in Stage for looks,
  Apply in Color Correction / Find in Looks browser for stack
  presets. The Color Correction link card stays on top.
- Walls/overlaps: card grids cap column width, badge rows and
  labelled rows wrap long licence/repo/path strings, narrow
  widths collapse to one column, forced-colors outlines/bars.

## v0.268.0 — Overnight bundle 10: Relight depth, Generate cards, Stage compare

- **Relight Studio depth**: every light handle is labelled with
  its name (off lights say so), labels flip inward at the stage
  edges and stagger when lights coincide, and handles clamp
  inside the preview instead of clipping half off-screen.
  Clicking a handle selects the light and opens its inspector;
  the centre toolbar carries a selected-light chip
  (name/kind/azimuth/elevation/intensity), inspector sliders
  gained numeric readouts that follow drags, list picks, align,
  presets and extra tools, and cone controls disable with the
  reason for non-spot lights. Fixed: arrow keys on a handle
  moved a stale light object after a preset re-seeded the rig.
- **Preset cards with categories/search**: built-in looks carry
  engine categories (Clean/Daylight/Warm/Night/Genre) and
  one-line descriptions in `/api/status`; the Looks column has
  category chips (incl. Custom) and search over name, category
  and description, filtering colour-chip cards and
  rendered-on-your-clip thumbs alike, with an honest empty
  state. Presets tab cards show category + description too.
- **Timeline zoom**: −/slider/+/Fit controls (1× fit to 12×)
  plus Ctrl+wheel; lanes widen while layer heads stay put, the
  ruler densifies on nice 1/2/5 steps with end labels flipped
  inward, zoom keeps the visible centre centred, playback
  follows the playhead when zoomed, and a new job starts fitted.
- **Scopes graticule**: histogram quarter stops labelled
  0/64/128/191/255, waveform/parade level lines (parade R/G/B
  dividers), vectorscope rings/cross with R/G/B/C/M/Y targets
  plotted by the engine's own Cb/Cr projection — in Color
  Correction and the Relight histogram.
- **Generate pass selection cards**: all nine passes as toggle
  cards with schematic thumbnails (labelled as schematics),
  descriptions and Lite/GPU pills. An explicit selection rides
  the generate + preflight payloads and persists in settings;
  profile defaults omit `passes` entirely so a lite→gpu switch
  still widens the set, GPU passes on lite name the per-job
  profile switch, and dropping source/alpha/depth/normal warns
  what the studio loses. At least one pass always stays.
- **Speed profile visual compare**: Ultra/Speed/Balanced/Quality
  cards with alpha/depth/steps/encode specs and bars — a defined
  relative work index (Balanced = 1.0×) until preflight returns
  per-profile time estimates for the actual clip and pass
  selection. Clicking a card switches profile through the same
  path as the select.
- **Preflight checklist UI**: input, passes, output folder/files,
  disk estimate vs free space, device, FFmpeg need, time
  estimate, warnings/errors and the suggested profile as
  tick/warn/error/pending items fed by the real probe; settings
  changes mark it re-checking instead of leaving stale ticks,
  and a failed probe says so instead of keeping the old clip's.
- **Stage pickers + compare**: character and plate previews
  (still image, job-frame still at the chosen frame, video-job
  poster, or an honest no-preview note for EXR/missing), plate
  "Use Relight job", and Composite / Before (plate) / Split /
  Shadow compare over the composite — the engine now returns
  the plate exactly as composited on (`plate_path`) alongside
  the shadow pass it already produced. Input changes clear the
  whole compare and disarm its buttons.
- **Walls/overlaps**: the studio toolbar shrinks its Live label
  and selected-light chip instead of pushing Render off-screen,
  the timeline toolbar wraps inside its fixed height, long
  light/look
  names and paths wrap or ellipsis inside their cards, and the
  new grids collapse cleanly at narrow widths.

## v0.267.0 — Overnight bundle 9: Color Correction production grade

- **Colour wheels**: Lift / Gamma / Gain / Offset wheels in the
  inspector (drag puck, arrow-key nudge, double-click/Reset,
  per-wheel Master slider), synced both ways with the grouped
  numeric params. `colour.wheels` is now an alias id for the
  lift/gamma/gain/offset compound (registry stays 60 effects /
  330 settings).
- **Curves editor**: RGB / R / G / B channel tabs (other
  channels faint), draggable points, click-to-add,
  double-click-to-remove, per-channel Reset, numeric rows kept;
  Hue vs Sat / Hue vs Lum share the editor.
- **Qualifier**: eyedropper from the preview (click a pixel to
  set hue centre; letterbox and near-grey samples say so) plus
  a prominent Show mask toggle synced with the grade params.
- **Snapshots + history**: undo/redo for every chain edit
  (Ctrl+Z / Ctrl+Y / Ctrl+Shift+Z, toolbar buttons, slider
  drags coalesced to one step); snapshots freeze the chain
  with a preview thumbnail — Compare renders one without
  touching the chain, Restore brings it back undoably.
- **Starter looks**: categorised built-in stacks (Clean: Clean
  Anime, Anime Clean; Film: Window Light, Sunset Film, Golden
  Hour, Teal Blockbuster; Night: Night Grade, Neon Night;
  Genre: Horror, Pastel Dream; Mono: Mono Ink) with category
  chips in the Looks browser and thumbnails on your frame; CEP
  built-in mirror updated and test-pinned.

## v0.266.0 — Overnight final polish: CEP parity, Gradio accordions, consistency sweep

- **AE CEP panel visual parity**: fixed chrome (header, tabs,
  status, progress never scroll away) with the active tab owning
  the only scrollbar — no more endless page scroll; desktop
  spacing/typography/control-height tokens at panel scale; real
  tablist semantics (`aria-selected`, labelled tabpanels); the
  "Color" tab is now "Color Correction" like the desktop.
- **Collapsible groups where walls were**: Engine setup and Batch
  queue (Generate), Scene & timeline tools (Import), Lights/Look
  (open) and Third-party plugins/Character Stage (closed) in
  Relight Studio with Render always reachable, "How the bridge
  works" in Color Correction. Core actions stay outside the
  folds; every control id and behaviour is unchanged.
- **Empty states name the next step** in the CEP panel (queue,
  saved timelines, generated jobs, plugin check, open stack),
  with Saved timelines / Generated jobs headings in Library.
- **Gradio fallback**: Color Correction is desktop-app only and
  now says so (intro note + accordion pointing at
  `docs/COLOR_CORRECTION.md`, the CEP apply path, and the 60
  compound effects / 330 settings truth); controls organised
  into Pass options / Output format and Lights / Look & style /
  Relight output accordions, core buttons outside.
- **Final consistency sweep**: desktop headings match nav labels
  (Stage & Looks, Models), Relight empty state asks for a job
  folder, buttons sentence case across desktop/CEP/Gradio
  ("Generate passes"), one Ready/status wording, and no
  user-facing copy still says "153 tools" (history only).
- Blender add-on version tuple re-pinned to the release
  (it lagged one version behind VERSION).
- **Docs**: `docs/UI_REDO_SUMMARY_2026-12-21.md` — before/after
  per tab across desktop, CEP and Gradio, plus the on-machine
  test checklist for John.

## v0.265.0 — Overnight QA: whole-app human-input simulation fixes

- **Stage light XYZ pad was inverted**: the pad's top edge is
  labelled "behind" and the bottom "front / camera", but dragging
  to "behind" set the light in front (and the dot rendered at the
  opposite edge), so shadows fell the wrong way. Drag, dot and
  labels now agree; the pad is also a real focusable slider
  (arrow keys, value text), a touch/pen cancel ends the drag
  instead of leaving it armed, and Reset placement resets the
  XYZ light too.
- **Customize preview could apply itself**: the preview panel
  carries `data-theme` for its scoped colours, so it matched the
  theme-button selectors — clicking the preview saved the
  previewed theme. Selectors are button-scoped now; preview
  really is preview-only.
- **Generate status clobber**: the typed-input preview debounce
  fired after clicking Generate and painted "Previewing …" over
  the run's error (offline engine included). The run clears the
  pending preview and previews no longer paint status while a
  generate owns the line.
- **Focus survives list rebuilds** in Relight lights/overlays,
  the timeline, Models, Extensions and Presets (including
  buttons that disable themselves on click, like model install).
- **Delete walks the stack**: deleting a user light selected the
  key rig light, so the next Delete disabled the key instead of
  removing the remaining user light; timeline delete likewise
  selects the neighbour instead of teleporting to the top layer.
- **Bad job folder** no longer builds a fake 1-frame timeline
  that Send to AE/Blender/Resolve, Render and Save happily
  transferred — they now refuse until a real job loads.
- **Empty-input truth**: Stage refuses empty character/plate by
  name (desktop + API, instead of "Could not read image: "),
  saving a custom look with no name is refused instead of
  silently overwriting the previous unnamed "Look", and settings
  import confirms before replacing settings + presets + looks.
- **1280×720 CSS**: the 12-button nav rail fits without
  scrolling, the Relight centre column no longer clips its
  status/result image, and long repo/path strings wrap inside
  narrow cards instead of overflowing.
- Verified with a jsdom human-input simulation (248 checks,
  real API payloads: every section, Generate format modes and
  persistence, Relight presets/lights/timeline/sends, Stage
  groups/tools/pad, Color Correction regression, Models/
  Extensions/Updates/Customize, settings import/export, offline
  and bad-folder error states) plus API error probes.

## v0.264.0 — Overnight polish: Home, installer, Customize, docs, speed

- **Home dashboard**: hero quick actions to Generate / Relight /
  Color Correction / Stage, feature cards that are real actions,
  a Recent jobs panel (top 5, open straight into Relight or
  Color Correction, unavailable jobs name their status and the
  next step), system-status cards (engine, models incl. partial
  downloads, FFmpeg, device, extensions, presets) linking to the
  section that fixes each, and a first-run three-step guide with
  an empty state that names the next action.
- **Installer GUI**: same design tokens as the app, options
  grouped (What updates / Preferences / Progress), progress bar
  with a truthful stage word + percent text alongside the log.
- **Customize live preview**: theme buttons carry gradient
  swatches; hovering/focusing a theme, accent pair or density
  previews it on a scoped panel (nav, primary button, slider,
  Color Correction stage colours) without applying it — click
  applies and saves, colour pickers preview live and apply on
  Save, leaving restores the saved appearance. Stage colours are
  single-sourced in `:root` for the studio and the preview.
- **Docs**: README gains the Color Correction / effects v2
  section and keyboard shortcuts, new `docs/COLOR_CORRECTION.md`,
  and the Pages site feature list covers the desktop app.
- **Performance**: Color Correction preview requests coalesce
  (identical asks absorbed by the in-flight render, edits during
  a render queue one latest-only follow-up instead of a request
  per edit) with a 24-entry LRU cache keyed by job+frame+stack;
  look thumbnails lazy-load; the effects registry + looks load
  once per launch in parallel (retry only after a failed load).
  jsdom harness 19/19; Home render ~1.23 ms, cached preview
  paint ~1.03 ms on the build machine.

## v0.263.0 — Overnight polish: simulation fixes, keyboard, accessibility, CEP Color

- **Human-input simulation** (jsdom, real API payloads, 181/181 —
  every tab, the full Color Correction journey, Relight
  tabs/search, format modes, Stage groups) found and fixed:
  appending the same stack preset twice duplicated layer uids
  the engine refuses (preview/save/export all failed); dragging
  a chain card forward onto the next card was a silent no-op;
  the inspector went stale after card bypass/strength/blend
  edits; chain/chip/inspector rebuilds dropped keyboard focus;
  empty stack presets saved silently and preset overwrite had
  no confirm; export double-click reported "Render failed:
  already running" (button now disables while rendering);
  bypass-all on an empty/all-locked chain claimed success;
  unavailable tools were disabled buttons whose reason keyboard
  users could never discover (now focusable, aria-disabled,
  explains on click); replacing/clearing a chain with locked
  layers now confirms; Before compare with no before frame
  painted a broken-image box.
- **Keyboard**: `?` shortcuts help overlay (also a nav button),
  Ctrl+Tab / Ctrl+Shift+Tab and Alt+1–9 section switching, `/`
  focuses the section search, and in Color Correction hold `\`
  (or the new Hold for Before button) to peek at the before
  frame, B bypass, Ctrl+D duplicate, Delete, Alt+←/→ move
  layer, ←/→ select in the chain, Ctrl+S save stack, Ctrl+E
  render/export. Player shortcuts keep their keys; nothing
  fires while typing in a field.
- **Accessibility**: aria-current nav, labelled sections, chain
  cards as a list with descriptive labels, named icon buttons,
  associated inspector labels, focus preserved across rebuilds,
  focus-within chain ring. Contrast computed for all six
  themes: text/muted/pill/micro/stage chips clear 4.5:1;
  accent-as-text (slider values) failed on four themes and the
  violet swatch, so it now goes through a JS-lightened
  `--accent-text` token; timeline pass chip lifted from 4.47:1.
- **CEP Color tab**: open a job's saved stack
  (`effects_stack.json`) or a stack preset (built-ins + your
  `~/.amvfx/effect_stacks.json`) and apply it to the active
  comp as one adjustment layer — record-only opacity slider
  per layer plus the closest built-in AE effect at defaults
  where one exists, with per-layer notes for everything not
  translated (values, blend, target, pass-aware behaviour).
  ScriptUI panel has no Color tab (noted in AE/README).

## v0.262.0 — Visual verification fixes + Color Correction render/export

- **Color Correction can finally render**: the layer chain grades
  **every frame** of the job (pass-aware, the same engine as the
  preview) and exports through the Output Module rules —
  exclusive image sequence (`<job>/color/frame_0000.png…`) **or**
  video (`<job>/color.mp4`), container/codec validated before any
  frame renders, single-frame jobs forced to sequence, atomic
  publish so a cancel/failure leaves the previous colour render
  untouched. The stack and a render record are saved into the job
  folder. New Export mode + **Render / Export** button with
  progress (cancellable) in the Color Correction tab; API job
  kind `color-render` and `POST /api/effects/render`.
- **Timeline layer effects** accept Color Correction stack layers
  (schema-v2 `effect_id` entries) and run them through the same
  stack engine; legacy simple/post effects still apply after.
- **Visual verification**: no headless browser is available on
  the build machine (the bundled Chromium is policy-gated to the
  user's browser; Playwright/Puppeteer downloads are blocked), so
  this was a jsdom DOM harness (63/63, real API payloads) + CSS
  layout audit at 1920×1080 / 1440×900 / 1280×720 — not pixel
  screenshots. Fixes: nav film-strip perforations no longer
  swallow clicks on nav buttons; number inputs nested in row
  labels no longer stretch vertically; the page column caps at
  1280px and centres instead of leaving a ~540px dead gutter at
  1920 wide (studios stay full-bleed); Color Correction scopes/
  chain shrink at 720p so the preview stage keeps its size;
  studio side columns narrow at 1280 wide so the centre preview
  is not a sliver; studio controls 34px; micro-label contrast
  lifted. Your on-machine look remains the visual gate.

## v0.261.0 — Whole-app UI polish (no more slider walls)

- **Format Options is contextual** (Generate + Relight): only
  the fields the selected format actually honours are shown —
  the same relevance set the render payload uses, EXR companion
  included (sequence 15 fields, video 18, video+EXR 22, EXR
  14) — grouped into collapsible Image / Resize & Crop /
  Video Encode / EXR / Sequence sections with a changed-count
  badge per section. Ids, listeners and persistence unchanged.
- **Stage & Looks**: the 70 "Make your own look" sliders build
  into Colour / Lens & Glow / Distortion / Particles /
  Atmosphere groups (first open), with search and per-group
  changed badges; the 45 stage tools get the same treatment
  (Placement & Alpha / Outline, Glow & Shadow / Reflection &
  Match / Atmosphere & Backdrop / Character Finish).
- **Relight studio**: tool groups are selective-open (first
  group per tab; clearing a tool search restores that instead
  of leaving everything expanded), the tab bar scrolls
  sideways instead of wrapping/clipping in the 340px tools
  column, the timeline height is viewport-responsive
  (clamp 140-220px) and the centre player has floor sizes, so
  1280x720 / 1440x900 / 1920x1080 cannot overlap.
- **Global polish**: one spacing/radius/control-height/type
  token set, panels separated with consistent margins and
  max-width instead of flush stacking, heading hierarchy,
  slider labels with the value right-aligned on the label
  line, button hierarchy, thin scrollbars, visible focus
  rings (summaries included), empty states, and collapsible
  sections in Generate (Profile/device/speed, Trim & size,
  Pass tools & FFmpeg), Models (online discovery), Updates
  (diagnostics & cleanup, auto-update settings) and Customize
  (Appearance, hero media, settings file) — core actions stay
  outside the groups.
- **Presets** now links into the Color Correction Looks
  browser (same looks, thumbnails on your frame, stack
  presets) instead of duplicating it.

## v0.260.0 — Color Correction tab (MBL-style studio)

- New top-level **Color Correction** tab between Stage & Looks
  and Presets, replacing the Effects & Colour panels that used
  to sit inside Generate / Relight / Stage (each keeps a slim
  "Open Color Correction" link card sharing the job folder and
  frame — this also un-crushes the Relight studio). Layout
  follows docs/UI_RESEARCH_2026-12-20.md §7: fixed-height
  studio, no page scroll, columns scroll internally.
- Left Looks browser: categories (All / Stack presets / AMV
  Looks / Custom looks) + search; thumbnails rendered on your
  own job frame (looks via /api/looks/previews, stack presets
  via /api/effects/apply); click replaces the chain, Append
  adds to it; stack-preset save/delete CRUD. AMV Looks map
  their core grade onto compound layers, with any unmapped
  spatial fields named in the status line, never faked.
- Centre preview: job folder + frame picker defaulting from
  the Relight job, before/after/split compare, scopes dock
  (histogram/waveform/parade/vectorscope, before or after).
  Live preview is debounced through /api/effects/apply and
  stale responses are dropped.
- Right Tools grid: all 60 compound effects grouped by
  category with stage chips and pass needs, search, click or
  drag to add (the two pass-chain-only effects are disabled
  with their reason). Below it, the inspector edits the
  selected layer: name, target (frame/subject/background),
  strength/opacity, blend mode, enabled/locked, reset, and
  every typed parameter grouped in collapsible sections —
  slider+number, colour picker + hex, enum select, bool
  toggle, and a points mini-editor (canvas + numeric rows)
  for curves/hue points.
- Bottom layer chain in execution order: Subject/Matte/Lens/
  Camera/Post stage filter, drag-drop reorder (tools drag in
  too), keyboard move buttons, bypass, strength slider, blend
  select, duplicate/delete/lock, bypass-all, clear, starter
  chain. Save/load the stack to the job folder
  (effects_stack.json).
- CSS design system for the tab (spacing/typography tokens,
  panel headers, internal scroll, collapse under 1100px,
  themes/forced-colors/reduced-motion honoured); nav list now
  scrolls internally so every tab stays reachable.

## v0.259.0 — Effects engine v2 (compound effects, layer schema v2)

- Registry: the 164 single-slider entries (124 one-param, 32
  zero-param) merge into 60 compound effects with 330 grouped,
  typed params (float/int/color/points/enum/bool/text, each
  with default, neutral, min/max, step, group) and an MBL chain
  stage (Subject/Matte/Lens/Camera/Post) per effect. Bloom
  (threshold/knee/radius/strength/tint/spec-mix/anamorphic),
  halation, diffusion, depth blur/DOF, vignette
  (feather/roundness/centre/colour/protect), grain, chromatic
  aberration, split toning, duotone/sepia/bleach/teal-orange/
  cross, tone pivots, posterize, outline/edge glow/light wrap,
  expanded qualifier, curves + hue-vs points, lift/gamma/gain/
  offset, cleaning (denoise methods, deband, morphology, edge
  clean), pass colour (CLAHE clip/tiles, levels), and stage
  shadow/reflection/rim/glow/outline/match/backdrop compounds.
  Every legacy effect_id is an alias; saved stacks/presets
  migrate (other params neutral). Missing v1 fields registered:
  cel steps, specular, shadow strength/tint, contrast, glow,
  gobo, god rays, composite alpha, style.
- Layer schema v2 {uid, effect_id, name, enabled, opacity,
  blend, params, target, locked}; mix migrates to opacity.
  apply_stack renders per-layer buffers composited with the 15
  timeline blend modes; duplicates are meaningful, bypass and
  subject/background targets honoured. No silent no-ops: 58/60
  effects render in preview (non-post relight as noted
  pass-based approximations, pseudo light fields as nested
  key/fill/rim/back lights, stage effects composited over a
  plate/alpha); pass.geometry and pass.matte_from_luma are
  honestly excluded with descriptor reasons and refused in
  colour stacks. Neutral params are byte-identical where the
  descriptor says so (stage re-composites by design).
- Validation: typed param validation/clamping, unique uids,
  blend/target allowlists, geometry flagged/refused.
  compile_stack preserves every layer (ordered colour/fx/clean/
  pass/relight/stage sections, duplicates, opacity/blend) plus
  sparse flat relight/stage dicts with notes for params the
  flat dicts cannot carry.
- Persistence/API: stack JSON save/load in the job folder
  (effects_stack.json), preset delete, GET /api/effects schema
  v2 with categories/stages/blend modes/targets/aliases,
  POST /api/effects/apply returns before_scopes + unique
  preview paths, POST /api/effects/stack save/load.
  pass_tools ops gain real params (CLAHE clip/tiles, kernels,
  bilateral sigmas, vignette/grain/pixelate amounts).

## v0.258.3 — Desktop/installer favicon truth

- Both renderer pages declared the ICO favicon `sizes="any"`,
  but `favicon.ico` contains exactly 16/32/48px; Chrome treats
  a `sizes="any"` ICO as beating the SVG, so the SVG favicon
  was never used. The ICO now declares its real sizes.
- The SVG favicon pointed at the full `icon.svg` artwork,
  whose speedlines/moon/sparkle turn to mush at tab size; it
  now uses the simplified `icon-small.svg` mark (same as the
  Pages site favicon). The in-page brand mark is unchanged.

## v0.258.2 — Stage alpha-1024 cached-upgrade warning

- Cached stage alpha upgrade (512 -> 1024) now names the
  upgrade in warnings like a fresh upgrade; previously the
  cache-hit path upgraded silently.

## v0.258.1 — Updater cache-bust (stale VERSION fix)

- Update check said "up to date" minutes after a push because
  raw.githubusercontent.com serves Cache-Control: max-age=300.
  `remote_version()`, recent-commits, models.json and the zipball
  download now cache-bust with a unique query, and every updater
  fetch sends Cache-Control/Pragma: no-cache. Installer
  self-update check/download get the same treatment.

## v0.258.0 — Effects & Colour section UI + stage light XYZ controls

- Shared Effects & Colour panel in Generate Passes, Anime
  Relight and Stage & Looks: search + category filter over the
  full registry, AE-style stack (add/remove/reorder/bypass/mix,
  per-effect sliders, pass-needs badges), live pass-aware
  preview, DaVinci scopes (histogram/waveform/parade/
  vectorscope), stack presets load/save. Existing relight/
  stage/pass-tool controls and ids unchanged.
- Stage light XYZ: drag pad (X/Z) + X/Y/Z sliders + align
  presets, shadow-direction hint; stage alpha quality select
  defaulting to 1024. Both sent to /api/stage.

## v0.257.0 — Effects & Colour engine (153 tools unified)

- `amvfx/effects.py`: registry generated from pass_tools /
  relight / character_stage sources of truth — all 153 tools
  (+64th relight slider) categorised Colour, Blur/Sharpen,
  Glow/Bloom, Shadow, Cleaning, Distortion, Stylize with legacy
  ids and UI element ids preserved. AE-style stack (add/remove/
  reorder/bypass/mix), compile back to flat relight/stage dicts
  + ordered pass chain, stack presets (built-in + saved).
- New DaVinci-style colour nodes: lift/gamma/gain wheels,
  master+RGB curves, hue-vs-sat, hue-vs-lum, qualifier.
  New effects: bloom (specular-pass aware), drop shadow
  (alpha), cleaning — deband, despeckle, edge clean
  (alpha decontamination).
- Scopes data: histogram, waveform, parade, vectorscope.
  API: GET /api/effects, POST /api/effects/apply (job or image,
  pass-aware, returns preview + scopes + compiled),
  POST /api/effects/preset.

## v0.256.0 — Stage shadow visible + XYZ light direction + alpha 1024

- Root cause of "no shadow" in Character Stage: the shifted
  silhouette shadow was almost entirely covered by the character
  (and pushed off-frame with feet at the frame bottom), leaving a
  faint fringe. Now a floor contact ellipse wider than the feet
  plus a floor-projected cast shadow, clearly visible by default
  (regression-tested at 720p, feet at bottom included).
- XYZ stage light position (x left/right, y height in character
  heights, z front/behind) with align presets
  (front/behind/left/right/top/low/three-quarter): light behind
  casts toward camera blending into the base and floor, light in
  front casts away behind, side light casts opposite, low light
  = longer/softer. API `light_position`/`light_x|y|z`, CLI
  `--light-x/y/z/--light-align`; azimuth convention matches
  relight cast shadows.
- Stage alpha defaults to 1024: a job whose manifest records a
  512 alpha is upgraded per frame with BiRefNet quality (cached,
  progress in status/warnings, honest fallback to the job alpha
  when the model is unavailable). CLI `--alpha-quality 1024`.

## v0.255.0 — Blender + DaVinci parity + Fusion/Nuke layouts (WIP)

- Blender add-on Timeline Stacks (WIP): operators
  `amvfx.build_vse_stack` / `amvfx.build_compositor_stack` /
  `amvfx.list_timeline_library` reading `amvfx_timeline.json`
  from the job folder, a Timeline JSON path, or a library
  entry in `~/.amvfx/timelines` (panel lists entries with
  per-entry VSE/Comp build buttons; corrupt entries named).
  Pure plan functions `timeline_to_vse_plan` /
  `timeline_to_compositor_plan` (importable without bpy; the
  add-on now imports outside Blender for testing) map layers
  bottom-to-top with frame+1 conversion, 15 blend modes with
  named fallbacks (VSE divide -> ALPHA_OVER, compositor
  hard_light -> LINEAR_LIGHT, linear_dodge -> ADD), opacity,
  guide/disabled mute, start/in/duration trims. VSE builds a
  NEW scene `AMVFX_<name>_VSE` (never clobbers; _2/_3 sibling),
  channel per layer, movie/image-sequence/colour/adjustment
  strips, blend_type/blend_alpha, fps/resolution/frame range,
  and warns the sequencer overrides the compositor.
  Compositor builds a new scene with Image/MovieClip/RGB
  sources, AlphaOver/Mix merge chain in track order, guides
  muted/labelled and unwired, Viewer + output, Blender 5.x
  `compositing_node_group` vs <=4.5 `scene.node_tree` branch.
- DaVinci Resolve (WIP): `--timeline-json PATH` and
  `--library ID` (saved timelines in `~/.amvfx/timelines`)
  build the amvfx-timeline as a new Resolve timeline -- one
  track per layer, recordFrame + start/end source frames
  preserving splits/trims/duplicates, CompositeMode (all 15
  modes native, documented COMPOSITE_* order) + Opacity via
  SetProperty, guides/disabled on disabled tracks named as
  such, scene-cut markers. `--fusion` also builds a Fusion
  comp (Loaders per pass, Background for solid overlays,
  Merge chain with ApplyMode/Blend, Add via Normal + Alpha
  Gain 0, one undo group under Lock, MediaOut) on the topmost
  enabled item; `--fusion` with just a job folder synthesises
  the timeline from the job's passes. Pure
  `timeline_to_resolve_plan` / `fusion_comp_plan` dry-run
  outside Resolve. Honesty: Workspace > Scripts works in free
  Resolve; external scripting needs Resolve Studio with
  external scripting set to Local.
- Fusion/Nuke layouts: `host_layout` now writes real Merge
  chains -- fusion `.setting` (Loaders/Backgrounds, Merge
  ApplyMode + Blend, MediaOut, ActiveTool at chain end) and
  nuke `.nk` (Reads/Constants, Merge2 operation + mix, Viewer
  + Write), guides passthrough and labelled. When the job
  holds `amvfx_timeline.json` the chain follows its layers;
  otherwise source is base, relit merges over it, other
  passes are guides. Wired to CLI `python -m amvfx layouts
  JOB [-o OUT]` and desktop `POST /api/layouts`.
- Desktop file-route transfer (WIP): `POST
  /api/transfer/file {host, job_dir, timeline?}` for
  blender/resolve/fusion/nuke writes `amvfx_timeline.json`
  into the job folder (plus layouts for Fusion/Nuke) and
  returns written paths + instructions with `sent: false`
  always. Studio Export tab gains "Send to Blender (WIP)" /
  "Send to Resolve (WIP)" buttons showing paths/instructions.
- WIP boundary: Blender/Resolve/Fusion/Nuke builders are
  plan/mock-tested only; none has run inside the real host
  yet. Opacity keyframes and layer effects are named as not
  translated; gradient overlays approximate as solid colour;
  relight/light/effect layers are record/placeholder tracks.

## v0.254.0 — Transfer to AE + Library in AE (WIP send)

- CEP host timeline builder `amvfxBuildTimelineJson`: consumes
  an amvfx-timeline document, imports media deduped by file
  path (media must resolve inside the job folder; escaping
  layers skipped by name), builds one comp at the timeline
  fps/size/duration and stacks layers bottom-to-top with
  startTime/in/out from start/in/duration frames, so splits,
  cuts and duplicates survive as trimmed AE layers. All 15
  blend modes map to the BlendingMode enum (named Normal
  fallback), opacity incl. keyframes, guide/enabled,
  adjustment/effect layers (`adjustmentLayer=true` + probed
  built-in Gaussian Blur/Curves/Hue-Saturation/Exposure/Glow/
  Tint at AE defaults, AMVFX values named not translated),
  overlay solids/gradients approximated (solid + Ramp when
  probed, else a named solid), light layers via the existing
  relight rig builder, relight layers as record-only controls
  nulls, markers at scene cuts, one undo group, and a status
  naming every clamp/skip/approximation.
- CEP client: Library tab lists saved timelines from
  `~/.amvfx/timelines` (`AMVFX_USER_DIR` respected, corrupt
  entries named) with Import to AE per entry; Import tab
  "Build timeline comp" uses the job's `amvfx_timeline.json`
  when present, else the engine timeline build. Transfer
  status is the host's own created/skipped/notes report.
- ScriptUI panel: Library-lite (list the timelines folder,
  import the selected entry) using the same builder core
  mirrored verbatim; its relight record null has no control
  sliders (named in the status notes).
- Desktop send-to-AE (WIP): `amvfx/host_detect.py` detects
  installed AE years and running AE processes (tasklist/
  PowerShell/ps parsers), chooses the most recently started
  running AE else the latest installed year;
  `GET /api/hosts`, `POST /api/transfer/ae {timeline|job_dir}`
  writes a mailbox entry + generated standalone transfer
  script under `~/.amvfx/transfer/`, invokes `AfterFX -r`
  only when AE is already running, and claims sent only when
  the script's result file confirms the comp — otherwise an
  honest fallback with the script path and hand-run
  instructions. Studio Export tab: "Send to After Effects
  (WIP)" button + status.
- WIP boundary: the builder and the `AfterFX -r` send are
  syntax/contract-tested only; neither has run inside a real
  After Effects yet. The mailbox/fallback script and the CEP
  Library import are the dependable routes until verified on
  John's machine.

## v0.253.0 — Relight Studio UI overhaul (desktop)

- Fixed-height studio: the Relight section fills the viewport,
  panel max-width none, grid Looks 240 / centre preview flex /
  Tools 340 with each column scrolling internally, centre
  preview large, scopes collapsible — no endless page scroll.
  All existing rel-* ids/listeners are moved, never rebuilt.
- Tabbed Tools at the TOP of the tools column:
  Lights/Colour/Effects/Matte/Lens/Post/Export (stages re-tagged,
  default Lights, real tablist/tab/tabpanel + arrow keys),
  search filtering across tabs, collapsible groups with dirty
  badges. Render is persistent in the centre toolbar; Export
  holds format/custom-preset controls.
- Looks populated immediately: preset name cards (built-in +
  custom, colour chips, data-preset-id, active ring), previews
  button in the Looks header, empty-state + status in the
  column, previews auto-run once per job load, card/preview
  click applies to sliders + live preview (not a full render).
- Light list: relightLights seeded from defaults/preset, rows
  with eye/colour/name/kind/intensity, Add/Duplicate/Delete
  (canonical delete = disable), selected-light editor
  (Position/Colour/Beam: azimuth/elevation/intensity/colour/
  distance/radius/wrap/cone/kind), align left/centre/right/
  top/middle/bottom + mirror/distribute/snap-45, per-light
  drag handles on the preview (#rel-light-handle kept for key).
  sliderSettings() emits lights[]; extra tools stay dirty-only.
- Overlay layers UI (Effects tab): add gradient/solid/image
  (path), 15 blend modes, opacity/scale/x/y/rotation (+colours/
  gradient/angle), eye/duplicate/delete/reorder, wired into
  settings overlays[] for live preview and renders.
- AE-style timeline along the bottom (collapsible, ~200px):
  ruler + playhead bound to the player frame, tracks built via
  /api/timeline/build on job load (local source+relight
  fallback), layer bars with trim-edge drag, split at playhead
  (button + Ctrl+Shift+D), duplicate/delete/reorder up/down,
  per-layer blend/opacity/enabled/guide, inspector with
  effects/settings summary, keyframe diamonds for layer
  keyframes + light animation start/mid/end. Save to Library
  (POST /api/timelines/save) and Library load/delete in the
  studio. Render timeline posts the new async
  POST /api/timeline/render job (PNG sequence beside the job
  folder via engine render_timeline; honest save+note fallback
  if the route is unavailable).
- Pass-availability badges: depth/alpha/normal/basecolor/
  roughness/metallic/specular/AO-dependent controls are badged
  always and disabled only when the loaded job is known to lack
  the pass (manifest passes now returned by /api/job-frames,
  timeline layers as fallback; unknown = badge only).
- Tests: tests/test_relight_studio_ui.py (layout/tabs/looks/
  lights/overlays/timeline/library/pass-badge contract +
  timeline-render API job), test_mbl_relight_layout re-tagged
  deliberately, DOM behaviour verified in a jsdom harness,
  node --check app.js.

## v0.252.0 — timeline model + library + overlays (backend)

- `amvfx/timeline.py`: JSON timeline document
  (`kind=amvfx-timeline`, `schema=1`) — name/job_dir/fps/frames/
  width/height/scene_cuts/layers (bottom->top)/lights/ambient/
  relight_settings/warnings/missing. Layers carry
  id/name/kind (source|pass|relight|effect|overlay|light|
  adjustment)/media/pass/start_frame/in_frame/duration_frames/
  enabled/guide/blend (15-mode closed set)/opacity 0..100/
  effects/relight_settings/keyframes. `build_timeline` is
  manifest-exclusive (guide layer per claimed pass, source hero,
  relight layer; claimed-but-absent and unclaimed passes named
  in `missing`, stray folders never promoted).
  `validate_timeline` refuses bad kinds/blends/ranges/duplicate
  ids and layer media escaping the job folder.
  split/trim/duplicate/delete/reorder/add_overlay are pure
  (new timeline returned); split segments keep media sync and
  independent relight settings, so a split at a scene cut
  changes look exactly at the boundary. Keyframes interpolate
  numeric properties (opacity drives the composite).
- Compositing/render: `blend_frame` implements all 15 blend
  modes (+ top alpha, opacity); `composite_timeline` honours
  active range/in_frame/blend/opacity, effect+adjustment layers
  grade the stack with the named post-effect subset,
  overlay/light layers render their payloads.
  `render_timeline_frame`/`render_timeline` render from the
  job's passes through the relight engine per segment settings
  to a PNG sequence outside the job folder. CLI:
  `python -m amvfx timeline build JOB [-o file]
  [--settings|--preset]`, `timeline render TL.json -o OUT
  [--start/--end]`, `timeline validate TL.json`.
- Overlays in the relight engine: `RelightSettings.overlays`
  [{id, source image|gradient|solid, path, color/color2,
  gradient, angle, blend, opacity, scale, x, y, rotation,
  enabled}] composited after the post chain reusing
  `timeline.blend_frame` (no circular import); from_dict/to_dict
  with clamps + adjustment notes, unreadable images named in
  `derived`, empty list byte-identical.
- Library: `amvfx/timeline_library.py` saves/lists/loads/
  deletes entries in `<user_dir>/timelines/` (AMVFX_USER_DIR
  respected), atomic writes, corrupt entries named in the list
  report instead of failing it, metadata
  {id,name,saved_at,job_dir,frames,fps,layer_count}; same name
  for a different job gets a sibling id, never an overwrite.
- Desktop API (existing token/Host/Origin guard): GET
  /api/timelines, POST /api/timelines/save, GET
  /api/timelines/<id> (or ?id=), POST /api/timelines/delete,
  POST /api/timeline/build, POST /api/timeline/validate.
- Tests: tests/test_timeline_library.py (synthetic manifest
  job, edit ops, blend numerics for all modes, split-segment
  render, overlay blend/cleaning, library roundtrip + corrupt
  entry, traversal refusal, API routes, CLI).

## v0.251.0 — pass-aware relight effects (core)

Audit: `apply_post_chain` received only depth+alpha while
`relight_frame` discarded normal/NdotV/albedo/roughness/
metallic/F0/AO/specular/diffuse/shadow/rim, and the whole chain
ran before the alpha composite, so background/lens effects were
replaced by the raw plate. Full audit table:
`docs/PASS_AWARE_EFFECTS.md`.

- Components bundle: `apply_post_chain(..., components={depth,
  alpha, normal, ndv, albedo, roughness, metallic, f0, ao,
  specular, diffuse, shadow_amount, background, used, key/rim
  colour})` (same names as kwargs, back-compatible positional
  depth/alpha); caller passes everything it computed. Neutral
  settings byte-identical per stage.
- Split chain order: subject grade -> lineart -> alpha
  composite -> boundary (light wrap/edge glow) -> lens (depth
  blur, blur, diffusion, halation, glow, CA, vignette, grain),
  so background/lens effects and the god-rays background share
  survive `composite_alpha`.
- Pass interactions: multi-radius CoC depth blur by
  |depth−focal|; alpha-premultiplied depth-weighted blur/
  diffusion; halation/glow/highlights sourced from specular/
  F0/metallic with roughness radius; geometry outline (alpha
  silhouette + depth/normal discontinuity); dehaze ∝ (1−depth);
  exponential depth fog; radial CA ∝ defocus/depth edges;
  clarity/sharpen suppressed at discontinuities, boosted by
  normal variation; grain luminance+AO/shadow weighted;
  vignette subject protection via alpha/depth (new
  `vignette_protect_subject`, default 0.75, desktop slider);
  split toning by shadow/AO + specular; shadows_lift lifts
  cast shadow, not AO; posterize bands albedo luminance,
  preserving specular; light wrap background-only sample
  tinted by key colour, fresnel-gated; edge glow rim/key
  tinted, fresnel+F0 gated; gobo depth parallax; god rays
  alpha-occluded; shadow tint includes AO; lineart mask from
  basecolor (+ near-black plate ink). Global colour tools
  (temperature/tint/saturation/hue/gamma/lift/gain/whites/
  blacks/sepia/etc.) stay global by design — documented.
- Blur radii resolution-scaled by min(H,W) (identical look at
  256px short side instead of fixed pixels).
- Missing/derived passes fall back with per-effect notes in
  `notes`/`derived` (provenance via `used`), never silently.
- Tests: `tests/test_pass_aware_effects.py` proves
  pass-dependence per wired effect (same image, different
  pass -> different result), neutral identity, fallbacks,
  bundle/stage order, composite survival.

## v0.250.0 — afternoon small fix: preview players pause off-screen

Anchor bundle v0.249.0 landed minutes before this slot, so per
the multi-bundle rule this is research + a small fix, not a
colliding bundle (bundle #11 today EST):

- Desktop player: leaving Generate/Relight while a preview was
  playing no longer keeps it running unseen — Relight kept
  stepping frames and firing a live-relight engine render per
  frame indefinitely (Loop on by default), and a Generate video
  kept its audio playing where Space no longer targets it. Both
  players now pause on section leave and when the AMVFX window
  is hidden/minimised (Page Visibility), keep their place, and
  say so in the section status; Play resumes, no auto-resume.

## v0.249.0 — anchor bundle: today's new surfaces wired truthfully (core QA)

Audit of v0.242.0-v0.248.0 found controls that existed but did not
drive the engine; all fixed with tests (bundle #10 today EST):

- Desktop: Generate/preflight now send Format Options; the 63
  extra relight sliders actually build (dirty-tracked, so untouched
  defaults never enable the back light or override presets);
  preset clicks (built-in + custom) move every control and sync
  readouts; MBL tool-chain filtering works ([hidden] rule +
  per-control stages, aria-pressed); gobo/god-rays/shadow-tint
  live-wired with readouts; still-image format forcing on
  Browse/drop/restore (EXR allowed for stills, hint truthful);
  Format Options persist, cleared fields take defaults, only
  format-relevant fields sent; stage tools get backend-true
  ranges/readouts/invalidation/reset; EXR-only live-preview cache
  signature includes the EXR file; pass-tool/plate busy guards,
  picker repopulation, exact job folder named; plate/pass-tool
  API validates types (string booleans no longer invert).
- Output Module: hardware encoding probes the encoder (listed
  != usable), auto falls back to software naming why, explicit
  unavailable refused by name, per-encoder quality flags (never
  -crf to NVENC/QSV/VAAPI/AMF/VideoToolbox), VAAPI/QSV device +
  hwupload; keyframe_distance no longer drops CRF; skip_existing
  dimension-checked, counted, warned, and blocks verified-complete
  resume; cross-combination validation before generation
  (jpeg+16-bit/rgb_alpha, channels without alpha, HW+vp9/prores,
  video channels/depth, EXR channels/depth, max_bitrate outside
  VBR); EXR crop/resize applied; fingerprint scoped per mode and
  int-normalised; numeric holes closed (inf/huge/profile
  allowlists); transform alpha-shape + resize precedence checked;
  manifest starting_frame/resolution truthful.
- Relight: grain varies per frame (seeded by index), outline
  safe on 1px frames, hue shift float-exact (no uint8 steps),
  neutral post chain leaves exposure highlights unclipped,
  depth/alpha tools without their pass warn, --set
  alpha_bypass=true works (explicit composite_alpha wins, noted).
- Pass tools / plate / stage: originals can never be overwritten
  (out_dir inside job/pass refused before writing); unknown op /
  traversal creates nothing; params validated per op (no crashes,
  giant allocations, or NaN-black passes); corrupt frames raise
  naming indices instead of 0-frame success; stale frames pruned;
  plate shape mismatch named; stage scale/rotation warp about the
  centre (scale_x=2 widens, rotation reaches 180), per-option
  ranges (rotation/px/mix), shadow follows the transform;
  pass-tool --list needs no job; CLI errors clean, no tracebacks.
- Version pins re-pinned (stale bl_info tuple pins from the rapid
  v0.242-v0.248 bumps).

Checks: full pytest (see ROADMAP entry), node --check desktop +
CEP + ScriptUI (syntax only, not run in AE), app import OK.
GitHub still v0.240.1; v0.241.0-v0.249.0 queued locally for
John's push tap (union manifest refreshed, marketplace excluded).
On-machine retest (GPU/AE/Blender/Resolve) still owed.

## v0.248.0 — 45 stage tools (150-features bundle 3/3)

- Character Stage composite options (45): opacity, scale X/Y,
  rotation, flip, feather/erode/dilate alpha, outline, glow,
  shadow offset/blur/colour, contact radius, reflection
  opacity/blur/offset, colour/temperature/brightness/contrast/
  saturation plate matching, fog, depth blur, rim width/colour,
  light wrap, ambient occlusion, ground darkening, backdrop
  blur/dim/saturation, character colour/sharpen/blur, grain
  match, vignette, screen/multiply/overlay blend mixes.
  Desktop Stage tools panel, /api/stage stage_options, CLI
  --stage-options JSON. Unknown options refused.

## v0.247.0 — 45 pass tools (150-features bundle 2/3)

- amvfx/pass_tools.py: 45 operations on pass sequences (invert,
  levels, gamma, blur/sharpen/denoise, edge/emboss, threshold,
  posterize, dilate/erode/open/close, median/bilateral, CLAHE,
  equalize, normalize, flips/rotates/transpose, crop/pad/resize,
  grayscale/sepia/hue/saturation/brightness/contrast/temperature,
  vignette/grain/pixelate/solarize, channel swap/isolate,
  alpha-from-luma). Originals never overwritten; output folder
  + pass_tool.json provenance. Desktop picker, /api/pass-tool,
  CLI `python -m amvfx pass-tool JOB PASS OP [--list]`.

## v0.246.0 — 63 relight tools (150-features bundle 1/3)

- 35 new post-chain settings in the relight engine (saturation,
  vibrance, temperature/tint, highlights/shadows/whites/blacks,
  gamma/lift/gain, hue shift, split toning, vignette, grain,
  sharpen/blur, chromatic aberration, halation, diffusion,
  depth blur + focal depth, light wrap, edge glow, outline,
  posterize, duotone, sepia, bleach bypass, clarity, dehaze,
  teal-orange, cross process) — neutral defaults render
  byte-identical, all clamped/recorded like other settings.
- 28 engine controls that had no desktop UI now have sliders
  (fill/rim/back lights, key distance/radius/wrap, ambient,
  exposure, cel softness, normal/diffuse/roughness/metallic/AO,
  rim, depth levels, fog, line-art, glow threshold), all
  live-preview wired in the MBL tools grid.

## v0.245.0 — Magic-Bullet-Looks-style Relight layout

- Relight section redesigned (inspiration only, AMVFX identity):
  Looks browser left (preset previews on your clip), large
  centre preview with RGB histogram scope, Tools grid right,
  bottom tool chain Subject > Light > Matte > Lens > Camera >
  Post filtering the tools. Every existing control keeps its
  id/behaviour; themes, reduced motion and forced-colors
  honoured; collapses to one column on narrow windows.

## v0.244.0 — AE Output Module encoding (John 2026-12-20)

- One Format dropdown (PNG Sequence / Video / OpenEXR) in
  Generate + Relight; still/image-model input forces PNG
  Sequence with the reason shown and Video disabled.
- Format Options panel (AE Render Settings style): Channels
  RGB/Alpha/RGB+Alpha, Depth 8/16, Premultiplied/Straight,
  Resize W/H/% + lock aspect, Crop, JPEG quality, PNG
  compression, CBR/VBR/CRF + target/max bitrate, keyframe
  distance, codec profile/level, hardware encoding
  (NVENC/QSV/VideoToolbox/VAAPI/AMF/auto with honest fallback,
  explicit-unavailable refused), ProRes profile, starting
  frame #, skip existing frames, EXR depth/compression.
  Backend honours every control (output_module.validate_options
  + transform_frame, io_utils encode/save/EXR); fingerprint +
  manifest record them.
- Bottom checkbox in both sections: "Also export EXR with all
  passes" (Relight EXR carries relit + source + all passes).

## v0.243.0 — alpha bypass + character plate

- Relight whole scene: alpha_bypass setting (desktop toggle,
  CLI/API --set alpha_bypass=true) relights character AND
  background, ignoring alpha isolation; explicit
  composite_alpha still wins.
- Character plate export (amvfx/character_plate.py, CLI
  `python -m amvfx plate`, desktop button, /api/character-plate):
  alpha-isolated RGBA sequence with edge decontamination
  (straight or premultiplied) + passes bundle + plate.json;
  the folder is job-shaped so Stage/Relight/AE read it directly.

## v0.242.0 — preset-click fix + live preview speed (John 2026-12-20)

- Preset bug root cause: every preset render overwrites the same
  first-frame path and the renderer re-assigned the identical
  image URL, so the browser kept showing the first preset
  (Sunset through Golden Hour/Horror Red). Result URL is now
  cache-busted, status names the preset, and clicking a preset
  moves the sliders/light handle to that preset.
- Live preview: decoded passes are cached (mtime/size signature)
  and downscaled — 480px while dragging the key, 720px on
  release — instead of re-decoding and shading full-res per
  move. Synthetic 1080p all-passes job: ~13,000 ms/move before,
  ~470 ms cached at 560px after (noise passes, this VM).
  Debounce 120 ms -> 20 ms with in-flight coalescing kept.

## v0.241.0 — gobo shadows, god rays, shadow tint, Anime Window, Z-Stack

Clean-room response to the zlunyiko "Volumetric Relight" reel
(John, 2026-12-20; marketing preview, no independent benchmarks).

- Gobo shadows in the relight engine: procedural window
  blinds / foliage / caustics or a custom image, projected from
  the key light (dragging/keyframing the light moves/shears the
  pattern), with strength/angle/scale/softness. Desktop, CEP
  and ScriptUI controls + CLI --set; unreadable custom image is
  named in derived notes, never silently dropped.
- God rays: depth-aware volumetric shafts from the key light
  (near subject occludes, far background shows them), streaked
  through the gobo when one is on; strength/falloff controls
  on the same surfaces.
- Shadow tint: colour cast into cast/gobo shadow instead of
  neutral darkening, with strength control.
- Anime Window preset (blinds gobo + rays + cool shadow tint);
  preset previews still render on the user's own clip.
- Z-Stack: `python -m amvfx zstack JOB --layers 6` slices the
  plate into depth bands (soft edges, alpha-aware) as RGBA PNG
  sequences + zstack.json; CEP/ScriptUI button exports and
  builds an AE comp of 3D layers at band Z + camera. Blender's
  depth-layer stage relabelled Z-Stack (same band semantics).
- VRAM-mode labels (light ~2-4 GB / full ~6-8 GB class,
  estimated, not measured) in System Check verdicts and
  Suggest Settings.
- Research addendum (docs/RESEARCH_2026-12-19.md): RAFT
  BSD-3-Clause verified (anti-flicker candidate, not wired),
  DA3/Lotus licence traps re-verified, Cycles-via-Blender
  headless route assessed WIP - experimental, may not work yet
  (no Blender/GPU on the build VM; not shipped as a button).

## v0.240.1 — model discovery: Distill-Any-Depth, LoFT, SAM 3.1, ViGeo 1.1

- Four verified catalog candidates (none wired without a
  user-clip benchmark): Distill-Any-Depth Small ONNX
  (Apache-2.0, lite-depth rival to DA2 Small; community export,
  official weights noted), LoFT video depth + camera pose
  (Apache-2.0 tag, bundled DINOv3 encoder keeps it restricted),
  SAM 3.1 concept-promptable video masks (Meta SAM License,
  gated repo - Install names the accept-licence step), and
  ViGeo 1.1 video depth+normals (CC-BY-NC-4.0, listed so the
  non-commercial terms are seen before anyone reaches for it).
- The commercial-use classifier now reads the SAM License as
  restricted (commercial with use bans + same-terms
  redistribution) instead of unknown.
- Model licence manifest regenerated.

## v0.240.0 — forced-colors state, live reduced motion, icon restore

- Windows High Contrast / forced-colors support on desktop
  (incl. installer) and the AE CEP panel: gradient-only state
  (active nav/tab, customize toggles, progress fill) is restated
  in Highlight/HighlightText, cards/progress get CanvasText
  edges, decorative hero particles/artwork and the CEP panel
  background hide, disabled controls use GrayText, and accent
  swatches keep their real colours with a Highlight ring on the
  chosen one.
- Toggling OS reduced-motion while the app/panel is open now
  re-applies immediately (hero/background video pause or resume)
  instead of waiting for the next settings save; unsaved
  Customize edits are not clobbered.
- The updater's generated-icon restore list now includes
  apple-touch-icon.png, which an update deleted and the
  no-Pillow fallback restore never brought back.

## v0.239.0 — long work is a polled job, never a silent sync request

- Installer GUI applies updates as a polled async job with the
  engine's real percent/stage in the bar and log, instead of the
  synchronous route: the Electron shell kills a silent socket at
  120s (Node `request.setTimeout` is socket inactivity), so a
  download over two minutes reported "Install failed — nothing
  removed" while the engine kept applying, and a retry collided
  with the update in flight. If update state flips between the
  check and the job (published meanwhile / another window updated
  first), the installer now says what actually happened and
  offers Restart when it installed.
- Desktop "Install / repair FFmpeg" is a polled `ffmpeg-install`
  job with its own progress bar for the same reason (pip's own
  timeout is 600s). Non-cancellable (a half-installed environment
  is worse), conflicts with Generate/second install/update/
  cleanup in the engine guard; the legacy sync route keeps its
  409/502 shapes for API clients.
- Shell API timeout is route-aware for the remaining long
  synchronous routes (extension sync, Stage, Looks, live-relight
  frame, System Check, benchmark: 300s; legacy update-apply /
  ffmpeg-install: 900s); everything else keeps 120s so a hung
  engine still surfaces.

## v0.238.0 — DirectML/FP16 provider truth + Suggest trim sampling

- ONNX provider preference (`auto`/`cuda`/`directml`/`coreml`/`cpu`,
  desktop Generate control + persisted setting, `--onnx-provider`
  on generate/benchmark/system-check): a specific preference is
  tried first in ONNX session creation; when that provider is not
  in the installed onnxruntime build, the fallback chain runs and
  the reason names the preference, the available providers and what
  actually runs — in progress, preflight warnings, System Check
  (warn row even when another GPU provider runs) and the manifest.
  `device=cpu` overrides a GPU preference (named); preference `cpu`
  pins ONNX to CPU while Marigold/torch still follows Device.
- FP16 opt-in (`onnx_fp16` setting/checkbox, `--onnx-fp16`): CoreML
  gets its documented low-precision provider option
  (`AllowLowPrecisionAccumulationOnGPU=1`); CUDA/DirectML have no
  runtime FP16 switch for an FP32 graph, so the graph is converted
  to FP16 in memory (IO kept FP32, model file untouched) guarded —
  conversion or session failure retries FP32 on the same provider
  first, CPU stays FP32, and every downgrade names why in progress
  + manifest (`precision` / `precision_fallback_reason`). Graph
  optimisation (ORT_ENABLE_ALL) is recorded, not assumed. No
  speedup is claimed: the benchmark report now records provider +
  precision (requested and per-stage actual, markdown column
  included) so FP16 can be measured on the machine that runs it.
  Session cache is keyed by provider + FP16, so precision switches
  never reuse the wrong session; provider/FP16 are in the resume
  fingerprint when an ONNX stage runs.
- Suggest Settings sampling (audit #5 remainder): samples stay
  inside the job's trim range (`start_frame`/`end_frame`/
  `max_frames`, wired through preflight) instead of the whole
  clip; every seek is checked (set() result and landed position)
  and a window that did not land exactly is skipped and counted
  (`seek_failures`), never read from the wrong frames; windows are
  disjoint by construction (`sample_windows`), so short clips no
  longer double-count overlapping pairs. The suggestion names its
  `sample_range`, windows and pair count.
- Verified with fake provider lists/sessions and a real trimmed
  video seek on this GPU-less VM; real DirectML/CUDA/CoreML FP16
  execution still needs John's machine.

## v0.237.0 — Blender one-step Build Everything + Resolve timeline stack

- Research #20, Blender: the panel now opens with a Job Status
  header (picked job, passes present/missing judged
  manifest-exclusively, effective fps + frame count, EXR state)
  before anything is built, and **Build Everything** runs the
  whole static setup in one click — plate (passes), camera,
  ground, the five-light rig, both practical lamps, plus the
  multi-layer EXR compositor when the job carries one. An
  EXR-only job builds the compositor alone; a job with no
  loadable passes and no EXR builds nothing and says so.
  Animation (paths/arcs/fades) and the depth-layer stage stay on
  their own buttons — they replace or animate the static rig.
  It stops at the first failed step and names what was built
  (partial = WARNING, not a silent half-setup).
- Validation before destruction: `build_group` now loads every
  pass image before removing the previous `AMVFX_PBR` group, so
  a missing/broken job (or a load that raises) leaves the old
  plate untouched instead of deleting it and building nothing.
  Every builder operator runs through a try/report wrapper — a
  builder that raises reports ERROR and cancels instead of
  dumping a traceback into the panel. Status/plan/header helpers
  are bpy-free and unit-tested; real Blender execution still
  needs John's machine.
- Research #20, Resolve: opt-in timeline stack behind
  `--timeline` (or `AMVFX_RESOLVE_TIMELINE=1`, or
  `main(job, build_timeline=True)`); the default is unchanged
  bin import only, never rearranging a project. The stack
  creates a NEW timeline `AMVFX_<job>_passes` (name clashes get
  `_2`/`_3`, existing timelines are never edited) with every
  imported pass on its own video track, all aligned at the
  timeline start, source on the top track and guides below in
  canonical pass order. Whole clips are appended video-only (a
  source movie's audio never lands), track names are labelled,
  the manifest fps is set on the new timeline best-effort with a
  refusal named, and a pass with no imported clip is named with
  its track left empty instead of shifting the stack. The
  dry-run prints the stack plan; `timeline_stack_plan` is pure
  and tested without Resolve.

## v0.236.0 — Relight rig auto-build + read AE comp lights

- Research #13 (CEP + ScriptUI): Read comp lights scans the
  active comp's light layers (position/colour/intensity/type at
  the playhead) and converts them into AMVFX relight settings
  applied to the panel controls; Build rig creates labelled AE
  light layers (`AMVFX key`, …) plus the record-only controls
  null in the active comp from the current relight settings,
  replacing the previous AMVFX rig instead of stacking
  duplicates (hand-made lights untouched, one undo group).
- Mapping (defined once in `amvfx/relight.py`, mirrored in the
  JSX hosts): position relative to comp centre, half comp
  height = 1 plate unit, AE y-down/z-into-screen flipped to
  azimuth (0 front / 90 right / 180 back) + elevation +
  distance; AE intensity percent / 100; spot cone full angle
  <-> AMVFX half-angle, feather <-> cone softness, falloff
  radius <-> radius; parallel reads as point, ambient sets
  ambient colour/intensity, environment is skipped, rim builds
  as a point light with kind/wrap in its layer comment so the
  round trip restores it. Every approximation/clamp/skip is
  named in the panel status; a comp with no usable lights
  changes nothing and says so.
- Engine helpers `ae_lights_to_relight_settings` /
  `relight_settings_to_ae_lights` (pure, round-trip tested);
  CEP lights now keep distance/radius/wrap/cone through the
  sanitizer, remembered settings and render, and ambient
  colour is a real panel control. AE lights mirror the panel
  for AE 3D work — re-rendering still changes the AMVFX look.

## v0.235.0 — Split/rejoin scenes + temporal deflicker

- Split/Rejoin scenes (CEP panel + ScriptUI panel): Split
  Scenes reads the job manifest's `scene_cuts` and builds one
  comp per shot (`<base>_Scene01`, …), each holding every pass
  layer (source on top, guides below) copied from the pass comp
  and trimmed/shifted to that shot's frame range at comp time
  0, so scenes edit independently. Rejoin Scenes sequences the
  scene comps back to back into `<base>_Master` (newest split
  wins per scene number; a missing scene comp is named instead
  of silently shortening the master). The no-cuts guard runs
  before any import: a job with no scene cuts (or no manifest)
  creates nothing and says so by name.
- Temporal deflicker, opt-in and default off
  (`temporal_deflicker` setting, `--temporal-deflicker
  STRENGTH`, pipeline `temporal_deflicker=`): EMA smoothing
  strength 0–0.9 for the depth stage (lite normal/AO derived
  from the smoothed depth inherit it) and Marigold normals
  (renormalised to unit length). It resets at the recorded
  scene cuts — the cut frame is never blended with the
  previous shot — and held frames copy the previous output
  exactly instead of drifting. Recorded in the manifest
  (`temporal_deflicker` report: strength, applied, smoothed
  passes, reset/hold frames) and the resume fingerprint,
  canonicalised away where it can decide nothing (stills,
  source/alpha-only jobs, NormalCrafter-replaced normals).

## v0.234.0 — CEP batch queue + relight revert snapshots

- CEP batch queue (research #11): Generate is no longer one clip
  with a busy-reject. Add the current source or pick several
  files at once (new multi-select host picker); each queued job
  snapshots profile/speed/passes/auto-import (and the timeline
  trim for the current source) at add time, jobs run one at a
  time with per-job queued/running/done/failed/cancelled status
  (queued jobs removable, finished clearable), Cancel current
  kills the running engine job, a failure or cancel never stops
  the rest of the queue, clicking Generate while a job runs
  queues instead of rejecting, and a done/failed/cancelled
  summary lands when the queue drains (last done job opens in
  Relight Studio). The queue also waits out a non-queue engine
  job or the previous job's auto-import instead of rejecting.
- Relight revert snapshots: before a re-render publishes over
  the previous relit output, the engine snapshots that output
  plus `relight_settings.json` into
  `<job>/relight_snapshots/v<N>/` (sequence frames and/or
  `relit.<container>`, with `snapshot.json`; newest 10 kept,
  symlinks never followed, user notes in `relit/` untouched).
  A cancelled/failed render snapshots nothing; a snapshot
  failure aborts the publish with the previous render intact.
  The render record carries `previous_snapshot`. Revert via
  `python -m amvfx relight JOB --revert [--snapshot-version N]`
  (`--list-snapshots` lists them) or the CEP Relight Studio
  Revert button (enabled only when a snapshot exists, imports
  the restored look): the current look is snapshotted first, so
  reverting again redoes it — revert never destroys a render.
  Works across output modes (sequence <-> video) and restores a
  legacy no-settings state as no settings.

## v0.233.0 — Confirmed workspace cleanup + settings-in-output-name

- Workspace cleanup (the confirmed half of the workspace
  report): `python -m amvfx workspace-cleanup` and
  `POST /api/workspace-cleanup` delete ONLY stale incomplete
  downloads (finished blob already beside the `.incomplete`) and
  `.amvfx_export_*` staging orphans in known job/output folders,
  each older than the threshold (default 7 days,
  `--older-than-days` / `older_than_days`). Dry-run by default:
  candidates and bytes are listed and nothing is deleted until
  an explicit `--confirm` / `confirm: true` (a truthy string
  never authorises deletion). Active partial downloads are kept
  at any age (Repair can resume them), finished models and job
  folders are never touched, symlinked staging names are never
  followed, a staging folder whose newest file is young is a
  live export and is kept, and every candidate is re-validated
  immediately before deletion. Desktop: Updates tab button runs
  the dry run first and shows the exact listing in a confirm
  dialog; confirmed deletion runs as a registered job that
  conflicts with generate/model/update work.
- Settings-in-output-name, opt-in and default off
  (`settings_in_output_name` setting, desktop checkbox,
  `--settings-in-output-name`): the job folder carries the
  effective settings, e.g. `clip_amvfx_balanced_a512_d384`
  (speed profile + effective alpha/depth sizes after overrides),
  derived through `naming.safe_component` so long/illegal stems
  truncate/hash before the suffix. Applied before the collision
  policy (version picks `<suffixed>_2`), idempotent, shown in
  the preflight output preview and summary and the desktop Will
  run line, persisted only after validation + preflight accept,
  and recorded in the manifest (top-level + exports) and the
  resume fingerprint, so a suffixed job never resumes an
  unsuffixed one or a different variant.

## v0.232.0 — Keep-blinks + character-region hold detection

- Research #5/#6: held-frame detection was full-frame only, so
  blink-sized motion diluted under the profile budget (Ultra
  allows ~83 strongly-changed pixels at 1080p -- a 4x4 eye
  closing in a wide shot reused the previous pass and froze the
  blink). New `keep_blinks` setting, default ON (the safe side):
  the frame is also cut into 32px grid cells plus a half-offset
  grid (a blink straddling a cell boundary cannot split itself
  under the guard) and the worst cell must stay quiet -- at most
  ~2 strongly-changed pixels in any cell and a cell mean diff
  within 2x the profile threshold. Diffuse grain/compression
  noise spreads over every cell, so each profile keeps its grain
  tolerance; concentrated character motion breaks the hold.
  Explicitly off (`--no-keep-blinks`, untick in desktop) is the
  legacy full-frame-only behaviour, named as such in provenance.
- Threaded end to end: settings (strict bool, repaired to on),
  CLI generate + benchmark flags, desktop checkbox (restored,
  persisted after validation, in the Will run line and both
  generate/preflight payloads), effective settings, preflight
  summary, Suggest Settings (holds measured with the same guard
  the job will run; the recommendation carries `keep_blinks`
  and Apply sets it, even when the profile already matches),
  the benchmark hold mask, `hold_report.keep_blinks` in
  provenance/manifest, and the resume fingerprint (a blink-safe
  job never resumes a legacy one; canonicalised away at
  Quality's exact-only threshold where it decides nothing).

## v0.231.0 — Model licence manifest + opt-in diagnostics export

- Research #17: the model licence manifest now ships, generated
  from the catalog (`docs/MODEL_LICENCES.md` +
  `docs/models_licences.json`, regenerate with
  `python -m amvfx model-licences --write`): every catalog
  model's weights licence, commercial class (permissive /
  restricted / non-commercial / unknown) and wired state.
  Tests fail when either file is stale against the catalog, or
  when a wired model is non-commercial or unknown-licence, or
  restricted without an explicit acknowledgement. The two
  long-wired Marigold models are CreativeML Open RAIL++-M --
  restricted, not permissive -- and the manifest says so with
  the acknowledgement text; any new restricted model wired
  without that reviewed step fails the gate.
- Research #16: opt-in diagnostics export
  (`python -m amvfx diagnostics [--out FILE]`,
  POST /api/diagnostics, and a Download diagnostics button on
  the desktop Updates tab): one JSON bundle with version,
  system check, sanitized settings, recent job manifest
  summaries, the read-only host-extension sync report and the
  wired-model licence summary. Explicitly no footage or
  frames (job data is manifest metadata only; frame/preview/
  contact-sheet data is never read), paths reduced to
  basenames, secret-named keys dropped, URL queries stripped.
  Building it writes nothing and sends nothing; the host sync
  section is a status report, not a sync.

## v0.230.0 — AE import truth + relight controls honesty

- Host audit #4: AE sequence import (CEP host, ScriptUI panel and
  the CEP client's own scan) sorted lexicographically, so
  `frame_10000` came before `frame_9999`, and any `*.png` in a
  pass folder (contact sheet, preview, stray export) counted as
  a frame. Sequences are now `frame_<number>.<ext>` only, in
  natural numeric order.
- Manifest fps was `parseFloat`-trusted with no finite/cap check
  (a corrupt `1e9`/`Infinity`/`"24junk"` built a comp at that
  rate). It now mirrors `pipeline.manifest_fps`: finite numbers
  only, capped at 240, invalid candidates fall through
  `exports.fps` → `request.export_fps` → `manifest.fps`, and the
  import result/status names the fallback (or the cap) it used.
- Pass comps stacked every pass enabled with opaque AO/the EXR
  on top, opening on a data pass instead of the source. The
  source pass is now on top and enabled; every other pass sits
  below as a disabled guide layer. With no source pass, the most
  viewable pass present (basecolor, else EXR, else the first
  pass) is the enabled hero so the comp never opens blank.
- The relit layer landed at comp time 0 even when the source
  layer was trimmed to a later in-point, playing relit frame 0
  against the wrong source frames. It now aligns to the source
  layer's in-point when one is known, and says so.
- Host audit #7: the relight controls null's sliders drive
  nothing (no expression reads them; the frames are already
  rendered), but it was named like a live rig and the CEP host
  recorded only the key light. It is now labelled record-only
  in its name, every control, the panel buttons/hint and the
  import status, and records ALL lights — enabled, azimuth,
  elevation, intensity, colour and an x/y point derived from
  azimuth/elevation — plus the look. Re-render to change it.

## v0.229.0 — System Check truth + persist-after-validation

- System Check no longer reads any non-CPU ONNX provider as "GPU
  ok": the row names the provider AMVFX will actually choose
  (CUDA > DirectML > CoreML > CPU, the same selection Generate
  uses), and providers it does not select (OpenVINO, TensorRT, …)
  are named as present-but-not-selected with alpha/depth still on
  CPU. The torch/Marigold row names the device, VRAM, driver
  version and torch CUDA build — or, when no GPU is visible,
  whether the build or the driver is the blocker. GPU Python
  deps get their own row.
- Models are reported per pass (alpha 512, alpha 1024, depth,
  Marigold normals, Marigold IID with the passes each serves;
  missing vs partial named), and lite/gpu × Ultra/Speed/Balanced/
  Quality each get a verdict: ready, or needs X (model installed/
  repaired, GPU deps, a GPU visible to torch, an ONNX GPU
  provider, VRAM, disk room to install). Lite on CPU is ready;
  gpu silently falling back to CPU is not.
- `ok` is now true only when no row warns or errors, with an
  explicit `status` (ok/warn/error) the desktop and CEP UIs
  honour in their headline; the CLI prints the overall status
  and still exits nonzero on warnings. The disk row measures
  the app/install drive (`--app-dir`, defaulting to the package's
  install folder), never the caller's cwd.
- The CEP panel's Generate tab gains a System Check button: it
  runs the engine CLI (`system-check --json --app-dir <install>`)
  and renders the status headline, verdicts and every row. Exit
  1 (warnings exist) still parses as the report; only a missing/
  unparseable report is a failure.
- Desktop generate persists settings only after validation +
  preflight accept the job: a refused job (bad collision/resume/
  alpha_quality, preflight failure, …) no longer rewrites the
  standing defaults on its way out, and a lite→gpu coercion for
  GPU-only passes no longer overwrites the user's lite profile.
  The accepted choices now include device, alpha_quality,
  collision policy and resume (restored by the renderer but
  never written by generate before); `exr_companion` is strict
  (`"false"` no longer switches it on).

## v0.228.0 — Pass-monitor contact sheet + scene-cut list

- Research #10: every generate now publishes `contact_sheet.png`
  beside the passes — all requested passes × up to 3 keyframes
  (first/middle/last), labelled by pass and frame (scene-cut
  keyframes marked), built at publish from the actual per-frame
  pass arrays and staged so it lands atomically with the job it
  monitors. Missing passes render as named MISSING tiles,
  all-zero passes as EMPTY (all-zero), non-finite/wrong-shaped
  data as INVALID; the manifest `contact_sheet` report records
  file/path, keyframes, tiles and the missing/empty/invalid
  pass names. A sheet failure is a non-fatal warning (passes are
  already complete and verified) with the error in the report,
  and a previous job's stale sheet is cleaned at publish like
  every other managed file. The desktop Generate result and
  Recent jobs show the sheet (caption naming cuts and any
  missing/empty passes), the CEP Import tab shows it for the
  loaded job, Library cards note it, and the Gradio job note
  names its path.
- Research #12: hard scene cuts are detected once per generate
  (mean absolute frame difference > 0.30 — orders of magnitude
  above the ≤0.002 held-frame thresholds, so holds/motion never
  read as cuts) whatever passes were chosen; they used to exist
  only inside alpha temporal smoothing. The manifest records
  top-level `scene_cuts` [frame indices] plus a
  `scene_cut_report` (count, threshold, hold threshold, and
  whether alpha temporal smoothing actually applied and reset
  at exactly those frames — smoothing now takes the recorded
  cut list, so reset frames and manifest cuts cannot drift).
  Desktop result/history and CEP generate/Import/Library show
  the cut count and frames.

## v0.227.0 — CEP remembered settings + lifecycle

- Host audit #5/#6: the CEP panel persisted only the install
  folder, job folder and Customize — profile, speed, chosen
  passes, auto-import, Python path, source clip and the whole
  relight rig (preset/style/lights/look) reset on every restart.
  They now persist under one versioned, sanitized schema
  (`amvfxRememberedSettings`): unknown enum values fall back to
  defaults, look/light numbers clamp to their slider ranges,
  lights are rebuilt field by field (bounded count, unique safe
  names, hex colours), paths lose control characters, and a
  restored lite + GPU-only-passes pair is cohered to gpu (and
  re-saved) instead of silently switching later. A remembered
  source that no longer exists keeps its path visible without a
  broken-media preview. Every generate/relight control saves on
  edit (relight edits funnel through the existing custom/preset
  paths); Character Stage paths already persisted separately.
- `runEngine` now calls its callback exactly once on every exit
  path — busy, no Node, engine not found, and spawn throw used to
  return without calling it, hanging generate auto-import, preset
  previews, plugin detection and staging with no failure named.
  The live-preview child gained the missing `error` listener:
  a spawn failure (bad Python path) names the Python field fix
  and falls back to the source frame instead of freezing silently
  on the last preview (`error` + `close` settle once).
- Import has a busy guard for the whole flow (picker included):
  a double-click no longer runs the async host import twice and
  duplicates the comp; the import buttons disable while running
  and the guard clears on picker cancel, no-passes, host error
  and success.
- `scanPasses` is manifest-aware (host-layout parity): a declared
  sequence/video/EXR job counts only its declared format and
  passes, so stale frames/movies from an earlier export no longer
  light pass tags or pass the import gate; relit follows
  `relight_settings.json`'s declared mode/container; legacy jobs
  without a usable manifest still scan what's on disk. The pass
  tags now include `relit` and `exr`. Declared video files must
  be job-folder basenames and non-empty.
- The plugin report is stored with its detection timestamp: a
  fresh detection shows when it ran, and a report restored from a
  previous session (including pre-timestamp stored reports) is
  labelled saved/may-be-stale with the re-run fix named, instead
  of re-rendering as if freshly detected.

## v0.226.0 — Resolve import truth + CLI --version

- Host audit #12: the Resolve importer printed plan problems
  (declared passes missing/broken) as warnings but returned 0 —
  dry-run included — so a caller could chain on a hollow import.
  What can be imported still imports, but any problem, partial
  import, refused fps set, or unmatchable returned clip now exits
  nonzero with the failure named.
- Sequence/EXR fps is matched to ImportMedia's returned clips by
  each clip's own File Path, not zipped by position: a reordered
  return no longer sets the sequence rate on a movie while the
  sequence keeps Resolve's default. Already-in-bin clips get the
  rate re-set on re-run, so a failed first application is repaired
  instead of deduped past.
- Bin dedupe identity is case-sensitive with a sequence
  pattern-stem key (frame_0000.png = frame_[0000-0099].png =
  frame_%04d.png = frame_####.png, extension kept so a stale .jpg
  sequence never dedupes the declared .png one); movies key on
  their exact path. The bin is AMVFX_<job folder>_<path hash>, so
  same-named jobs from different parents no longer merge into one
  bin (pre-v0.226.0 AMVFX_<folder> bins are left untouched; the
  first run after upgrading imports into the new bin). The gap
  check counts missing frames arithmetically instead of
  materialising range(first, last), which hung on a sparse
  frame_100000000. Bin import only, deliberately: no timeline or
  Fusion graph is built, so running the script never rearranges a
  project.
- `python -m amvfx --version` works: cli.main checked the argv
  parameter (None from __main__) before resolving sys.argv, so
  --version fell through to argparse and exited 2 demanding
  input/-o. argv is resolved first, and the parser carries a real
  --version/-V action too.

## v0.225.0 — AE render-queue safety + ScriptUI quoting/resume/undo

- Host audit #2/#3: resolving a selected precomp called
  renderQueue.render() with the user's whole queue still queued
  (rendering/overwriting all of it) into a fixed temp name that
  was never deleted, so a failed render returned the previous
  comp's movie. Both AE hosts (CEP host + ScriptUI panel) now
  snapshot and unqueue the other queued items before adding
  theirs and re-queue them afterwards on every path (refusing
  while the queue is already rendering, and warning if a
  re-queue fails), render to a unique temp movie (deleted first
  if it somehow exists), and accept only a fresh, non-empty
  movie from a DONE item — a stopped/failed render's partial
  temp is discarded, not used. The selection note now warns on
  multi-select (only the first layer is used), effects/masks/
  transform on the selected layer itself (not included), and
  alpha flattening in the H.264 temp (Lossless/.mov: alpha only
  if the template outputs RGB+Alpha).
- Shell quoting is real quoting now: q() only stripped double
  quotes, so $(...) executed inside the double-quoted macOS
  command and %VAR% expanded inside the Windows one. POSIX
  paths are single-quoted ('\'' for an embedded quote); Windows
  paths close the quote and caret-escape %/" outside it
  ("C:\100"^%"\clip" is one argument), trailing backslashes are
  doubled, commands run under cmd /v:off with no outer quote
  wrapper, and the legacy host validates profile/passes instead
  of interpolating them unquoted.
- Generate success accepts an engine resume/cache hit: an
  identical re-run does not rewrite manifest.json, so the
  mtime-only check reported failure over a complete job. An
  unchanged manifest now counts only when it is a valid AMVFX
  manifest for exactly this job (input name/size/mtime, pass
  set, canonical profile, trim) and is reported as resumed; a
  stale other-job manifest still fails.
- ScriptUI undo groups close on throw (import passes, preset
  previews, relight controls, import relit) instead of leaking
  into the user's next edits, and relight preset picks sync
  every slider's edittext (programmatic slider.value does not
  fire onChanging, so the numbers stayed stale).

## v0.224.0 — Blender manifest-exclusive import + relit + fps

- Host audit #1: the Blender add-on was the last host still
  substituting stale other-mode output (AE/Resolve were fixed in
  v0.216.0). _pass_files no longer falls back to the format with
  the most frames when the declared format is missing, and
  _pass_movie no longer falls back to any container: a sequence
  job loads only its declared image format, a video job only its
  declared per-pass movie files (plain filenames in the job
  folder; traversal refused) or declared container, an EXR job no
  per-pass sequence/movie, and a declared format/container without
  a mode still excludes the other kind. The filesystem scan and
  the prefer-movies toggle (default on) are legacy/no-declared-mode
  only, so a sequence job never loads a stale movie. Only declared
  passes are attempted, and declared-but-missing passes are named
  in the build result (e.g. "alpha/ (jpg sequence)") instead of
  being silently replaced.
- The relit pass is importable: PASS_STYLE/build tuple include it,
  it follows relight_settings.json (declared sequence format or
  movie container only, missing declared relit named), and it
  lands on a new AMVFX_PBR group Relit output rather than being
  fed back through the Principled BSDF.
- Building the plate (and camera-from-plate / EXR compositor) sets
  the scene frame rate from the manifest's effective fps
  (exports.fps, else request export_fps, else manifest fps;
  sanitised and capped at 240, fractional rates preserved via
  fps/fps_base, e.g. 23.976 = 24/1.001) and the frame range to
  1..job frames. An undeclared fps leaves the scene rate alone.
- Add Multi-Layer EXR to Compositor no longer stacks orphan image
  nodes: repeat clicks replace the AMVFX_EXR_* nodes, wired to a
  Viewer and to a Composite output when the tree has none of the
  user's own (an existing Composite is never rewired/displaced).

## v0.223.0 — alpha passthrough (stills) + Suggest Apply

- New alpha_source setting (research queue #9; desktop Alpha
  source select, CLI --alpha-source, settings.json):
  auto|input|model|chroma. Stills decode with their embedded
  alpha (load_image_rgba, max-width applied to rgb+alpha
  together); auto passes a non-opaque embedded matte through as
  the alpha pass (no alpha model, no temporal smoothing, exact
  values), input forces that passthrough, model is the BiRefNet
  matte, chroma the classic key (green screen in the desktop;
  --key-color on the CLI). A fully opaque alpha channel is not
  a matte, so auto falls through to the model there, and a
  legacy chroma backend still wins under auto. Transparent
  pixels are neutral-filled (composite over mid-grey) before
  depth/alpha/intrinsics model stages so garbage RGB under the
  clear area invents no geometry; the source pass keeps the
  original RGB. Provenance and the manifest record
  alpha_source + alpha_source_effective (alpha_backend reads
  "input" for a passthrough job), and the resume fingerprint
  records the effective source, so switching source regenerates
  instead of resuming. Explicit input on video (decode drops
  embedded alpha) or on a still with no alpha channel is
  refused in preflight/generate with the fix named, never
  silently substituted with a model matte. Desktop generate
  skips the BiRefNet install for passthrough/chroma alpha.
- Suggest Settings Apply (research queue #4): the preflight
  suggestion is structured {speed_profile, reason, hold_ratio}
  (mirrored top-level by POST /api/preflight) and the desktop
  shows an "Apply suggested profile" button naming the profile
  and held-frame percentage. It never auto-applies: only the
  click sets the speed-profile control (syncing the alpha
  checkbox + Will run line), saves the Generate settings, and
  re-probes the clip. A manual profile pick, a new input, or a
  probe error clears the pending suggestion; when the suggested
  profile is already selected the status line says so and no
  button shows.

## v0.222.0 — benchmark harness + workspace report

- Benchmark harness (research queue #2): `python -m amvfx
  benchmark` generates a fixed synthetic clip (12 frames, 320x180,
  7 held / 5 moving poses) in a temp folder and runs the lite
  stages -- held-frame detection, depth, alpha (incl. temporal
  smoothing), derived normal/AO, PNG export -- reporting per-stage
  seconds/sec-per-frame/fps, computed vs held-skipped frames, the
  effective settings, the ONNX provider and hardware as markdown
  (default), JSON (`--json`), or both files (`--out-md` /
  `--out-json`). Real BiRefNet / Depth Anything stages run ONLY
  from already-cached weights (backends gained local_files_only;
  the benchmark never downloads); absent models fall back to
  chroma-key / luminance-derived stand-ins and the report is
  labelled "uncalibrated/no model" so derived fps is never quoted
  as model speed. Desktop: POST /api/benchmark (bounded,
  synchronous, returns the report + markdown).
- Workspace report (research queue #15, report half):
  `python -m amvfx workspace-report` and GET
  /api/workspace-report list the model cache total and by model
  (whole folder, snapshot/blob deduped, non-catalog cache folders
  named), stale vs active incomplete downloads with age/size,
  orphaned .amvfx_export_* staging folders (age/size/files) in
  known job/output folders (history outputs, last job folder, app
  folder, --dir extras, one level down), and history jobs missing
  or partial on disk. Read-only: nothing is deleted -- cleanup is
  a later bundle. System Check gains Model cache + Workspace rows
  and carries the full report.

## v0.221.0 — held-frame report + depth truth

- Held-frame reuse is no longer dropped: every manifest carries
  hold_report {count, frames, ratio, threshold,
  per_stage_skipped} (zeroed when nothing held), the desktop
  result/status line and Recent jobs name it, and history entries
  record it (older entries backfill from the manifest). Before,
  the count lived only in provenance strings the manifest
  filtered out.
- Depth convention is stated: manifest depth_convention
  "white-near (1=near)" by default, depth provenance names it,
  and the depth progress label now carries the inference size
  (e.g. "Depth Anything V2 Small 384").
- New depth_polarity setting (desktop Depth polarity select,
  CLI --depth-polarity, settings.json): near-white (default,
  1 = near) or near-black (0 = near) for hosts expecting that.
  It flips ONLY the exported depth pass (sequence/video/EXR);
  internal depth stays 1 = near, so normal/AO derivation and
  relight are unchanged — relight/stage flip a near-black job's
  depth back on read via the manifest. The resume fingerprint
  includes polarity when a depth pass is requested.

## v0.220.0 — effective-settings truth

- Quality -> Balanced no longer runs alpha 1024 under a 512 label:
  the legacy alpha checkbox syncs for ALL speed profiles (and on
  Alpha size change; an explicit size wins either way), and a live
  "Will run: alpha X · depth Y · steps Z · encode P" line under the
  speed controls shows the effective settings, naming any ignored
  override (checked box under Ultra/Speed, or a box disagreeing
  with an explicit Alpha size). Manually re-checking under
  Balanced still forces 1024 — now visibly.
- Preflight returns effective_settings {speed_profile, alpha_size,
  depth_size, marigold_steps, encode_preset, hold_threshold,
  max_width_cap, ignored_overrides} (desktop /api/preflight mirrors
  it top-level; generate result carries it too), the preflight
  summary line names will-run alpha/depth/steps, and an ignored
  override is a named warning. Pipeline/desktop preflight now
  receive alpha_quality/encode_preset (and pipeline its speed
  fields) instead of defaulting to balanced/512.
- Renderer probe payload now equals the Generate payload for the
  speed fields, and changing any speed control re-probes, so
  Suggested/preflight/estimates stop describing the previous
  settings; the probe's effective_settings overwrites the
  client-mirror Will run line.
- Time estimates use the effective alpha (legacy-forced 1024 was
  under-quoted ~4x) for the chosen profile and pure-profile
  values for the others — user overrides no longer flatten the
  profile comparison.

## v0.219.0 — AE sync Errno 13 root fix + simulation audit + research

- Host sync (John photo 2026-12-19): the per-user AE panel
  fallback ran only once, so with multiple AE versions the later
  installs kept a raw "[Errno 13] Permission denied" row beside
  per-user "current" rows; the per-user folder for a newer AE
  year was never derived when an older year's existed. Now every
  detected AE install falls back to its own year's per-user copy,
  rows are version-labelled (Blender x4 identical rows gone),
  identical rows deduped, installer mirrors the fix.
- Human-input simulation audit fixes: relight preset+settings
  merges instead of silently discarding the preset while
  recording its name; preflight rejects speed/alpha/encode
  values Generate rejects; settings alpha/depth size enum-snapped;
  cold /api/status no longer imports torch/diffusers (~15s);
  ScriptUI relight presets match engine (back light, Horror fill,
  distances); unknown preset error ungarbled, warnings deduped;
  system-check --help/unknown flags, amvfx --version; typed ~/
  source works in both AE panels; job-kind/extension-id validated.
- docs/RESEARCH_2026-12-19.md: EZFrames, Laminar Labs, aescripts,
  Beeble and wider landscape, prioritised queue for today's loop.

## v0.218.0 — anchor installer/resume/desktop/AE truth

- Installer: the frozen (PyInstaller) installer bundled every
  top-level payload file one directory too deep
  (`_MEIPASS/app.py/app.py`, `VERSION/VERSION`, ...) because
  `--add-data` DEST is a directory — offline installs copied
  directories named `app.py`/`requirements.txt` and failed.
  Files now bundle at the top level, and a missing payload item
  fails the build instead of shipping silently. Installing into
  an unrelated folder that merely contains an `app.py` no longer
  bypasses the non-AMVFX-folder refusal (strong install marker:
  version-like `VERSION` + `amvfx/__init__.py` + `app.py`);
  targets containing or inside the payload folder are refused;
  a partial payload (missing/wrong-type core item) refuses
  before touching the target; the swap now goes through a
  backup dir with rollback, like the updater. The updater's
  core check is type-aware too (a zip with `app.py/` as a
  directory no longer swaps in).
- Generate resume: the request fingerprint now records the
  held-frame reuse threshold (Quality exact-only vs Balanced
  tolerance produced different passes but resumed as
  "identical"), and pass movies are decode-probed (decodable,
  dimensions, frame count) before a resume hit — a corrupt
  `source.mp4` no longer resumes as verified-complete. Old
  manifests regenerate once under the new fingerprint.
- Desktop: if the engine dies mid-response, `api()` now rejects
  instead of hanging forever (job polling stuck, and one hung
  settings save poisoned every later save).
- Custom presets/looks: a corrupt `custom_presets.json` /
  `custom_looks.json` is named in status warnings and backed up
  to `.bak` before the next save replaces it, instead of being
  silently destroyed.
- After Effects: the ScriptUI panel's macOS defaults
  (`~/AMVFX`, quoted tilde never expands) now resolve to the
  real home folder, any typed `~/...` path expands too, and
  Import/Relight with an empty Source field alerts instead of
  throwing. CEP light-handle drag is relative: the default
  rim/back lights at 180° no longer snap to the front on the
  first drag pixel, and back-half azimuths are reachable.
- DaVinci Resolve + Fusion/Nuke: a partial/invalid
  `relight_settings.json` (no valid `output_mode`) is treated as
  legacy and the relit on disk is imported, instead of silently
  vanishing.

## v0.217.0 — morning model discovery (alpha)

- Two alpha candidates join the Models library, both unwired
  until benchmarked on a user clip: BEN3 (multi-hypothesis
  image+video background removal; the open checkpoint is the
  generator only — the proprietary fusion stage behind the
  headline numbers is not included — and its bundled DINOv3
  encoder makes it restricted, not plain MIT) and PixelMatte
  (Apache-2.0 trimap matting in one pixel-space pass, the
  soft-edge refinement slot without ViTMatte's non-commercial
  training-data caveat; two large checkpoints, needs a trimap).
- Licence truth: the DINOv3 License and the LTX-2.x Community
  License now classify as restricted (commercial use with
  conditions) instead of plain-permissive or unknown, and
  Hugging Face house licences declared as `license: other`
  plus a `license_name` now surface that name in discovery and
  install verification instead of reading as unknown.
- Recorded in MODELS.md and not listed: BiRefNet-V2 (only
  benchmark checkpoints released, no general/matting weights
  yet), LTX-2.5 Alpha Gen (gated 22B-base LoRA, revenue-capped
  licence, H100-class), MultiMatte (Apache tag on merged SAM 3
  weights cannot override the base terms).

## v0.216.0 — evening AE import/icon truth

- After Effects import (CEP panel and ScriptUI panel) now honours
  the job manifest exclusively: a sequence job imports only the
  declared image format, a video job only the declared per-pass
  movie, and an EXR job only the multi-layer EXR — stale frames,
  movies or an old `exr/` folder from an earlier export in another
  mode no longer substitute for this job. Only declared passes are
  imported, and any declared pass missing on disk is named in the
  result instead of a silent partial comp. Legacy jobs without a
  manifest still import by filesystem scan.
- Relit import follows `relight_settings.json`: the declared
  sequence format or movie container is the only output imported,
  a stale other-mode render is never substituted, and a missing
  declared output is named in the error. The ScriptUI status also
  names the relit movie instead of "0 frame(s)".
- The CEP panel page now carries the AMVFX icon as its favicon and
  a theme-color matching the desktop app.

## v0.215.0 — afternoon shell/player/installer truth

- Launching the installer shortcut while AMVFX was already
  running now actually opens the installer: the single-instance
  handler dropped the second launch's `--installer` argument and
  just focused the main window. A plain relaunch with all windows
  closed (macOS) also brings the app back instead of doing
  nothing, and boot is single-flight so overlapping relaunches
  cannot open two windows.
- Clicking the auto-update notification brings AMVFX forward and
  lands on the Updates tab (where the countdown can be cancelled)
  instead of doing nothing.
- A saved window size larger than every connected display
  combined is clamped to the displays' union, so its resize
  edges cannot sit permanently off-screen; spanning two monitors
  still works.
- Preview player state now comes from the media element itself:
  an external pause (media keys, OS interruption) no longer
  leaves the button showing "playing" over a stopped clip, the
  play button announces Play/Pause state, and Mute in a frame
  sequence explains sequences have no audio instead of silently
  muting the next video clip. A relight preview image that fails
  to load hides and says how to re-render it.
- The installer GUI disables Restart while a check/install is
  running, so it cannot relaunch the app mid-update; the
  progress bar announces percent to assistive tech.

## v0.214.0 — anchor colour/Blender-env/Resolve/installer/CLI/label truth

- Exported pass/relit movies now actually carry their BT.709
  colour tags. The encoder was passed `-color_primaries` /
  `-color_trc` as output options, but those never reached the
  file (ffprobe: primaries/transfer "unknown" on H.264/H.265/
  ProRes/VP9; only matrix+range landed), so After Effects /
  Resolve colour management had to guess; the legacy MP4 path
  had no tags at all. The filter chain now stamps the frames
  (`scale` BT.709 matrix/limited range + `setparams`
  primaries/transfer/matrix/range) for every codec/container,
  verified by ffprobe reads in tests, not just argv. Pixels are
  unchanged BT.709 limited-range values.
- Blender detection honours Blender's own environment overrides:
  `BLENDER_USER_RESOURCES` (replaces the user directory),
  `BLENDER_USER_SCRIPTS` and `BLENDER_USER_EXTENSIONS` (finer
  overrides win). A portable/studio/dev Blender relocated this
  way previously read as "no Blender detected" and the add-on
  never synced to the folder Blender actually reads. Since the
  version is not in those paths, both the legacy
  `scripts/addons` copy and the Extensions-layout copy are
  installed/kept current; whichever layout the running Blender
  reads is the one that appears.
- The DaVinci Resolve importer called `pool.GetSubFolderList(root)`,
  a method MediaPool does not have (it is a no-argument Folder
  method in Blackmagic's API doc) — importing into a real Resolve
  project crashed before importing anything; the test stubs had
  encoded the same wrong API. Fixed to `root.GetSubFolderList()`
  with documented-API stubs.
- The installer refuses a non-AMVFX target folder that already
  contains payload-named folders (`desktop/`, `docs/`,
  `examples/`, …): installing there used to delete the user's
  own same-named folders. It names the conflicts and changes
  nothing; empty/new folders and existing installs still work.
- `amvfx relight` progress goes to stderr (stdout is the JSON
  record alone, so `| jq` parses — generate already did this),
  and runtime/IO failures are one clean `error:` line with exit
  1 instead of a traceback.
- Every desktop and AE CEP panel control now has a programmatic
  label: visual `<label>` text was not associated with its
  control (no `for=`), so clicking a label did not focus the
  field and assistive tech got no name; placeholder-only and
  hidden file inputs, plus the CEP frame steppers, gained
  `aria-label`s. Test-enforced for both surfaces.

## v0.213.0 — model discovery: Marigold V2 + Comfy Tatami (first real AO candidate)

- Models library gains two Apache-2.0 candidates, both unwired
  until benchmarked on your own clip/texture: **Marigold V2**
  (depth + normals + albedo LoRAs — a permissive successor to
  the wired Marigold v1.1 RAIL models, but LoRA-only, needs the
  20B Qwen-Image-Edit-2509 base fetched separately and ~17 GB
  VRAM at 1024px) and **Comfy Tatami** (five texture-to-PBR
  LoRAs including ambient occlusion — the first catalogued
  model that predicts a real AO map; flat-texture input, no
  metallic map, also needs the Qwen base + Marigold V2 files).
  Neither is install-and-run yet, and their entries say so.
- Licence classifier: the Qwen Research License Agreement
  (Qwen-Image-2.1 class, non-commercial research only) now
  classifies non-commercial instead of "unknown" — kept
  distinct from the Apache-2.0 Qwen-Image-Edit base above.
- MODELS.md records the rest of the sweep: SuperMat (no weights
  licence stated + SD2.1 base — not listed), ShadeNet
  (Apache-tagged but Flickr8k/Marigold-label provenance unclear
  — lead only), Albedo LBM and PIXLRelight/UniRelight
  (non-commercial — not used).

## v0.212.0 — evening hero/Blender/packaging truth: crisp hero, found Blender, clean zips

- The Home hero particle canvas is now device-pixel-ratio aware:
  its bitmap was CSS-sized, so on 150%/200% scaled displays (most
  Windows laptops, every Retina Mac) the browser upscaled it and
  the particles rendered as soft blobs. It now renders at display
  density (capped at 2x), re-sizes when the window moves to a
  differently-scaled monitor, and no longer forces a style recalc
  every frame to read the accent colours.
- Linux Blender detection honours `$XDG_CONFIG_HOME` (Blender's
  manual: the user folder moves with it) — a relocated config home
  previously read as "no Blender detected" and the add-on never
  synced. The Blender version is now read from the folder directly
  above `scripts/addons`; a dotted username or parent folder
  (e.g. `john.2026`) used to parse as the Blender version and send
  a legacy install to the extensions layout that Blender never
  looks in.
- The CEP and Blender zip builders exclude interrupted-write
  `*.tmp`/OS junk, write atomically (a half-written zip no longer
  looks installable), and the CEP build now fails loudly if the
  panel icons its manifest references have not been generated,
  instead of shipping a generic-icon panel.
- Desktop accent swatches have accessible names, not just tooltips.

## v0.211.0 — desktop window/player/installer truth: your layout sticks, playback keeps time

- The desktop and installer windows now remember their size,
  position and maximized state across launches (saved in
  `~/.amvfx`, preserved across updates). If the monitor they were
  on is gone, the window recentres instead of opening off-screen.
- Sequence playback in the preview player is deadline-based:
  it used to count timer ticks, so frame-loading latency stacked
  up and 24 fps (especially 2x/4x) played slower than labelled,
  drifting further the longer it ran. It now shows the frame due
  by wall clock, skipping stale frames to catch up; scrubbing
  while playing re-anchors instead of snapping back.
- Holding Space/M/L/F no longer flip-flops play/mute/loop/
  fullscreen via key auto-repeat — toggles fire once per press
  (holding an arrow still scrubs frames).
- The installer shows elapsed time while it works instead of
  sitting at a milestone percent under the previous run's
  status line; a successful update check now sets the status
  line too.

## v0.210.0 — import/update/stage/relight truth: no more silent wipes, gutted updates, dark fringes

- Settings import no longer resets your preferences when the
  file has no settings section (a presets-only backup) or is
  the wrong file entirely — picking a single-preset export in
  the settings-import dialog used to wipe every preference to
  defaults while reporting success. Wrong files are now refused
  with the fix named, nothing changed.
- A settings.json re-saved by Windows Notepad as "Unicode"
  (UTF-16) now loads normally. Before, it read as corrupt,
  defaults loaded, and the next save destroyed the real file
  without the promised .bak backup. Custom presets/looks and
  extension manifests get the same encoding-tolerant load, and
  a hand-edited extension manifest with a bad id is skipped
  instead of breaking the Extensions tab.
- Update safety: an incomplete update archive (truncated or
  wrong download that is still a valid zip) is now refused
  before touching the install. Before, only VERSION + amvfx/
  were checked and every other payload folder missing from the
  archive was deleted from your install — app.py, desktop/,
  AE/ and all — while reporting "Updated". Payload items absent
  from a valid archive now keep their installed copy, named in
  the update log.
- Character Stage: placed characters no longer get a dark
  fringe. Resizing treated colour and alpha separately, so the
  black stored under transparent pixels bled into the edge;
  placement (and CLI --stretch) now resizes premultiplied.
  Depth re-placement stays un-premultiplied, as depth is data.
- Specular pass consistency: F0 is now mixed in linear space
  and stored sRGB-encoded, so a job renders the same with or
  without its specular pass. Before, the stored dielectric F0
  (0.04) linearized to 0.003 on read — specular highlights
  ~13x too weak on jobs with the pass, and metal tint too
  strong on jobs deriving it. New jobs are correct both ways;
  old jobs keep their previous explicit-pass look.
- A non-executable ffmpeg (exec bit lost unzipping on
  Linux/macOS) is no longer accepted and then crashing encode
  with a raw PermissionError; it is skipped during resolution
  and any launch failure reports the honest "could not be
  launched" error with the fix.

## v0.209.0 — model discovery: TIPSv2 depth+normals catalogued, licence truth

- Models library gains TIPSv2 L/14 DPT (Google, Apache-2.0):
  depth and surface normals in one forward pass, listed for
  evaluation but not wired into Generate. Its depth/normal
  heads were trained on indoor NYU Depth V2 only, so it has to
  beat the current depth + normals on a real clip before it
  earns a place in the pipeline; the library entry also warns
  that the download is the prediction heads only and the
  backbone is fetched separately on first run.
- Licence check: the NVIDIA Source Code License (research or
  evaluation only, despite the neutral name) now classifies
  as non-commercial in discovery instead of "unknown" — and
  stays distinct from the commercially usable NVIDIA Open
  Model License. The non-commercial spellings behind PINE,
  TransNormal-2 and HyDen normals are pinned by tests too;
  all three are recorded in MODELS.md as not used.

## v0.208.0 — readable accent labels, CEP keyboard focus, Resolve version stamp, real touch icon

- Primary buttons and the active nav item put white text on the
  accent gradient: on the Mono theme that was white-on-white
  (1.11:1 contrast), and Neon/Sakura/Forest/Sunset were all hard
  to read. The label colour is now picked automatically (dark ink
  or white, whichever reads better on both gradient colours) for
  every theme and custom accent pair — desktop app and installer.
  The green "on" pill follows your second accent the same way.
- After Effects CEP panel: keyboard focus is now visible on
  buttons, inputs, selects and chips (only the accent swatches
  showed a focus ring before).
- DaVinci Resolve script now stamps its version in its output
  ("AMVFX Resolve v0.208.0: imported …"), so a stale copy sitting
  in Resolve's Scripts folder is identifiable at a glance.
- The apple-touch icon is a real 180×180 icon generated with the
  rest of the icon set (it pointed at the 64px favicon, which
  upscaled to mush), and the app/installer/site pages declare the
  dark theme colour for browser chrome.

## v0.207.0 — desktop shell, installer and countdown truth

- The desktop window can no longer be navigated away from the
  app: dropping a clip anywhere except the Generate player used
  to replace the whole UI with that file. Navigation is limited
  to AMVFX's own pages, links open in your browser, and file
  dialogs now attach to the window that asked for them.
- Auto-update countdown: if a Generate/relight/model job is
  running when the countdown ends, the update now waits and
  applies when the job finishes instead of failing and being
  forgotten until the next check. In installer mode the
  notification no longer promises an auto-update nobody would
  have applied.
- Installer: if your saved settings can't be read, the
  auto-update tick is disabled and your saved preference is left
  untouched (it used to be overwritten by a guess). After a
  successful update there's a Restart AMVFX now button.
- Preview player: a missing/corrupt sequence frame is named
  ("frame 12 of 240 could not load…") and playback pauses,
  instead of a silent broken image; loading a sequence fully
  unloads the previous video.

## v0.206.1 — held-frame truth: small motion no longer freezes, Suggest measures real holds

- Held-frame reuse (v0.205.0) compared a sparse signature — every
  8th pixel, channels averaged — so a frame whose only change was
  a small region between grid points (a moving mouth) or a colour
  swap at equal channel mean counted as "held" and its passes
  froze. Detection is now full-frame and per-channel: mean
  difference under the profile threshold AND almost no genuinely
  changed pixels, compared against the last non-held frame so
  slow drift cannot chain holds. Quality stays pixel-exact only.
- A chroma held frame's source pass is now that frame despilled,
  not the previous frame's despill copied over it.
- Suggest Settings sampled frames spaced across the clip and
  diffed those, so a clip animated on twos measured 0% held
  frames. It now reads short consecutive windows across the clip
  and only diffs neighbours, on small downscaled signatures
  (32 full-res float frames of a 4K clip pinned gigabytes in
  preflight). Suggestions are video-only now (a still has no
  holds), and the measured hold ratio feeds the preflight time
  estimates, since held frames skip the model stages.
- System Check: the RAM row no longer vanishes on macOS, the
  torch-missing warning names what to do, and the disk row says
  it measured the app drive.

## v0.206.0 — model discovery (basecolor/roughness/metallic): Material Anything catalogued, licence classifier hardened

- Material Anything estimator (`xanderhuang/material_estimator`)
  added to the Models library, unwired: albedo + roughness +
  metallic + bump per view, Apache-2.0-tagged weights/repo but an
  SD2.1 backbone, so it carries the RAIL caveat and classifies
  restricted. It needs a normal map + confidence mask + prompt
  per view and was trained on rendered objects, so it only
  displaces Marigold IID after a benchmark on your own clip.
- Licence classifier: NVIDIA Open Model License, Stability AI
  Community License and CC-BY-SA now classify restricted (were
  unknown / plain yes); HF's `openrail++` tag pinned restricted.
- MODELS.md verdicts: DualMat (no permissive weights release),
  IntrinsicAnything (posed multi-view optimisation, not a pass
  model), a brand-new third-party Marigold IID ONNX export (lead
  to verify, not catalogued), DiffusionRenderer licence/VRAM
  figures corrected.

## v0.205.0 — EZFrames benchmark: held frames, Suggest Settings, System Check

- Held-frame reuse in EVERY speed profile (was Ultra only): anime
  holds one drawing 2-3 frames, and a held frame's pass is
  identical by construction. Quality reuses pixel-exact holds
  only (zero quality loss); Balanced/Speed/Ultra allow a tiny
  grain/compression tolerance. Mask computed once per job, shared
  by all stages, provenance-recorded (`hold_frames`,
  `hold_frame_reuse`).
- Suggest Settings: preflight samples the clip, measures the
  held-frame ratio, and recommends a speed profile with the
  reason named in the Generate status line (hold-heavy clips can
  afford Quality; long CPU jobs get Ultra).
- System Check (Updates tab, `/api/system-check`, CLI
  `python -m amvfx system-check`): GPU providers, torch/CUDA +
  VRAM, RAM, disk, FFmpeg -- each non-ok row names the fix.

## v0.204.0 — profile/pass coherence + speed honoured + Ultra Fast

- AE CEP + ScriptUI panels default to the gpu profile (all passes
  default on) and auto-switch lite -> gpu with a visible note when
  GPU-only passes (basecolor/roughness/metallic/specular) are
  chosen; desktop API does the same. CLI error now names
  `--profile gpu`. Fixes John's exit-2 panel error.
- Fastest setting honoured: Speed/Ultra profiles beat a stale
  persisted alpha-quality checkbox (was silently forcing BiRefNet
  1024); desktop profile change no longer force-checks it, speed
  profile syncs it. Explicit alpha size still wins.
- New Ultra Fast profile (desktop/CLI/CEP/ScriptUI): alpha 512,
  depth 196, Marigold 1 step, ultrafast encode, near-duplicate
  frames reuse the previous pass (provenance-recorded), 1280px
  processing-width cap unless max width set. ORT graph
  optimisation pinned to ENABLE_ALL.

Every version from the original release to the latest. The app shows the newest entry under Updates > Latest Update and the full archive under Updates > Archive.

## v0.203.0 — 2026-12-15

- Packaged-app host-extension truth (evening bundle): the electron-builder package now ships the Blender add-on, blender loader, CHANGELOG and desktop icon generator as real payload files — before, a packaged install had no Blender payload to sync (the Blender copy silently never updated), an empty Latest Update tab, and no way to regenerate panel icons
- Sync truth: a host copy skipped because its payload is missing from the app folder no longer counts as success — desktop and installer now say some extensions could not sync instead of "at the app version"
- CEP panel icons: regeneration checks all four panel icons (light/dark, 1x/@2X) decode-verified — a missing dark or hi-DPI icon was previously synced to After Effects as a partial set and showed the generic panel icon
- Extensions tab truth: built-in extensions show the app version they actually ship/sync at (was a hardcoded v1.0), and a missing payload reads "payload missing" with the repair step instead of "enabled"
- Customize parity: changing the CEP panel theme now resets the accent to that theme's colours like the desktop app (a once-picked accent overrode every later theme with no way back), and the installer window honours your saved theme, accent, density and animations-off/reduced-motion settings instead of always showing Midnight with full animation

## v0.202.0 — 2026-12-15

- Preview-player load/error truth (afternoon bundle): picking a new clip pauses and unloads the previous one and resets frame/seek/readout immediately — live relight could render the previous clip's frame over the new clip, and the old clip kept playing under the new name; clearing the player actually unloads
- Preview-player error truth: a clip the browser cannot decode now names the failure (network/engine, corrupt decode, or unsupported codec/container — Generate may still handle it via ffmpeg) instead of a silent black player under a "Loaded" status

## v0.201.0 — 2026-12-15

- Update truth (anchor bundle): the updater can no longer silently downgrade you — an update archive older than your installed version (or with an unreadable VERSION) is refused before anything is touched, and re-applying the same version is labelled a repair reinstall instead of an update
- Update-check truth: a garbage or empty version response from the network (proxy/captive-portal HTML) now reports a failed check with the fix, instead of claiming you are up to date; the auto-update schedule no longer crashes on NaN/infinite values in a hand-edited settings file
- Host-extension sync truth: an unreadable After Effects/Blender/Resolve copy (locked folder, permissions) now lands as a named error row with the fix instead of crashing the whole sync
- Installer truth: an unreadable version response no longer reads as "installer is current", and a downloaded payload older than the bundled one is refused instead of installed as an update

## v0.200.0 — 2026-12-15

- Model discovery (morning bundle, alpha focus): SAM 2.1 Hiera Large (`facebook/sam2.1-hiera-large`, Apache-2.0 checkpoints) added to the Models library unwired — promptable segmentation propagated through video is the temporally consistent alpha candidate with permissive terms (MatAnyone is non-commercial, RVM is GPL), but it outputs a hard mask and needs a prompt, so wiring waits for a prompt UI, trimap edge refinement and a benchmark on your clip
- Model discovery: ViTMatte Base (trimap soft-alpha refinement for hair/semi-transparent edges) added unwired with its licence caveat stated on the card — HF lists the weights Apache-2.0, but its Composition-1k training data comes from Adobe's Deep Image Matting dataset with non-commercial terms, so it is classified non-commercial and never a commercial default; MODNet (Apache-2.0, ~26 MB ONNX, real-time CPU portrait matting) added unwired as a lite-profile people-shots option
- Checked and recorded in MODELS.md, not listed: UniDepth V2 (CC-BY-NC-4.0 weights), Metric3D v2 (BSD code but no stated weights licence — silence is not permission), GeoWizard (no official licence-verified weights repo), Marigold Depth v1.1 (RAIL, no evidence it beats the catalogued DA3/Lotus depth candidates)

## v0.199.0 — 2026-12-14

- Desktop hero load-failure truth (evening bundle): a moved/deleted/undecodable hero file no longer vanishes silently or reappears as a black box on the next settings save — Customize names the path and the fix, the built-in artwork shows instead, and restoring the file + Save retries the load (the element stays hidden until it actually decodes); a reduced-motion freeze failure explains itself too
- CEP panel background truth: unsupported background types are named instead of being fed to an <img> that shows nothing, and load/decode failures say why in Customize instead of silently hiding
- CEP customize sanitising: stored theme/density/accent/animations/background values are validated on load, so a hand-edited or cross-version value can no longer blank the selects or break the accent
- Pages site icon: apple-touch-icon is now a real 180x180 opaque PNG (generated from the icon source, embedded since binaries cannot ride the snapshot push) instead of an SVG iOS ignores for home-screen icons

## v0.198.0 — 2026-12-14

- Desktop hero picker truth (afternoon small fix; bundle #2 shipped within the hour): the hero Browse… filter never offered AVIF even though the hero displays it and the unsupported-type note tells users to use it, while offering avi/tif the hero rejects. The picker now takes a kind — hero filter exactly matches the hero's displayable types (incl. AVIF, no avi/tif); Generate/Stage filter unchanged (avi/tif yes, AVIF no, since Generate rejects AVIF)

## v0.197.0 — 2026-12-14

- AE preset truth (anchor bundle): the CEP relight preset dropdown actually applies now — preview and render use the chosen preset (Custom sliders are the explicit default; editing any light/look/style control switches back to Custom), preset-preview thumbnails apply on click, and the imported controls null reads the engine's relight_settings.json instead of stale sliders
- AE selected-clip truth: frame ranges are counted at the source footage frame rate, not the comp rate (a 24 fps clip trimmed in a 30 fps comp generated the wrong span), clamped to the source duration; time-reversed layers say the whole file will be processed instead of silently widening the trim (CEP + ScriptUI)
- ScriptUI stale-output truth: relight render and preset previews require a freshly written record before importing, so a failed engine run can no longer import the previous run's output as success
- Desktop hero/motion truth: /file serves .bmp/.avif heroes the picker offers; animated GIF/WebP/AVIF heroes freeze to a still frame under animations-off/reduced motion (and the CEP animated background hides); explicit Full motion now wins over the OS reduced-motion CSS too; unsupported hero types (avi/tif) are named instead of silently ignored

## v0.196.0 — 2026-12-14

- Model discovery (morning bundle): MapAnything Apache-2.0 variant (`facebook/map-anything-apache`, metric depth + pose/intrinsics) and MoGe-3 ViT-G (1.25B, CC-BY-NC-SA weights) added to the Models library unwired - MapAnything's default checkpoint is CC-BY-NC and must never be wired, only the `-apache` repo; licence classifier now reads the Adobe Research License (RGB<->X, noncommercial research only) as non-commercial instead of unknown; MODELS.md verdicts recorded for RGB<->X and Robust Video Matting (GPL-3.0) excluded, RMBG-2.0/3.0 CC-BY-NC re-verified against official cards, ZipDepth (MIT, GitHub-only weights, trails DA-V2-Small on accuracy) noted as a future lite speed option

## v0.195.0 — 2026-12-13

- Relight/Stage/Looks/Models truth batch (20 fixes): settings coercion/unknown/duplicate reporting, dtype truth, preset-preview isolation, stage tiny-frame and adjustment reporting, look unknown-field and shared-adjustments fix, strict atomic .cube, licence commercial-use whitelist, model marker/link/delete safety, discovery dedupe and strict limits
- Desktop/installer/updater/host/AE truth batch (25 fixes): single-flight engine/installer/ffmpeg, monotonic progress with ARIA, sync error honesty, busy guards, settings export/import truth, cancel/query/delete strictness, preset-preview failure no longer fails a finished generate, pass-folder overwrite refusal, host sync rollback/serialisation, updater archive truth, installer payload guard and auto-update preference truth, AE panel LocalAppData/venv detection and stale-manifest rejection
- Generate depth batch (10 fixes): NormalCrafter fail-fast/trim/staging/exact-count, resume validity decode-checks, BiRefNet letterbox, ONNX cache-before-download with remembered GPU failure, disk/RAM estimates, decode progress/shortfall, EXIF/alpha/HDR/audio fidelity warnings, stale layout management, alpha smoothing scene-cut reset, manifest app-version and Marigold seed

## v0.194.0 — 2026-12-13

- Generate truth batch (13 fixes): preflight blocks video mode when ffmpeg lacks the chosen encoder; input inside output folder refused before overwrite can delete it; resume fingerprint ignores settings that cannot affect the chosen mode/passes and sorts passes; GPU normal-only jobs skip Depth Anything; output module strict exr_companion bool and stored invalid video combo no longer blocks sequence jobs; export phase per-frame progress + cancel; backend NaN/shape output fails naming the pass; Marigold VRAM actually released and cuda:N treated as CUDA; save_image atomic with TIFF rounding and channel validation, EXR close-in-finally; CLI --export-fps, progress to stderr, clean errors, --no-mp4 conflict; settings strict extension bools, unknown keys preserved, corrupt file backed up, enum casing normalised; desktop explicit empty passes errors instead of meaning all; model installs only for passes actually requested

## v0.193.0 — 2026-12-13

- Speed vs quality (feature, Generate + CLI + settings): Speed / Balanced / Quality profile sets per-pass defaults — alpha model+size (512 fast vs 1024 quality), depth inference size (256/384/518), Marigold steps (2/4/8), encode preset (veryfast/medium/slow, VP9 cpu-used mapped) — with per-pass overrides in the Generate tab and CLI flags (--speed-profile/--alpha-size/--depth-size/--encode-preset). Balanced is the default and no longer forces alpha 1024 on the GPU profile. Effective settings persist, land in the manifest, and join the resume fingerprint; preflight estimates time per profile
- Progress heartbeat (bug fix, Generate): one long alpha-1024 frame froze the bar (28%) for its whole inference; stages now emit elapsed/still-working updates every 2s inside a frame with the fraction creeping within that frame's slice

## v0.192.0 — 2026-12-13

- FFmpeg truth + auto-install (bug fix, Generate/Relight/installer): missing ffmpeg could fail a generate even though image-sequence/EXR/still output never needs it. One resolver now finds ffmpeg via $AMVFX_FFMPEG, PATH, the imageio-ffmpeg bundled binary (added to lite+full requirements and installed by the installer), or an app tools folder; video encode auto-installs it into the app venv on demand with the sequence fallback named on failure. Generate shows ffmpeg status with an Install/repair button; preflight warns it will auto-install instead of implying a skip
- AE panel Errno 13 fix (bug fix, host sync + installer): ScriptUI sync into Program Files needs admin and errored every launch. On PermissionError the per-user Documents/Adobe/After Effects <year>/Scripts/ScriptUI Panels copy AE actually loads is synced instead and reported as updated (per-user); only if both fail does it error with the exact admin/manual fix

## v0.191.0 — 2026-12-13

- AE panel icon + icons survive updates (feature + bug fix, icon/host extensions): the CEP manifest declared no panel icons, so After Effects showed a generic tab icon — it now declares Normal/RollOver/DarkNormal/DarkRollOver icons (23px + @2X hi-DPI, generated from the small mark like every other icon binary, repaired when missing/corrupt, copied by the installer from the generated tree and regenerated by host-extension sync). The in-app updater also deleted every generated icon (the text-only zipball carries none, and the post-update Electron relaunch bypasses the launcher that regenerates them), so the app came back with the default Electron icon and dead favicons/shortcut icon — updates now regenerate icons, falling back to the pre-update copies. ICO integrity now decodes every frame (payload corruption kept the directory and passed as complete), and the PNG icon's gel gradient spans the A like the SVG instead of the whole canvas, so the taskbar icon reaches the pure brand colours. The Pages site gets the favicon it never had
- ScriptUI relight comp built on the right comp (bug fix, AE ScriptUI): "Build Relight Comp" re-read the active comp after importing, but importing does not make the new comp active — so the _Relight rename, guide-layer disabling and controls null landed on whatever comp you had open, corrupting it, while the pass comp sat untouched (and with no comp active it silently did nothing). It now operates on the comp it built and opens it. The multi-layer EXR import also joins the comp instead of being orphaned in the project panel, and an EXR-primary job no longer fails with "No pass files found"
- CEP light drag works (bug fix, AE CEP Relight Studio): dragging a light handle rebuilt every handle element on the first move, destroying the element holding pointer capture — the drag died after one step. Handles now survive the drag and rebuild on release
- Animations-off means off (bug fix, desktop + CEP customize): in the AE panel only the tab fade stopped — button press, library-card lift and the progress slide kept moving; on desktop, hover lifts jumped instantly instead of not moving. All motion now stops, matching the OS reduced-motion behaviour

## v0.190.0 — 2026-12-13

- Engine-start failure is visible (bug fix, desktop/installer): if the Python engine could not start — broken venv, missing Python, crash before it announced itself — the app opened no window at all and said nothing, so AMVFX looked like it simply did not launch. It now shows the engine's own error with the fix (run the installer again to repair; models, settings and custom presets are preserved), a missing Python is reported instead of hanging, and a timed-out engine is stopped instead of left running behind the scenes
- Browse… can pick every accepted type (bug fix, desktop Generate): the file dialog hid M4V/AVI clips and BMP/TIFF stills even though preview and Generate accept them, so they could only be drag-dropped or typed. The filter now matches the accepted types, and the unsupported-type message names all of them
- Drag-the-light readout truth (bug fix, Anime Relight): dragging the sun handle (or arrowing it) updated the elevation used by the render but the elevation readout kept showing the pre-drag value. Both azimuth and elevation now sync their readouts on every drag/key step
- Seek slider announces time + frame (feature, desktop preview player): screen readers heard the seek bar's raw 0-1000 value; it now announces the time and frame it represents, in video and sequence mode
- Installer status announced (feature, installer): the installer's status line is a live region, so check/install outcomes are announced like the desktop app's status lines

## v0.189.0 — 2026-12-13

- Blender animation on current Blender (bug fix, Blender): every "Animate … on arc/path" button and the master-dimmer fades crashed on Blender 5.x — slotted actions (4.4+) moved F-curves into channelbags and 5.0 removed `action.fcurves`, while the add-on read the old location (and treated the `strip.channelbag(slot)` method as the collection). All F-curve access now goes through one helper that reads channelbags on 4.4+/5.x and the legacy list before that, removes curves from the bag that holds them, and never double-counts; the in-Blender test script uses it too
- Blender sequences start on frame 1 (bug fix, Blender): AMVFX sequences start at frame_0000 but Blender assumes frame 1, so the first frame was never shown, every pass sat one frame late against movie/audio, and the last scene frame requested a nonexistent file. Plate, depth-layer, camera-background and EXR compositor sequences now set frame_offset from the first file's number; the EXR compositor also works on Blender 5.x (scene node tree removed) and sorts frame_9999 before frame_10000, as does the standalone loader
- Camera-from-plate framing (bug fix, Blender): the camera distance treated the horizontal field of view as vertical, cropping a landscape plate to about 62% of its height. Distance now derives the vertical angle from angle_x and the plate aspect (1920x1080 at 50mm: 3.06 -> 5.43 units, full plate + margin)
- Resolve importer actually runs (bug fix + feature, DaVinci Resolve): launched from Workspace > Scripts it asked for an env var nobody sets and exited — it now opens a job-folder picker (env var / argument still win). Sequence/EXR clips are set to the job's manifest/export fps (23.976 stays 23.976, pre-v0.185 jobs recover it; a refused set is named with the Clip Attributes fix) instead of landing at Resolve's default rate and drifting, re-running no longer duplicates clips already in the bin (skips are named), and empty non-first frames are reported by name
- Stage rim colour (bug fix, Stage & Looks): on flat/dark plates the plate-matched rim colour collapsed to the plate mean — a 5% red light source on black sampled as near-black — so the rim did almost nothing in exactly the shots Stage is for. The bright sample now excludes the flat background luminance
- Cast-shadow direction (bug fix, Anime Relight): shadow direction ignored the elevation projection, so a near-overhead side light cast a diagonal shadow instead of mostly straight down and a near-frontal light cast a full-length shadow. Direction and march length now follow the projected light direction
- Relight settings robustness (bug fix, Anime Relight): a huge integer or infinity in imported/hand-edited relight settings crashed sanitisation with a raw OverflowError instead of clamping to the renderable range with an adjustment note like every other out-of-range value

## v0.188.0 — 2026-12-13

- Model discovery (feature, Models): StableNormal v0.1 added to the library (not wired) — deterministic coarse-to-fine diffusion normals that out-score Marigold in the paper's benchmarks, Apache-2.0 with Stable Diffusion 2 base RAIL restrictions stated on the card; it needs its own pipeline package and a benchmark on your clip before it can displace the wired normals. Checked and excluded, recorded in MODELS.md: Ubisoft CHORD (research-only licence, gated, texture-only), Apple Depth Pro / Depth Pro 2 (research-only weights), Lotus-2 (no official licence-verified weights repo yet; FLUX [dev] base is non-commercial)
- Licence-silence truth (bug fix, Models): a model with no stated licence — or a research-only / S-Lab / "CC BY-NC" spelling — was classified commercial-safe, so discovery cards could present non-commercial weights with no warning. Silence now reads "licence not stated — check before commercial use", every non-commercial spelling classifies as non-commercial, and Hugging Face discovery results carry the same commercial-use warning as library cards

## v0.187.0 — 2026-12-12

- Hero motion truth (bug fix, desktop Customize/Home): your hero clip autoplayed and looped even with Animations off or reduced motion on, kept decoding while you were on other sections, and a .mkv/.m4v hero picked in the file dialog was loaded as an image (broken icon over the built-in art). The hero video now pauses under animations-off/reduced-motion, when the window is hidden and off Home, resumes when allowed, loads in the right element for every picker type, and a moved/deleted hero file falls back to the built-in artwork instead of a broken-image glyph
- Customize edits kept (bug fix, desktop Customize): typing a hero path or dialling accent/motion and then clicking a theme, nav or density button (which save immediately) silently threw the unsaved edits away, nav/density toggles showed no active state, and a failed save said nothing. Unsaved edits now survive immediate saves, the active nav/density choice is marked like theme/accent, and save failures say why in the status line
- Hero particle loop (feature, desktop Home): particles moved per display frame, so a 120 Hz screen ran the loop twice as fast as 60 Hz, always in the default pink/cyan, and kept drawing while Home was hidden. Motion is now frame-rate independent, follows your theme/accent colours live, pauses off Home, and clears instead of freezing mid-air under reduced motion
- AE panel customize parity (feature + bug fix, CEP): the Sunset Gel and Forest Stage themes never reached the AE panel, the OS reduced-motion setting was ignored there, every customize click restarted the panel background loop and could erase a typed background path, and accent swatches were mouse-only. The panel now has all six themes, honours OS reduced-motion (including live changes), leaves the background loop and typed path alone on unrelated saves, hides a broken background file, and swatches are keyboard-focusable buttons with pressed state
- Icon repair truth (bug fix, desktop/installer): a half-written icon PNG kept its magic bytes, so the completeness check called it intact and the broken icon was never regenerated. Icon files are now decode-verified at their exact sizes (ICO entry sizes included) and written atomically, so an interrupted generation is detected and repaired on next launch

## v0.186.0 — 2026-12-12

- Player end-of-clip truth (bug fix, desktop preview player): scrubbing the playhead to the end, pressing End, or stepping past the last frame seeked a video to exactly its duration — past the last frame — which fired "ended", so with Loop checked (the default) the clip instantly restarted at the beginning under your drag, and the frame readout could show one frame past the end. End seeks now land on the last frame, matching the sequence player, and the readout never exceeds the last frame
- Player fullscreen toggle (bug fix + feature, desktop preview player): the fullscreen button and F key only ever entered fullscreen — pressing them again did nothing and dropped the browser's rejection silently, and a denied fullscreen request gave no explanation. They now toggle in and out, the button shows its pressed state (including after Esc), and a denied request says why in the status line with the maximise-the-window fallback
- Player control labels (feature, desktop preview player): the seek bar and speed menu now have accessible names, and the mute/fullscreen buttons report their pressed state and correct title (Mute/Unmute, Fullscreen/Exit fullscreen) instead of a static label

## v0.185.0 — 2026-12-12

- Export FPS truth (bug fix, Generate + AE + Relight + player): setting Export FPS encoded the per-pass movies at that rate but the manifest recorded the source rate — and everything downstream times the job by the manifest, so AE built and conformed the comp at source fps, Anime Relight re-encoded at source fps (the relit movie a different length than the pass movies it stacks with, drifting out of sync), and the desktop player scrubbed at source fps. The manifest now records the effective playback rate as fps (source kept as source_fps, requested rate in exports), pre-fix jobs recover their export rate from the request fingerprint in relight/player/AE, and an identical re-run repairs a pre-fix manifest in place instead of regenerating. Generate also names the export rate in its progress when it differs from source
- Fractional Export FPS persistence (bug fix, desktop Generate): Generate saved the dialled rate rounded to a whole number, so 23.976/29.97 silently became 24/30 on the next launch while the field kept showing the fractional value for the rest of the session. The rate now persists exactly as dialled
- ScriptUI panel comp rate (bug fix + feature, AE ScriptUI): the panel never read the job manifest, so it built comps at After Effects' image-sequence default rate (often 30) and never conformed sequences — every sequence job imported retimed. It now reads the manifest, conforms sequences to the job's effective rate, builds the comp at that rate with the manifest duration, and names the rate in its status line, matching the CEP panel

## v0.184.0 — 2026-12-12

- Model licence truth (bug fix, Models): MoGe-2 was listed as MIT and wired into the pipeline — neither was true. Its code is MIT but the weights are CC-BY-NC-SA-4.0 (non-commercial only) per the official microsoft/MoGe licence section and the Hugging Face card, nothing in Generate calls the backend stub, and the catalog installed the ViT-S checkpoint while the stub loads ViT-L. The catalog now names the real licence, marks it discoverable (not wired), and installs the checkpoint the stub actually loads; MODELS.md and the backend docstring say the same, and a test pins that no wired model may carry non-commercial weights
- Model discovery (feature, Models): five licence-verified candidates added — Depth Anything 3 Base (Apache-2.0 any-view depth+pose, the strongest permissive DA3) and DA3 Metric Large (Apache-2.0 metric depth, metres = canonical x focal/300), Marigold IID Lighting v1.1 (albedo + diffuse shading + residual, RAIL), BiRefNet HR-matting (MIT, trained at 2048 for hair-level alpha), and MoGe-3 ViT-L listed with its non-commercial weights and no-macOS limit plainly stated. DSINE (Imperial non-commercial licence) and DepthCrafter (Tencent research-only) were checked and excluded, recorded in MODELS.md
- Commercial-use labels (feature, Models): every catalog card now says "non-commercial weights" or "use restrictions apply" where that is the case, instead of leaving it buried in the licence string

## v0.183.0 — 2026-12-11

- Installer + extensions always current (bug fix, installer + updater + desktop): the installer folder still showed the old grey Tk installer, and the extension copies inside After Effects, Blender and DaVinci Resolve were written once at install time — the in-app updater replaced only the payload in the AMVFX folder, and the installer GUI stopped at "already latest" without touching host copies, so hosts kept running install-day extensions. The installer now self-updates its payload from GitHub before opening (an old installer folder installs the current app + extensions), wears the modern dark UI with the version in the title, defaults every host extension on (CEP and Resolve included), preselects Repair when an install exists, saves the auto-update preference, and finishes by pointing at the desktop app launcher instead of the old web UI
- Host extension sync (feature, updater + desktop + CLI): a single sync compares every detected AE ScriptUI / AE CEP / Blender / Resolve copy with the app payload and replaces any that differ, stamping the version — it runs after every in-app update, from the installer GUI even when the app is already current, on desktop startup, from Updates > Sync host extensions, and via `python -m amvfx.updater --sync-extensions`. A locked host folder is reported with the fix instead of failing the app update; the installer opt-out still leaves host copies exactly as installed

## v0.182.0 — 2026-12-11

- Theme persistence truth (bug fix, Customize): the Sunset Gel and Forest Stage theme buttons never stuck — both themes existed in the UI and CSS but were missing from the settings validator's known-theme list, so saving either silently reverted to Midnight on the response. Both now persist across restarts and updates like the other themes
- Custom accent truth (bug fix + feature, Customize desktop + AE CEP panel): accent swatches and the custom colour pickers did nothing in any theme except Midnight, because the chosen accents were set on the document root while each theme declares its accents on the body element, and a declaration on the element itself beats an inherited one. Accents are now applied where they win in every theme, and the active theme button and accent swatch are marked (highlight + aria-pressed) so Customize shows its current state
- CEP background-motion truth (bug fix, AE panel): a background video in the CEP panel autoplayed and looped even with Animations turned off; it now starts paused when animations are off, pauses when you turn them off, and resumes when you turn them back on
- Icon repair truth (bug fix, launcher/installer): icon generation only checked that icon.ico existed, so a deleted or corrupt favicon/icon.png from an interrupted generation or partial update was never recreated. Every generated icon is now checked for presence and a valid header, and any missing/corrupt one regenerates the set

## v0.181.0 — 2026-12-11

- Installer options truth (bug fix, installer + updater): the installer GUI's checkboxes were never read — unchecking "Update host extensions" or "Auto-update with notification + countdown" changed nothing, and the models tick offered a choice the updater never had. Extensions opt-out now really skips the AE/Blender/Resolve payload (app and engine still update, skipped folders untouched even on rollback), the auto-update tick shows your saved preference and is saved on Install even when already current, and models read as always-preserved because updates never delete them
- Installer failure truth (bug fix, installer): a failed update check (offline, GitHub down) fell through to "Already on the latest version (vundefined)"; it now reports the failure and that nothing changed, both buttons disable while an action runs so a double-click cannot start two applies over the same install folder, and the progress bar is a labelled progressbar
- Update apply/countdown truth (bug fix, desktop + Electron shell): Apply had no busy guard, so a double-click — or the auto-update countdown firing after a manual Apply — started a second update job whose error overwrote the restart countdown; manual Apply now cancels a pending countdown and disables Check/Apply until it finishes, overlapping update checks are sequence-guarded, a 0-second countdown setting is honoured instead of silently becoming 60s, and the shell patches only the last-check timestamp instead of posting a stale whole-settings copy over preferences changed mid-check
- Player replay/scrub truth (bug fix + feature, preview player): Play on a frame sequence's last frame started the timer only to pause again on the first tick — it now replays from frame 1, matching video; scrubbing no longer fights playback sync for the seek thumb in either mode; loading an empty sequence clears the previous clip's time and seek position instead of leaving them on screen

## v0.180.0 — 2026-12-11

- Recent-jobs availability truth (bug fix, Generate Passes): the Recent jobs library called a job "available" if manifest.json merely existed, so a corrupt or truncated manifest, an empty manifest, or a job whose pass files had been deleted still offered Open in Relight / Stage & Looks and then failed confusingly in the other tab; a job missing some passes opened with no warning at all. Availability now requires a manifest that parses and lists its passes plus the source pass actually on disk (sequence frames, per-pass movie, or the multi-layer EXR set; zero-byte files and crafted pass names pointing outside the job folder do not count), and each row carries a status (folder missing / manifest missing / manifest corrupt / pass files missing / partial / available) with the missing passes named
- Extension version drift (bug fix, AE + Blender): the CEP panel and Blender add-on manifests had been stuck at 0.163.0 since v0.164.0 while the app moved on, so the hosts reported an old extension version; both manifests now carry the app version again and the packaging test that pins them to VERSION passes
- Partial-job warning (feature, Generate Passes + Anime Relight + Stage & Looks): a job missing non-source passes still opens — Relight degrades gracefully and Stage warns alpha is opaque — but its Recent jobs card now shows a "missing: alpha, depth — opens degraded" pill before you click, and unavailable cards name the exact reason and missing passes instead of a generic manifest/folder label

## v0.179.0 — 2026-12-11

- Models linked/blocked folder truth (bug fix, Models): moving a model cache folder to a bigger drive and linking it back (symlink/junction) made Remove die with "Cannot call rmtree on a symbolic link", while a broken link or a stray file sitting at a model's folder path read as plain "not downloaded" — so the desktop offered no Remove button — yet blocked every Install/Repair, leaving the model stuck. A linked folder now reads installed/partial with its target named, Remove deletes the linked folder and the link (refusing, deleting nothing, when the link points at a folder that is not recognisably a model cache folder), a broken link or blocking file reads partial with the fix named, Remove clears just that entry, and Repair clears it before downloading
- Remove result reporting (feature, Models): the Remove confirmation names the linked target folder when there is one, and the status line afterwards reports the model removed, the bytes freed and exactly what was deleted, matching Clean up stale partials

## v0.178.0 — 2026-12-11

- Job-folder alias conflict truth (bug fix, Generate Passes + Anime Relight + Stage & Looks): the job-conflict guard compared job folders by absolute path only, so the same folder reached through a symlink or junction alias — a linked jobs drive, a synced folder, macOS /tmp resolving to /private/tmp — did not match the running job's folder; a Relight and preset-previews could then write one folder at the same time, and the Stage/Looks sync guard let a composite read (or a look apply write into) a folder Generate was republishing under its alias, mixing two generations. Folder comparison now resolves aliases (realpath, including the existing parent of a not-yet-created job folder), matching the same-file overwrite guard
- Blocking-job age (feature, all tabs): conflict refusals now name how long the blocking job has been running ("already running for 3m 05s (stage)") so wait-vs-cancel is an informed choice, and the status payload's running-jobs list reports elapsed_seconds per job

## v0.177.0 — 2026-12-11

- Resume manifest-consistency truth (bug fix, Generate Passes): re-running an identical job reuses the folder only after verifying it, but that verification trusted the previous manifest's own claims — a manifest listing only a subset of the requested passes, a different output mode or image format, more frames than the request's cap, or pass movies pointing outside the job folder resumed as "identical job already complete" with requested outputs absent, and a requested multi-layer EXR companion that was never written (OpenEXR unavailable at generate time) resumed forever, so installing OpenEXR and re-running never produced it; corrupt manifest shapes crashed the check instead of regenerating. Resume now cross-checks passes, output mode/format, frame cap, exact in-folder movie names and the EXR companion against the request, and corrupt manifests regenerate with the reason named
- Full missing-file diagnosis (feature, Generate Passes): when a previous job is incomplete, the resume message now names every missing file (first four, plus a count of the rest and the total) instead of only the first gap, and a successful resume reports the verified pass count alongside frames and files

## v0.176.0 — 2026-12-11

- Sync Stage/Looks vs running Generate truth (bug fix, Stage & Looks + Anime Relight): the job-conflict guard only covered job starts, so the synchronous Stage composite, Looks preview/apply and relight-frame preview read passes from — and wrote look_frame images, .cube LUTs and relit_preview.png into — a job folder with no check at all; while Generate was republishing that folder, a composite could mix source/alpha/depth from two different generations and a look apply reported "saved" into a folder being replaced under it. These routes now refuse, naming the running job, while a Generate (or an update) owns the folder; a running Relight still allows them, since it never replaces passes
- Save composite (feature, Stage & Looks): a Save composite… button opens a save dialog and writes the composite to the chosen PNG path; before, the desktop only ever wrote the overwritten preview file while the status line called it "saved", and the status now says preview vs saved honestly

## v0.175.0 — 2026-12-11

- Custom preset/look save race truth (bug fix, Anime Relight + Stage & Looks): settings saves were locked against the threaded engine in v0.171.0, but custom presets and looks — kept-forever user data — were still unlocked read-modify-write, so two overlapping saves (desktop + AE panel, an import racing a save, a delete racing a save) each loaded the same base list and the later write silently dropped the other item; an extension toggle racing a settings change could likewise lose one of them, and the "replaced" status check ran separately from the save it described. Preset/look saves, deletes, imports, user-data export/import and the extension toggle now hold the user-data lock end to end, and saved/replaced reporting is atomic with the write
- Duplicate custom preset (feature, Anime Relight): every custom preset card now has a Duplicate button that copies it to "<name> copy" (then "copy 2", …) atomically, so a variant can be dialled in without overwriting the original

## v0.174.0 — 2026-12-11

- Relight preview race truth (bug fix, Anime Relight): the live one-frame preview published through a temp file named only by process ID even though the engine serves requests on multiple threads, so two overlapping previews — a slider drag while a slow frame rendered, or the AE panel and desktop previewing together — shared that one temp path; the first publish moved it and the second preview failed with a file-not-found error, or published the other request's image under its own frame index. The preview now publishes through save_png's unique-temp atomic write, so overlapping previews each land cleanly and the player never reads a half-written PNG
- Named preview frame clamp (feature, Anime Relight): asking the live preview for a frame past the job's end now reports the requested frame, the frame actually shown and the job's frame count, and the desktop status line names the clamp instead of silently previewing the last frame as if it were the one asked for — matching Stage & Looks previews

## v0.173.0 — 2026-12-11

- Generate probe truth (bug fix, Generate Passes): the preflight probe ran only when a clip was picked, so changing trim, max width, profile/device or any Output Module control afterwards left a stale "preflight OK" — old trimmed estimate, old output folder — for a request Generate would run differently; and the probe read trim/max-width with bare Number(), so a cleared field probed as 0 ("whole clip / source width") and painted OK for a request Generate itself refuses, with CRF/Export FPS never part of the claimed readiness. The probe now validates trim/max-width/CRF/FPS with the same rules as the Run button before calling preflight and names the invalid field instead
- Live re-probe on control changes (feature, Generate Passes): changing any control that feeds the generate request re-runs preflight for the previewed clip (debounced), so the status line's frame estimate, output folder and warnings always describe the job that will actually run

## v0.172.0 — 2026-12-11

- Models prune/GPU-deps truth (bug fix, Models): "Clean up stale partials" counted every stale file as removed even when deleting it failed (locked/read-only, common on Windows), so the job claimed "Cleaned N" while the files — and the Clean up button — came straight back with no explanation; and the GPU dependency install ran pip with no cancel check for the whole potentially long install even though the job advertises Cancel, with a frozen progress bar that looked like a hang. Prune now counts only files actually removed, reports failures by name, and fails the job when nothing could be removed; pip is polled so Cancel stops it, and progress heartbeats elapsed time
- Prune completion note (feature, Models): after Clean up stale partials the Models status line reports how many stale partials were removed and how much space was freed (and warns about any that could not be removed), instead of silently refreshing

## v0.171.0 — 2026-12-11

- Settings save race truth (bug fix, Generate Passes + Anime Relight): the engine serves requests on multiple threads and saving settings was an unlocked read-modify-write, so two overlapping saves — a Generate output-module change and a Relight one, or a generate job persisting its settings while a control changed — could merge over the same stale base and the later write silently lost the earlier change; in the desktop, overlapping saves also raced and the slower older reply repainted the controls, reverting the setting just made. Settings writes now hold a lock end to end so concurrent patches compose, and desktop saves are serialised in the order they were made with only the newest reply painting
- Rapid dialling-in is safe (feature, Generate Passes + Anime Relight): changing several output-module controls in quick succession now queues each save in order instead of racing them, so the final restored settings match the last state of the controls

## v0.170.0 — 2026-12-11

- Relight custom-preset save/apply truth (bug fix, Anime Relight): "Save preset" used to run a full relight render — it demanded a job folder and a valid CRF, overwrote the job's relit output, and if the render failed the preset was never saved; and a saved custom preset could not be applied anywhere (its card offered only Export/Delete, and the relight job resolved preset names against built-ins only, so applying one raised "unknown relight preset"). Save now stores the slider settings directly (normalized to the renderable form, adjustments named in the status line, replacement confirmed first), and custom presets resolve by name in relight jobs
- Use in Relight for custom presets (feature, Anime Relight): every custom preset card now has a "Use in Relight" button, same as built-ins, so a saved look can actually be applied to the current job's clip

## v0.169.0 — 2026-12-11

- Looks refresh/action truth (bug fix, Stage & Looks): the Stage look picker refresh had no sequence guard and swallowed failures, so overlapping refreshes (startup, after save/import/delete) raced — a slower older reply could resurrect a deleted look in the picker and in the custom-name list that drives the overwrite confirmation — and a failed refresh after a save left the picker stale while the status line claimed success. Save/export/import also had no busy guard (only delete did), so a double-click fired two writes and the slower status line won, and clicking two look thumbnails raced two applies writing the same output image/.cube. Refreshes are now sequenced (stale replies dropped, failures reported in the status line as a stale picker), all four look actions share one busy guard that disables the row, and thumbnail applies are single-flight
- Saved/imported look selected in Stage (feature, Stage & Looks): saving or importing a custom look now selects it in the Stage finish-look picker (status line confirms "Selected in Stage"), so it is ready to composite with instead of having to be hunted down in the dropdown; a deleted look still never stays selected

## v0.168.0 — 2026-12-11

- Fractional FPS/CRF truth (bug fix, Generate Passes + Anime Relight): Export FPS is a float end to end (23.976/29.97 are standard rates) but settings stored it as an integer, so a dialled-in 23.976 silently truncated to 23 with no warning and the restored Generate tab exported at the wrong rate; a fractional CRF (18.5) likewise truncated silently in settings while the desktop range checks let it through to fail at the API as not-a-whole-number. Settings now preserve fractional FPS (clamps/garbage still warn), fractional integer settings are repaired with a named warning, and one shared whole-number CRF check guards Generate save/run and Relight save/render
- Fractional export rates discoverable (feature, Generate Passes): the Export FPS field accepts fractional rates (step any, labelled with the 23.976 example) and the restored-settings note reports the exact rate, while CRF fields step in whole numbers

## v0.167.0 — 2026-12-11

- Stage numeric-field truth (bug fix, Stage & Looks): the Stage number inputs were read with bare Number(value), and Number("") is 0 — so clearing Centre X slammed the character to the left edge, clearing Feet Y put its feet at the top, and clearing shadow opacity or rim strength silently removed them; typed-but-invalid text reads as empty too, and a negative or fractional job/looks frame was silently clamped or failed generically. Empty/invalid fields are now refused by name with their default before any request (empty Scale still means auto, told apart from invalid typing), frame fields must be whole numbers 0+, and when the engine clamps an out-of-range frame to the job's actual range it now says so ("frame index 99 is outside this job's 3 frame(s); showing frame index 2") in both Stage and Looks previews instead of silently showing a different frame
- Reset placement (feature, Stage & Looks): a Reset placement button restores centred/feet-at-bottom/auto-scale/default shadow and rim/no finish look in one click and clears the stale composite, so recovering from dialled-in extremes (or a cleared field) no longer means retyping five defaults

## v0.166.0 — 2026-12-11

- Status refresh truth (bug fix, Models + Anime Relight): status refreshes had no sequence guard, so overlapping refreshes — the Models Refresh button, the refresh after a model job, the refresh after a Relight preset save — raced and the slower older response painted stale model counts and preset lists over newer state. The Models Refresh button also used the bare async refresh as its click handler: no busy guard, an unhandled rejection on engine error (the old counts stayed up claiming to be current), and discovery cards were never re-synced, so an externally installed/removed model kept its stale Install/Installed card. The post-model-job refresh swallowed failures silently (a just-installed model could keep showing "not installed" unexplained) and the Relight preset-save refresh was an unhandled rejection. Refreshes now carry a sequence number (stale replies and stale failures dropped), Refresh disables and labels itself while running, failures are reported in the Models status line as last-known state, and manual refresh re-syncs discovery cards
- Refreshed-at timestamp (feature, Models): the Models status line now shows when the displayed state was fetched ("refreshed 10:43:29 AM"), so stale data is datable at a glance instead of indistinguishable from current

## v0.165.0 — 2026-12-11

- Job Cancel truth (bug fix, Generate Passes + Anime Relight + Models): every desktop job showed a Cancel button, but only Generate and Relight ever checked the cancel event — preset previews, model installs, update-apply and model remove/prune ignored it while the UI said "Cancelling…" and the job ran to completion; the desktop also ignored the cancel response (a refused/failed cancel left a disabled "Cancelling…" button with no retry), the progress poll painted the job's stage over the cancelling text within 350 ms, and every cancelled job reported Generate's "no manifest written" wording. Cancel is now offered only for kinds that really checkpoint, refused cancels say why and re-enable the button, the cancelling state stays visible in the progress line, and cancelled messages are per-kind (previous relight render untouched, partial model download kept for Repair)
- Cancellable preset previews + model installs (feature, Anime Relight + Models): preset previews stop between previews and model/profile installs stop at install/download/model checkpoints (a transfer already in progress finishes first — snapshot_download has no cancel hook — then stops before the install is recorded complete); Generate's own model-install phase honours Cancel too. Update-apply and model remove/prune deliberately stay non-cancellable so an update or cache delete is never left half-done, and the API reports `cancellable`/`cancel_requested` on job start, job poll and running-jobs status

## v0.164.0 — 2026-12-11

- Generate history clear truth (bug fix, Generate Passes): clearing job history could claim success when nothing was deleted — the backend boolean conflated "already empty" with "delete failed", the API always returned an empty list, and the desktop ignored the flag, emptied the list and said "History cleared" with no confirmation or busy guard, so a locked or read-only history.json survived and every row reappeared on the next reload. The backend now reports cleared / already-empty / failed with the entry count, a failed delete returns an error plus the surviving rows (which stay on screen), and the desktop confirms by count, disables while clearing, and distinguishes already-empty from cleared-N
- Open history jobs in Stage & Looks (feature, Generate Passes + Stage & Looks): recent-job rows only offered "Open in Relight" even though Stage accepts a job folder as the character. Available rows now also have an "Open in Stage & Looks" button (per-job accessible names on both buttons) that loads the folder as the Stage character and invalidates any stale composite

## v0.163.0 — 2026-12-11

- Custom preset/look overwrite truth (bug fix, Anime Relight + Stage & Looks): saving or importing a custom preset or look under an existing name silently replaced the kept-forever item — the desktop just said "Saved"/"Imported" — and a filled Relight custom-name field overwrote that preset on every Render, not only on Save preset, with nothing in the status line. The desktop now confirms a replacement by its stored name before a Relight render/save, preset import, look save or look import (cancelling keeps the existing item and says so), and the API reports `saved`/`replaced` by stored name so status lines name what was actually replaced
- Stored-name import/save status (feature, Anime Relight + Stage & Looks): import and save confirmations now use the cleaned stored name the engine reports instead of the raw file/typed name, and a Relight render that saves a preset names the saved (or replaced) preset in its status line

## v0.162.0 — 2026-12-11

- Custom preset/look delete truth (bug fix, Anime Relight + Stage & Looks): the desktop Delete-preset button had no confirmation — one misclick destroyed a kept-forever custom preset — and no error handling, so an error response set the preset list to undefined and the renderer threw, breaking the list until reload; the extension toggle had the same crash pattern. The backend delete also silently succeeded when the name matched nothing, so a stale list or double-click could report a delete that never happened. Deletes now confirm by name (with an export-first hint), disable while running, surface failures in the status line without touching the list, and the backend refuses a delete that removes nothing, naming the preset/look; successful API deletes report the deleted name
- Delete custom look in the desktop (feature, Stage & Looks): custom looks could be saved, exported and imported in the desktop but never deleted there — a saved look was permanent unless you hand-edited custom_looks.json, even though the API already supported deletion. The Make-your-own-look row now has a Delete custom look button with the same confirm/status truth as presets, and the Stage look picker refreshes so a deleted look never stays selected

## v0.161.0 — 2026-12-11

- Sync API route parity (bug fix, Generate Passes + Anime Relight): the legacy synchronous routes carried their own copies of the job logic and had drifted from the async job API the desktop UI uses — POST /api/generate ignored the Output Module entirely (a video request silently produced a PNG sequence), ignored trim and the collision policy, hardcoded 1024px / 48 frames instead of max-width/max-frames, and skipped preflight, resume and settings persistence; POST /api/relight dropped the settings-adjustment warnings. All four sync routes (generate, preset-previews, relight, update/apply) now run through the same job implementation, so the two surfaces cannot drift again (update/apply failures now return the same clean error shape as other routes instead of a one-off 502)
- Sync progress log (feature, Generate Passes + Anime Relight): synchronous API responses now include `progress_log` — the stage/percent steps the job actually went through (preflight, model check, per-frame generate, preset previews) — so API clients get the same truthful progress story the desktop progress bar shows, instead of a silent wait

## v0.160.0 — 2026-12-11

- Desktop Anime Relight render/preview busy + stale-result truth (bug fix, Anime Relight): Render, Save preset, preset previews and preset thumbnails shared one progress bar with no busy guard, so a second click hit the "already running" throw and painted it as an Error over the job still running; and neither render nor preset previews checked the job field on completion, so switching jobs mid-render painted the old job's result image and preset thumbnails over the new clip. All four entry points now disable while a relight job runs (a click from the preset list gets a plain wait note, not an error), both paths snapshot the job and drop stale results with a status naming the folder the render actually landed in, loading a job clears the previous job's result and thumbnails, and rendering or previewing with no job folder picked is refused up front with the fix named
- Live relight error surfacing (feature, Anime Relight): live-preview failures were swallowed whole, so a job with missing or corrupt passes simply never previewed and nothing said why. Each distinct failure now surfaces once per job in the status line (re-armed by a success or a job switch, so scrubbing never spams it)

## v0.159.0 — 2026-12-11

- Desktop Models remove-button truth (bug fix, Models): the Remove button's template closed the tag before its data-name attribute, so the button visibly read `data-name="..." >Remove` and the confirmation dialog asked "Remove undefined from the local model cache?" — the one destructive action in the Models tab never named what it was about to delete. The attribute is inside the tag again, and the confirm now names the model, whether it is a partial download or an installed model, and its on-disk size (falling back to the model id, never "undefined")
- Models action accessibility (feature, Models): every repeated Install / Repair / Reinstall / Clean up / Remove button — and the discovery Install / Installed / Gated buttons — now carries a per-model accessible name, so screen-reader and voice-control users can tell which model each button acts on

## v0.158.0 — 2026-12-11

- Desktop Generate trim/max-width truth (bug fix, Generate Passes): the engine has long accepted trim start/end and a max-width cap, but the desktop tab never sent them — a long clip could only be generated whole at source width — and a trim sent for a still image (e.g. an AE still layer's in/out) was silently ignored, so the job looked trimmed but was the full still. Preflight now names trim/max-frames as ignored for stills (warning, not refusal, so AE still layers keep working), the pick-probe validates and estimates the trimmed/downscaled job instead of the whole clip, and a refused probe no longer paints "preflight OK"
- Generate trim + max width controls (feature, Generate Passes): trim start/end frame and max-width fields wired end to end (empty/non-integer values refused instead of silently meaning whole clip/source width, end must exceed start or be 0). Trim is per clip and resets — with a status note — when a different input is picked, so frame numbers never silently cut the next clip; max width is a standing preference persisted in settings and restored at startup, and the probe status names the trimmed frame count and output resolution

## v0.157.0 — 2026-12-11

- Desktop Stage & Looks preview-file truth (bug fix, Stage & Looks): look film-strip previews were named by sanitizing the look name alone, so distinct custom looks that sanitize alike ("Warm!" vs "Warm?", emoji-only names) overwrote one shared file and both thumbnails showed whichever look rendered last — clicking the earlier one applied a look its preview never showed. Preview filenames now carry a short digest of the exact name and custom/built-in origin (ASCII-bounded for Windows), so every look keeps its own preview
- Looks preview housekeeping (feature, Stage & Looks): previews of deleted/renamed looks (and old pre-digest filenames) are pruned from the previews folder on each render instead of accumulating forever, and the status line names how many look previews rendered and how many are custom

## v0.156.0 — 2026-12-11

- Desktop settings-apply truth (bug fix, Generate Passes / Anime Relight): applying settings runs on every save and unconditionally reset the Relight job field to the last generated folder, so changing any Generate or Settings control silently discarded a Relight folder typed/picked but not generated yet; and the Generate device, high-quality alpha, collision policy and resume choices were never persisted — a restored GPU profile came back with high-quality alpha unchecked (restoring fires no change event), silently generating with the lite alpha model. The Relight field now only follows the last job while empty/unchanged, all four Generate choices persist and restore, legacy GPU-profile settings migrate high-quality alpha on with a surfaced warning (an explicit untick stays), and the restored-settings note names profile, device and alpha model
- Relight output-module persistence (feature, Anime Relight): the Relight sequence/video choice, sequence format, container, codec and CRF now save on change and restore at startup like Generate's Output Module (impossible container/codec pairs repaired with a warning), and an empty Relight CRF is refused before rendering instead of silently becoming 0 (lossless)

## v0.155.0 — 2026-12-11

- Desktop player timecode/fps truth (bug fix, Generate Passes / Anime Relight): the player timecode could read "0:60.00" (rounded seconds never carried into minutes), the Generate preview kept the previous clip's fps (or the 24 default) so frame stepping and the frame readout were wrong for e.g. a 60 fps source with nothing saying the rate was a guess, Space with a player button focused both toggled playback and activated the button, and a finished job's delayed progress-bar hide could hide the next job's bar and Cancel button if it started within the delay. Timecode now rounds in centiseconds, each clip loads with an explicit fps (unknown rates label the frame number approximate), Space on a focused button/link is native-only, and the hide timer is job-scoped
- Generate preflight-on-pick (feature, Generate Passes): picking/typing/dropping an input now runs the same preflight Generate runs — missing/corrupt input, unwritable output and odd frame rates surface on pick instead of after clicking Generate, the status names resolution, real fps, frame count and the exact output folder, and the preview player steps frames at the source's probed fps. Stale probes for an older pick are dropped and a running generate keeps ownership of the status line

## v0.154.0 — 2026-12-11

- Desktop Models busy/stale-result truth (bug fix, Models): every model action button stayed enabled during a long download/remove, so a second click hit the job guard and surfaced as an "already running" alert, and filter re-renders recreated enabled buttons mid-job; overlapping Hugging Face discovery searches raced, with the slower older response overwriting newer results; a discovered model kept its Install button after being installed, and removing a catalog model left its discovery card claiming installed. All model actions now disable while a job runs (re-renders included, always released on error), discovery searches carry a sequence guard with a busy Search button, and discovery cards flip to Installed / sync with the catalog on refresh
- Models discovery workflow (feature, Models): results are headed by the query and count they belong to, searching/failure states name the query, and Enter in the search box runs the search

## v0.153.0 — 2026-12-11

- Desktop Generate stale-result truth (bug fix, Generate Passes): clearing the input or typing an unsupported file type left the previous clip playing under the new path, a still-image preview never updated the status (so the old job's "Done" stayed up), changing the input after a generate left the old job's preset thumbnails reading as previews of the new clip, a failed generate kept them, the Generate button stayed enabled while running, a generate finishing after the input changed painted its previews and Relight job over the new input, a stale video error from the previous clip could overwrite the current status, and BMP stills never previewed. Input changes now clear stale previews (with a note), empty/unsupported inputs clear the player and name the accepted types, the run uses a click-time snapshot with a busy button, and a finished-after-change job lands in Recent jobs without being painted over the new input
- Generate status honesty (feature, Generate Passes): previews and generation name the file they belong to, an empty input is refused before a job starts with the fix named, and BMP stills preview like other images

## v0.152.0 — 2026-12-11

- Desktop Stage & Looks stale-result truth (bug fix, Stage & Looks): a failed Stage composite left the previous composite on screen under the new inputs, changing Stage/Looks inputs never invalidated the displayed composite or look strip, out-of-order Stage/preview/apply responses could overwrite newer ones, and clicking a look thumbnail applied and exported against whatever image/frame were in the fields at click time rather than the frame the previews were rendered from. Input changes (typed, Browse-picked, or copied from the Relight job) now clear the stale result and drop in-flight responses, errors clear the old composite/strip, run buttons disable while busy, and thumbnails apply to the captured preview snapshot
- Stage & Looks status honesty (feature, Stage & Looks): changing inputs says to composite/preview again instead of silently keeping the old result, and applying a look names the snapshot image and frame it is applying to (and the frame in the applied result), with meaningful preview alt text

## v0.151.0 — 2026-12-11

- Desktop Anime Relight job-load truth (bug fix, Anime Relight): switching the Relight job left the previous job's relit overlay painted over the new clip, and picking an empty/missing/EXR-only folder silently kept the old clip playing while the job path pointed elsewhere — a live-relight response for the old job/frame could also land after a switch. Sequence loads now clear the stale overlay, failed/empty loads clear the player and name the problem, out-of-order loads and stale live-relight responses are dropped (the on-screen frame is re-rendered instead), and job_frames is manifest-strict: stale other-format frames/movies never substitute for the declared sequence/container
- Relight load summary (feature, Anime Relight): job_frames reports kind/format/warning (sequence PNG/JPEG/TIFF, per-pass movie container, multi-layer EXR, or none with the fix), and the desktop status line confirms what actually loaded — frame count, fps and format — or explains an EXR-only job (renderable, not scrubbable in the player) instead of showing an unexplained empty player

## v0.150.0 — 2026-12-11

- Fusion/Nuke layout job-format parity (bug fix, Generate/Relight round-trip): the Fusion .setting / Nuke .nk layout generator only ever globbed frame_*.png (and per-pass .exr), so a job the Output Module wrote as JPEG/TIFF sequences or per-pass MP4/MOV/MKV/WebM movies produced an empty layout, and a relit movie was invisible. Layouts are now manifest-driven like the AE panels, Blender add-on and Resolve importer (declared image format / exact video_files with path-traversal rejection, relight_settings.json for the relit sequence/movie, EXR primary + companion), with filesystem fallback for legacy/corrupt-manifest jobs, stale-format frames/movies never substituting for the published output, and format tables pinned to the Output Module by tests
- Layout plan with honest gaps (feature): host_layout.layout_plan() reports each pass with kind (sequence/video/EXR), pattern and frame count/range, names manifest-declared passes missing on disk instead of silently dropping them, and warns on sequence gaps and empty frame files before a host can shift or fail on a pass; Nuke Read nodes carry the real first/last frame (and omit them for a movie whose frame count nothing declares, rather than inventing one), with the frame count in the node label

## v0.149.0 — 2026-12-11

- Desktop Anime Relight animation loop (bug fix, Anime Relight): the player Loop checkbox and the animation Loop select shared id="rel-loop", so the renderer read the checkbox and sent loop:"on" — the backend dropped it and ping-pong light animation was unreachable from the desktop (every animated render ended on the last frame). The select is now rel-anim-loop ("Animation loop"), the player keeps its checkbox, and a regression test bans duplicate ids and dangling JS id references in the renderer
- Relight slider value readouts + core-tab accessibility (feature, Anime Relight / Generate / Stage & Looks / Models): every Relight slider (key/end/mid azimuth, elevation, intensity, cel, specular, shadows, glow, mid position) now shows its exact numeric value beside it — degrees for angles — synced on load, on input, and while drag-the-light moves it, so a look can be matched across sessions instead of guessed. Generate/Relight/Stage/Looks/Models status lines are polite live regions, and the icon-only player buttons carry real accessible names

## v0.148.0 — 2026-12-11

- Gradio Generate progress truth (bug fix, Generate Passes): the Gradio/HF-Spaces Generate progress bar was pinned at 10% for the whole job — the pipeline's per-frame (message, fraction) heartbeat was flattened to a constant, so a long alpha/depth stage read as a hang, the exact failure John reported on GPU. The real fraction and stage/frame/ETA message now reach the bar, and pipeline errors surface as clean UI errors instead of tracebacks
- Gradio Generate Output Module parity (feature, Generate Passes): the Gradio tab offered no output choice at all (always the pipeline-default PNG sequence) while desktop/CLI/AE have the exclusive Output Module. It now offers image sequence (PNG/JPEG/16-bit TIFF) OR per-pass video (MP4/MOV/MKV/WebM, H.264/H.265/ProRes/VP9) OR multi-layer EXR primary, plus an optional EXR companion; invalid pairs (ProRes in MP4) and video-from-a-still are refused before any model runs, and pass previews decode one frame per pass so video/EXR jobs no longer show an empty gallery (previews stay out of the ZIP)

## v0.147.0 — 2026-12-11

- Gradio Anime Relight preview bounded-memory (bug fix, Anime Relight): the Gradio/HF-Spaces relight preview still decoded EVERY frame of EVERY pass to show frame 1 (the desktop preview was fixed in v0.119.0; this surface was missed), so previewing a long sequence/video/EXR job re-read the whole job into memory on each click, and its missing-source error still claimed only source/frame_*.png could work. Preview now decodes one frame per pass on demand and the error names the formats actually looked for plus the detected job format
- Gradio relight Output Module parity (feature, Anime Relight): the Gradio tab always rendered a PNG sequence and its ZIP only knew relit.mp4, so JPEG/TIFF sequences and MOV/MKV/WebM relits could never be produced or downloaded there. It now offers the same exclusive choice as desktop/CLI/AE — image sequence (PNG/JPEG/16-bit TIFF) OR one video (MP4/MOV/MKV/WebM with H.264/H.265/ProRes/VP9, invalid pairs refused before rendering or touching the previous render) — the ZIP contains exactly the published output plus relight_settings.json, warnings (JPEG lossy, single-frame forced sequence) surface in the status, and the Generate job-summary note names the real sequence format instead of always saying PNG

## v0.146.0 — 2026-12-11

- DaVinci Resolve importer job-format parity (bug fix, Generate/Relight round-trip): the Resolve script only ever looked for frame_*.png sequences, so a job the Output Module wrote as JPEG/TIFF sequences or per-pass MP4/MOV/MKV/WebM movies imported nothing ("no pass sequences"), a relit movie was invisible, stale frames of another format could stand in for the declared sequence, and frame_10000 sorted before frame_9999. Import is now manifest-driven like the AE panels and Blender add-on (declared image format / video container / exact video_files with path-traversal rejection, relight_settings.json for relit, EXR primary + companion), with filesystem fallback for legacy/corrupt-manifest jobs and format tables pinned to the engine by tests
- Import plan + guarded Resolve path (feature): the dry-run and import report each pass with kind and frame count, manifest-declared passes missing/empty on disk are named as warnings instead of silently dropped, sequence gaps and empty first frames are flagged before Resolve can shift a pass, an existing AMVFX bin is reused instead of duplicated, no-open-project is a clean error instead of a crash, and a partial ImportMedia (fewer clips accepted than planned) is reported as a failure with the count

## v0.145.0 — 2026-12-11

- Blender add-on job-format parity (bug fix, Stage & Looks / Blender round-trip): the Blender plate, camera-from-plate and depth-layer builders only ever looked for PNG sequences and <pass>.mp4, so jobs the Output Module wrote as JPEG/TIFF sequences or ProRes .mov / VP9 .webm/.mkv per-pass movies built an empty plate that still claimed the manifest's passes, a video-only job loaded nothing when the "prefer MP4" toggle was off, an EXR-primary job failed with a misleading "no source plate", and frame_10000 sorted before frame_9999 so long sequences started on the wrong frame. Loading is now manifest-driven like the AE panels (declared image format / video container / exact video_files, with filesystem fallback and path-traversal rejection), the toggle only breaks ties when both sequence and movie exist, stale frames of another format cannot split a sequence, corrupt manifests degrade to filesystem detection, and the plate reports the passes actually loaded — a folder with no loadable passes is an error, not a hollow success
- Honest EXR handling in Blender (feature): a multi-layer-EXR-only job now gets a plain explanation — a shader image texture cannot pick a named pass layer out of one — with the fix (re-export as sequence/movies, or use the EXR in the Compositor where layers can be selected), instead of an empty plate; an EXR companion beside a real sequence/movie still loads normally. The toggle is relabelled "Use per-pass movies" (saved .blend settings keep working), and the add-on's format tables are pinned to the engine's by tests so they cannot drift

## v0.144.0 — 2026-12-11

- Relight CLI clamp-report crash (bug fix, Anime Relight): `amvfx relight --set exposure=999` — any setting the v0.132.0 range-clamping pulled back — crashed with `NameError: name 'sys' is not defined`, because relight_main printed the clamp warnings to sys.stderr without importing sys; the safety report killed the CLI exactly when it had something to report. Unknown --set fields also tracebacked instead of erroring cleanly. Both now behave: warnings print, bad overrides are a clean CLI error
- Relight Output Module parity (feature, Anime Relight): relight export was hardcoded PNG sequence / H.264 relit.mp4 while Generate had the full Output Module. Relight now takes the same choices everywhere (desktop controls with the container→codec matrix and exact-files hint, CLI --image-format/--video-container/--video-codec/--video-crf, desktop API): PNG/JPEG/16-bit-TIFF sequences, MP4/MOV/MKV/WebM with H.264/H.265/ProRes/VP9 and CRF, invalid combinations (ProRes in MP4, bool/huge CRF) refused before any frame renders or the previous render is touched, exclusive publish removes a previous relit movie in any container (and Generate's collision cleaning knows relit.mov/.mkv/.webm), JPEG/ProRes warnings surface, and the record names image_format/container/codec/CRF with relit_mp4 only when the movie really is MP4. Both AE panels import relit in any container and any sequence format

## v0.143.0 — 2026-12-11

- CLI Stage & Looks read generated jobs (bug fix, Stage & Looks): the desktop Stage tab already staged a generated job folder (source + alpha + depth picked up automatically), but `amvfx stage JOB plate.png` and `amvfx look JOB` scanned only the folder's top level for frames and failed with "has no image frames" — passes live in subfolders, per-pass movies or EXR layers, so sequence, video and EXR-primary jobs were all unreachable from the CLI. Both commands now recognise a job folder and read its passes in every output mode; a character job's alpha/depth are auto-picked (missing alpha warns and stages opaque, a misaligned alpha/depth pass is refused by name), the plate may be a job too, explicit --alpha/--depth may themselves be job folders, frame counts must match exactly across jobs/folders/stills, and a corrupt job frame fails naming the frame/pass with the previous sequence left byte-identical. The stale Relight preset-preview error claiming EXR jobs cannot be relit is corrected
- Job reporting + single-frame PNG (feature, Stage & Looks): stage/look reports carry character_job/plate_job/input_job with the job's input_format (sequence/video/exr) and where alpha/depth came from, plus warnings; a single-frame job may write one PNG file directly (plain frame folders keep the sequence-folder contract), with output-inside-the-job refused

## v0.142.0 — 2026-12-11

- Relight reads multi-layer EXR jobs (bug fix, Anime Relight): a job generated with multi-layer EXR as the primary output keeps every pass as a layer in exr/frame_####.exr, but Relight only looked for per-pass sequence folders and per-pass movies, so an EXR-primary job could not be previewed, scrubbed or relit at all. Pass loading now falls back per pass to the EXR layer (Source/Alpha/Depth/Normal/Basecolor/Roughness/Metallic/Specular/AO, ".red" and ".R" spellings), so EXR-only jobs relight with the full pass set and a pass missing as sequence/video is recovered from the EXR companion; sequence/video still win when present, an absent layer reads honestly absent, a corrupt EXR frame is held in its slot with the same named warning as corrupt sequence frames, and NaN/out-of-range layer values are sanitised instead of poisoning the shading. Without the OpenEXR package the error now names the fix instead of claiming no passes exist
- EXR input reporting + single decode (feature, Anime Relight): job_input_format() reports sequence/video/exr and the relight record's integrity block carries input_format; each EXR frame is decoded once and shared by all nine pass reads (preview and render holders advance in lockstep), and pass frame counts check the EXR header only instead of decoding pixels

## v0.141.0 — 2026-12-11

- Model completeness truth (bug fix, Models): a model read "installed" if any single weight file was on disk, so an interrupted download that left the first files with no .incomplete blob for the files that never started — an ONNX graph without its external data, Marigold with 1 of many safetensors — passed the Models tab and profile readiness, then failed inside Generate's model loader; Install also short-circuited such a partial as "already installed". Install now checks completeness against the live Hugging Face repo file list (repairing instead of short-circuiting, and failing by name if a download still ends incomplete) and records that list in the cache folder, so the Models tab checks every expected file in one snapshot offline: missing files read "partial download" naming what is missing, and files split across revision snapshots never combine into a false whole
- Verified-complete reporting (feature, Models): model state carries completeness_verified, expected_files and missing_files; the Models pill shows "installed · verified complete" only when every repo file is present, and legacy installs from before this check say completeness is not verified (Reinstall / verify records the file list without re-downloading a whole model) instead of claiming a completeness nobody checked

## v0.140.0 — 2026-12-11

- Stage & Looks sequence publish (bug fix, Stage & Looks): `amvfx stage` and `amvfx look` sequence modes wrote frame_####.png straight into the output folder, so a corrupt later frame left a half-new/half-old sequence, a shorter re-run left stale frames from the longer previous sequence mixed in, pointing the output at (or inside/around) an input folder overwrote source frames mid-read, and extra plate/alpha/depth frames were silently dropped while short folders were refused. Sequences now build in a staging folder inside the output folder and publish only once every frame is verified (stage + shadow verified together before either publishes); failure leaves the previous sequence byte-identical with no staging left, stale managed frames are removed while user files are kept, input/output overlap is refused up front, and frame counts must match exactly. Single-image stage/look exports (CLI and desktop) likewise refuse to overwrite their own character/plate/alpha/depth/image/LUT inputs, and a look .cube export is validated before anything is written and written after a successful grade
- Atomic PNG writes + publish reporting (feature, Stage & Looks / shared pipeline): io_utils.save_png now encodes to a unique temp file beside the target and replaces it atomically (symlinks written through, permission bits preserved), so a failed write never truncates the previous good PNG in any tab; stage/look reports carry output_published, previous_sequence_replaced and stale_frames_removed (plus shadow_publish for staged shadow sequences)

## v0.139.0 — 2026-12-11

- Generate atomic publish (bug fix, Generate Passes): re-running into an existing job folder cleaned the previous job's outputs at export start, so cancelling or failing mid-export destroyed the previous complete job and left partial files with no manifest. Exports (sequence, per-pass video, EXR) now build in a staging folder inside the job folder and replace the previous job only after every primary file is verified present and non-empty; cancel/failure leaves the previous job byte-identical and no staging folder behind, and unrelated user files are still untouched
- Export completeness gate (feature, Generate Passes): a failed primary video encode is now an error naming the missing pass movies (and saying the previous job was left untouched) instead of a manifest claiming a finished job with zero video files, and choosing multi-layer EXR as the primary output without the OpenEXR package fails before any decode/model work with the fix named (EXR as an optional companion still only warns). The manifest records exports.output_published and exports.previous_job_replaced

## v0.138.0 — 2026-12-11

- Relight atomic publish (bug fix, Anime Relight): a cancelled or failed sequence render overwrote the first frames of the previous good render in place — frame 0 in the new look, the rest in the old, while relight_settings.json still described the old look (reproduced: cancel after frame 0 changed exactly that frame). A failed video encode likewise truncated the previous relit.mp4, since ffmpeg wrote the destination directly. Renders now build in a temp folder inside the output folder and publish only once every frame (and the encode) succeeded; cancel/failure leaves the previous render and its settings byte-identical, with the encode error saying so
- Publish reporting (feature, Anime Relight): the relight record and relight_settings.json carry output_published and previous_output_replaced, the settings file itself is written atomically (unique temp + replace, no truncated JSON after a crash), and a successful sequence publish also clears stale frame files of any sequence extension the render did not produce — user files kept in relit/ are untouched

## v0.137.0 — 2026-12-11

- Desktop job conflict guard (bug fix, Generate Passes / Anime Relight / Models): the renderer only disabled the progress bar a job was started from, so tabs could run conflicting work at once — Generate while Models removed the model it was loading, a second Generate fighting over GPU/RAM and possibly the same job folder, a relight or preset-preview rendering into a folder being regenerated, model installs/removals racing each other in the cache, or an update swapping the app code under a running job. The engine (the choke point every tab shares) now refuses a conflicting start with a plain reason naming the running job and why they clash; the legacy synchronous generate/relight/preset-previews/update routes register as jobs too, so they cannot bypass the guard, and a Generate's default output folder counts as its target even before it exists. Independent work still runs side by side (relight of another folder beside a model install, previews of different jobs)
- Running-jobs reporting (feature, desktop): every job records its target (job folder or model/profile) and start time, and /api/status carries a running_jobs snapshot (kind, target, percent, stage, started_at) so QA/support can see exactly which tab's work is holding the engine instead of guessing from a stuck progress bar

## v0.136.0 — 2026-12-11

- Desktop engine request guard (bug fix, all tabs): the Python sidecar bound 127.0.0.1 with no authentication, so any local process — or a website that found the ephemeral port via a simple cross-origin POST or DNS rebinding — could call Generate (writes files), update-apply, model removal/settings, or read local media through /file. The Electron shell now mints a random per-launch session token, passes it to the engine via AMVFX_API_TOKEN, and sends it as X-AMVFX-Token on every IPC-proxied request; /file media elements carry it as a query parameter (accepted only on /file, so tokens stay out of API URLs). Host and Origin checks run on every GET/HEAD/POST even without a token, refusing non-local Hosts (rebinding) and website Origins while the trusted file:// renderer and header-less shell requests still pass; manual sidecar runs mint and print a token instead of serving open
- Security posture reporting (feature, desktop): /api/status now carries api_security (bind, token_required, host_origin_guard — never the token itself) for QA/support, and a refused request returns a plain-language 403 naming the fix (restart the app for a fresh shared token) instead of silently failing

## v0.135.0 — 2026-12-11

- Image depth truth (bug fix, Generate Passes / Stage & Looks / Anime Relight): still-image loading disagreed by tab and mangled high-depth files — a 32-bit float TIFF (a routine AE/Resolve export) loaded near-black as a Stage character or relight pass (0.5 scaled by 255 to 0.002), was refused outright by Generate and preflight (IMREAD_COLOR cannot decode it), a 32-bit integer TIFF crashed Stage with a raw cv2.error, and 16-bit sources were silently quantised to 8-bit in Generate. One shared normaliser (io_utils.normalise_decoded) now serves Generate, Stage, Looks, relight pass frames and preflight: uint8/uint16 scale by their true max, float loads at value with NaN->0 and out-of-range clipped, gray/gray+alpha/RGB/RGBA layouts all handled, and unsupported pixel types fail plainly naming the type and the re-export fix; an unsupported relight pass frame holds its slot as corrupt instead of crashing the preview/render
- Preflight depth reporting (feature, Generate Passes): preflight probes stills through the exact decode Generate will run and records input_depth (8-bit / 16-bit / 32-bit float) in its report/manifest info, warning before generation when float values fall outside 0-1 (HDR/NaN) and will be clipped — so a float TIFF is accepted knowingly, never silently darkened or refused

## v0.134.0 — 2026-12-11

- Generate input truth (bug fix, Generate Passes): generate() enforced no frame contract — a uint8 frame at 255 became a 255.0 source pass, NaN frames produced NaN passes that saved silently, and bool/string frames passed through to crash inside a model or export verbatim. Settings had the same traps: alpha_quality="false" counted as true in the desktop API and pipeline, silently switching to the 1024 alpha model while the resume fingerprint recorded the lie; key_similarity/export_fps/max_width=10**400 crashed with a raw OverflowError past the desktop clean-400 handler; export_fps=10000 was accepted by pipeline/CLI though desktop caps it at 240; marigold_steps was unbounded (a typo could hang a GPU job for hours)
- Frame normalisation (feature, Generate Passes): normalise_frames() now scales uint8/uint16 frames by their dtype max, clips finite floats to [0, 1], accepts a single HxWx3 array as a one-frame job, and refuses NaN/inf, bool, signed-int, complex and text frames naming the exact frame and fix — before any model loads. alpha_quality must be a real boolean everywhere (absent still defaults on for the gpu profile), export_fps is capped at 240 and marigold_steps at 100 in the pipeline so CLI and desktop agree

## v0.133.0 — 2026-12-11

- Stage settings truth (bug fix, Stage & Looks): Character Stage numbers from the desktop API/CLI clamped silently (scale=100 staged at 4, center_x=99 at 2, shadow_opacity=5 at 1 — a different composite than asked, no explanation), a huge JSON int (10**400) crashed with a raw OverflowError past the desktop handler's clean-400 catch, and strings/bools/bytes ("0.5", true) float()-coerced into real settings. Type traps are now refused plainly ("scale must be a number"), huge ints clamp by sign like any out-of-range value, and every clamp is recorded in placement/composite adjustments
- Settings-adjusted warnings (feature, Stage & Looks): stage clamps surface in the desktop Stage status line and the CLI report/stderr (sequence staging dedupes them), and Look values get the same treatment as relight settings — Look.adjustments records each clamp (gamma=99 imported as 3 now says so on custom-look import/save in the desktop status, on looks/apply, and in stage/look CLI output) while the saved preset format is unchanged and built-in looks round-trip with no adjustments

## v0.132.0 — 2026-12-11

- Relight settings range truth (bug fix, Anime Relight): imported preset / API / CLI settings were only checked for finiteness, so extreme-but-finite values broke the render — key.intensity=1e308 overflowed float32 shading into NaN pixels that np.clip passed straight into the saved PNG/video, depth_gamma<=0 turned the depth cleanup into inf/NaN and crashed with a misleading "depth contains NaN/inf pixels" error, and a negative rim_power washed the frame white. Every light/setting/keyframe number is now clamped to a generous renderable range (far beyond every slider and built-in preset, which round-trip unchanged) at the from_dict choke point; CLI --set overrides go through the same cleaning instead of raw setattr, directly-constructed settings are re-cleaned in relight_frame when out of range, and the final frame is NaN-proofed so a bad value can never silently corrupt output
- Settings-adjusted warnings (feature, Anime Relight): every clamp is recorded (field, original value, range, value used) and surfaced where the look is rendered — the desktop Relight status line and live-preview response, and stderr on the CLI — instead of silently rendering a different look than the numbers asked for

## v0.131.0 — 2026-12-11

- Desktop job history truth (bug fix, Generate Passes): only the Gradio app recorded finished jobs — desktop Generate (the main surface) never wrote history, so there was no accurate recent-jobs list, just a single last_job_dir. Both desktop paths (async job and /api/generate) and Gradio now record profile, passes, frames, resolution, exclusive output mode and whether the job was a verified resume/reuse. The recorder itself could also break a finished job despite its best-effort promise: a string passes value exploded into single letters and a missing resolution raised outside its try; malformed fields now degrade to blanks. Concurrent records (desktop worker threads, or desktop + Gradio) shared one "<history>.tmp" file and could clobber/lose each other — writes are now locked with a unique tmp per writer, and loading caps at the newest 20 even for hand-edited files
- Recent jobs panel (feature, Generate Passes): the Generate tab lists recent jobs newest-first (input, time, profile, output mode/reused, frames, resolution, passes, folder) with Open in Relight for jobs still on disk; a moved/deleted folder or missing manifest.json is labelled as such instead of failing later in Relight with a confusing missing-pass error. GET /api/history serves the annotated list, POST /api/history/clear clears it (job folders untouched), and /api/status carries it so the panel is populated at startup

## v0.130.0 — 2026-12-11

- Model cache truth (bug fix, Models): interrupted downloads were invisible — huggingface_hub writes them to blobs/<sha>.<etag>.incomplete, but install state only scanned snapshots/, so a model interrupted before its snapshot landed read as "missing" and one interrupted mid-second-file could read as installed. State now scans blobs/: an incomplete with no finished blob is partial (with downloaded size, Repair resumes it), while a stale incomplete whose finished blob exists (1023 MB found beside a working Marigold IID on the dev machine) keeps the model installed and is reported as reclaimable. The cache directory also now resolves exactly like huggingface_hub — HF_HUB_CACHE, HF_HOME, XDG_CACHE_HOME, ~ expanded — instead of ignoring XDG and leaving a literal ~, which made installed models read as missing and Remove remove nothing on such machines. Remove's freed-bytes no longer follows snapshot symlinks into a shared content-addressed store it never deletes
- Stale-partial cleanup (feature, Models): models with stale incomplete leftovers get a "Clean up stale partials" button that deletes only those files — active partial downloads are kept so Repair can still resume them, and weights/snapshots/other models are untouched

## v0.129.0 — 2026-12-11

- Variable-resolution + fps decode truth (bug fix, Generate Passes): recordings that change resolution mid-stream (adaptive capture, window resizes) decoded fine, then the whole job failed in generate() with a frame shape mismatch after the full decode; frames are now normalised to the first kept frame's output size so passes line up. A container reporting its timescale as fps (90000, 1000) put that absurd rate in manifest.json and asked ffmpeg to encode at it; reported fps outside (0, 240] now falls back to 24 with a preflight/progress warning naming the fix (set an export fps)
- Aspect-true scaling + decode report (feature, Generate Passes): max-width scaling truncated height — a 1000x15 strip at max width 100 became 100x1 instead of 100x2, and every scaled job lost up to a row. One shared scaled_dimensions() (round-to-nearest) now drives decode, stills, preflight's output-resolution preview, Stage/Looks previews and Relight preset previews, so the previewed size is the generated size. manifest.json gains input_decode (reported vs used fps, source resolutions seen, output resolution, frames resized, variable-resolution flag) plus a warnings list, so a normalised job is explainable after the fact

## v0.128.0 — 2026-12-11

- Stage placement memory bound (bug fix, Stage & Looks): placing a character resized it to its full placed size before clipping to the plate, so an extreme-aspect character — a 2x200000 panorama scaled onto a 100px plate, or a very tall cut-out — tried to allocate gigabytes (9 GiB reproduced) and crashed Character Stage with MemoryError, even though only the plate-sized window is ever visible; a character placed mostly off-plate paid the same cost. Placement now samples only the visible window with the same global bilinear coordinates, so pixels are identical to the old full resize while memory stays plate-bounded, and a bad plate_shape (None, text, fractional, bool) is a clean ValueError instead of a TypeError past the error handlers
- Placement visibility + mismatched job passes (feature, Stage & Looks): placement now reports visible_box, visible_fraction and clipped, and the Stage preview warns plainly when the character is entirely off the plate (previously a silent plate-only preview) or under 25% visible; a generated job whose alpha/depth pass size differs from its source frame (hand-assembled or partial job) now resamples those passes to match with a named warning instead of hard-failing staging with a shape mismatch

## v0.127.0 — 2026-12-11

- Relight sequence integrity (bug fix, Anime Relight): a corrupt/unreadable frame file in a job sequence was silently skipped, so every later frame shifted one slot earlier — source and passes fell out of alignment, the render came out one frame short and renumbered, and nothing warned. Corrupt slots now keep their index: a corrupt source or pass frame holds the previous frame (passes stay aligned) with a named warning, a corrupt FIRST source frame fails naming the file and the fix instead of a misleading "no source" error, and pass-length mismatches (shorter pass held, longer pass extras ignored) warn instead of passing silently. Sequence order is now natural numeric order everywhere — frame_10000 sorted before frame_9999, so any job past 9999 frames relit and played out of order
- Integrity report + player robustness (feature, Anime Relight/Stage & Looks): every relight record (and relight_settings.json) now carries an integrity block — source frame count, per-pass frame counts, and each corrupt frame's pass/index/file — and the Relight tab status line shows the warnings instead of burying them. The job player no longer 500s on a corrupt/hand-edited manifest.json (non-object manifest/exports, bool fps, negative frame count all degrade to sane defaults), and frame-index validation is shared across Relight/Stage/Looks: frame=inf previously raised OverflowError past the clean-400 handler, and text frame numbers from query/form values are now accepted

## v0.126.0 — 2026-12-11

- Odd-dimension video output (bug fix, Generate Passes/Anime Relight): libx264/libx265 in yuv420p reject odd width or height outright, so a common 853x479 clip — or any max-width scale landing on an odd height — generated every pass and then produced no movie at all, with only a misleading "could not encode (is ffmpeg installed?)" warning; a video-mode relight render failed the same way after rendering every frame. H.264/H.265 encodes now pad one black row/column (picture stays top-left aligned for compositing; libx265's 16px minimum is padded too), while ProRes/VP9 keep the exact frame size as before. Encode failures now report ffmpeg's real error (or that ffmpeg is missing) in Generate and Relight instead of guessing
- Padding transparency (feature, Generate Passes): preflight warns before any model work when the chosen codec cannot encode the frame size exactly ("h264 cannot encode 853x479 exactly: frames will be padded to 854x480 in the movie; choose ProRes/VP9 or sequence output for the exact size"), info.video_resolution carries the actual movie size, and manifest.json records exports.video_resolution so AE/Blender round-trips know the movie is one row/column larger than the passes

## v0.125.0 — 2026-12-11

- Generate settings persistence (bug fix, Generate Passes): settings.json has carried the Output Module choices (mode, EXR companion, image format, container, codec, CRF, export FPS, profile) since v0.117.0, but desktop generate never wrote them and the renderer never restored them — every launch silently reset to sequence/PNG/MP4/H.264/CRF 18, so a user who dialled in MOV/ProRes got a PNG sequence next session with no explanation. Generate now persists the validated choices (the requested mode, so a still image forcing sequence for one job does not overwrite a standing video preference), changing any Output Module/profile control saves immediately, and startup restores every control. Desktop numeric coercion also silently produced wrong output: an explicit CRF 0 (lossless, the UI minimum) became 18 via `int(value or 18)`, clearing the CRF field sent Number("") === 0 (silent lossless), a negative trim start passed preflight and failed only after model installs, bool/string/fractional values truncated or crashed unclearly, and export FPS accepted NaN/10000 despite the 240 cap. All numeric generate fields are now validated once before preflight/model installs, rejecting nonsense with the field and fix named; CRF 0 is honoured end to end
- Settings repair warnings + restored-settings note (feature, Generate Passes): corrupt/hand-edited settings.json values (unknown output mode, CRF 999, prores-in-MP4, wrong types, unreadable file) were repaired silently, so the app generated with different settings than the file said and never explained why. Validation now collects a plain-language warning per repair, /api/status serves them as settings_warnings, and the Generate tab shows a "Restored Generate settings: video · MOV/prores · CRF 0 · FPS source" note, appending exactly what was repaired on load when anything was

## v0.124.0 — 2026-12-11

- Output naming robustness (bug fix, Generate Passes/Stage & Looks/AE): the default "<clip>_amvfx" job folder was the raw source stem, so a 250-char stem made a 256-char folder component (past the 255 limit — creation failed at export, after the whole generate), a 200-char accented stem was 406 UTF-8 bytes, stems with Windows-illegal characters (<>:"/\|?*, control chars) made uncreatable folders on Windows, and whitespace/dot-only stems made leading-space or hidden folders; explicit output paths were unchecked (preflight said OK for CON, "job. ", "a<b", a 260-char component, empty and root), and the version collision policy appended "_2" past the limit (254 → 256). Derived names (desktop, AE CEP/ScriptUI panels, Looks "_look.png") are now sanitised deterministically in amvfx/naming.py (mirrored in the AE panels, hash parity verified): safe names are byte-for-byte unchanged so existing jobs/resume keep hitting, sanitised/truncated names carry a short hash of the original so distinct clips never silently merge, and components are bounded in both UTF-16 units and UTF-8 bytes. Explicit output paths are validated, never rewritten — reserved device names (CON/PRN/AUX/NUL/COM0-9/LPT0-9, with/without extension), trailing dot/space, illegal chars, >255 components, empty and root now fail in preflight/pipeline before any decode or model work, naming the fix; an existing exotic parent folder on this OS is a warning, not a block
- Exact output preview before generate (feature, Generate Passes): preflight now resolves the Output Module and collision policy exactly as generate will and reports the real output folder plus example filenames (info.output_preview; the progress summary line shows "-> <folder> (e.g. source/frame_0000.png, manifest.json)"), so a sanitised/truncated/versioned folder name is visible before model installs, never a surprise at export; manifest.json records exports.job_folder, the actual folder name used

## v0.123.0 — 2026-12-11

- AE Library/import read every Output Module mode (bug fix + feature, Anime Relight/AE round-trip): the CEP panel, its ExtendScript host and the ScriptUI panel scanned only PNG sequences and per-pass .mp4 files, so a ProRes .mov, VP9 .webm/.mkv, JPEG/TIFF-sequence or EXR-mode job read as "no passes found", a video-mode relight (relit.mp4, no relit/ folder) could not be imported at all, library cards showed broken thumbnails, the frame scrubber counted 0 frames for video jobs, and AE conformed imported sequences to its default fps instead of the job's. Import is now manifest-driven (declared per-pass movie in its exact container, declared image format so stale frames never mix, multi-layer EXR sequence imported for EXR jobs, sequence fps conformed to manifest fps, comp fps/duration from the manifest) with a filesystem fallback for pre-manifest jobs; relit import accepts relit/ sequence or relit.mp4; the panel scan, frame count, library thumbnails (first real frame or per-pass movie, EXR placeholder card, output mode in the meta line) and the preview-failure fallback (real 0-based frame file, any format — it asked for frame+1 as .png) all follow the same rules. Contract tests pin the AE extension sets to the engine's container/image matrix so they cannot drift again

## v0.122.0 — 2026-12-11

- Generate resume/cache (bug fix + feature, Generate Passes): re-running an identical job into the same "<clip>_amvfx" folder re-burned the full model generate — and desktop re-checked/repaired model installs first — even when a complete job already sat there; the manifest also recorded only the input basename, so two different clips sharing a name were indistinguishable. manifest.json now stores a request fingerprint (input size+mtime plus every output-deciding setting: profile, passes, alpha backend/quality, trim, output mode/format/container/codec/CRF, device). A re-run reuses the job only when the fingerprint matches exactly AND every claimed file exists non-empty (sequence frames, per-pass movies, EXR); desktop then skips the model check too and the status line says the job was reused. A partial/interrupted job, changed settings or input, or a pre-fingerprint manifest regenerates with the exact reason in progress (missing file / changed keys named) instead of a mysterious full re-run. Desktop Generate gains the reuse checkbox (on by default), CLI gains --no-resume; version/fail collision policies never resume. Remaining WIP: AE Library for video-mode jobs

## v0.121.0 — 2026-12-11

- Models truth (bug fix): a model counted as "installed" if ANY non-zero file sat in its snapshot — an interrupted download leaving only README/config, a .incomplete blob beside the weights, or a broken weight link all read as installed, then Generate failed on it; and the "Reinstall / verify" button short-circuited as already-installed without verifying anything. Now model_state reports missing / partial / installed (installed requires real weight files, no incomplete or broken/empty files), partial models count as missing so Generate auto-repairs them, install resumes a partial download instead of skipping it, Reinstall/verify actually re-checks against the repo, and a download that ends still-partial errors plainly instead of claiming success
- Models repair/remove/readiness (feature): the Models tab shows partial-download pills with the reason, on-disk size (shared blobs counted once) and a Repair (resume download) button; a Remove button deletes only that model's cache folder (validated inside the HF cache, neighbours/settings/presets untouched, freed size reported); Lite/GPU profile readiness (ready, or which models are missing/partial, GPU deps included) is shown in the status line and served by /api/models. Remaining WIP: AE Library for video-mode jobs, resume/cache

## v0.120.0 — 2026-12-11

- Stage & Looks read generated jobs (bug fix + feature): Character Stage accepted still files only, so a video-mode job (per-pass movies, no PNG folders) could not be staged at all, its alpha/depth passes were never picked up automatically, and pasting a job folder into Looks failed with "Could not read image". Now /api/stage accepts a job folder (or job_dir) as the character — source + alpha + depth of one clamped frame, sequence or video mode — and a job folder as the plate; a job with no alpha pass stages as fully opaque with a plain warning instead of silently, and empty jobs / bad frame indexes are clean errors naming the fix. Looks previews and apply likewise accept a job folder + frame (apply writes look_frame_NNNN.png beside the passes, source frames untouched). Desktop Stage & Looks gains "Use Relight job" buttons and frame pickers, and the status line reports frame, alpha/depth provenance and warnings. Remaining WIP: AE Library for video-mode jobs, resume/cache

## v0.119.0 — 2026-12-11

- Anime Relight streaming reads (bug fix): the live scrub preview and preset previews decoded EVERY frame of EVERY pass to show one frame, and a full relight held all pass frames in memory — scrubbing or rendering a long job re-read/held the whole job. Now read_pass_frame/pass_frame_count decode only the requested frame (sequence file or movie seek, clamped), preset previews read frame 1 only, and relight_job streams source+passes frame-by-frame in bounded memory (a shorter pass holds its last frame, as before) with per-frame cancellation wired to the desktop Cancel button
- Anime Relight exclusive output (feature, Output Module rules): relight used to write BOTH relit/frame_*.png AND relit.mp4, encoded at a hardcoded 24 fps whatever the job's real fps. Now output_mode is sequence (default) OR video (relit.mp4 only, temp frames removed, never a second export), a single-frame job forces sequence with a warning, switching modes removes the previous mode's managed output and stale sequence tails (unrelated files untouched), and the encode uses the manifest fps (sanitised). Desktop Relight tab gains the Output selector, CLI gains --output-mode, relight_settings.json records mode/fps/warnings. Remaining WIP: AE Library/Stage & Looks for video-mode jobs, resume/cache

## v0.118.0 — 2026-12-11

- Generate output-folder collision policy (bug fix + feature, Generate Passes): re-running into the same "<clip>_amvfx" folder used to leave the previous job's extra frames, dropped pass folders and per-pass movies beside the new manifest — relight/player/AE read a chimera of two jobs, and a video-mode re-run silently kept its old sequence (the second export the Output Module forbids). Now overwrite (default) removes only AMVFX-managed outputs at export time, after generation succeeds, so a cancelled/failed run leaves the old job intact and unrelated files in the folder are never touched; version writes to a free _2/_3 sibling; fail refuses an existing job folder before any decode/model work. Desktop Generate gains the selector (resolved before preflight/model installs), CLI gains --collision, and manifest.json records the policy, requested/actual output folder and how many stale files were removed
- desktop player reads JPEG/TIFF-sequence and video-mode jobs (bug fix, Anime Relight): job-frames globbed only frame_*.png, so a JPEG/TIFF job loaded as an empty player and a video-mode job never played; it now prefers the manifest's declared image format (stale frames of another format never mix in) and returns the per-pass movie for video jobs, which the relight player plays with live relight on top. Remaining WIP: AE Library/Stage & Looks for video-mode jobs, resume/cache

## v0.117.0 — 2026-12-11

- Output Module (WIP, Generate Passes): one exclusive primary output — Image Sequence (default, forced for stills) OR per-pass Video (video input only, temp frames never left as a second sequence) OR multi-layer EXR; EXR otherwise rides along only as an explicitly chosen companion. The old default (PNG sequences + videos + EXR all at once, plus a duplicate PNG mirror next to JPEG/TIFF sequences) is gone; legacy export flags still map, asking for sequence+video now errors with the migration named, and manifest.json records output_mode, the exact files, and warnings (JPEG unsuitable for data passes, ProRes CRF inapplicable, no alpha channel in video codecs)
- container/codec matrix (bug fix): ProRes-in-MP4, H.264-in-WebM, VP9-in-MOV and friends used to be accepted, burn the whole generate, then fail inside ffmpeg as a warning; pipeline, desktop (before preflight/model installs), CLI and encode_video now reject invalid pairs up front naming the valid homes, stored settings with an invalid pair migrate to the container's default codec, and the desktop Generate tab shows only the controls for the chosen mode, disables invalid codecs/CRF-for-ProRes, and states exactly which files will be produced. Encodes now tag BT.709 colour and hvc1 for HEVC in MP4/MOV so AE/QuickTime interpret them correctly
- Anime Relight reads video-mode and JPEG/TIFF-sequence jobs (per-pass movie or jpg/tif frames, 16-bit TIFF normalised) instead of demanding PNG folders; CLI gains --output-mode/--exr/--image-format/--video-container/--video-codec/--video-crf. Remaining WIP: AE Library/player/Stage still assume PNG sequences for video-mode jobs

## v0.116.0 — 2026-12-11

- Generate preflight (bug fix): a missing/undecodable input, an output path that is a file or unwritable, a trim range past the end of the video, or a missing onnxruntime/torch dependency used to surface only after profile models had been installed/downloaded and minutes of work had burned; desktop generate now preflights first (input decode probe, resolution/fps/frame estimate, output writability + disk space, dependency and device-provider truth, ffmpeg/EXR availability) and fails in seconds with the fix named, warnings ride into progress and manifest.json, and a new POST /api/preflight exposes the same report
- Generate cancellation (feature): long jobs are now cancellable — the pipeline checks a cancel event at every frame of every model stage and during export, POST /api/job/cancel stops a desktop job at the next frame checkpoint with a truthful "cancelled" status (no manifest is written for a cancelled run, so partial files are never mistaken for a finished job), and every desktop progress bar gains a Cancel button

## v0.115.0 — 2026-12-11

- Generate Passes device truth (bug fix): ONNX depth/alpha no longer force CPUExecutionProvider — sessions now pick CUDA > DirectML > CoreML > CPU from what the installed onnxruntime actually reports, a broken GPU provider falls back to CPU with the reason recorded (never labelled GPU), and the session cache is keyed by provider so switching device can't reuse the wrong session; Marigold/MoGe torch device selection is CUDA > MPS > CPU with the same explicit fallback reasons
- Generate Passes progress (bug fix): every model stage (depth, alpha, intrinsics, normals) now reports frame i/N with elapsed time, stage ETA and a real progress fraction instead of one stage message then silence — a long alpha stage no longer looks hung; provenance and manifest.json record the actual provider/device used and any fallback reason
- alpha-quality wired (bug fix): desktop GPU-profile generate now actually uses the BiRefNet 1024 model it installs (it was downloaded but never passed alpha_quality); Generate tab gains a Device selector (Auto/GPU/CPU), a High-quality alpha checkbox (auto-on for GPU profile), and a detected-device line naming the real ONNX provider and torch device; CLI gains --device auto|cpu|gpu

## v0.114.0 — 2026-12-11

- AMV Looks Pack moths (WIP): looks gain a spatial moths field — pale night moths fluttering through the frame, each a seeded pair of cream wing ellipses angled like a shallow V around a dark body, wings semi-translucent so the scene shows through, strength scaling count and opacity, the seed re-fluttering them per frame in sequences (same seed, same moths) — with a new Mothlight built-in (72 built-ins now), a moths slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Magic Bullet Film joins detection — it unlocks a Film stock grade preset (a film-stock emulation pass for the finished composite, finished with a Deep Glow pass when installed); locked, it names Magic Bullet Film as the plugin needed
- bug fix (changelog headings): a build-metadata heading ("## v0.114.0+build5 — 2026-12-11", "## v0.114.0-rc.1+exp.2 — 2026-12-11") polluted the date, so Updates > Latest Update and Archive showed "+build5 — 2026-12-11" as the date and dropped the metadata from the version; the metadata now stays on the version and the real date is kept

## v0.113.0 — 2026-12-11

- AMV Looks Pack cobwebs (WIP): looks gain a spatial cobwebs field — dusty webs strung in the frame corners, seeded radial strands fanning from each corner plus sagging concentric arcs between them, drawn as soft pale-grey threads fading with distance from the corner, strength scaling reach and opacity, the seed re-stringing the webs per frame in sequences (same seed, same cobwebs) — with a new Cobweb Corner built-in (71 built-ins now), a cobwebs slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Magic Bullet Renoiser joins detection — it unlocks a Renoiser clean plate preset (a denoise pass for the finished composite that keeps grain character while cleaning noise, finished with a Deep Glow pass when installed); locked, it names Magic Bullet Renoiser as the plugin needed
- bug fix (changelog headings): a prerelease-suffix heading ("## v0.113.0-beta — 2026-12-11", "## v0.113.0-rc.1 — 2026-12-11") was read as the date separator, so Updates > Latest Update and Archive showed "beta — 2026-12-11" as the date and dropped the suffix from the version; the suffix now stays on the version and the real date is kept

## v0.112.0 — 2026-12-11

- AMV Looks Pack dew (WIP): looks gain a spatial dew field — morning dewdrops scattered across the frame, each a seeded pale blue-green lens with a bright upper-left highlight and a darker lower rim so they read as water beads, strength scaling count and opacity, the seed re-scattering them per frame in sequences (same seed, same dew) — with a new Dewdrop Dawn built-in (70 built-ins now), a dew slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Magic Bullet Mojo joins detection — it unlocks a Mojo blockbuster grade preset (a teal-and-orange blockbuster grade for the finished composite, finished with a Deep Glow pass when installed); locked, it names Magic Bullet Mojo as the plugin needed
- bug fix (changelog headings): a semicolon, middle-dot, bullet, slash or tilde separator heading ("## v0.112.0; 2026-12-11", "## v0.112.0 · 2026-12-11", "## v0.112.0 • 2026-12-11", "## v0.112.0 / 2026-12-11", "## v0.112.0 ~ 2026-12-11") polluted the date with the separator, so Updates > Latest Update and Archive showed a broken date; those separators are now accepted like a dash

## v0.111.0 — 2026-12-11

- AMV Looks Pack frost (WIP): looks gain a spatial frost field — crystalline frost creeping in from the frame edges, a seeded noise field thresholded by distance to the nearest edge so feathery pale-blue crystals reach furthest at the corners and thin toward the centre, strength scaling reach and opacity, the seed re-growing the pattern per frame in sequences (same seed, same frost) — with a new Frostbite Frame built-in (69 built-ins now), a frost slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Magic Bullet Cosmo joins detection — it unlocks a Cosmo skin finish preset (a Cosmo skin-smoothing pass for character close-ups, finished with a Deep Glow pass when installed); locked, it names Magic Bullet Cosmo as the plugin needed
- bug fix (changelog headings): a colon, comma or pipe separator heading ("## v0.111.0: 2026-12-11", "## v0.111.0, 2026-12-11", "## v0.111.0 | 2026-12-11") failed the heading match entirely or polluted the date with the pipe, so that release vanished from Updates > Latest Update and Archive or showed a broken date; those separators are now accepted like a dash

## v0.110.0 — 2026-12-11

- AMV Looks Pack icicles (WIP): looks gain a spatial icicles field — tapered ice spikes hanging from the top edge, each a seeded-length cone narrowing to a bright tip with a pale centre ridge and icy blue body, scattered along the top by a seeded RNG, strength scaling count and opacity, the seed re-scattering them per frame in sequences (same seed, same icicles) — with a new Icicle Cathedral built-in (68 built-ins now), an icicles slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): The Foundry Keylight joins detection — it unlocks a Keylight finish preset (a Keylight key with screen-colour cleanup for green/blue-screen character plates, finished with a Deep Glow pass when installed); locked, it names Keylight as the plugin needed
- bug fix (changelog headings): a spelled-out prefix heading ("## Version 0.110.0 — 2026-12-11" or "## Release v0.110.0 — 2026-12-11") failed the heading match entirely, so that release and its items vanished from Updates > Latest Update and Archive; the prefix word is now skipped before the version

## v0.109.0 — 2026-12-11

- AMV Looks Pack snowflakes (WIP): looks gain a spatial snowflakes field — six-armed crystalline flakes drifting across the frame, each a bright icy core with six radiating arms and chevron branches, rotated on a seeded heading, scattered by a seeded RNG, strength scaling count and opacity, the seed re-scattering and re-rotating them per frame in sequences (same seed, same snowflakes) — with a new Snowflake Waltz built-in (67 built-ins now), a snowflakes slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Boris FX Particle Illusion joins detection — it unlocks a Particle Illusion burst preset (an emitter burst anchored to the alpha-isolated character for impact and transformation beats, with a Deep Glow finish when installed); locked, it names Boris FX Particle Illusion as the plugin needed
- bug fix (changelog headings): a Keep-a-Changelog style heading with a bracketed version ("## [v0.109.0] - 2026-12-11") failed the heading match entirely, so that release and its items vanished from Updates > Latest Update and Archive; the brackets are now stripped and a bracketed date is unwrapped likewise

## v0.108.0 — 2026-12-11

- AMV Looks Pack seashells (WIP): looks gain a spatial seashells field — fan shells scattered along the lower frame, each a ribbed fan wedge in cream and blush pink with radiating darker ribs and a pale hinge, tilted on a seeded heading, scattered by a seeded RNG, strength scaling count and opacity, the seed re-scattering and re-tilting them per frame in sequences (same seed, same seashells) — with a new Seashell Shore built-in (66 built-ins now), a seashells slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Boris FX Silhouette joins detection — it unlocks a Silhouette roto finish preset (a hand-finished roto matte tightening the AMVFX alpha edge for the relight composite, with a Deep Glow finish when installed); locked, it names Boris FX Silhouette as the plugin needed
- bug fix (changelog headings): a release heading with a parenthesised date ("## v0.108.0 (2026-12-11)") failed the heading match entirely, so that release and its items vanished from Updates > Latest Update and Archive; the parentheses are now stripped and the date inside is kept

## v0.107.0 — 2026-12-11

- AMV Looks Pack pinecones (WIP): looks gain a spatial pinecones field — brown cones tumbling through the frame, each a tapered oval body banded with darker scale arcs and a pale tip, tilted on a seeded heading, scattered by a seeded RNG, strength scaling count and opacity, the seed re-scattering and re-tilting them per frame in sequences (same seed, same pinecones) — with a new Pinecone Hollow built-in (65 built-ins now), a pinecones slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Knoll Light Factory (Maxon / Red Giant) joins detection — it unlocks a Knoll flare finish preset (a cinematic lens flare riding the relight's brightest highlight, with a Deep Glow finish when installed); locked, it names Knoll Light Factory as the plugin needed
- bug fix (changelog headings): a release heading left as "## v0.107.0 —" with the dash typed but the date never filled in failed the heading match entirely, so that release and its items vanished from Updates > Latest Update and Archive; a trailing dash with no date now parses with an empty date

## v0.106.0 — 2026-12-11

- AMV Looks Pack mushrooms (WIP): looks gain a spatial mushrooms field — toadstools sprouting along the lower frame, each a cream stem under a red domed cap dotted with pale spots and a slight seeded lean, scattered by a seeded RNG, strength scaling count and opacity, the seed re-scattering and re-leaning them per frame in sequences (same seed, same mushrooms) — with a new Toadstool Grove built-in (64 built-ins now), a mushrooms slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Goodbye Greenscreen (Plugin Everything) joins detection — it unlocks a Clean key composite preset (a clean green-screen key so the relit character drops onto the stage plate without spill or chatter, with a Deep Glow finish when installed); locked, it names Goodbye Greenscreen as the plugin needed
- bug fix (changelog headings): a release heading typed as "##v0.106.0" with no space after the hashes, or "## 0.106.0" with no v — both common hand-typed forms — failed the heading match entirely, so that release and its items vanished from Updates > Latest Update and Archive; both forms now parse, with the version normalised to carry its v

## v0.105.0 — 2026-12-11

- AMV Looks Pack acorns (WIP): looks gain a spatial acorns field — autumn acorns tumbling through the frame, each a tan teardrop nut with a pointed tip under a darker cap and short stem, tilted on a seeded heading, scattered by a seeded RNG, strength scaling count and opacity, the seed re-scattering and re-tilting them per frame in sequences (same seed, same acorns) — with a new Acorn Drop built-in (63 built-ins now), an acorns slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): VC Reflect (Video Copilot) joins detection — it unlocks a Floor reflection preset (a glossy floor reflection under the relit character so the stage plate reads as a polished surface, with a Shadow Studio contact shadow when installed); locked, it names VC Reflect as the plugin needed
- bug fix (changelog wrap): a changelog item hard-wrapped by an editor at a column, with the continuation line flush-left and unindented, silently lost its continuation in Updates > Latest Update and Archive because only indented lines counted as wrapped; a flush-left line directly after an item now joins it, while a blank line still breaks the wrap so a following paragraph is never glued on

## v0.104.0 — 2026-12-11

- AMV Looks Pack ladybugs (WIP): looks gain a spatial ladybugs field — round red shell domes crawling through the lower frame, each with a seeded heading, black spots scattered on the shell, a dark centre seam and head, scattered by a seeded RNG, strength scaling count and opacity, the seed re-scattering and re-heading them per frame in sequences (same seed, same ladybugs) — with a new Ladybug Meadow built-in (62 built-ins now), a ladybugs slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Quick Chromatic Aberration (Plugin Everything) joins detection — it unlocks a Chromatic fringe preset (lens-style colour fringing on the relit character so highlights split at the frame edges, with a Deep Glow finish when installed); locked, it names Quick Chromatic Aberration as the plugin needed, and the CEP panel lists it
- bug fix (changelog bullets): a changelog item written as a "+ item" plus bullet or indented "  - item" — both common editor autoformats — was silently dropped from, or glued onto the previous item in, Updates > Latest Update and Archive because the parser required a flush-left dash/star; plus and indented bullets now parse as their own items

## v0.103.0 — 2026-12-11

- AMV Looks Pack bees (WIP): looks gain a spatial bees field — plump honeybees drifting through the upper frame, each a golden oval abdomen banded with dark stripes along a seeded heading, a dark head and two translucent wings swept up either side, scattered by a seeded RNG, strength scaling count and opacity, the seed re-scattering and re-heading them per frame in sequences (same seed, same bees) — with a new Honeybee Drift built-in (61 built-ins now), a bees slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Real Glow (Plugin Everything) joins detection — it unlocks a Real glow finish preset (physically-shaped glow falloff on the relit character so rim lights and highlights bloom like a lens, with a Deep Glow finish when installed); locked, it names Real Glow as the plugin needed, and the CEP panel lists it
- bug fix (changelog bullets): a changelog item written with a tab after the dash or a star bullet — both common editor autoformats — was silently dropped from Updates > Latest Update and Archive because the parser required exactly "- "; tab and star bullets now parse like plain ones

## v0.102.0 — 2026-12-11

- AMV Looks Pack dragonflies (WIP): looks gain a spatial dragonflies field — slender jewel-toned dragonflies hovering in the upper frame, each a tapered abdomen along a seeded heading with two pairs of translucent swept-back wings and a bright head, tinted from a meadow palette and scattered by a seeded RNG, strength scaling count and opacity, the seed re-scattering and re-heading them per frame in sequences (same seed, same dragonflies) — with a new Dragonfly Meadow built-in (60 built-ins now), a dragonflies slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Color Vibrance (Video Copilot) joins detection — it unlocks a Vibrance grade preset (push muted colours on the relit character while skin and saturated costume tones stay protected, with a Deep Glow finish when installed); locked, it names Color Vibrance as the plugin needed, and the CEP panel lists it
- bug fix (changelog BOM): a UTF-8 byte-order mark at the start of CHANGELOG.md — Windows Notepad's default save — glued itself to the first heading, so the newest release vanished from Updates > Latest Update while older entries still parsed; the BOM is now stripped before parsing

## v0.101.0 — 2026-12-11

- AMV Looks Pack paper planes (WIP): looks gain a spatial paperplanes field — folded paper darts gliding across the upper frame, two shaded wings either side of a darker centre keel, nose along a seeded heading with a dashed wavy flight trail behind each tail, scattered by a seeded RNG, strength scaling count and opacity, the seed re-scattering and re-heading them per frame in sequences (same seed, same planes) — with a new Paper Plane Flight built-in (59 built-ins now), a paperplanes slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Beauty Box (Digital Anarchy) joins detection — it unlocks a Beauty pass preset (skin smoothed on the relit character while eyes, hair and line art stay crisp, with a Deep Glow finish when installed); locked, it names Beauty Box as the plugin needed, and the CEP panel lists it
- bug fix (changelog dates): a release heading dated with spaces — "## v0.101.0 — Dec 11, 2026" — failed the heading match entirely, so that release and its items vanished from Updates > Latest Update and Archive; the date is now read as the rest of the heading line

## v0.100.0 — 2026-12-11

- AMV Looks Pack pinwheels (WIP): looks gain a spatial pinwheels field — garden pinwheels in the upper frame, each six folded triangular blades alternating two festival tints around a bright hub on a thin stick, turned to a seeded angle and scattered by a seeded RNG, strength scaling count and opacity, the seed re-scattering and re-turning them per frame in sequences (same seed, same pinwheels) — with a new Pinwheel Garden built-in (58 built-ins now), a pinwheels slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Text Anarchy (Digital Anarchy) joins detection — it unlocks an Animated title preset (letters assemble, scatter and settle over the relit character on the beat, with a Deep Glow finish when installed); locked, it names Text Anarchy as the plugin needed, and the CEP panel lists it
- bug fix (updater local version): a corrupt or unreadable VERSION file — binary bytes from a bad unzip, a locked file — raised UnicodeDecodeError/OSError and killed the whole update check before it started; it now falls back to the packaged version, and replacement-character garbage is never reported as a version

## v0.99.0 — 2026-12-11

- AMV Looks Pack kites (WIP): looks gain a spatial kites field — diamond festival kites in the upper frame, each a two-tone sail with cross spars and a wavy tail strung with little bows, tinted from a festival palette and scattered by a seeded RNG, strength scaling count and opacity, the seed re-scattering them per frame in sequences (same seed, same kites) — with a new Kite Festival built-in (57 built-ins now), a kites slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Ray Dynamic Color joins detection — it unlocks a Palette grade preset (grade the relit character from a saved palette so light gels, look tint and title colours pull from one palette, with a Deep Glow finish when installed); locked, it names Ray Dynamic Color as the plugin needed, and the CEP panel lists it
- bug fix (updater model changes): the v0.98.0 malformed-manifest fix missed the removed-model branch — a removed model whose old entry was a string or list still crashed the model-change diff with a raw AttributeError; removed entries now go through the same guard and still produce their notice

## v0.98.0 — 2026-12-11

- AMV Looks Pack balloons (WIP): looks gain a spatial balloons field — glossy party balloons drifting in the upper frame, each an ellipse body with a soft edge, specular highlight, knot and thin wavy string, tinted from a party palette and scattered by a seeded RNG, strength scaling count and opacity, the seed re-scattering them per frame in sequences (same seed, same balloons) — with a new Balloon Party built-in (56 built-ins now), a balloons slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Flow joins detection — it unlocks an Ease-curve keyframes preset (apply saved Flow ease curves to the relight and camera keyframes so light moves and pushes ease like hand-tuned graph-editor curves, with an Animation Composer transition finish when installed); locked, it names Flow as the plugin needed, and the CEP panel lists it
- bug fix (updater model changes): a hand-edited or corrupt models.json — local or remote — whose "models" or a model entry was a string or list crashed the model-change diff with a raw AttributeError; malformed shapes now read as empty and well-formed entries still produce their added/replaced/removed notices

## v0.97.0 — 2026-12-11

- AMV Looks Pack fireworks (WIP): looks gain a spatial fireworks field — radial spark bursts in the upper frame, each a bright core with sharp spokes fading outward, a shell ring and a soft halo, tinted from a small palette and scattered by a seeded RNG, strength scaling burst count and opacity, the seed re-scattering them per frame in sequences (same seed, same fireworks) — with a new Fireworks Night built-in (55 built-ins now), a fireworks slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Unmult joins detection — it unlocks a Black-background composite preset (drop the black background out of a glow, fire or light overlay so it composites cleanly over the relit character, with a Deep Glow finish when installed); locked, it names Unmult as the plugin needed, and the CEP panel lists it
- bug fix (updater recent commits): a commits payload with wrong field types — a non-string sha, message or date, or a non-dict commit/committer from a proxy, mock or changed API — crashed the update check's changelog fetch with a raw AttributeError/TypeError, breaking its never-raises promise; fields are now coerced defensively and good entries still parse

## v0.96.0 — 2026-12-11

- AMV Looks Pack comet shower (WIP): looks gain a spatial comets field — shooting stars streaking down-right across the upper frame, each a bright cool white-blue head with a long fading tail behind it, scattered by a seeded RNG, strength scaling count and opacity, the seed re-scattering them per frame in sequences (same seed, same comets) — with a new Comet Shower built-in (54 built-ins now), a comets slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): BeatEdit joins detection — it unlocks a Beat-sync markers preset (detect the song's beats and drop markers on them so relight pulses, look changes and cuts land on the beat, with a Trapcode Sound Keys audio-reactive finish when installed); locked, it names BeatEdit as the plugin needed, and the CEP panel lists it
- bug fix (updater version parsing): a version chunk with more than Python's 4300-digit integer limit (a corrupt or hostile VERSION file) crashed the update check with a raw ValueError; digit runs are now capped before parsing, keeping their leading digits so ordering still reads correctly

## v0.95.0 — 2026-12-11

- AMV Looks Pack sky lanterns (WIP): looks gain a spatial lanterns field — warm paper lanterns with a bright flame core and soft halo drifting up into a night sky, nearer (lower) lanterns larger and brighter, scattered by a seeded RNG, strength scaling count and opacity, the seed re-scattering them per frame in sequences (same seed, same lanterns) — with a new Sky Lanterns built-in (53 built-ins now), a lanterns slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Dehancer joins detection — it unlocks a Dehancer film grade preset (photochemical film emulation over the relit character — halation, bloom, grain and print colour in one pass, with a Deep Glow finish when installed); locked, it names Dehancer as the plugin needed, and the CEP panel lists it
- bug fix (updater version parsing): a prerelease/build suffix merged into the patch number — "0.94.0-rc1" parsed as 0.94.1, newer than the 0.94.0 release, so the updater would offer that phantom update forever (same for "+build5"); suffixes are now cut before parsing, and superscript digits (which pass isdigit() but crash int()) no longer kill the update check

## v0.94.0 — 2026-12-11

- AMV Looks Pack northern lights (WIP): looks gain a spatial aurora field — wavy green-to-violet curtains across the upper frame with fine ray striations, brightness falling off below the seeded curtain edge so the character stays clear, strength scaling opacity, the seed shifting the curtain per frame in sequences (same seed, same aurora) — with a new Northern Lights built-in (52 built-ins now), an aurora slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): FilmConvert joins detection — it unlocks a film-stock grade preset (film-stock emulation over the relit character, with a Deep Glow finish when installed); locked, it names FilmConvert as the plugin needed, and the CEP panel lists it
- bug fix (plugin detection): an effect name carrying control characters or lone surrogates internally (e.g. "Deep\nGlow" in hand-edited panel JSON) normalised to a match and reached the CEP host as that literal matchName — a dead Apply, and a surrogate crashes UTF-8 writes; such a field now reads as absent instead of being rewritten into a fabricated name

## v0.93.0 — 2026-12-11

- AMV Looks Pack morning mist (WIP): looks gain a spatial mist field — soft pale fog bands pooling low in frame so the character's feet sink into mist while the face stays clear, density undulating in seeded horizontal bands, strength scaling opacity, the seed shifting the bands per frame in sequences (same seed, same mist) — with a new Morning Mist built-in (51 built-ins now), a mist slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Data Glitch (Rowbyte) joins detection — it unlocks a data-glitch cut preset (datamosh-style glitch burst smearing the relit character into the next shot on the beat, with a Deep Glow finish when installed); locked, it names Data Glitch as the plugin needed, and the CEP panel lists it
- bug fix (accent colour): an accent value with a trailing newline ("#aabbcc" plus newline, e.g. pasted or hand-edited) passed validation — the regex end-anchor also matches before a final newline — and the newline was stored into the setting; accent colours now must match exactly, anything else falls back to the default

## v0.92.0 — 2026-12-11

- AMV Looks Pack spring pollen (WIP): looks gain a spatial pollen field — soft yellow-green specks drifting through sunlit air, slightly larger and more saturated than dust motes, scattered by a seeded RNG, strength scaling count and opacity, the seed re-scattering them per frame in sequences (same seed, same pollen) — with a new Spring Pollen built-in (50 built-ins now), a pollen slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): GEOlayers (aescripts + aeplugins) joins detection — it unlocks an animated map backdrop preset (routes, pins and labels drawing on behind the relit character as the edit travels, with a Deep Glow finish when installed); locked, it names GEOlayers as the plugin needed, and the CEP panel lists it
- bug fix (deeply nested preset settings): preset settings nested thousands of levels deep (hand-edited or imported) crashed the save with a bare RecursionError instead of a plain refusal; settings deeper than 64 levels now refuse with a clear error and existing presets stay untouched

## v0.91.0 — 2026-12-11

- AMV Looks Pack dust motes (WIP): looks gain a spatial dust field — tiny soft warm-white specks drifting as if in a shaft of window light, sizes and brightness varied by a seeded RNG, strength scaling count and opacity, the seed re-scattering them per frame in sequences (same seed, same motes) — with a new Dust Motes built-in (49 built-ins now), a dust slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Displacer Pro (Plugin Everything) joins detection — it unlocks a depth-displacement preset (warp the relit character / plate driven by the AMVFX depth pass, heat-haze / water / dream-warp distortion following scene depth, with a Deep Glow finish when installed); locked, it names Displacer Pro as the plugin needed, and the CEP panel lists it
- bug fix (look names): saving a custom look cleans its name ("My  Look" is stored as "My Look"), but find/export/delete and built-in lookup only stripped the ends — a pasted newline or double space silently missed the look it plainly named, and delete left it in place; lookups now clean names exactly like save does

## v0.90.0 — 2026-12-11

- AMV Looks Pack rising embers (WIP): looks gain a spatial embers field — warm sparks with a bright yellow-orange core and soft red halo, denser toward the bottom of frame as if rising from a fire below, scattered by a seeded RNG, strength scaling count and opacity, the seed re-scattering them per frame in sequences (same seed, same embers) — with a new Rising Embers built-in (48 built-ins now), an embers slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Shadow Studio (Plugin Everything) joins detection — it unlocks a Shadow Studio ground-shadow preset (soft diffuse cast shadow from the character alpha grounding the relit character on the plate, falling away from the key light, with a Deep Glow finish when installed); locked, it names Shadow Studio as the plugin needed, and the CEP panel lists it
- bug fix (import user data): importing a full user-data backup wrote custom presets raw, bypassing every preset guard — a lone-surrogate name crashed the UTF-8 write, Infinity settings wrote invalid JSON, and case-duplicate names both landed so the reload silently dropped one; imported presets now go through the same save path as everywhere else, with corrupt entries dropped and good ones landing cleaned

## v0.89.0 — 2026-12-11

- AMV Looks Pack floating feathers (WIP): looks gain a spatial feathers field — tapered vanes either side of a pale central shaft, tilted as if drifting in white/pastel tones, scattered by a seeded RNG, strength scaling count and opacity, the seed re-scattering them per frame in sequences (same seed, same feathers) — with a new Floating Feathers built-in (47 built-ins now), a feathers slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Animation Composer (Mister Horse) joins detection — it unlocks an Animation Composer transitions preset (preset transitions and text animations cut the relit character in and out on the beat, with a Deep Glow finish when installed); locked, it names Animation Composer as the plugin needed, and the CEP panel lists it
- bug fix (custom preset settings): preset settings were written to custom_presets.json unchecked — a set, bytes or a numpy scalar from the relight code crashed the save with a bare TypeError, Infinity/NaN wrote invalid JSON other parsers reject, int keys silently changed type on reload, and a circular reference blew up mid-write; settings are now made JSON-safe before anything is written (tuples, numpy scalars and int keys convert losslessly, the rest refuse with a clear error and existing presets stay untouched)

## v0.88.0 — 2026-12-11

- AMV Looks Pack butterflies (WIP): looks gain a spatial butterflies field — paired ellipse wings in a blue/violet/pink/orange palette either side of a dark body, scattered by a seeded RNG, strength scaling count and opacity, the seed re-scattering them per frame in sequences (same seed, same butterflies) — with a new Butterfly Garden built-in (46 built-ins now), a butterflies slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Joysticks 'n Sliders (aescripts + aeplugins) joins detection — it unlocks a Joysticks face-rig preset (joystick and slider controllers drive the relit character's expressions from a few controls, with a Deep Glow finish when installed); locked, it names Joysticks 'n Sliders as the plugin needed, and the CEP panel lists it
- bug fix (custom preset names): relight preset names never got the cleaning look names did — a "\ud800" escape in an imported preset's name crashed the UTF-8 write of custom_presets.json with UnicodeEncodeError and control characters broke one-line preset lists; names now collapse surrogates/control characters to spaces on save, import and load, and save/delete/export match case-insensitively like custom looks (re-saving "Mine" as "MINE" no longer keeps both)

## v0.87.0 — 2026-12-11

- AMV Looks Pack golden stars (WIP): looks gain a spatial stars field — five-point gold star polygons scattered by a seeded RNG, strength scaling count and opacity, the seed re-scattering them per frame in sequences (same seed, same stars) — with a new Golden Stars built-in (45 built-ins now), a stars slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Limber (BattleAxe) joins detection — it unlocks a Limber limbs preset (IK arms and legs that bend at real joints over the relit character, with a Deep Glow finish when installed); locked, it names Limber as the plugin needed, and the CEP panel lists it
- bug fix (lone surrogates in .cube titles): a "\ud800" escape handed to write_cube as the title passed the control-character strip and crashed the UTF-8 write with UnicodeEncodeError (DEL passed too); titles now collapse lone surrogates and DEL to spaces, and 120-char truncation no longer leaves a trailing space

## v0.86.0 — 2026-12-11

- AMV Looks Pack floating hearts (WIP): looks gain a spatial hearts field — soft pink/red heart shapes scattered by a seeded RNG, strength scaling count and opacity, the seed re-scattering them per frame in sequences (same seed, same hearts) — with a new Sweet Hearts built-in (44 built-ins now), a hearts slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Overlord (BattleAxe) joins detection — it unlocks an Overlord vector shapes preset (Illustrator vector art brought into AE as native editable shape layers over the relit character, with a Deep Glow finish when installed); locked, it names Overlord as the plugin needed, and the CEP panel lists it
- bug fix (lone surrogates in look names): a "\ud800" escape in an imported preset's JSON survived name validation and crashed every UTF-8 write the name lands in — .cube TITLE, preset save — with UnicodeEncodeError; names now collapse lone surrogates to spaces like control characters, and 80-char truncation no longer leaves a trailing space

## v0.85.0 — 2026-12-11

- AMV Looks Pack party confetti (WIP): looks gain a spatial confetti field — small rotated paper rectangles in a bright palette, scattered by a seeded RNG, strength scaling count and opacity, the seed re-scattering them per frame in sequences (same seed, same confetti) — with a new Party Confetti built-in (43 built-ins now), a confetti slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): RubberHose (BattleAxe) joins detection — it unlocks a RubberHose limbs preset (bendy arms and legs that stretch, swing and pose in AE without a full bone rig, with a Deep Glow finish when installed); locked, it names RubberHose as the plugin needed, and the CEP panel lists it
- bug fix (control characters in look names): a newline or other control character inside an imported preset's name survived validation and broke every one-line surface the name lands on — preset lists, the .cube TITLE, log lines; names now collapse control characters and runs of whitespace to single spaces

## v0.84.0 — 2026-12-11

- AMV Looks Pack soap bubbles (WIP): looks gain a spatial bubbles field — bright thin rims, faint cyan interiors and upper-left specular highlights, scattered by a seeded RNG, strength scaling count and opacity, the seed re-scattering them per frame in sequences (same seed, same bubbles) — with a new Dream Bubbles built-in (42 built-ins now), a bubbles slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Duik (RxLab / Duduf) joins detection — it unlocks a Duik character-rig preset (rig the relit character's separated parts with bones, IK and controllers so hair, arms and props can be posed in AE, with a Deep Glow finish when installed); locked, it names Duik as the plugin needed, and the CEP panel lists it
- bug fix (array/memoryview look fields): a look field carrying a 1-element array only converted via NumPy's deprecated ndim>0-to-scalar path (a future NumPy errors, warnings-as-errors already did), and memoryview/bytearray values silently coerced like bytes; all are now refused plainly as non-numbers, while 0-d arrays and NumPy scalars stay valid

## v0.83.0 — 2026-12-11

- AMV Looks Pack glowing fireflies (WIP): looks gain a spatial fireflies field — warm yellow-green cores with a soft halo, each fly pulsing at its own phase, scattered by a seeded RNG, strength scaling count and opacity, the seed re-scattering the swarm per frame in sequences (same seed, same swarm) — with a new Firefly Night built-in (41 built-ins now), a fireflies slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Newton (Motion Boutique) joins detection — it unlocks a Newton physics-drop preset (drop relit props, letters or debris with real 2D physics so they land and settle on the ground plane, with a Deep Glow finish when installed); locked, it names Newton as the plugin needed, and the CEP panel lists it
- bug fix (huge-integer look crash): a look field carrying a huge integer (e.g. 10**400 from a hand-edited or imported preset) crashed validation with OverflowError from float(); it is finite and far out of range, so it now clamps by sign like any other out-of-range value

## v0.82.0 — 2026-12-11

- AMV Looks Pack falling autumn leaves (WIP): looks gain a spatial leaves field — warm gold-to-russet ellipses with a darker centre vein, scattered and rotated by a seeded RNG, strength scaling leaf count and opacity, the seed re-scattering them per frame in sequences (same seed, same fall) — with a new Autumn Leaves built-in (40 built-ins now), a leaves slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Lockdown (aescripts + aeplugins) joins detection — it unlocks a Lockdown surface-track preset (warp-track a sign, screen or wall in the plate so a relit element sticks through the camera move, with a Deep Glow finish when installed); locked, it names Lockdown as the plugin needed, and the CEP panel lists it
- bug fix (non-finite settings crash): a hand-edited settings.json carrying Infinity or 1e999 for an integer preference crashed update_settings with OverflowError (int(float("inf"))) and made load_settings silently drop every preference to defaults; non-finite values now fall back to that key's default like other bad values

## v0.81.0 — 2026-12-11

- AMV Looks Pack falling rain (WIP): looks gain a spatial rain field — thin pale-blue streaks slanted by a light wind, scattered by a seeded RNG, near drops longer and brighter and tails tapering, strength scaling streak count and opacity, the seed re-scattering them per frame in sequences (same seed, same fall) — with a new Rainy Day built-in (39 built-ins now), a rain slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Primatte Keyer (Maxon / Red Giant) joins detection — it unlocks a Primatte key preset (clean chroma key for the character plate before staging, spill suppression and edge refinement so hair keys without fringing, with a Deep Glow finish when installed); locked, it names Primatte Keyer as the plugin needed, and the CEP panel lists it
- bug fix (custom look name case): custom-look names are case-insensitive on find/load, but save/delete/export were not — re-saving "Mine" as "MINE" wrote both keys and the reload kept the first, so the new save silently vanished, deleting "mine" left "Mine" in place, and exporting "mine" refused a look find returned; all three now match case-insensitively (re-save replaces the case-variant)

## v0.80.0 — 2026-12-11

- AMV Looks Pack falling snow (WIP): looks gain a spatial snow field — soft white flakes scattered by a seeded RNG, near flakes bigger and brighter and far ones small, faint and a touch blue, strength scaling flake count and opacity, the seed re-scattering them per frame in sequences (same seed, same fall) — with a new Winter Snow built-in (38 built-ins now), a snow slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): VFX Supercomp (Maxon / Red Giant) joins detection — it unlocks a Supercomp finish preset (light wrap, edge blend and atmosphere so the staged character sits in the plate instead of on it, with a Deep Glow finish when installed); locked, it names VFX Supercomp as the plugin needed, and the CEP panel lists it
- bug fix (whitespace matchName applied): a whitespace-only matchName ("   ", hand-edited or partial panel JSON) passed the truthiness checks and reached the CEP host as a dead Apply, and a non-string matchName (123) was coerced into a matchName AE never reported; effect names are now kept only as real stripped strings, so such effects read locked with the detected-but-unfit message while a padded real name still applies, trimmed

## v0.79.0 — 2026-12-11

- AMV Looks Pack sakura petals (WIP): looks gain a spatial petals field — soft pink ellipses scattered by a seeded RNG, strength scaling petal count and opacity, the seed re-scattering them per frame in sequences (same seed, same fall), petal size scaling with the frame and colour varying from pale blush to deep pink — with a new Sakura Petals built-in (37 built-ins now), a petals slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Orb (Video Copilot) joins detection — it unlocks an Orb planet preset (a 3D sphere/planet behind the staged character, moon and planet-rise backdrops lit by the relight comp, with a Deep Glow finish when installed); detection keys on the VC matchName so AE's built-in Color Balance never false-positives, locked it names Orb as the plugin needed, and the CEP panel lists it
- bug fix (matchName-less effect applied): an effect with a display name but no matchName (hand-edited or partial panel JSON) could be picked as a preset's apply target, handing the CEP host an empty matchName and a dead Apply; such effects are now skipped when picking, so the preset reads locked with the detected-but-unfit message while a real effect beside it still applies

## v0.78.0 — 2026-12-11

- AMV Looks Pack shoujo sparkles (WIP): looks gain a spatial sparkle field — four-point star glints planted on the brightest highlight in each grid cell, arms fading with distance and diagonals shorter and dimmer, a highlight needing to clear an absolute floor and stand out from the frame mean so flat frames (even flat white) stay unchanged — with a new Shoujo Sparkle built-in (36 built-ins now), a sparkle slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Stardust (Superluminal) joins detection — it unlocks a Stardust particles preset (node-based 3D particles orbiting the staged character, sparkle fields and petal/ember drifts, with a Deep Glow finish when installed); locked, it names Stardust as the plugin needed, and the CEP panel lists it
- bug fix (stale detection flag): a hand-edited or stale detection mapping whose "detected" flag disagreed with its effects made the summary list a plugin missing while its presets were available (or claim a plugin nothing could apply), and nameless effects could be applied as an empty matchName; detected is now derived from the effects actually reported and nameless effects are dropped

## v0.77.0 — 2026-12-11

- AMV Looks Pack mirror floor (WIP): looks gain a spatial reflect field — the bottom band (up to ~28% of frame height) blends toward the frame flipped about the horizon row, strongest at the horizon and fading with depth like a glossy stage floor so the character stands on their own reflection, a flat frame staying unchanged — with a new Mirror Floor built-in (35 built-ins now), a reflect slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Heat Distortion (Video Copilot) joins detection — it unlocks a Heat shimmer preset (animated heat-haze distortion rising through the relit comp, the fire/explosion AMV accent, with a Deep Glow finish when installed); locked, it names Heat Distortion as the plugin needed, and the CEP panel lists it
- bug fix (partial plugin detection): a partial or hand-edited detection mapping (older panel JSON) crashed the plugin summary/availability with a raw AttributeError/KeyError, and an empty detection reported nothing missing at all; missing plugins now read as not detected, unknown ids from a newer registry are not reported, and junk shapes refuse plainly with ValueError

## v0.76.0 — 2026-12-11

- AMV Looks Pack cinema bars (WIP): looks gain a spatial letterbox field — pure-black cinematic bars top and bottom (up to ~14% of frame height each, the 2.39:1-in-16:9 crop), applied last so grain and glow never speckle the bars, with a one-row feathered edge and the centre of frame untouched — with a new Cinema Bars built-in (34 built-ins now), a letterbox slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Trapcode Horizon joins detection — it unlocks a Horizon sky backdrop preset (a generated sky/environment behind the staged character so the relight has a world to sit in instead of a flat plate); locked, it names Trapcode Horizon as the plugin needed, and the CEP panel lists it
- bug fix (8/16-bit LUTs graded white): a uint8/uint16 LUT handed to apply_lut fell through to the float clip, so every entry above 1.0 applied as clipped white instead of its real value; uint8 now scales by 255 and uint16 by 65535 (mirroring image handling), and other integer dtypes (whose range is ambiguous) are refused plainly instead of clipping

## v0.75.0 — 2026-12-11

- AMV Looks Pack film light leak (WIP): looks gain a spatial lightleak field — a warm orange-red wash bleeding in from the top-right corner, screen-blended so it lifts shadows there and barely touches the opposite corner or bright highlights, holding still frame to frame — with a new Film Light Leak built-in (33 built-ins now), a lightleak slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Trapcode Sound Keys joins detection — it unlocks a Sound Keys audio-reactive preset (audio keyframes from the track driving relight/look intensity so glow and rim pulse on the beat, with a Deep Glow finish when installed); locked, it names Trapcode Sound Keys as the plugin needed, and the CEP panel lists it
- bug fix (16-bit images graded white): a uint16 frame handed to a look or LUT fell through to the float clip, so every pixel above 1.0 — almost the whole frame — came out clipped white instead of its real mid-grey; uint16 now scales by 65535 like uint8 scales by 255, and other integer dtypes (whose range is ambiguous) are refused plainly instead of clipping

## v0.74.0 — 2026-12-11

- AMV Looks Pack ghost echo (WIP): looks gain a spatial echo field — fading copies of the frame shifted up-left, brightest-wins, so a bright character leaves distinct afterimages trailing behind the move instead of motion blur's smear, while a flat frame stays unchanged — with a new Ghost Echo built-in (32 built-ins now), an echo slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Trapcode Lux joins detection — it unlocks a Lux point-light flare preset (lens flare generated from the AE 3D point lights in the relight comp, tracking the key light through the shot, with a Deep Glow finish when installed); locked, it names Trapcode Lux as the plugin needed, and the CEP panel lists it
- bug fix (non-numeric LUT): applying or writing a LUT silently coerced non-numeric arrays — a bool LUT became 0/1, a string LUT ("0.5") became numbers, datetimes became day counts — instead of refusing them like images already were; non-numeric LUT dtypes now raise a plain error in both apply_lut and write_cube while ordinary numeric LUTs still work

## v0.73.0 — 2026-12-11

- AMV Looks Pack motion blur (WIP): looks gain a spatial motionblur field — taps shifted along the horizontal average into a directional smear like a fast pan or a character dashing across frame, a flat frame staying unchanged — with a new Motion Rush built-in (31 built-ins now), a motionblur slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Trapcode Tao joins detection — it unlocks a Tao ribbons preset (flowing 3D ribbons of light wrapping around the character, elegant energy trails for transformations and aura reveals, with a Deep Glow finish when installed); locked, it names Trapcode Tao as the plugin needed, and the CEP panel lists it
- bug fix (non-numeric image): grading an image silently coerced non-numeric arrays — a bool mask became 0/1 pixels, a string array ("0.5") became numbers, datetimes became day counts — instead of refusing them; non-numeric dtypes now raise a plain error while uint8/float/list images still grade fine

## v0.72.0 — 2026-12-11

- AMV Looks Pack spin blur (WIP): looks gain a spatial spinblur field — taps rotated around the centre average into arc-shaped smears like a camera whipping around the character, the centre staying sharp while a flat frame stays unchanged — with a new Spin Streak built-in (30 built-ins now), a spinblur slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Trapcode Echospace joins detection — it unlocks an Echospace trails preset (echo clones of the character trailing behind the move, layered ghost copies fanning out on the beat, with a Deep Glow finish when installed); locked, it names Trapcode Echospace as the plugin needed, and the CEP panel lists it
- bug fix (custom look shadowing): saving a custom look refused a built-in name, but loading did not — a hand-edited or imported custom-looks file carrying e.g. "Zoom Rush" showed twice in the film-strip while apply-by-name always returned the built-in, leaving the custom look unreachable; case-duplicates ("Mine"/"MINE") were ambiguous the same way. Load now skips both, first name wins

## v0.71.0 — 2026-12-11

- AMV Looks Pack zoom blur (WIP): looks gain a spatial zoomblur field — taps sampled along the line toward the centre average into outward radial streaks like a fast punch-in, the centre staying sharp while a flat frame stays unchanged — with a new Zoom Rush built-in (29 built-ins now), a zoomblur slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Trapcode Mir joins detection — it unlocks a Mir surface preset (animated 3D surface flowing behind the character, a rippling wireframe landscape for synthwave / digital-world scenes, with a Deep Glow finish when installed); locked, it names Trapcode Mir as the plugin needed, and the CEP panel lists it
- bug fix (string look field): a quoted number in a look field (e.g. `"glow": "0.5"` in an imported preset) was silently coerced by float() and applied — string/bytes fields are now refused plainly like bools, while ordinary numbers still work

## v0.70.0 — 2026-12-11

- AMV Looks Pack kaleidoscope (WIP): looks gain a spatial kaleidoscope field — every pixel samples its mirror twin across both centre axes, folding the frame into a four-way symmetric pattern, strength blending the fold over the grade while a flat frame stays unchanged — with a new Kaleidoscope built-in (28 built-ins now), a kaleidoscope slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Twitch (Video Copilot) joins detection — it unlocks a Twitch glitch preset (beat-synced slide/blur/scale/colour bursts on the cut, the classic AMV impact accent, with a Deep Glow finish when installed); locked, it names Twitch as the plugin needed, and the CEP panel lists it
- bug fix (numpy bool look field): a numpy boolean (np.True_) in a look field slipped past the bool guard — np.bool_ is not a bool subclass — and silently became a full-strength 1.0; it is now refused plainly like a plain bool, while ordinary numpy numbers still work

## v0.69.0 — 2026-12-11

- AMV Looks Pack swirl (WIP): looks gain a spatial swirl field — the frame twists around its centre, rotation strongest in the middle and unwinding to nothing at the corners, the seed advancing the twist so sequences keep spinning while a flat frame stays unchanged — with a new Vortex Swirl built-in (27 built-ins now), a swirl slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Trapcode 3D Stroke joins detection — it unlocks a 3D stroke preset (animated 3D stroke lines tracing the character outline / relight key, the classic AMV energy-trail accent, with a Deep Glow finish when installed); locked, it names Trapcode 3D Stroke as the plugin needed, and the CEP panel lists it
- bug fix (null look name): a null or non-string look name in an imported preset (e.g. `"name": null`) silently became a look literally named "None" — it now falls back to the plain default name, and real names are trimmed

## v0.68.0 — 2026-12-11

- AMV Looks Pack ripple (WIP): looks gain a spatial ripple field — a sinusoidal warp where rows sway sideways and columns bob gently, like the frame seen through water or heat haze, the seed advancing the phase so sequences flow while a flat frame stays unchanged — with a new Ripple Wave built-in (26 built-ins now), a ripple slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Bad TV (Rowbyte) joins detection — it unlocks a Bad TV preset (analog TV distortion: rolling bars, static and signal wobble over the relit comp, the retro AMV broadcast accent, with a Deep Glow finish when installed); locked, it names Bad TV as the plugin needed, and the CEP panel lists it
- bug fix (huge look seed): a very large seed (e.g. a nanosecond timestamp) overflowed the glitch field's hash arithmetic and crashed apply_look with a raw TypeError — seeds are now normalised into int32 range, ordinary frame-count seeds unchanged

## v0.67.0 — 2026-12-11

- AMV Looks Pack glitch (WIP): looks gain a spatial glitch field — horizontal bands tear sideways by a hash-chosen offset with red tearing a little further for the RGB-split edge, only some bands moving so the frame reads torn rather than shifted, the seed re-rolling the tear per frame in sequences while a flat frame stays unchanged — with a new Glitch Cut built-in (25 built-ins now), a glitch slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Plexus (Rowbyte) joins detection — it unlocks a Plexus geometry preset (particle points and connecting lines grown from the character alpha / relight key, the techy AMV network overlay, with a Deep Glow finish when installed); locked, it names Plexus as the plugin needed, and the CEP panel lists it
- bug fix (spatial look on a batch): applying a look with spatial fields to a batched/stack input silently graded colour only and dropped every spatial effect — it is now refused plainly with ValueError, while colour-only looks still batch for the LUT grid path

## v0.66.0 — 2026-12-11

- AMV Looks Pack speed lines (WIP): looks gain a spatial speedlines field — dark radial manga streaks rushing in from the frame edges toward a clear centre where the character sits, each sector's inner tip jittered deterministically so the lines hold still frame to frame, pure black staying black — with a new Speed Lines built-in (24 built-ins now), a speedlines slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Trapcode Starglow joins detection — it unlocks a Star glow preset (star-shaped glow spikes off the brightest highlights / relight key, the classic AMV sparkle accent, with a Deep Glow finish when installed); locked, it names Trapcode Starglow as the plugin needed, and the CEP panel lists it
- bug fix (complex pixels): a complex-valued image or LUT silently graded with its imaginary part discarded (a lone ComplexWarning) in apply_look/apply_lut/write_cube — complex inputs are now refused plainly with ValueError

## v0.65.0 — 2026-12-11

- AMV Looks Pack fisheye (WIP): looks gain a spatial fisheye field — a wide-lens bulge that magnifies the centre and compresses the edges, features moving outward while the frame edges stay anchored and flat colour is unchanged — with a new Fisheye Pop built-in (23 built-ins now), a fisheye slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Trapcode Form joins detection — it unlocks an Audio-reactive particles preset (particle grid displaced by the music / alpha pass, pulsing on the beat behind the staged character, with a Deep Glow finish when installed); locked, it names Trapcode Form as the plugin needed, and the CEP panel lists it
- bug fix (LUT size): make_lut rejected numpy integer sizes (np.int64) and leaked a raw OverflowError for size=inf past the ValueError callers catch — numpy integers are now accepted and non-finite sizes refuse plainly

## v0.64.0 — 2026-12-11

- AMV Looks Pack CRT scanlines (WIP): looks gain a spatial scanlines field — a cosine row profile (period scales with frame height so previews match exports) multiplies the frame, peaks lifting and troughs darkening by the same amount so mean exposure holds and pure black stays black, the retro-tube read — with a new CRT Scanlines built-in (22 built-ins now), a scanlines slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Trapcode Shine joins detection — it unlocks a Light rays preset (volumetric rays streaming from the relight key light / bright pass, the classic AMV shine sweep, with a Deep Glow finish when installed); locked, it names Trapcode Shine as the plugin needed, and the CEP panel lists it
- bug fix (look grain seed): apply_look rejected numpy integer seeds (np.int64) with ValueError, breaking grain for sequence code that counts frames with numpy — numpy integers are now accepted and normalised, while bool/negative seeds still refuse plainly

## v0.63.0 — 2026-12-11

- AMV Looks Pack pixel mosaic (WIP): looks gain a spatial mosaic field — the frame is averaged into square blocks and blown back up nearest-neighbour, the pixel-art/retro-game read, block size growing with strength and frame size while flat colour and mean exposure stay put — with a new Pixel Mosaic built-in (21 built-ins now), a mosaic slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Flicker Free joins detection — it unlocks a Deflicker preset (smooth frame-to-frame brightness flicker from AI passes/relighting so the grade holds steady, with a Neat Video denoise finish when installed); locked, it names Flicker Free as the plugin needed, and the CEP panel lists it
- bug fix (LUT apply): a 1x1x1 LUT passed apply_lut's shape check and silently applied as a constant colour via negative-index wraparound, and a NaN LUT entry silently poisoned the whole frame — both are now refused plainly, like make_lut/write_cube/read_cube already did

## v0.62.0 — 2026-12-11

- AMV Looks Pack toon outline (WIP): looks gain a spatial outline field — an ink line where luminance steps sharply, cel-animation style, while flat colour and gentle shading gradients stay unlined — with a new Toon Outline built-in (20 built-ins now), an outline slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Mocha Pro joins detection — it unlocks a Planar track preset (planar-track the background plate so the staged character, shadow and rim stay locked through camera moves, with a Magic Bullet Looks finish when installed); locked, it names Mocha Pro as the plugin needed, and the CEP panel lists it
- bug fix (.cube LUTs): a carriage return or other control character in a look title split the TITLE line, so a .cube AMVFX had just written failed to read back as a bad row — titles are now sanitised of all control characters on export

## v0.61.0 — 2026-12-11

- AMV Looks Pack halftone (WIP): looks gain a spatial halftone field — a rotated manga screentone dot grid whose dots grow as the tone darkens, pure white/black unchanged — with a new Manga Halftone built-in (19 built-ins now), a halftone slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Red Giant Universe joins detection — it unlocks a Glitch / RGB split preset (beat-synced glitch/RGB-split accent over the relit comp, with a Deep Glow finish when installed); locked, it names Red Giant Universe as the plugin needed, and the CEP panel lists it (and Trapcode Particular, missed last bundle)
- bug fix (.cube LUTs): a malformed "LUT_3D_SIZE 33 44" line silently took the last token and read the file at the wrong grid size — it is now refused plainly; non-numeric rows also report as a bad .cube row instead of a raw float error

## v0.60.0 — 2026-12-11

- AMV Looks Pack anamorphic streak (WIP): looks gain a spatial streak field — bright points smear into long horizontal blue-weighted lines like an anamorphic lens, with no vertical bleed — with a new Anamorphic Streak built-in (18 built-ins now), a streak slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Trapcode Particular joins detection — it unlocks a Particle burst preset (particles emitted from the alpha pass on the beat, tinted with the relight key, with a Deep Glow finish when installed); locked, it names Trapcode Particular as the plugin needed
- bug fix (.cube LUTs): inline comments some exporters write ("0 0 0 # black", "LUT_3D_SIZE 33 # grid") failed the whole file as a bad row / bad size — they are now stripped before parsing (a # inside a TITLE stays part of the title)

## v0.59.0 — 2026-12-11

- AMV Looks Pack tilt-shift (WIP): looks gain a spatial tiltshift field — a sharp horizontal focus band with top and bottom falling into blur, so a real scene reads as a tiny model — with a new Miniature Diorama built-in (17 built-ins now), a tiltshift slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Element 3D joins detection — it unlocks a 3D extrude preset (extruded logo/title text lit to match the relight key, with an Optical Flares finish when installed); locked, it names Element 3D as the plugin needed, and the CEP panel lists it
- bug fix (.cube LUTs): a .cube file saved by a Windows editor carries a UTF-8 BOM, which glued itself to the first keyword and failed the whole file as a bad row — BOM files now read normally

## v0.58.0 — 2026-12-11

- AMV Looks Pack diffusion (WIP): looks gain a spatial diffusion field — soft-focus lens diffusion that melts edges and blooms highlights while flat colour stays put — with a new Soft Diffusion built-in (16 built-ins now), a diffusion slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Neat Video joins detection — it unlocks a Denoise preset (profile-based noise/grain reduction before the grade, with a Magic Bullet Looks finish when installed); locked, it names Neat Video as the plugin needed, and the CEP panel lists it
- bug fix (.cube LUTs): keyword lines were matched by prefix, so a bogus "LUT_3D_SIZES 2" or "TITLEX" line was read as the real keyword and silently reinterpreted the file — keywords must now match exactly

## v0.57.0 — 2026-12-11

- AMV Looks Pack sharpen (WIP): looks gain a spatial sharpen field — an unsharp mask that makes line art and edges bite without shifting flat colour — with a new Crisp Lines built-in (15 built-ins now), a sharpen slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Frischluft Lenscare joins detection — it unlocks a Depth blur preset (real depth-of-field driven by the AMVFX depth pass, with a Deep Glow finish when installed); locked, it names Lenscare as the plugin needed, and the CEP panel lists it
- bug fix (.cube LUTs): a second LUT_3D_SIZE line silently re-interpreted every row already read at the wrong grid size — it is now refused plainly

## v0.56.0 — 2026-12-11

- AMV Looks Pack chromatic aberration (WIP): looks gain a spatial aberration field — red/blue sampled radially apart like a real lens, fringing that grows toward the edges and vanishes at centre — with a new Prism Edge built-in (14 built-ins now), an aberration slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Twixtor and ReelSmart Motion Blur (RSMB) join detection — they unlock Smooth slow-mo (optical-flow retiming, with RSMB joining as the motion-blur finish when both are installed) and Motion blur presets; locked ones name the exact RE:Vision plugin needed, and the CEP panel lists them
- bug fix (.cube LUTs): a LUT_3D_INPUT_RANGE other than 0 1 was silently ignored, shifting every colour on apply — it is now refused plainly, like a non-default DOMAIN already was

## v0.55.0 — 2026-12-10

- AMV Looks Pack halation (WIP): looks gain a spatial halation field — the red-orange halo film gives bright areas — with a new Retro Halation built-in (13 built-ins now), a halation slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews, and stripped from .cube LUT export with the plain note
- Character Stage controls (WIP): shadow opacity, shadow softness and rim strength — already in the engine and CLI — now have controls in the desktop Stage section and sliders in the AE CEP panel, so the auto shadow/rim can be tuned per plate instead of taking the defaults

## v0.54.0 — 2026-12-10

- AMV Looks Pack film grain (WIP): looks gain a spatial grain field — deterministic mono grain, strongest in the midtones like real film — with a new Vintage Grain built-in (12 built-ins now), a grain slider in the desktop custom-look builder, saved in custom looks forever, shown in film-strip previews, and stripped from .cube LUT export with the plain note; sequence grading seeds grain per frame so it dances instead of freezing on one pattern
- third-party AE plugin effect stacks (WIP): unlocked presets are now real stacks — Character aura is Saber + Deep Glow, Light flare gains a glow finish, Dark glow a looks finish, and so on — companions join only when their plugin is detected with a fitting effect, never duplicating the primary; the CEP panel shows the stack and applies every step to the selected layer in one undo group (all effects verified installed first, nothing applied if one vanished), and `amvfx plugins --stack` prints the full plan
- bug fix (AE panel): the Character Stage finishing-look picker is a hardcoded list that would silently miss new built-ins — Vintage Grain added, and a test now fails if the picker and the engine's built-in looks ever drift apart

## v0.53.0 — 2026-12-10

- Character Stage in After Effects (WIP): the CEP panel's Relight Studio gains a Character Stage section — pick a character cut-out and a background plate (remembered between restarts), scale/centre/feet sliders and an optional finishing look; Stage renders the composite with the auto shadow and plate-matched rim light, previews it in the panel, and imports it on top of the active comp (creating one at plate size if none is open)
- AMV Looks Pack sequences (WIP): `amvfx look frames/ -o graded/ --look "Anime Pop"` grades a whole folder of frames (natural frame order, frame_0001.png… out), with .cube LUTs too; an image-file -o or an empty folder fails plainly instead of silently doing nothing
- bug fix (plugin presets): Apply added a suite's first reported effect whatever it was — Red Giant detected via Trapcode unlocked "Looks handoff" and would have applied Trapcode Particular, and Sapphire's S_Glow unlocked Light flare. Presets now pick the effect that actually fits (flare/glow/looks by name), a suite with no fitting effect no longer unlocks the preset and says so, and the CEP panel applies the engine-chosen effect
- bug fix (looks): exporting a God Rays look as .cube warned only about glow/vignette — the note now names rays too

## v0.52.0 — 2026-12-10

- AMV Looks Pack light rays (WIP): looks gain a spatial rays field — bright areas streak downward from a source above the frame (radial bright-pass blur, screen-blended) — with a new God Rays built-in (11 built-ins now), a rays slider in the desktop custom-look builder, saved in custom looks forever, shown in film-strip previews on your own image, and stripped from .cube LUT export with the same plain note as glow/vignette
- custom presets/styles forever (WIP): single-preset export/import now has desktop UI — Export file on each custom preset, Import preset file in Presets, plus Export/Import look file in Stage & Looks — shareable single JSON files that survive updates like everything in your user folder
- bug fix (extension versions): the Blender add-on manifest and AE CEP manifest still said v0.50.0 two releases later — both now track the app version (packaging tests enforce it)
- bug fix (desktop API): importing an empty/invalid preset or look file fell through to the save path and reported a misleading "missing required field 'name'/'look'" — it now says plainly that the file is not an AMVFX preset/look file

## v0.51.0 — 2026-12-10

- AMV Looks Pack glow + vignette (WIP): looks gain spatial effects — glow (bright-pass bloom, screen-blended) and vignette (smooth edge falloff) — with two new built-ins, Dream Glow and Spotlight Stage (10 built-ins now); glow/vignette sliders in the desktop custom-look builder, saved in custom looks forever like every other field, and shown in film-strip previews on your own image
- Character Stage sequences (WIP): `amvfx stage char_frames/ plate.png -o staged/` stages a whole shot — character and/or plate as folders of frames (a still plate/alpha/depth is reused, folders match frame-for-frame and a short folder fails loudly instead of freezing), `--shadow-out` takes a folder too; output is frame_0001.png…
- bug fix (CLI looks): `amvfx look --look "My Look"` rejected your custom looks (only built-ins worked, unlike `stage`) — custom looks now apply by name, `--list` shows them marked custom, and exporting a glow/vignette look as .cube now says plainly that the LUT carries the colour grade only (spatial effects cannot live in a LUT)

## v0.50.0 — 2026-12-10

- third-party AE plugin integration (WIP): the CEP panel now detects installed plugins — Relight Studio gains a Detect plugins button that probes After Effects (`app.effects`), reports Optical Flares / Saber / Deep Glow / Magic Bullet Looks / Red Giant / Sapphire / BCC as detected or not, lists which extra presets they unlock, and names the exact plugin needed for locked ones; the last report is remembered between panel restarts
- plugin preset apply (WIP): unlocked presets get an Apply button that adds the real AE-reported effect to the selected layer (undoable, verified installed first, clear error naming the plugin if it vanished); AMVFX never guesses third-party parameter indices — tune the effect in Effect Controls. CLI: `amvfx plugins effects.json --out report.json` and `--stack <preset>` prints the apply plan
- bug fix (CEP panel): a failed engine spawn fired both Node `error` and `close`, so the completion callback ran twice (double import/status, busy flag reset mid-job) — engine runs now settle exactly once

## v0.49.0 — 2026-12-10

- Character Stage desktop surface (WIP): new Stage & Looks section — pick a character cut-out + background plate, composite preview with auto shadow and plate-matched rim light, scale/centre/feet placement controls and an optional finishing look
- Character Stage placement fix: the character is no longer stretched to the plate's exact shape — placement preserves aspect, grounds the feet, and is depth-aware (nearer = larger/lower) in the desktop app and CLI (`--scale/--center-x/--bottom-y`; `--stretch` keeps the old behaviour)
- AMV Looks Pack desktop surface (WIP): film-strip browser renders every look on your own image, one click applies it full-size and exports a shareable .cube LUT; sliders to build your own look
- custom looks forever: your own looks save in the user folder (versioned schema, validated on load, never wiped by updates or a newer file), export/import as a single file, ride along in settings export/import, and work by name in the CLI and Stage; a custom look cannot shadow a built-in name
- bug fixes: a missing field in a desktop API request returned a 500 KeyError instead of a clean 400 naming the field; `make_lut(size=None)` crashed with TypeError instead of the documented ValueError

## v0.48.0 — 2026-12-10

- Character Stage CLI (WIP): `amvfx stage character.png plate.png -o out.png` composites an alpha-isolated character (RGBA cut-out, or RGB + `--alpha` pass, optional `--depth`) onto your background plate with the auto shadow and plate-matched rim light, can finish with `--look`, and writes the generated shadow with `--shadow-out`; desktop/AE surfaces follow
- AMV Looks Pack CLI + API (WIP): `amvfx look clip.png -o graded.png --look "Anime Pop"` (or `--cube file.cube`), `--list` shows the built-ins, `--export-cube` writes a shareable .cube LUT; `GET /api/looks` serves the built-ins to the desktop app
- third-party AE plugin integration (WIP, new): detection core for Optical Flares, Saber, Deep Glow, Magic Bullet Looks, Red Giant, Sapphire and BCC via the official ExtendScript `app.effects` probe — detected plugins unlock extra presets (light flare, character aura, energy outline, dark glow, looks handoff) and locked ones name exactly which plugin is needed; `amvfx plugins effects.json` + `/api/ae-plugins/probe|detect`; CEP wiring and the effect stacks follow. No third-party code or assets are bundled
- bug fixes: a faint matte (max alpha ≤ 0.05) crashed the Character Stage shadow with an IndexError; a size-1 LUT could be written as .cube but never read back, and a .cube with a non-default DOMAIN silently shifted every colour instead of being refused; `amvfx relight --settings` with a missing/malformed/non-object file now fails with a clean error instead of a traceback

## v0.47.0 — 2026-12-10

- Character Stage (WIP, new): core engine that places an alpha-isolated character on your background plate — samples the plate for its light colour and direction, auto-generates a contact/cast shadow behind and under the character (depth-aware: nearer = darker/sharper, weighted to the feet), adds rim/back light auto-matched to the plate, depth-aware placement hints, and a composite preview; desktop/AE/CLI surfaces follow in later bundles
- AMV Looks Pack (WIP, new): colour-looks engine — lift/gamma/gain/contrast/saturation/temperature looks with 8 built-ins (Anime Pop, Soft Sakura, Neon Night, Golden Hour, Cold Steel, Mono Ink, Faded Film, Neutral), generate/apply industry-standard .cube 3D LUTs (trilinear, round-trip tested); film-strip looks browser with live previews on your clip follows
- custom presets forever: preset file is now versioned (schema v2) with automatic migration — presets saved by older versions load unchanged, a preset file from a newer version is never wiped, and single presets export/import as one shareable file

## v0.46.0 — 2026-12-10

- bug fix (Models page honesty): a partial download (`.incomplete` file, zero-byte placeholder, or a snapshot link whose blob was deleted) counted as "installed", so Generate skipped the real download and failed on the broken model — installed now requires a real non-empty file, and profile installs report per-model download progress instead of a stuck bar
- bug fixes (model discovery/install): junk Hugging Face payloads (non-object entries, string download counts, malformed tags/siblings) no longer crash discovery or repo verification; bad repo ids (`../`, URLs, spaces) are rejected before they reach a path or URL, discovery limits are clamped, a bad `limit` is a clean 400, and an unknown profile fails loudly instead of silently installing nothing
- Models page polish: gated discovered models show a disabled "accept licence on HF first" button instead of an Install that always fails, and empty filter/discovery results say so instead of showing a blank page
- bug fixes (player/changelog): a corrupt manifest fps (NaN/negative/huge) no longer breaks frame timing (falls back to 24, clamped at 240), a fractional/boolean relight frame index is rejected, and a changelog heading typed with a plain hyphen (or wrapped item lines) no longer vanishes from Latest Update / Archive

## v0.45.0 — 2026-12-10

- bug fix (Gradio app): the job summary read the old `mp4_per_pass` manifest key after the pipeline renamed it to `video_per_pass`, so every finished job crashed the summary with a KeyError — the note now reads either key and names the real container (MP4/MOV/…), and new manifests carry both keys truthfully
- bug fixes (pipeline honesty): asking for per-pass video without PNG sequences silently produced no video while the manifest claimed it did — video now encodes from a throwaway sequence in that case; a failed ffmpeg encode is warned about and no longer recorded as success (`exports.video_files` lists what actually encoded); `manifest.json` is written atomically so readers never see a half-written manifest
- bug fixes (request validation): empty/unknown/duplicate pass lists, GPU-only passes on the lite profile, unknown profile/normal-format/alpha-backend, out-of-range key/CRF/trim/FPS values and mismatched frame shapes now fail fast with the fix named — before decoding or running models — instead of silently dropping passes; NormalCrafter on an image or without the normal pass is rejected up front (not after the full generate), and a partial NormalCrafter replacement is recorded as partial in provenance; CLI shows these as clean usage errors

## v0.44.0 — 2026-12-10

- Blender 5.x fix: proper extension packaging (blender_manifest.toml, manifest + __init__ at zip root) so the add-on shows in Blender 5.2.2 LTS Preferences > Add-ons; build_zip.py builds extension + legacy zips; installer installs the extension layout into extensions/user_default for 4.2+/5.x and enables it
- AE extension overhaul (Window > Extensions > AMVFX, the .zxp panel): tabbed Generate / Import / Library / Relight Studio / Customize with modern gel-accent design; Relight Studio preview pane with drag-the-light handles, add/remove lights, per-light colour/intensity/kind, exposure, rays/glow, live preview on your clip; Import passes via folder picker plus a Library of generated jobs with clip previews; customization with accent/theme/density and a loopable clip/image panel background
- AE error root causes fixed: Windows paths no longer corrupt through the ExtendScript bridge (JSON args), install folder/Python auto-detect (venv first, no ~/AMVFX + python3 Windows defaults), engine runs via Node with streamed progress and real stderr shown in-panel, sequence imports sorted to frame_0001, built comps open in the viewer, host errors return the actual reason
- AE state-flow fix: one persisted job/output folder shared by Generate/Import/Relight/preset previews (survives panel restarts), Generate verifies manifest.json before reporting Done and auto-imports into a new comp, Import/Relight/previews default to the last job or open a folder picker instead of 'no output folder' / 'generate passes first'
- AE packaging: AE/build_cep.py rebuilds the CEP source zip; unsigned PlayerDebugMode install path and signed .zxp (ZXPSignCmd, Win/Mac) documented

## v0.43.0 — 2026-12-10

- ping-pong loop for animated lights: the keyframe move can now play out to the end values by the clip's midpoint and back again, so the last frame matches the first and the clip loops seamlessly — Loop picker in the desktop Animate section, CLI `--loop pingpong`, saved in settings/presets; a mid keyframe's position is a fraction of the outward leg
- bug fix: CLI `--end-set`/`--mid-set` rejected global fields — `--end-set exposure=1.8` (and `ambient_intensity`) now works like the settings file always allowed; `--loop pingpong` with no keyframes is a clear error instead of a silent no-op
- bug fixes (scene-planning math): NaN/inf distances, spans and depths, fractional/boolean step counts and malformed points in the camera/subject motion paths now fail loudly instead of producing NaN paths or cryptic TypeErrors; the preview picker no longer truncates a fractional index or treats a string as a gallery, and an unhashable gel name raises the documented ValueError

## v0.42.0 — 2026-12-10

- mid keyframe for animated lights: the key light can now pass through a mid pose part-way through the clip (mid azimuth/elevation/intensity/colour + where it lands) before continuing to the end values — desktop Animate section, CLI `--mid-set key.azimuth=180 --mid-at 0.5`, and saved settings/presets; easing applies per segment, azimuth takes the shortest arc on each segment, a mid with no end holds to the last frame, and fields set only at the end still animate the whole clip
- bug fixes (imported relight settings): junk or non-finite numbers, bad colours, unknown style/light-kind and out-of-range cel bands in an imported settings/preset file now fall back to defaults instead of crashing the render or poisoning it with NaN; an import listing only some lights no longer crashes an animation that names another light (the four canonical lights are always restored)
- bug fix: a pass rendered at a different resolution than the source now fails with a clear "depth pass shape … does not match the source frame" message instead of a cryptic broadcasting/gradient error; non-finite colours are rejected instead of propagating NaN

## v0.41.0 — 2026-12-10

- Blender: fade-in / hold / fade-out envelope for the rig master dimmer in one button — floor/peak values, fade-in, hold and fade-out lengths and start frame (a zero hold makes the fades meet at one peak point), sharing the fade easing and the frame-change handler
- bug fix: re-running the master-dimmer fade (or the new envelope) now replaces the old dimmer keyframes instead of leaving the previous segment in the scene
- bug fixes (geometry/keying): NaN/inf depth, normal, basecolor or frame pixels, mismatched metallic/alpha shapes, out-of-range AO power/radius, empty percentile ranges and bad despill strength now fail loudly instead of silently poisoning passes; AO output is clamped to [0, 1] and the OpenGL normal conversion no longer aliases the caller's map

## v0.40.0 — 2026-12-10

- Blender: animate the rig master dimmer — fade the whole lighting rig in/out over a chosen frame range (from/to, length, start frame, linear or smooth easing) with one button; a frame-change handler re-applies the dimmer during playback/render, since Blender does not fire property update callbacks for animated values
- bug fixes (image/video I/O): saving to a bare filename no longer crashes, failed image writes now raise instead of silently producing nothing, NaN/inf model pixels map to black/white instead of undefined values, multi-layer EXR rejects empty/mismatched/4-channel passes before writing, extreme-aspect resizes keep at least 1px height, video capture is always released, bad fps is rejected, JPEG quality is clamped
- bug fix: job-history table escapes pipes/newlines in filenames and folders and tolerates corrupt entries instead of breaking the table or crashing

## v0.39.0 — 2026-12-10

- keyframed lights over time: animate the key light across the clip — start is the current sliders, end azimuth/elevation/intensity/colour set in the new Animate section (linear or smooth easing, azimuth takes the shortest arc across 360°); scrubbing the player previews the light at that frame, the render interpolates per frame, and the animation is saved in relight_settings.json and custom presets
- CLI: `--end-set key.azimuth=90 --easing smooth` keyframes any light from the command line
- bug fix: CLI relight crashed on the first frame (progress callback took one argument, the relight job passes message + fraction); imported relight settings with junk lights/animation entries are now cleaned instead of crashing the render

## v0.38.0 — 2026-12-10

- drag-the-light: a ☀ handle on the Anime Relight preview — drag it (or focus it and use arrow keys, Shift for bigger steps) to set key azimuth/elevation; it drives the same sliders, so live relight, custom presets and renders stay in sync
- bug fix: drag-and-drop clip onto the player was broken on the shipped Electron 33 (File.path was removed in Electron 32, so drops fell back to the bare filename) — paths now come from webUtils.getPathForFile via the preload bridge, with an honest Browse… hint if a drop cannot be read
- bug fixes: a job that fails to start marks its progress bar as failed instead of spinning, double-clicking Generate/Update/install no longer starts duplicate jobs on the same bar, a failed update check no longer reports the engine as unreachable, turning Live relight off hides the stale relit overlay, rapid clip/frame switching cannot show the previous pick, and the Hugging Face discovery error is HTML-escaped like the rest

## v0.37.0 — 2026-12-10

- security/robustness: renderer HTML-escapes all untrusted text (custom preset names, imported settings, extension manifests, Hugging Face discovery, update notes, changelog) instead of injecting it raw into the page
- player/pickers/settings: switching clip/sequence stops the previous playback timer, cancelling a file/folder picker no longer wipes the current value (relight folder pick now also loads the sequence), settings saves send only the changed patch so they cannot clobber fields updated meanwhile, job polling gives up cleanly if the engine dies instead of spinning forever
- Electron shell: single-instance lock (second launch focuses the window), macOS re-activate restarts the engine sidecar it killed on window close, engine start settles once with a cleared timeout, IPC requests time out instead of hanging
- API: non-object JSON bodies return 400 instead of 500, progress percents clamp to 0-100, live-relight preview PNG is written atomically so scrubbing never reads a half-written frame, HEAD requests answered for media probes

## v0.36.0 — 2026-12-10

- updater hardening: zip-slip guard on update archives, archive verified as AMVFX (VERSION + amvfx/) before anything is touched, payload swap now backs up each item and rolls back on failure instead of delete-then-copy, "0.35" vs "0.35.0" no longer offers a phantom update, corrupt schedule settings and a bare --app-dir no longer crash
- settings safety: values validated/clamped on load and save (bad theme/accent/crf fall back instead of breaking the UI or encoder), settings and custom presets written atomically so a crash cannot truncate them, preset name/value guards
- settings export/import: one JSON with settings + custom presets (Settings page buttons + API), validated on import; partial settings saves no longer reset other preferences to defaults

## v0.35.0 — 2026-12-10

- bug fixes: API GET errors return JSON instead of dropping the connection; bad/oversized request bodies rejected; invalid Range requests (negative, zero-suffix, past EOF) return 416; finished-job registry bounded so long sessions do not leak; pass-name path traversal in job-frames blocked
- player: keyboard shortcuts actually wired (Space was promised in tooltips but did nothing) — Space play/pause, arrows step a frame, Shift+arrows 10 frames, Home/End, M mute, L loop, F fullscreen, ignored while typing; typed clip paths preview after a pause instead of reloading the video on every keystroke; play button reflects real playback state when play() is rejected
- Models page: 5 verified additions (Depth Anything 3 Small + Mono Large Apache-2.0, Lotus Depth/Normal D v1.1 Apache-2.0, BEN2 Base MIT — licences/repos checked 2026-12-10; DA3 Large/Giant CC-BY-NC and BEN3 DINOv3 terms deliberately excluded), discovery terms updated, filter box for the library

## v0.34.0 — 2026-12-10

- fixed preview player: HTTP Range streaming so uploaded clips actually play and seek, drag-and-drop clip onto the player, codec error message that says the fix
- auto restart and reopen after updating (5s countdown)
- Latest Update tab and full Update Archive tab, changelog from v0.1.0 to today
- 5-minute bundle loop: continuous bug-fix and improvement bundles

## v0.33.0 — 2026-12-11

- small-size icon mark
- motion/accent customization, Fusion/Nuke layouts

## v0.32.0 — 2026-12-10

- preview player with live relight
- model library + HF discovery + auto-install
- export format settings

## v0.31.0 — 2026-12-10

- progress bars (async jobs with stage+percent) and AMVFX icon everywhere (Electron
- favicon
- brand
- shortcut)

## v0.30.0 — 2026-12-10

- Electron desktop app with nav-pane UI
- themes/customization
- extensions (AE/Blender/DaVinci)
- installer GUI
- scheduled auto-update preserving models/venv/settings/presets

## v0.29.0 — 2026-12-10

- preset previews rendered on the user's own clip (app gallery + AE panels)

## v0.28.0 — 2026-12-10

- relight light types/spot cone, Anime vs Realistic style, Look contrast/glow
- depth Levels

## v0.27.0 — 2026-12-10

- Anime Relight with ALL passes (app + AE ScriptUI/CEP + CLI)
- presets and settings

## v0.26.0 — 2026-12-10

- rig master dimmer
- bulb glow scales with dimmer
- docs

## v0.25.0 — 2026-12-09

- lighting presets set the lamp gels too
- gel-section stale Point-light fix
- docs

## v0.24.0 — 2026-12-08

- gel colours for the two practical lamps
- own glow material per lamp
- docs

## v0.23.0 — 2026-12-07

- animate second practical lamp on floor arc with back wash
- bug-fix audit
- docs

## v0.22.0 — 2026-12-06

- second practical lamp behind the plate
- clear-prefix bug fix
- docs

## v0.21.0 — 2026-12-05

- named lighting presets (Interview/Music video/Noir)
- bug-fix audit
- docs

## v0.20.0 — 2026-12-04

- gel colours for the key/fill/rim lights
- bug-fix audit
- docs

## v0.19.0 — 2026-12-03

- gel colour for the two background washes
- bug-fix audit
- docs

## v0.18.0 — 2026-12-02

- second background wash from the other side, Gradio pin 6.33.0
- docs

## v0.17.0 — 2026-12-01

- animate the practical lamp on a floor arc with the wash
- stale lamp-arc datablock fix
- docs

## v0.16.0 — 2026-11-30

- visible practical lamp in frame
- stale-arc removal on static re-place
- docs

## v0.15.0 — 2026-11-29

- background light on its own arc
- completing the four-point rig

## v0.14.0 — 2026-11-28

- back/rim light on its own arc
- completing the three-point rig

## v0.13.0 — 2026-11-27

- fill light on its own arc
- re-add-clears-animation fix
- docs

## v0.12.0 — 2026-11-26

- animate the key light along an arc
- path-rebuild animation fix
- docs

## v0.11.0 — 2026-11-25

- animate the subject along its subject path, Blender Export zip rebuild fix
- docs

## v0.10.0 — 2026-11-24

- Blender subject path overlay
- motion-path start-distance fix, Blender Export README verification refresh

## v0.9.0 — 2026-11-23

- Blender camera animation on motion path, Gradio security pin
- app header + docs

## v0.8.0 — 2026-11-22

- Blender motion-path overlay
- add-on version fix
- app scene-planning line

## v0.7.0 — 2026-11-21

- Blender key-light direction overlay
- installer prefs fix
- job note names chroma alpha

## v0.6.0 — 2026-11-20

- chroma keyer, Blender depth-layer stage
- gallery Download All
- quickstart GIF/screenshots

## v0.5.0 — 2026-11-19

- pipeline smoke test, Blender ground plane
- depth-map 3D lighting guide
- job summary shows output folder
- paths-with-spaces re-audit clean

## v0.4.0 — 2026-11-18

- installer repair mode, Blender camera-from-plate, AE layer in/out trim, ONNX session cache
- paths-with-spaces fixes

## v0.3.0 — 2026-11-17

- per-pass preview zoom
- updater changelog, AE comp naming

## v0.2.2 — 2026-11-16

- UI job history - remember recent jobs (input
- profile
- passes
- output folder) in ~/.amvfx/history.json and list them in a 'Recent jobs' accordion; new amvfx/history.py + tests/test_history.py

## v0.2.1 — 2026-11-16

- AE panels take the selected timeline clip as source (footage file
- or comp rendered via render queue); roadmap restructured - ideas pool open to the daily job
- integrations polish track, Blender body-interaction vision reference

## v0.2.0 — 2026-11-15

- in-app updater (check + update in place from GitHub)
- desktop-shortcut installer option + launcher
- docs/ROADMAP.md (approved backlog + consideration-only tools)

## v0.1.0 — 2026-10-30

- open-source VFX passes generator (lite ONNX profile + GPU Marigold profile, EXR/PNG/MP4 export, Gradio app, Blender loader)
