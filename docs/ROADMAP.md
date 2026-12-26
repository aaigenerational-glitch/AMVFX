- v0.321.0 onnxruntime-directml install failure fix (isolated helper with engine stopped, uninstall-all-variants, pinned DirectML 1.24.4 / CUDA-ORT 1.26.0 fallback, CPU restore + named partial, pip-tail classification, no more "lost track" for known job failures). Local, no push.
- v0.320.0 CUDA install log garbage fix (rich redraw dedupe, meaningful log only, phase/package/bytes label, elapsed + indeterminate shimmer, frozen-progress stall guidance, split torch/ONNX partial persistence). Local, no push.
- v0.319.0 CUDA install streaming progress (live MB/speed/ETA, heartbeat, 90s stall flag, cancel/retry from pip cache, log tail) + already-installed check (only missing pieces; force reinstall explicit). Local, no push.
- v0.318.0 CUDA runtime install (driver-matched, torch+ONNX, verified, engine restart) + Torch Auto/CUDA/CPU switch + builds list. Local, no push.
# AMVFX Roadmap

## v0.317.x Phase C (2026-12-25, local, no push)

- v0.317.2 Color interactive controls + LUT folder + live
  preview latency (see CHANGELOG). Next: export piece
  thumbnails/toggles + looks previews, then QoL audit
  (shortcuts/undo/toasts/recent/drag-drop/empty states).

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

## Phase B functions (2026-12-25, John: timeline/relight/stage)

- **v0.316.0 Timeline** — media bin (drag-in, probe, add/drag
  to lanes), 15 blend modes, unmult, chroma + AI-alpha
  green-screen, transform, lane move/trim drag, playhead +
  composite follow Phase A playback. Research: AE layer
  blend/unmult conventions + CapCut media-bin flow; existing
  licence-clean numpy/OpenCV/keying/BiRefNet (MIT) reused, no
  new vendored code.

- **v0.316.1 Relight** — Blender sun/area/spot/point types +
  key/rim/back/fill roles, per-light gobos (blinds/window/
  caustics/foliage/grid/custom), taller Input–Output chain
  (also Color height), fast drag preview measured 58.7ms
  median synthetic at 384×216 (target <100ms), full render on
  release.

- **v0.317.2 Stage** — shadow softness/opacity/length/
  direction/contact/floor/colour, shadow+rim driven by the
  Relight rig key (direction/colour/intensity), masked
  character→plate colour match + blend helpers.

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


## Multi-bundle schedule (John, 2026-12-10)

At least ONE shipped bundle a day; more bundles in a day = bigger
reward. Four scheduled bundle slots (times approximate, ET):
11:24 anchor bundle (full daily run) + morning/afternoon/evening
extra bundles at varied times, each a smaller shipped bundle with a
rotating focus. Every bundle: tests pass, version bump, GitHub push
verified via raw VERSION, report in the AMVFX chat with the day's
bundle count so far.

Standing improvement tracks (rotate through them, never repeat the
same piece twice in a day):
1. **Model discovery** - constantly search Hugging Face/official
   sources for better depth, normals, AO, basecolor/diffuse,
   roughness/metallic/specular, alpha models (video + image
   sequences); verify licence + repo before adding to the Models
   library catalog; wire winners into the pipeline when they beat
   incumbents on evidence.
2. **Desktop app + player** - Electron nav-pane UX, preview player
   (playhead/frame/speed), live relight, drag-lights-on-preview,
   keyframed lights, progress bars everywhere work happens.
3. **Installer + updater GUI** - styling, preserve models/venv/
   settings/custom presets, model-change notices, auto-update
   notification + countdown.
4. **Icon / favicon / animation / customization** - better icon
   iterations, hero loops, themes, accent systems, motion design;
   original artwork only, user's own clips as hero media.
5. **Extensions** - AE (ScriptUI/CEP), Blender, DaVinci Resolve,
   Fusion/Nuke; preset previews always on the user's own clip.
6. **User-friendliness** - first-run flow, error messages that say
   the fix, auto-install of missing models/deps, export formats
   (PNG/JPEG/TIFF, MP4/MOV/MKV/WebM) host-readable everywhere.

## Priority tracks (John, 2026-12-10 23:16 ET) — WIP until finished

**Core-QA loop WIP (2026-12-11):** Output Module redesign started v0.117.0 (exclusive sequence/video/EXR primary, container/codec matrix, desktop dynamic controls, relight reads video/jpg/tif jobs). v0.118.0: output-folder collision policy (overwrite-managed-only/fail/version) + player reads JPEG/TIFF/video jobs. v0.119.0: Anime Relight streaming single-frame previews + bounded-memory render, exclusive sequence/video relight output at manifest fps. v0.120.0: Stage & Looks read generated jobs (source/alpha/depth per frame, sequence or video; Looks previews/apply on a job frame). v0.121.0: Models truth (partial-download detection, repair/resume, safe remove, profile readiness). v0.122.0: Generate resume/cache (request fingerprint in manifest; identical verified-complete job reused, desktop skips model installs on a hit; partial/changed/pre-fingerprint jobs regenerate with reason). v0.123.0: AE Library/import manifest-driven for every output mode (mov/webm/mkv, jpg/tif, EXR, relit.mp4; manifest fps conform). GPU alpha/device truth v0.115.0, preflight+cancel v0.116.0. v0.124.0: Windows/long-filename output naming (sanitised hash-disambiguated default job folders in desktop + AE panels, explicit output-path validation in preflight/pipeline, version-suffix length fit, exact output preview before generate, manifest job_folder). v0.125.0: Generate settings persistence (Output Module/profile choices saved on change + generate, restored at startup; CRF 0 honoured, numeric fields validated before preflight, corrupt settings repaired with surfaced warnings + restored-settings note). v0.126.0: odd-dimension video encode (H.264/H.265 pad to even, x265 min 16px, ProRes/VP9 exact; preflight padding warning + manifest video_resolution; real ffmpeg error in encode-failure messages). v0.128.0: stage placement bounds. v0.129.0: decode normalisation (variable-resolution frames, implausible fps fallback, aspect-true scaling). v0.130.0: model cache truth (blobs/ incomplete detection, stale-partial cleanup, hub cache-dir resolution, honest Remove freed-bytes). v0.131.0: desktop job history/library (desktop generate records history like Gradio, output mode + resumed recorded, locked unique-tmp writes, malformed-field-proof recorder, Recent jobs panel with on-disk availability + Open in Relight, /api/history + clear). v0.127.0: relight sequence integrity (corrupt frames held in-slot + named warnings, pass-length mismatch warnings, natural frame order past 9999, integrity block in relight record, player survives corrupt manifest, shared frame-index validation). v0.132.0: relight settings range-clamping (extreme imported/API/CLI values no longer NaN/crash/wash out; adjustments reported in desktop status + CLI). v0.133.0: Stage & Looks settings truth (huge-int OverflowError + string/bool coercion fixed in Character Stage; stage and look clamps reported in desktop status + CLI, saved look format unchanged). v0.134.0: Generate input truth (frames normalised/validated -- uint8/uint16 scaled, NaN/bool/text frames refused naming the frame; alpha_quality string no longer counts as true in pipeline/desktop/fingerprint; huge-int key/export-fps values fail cleanly instead of OverflowError; export_fps capped 240 and marigold_steps 100 in pipeline/CLI like desktop). v0.135.0: image depth truth (shared still normaliser: float TIFF loads at value in Generate/Stage/Relight instead of near-black/refused, 16-bit precision preserved, int32 TIFF clean error, preflight input_depth + float-clip warning). v0.136.0: desktop engine request guard (per-launch session token from Electron shell via env + X-AMVFX-Token header, query token only on /file, Host/Origin anti-rebinding/CSRF checks on all routes, api_security in status). v0.137.0: desktop job conflict guard (engine refuses Generate vs model-cache changes/second Generate, same-folder relight/preview/generate, model-job races, and update-apply under any job; legacy sync routes register as jobs; running_jobs in status). v0.138.0: relight atomic publish (cancel/failure leaves previous render + settings byte-identical; encode to temp then replace; output_published/previous_output_replaced in record; atomic relight_settings.json). v0.139.0: Generate atomic publish (exports staged + completeness-verified before replacing previous job; failed primary encode / EXR-primary-without-OpenEXR are errors, not hollow manifests; output_published/previous_job_replaced in manifest). v0.140.0: Stage & Looks sequence publish (stage/look sequences staged + verified before replacing the previous sequence, stale frames removed, input/output overlap and extra-frame mismatches refused, single exports refuse to overwrite their inputs in CLI + desktop, save_png atomic everywhere). v0.141.0: model completeness truth (install checks/records the HF repo file list; missing expected files = partial naming them, split snapshots never combine, legacy installs unverified not false-complete, verified-complete pill). v0.142.0: relight reads multi-layer EXR jobs (EXR-primary jobs preview/relit via layer fallback per pass, sequence/video still win over companion, corrupt EXR frame held in-slot, one decode per frame shared by all passes, input_format in record). v0.143.0: CLI Stage & Looks accept generated job folders (sequence/video/EXR character + plate jobs, alpha/depth auto-picked, explicit alpha/depth may be jobs, single-frame job writes one PNG, corrupt job frame fails without publishing; look grades a job's source pass). v0.144.0: relight Output Module parity (PNG/JPEG/TIFF sequence, container/codec/CRF video with matrix validation before render, exclusive publish across relit containers, desktop+CLI+AE import) + relight CLI sys NameError on clamped settings fixed v0.145.0: Blender add-on job-format parity (manifest-driven PNG/JPEG/TIFF sequences + MP4/MOV/MKV/WebM per-pass movies in plate/camera/depth-stage builders, video-only jobs load regardless of toggle, EXR-only jobs get an honest re-export message instead of an empty plate claiming manifest passes, natural frame order past 9999, loaded-not-claimed pass reporting). v0.146.0: DaVinci Resolve importer job-format parity (manifest-driven PNG/JPEG/TIFF sequences + MP4/MOV/MKV/WebM per-pass movies + EXR primary/companion + relit from relight_settings.json, stale-format/traversal rejection, named missing passes, gap/empty-first-frame warnings, existing-bin reuse, no-project and partial-import reporting). v0.147.0: Gradio Anime Relight parity (one-frame-per-pass bounded preview + honest missing-source error; exclusive sequence PNG/JPEG/TIFF OR video MP4/MOV/MKV/WebM output controls, ZIP = exactly the published output + settings, job-summary note names real sequence format). v0.148.0: Gradio Generate parity (real per-frame progress instead of pinned 10%, exclusive sequence/video/EXR output controls, one-frame previews). v0.149.0: desktop Relight animation-loop duplicate-id fix (ping-pong reachable again) + slider value readouts, live status regions, icon-button labels. v0.150.0: Fusion/Nuke layout job-format parity (manifest-driven PNG/JPEG/TIFF sequences + MP4/MOV/MKV/WebM per-pass movies + EXR primary/companion + relit from relight_settings.json, stale-format/traversal rejection, layout_plan with named missing passes, gap/empty-frame warnings, real Nuke first/last). v0.151.0: desktop Relight job-load truth (stale overlay/old clip cleared on switch or failed/empty/EXR load, out-of-order loads + stale live-relight responses dropped, job_frames manifest-strict with kind/format/warning, load summary in status). v0.148.0: Gradio Generate parity (real per-frame progress fraction instead of pinned 10%, exclusive sequence/video/EXR Output Module controls + EXR companion with pre-run validation, one-frame previews for video/EXR jobs). v0.152.0: desktop Stage & Looks stale-result truth (input changes/errors clear stale composite/strip, race guards + busy buttons, look thumbnails apply to the preview snapshot image/frame, status names it). v0.154.0: desktop Models busy/stale-result truth (action buttons disable during model jobs incl. filter re-renders, discovery search race guard + busy/Enter, discovery cards flip to Installed and sync on catalog remove, results headed by query+count). v0.153.0: desktop Generate stale-result truth (empty/unsupported input clears previous clip + names accepted types, input change clears old job previews, snapshot + busy button, finished-after-change job goes to Recent jobs unpainted, stale video errors dropped, BMP previews). v0.155.0: desktop player/preflight truth (timecode carry fix, explicit per-clip fps with approximate-frame labelling, Generate preflight-on-pick with early errors + output preview + true-fps frame stepping, Space-on-button double-toggle fix, progress-bar hide race). v0.156.0: desktop settings-apply truth (applySettings no longer clobbers a typed Relight job folder on every save; Generate device/alpha-quality/collision/resume + Relight output module persisted/restored, legacy GPU profile migrates high-quality alpha on with warning, empty Relight CRF refused instead of lossless). v0.157.0: desktop Stage & Looks preview-file truth (digest-named look previews, stale preview pruning). v0.158.0: desktop Generate trim/max-width controls wired (still-trim named in preflight). v0.159.0: desktop Models remove-button truth (malformed data-name outside the tag fixed — confirm named "undefined"; confirm now names model/state/size, per-model accessible names on all model actions). v0.160.0: desktop Relight render/preview busy + stale-result truth (busy-disabled Render/Save/previews/thumbnails, job snapshot with stale result/thumbnails dropped, previous result+thumbnails cleared on job load, live-relight errors surfaced once per job). v0.161.0: sync API route parity (legacy /api/generate, /api/relight, /api/preset-previews, /api/update/apply run the same job implementation as the async API — Output Module/trim/collision/resume/preflight no longer silently ignored on the sync surface; progress_log in sync responses). v0.162.0: custom preset/look delete truth (confirm-by-name + error-guarded desktop delete, backend refuses no-op deletes, extension-toggle crash guard) + Delete custom look button in Stage & Looks (API supported it, desktop never exposed it). v0.163.0: custom preset/look overwrite truth (confirm-by-stored-name before Relight render/save, preset/look import and look save replace a kept item; API saved/replaced reporting; stored-name status lines).
- v0.302.0: Unified Workspace Phase 2 Generate+Relight modes: Generate source+passes left / profile-speed-output inspector right / primary in top bar / progress in timeline status, no page scroll; Relight looks left / inspector right / rig chain timeline lane group / light handles overlay programme preview / hold-before + collapsed scopes dock; preview freshness observer; centre [preview,transport] invariant. Tests test_unified_workspace_phase2 + jsdom sim. Next: Phase 3 Stage+Color modes. Local only, no push; queue v0.301.0-v0.302.0 awaits John exact-range tap, GitHub live v0.300.0.
- v0.303.0: Unified Workspace Phase 3 Stage+Color modes + flow wiring: Stage sources left/inspector right/composite-always programme preview (plate/source default, never void)/stage chain lane group/job alpha auto-offered/clean-plate one-click; Color looks left/tools-inspector right/CC chain lane group/scopes collapsed dock/history-gallery-snapshots-draft collapsed rail decks never centre/hold-before/grade over composite-relit frame; rig key azimuth/elevation drives stage shadow geometry (rig_key_light_position, sign-tested) with XYZ pad named override (Follow rig key toggle). Tests test_unified_workspace_phase3 6 + jsdom sim 27 checks mode tour/shadow sign/override/decks/composite-default 0 errors. Next: Phase 4 export all pieces. Local only, no push; queue v0.301.0-v0.303.0 awaits John exact-range tap, GitHub live v0.300.0.
- v0.305.0: Unified Workspace Phase 4 export all pieces: Export mode (piece-group checkboxes, exclusive sequence/video, destination, timeline-status progress); amvfx/export_pieces.py composite + per-layer solo RGBA (alpha, blend/opacity in manifest not double-baked) + overlays + passes + clean plate/bg depth (solved into export when absent) + relit + graded (effect layers named cannot-solo) + stage character/shadow from rig key; manifest.json path/kind/layer/blend/opacity/timing/trim/fps/dimensions; Fusion/Nuke layouts from manifest (manifest_chain_plan), AE/Blender/Resolve read same pieces; CLI timeline export-pieces + POST /api/timeline/export-pieces cancellable. Tests test_unified_workspace_phase4_export_pieces 8 + jsdom export sim. Next: Phase 5/6 extension parity + polish, John photo tour. Local only, no push; queue v0.301.0-v0.305.0 awaits John exact-range tap, GitHub live v0.300.0.
- v0.306.0: Unified Workspace Phase 5 extension parity — export-pieces host import: audit found Phase 4 manifest write-only for AE/Blender/Resolve (only Fusion/Nuke consumed it; docs claim corrected); host_layout.pieces_to_timeline one conversion (chain enabled bottom->top blend/opacity, composite/graded/pass/clean-plate guides below, window timing intersected with export range + in_frame offset into piece media, path-escape refusal) mirrored parity-tested in CEP client, ScriptUI panel and standalone Resolve script; CEP tabs reordered desktop mode order Generate/Relight/Stage/Color Correction/Timeline/Export/Library/Customize + Export tab (folder, piece list, import into comp), Timeline tab names export folders and redirects; ScriptUI Export panel + doorway order; Resolve --export-pieces [--fusion] + job import refuses export folders by name; manifest_chain_plan window timing (Fusion Global/Trim, Nuke Read range/frame expression) + escape guard; CLI timeline import-pieces (Blender route: convert to amvfx_timeline.json then Timeline Stacks, WIP - experimental, may not work yet). Research verdicts in docs/RESEARCH_2026-12-24-workspace.md Phase 5 section. Tests test_unified_workspace_phase5_export_import 8 (engine/CLI/CEP/ScriptUI/Resolve parity). Next: Phase 6 Blender Export section + polish, John four-mode photo tour + real AE/Resolve import gate. Local only, no push; queue v0.301.0-v0.306.0 awaits John exact-range tap, GitHub live v0.300.0.
- v0.307.0: Unified Workspace Phase 6 Blender Export section + polish: audit found Blender route for export pieces was CLI convert-then-Timeline-Stacks only; panel sections now desktop mode order Generate/Relight/Stage/Color/Timeline/Export at host scale (Stage box moved ahead of Color, no renames, Library entries stay in Timeline box, no empty Customize box); Export — Pieces Import (WIP) section with export-pieces folder picker, piece-list summary (groups/counts, chain vs guides, fps, frame range, warnings capped+named) and one-click Import Export Pieces (VSE + compositor) building directly from the folder in a new scene, re-import sibling scene never clobbers; conversion embedded bpy-free in the standalone add-on mirroring host_layout.pieces_to_timeline exactly (chain enabled bottom->top blend/opacity, composite/graded/pass/clean-plate guides below, window timing intersected with export range + in_frame offset, path-escape refusal, unknown blend named normal, composite fallback base), feeding shared VSE/compositor builder cores extracted from Timeline Stacks. Research verdicts docs/RESEARCH_2026-12-24-workspace.md Phase 6 (VSE strips native blend_type/blend_alpha 1:1, subpanel DEFAULT_CLOSED split deferred until real-Blender verification). Tests test_unified_workspace_phase6_blender_export 8 parity/summary/mock-bpy VSE+compositor/reimport/panel-order. Next: John real Blender import + four-mode photo tour gate, production-ready audit. Local only, no push; queue v0.306.0-v0.307.0 awaits John exact-range tap, GitHub live v0.305.0.
- v0.308.0: AE precomp render-template fix + Blender visibility (two audits): AE root cause applyTemplate("H.264") nonexistent stock name (stock en-dash 15 Mbps), swallowed errors, Lossless=AVI on Windows, guessed .mov temp, om.file never read back, freshness gate on guessed path -> "did not produce a fresh movie file" + orphan AVI; shared parity render core both hosts enumerates om.templates (15/40/5 Mbps, custom H.264, Lossless with Alpha/Lossless/default), refetches output module, Format-derived extension, om.file read-back actual path gate any avi/mov/mp4, sibling pre-delete/cleanup, diagnostics template/module/Format/expected-vs-actual/status/errors in every failure, CEP preview/VID_EXTS accept avi; 6662 undocumented officially, unattributable while swallowed, no meaning invented. Blender root causes monolith panel persisted collapsed state, tab overflow, stale v0.288 zips, builders never switched workspace/editor (invisible success), plate inside default Cube, status-bar-only feedback, no panel version, registration no rollback, unguarded draw; parent panel NEW bl_idname AMVFX_PT_workspace + six subpanels Generate/Export open Relight/Stage/Color/Timeline DEFAULT_CLOSED, version+loaded path, guarded draw, _reveal workspace/scene/category after VSE/compositor/export/Build Everything (convert largest VIEW_3D when workspace absent, named), plate select/frame/Material Preview + untouched intersecting Cube hidden named never deleted, poll + last_result top of Generate + empty-folder named/picker invoke, registration rollback + guarded unregister, duplicate legacy+extension warning + installer enables exactly one copy, zip builders version-gated vs VERSION. Tests test_v0308_ae_blender_visibility AE mock matrix + Blender mock panel/reveal/registration/zip truth. Next: John real AE + Blender retest gate. Local only, no push; queue v0.306.0-v0.308.0 awaits John exact-range tap, GitHub live v0.305.0.
- v0.309.0: Production-ready audit, export-pieces staged publish: audit found re-export wrote pieces in place into the reused destination with manifest replaced only at the end, so cancel/failure left the old manifest describing a half-overwritten mix host import would composite, and sequence/video/group switches leaked stale exclusive outputs; pieces now render into hidden staging inside the destination and swap in only when pieces+manifest+host layouts complete, previous export byte-intact on cancel/failure, stale managed pieces removed on success, user files untouched; Workspace/Timeline last_section restore (settings enum predated both, always reopened Home); Generate EXR label exr/ not relit_exr/, Relight label names relit_exr/; legacy export_png/export_mp4 strict-bool. Research verdicts docs/RESEARCH_2026-12-24-workspace.md 2026-12-25 (Adobe output modules, CEP->UXP seam plan, Blender modifier-vs-strip, MBL hover/chain/Strength, Beeble EXR naming verified matching, Laminar rejected for core; marketing unverified). Audit slices CEP/ScriptUI, Blender/Resolve defaults, updater/installer, CLI parity uncovered, named not clean; suspected depth-polarity preview cache queued. Tests test_v0309_export_staged_publish 6. Next: John real AE/Blender/Resolve retest + uncovered audit slices. Local only, no push; queue v0.306.0-v0.309.0 awaits John exact-range tap, GitHub live v0.305.0.
- v0.310.0: Preview-cache truth (production-ready audit): suspected depth-polarity preview cache confirmed real — _preview_passes keyed on pass-file mtime/size only while cached depth flips per manifest depth_polarity, so a polarity-only manifest change previewed wrongly-oriented depth forever; key now carries polarity + pass paths. Stage alpha-1024 on-disk cache keyed job+frame+shape staged the previous clip's alpha after same-folder regeneration; now content-digested. Research docs/RESEARCH_2026-12-24-workspace.md 2026-12-25 early (Maxon Scene Light near-white depth verified matching, MBL Input/Output colour blocks queued honest sRGB slice, marketing unverified). Tests test_v0310_preview_cache_truth 2. Audit slices CEP/ScriptUI, Blender/Resolve, updater/installer, CLI parity still uncovered named. Local only, no push; queue v0.309.0-v0.310.0 awaits John exact-range tap, GitHub live v0.308.0.
- v0.313.1: UI redo Step 3 verify + geometry fixes (independent jsdom human-sim vs real sidecar, synthetic ProRes .mov/mp4/PNG/fabricated job, every tab clicked: preview truth/starter order/72 looks/62 tools/search-Clear/chain ops/relight presets+handles/stage composite/timeline lanes+scrub+split-duplicate-delete/export-library-system all pass, zero window errors; headless Chromium screenshots policy-blocked in build VM, visual proof = John retest). Defects found+fixed: centre preview 53.1% at 1280 (below 55% floor) -> applyLayout caps effective rails (55.0% @1280, 57.5% @1440, 68.8% @1920, 67.6% @900 collapsed); Split.js rail drag was dead (flex-basis overrode its % widths, persisted widths ignored, listener leak per render) -> native grid-var gutters pointer+keyboard clamped/persisted, Split.js vendored-unloaded; resize below 1100 now auto-collapses/restores inspector. Tests test_v0313_ui_redo_shell +1 geometry pin (15). Local only, no push; queue v0.309.0-v0.313.1 awaits John exact-range tap (GitHub live v0.308.0).
- v0.315.3: GPU detection truth (John GTX 1660 Super Ti 6GB CUDA installed read generic needs-GPU; gpu_probe nvidia-smi+torch build/arch/tiny-op+onnx present-vs-usable DirectML, diagnose CPU-torch/driver/env/sm/ONNX-CPU/provider-broken exact blocker+fix pip command; System Check + Generate inspector headline CUDA ready or blocker, one-click Install CUDA torch cu128 verified fresh interpreter; 6GB FP16/slicing defaults named+applied). Tests test_v0315_gpu_truth 10 mock matrix. Local only, no push.
- v0.315.2: model download manager in Library (disk usage header, per-model licence/commercial/profile/size/state, Download/Repair/Verify/Re-download/Uninstall/stale-cleanup; file-by-file byte progress + cancel between files, expected-list recorded pre-download so partial never reads installed, Repair resumes; verify completeness + SHA-256 hash-named blobs online comparison). Tests test_v0315_model_manager 5 mock downloads. Local only, no push.
- v0.315.1: pass model choice (click pass -> inspector model list licence/commercial/profile/size/state; only downloaded+wired selectable, Download auto-selects, unwired catalogue candidates unavailable named, derived passes named; choice governs Generate alpha 512/1024 + normal backend + GPU coercion named, persists settings, resume fingerprint, manifest model_choices provenance; backend refuses unknown/wrong-pass/unwired by name). Tests test_v0315_pass_models 6. Local only, no push.
- v0.315.0: preview playback (John loves UI v0.313.1, wants functions): duplicated-band root cause hidden-video+still stacked (display:block overrode [hidden]) fixed single-media + aspect-hugging stage; cached labelled H.264+AAC playback proxy (clip + job sequence/movie, cancellable job, partial never served, silent/no-ffmpeg named fallback); transport play/pause/step/scrub/loop/speed/timecode, rAF fps clock, frame-accurate mid-frame seek, audio in every studio, throttled in-place studio previews during playback. Tests test_v0315_playback 8. Local only, no push; queue v0.315.0 awaits John exact-range tap.
- v0.314.0: AE Quality RAM/traceback fix (John 2026-12-25 AE panel unable allocate 1.000 MB + tracebacks, wants Quality): root whole-clip/all-pass float32 retention + Windows-dead RAM warning + ONNX session cache never freed + MemoryError uncaught. Stage outputs float16, held frames shared, in-place normalise, sessions freed between stages, Marigold attention/VAE slicing + MPS fp16, Windows/mac RAM probe + activation-aware estimate + named downgrade suggestion (never silent), per-stage checkpoint resume (.amvfx_checkpoint, fingerprint-keyed, deleted on success), plain cause+fix errors with traceback to ~/.amvfx/logs/amvfx-error.log (CLI/desktop/CEP, queue detail keeps cause), CEP thread caps + Will-run line + queued snapshot refresh. Tests test_v0314_ae_quality_ram 8. Next: John Quality retest from AE panel. Local only, no push; queue v0.314.0 awaits John exact-range tap (GitHub live v0.313.1).
- v0.313.0: UI redo Step 2 (John 2026-12-25 photos: squished vertical pass cards, Pick-a-job black preview, Color nothing-matches, dead starter, orbs on black, empty Stage, Audio-only strip): new renderer shell from scratch per docs/UI_REDO_MBL_2026-12-25.md — 8 sections Generate/Relight/Stage/Color/Timeline/Export/Library/System, MBL anatomy (rail 280/preview dominant/inspector 320 collapsible/chain 110 Color+Relight only/44px info bar/one primary), AMVFX identity tokens gel pink #FF2E63 on #16171B; preview truth via G1 POST /api/clip-frame (mov/mp4/image extracted frame, cached), G2 job-info, G3 pass catalogue in status, G4 timeline/frame composite, G5 format-aware saveFile, G6 last_section export/library/system + rail bounds 260-300/300-340; Color looks/tools populated by default, starter Balance→Exposure→Bloom→Vignette→Grain works jobless; Timeline own section all lanes + silent-audio label; vendored offline MIT/ISC libs anime.js/three.js(lazy Relight gizmo)/Lucide/SortableJS/Floating UI/Split.js/vanilla-colorful with licences in desktop/renderer/vendor/README.md; 329 old-shell pin tests + 5 files removed named in docs/UI_REDO_OLD_PINS.md, new pins test_v0313_ui_redo_shell 14. Next: Step 3 proof on John's machine (design §7 acceptance, 1440/1280/900). Local only, no push; queue v0.309.0-v0.313.0 awaits John exact-range tap (GitHub live v0.308.0).
- v0.312.0: Host-defaults + CLI-parity audit fixes (slices named uncovered v0.311.0 now audited): Blender compositor frame timing written to node not image_user (was silent no-op), base-layer opacity/blend composited over transparent in Blender compositor + Resolve Fusion, Resolve timeline resolution applied + colour overlays named not vanished, default Cube/light arrows hide_render, VSE sequence-extend failure + movie audio drop named; CLI relight --settings recovers record output settings (explicit flags win, --also-exr added), CLI generate lite->gpu auto-switch parity. Research docs/RESEARCH_2026-12-24-workspace.md 2026-12-25 anchor (VSE ALPHA_OVER default official, Fusion Global/Trim separate). Tests test_v0312_host_defaults_cli_parity 10. Remaining named CLI gaps: pass-tool params, colour-stack CLI, saved-settings/custom-preset CLI, stage alpha-quality 512. Local only, no push; queue v0.309.0-v0.312.0 awaits John exact-range tap (GitHub live v0.308.0).
- v0.311.0: Input/Output colour blocks (MBL anatomy, queued slice built): fixed Input/Output blocks at both CC chain ends (cards + node terminals) declaring frame-value transfer sRGB/Linear/Rec.709, chain grades in sRGB working values, default identity byte-identical, transfer-only honesty (709 shares sRGB primaries, no ACES claim); declaration threaded through preview+cache key, render, job stack, presets, project, draft, snapshots, grade A/B, undo history, .cube bake; conversion-only chain renders/bakes; typos refused. Research docs/RESEARCH_2026-12-24-workspace.md 2026-12-25 morning (DA3 licence split re-verified, Tatami normal-convention conflict flagged, VRMBG-3.0 rejected non-commercial; updater/installer preservation read, no defect reproduced; CEP/ScriptUI, Blender/Resolve, CLI parity still uncovered named). Tests test_v0311_colour_mgmt_blocks 10. Local only, no push; queue v0.309.0-v0.311.0 awaits John exact-range tap, GitHub live v0.308.0.
- v0.304.0: AE CEP relight drag fix + timeline-synced Stage/Relight (John 2026-12-24 17:35): drag root cause relative dAz vs sin handle projection (2.64x mouse) -> absolute 1:1 grab-offset tracking, continuity branch back lights; comp layer sync poll 3s Stage+Relight (all kinds + mask/rotobrush badges, selection defaults/preservation); Stage from timeline character+plate -> AMVFX Shadow duplicate (masks/rotobrush carry, Fill+blur, between character/plate) from AE 3D light live expressions or rig key baked named; relight selected video/comp layer imports above source timing preserved, shape/text precompose named, stale placement fallback named. Tests test_cep_relight_drag_stage_sync 7 node/mock-AE. Next: Phase 4 export all pieces. Local only, no push; queue v0.301.0-v0.304.0 awaits John exact-range tap, GitHub live v0.300.0.
- v0.301.0: Unified Workspace Phase 1 (John 2026-12-24 16:59 photos): Workspace Work home, fixed frame, preview+transport+timeline mounted once never unmount, Generate/Relight/Stage/Color modes swap rails only, centre children exactly [preview,transport], preview area >=55%x50% geometry gates 1920/1440/1280, no page scroll, old studios routed to modes, subtrees moved not rebuilt. Tests test_unified_workspace_phase1. Next: Phase 2 Generate+Relight modes/rig lanes. Local only, no push; queue v0.301.0 awaits John exact-range tap, GitHub live v0.300.0.
- v0.300.0: UI redesign Phase 6 background depth mesh + Blender Cycles + AE Z-Stack v2 (John 2026-12-24), WIP - experimental, may not work yet until John Blender/AE verifies: amvfx/depth_mesh.py clean-plate bg depth -> pinhole OBJ/PLY grid mesh UVs/normals step decimation near/far/FOV geometry validation, character depth plane / convex-bulge silhouette extrude, manifest provenance; generated build_blender_scene.py (bg mesh+plate texture, character+alpha, camera from plate FOV, Cycles samples/denoise, key/fill/rim rig lights) + Blender operator, mock-bpy only; AE Z-Stack v2 CEP comp clean plate far + bands + character alpha-matted near + camera + lights, AE no-true-mesh limit named, ScriptUI doorway + undefined-builder fix; CLI depth-mesh, POST /api/depth-mesh, Relight grouped section, Stage doorway. Tests test_ui_redesign_phase6_depth_mesh 6. Next: production-ready audit queue. Local only, no push; queue v0.293.0-v0.300.0 awaits John exact-range tap, GitHub live v0.292.0.
- v0.299.0: UI redesign Phase 5 Poisson clean plate + background depth (John 2026-12-24): amvfx/clean_plate.py gradient-domain harmonic inpainting clean-room NumPy CG + pyramid init (threshold/dilate/feather/iterations/tolerance, residual+convergence provenance, named fallbacks whole-frame alpha + iteration cap, large-hole warning, filled-not-recovered honesty; LaMa weights provenance unverified, not bundled), background depth = depth hole inpainted, background-lit plate tied to rig key azimuth/elevation flat-wall neutral, hero-frame mode first (limitation named) + per-frame optional; CLI clean-plate, POST /api/clean-plate, Relight grouped clean-plate section + before/after, Stage Use-clean-plate doorway; presets Crimson Key/Stage Spot/Night Rim/Dual Rim/Neon Stage original tunings. Tests test_ui_redesign_phase5_clean_plate 9 synthetic wide-shot metrics. Next: Phase 6 background mesh/Cycles WIP. Local only, no push; queue v0.293.0-v0.299.0 awaits John exact-range tap, GitHub live v0.292.0.
- v0.298.0: UI redesign Phase 4 extension parity (John 2026-12-24): CEP tabs Generate/Relight/Color Correction/Timeline/Stage/Library/Customize mirroring WORK order/names, Timeline tab = builder+scene tools+Library doorway, Stage tab extracted from Relight (preview top, run last), flat single-accent no gradients, match-AE-colour default ON explicit opt-out preserved; ScriptUI quick panel (job/generate/import/relight preset + CEP/desktop doorway, plumbing collapsed last); Blender sections Generate/Relight/Color/Timeline/Stage; Resolve/Fusion/Nuke naming parity noted; installer flat tokens. Tests test_ui_redesign_phase4 8. Next: Phase 5 clean plate + background depth. Local only, no push; queue v0.293.0-v0.298.0 awaits John exact-range tap, GitHub live v0.292.0.
- v0.297.0: UI redesign Phase 3 CC polish + Stage shell (John 2026-12-24): CC header overflow (primary Render/Export+Queue visible), right rail Tools XOR Inspector one deck (chain/tool click swaps), tools categories one-open, inspector changed badges, chain=rig card, bypass-all pressed state, flat panels no gradient/glass; Stage studio shell browser Sources/Looks decks, centre preview+compare+hold-before+scopes, grouped inspector Placement/Shadow&rim/XYZ/Grade/Tools, bottom chain character/plate/shadow/grade honest bypass/amount (shadow/grade/scale real, rest disabled with engine reason), centre >=480px stack <=1380px no page scroll; alpha1024/contact+floor shadow/XYZ/multi/compare preserved. Next: Phase 4 extension parity. Local only, no push; queue v0.293.0-v0.297.0 awaits John exact-range tap, GitHub live v0.292.0.
- v0.296.0: UI redesign Phase 2 Relight MBL re-skin (John 2026-12-24): shared preset-browser component with CC looks (chips+cards, instant apply), light tools grid swapping inspector deck/group, rig chain bottom strip (icon/name/bypass/amount, click swaps inspector, + insert, reorder honestly disabled — lights sum), hold-before, shared scope dock histogram/waveform, centre >=480px rails stack <=1380px, no page scroll; alpha bypass/plate/drag-light/mini strip preserved. Next: Phase 3 CC polish + Stage shell. Local only, no push; queue v0.293.0-v0.296.0 awaits John's exact-range tap, GitHub live v0.292.0.
- v0.295.0: UI redesign Phase 0+1 (John 2026-12-24; plan docs/UI_REDESIGN_PLAN_2026-12-24.md, research docs/RESEARCH_2026-12-24.md): grouped nav Work/Library/System + drawn SVG icons, Latest/Archive folded into Updates, Stage/Looks & Presets renames, shared job-context bar across Work studios, studio skeleton tokens (rails 240/320, centre >=480px, stack <=1380px), Timeline top-level under Color Correction (existing editor/engine moved out of Relight, sources/preview/inspector rails, Relight mini light-keyframe strip; composite preview WIP-labelled). Next: Phase 2 Relight MBL re-skin. Local only, no push; queue v0.293.0-v0.295.0 awaits John's exact-range tap, GitHub live v0.292.0.
 v0.294.0: anchor bundle — deep-profile/CC-depth/timeline/Nuke/stale truth (bundle 2 today EST; three-way core audit: high10/high422/high444/main10/main12 encoded 8-bit yuv420p under deep labels — CODEC_PROFILE_PIX_FMT maps profile to pix_fmt, explicit hardware refused, auto falls back named, x265 deep pads width to 64 (aborts below, verified); CC preview+render fed raw exported depth so near-black jobs inverted fog/DOF vs Relight/Stage/Timeline — internal_depth_frame both paths; timeline relight layers never interpolated keyframed light animation and re-renders left stale frames outside the range — interpolated over job frames + exclusive stale cleanup reported; Nuke layout ignored timeline start/in/duration (full range at frame 0) — trimmed Read range + frame_mode expression matching Fusion; EXR companion unavailable listed missing exr/ in manifest with warning unrecorded — describe(exr_written) + recorded warning; relit_exr/ not a managed output so Generate overwrite left previous clip's companion; crop/resize never validated vs source dims — validate_output_geometry after decode before generate, 100MP budget; installer auto-update save never rescheduled — rescheduleAutoUpdate like main tab. Research: ASWF encoding guidelines + x264 profile docs (profile restricts tools, pix_fmt carries depth/chroma, must match), Foundry Read frame_mode. Deferred audit items for next anchor: project restore silently dropping incomplete queued renders (project._clean_queue vs render_queue.enqueue + renderer catch), editing a queued clip reverted by applySettings, updater preserving stale venv/node_modules across requirements/package.json changes, codec_level too low for dimensions, TIFF depth=8 writing 16-bit. Local only, no push; queue v0.283.1-v0.294.0 awaits John's exact-range tap, GitHub live v0.283.0).
 v0.293.0: morning model discovery — Mike0021 PBR LoRA licence verified + OmniSAM/PP-MattingV2 catalogued unwired (bundle 1 today EST; Mike0021/qwen-image-edit-2511-pbr-lora Apache-2.0 on official card 2026-12-24 after Dec 22-23 rate-limited lead, base Qwen-Image-Edit-2511 + Lightning LoRA Apache-2.0, author benchmark 42 glTF views albedo si-RMSE 0.108/roughness MAE 0.218/metallic MAE 0.255 vs wired Marigold IID 0.133/0.192/0.444, object-centric synthetic training, three prompts/frame, no normal/depth/AO/alpha; StudioYebisu-ship-it/OmniSAM fusion head Apache-2.0 only over BEN3 DINOv3-encoder + SAM 3.1 SAM-License gated + GPL-3.0 pipeline code, restricted class, no benchmark vs BiRefNet/BEN3; t04glovern/ppmattingv2-human-onnx Apache-2.0 lite human-only soft alpha CPU candidate; licence manifest regenerated 45 models/6 wired, IID ack names both Apache candidates; Syn2Real-Depth/Depth-NPU/video-depth GGUF Dec 23 repos checked, not catalogued - driving-scene/quantised duplicates of incumbents. Local only, no push; queue v0.283.1-v0.293.0 awaits John's exact-range tap, GitHub live v0.283.0).
 v0.292.0: evening bundle — theme-following window chrome + CEP match-host + icon titles (bundle 4 today EST; meta theme-color + Electron backgroundColor hardcoded midnight vs 6 themes — THEME_BG maps in renderer+main pinned to styles.css --bg by test, main reads ~/.amvfx/settings.json read-only for first paint both windows, color-scheme:dark declared desktop+CEP (Pages already had it); AE panel ignored host brightness — opt-in Customize "Match After Effects panel colour" (default off, persisted/sanitised) derives --bg/--panel/--panel2/--line/--ink/--muted from appSkinInfo panelBackgroundColorSRGB (0-255 RGBColor per bundled CSInterface), live via CSInterface.THEME_COLOR_CHANGED_EVENT, off removes inline vars, accents untouched, pure hostSkinColors node-tested dark/light/sRGB-preferred/junk/clamp; icon.svg/icon-small.svg/docs favicon gain role=img+<title>AMVFX</title>, small==favicon byte-identical kept; research: MDN theme-color re-read on content change + color-scheme, Adobe CEP ThemeColorChanged/appSkinInfo migration guide cross-checked. Local only, no push; queue v0.283.1-v0.292.0 awaits John's exact-range tap, GitHub live v0.283.0).
 v0.291.0: afternoon bundle — live auto-update toggle (reschedule IPC main+preload, disable cancels armed countdown, deferral waiting note survives ticks), player seekFrame re-anchors deadline playback for waveform/timeline-ruler/CC-sync seeks, timeline render bar truth (stale class/cancel cleared, clamped monotonic, status-before-error, 20 poll retries, hides on done), installer progress shows engine stage (bundle 3 today EST; research: Electron setProgressBar docs + MDN seeking/playbackRate cross-checked, taskbar progress noted not shipped; tests test_afternoon_update_seek_timeline_installer_truth 5. Local only, no push; queue v0.283.1-v0.291.0 awaits John's exact-range tap, GitHub live v0.283.0).
 v0.290.0: anchor bundle — also-EXR/CC-relit/timeline work-area truth (bundle 2 today EST; deferred v0.286 audit items closed: relight also-EXR companion merged into Generate exr/ overwriting it + stale frames outside work area mixed in — now own relit_exr/ exclusive publish, no-companion render removes previous (snapshot/revert carry exr_frames), record also_exr_written/relit_exr_dir, checkbox label names folder; CC source_pass=relit counted relit slots from 0 so job-frame work area errored/sliced wrong with misaligned passes — source_offset from relight_settings frame_range, validated vs job count, overlap graded + warned, non-overlap refused named, holders pre-advanced, names/animation/audio keep job frames, source_offset in record; timeline render dropped frame_range in desktop route + both UI routes — now passed direct+queued, engine validates via clean_frame_range, report frame_range, status names work-area frames; research: Adobe helpx Render Settings Time Span Work Area Only, OpenEXR docs layer=channel-name grouping, cross-checked. Local only, no push; queue v0.283.1-v0.290.0 awaits John's exact-range tap, GitHub live v0.283.0).
 v0.289.0: morning model discovery — PRISM-Flux + LTX Alpha Gen catalogued unwired (bundle 1 today EST; adirik/prism-flux2-klein-4B Dec 22 Apache-2.0 unified RGBX albedo/normal/depth/irradiance/roughness/metallic on FLUX.2-klein-base-4B, first catalogued Apache roughness+metallic candidate after Dec 22 non-commercial trio, but card has no training data/benchmark/VRAM, adaptation not original PRISM weights, needs authors' diffsynth pipeline, no AO/specular/alpha; Lightricks/LTX-2.5-22b-IC-LoRA-Alpha-Gen beta frame-aligned soft video matte no green screen/mask/prompt on 22B base, gated LTX-2.x Community License revenue cap + non-compete, no subject choice secondary report, stack size unverified; licence manifest regenerated 42 models/6 wired, IID ack names PRISM-Flux unbenchmarked; Mike0021 PBR LoRA official card licence still unverifiable, secondary Apache claims only, stays lead not catalogued; VideoMaMa++ paper-only lead, IntrinsicLayers Qwen-Image-2.1-based paper lead. Local only, no push; queue v0.283.1-v0.289.0 awaits John's exact-range tap, GitHub live v0.283.0).
 v0.288.0: evening bundle — stale manual-install zips + duplicate reduced-motion listener + AE hold-segment truth (bundle 5 today EST; CEP zip v0.263.0/Blender zips v0.44.0 vs v0.287.0 source, gitignored so updates never refreshed them and installer points at that zip — sync_host_extensions now rebuilds all three from payload, byte-identical left current, junk/stamp excluded, host-subset honoured, never raises; duplicate unguarded reducedMotionQuery listener applied {} before first status, consuming force-all so Customize controls stayed at HTML defaults over saved accent/animations/motion/hero and Save would write defaults back — guarded listener only; AE opacity hold keys HOLD/HOLD froze previous segment vs timeline easing-governs-starting-segment semantics, fade-in became pop — incoming from previous key/outgoing from this key in ScriptUI + CEP host; research: reduced-motion/autoplay pause guidance cross-checked WCAG 2.2.2 summaries, Adobe setInterpolationTypeAtKey in/out semantics from audit. Local only, no push; queue v0.283.1-v0.288.0 awaits John's exact-range tap, GitHub live v0.283.0).
 v0.287.0: afternoon bundle — preset-load leak + CC draft keep-for-later + packaged-update truth (bundle 4 today EST; applySettingsToSliders resets unspecified extra tools to registry defaults and un-dirties them so preset A's fog/grain cannot render inside preset B, main controls a partial import omits return to startup defaults; CC draft banner gains Keep for later — parked drafts in settings cc_draft_parked max 4 validated/project-stripped, autosave pauses only for the live-slot draft, restore swaps current autosave into the parked slot, discard confirms by name; packaged apply_blocked now honoured in main-process auto-update (no countdown armed, notification names packaged-release route), desktop apply result and installer check/install (no more 'Already up to date' over a waiting update, extension-sync outcome named); research: VS Code hot-exit docs, MDN playbackRate (player already re-anchors/reapplies, no change), electron-builder packaged route from anchor. Local only, no push; queue v0.283.1-v0.287.0 awaits John's exact-range tap, GitHub live v0.283.0).
 v0.286.0: anchor bundle — work-area/packaged-update/snapshot truth (three-way core audit frame_range/CC-relight/installer-updater; project FIELD_IDS gains rel-wa-use/in/out + jobs.work_area_job so work area + owning job survive save/open, inf field values dropped; Resolve _relit_start_frame treats frame_range null as whole-job clean; host_layout relit timeline_first from record frame_range — Fusion Global=timeline/Trim=source, Nuke first/last source + frame_mode expression offset, trimmed movie + starting_frame sequence align, whole-job unchanged; packaged Electron guard: shell passes AMVFX_PACKAGED, check names apply_blocked, apply_update refuses before download, desktop update-apply still syncs host extensions; desktop/node_modules preserved across updater + installer swaps, node_modules excluded from payload copy; revert_relight stages target before snapshotting current so full-shelf oldest revert cannot prune its target; CLI relight --frame-range START-END 1-based/whole + recorded frame_range from --settings honoured; research: electron-builder auto-update docs + Electron updating docs (packaged updates via release installers/electron-updater, app.isPackaged gate), Foundry Nuke Read docs (frame_mode expression relation, frame+499 example), Mike0021 PBR LoRA card fetch rate-limited again — stays lead not catalogued; deferred from audit, next anchors: relight extra-tool leak across presets, CC draft-restore decline destroying draft, also_exr stale merge into Generate exr/, CC source_pass=relit work-area, timeline render ignoring work area, stale extension zips. Local only, no push; queue v0.283.1-v0.286.0 awaits John's exact-range tap, GitHub live v0.283.0).
 v0.285.1: morning model discovery — metallic-gap models catalogued as licence warnings (Spellcast3D roughness+metallic Qwen-Image 2.1 LoRA, Qwen Research License cannot plug into commercial tool; Ubisoft CHORD texture PBR research-only copyleft + gated; Adobe RGB-to-X intrinsic decomposition noncommercial research only, released metallicity checkpoint differs from paper; all unwired, licence manifest regenerated 40 models/6 wired; Mike0021 qwen-image-edit-2511-pbr-lora Apache claim secondary-only + card fetch rate-limited, lead not catalogued; official HF cards/LICENSE verified 2026-12-22. Local only, no push; queue v0.283.1-v0.285.1 awaits John's exact-range tap, GitHub live v0.283.0).
 v0.285.0: evening bundle — CEP theme/rollover icons + macOS icon inset + hero particle truth (IconLight/IconDark were byte-identical dark squares, RollOver reused Normal: eight distinct generated marks light/dark x normal/rollover 23/46px transparent ground punched counter, manifest/build_cep/updater/completeness name full set; mac icon-mac.png artwork inset ~824/1024 body electron-builder mac.icon, win/linux full-bleed unchanged; hero wrapped particles respawned at canvas.width device px up to 2x CSS width half off-canvas, now CSS px, resize scales particles instead of reseeding; research: Adobe CEP cookbook <Icons> Normal/RollOver/DarkNormal/DarkRollOver + @2X, electron-builder icons docs mac 1024 source, macOS template body ~80% cross-checked; real AE/mac Dock still John's machine. Local only, no push; queue v0.283.1-v0.285.0 awaits John's exact-range tap, GitHub live v0.283.0).
 v0.284.0: anchor bundle — work-area relit alignment in hosts (bundle 24 frame_range now read everywhere: AE ScriptUI relit import conforms sequence fps record-else-manifest + layer startTime source in-point + frame_range.start/fps named in status, CEP same offset in alignNote, Resolve job_import_plan relit_start_frame validated (bool/invalid named+ignored) -> timeline stack record_frame + duration offset+frames + synthesised Fusion layer start, Blender add-on _relit_timing frame_start 1+start + actual relit duration in build_group (other passes/callers unchanged), Fusion pass-stack Loader Global/Trim at original numbers only when first>0 (whole-job unchanged, trimmed relit movie first=0 not offset there), standalone blender/amvfx_loader.py plate material animates PNG/JPEG/TIFF sequences SEQUENCE+ImageUser most-frame ext natural sort single=still; research verdicts: Adobe official docs AE sequence import assumes Sequence Footage preference fps default 30 unless conformed (helpx.adobe.com importing/interpreting footage; developer.adobe.com FileSource conformFrameRate errors on stills so sequences only), Blender official API ImageUser frame_start/frame_offset semantics docs.blender.org (scene S shows file (S-frame_start)+frame_offset+1), Blackmagic Fusion Reference Manual documents.blackmagicdesign.com + Loader write-ups Global In/Out place clip in comp range Trim selects source frames node produces no image outside Global range; real AE/Blender/Resolve/Fusion execution still John's machine. Local only, no push; queue v0.283.1-v0.284.0 awaits John's exact-range tap (GitHub live v0.283.0).
 v0.259.0: effects engine v2 backend (164 single-slider entries merged into 60 compound effects, 330 grouped typed params, MBL stage per effect, legacy aliases migrate saved stacks; layer schema v2 opacity/blend/target/locked with per-layer buffers + 15 blend modes, duplicates meaningful; 58/60 previewable, geometry/matte-from-luma honestly excluded, non-post relight noted approximations, pseudo lights nested, stage over plate/alpha; validation/clamp, compile preserves all layers + sparse flat dicts with notes; job-folder stack JSON, preset delete, API before_scopes + unique previews; pass_tools CLAHE clip/tiles etc.).
 v0.260.0: Color Correction tab (MBL-style fixed-height studio between Stage & Looks and Presets: Looks browser with own-frame thumbnails, centre before/after/split preview + scopes dock, Tools grid by category, bottom layer chain with stage filter/drag-drop/bypass/strength/blend/duplicate/delete/lock, inspector with all typed params grouped incl. points editor, target frame/subject/background; Effects & Colour panels removed from Generate/Relight/Stage leaving slim Open Color Correction link cards sharing job context; CSS design tokens, responsive collapse, forced-colors/reduced-motion; UI research doc committed).
 v0.261.0: whole-app UI polish (Format Options contextual by output mode + EXR companion in collapsible Image/Resize & Crop/Video Encode/EXR/Sequence sections with changed badges, ids/persistence unchanged; 70 look sliders + 45 stage tools categorised collapsible groups with search/badges; Relight tool groups selective-open first-per-tab, tab bar scroll-x in 340px column, responsive timeline clamp + centre player floors for 1280x720/1440x900/1920x1080; global spacing/radius/control-height/type tokens, panel margins/max-width, slider label/value layout, scrollbars/focus rings/empty states; Generate/Models/Updates/Customize collapsible sections; Presets links Color Correction looks browser).
 v0.263.0: overnight polish (jsdom human-input simulation 181/181 + CEP 16/16: duplicate-uid preset append, forward drag-reorder no-op, stale inspector, focus loss on rebuilds, empty/overwrite preset guards, export double-click, truthful bypass-all, focusable unavailable tools, locked replace/clear confirm, broken before frame; keyboard ? overlay/Ctrl+Tab/Alt+1-9/search focus/CC B/Ctrl+D/Delete/Alt+arrows/hold-\ before/Ctrl+S/Ctrl+E with player keys preserved; aria-current/labels/list roles/focus preservation; contrast all themes, --accent-text token; CEP Color tab open saved stack/apply preset to comp adjustment layer record-only + mapped AE defaults, ScriptUI noted).
 v0.266.0: overnight final polish bundle 8 (CEP panel visual parity: fixed chrome + internal tab scroll, desktop tokens, tablist aria, Color Correction tab name, collapsible Engine setup/Batch queue/Scene & timeline/Lights/Look/plugins/Character Stage/bridge groups with core actions outside, empty states naming next step; Gradio Color Correction desktop-only note + accordion + Pass options/Output format/Lights/Look & style/Relight output accordions; consistency sweep headings=nav, sentence-case buttons, one Ready wording, no user-facing 153-tools copy; docs/UI_REDO_SUMMARY_2026-12-21.md before/after per tab + John's on-machine checklist; union push manifest prepared vs GitHub v0.258.0, no push).
 v0.265.0: overnight QA bundle 7 (whole-app jsdom human-input simulation 248 checks + API error probes + 1280x720 CSS audit: Stage XYZ pad un-inverted + keyboard/ARIA/pointercancel + reset resets light, Customize preview panel no longer a theme button, Generate preview debounce cannot clobber run status, focus preserved across light/overlay/timeline/model/extension/preset rebuilds, delete selects neighbour, bad job folder has no fake sendable timeline, stage/look empty-name guards desktop+API, settings import confirm, nav fits 720p + Relight centre unclipped + card text wraps).
 v0.264.0: overnight polish bundle 6 (Home dashboard hero quick actions Generate/Relight/Color/Stage + recent jobs open-in-Relight/CC + system-status cards + first-run guide/empty states; installer grouped What updates/Preferences/Progress with stage+percent clarity on app tokens; Customize live scoped theme/accent/density preview incl. CC stage colours, theme swatches, preview-never-applies truth; README CC/effects-v2 + shortcuts, docs/COLOR_CORRECTION.md, Pages feature list; CC preview coalescing + 24-entry LRU cache, lazy look thumbs, registry load-once parallel; jsdom 19/19, Home ~1.23ms, cached paint ~1.03ms).
 v0.262.0: visual verification + Color Correction render/export (no headless browser on build VM -- bundled Chromium policy-gated, Playwright/Puppeteer downloads blocked -- so jsdom harness 63/63 + CSS audit at 1920x1080/1440x900/1280x720: nav perforation pointer-events, nested row-input vertical stretch, 1280px centred page column vs 540px dead gutter at 1920, CC 720p scopes/chain floors, studio centre columns at 1280 wide, CC 34px controls, micro-label contrast; effects.render_stack_job grades every frame pass-aware to exclusive sequence <job>/color/ or video <job>/color.<container> via Output Module rules, atomic publish, stack+record JSON; color-render job kind + POST /api/effects/render; CC Export select + Render/Export button + progress; timeline layer effects accept CC stack layers via apply_stack).
 v0.258.3: evening favicon truth (desktop+installer ICO favicon declares its real 16/32/48 sizes instead of sizes=any, which Chrome treated as beating the SVG; SVG favicon now the simplified icon-small.svg mark instead of full icon.svg artwork that mushes at tab size; brand mark unchanged). Evening bundle today EST (small fix + research, v0.258.2 landed minutes before; bundle 12 today). Research: HTML standard icon selection (sizes must not claim sizes the file lacks; last equally-appropriate wins) cross-checked against Chrome favicon-selection write-ups.
 v0.255.0: Blender + DaVinci parity + Fusion/Nuke layouts (Blender Timeline Stacks WIP: amvfx.build_vse_stack/build_compositor_stack/list_timeline_library, pure timeline_to_vse_plan/timeline_to_compositor_plan without bpy, new-scene VSE channel-per-layer + compositor AlphaOver/Mix chain, guides muted, library ~/.amvfx/timelines per-entry build; Resolve WIP: --timeline-json/--library/--fusion, pure timeline_to_resolve_plan/fusion_comp_plan, recordFrame+start/end splits/trims/duplicates, CompositeMode+Opacity, guides disabled tracks, Fusion Loaders+Merge chain Lock/Undo, Studio/external-scripting honesty; host_layout Merge chains in fusion .setting/nuke .nk guides passthrough viewer/output, CLI layouts + POST /api/layouts; desktop POST /api/transfer/file + Export Send to Blender/Resolve (WIP) file hand-off sent=false). WIP: not yet run inside real Blender/Resolve/Fusion/Nuke.
 v0.254.0: Transfer to AE + Library in AE (CEP host amvfxBuildTimelineJson builder core mirrored verbatim into ScriptUI Library-lite + generated standalone transfer script; 15 blend modes, splits/trims/blends/opacity/guide/adjustment+probed built-in effects/overlay approximations/rig lights/relight record null/scene-cut markers, clamps+skips named; CEP Library tab lists ~/.amvfx/timelines with Import to AE, Import tab Build timeline comp; desktop host_detect installed/running AE + choice, /api/hosts + /api/transfer/ae mailbox+jsx, AfterFX -r only when running, sent only on result-file confirmation, honest fallback; studio Export Send to After Effects (WIP)). WIP: not yet run inside real AE.
 v0.253.0: Relight Studio UI overhaul (desktop fixed-height Looks 240/centre flex/Tools 340 studio, tabbed Lights/Colour/Effects/Matte/Lens/Post/Export tools with search/groups/dirty badges, Looks cards + auto previews + apply-live, light list/editor/handles, overlay layers UI, AE-style timeline + library + async /api/timeline/render, pass-availability badges; rel-* ids moved not rebuilt).
 v0.252.0: timeline model + library + overlays backend (amvfx/timeline.py kind=amvfx-timeline schema=1, manifest-exclusive build with pass guide layers/source hero/relight layer + missing named, validate with job-folder media traversal guard, split/trim/duplicate/delete/reorder/add_overlay, 15 blend modes, keyframed opacity, composite + sequence render honouring split/scene-cut segment relight settings, CLI timeline build/render/validate; RelightSettings.overlays image/gradient/solid composited after the post chain via timeline.blend_frame, unreadable named in derived; timeline_library in <user_dir>/timelines atomic + corrupt named; desktop /api/timelines* + /api/timeline/build|validate).
 v0.251.0: pass-aware relight effects (components bundle into apply_post_chain: normal/NdotV/albedo/roughness/metallic/F0/AO/specular/diffuse/shadow/rim + used provenance; split subject -> lineart -> composite -> boundary -> lens order so background/lens effects + god-rays bg share survive composite_alpha; CoC depth blur, premultiplied blur/diffusion, specular/F0 halation/glow/highlights with roughness radius, geometry outline, depth dehaze/exponential fog/radial CA, discontinuity clarity/sharpen, AO/shadow grain, vignette subject protect, split/shadow-lift/posterize/wrap/edge-glow/gobo-parallax/god-rays-alpha/shadow-tint-AO/lineart-basecolor wiring; global colour stays global; radii resolution-scaled; neutral byte-identical; docs/PASS_AWARE_EFFECTS.md audit table).
 v0.250.0: afternoon player-visibility truth (Generate/Relight preview players pause on section leave + window hidden/minimised via Page Visibility, place kept + status note, no auto-resume; leaving Relight playing had fired live-relight engine renders per frame indefinitely, Generate audio played where Space no longer targeted it). Afternoon bundle today EST (small fix + research, anchor v0.249.0 landed minutes before; bundle 11 today). Research: MDN/W3C Page Visibility (document.hidden on minimise, pause-unwatched-video pattern), cross-checked.
 v0.240.0: evening forced-colors/motion/icon truth (desktop+installer+CEP forced-colors restates gradient-only state in Highlight/HighlightText, swatches keep real colours with Highlight ring, decorative hero/bg hide; OS reduced-motion toggle re-applies live on desktop+CEP without clobbering unsaved Customize edits; updater generated-icon restore list gains apple-touch-icon.png). Evening bundle today EST (small fix + research, afternoon bundle landed within the hour). Research: MDN forced-colors + CSS Color Adjustment spec (system colours, gradient/shadow dropping), Adobe CEP icon types cross-checked.
 v0.239.0: afternoon long-job truth (installer update-apply + desktop FFmpeg install as polled async jobs with real progress instead of synchronous routes the shell's 120s socket-inactivity timeout killed mid-download while work continued; installer reports check/apply state flips truthfully; ffmpeg-install job kind non-cancellable, conflicts generate/second-install/update/cleanup; shell apiTimeoutMs route-aware for remaining long sync routes). Afternoon bundle today EST. Research: Node http docs (request.setTimeout = socket inactivity), cross-checked v22/v24.
 v0.212.0: evening hero/Blender/packaging truth (hero particle canvas DPR-aware capped 2x + resolution-query resize on monitor-scale change + accent style-recalc cached; Linux Blender detection honours XDG_CONFIG_HOME, version parse anchored above scripts/addons so dotted usernames no longer misroute legacy installs; CEP/Blender zip builders exclude *.tmp/OS junk, write atomically, CEP build requires the manifest panel icons; desktop accent swatches aria-labelled). Evening bundle #4 today EST. Research: Blender manual directory layout (XDG + <ver> above scripts/) and MDN devicePixelRatio canvas guidance, cross-checked. Backlog: BLENDER_USER_RESOURCES replaces the user dir itself, so its Blender version is not in the path -- detection there needs a version source before it can choose extensions vs legacy.
 v0.211.0: desktop window/player/installer truth (window size/position/maximized persist in ~/.amvfx with off-screen recentre — Electron 33 has no built-in persistence; sequence playback deadline-based instead of tick-counted so 2x/4x keep time, scrub re-anchors; held Space/M/L/F no longer flip-flop via key repeat; installer elapsed-time ticker instead of stale status at a milestone percent). Afternoon bundle #3 today EST.
 v0.210.0: import/update/stage/relight truth (settings import no longer wipes preferences on presets-only/wrong file; UTF-16 settings/presets load instead of corrupt-defaults-then-destroy; bad extension manifest skipped not 500; partial update archive refused + absent non-core payload kept not deleted; Character Stage premultiplied resize kills dark fringe, depth stays straight; specular F0 linear-consistent derived vs supplied; non-executable ffmpeg refused + honest encode error). Anchor bundle #2 today EST.
 v0.208.0: on-accent contrast truth (white label on accent gradient was 1.11:1 mono / 1.54:1 neon; WCAG luminance pick vs worse gradient stop, desktop+installer, pill.on follows accent2), CEP focus-visible beyond swatches, Resolve script __version__ stamp pinned to VERSION, apple-touch-icon 180px generated+completeness-checked, theme-color metas. Evening bundle #4 today EST.
 v0.182.0: customize truth — Sunset/Forest themes persist (were missing from settings enum), custom accents applied on body so they win over theme rules (desktop + CEP), active theme/accent marked, CEP background video honours animations-off, icon set regenerates when any file missing/corrupt.

1. **Character Stage** — WIP (started 2026-12-10, v0.47.0 core
   engine `amvfx/character_stage.py`: plate sampling for light
   colour/direction, contact/cast shadow from alpha+depth, rim/back
   light auto-matched to the plate, depth-aware placement, composite
   preview; v0.48.0: CLI `amvfx stage` surface; v0.49.0: desktop
   Stage & Looks surface, aspect-preserving depth-aware placement).
   Remaining: verify in real AE. (v0.55.0: shadow opacity/softness + rim strength controls in desktop + CEP. v0.53.0: AE CEP Character Stage section — pickers, placement sliders, finishing look, preview + import into comp. v0.51.0: video-sequence staging in CLI — character/plate folders, frame-matched.)
2. **AMV Looks Pack** — WIP (started 2026-12-10, v0.47.0 core engine
   `amvfx/looks.py`: lift/gamma/gain/contrast/saturation/temperature
   looks, 8 built-ins, .cube LUT generate/parse/apply). Remaining:
   film-strip looks browser with live previews on the user's clip,
   one-click apply, shareable preset export in the UI (v0.48.0:
   CLI `amvfx look` apply/export/list + `GET /api/looks`; v0.49.0:
   desktop film-strip on the user's image, one-click apply +
   .cube export, custom-look sliders). Remaining: video-clip previews in the film-strip (image frames only so far), light-rig looks. (v0.53.0: `amvfx look` grades a folder of frames. v0.54.0: grain spatial field + Vintage Grain built-in, per-frame grain seed in sequences.) (v0.51.0: glow + vignette spatial look fields, Dream Glow + Spotlight Stage built-ins, desktop sliders; LUT export strips spatial with a plain note. v0.52.0: rays spatial field + God Rays built-in, desktop slider.)
3. **Third-party AE plugin integration** — WIP (started
   2026-12-10, v0.48.0 core `amvfx/ae_plugins.py`: official
   `app.effects` ExtendScript probe, registry for Optical Flares /
   Saber / Deep Glow / Magic Bullet Looks / Red Giant / Sapphire /
   BCC, unlockable-preset availability naming the missing plugin;
   CLI `amvfx plugins` + `/api/ae-plugins/*`; v0.50.0: CEP panel
   wiring — Detect button in Relight Studio, detected/locked report
   remembered between restarts, Apply adds the real AE-reported
   effect to the selected layer). Remaining: safe parameter presets per plugin. (v0.53.0: presets pick the fitting effect out of a suite; no fitting effect = stays locked with the reason. v0.54.0: multi-effect stacks — primary + detected companions, applied in one undo group.) Original
   plan: detect
   installed AE plugins (Optical Flares, Saber, Deep Glow, Magic
   Bullet Looks, Red Giant, Sapphire, BCC…) via CEP/ExtendScript
   effect match-name probing; detected plugins unlock extra
   presets/options as effect stacks; undetected features name the
   plugin needed. Never bundle third-party code/assets.
4. **Custom presets/styles forever** — WIP (started 2026-12-10,
   v0.47.0: versioned preset schema v2 with automatic v1 migration,
   old presets load unchanged, future-schema files never wiped,
   single-preset export/import; v0.49.0: custom looks as a second
   style type — versioned custom_looks.json, validated load,
   export/import, in settings export/import, apply-by-name
   everywhere). Remaining: none known — verify in real use. (v0.52.0: desktop Export/Import file buttons for single presets and looks, API export/import for presets.)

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
| In-app relight preview | Drag-a-light preview using the passes | Three.js / custom shader on the passes | DONE 2026-12-10 (v0.27.0, John request, 5-loop build): Anime Relight shades with ALL passes, not depth alone (depth-only relight is the AvoidAEP Studio workflow in youtube M3Jh5BTtKAw, clean-room) — `amvfx/relight.py` (2.5D positions from depth, wrapped/cel diffuse from normal, basecolor albedo, GGX from roughness/metallic/specular F0, AO, alpha composite, depth cast shadows, line-art preserve, 6 presets, settings JSON) + CLI `python -m amvfx relight` + Gradio Anime Relight panel (preset/per-light/global sliders, preview + sequence render) + AE ScriptUI & CEP Anime Relight sections (build comp w/ controls null, render+import); `tests/test_relight.py`. Drag-on-preview shipped v0.38.0; animated light keyframes shipped v0.39.0 (start/end keyframe, linear/smooth easing, shortest-arc azimuth; mid keyframe shipped v0.42.0 (start -> mid -> end, per-field timelines); arbitrary N-keyframe curves are the next step) |
| AE graph tooling | In-depth graph/easing editor inside the AE integration (Flow-style: curve presets, easing library applied to keyframes) | ExtendScript keyframe APIs + CEP UI | Lives in the AE panel, not the pass pipeline; Flow is the reference UX |
| Motion vectors pass | Optical-flow MVs for post motion blur | RAFT flow | Useful in Nuke/AE; niche audience |
| Frame interpolation | Slow-motion / fps conversion of passes | RIFE | Must interpolate all passes consistently |
| Face / body tracking | Landmarks + segmentation for characters | MediaPipe | Different audience (VTuber/mocap); scope risk |
| Camera rig + scene blocking | A camera matched to the plate (aspect, focal feel, horizon, ground plane) with position/rotation controls, so editors can plan moves against the shot | Depth + plate metadata; Blender camera tools | Stepping stone toward the diorama vision below; bounded pieces only. First stone SHIPPED 2026-11-18 (v0.4.0): camera-from-plate in the Blender add-on (background image + render res + framing). Second stone SHIPPED 2026-11-19 (v0.5.0): ground plane (AMVFX_Ground, plate-width, depth prop, dark rough material, "Scene Planning" panel box). Third stone SHIPPED 2026-11-20 (v0.6.0): depth-layer stage (AMVFX_Layer_00..N, source masked per depth band with soft Map Range ramps, Z-spaced, distance-ratio rescale to hold framing). Fourth stone SHIPPED 2026-11-21 (v0.7.0): light-direction overlay (AMVFX_KeyLight Sun + AMVFX_LightArrow cone, azimuth/elevation/strength panel props, classic three-point defaults 315°/45°; pure math in `amvfx/lighting.py` + `tests/test_lighting.py`, headless test extended). Fifth stone SHIPPED 2026-11-22 (v0.8.0): motion-path overlay (AMVFX_MotionPath curve + AMVFX_Path_NN empties, dolly-in / arc / truck, all aimed at the plate; pure math in `amvfx/motion_path.py` + `tests/test_motion_path.py`, headless test extended). Sixth stone SHIPPED 2026-11-23 (v0.9.0): animate the camera along the path (Follow Path constraint + Locked Track aim at the plate centre + keyframed Evaluation Time, LINEAR, 48 frames from frame 1 by default; pure math in `amvfx/path_animation.py` + `tests/test_path_animation.py`, headless test extended). Seventh stone SHIPPED 2026-11-24 (v0.10.0): subject path (AMVFX_SubjectPath curve + AMVFX_Subject_NN markers in the plate plane, walk / rise / circle, each marker facing its direction of travel; pure math in `amvfx/subject_path.py` + `tests/test_subject_path.py`, headless test extended). Eighth stone SHIPPED 2026-11-25 (v0.11.0): animate the subject along its path (marker `AMVFX_Subject_00` driven along AMVFX_SubjectPath with Follow Path, curve-follow ON so its Y axis rides the travel direction, Evaluation Time keyframed 0 -> frames LINEAR; pure math in `amvfx/subject_animation.py` + `tests/test_subject_animation.py`, headless test extended). Ninth stone SHIPPED 2026-11-26 (v0.12.0): animate the key light along an arc (AMVFX_LightPath curve + AMVFX_LightArc_NN empties, Follow Path curve-follow off + Damped Track -Z aim at the plate centre — Damped Track, not Locked Track, because the arc leaves the y=0 plane — Evaluation Time keyframed 0 -> frames LINEAR, 60° sweep centred on the panel azimuth at the panel elevation by default; pure math in `amvfx/light_animation.py` + `tests/test_light_animation.py`, headless test extended). Tenth stone SHIPPED 2026-11-27 (v0.13.0): a fill light on its own arc (AMVFX_FillLight Sun + cool-blue AMVFX_FillArrow cone, az 45° / el 30° / strength 1.5 — half the key, the 2:1 key:fill ratio — arc sweeps left-to-right against the key's right-to-left, so the ratio travels during the shot; pure math in `amvfx/fill_animation.py` + `tests/test_fill_animation.py`, headless test extended). Eleventh stone SHIPPED 2026-11-28 (v0.14.0): a back/rim light on its own arc (AMVFX_RimLight Sun + warm-orange AMVFX_RimArrow cone, az 225° / el 45° / strength 1.5 — back-left, same side as the 315 key, ~45° behind the subject, above head height, half the key — arc sweeps right-to-left WITH the key, so the edge light stays on the key side while the fill moves against both; pure math in `amvfx/rim_animation.py` + `tests/test_rim_animation.py`, headless test extended). Twelfth stone SHIPPED 2026-11-29 (v0.15.0): a background/practical light on its own arc (AMVFX_BgLight Sun + green AMVFX_BgArrow cone, az 0° / el 20° / strength 1.0 — straight in front, camera side, low, a third of the key — arc sweeps left-to-right AGAINST the key, with the fill, so the backdrop wash travels against the key while the rim stays on the key side; pure math in `amvfx/background_animation.py` + `tests/test_background_animation.py`, headless test extended). The four-point rig is now COMPLETE. Thirteenth stone SHIPPED 2026-11-30 (v0.16.0): a visible practical lamp in frame (AMVFX_Practical parent empty + base/stand/shade/bulb meshes on the floor at the background azimuth, distance 2.5, height 0.9 — a lamp the camera can see — with an emissive warm-tungsten bulb ~2700 K and a 2.0 W Point light inside the shade, about an 800 lm LED bulb, so the backdrop wash has a visible source; pure math in `amvfx/practical_lamp.py` + `tests/test_practical_lamp.py`, headless test extended). Fourteenth stone SHIPPED 2026-12-01 (v0.17.0): animate the lamp along a floor arc with the wash (AMVFX_PracticalPath curve + AMVFX_PracticalArc_NN empties, Follow Path curve-follow off + NO aim constraint — the lamp stays upright and its Point light is omnidirectional — Evaluation Time keyframed 0 -> frames LINEAR, 60° sweep centred on the panel azimuth at the lamp's own distance on the floor, left-to-right WITH the background wash so the visible source travels with the light it motivates; pure math in `amvfx/practical_animation.py` + `tests/test_practical_animation.py`, headless test extended). Fifteenth stone SHIPPED 2026-12-02 (v0.18.0): a second background wash from the other side (AMVFX_BgLight2 Sun + magenta AMVFX_Bg2Arrow cone, az 180° / el 20° / strength 1.0 — behind the plate, the same strength as the first wash, the even pair the backdrop guides require — arc sweeps right-to-left WITH the key, against the first wash, so the two washes cross; pure math in `amvfx/second_background_animation.py` + `tests/test_second_background_animation.py`, headless test extended). Sixteenth stone SHIPPED 2026-12-03 (v0.19.0): a gel colour for the two washes (`amvfx/wash_gel.py` — eight gels as linear RGB planning colours, recommended complementary pairs — + `bg_gel`/`bg2_gel` panel props, defaults Green/Magenta = the arrows' old colours, so the default look is unchanged except the Suns now carry the colour their arrows already showed; Sun colour + arrow colour follow the panel gel, "None (white)" gives back the plain even backdrop; pure math in `amvfx/wash_gel.py` + `tests/test_wash_gel.py` incl. add-on parity check, headless test extended). Seventeenth stone SHIPPED 2026-12-04 (v0.20.0): gel colours for the key/fill/rim lights (two new gels — Warm, pale CTO, and Cool, pale CTB — + `light_gel`/`fill_gel`/`rim_gel` panel props, defaults warm/cool/orange = the warm-key/cool-fill split the gel guides describe, the key's gel kept light so skin tones stay believable; Sun colour + arrow colour follow the panel gel, "None (white)" gives back the plain white rig). Eighteenth stone SHIPPED 2026-12-05 (v0.21.0): named lighting presets for the rig (Interview / Music video / Noir — one click sets all five lights' azimuth, elevation, strength and gel; Interview is the panel defaults, named; Music video is saturated complementary gels with a strong magenta rim; Noir is low-key 15:1 with a steep hard white key, almost no fill and a dark backdrop; pure math in `amvfx/lighting_presets.py` + `tests/test_lighting_presets.py` incl. add-on parity check, headless test extended). Twentieth stone SHIPPED 2026-12-07 (v0.23.0): animate the second lamp along a floor arc with the back wash (AMVFX_Practical2Path curve + AMVFX_Practical2Arc_NN empties, Follow Path curve-follow off + NO aim constraint — the lamp stays upright and its Point light is omnidirectional — Evaluation Time keyframed 0 -> frames LINEAR, 60° sweep centred on the panel azimuth at the lamp's own distance on the floor, right-to-left WITH the key and the second wash, against the first wash and the first lamp, so the two lamps cross; pure math in `amvfx/second_practical_animation.py` + `tests/test_second_practical_animation.py`, headless test extended). Twenty-first stone SHIPPED 2026-12-08 (v0.24.0): gel colours for the two practical lamps (a new "tungsten" gel in `amvfx/wash_gel.py` — the bulb colour the lamps already had, (1.0, 0.65, 0.35) ~2700 K — + `lamp_gel`/`lamp2_gel` panel props, defaults tungsten/tungsten so the default look is unchanged; the bulb AND its Point light take the same panel gel, so the glow and the light never disagree; the recommended pair is tungsten + cool, opposite colour temperatures; the second lamp gets its own glow material `AMVFX_Practical2Glow` — the two lamps used to share one, which would have meant gelling one lamp re-colours the other's bulb too; pure math in `amvfx/practical_lamp.py` (`bulb_color_for_gel`) + `tests/test_practical_lamp.py` / `tests/test_second_practical_lamp.py`, `tests/test_wash_gel.py` incl. add-on parity check, headless test extended). Twenty-second stone SHIPPED 2026-12-09 (v0.25.0): the lighting presets set the lamp gels too (Interview keeps tungsten + tungsten, Music video takes the lamps warm + saturated, Noir drops them to a dim warm bulb at 0.5 W — a preset that sets a look sets the whole look, lamps included; pure math in `amvfx/lighting_presets.py` (`preset_lamp_settings`) + `tests/test_lighting_presets.py` incl. add-on parity check, headless test extended). Twenty-third stone SHIPPED 2026-12-10 (v0.26.0): a rig master dimmer — one exposure slider (0-2.0, default 1.0) scaling all five Suns, both Point lights and the bulb glow together, live, ratios preserved, gels and positions untouched, panel strengths never rewritten, presets never touch it; pure math in `amvfx/master_dimmer.py` + `tests/test_master_dimmer.py` incl. add-on parity, headless test extended. Twenty-fourth stone SHIPPED 2026-12-10 (v0.40.0): animate the master dimmer — keyframed rig fade in/out over a chosen frame range (from/to/frames/start, linear/smooth), with a persistent frame-change handler re-applying the dimmer in playback because Blender does not fire update callbacks for animated properties; pure math in `amvfx/master_dimmer.py` (`dimmer_fade_keyframes`/`dimmer_at_frame`) + tests. Next stone: a second fade segment (fade in, hold, fade out) as one operator. |
| 3D diorama / parallax stage | Plate split into depth layers on a mini 3D stage to preview camera moves, parallax and light direction before committing | Existing depth/alpha passes; Blender planes or an in-app 3D preview | Part of the conceptual camera/diorama track (2026-11-16); research + small prototypes first. First stone SHIPPED 2026-11-20 (v0.6.0): Blender depth-layer stage (see camera-rig row). Research 2026-11-20 (mouzeclick, olaf-motion, actionvfx — agree): the standard 2.5D workflow is 3–5 layers spaced on Z, pushed layers rescaled by the distance ratio (twice as far = 200%), camera animated, layers still; depth-map + Displacement Map is the faster alternative but stretches edges when pushed |
| Lighting + motion-path planner | Overlays showing key-light direction, shadow side, and subject/camera motion paths over the plate or stage | Normal/depth passes; vector overlays | Planning aid for AMV editors; starts as research/overlays, not a renderer. First step SHIPPED 2026-11-21 (v0.7.0): key-light direction overlay in the Blender add-on (Sun + arrow, three-point defaults). Second step SHIPPED 2026-11-22 (v0.8.0): motion-path overlay (curve + empties, dolly-in / arc / truck). Third step SHIPPED 2026-11-23 (v0.9.0): animate the camera along the path (Follow Path + Locked Track aim + keyframed Evaluation Time, LINEAR). Fourth step SHIPPED 2026-11-24 (v0.10.0): subject path (curve + markers in the plate plane, walk / rise / circle, markers facing travel direction — the actor half of blocking, planned against the camera path). Fifth step SHIPPED 2026-11-25 (v0.11.0): animate the subject along its path (marker 00 driven along the subject path with Follow Path, curve-follow on, Evaluation Time 0 -> frames LINEAR — the actor's move plays in the timeline against the camera's). Sixth step SHIPPED 2026-11-26 (v0.12.0): animate the key light along an arc (arc curve + step empties, Follow Path + Damped Track aim at the plate — the light's move against the subject's and the camera's, so the key direction travels mid-shot). Seventh step SHIPPED 2026-11-27 (v0.13.0): a fill light on its own arc (fill Sun + cool-blue arrow, arc sweeps left-to-right against the key's right-to-left, so the key-to-fill ratio travels during the shot — the three-point rig is now two-thirds built). Eighth step SHIPPED 2026-11-28 (v0.14.0): a back/rim light on its own arc (rim Sun + warm-orange arrow, az 225° back-left, el 45° above head height, half the key — arc sweeps right-to-left with the key, so the edge light stays on the key side while the fill moves against both; the three-point rig is now COMPLETE). Ninth step SHIPPED 2026-11-29 (v0.15.0): a background/practical light on its own arc (background Sun + green arrow, az 0° straight in front, el 20° low, a third of the key — arc sweeps left-to-right against the key, with the fill, so the backdrop wash travels against the key while the rim stays on the key side; the four-point rig is now COMPLETE). Tenth step SHIPPED 2026-11-30 (v0.16.0): a visible practical lamp in frame (floor lamp on the ground plane at the background azimuth, emissive warm-tungsten bulb + 2.0 W Point light inside the shade — the visible source for the background wash, the alibi/worker split the lighting guides agree on). Eleventh step SHIPPED 2026-12-01 (v0.17.0): animate the practical lamp along a floor arc with the wash (Follow Path curve-follow off, no aim — the Point light is omnidirectional — step empties are unrotated floor markers; the lamp's azimuth at every step equals the wash's, so the source and the light never disagree mid-shot). Twelfth step SHIPPED 2026-12-02 (v0.18.0): a second background wash from the other side (second wash Sun + magenta arrow, az 180° behind the plate, el 20°, strength 1.0 — the same as the first wash, the even pair — arc sweeps right-to-left with the key, against the first wash, so the two washes cross; the honest limit is recorded: a Sun behind the plate lights the floor pool and the layer backs, not the plate's front faces). Thirteenth step SHIPPED 2026-12-03 (v0.19.0): a gel colour for the two washes (Sun + arrow take the same panel gel, green + magenta by default — the colour-split background is planned, not fixed). Fourteenth step SHIPPED 2026-12-04 (v0.20.0): gel colours for the key/fill/rim lights (Sun + arrow take the same panel gel, pale warm key + pale cool fill + warm orange rim by default — the warm-key/cool-fill split is planned, not fixed). Fifteenth step SHIPPED 2026-12-05 (v0.21.0): named lighting presets for the rig (Interview / Music video / Noir — one click sets all five lights' azimuth, elevation, strength and gel, so an editor starts from a known look instead of dialling each light). Sixteenth step SHIPPED 2026-12-06 (v0.22.0): a second practical lamp for the second wash (floor lamp on the ground plane behind the plate at the second wash's azimuth, the same lamp built twice, sharing the first lamp's materials — the visible source for the back wash, the two lamps straddling the plate the way the two washes straddle the backdrop). Seventeenth step SHIPPED 2026-12-07 (v0.23.0): animate the second lamp along a floor arc with the back wash (right-to-left, with the key, against the first wash and the first lamp — the two lamps cross while each lamp travels with its wash, so the pair of lamps and the pair of washes travel as a matched set; the first lamp's move is never disturbed). Twenty-first stone SHIPPED 2026-12-08 (v0.24.0): gel colours for the two practical lamps — see the camera-rig row. Twenty-second step SHIPPED 2026-12-09 (v0.25.0): the lighting presets set the lamp gels too — see the camera-rig row. Twenty-third step SHIPPED 2026-12-10 (v0.26.0): a rig master dimmer, one exposure slider for the whole rig — see the camera-rig row. Animated master dimmer SHIPPED v0.40.0 — see the camera-rig row. Next: fade-in/hold/fade-out as one operator. |
| Depth-map 3D lighting guide | Show editors how to turn the depth pass into real 3D geometry (AE displacement / Blender displacement, both already in AMVFX) and throw a point light at it, so a flat clip can be relit in 3D | Existing depth pass + Blender add-on displacement | Research 2026-11-17: AMV tutorials already teach this exact move with generated depth maps ("3D Lighting with Depth Maps in After Effects", amvtutorial.com) and AE 2025+ native 3D camera/spotlight setups; a worked guide + preset fits the scene-planning track — docs-sized, not a new model. DONE 2026-11-19 (v0.5.0): docs/depth-3d-lighting-guide.md (AE Displacement Map + 3D layer + Point light; Blender Z-Depth + light + ground plane; normal-pass light-direction tip). Sources re-verified 2026-11-19: amvtutorial listing + two Adobe helpx pages. |

| AE UXP panel (CEP successor) | The CEP panel rewritten as a UXP plugin before CEP is phased out | UXP 9.4 (AE Beta 27.1 public beta) | Research 2026-12-17 (Adobe developer blog + Adobe Community announcement, agree): UXP plugin development is in public beta in After Effects (Beta) 27.1; CEP is disabled by default Dec 2028 (users can re-enable), Exchange stops new CEP submissions Dec 2028, CEP removal from new AE versions begins Dec 2029; standalone ExtendScript/ScriptUI is expected to keep working. Verdict: no action needed now -- CEP panel + ScriptUI panel both stay valid for years; plan a UXP port as a 2027-28 track, ScriptUI is the long-lived fallback. |
| Movie colour tags (primaries/transfer) | Exported pass/relit movies carry bt709 primaries+transfer metadata so AE/Resolve colour management does not guess | ffmpeg scale filter out_primaries/out_trc or per-codec bitstream filters | Found 2026-12-17 (anchor audit, ffprobe-verified): encode passes -color_primaries/-color_trc bt709 but output files report both unknown for h264/prores/vp9 (matrix+range do land; pixels are correct bt709). Metadata-only. DONE 2026-12-18 (v0.214.0 anchor): scale out_color_matrix/out_range + setparams stamps primaries/transfer/matrix/range on the frames for every codec/container (incl. legacy encode_mp4, previously untagged); ffprobe-asserted in tests. |
| AE CEP import format truth | CEP import honours the manifest-declared format/container and reports missing declared passes instead of substituting stale formats | AE/cep-extension/host/AMVFX_Host.jsx | Found 2026-12-18 (anchor audit): host falls back from declared image format/movie container to any stale sequence/container, collects missing passes but returns unqualified OK, relit import prefers stale relit/ sequence over declared movie and ignores relight_settings.json. Fix: manifest-declared mode is exclusive, filesystem fallback only for legacy/no-manifest jobs, missing declared passes in status payload. DONE 2026-12-18 (v0.216.0 evening, CEP host + ScriptUI panel parity, relit declared-mode too). |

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

## Research queue status (2026-12-19 loop, closed out at v0.238.0)

The 20-item prioritised queue in `docs/RESEARCH_2026-12-19.md`
(EZFrames / Laminar / aescripts / Beeble clean-room research) is
**done, items 1-20**, shipped across v0.220.0-v0.238.0 on top of
the v0.219.0 AE-sync fix. Per item:

1. Settings-truth audit + effective-settings manifest — DONE
   v0.220.0 (alpha checkbox sync, live Will-run line, preflight
   `effective_settings` + `ignored_overrides`).
2. Benchmark harness — DONE v0.222.0 (fixed synthetic clip,
   per-stage sec/fps, markdown/JSON; provider + precision added
   v0.238.0; cached weights only, never downloads).
3. System Check panel — DONE v0.229.0 (truthful ONNX/torch/GPU
   rows, per-pass models, per-profile verdicts, CEP button).
4. Suggest Settings — DONE v0.223.0 (structured suggestion +
   Apply, never auto-applies) and v0.238.0 (sampling inside the
   trim range, checked seeks, disjoint windows). Pass-set
   suggestion was not built; the suggestion is speed profile +
   hold ratio only.
5. Held-frame report + keep-blinks — DONE v0.221.0
   (`hold_report` in manifest/desktop/history) and v0.232.0
   (keep-blinks default on, desktop/CLI/Suggest/benchmark).
6. Character-region motion counting for holds — DONE v0.232.0
   (32px grid + half-offset worst-cell guard, so blink-sized
   concentrated motion breaks a hold).
7. Hard-cut detection pre-pass — DONE v0.228.0 (scene cuts at
   0.30 mean-abs-diff in the manifest, alpha temporal smoothing
   resets at exactly those frames; deflicker reset v0.235.0).
8. Depth white-near/far toggle + 16-bit EXR depth — DONE
   v0.221.0 (`depth_polarity`, exported pass only, internal
   depth unchanged) on the existing multi-layer EXR output
   (HALF/16-bit float channels in `amvfx/io_utils.py`).
9. Alpha passthrough — DONE v0.223.0 (`alpha_source`
   auto/input/model/chroma; embedded matte passes through
   exactly, no alpha model run).
10. Pass-monitor contact sheet — DONE v0.228.0
    (`contact_sheet.png` at publish, missing/empty/invalid
    passes named, desktop + CEP display).
11. Revert-after-restart + batch queue in AE — DONE v0.234.0
    (CEP batch queue with per-job snapshots; relight revert
    snapshots, newest 10, revert-again redoes).
12. Split/Rejoin Scenes — DONE v0.235.0 (CEP + ScriptUI, one
    comp per shot from manifest `scene_cuts`, master rejoin).
13. Relight rig auto-build + read AE comp lights — DONE
    v0.236.0 (CEP + ScriptUI; pure conversion helpers in
    `amvfx/relight.py`, round-trip tested).
14. Settings in output names + remembered panel settings —
    DONE v0.227.0 (CEP remembered settings, versioned
    sanitized schema) and v0.233.0 (opt-in
    `settings_in_output_name`).
15. Workspace cleanup with cache size — DONE v0.222.0
    (read-only workspace report) and v0.233.0 (confirmed
    cleanup, dry-run by default, explicit confirm required).
16. Opt-in diagnostics export, no footage — DONE v0.231.0
    (CLI/API/desktop; basenames only, secrets dropped).
17. Model licence manifest + NC-weight check — DONE v0.231.0
    (`docs/MODEL_LICENCES.md` + `models_licences.json`
    generated from the catalog; stale/wired-NC/unknown/
    unacknowledged-restricted fails tests).
18. DirectML FP16 — DONE v0.238.0 as provider/precision truth,
    not a speed claim (provider preference
    auto/cuda/directml/coreml/cpu honoured with fallback
    named; opt-in FP16 with FP32 retry named; no speedup
    claimed without a benchmark on the user's machine).
19. Temporal deflicker — DONE v0.235.0 (opt-in EMA 0-0.9,
    default off; depth + Marigold normals, resets at scene
    cuts, held frames exact).
20. One-step Blender/Resolve import — DONE v0.237.0 (Blender
    Build Everything + Job Status header; Resolve opt-in
    timeline stack, default bin import unchanged).

Supporting truth bundles in the same run: v0.224.0 Blender
manifest-exclusive import, v0.225.0 AE render-queue safety,
v0.226.0 Resolve import truth + CLI `--version`, v0.230.0 AE
import truth + relight-controls honesty. Final verification
and the stale-test-pin fixes are recorded in Done below; no
version bump was needed for the closeout (test pins + docs
only, no product code change), so the loop ends at v0.238.0.
Still owed, unchanged: John's on-machine retest (GPU alpha /
Fastest / AE panel / Blender / Resolve), and a GitHub push of
the queued versions only on his approval for that exact range.

## Done

- **2026-12-20 (v0.249.0, anchor bundle — core-QA wiring truth for
  v0.242.0-v0.248.0; bundle #10 today EST)** - Core workflow:
  today's rapid additive surfaces (MBL relight layout, Output
  Module, 63 relight tools, 45 pass tools, 45 stage tools)
  actually driving the engine. Three read-only audits verified:
  Generate Format Options never sent; 63 extra sliders never
  built (host-exists guard) with a latent back-light trap;
  preset snap-back + custom presets moving no sliders; MBL chain
  filtering defeated by CSS display vs [hidden]; gobo/rays/tint
  not live-wired; hardware-encode auto with no fallback and -crf
  passed to NVENC/QSV/VAAPI; keyframe_distance dropping CRF;
  skip_existing stale frames under new settings/fingerprint;
  cross-combination options failing late or silently ignored;
  pass-tool/plate overwriting originals; stage scale translating
  instead of scaling; blanket -10..10 stage clamp (rotation
  capped 2 degrees in UI); unvalidated pass-tool params
  (crashes, 40 GB allocation attempt, NaN-black); frozen grain;
  outline crash on 1px; alpha_bypass broken via --set. All fixed
  (see CHANGELOG v0.249.0) with 3 new test files. Research:
  Adobe AE docs (straight alpha retains accurate colour vs
  premultiplied matted) + FFmpeg/NVIDIA sources (listed HW
  encoder != usable device; only an encode proves it) — probe +
  named fallback is the implemented contract. Model discovery
  already ran in today's morning bundle (v0.240.1). Checks: full
  pytest, node --check (syntax only), app import; AE/Blender/
  Resolve/GPU on John's machine still unverified. Push: GitHub
  v0.240.1; v0.241.0-v0.249.0 queued in one union manifest
  awaiting John's tap for that exact range (asked once in the
  AMVFX chat for v0.241.0-v0.248.0; range now extended, not
  re-asked). Next anchor: John's on-machine retest after push,
  then Character Stage/Looks video previews.

- **2026-12-19 (v0.238.0, final loop closeout — verification +
  research-queue status; no version bump)** - The 20-item
  research queue is closed out above (items 1-20 done across
  v0.220.0-v0.238.0, with the two honest caveats: no pass-set
  suggestion in #4, no FP16 speedup claimed in #18). Final
  verification: full pytest first run 1826 passed / 9 failed,
  all 9 stale test pins, no product bug (Blender bl_info
  already (0, 238, 0) while three tests still asserted
  (0, 237, 0); v0.229.0/v0.230.0/v0.231.0 version tests never
  re-pinned; CEP manifest check renamed `out` -> `job.out` in
  the v0.234.0 batch queue; ScriptUI EXR layer push changed
  shape in v0.230.0) — pins updated to the current truth,
  9/9 re-run green, full suite re-run **1835 passed**
  (test_blender_addon excluded, bpy absent). `node --check`
  clean on all 7 tracked JS/JSX files (JSX via .js copies)
  plus the installer.html inline script. App import OK with
  sanitized no_proxy. No product code changed in the closeout
  (test pins + docs only), so no v0.239.0 bump; the loop ends
  at v0.238.0. Union push manifest prepared locally from
  0e2b782 (v0.216.0) to HEAD, text files only, marketplace/
  and .github/workflows/ excluded — NOT pushed; GitHub push
  still needs John's approval for the exact queued range, and
  his on-machine GPU/AE/Blender/Resolve retest is still owed.

- **2026-12-19 (v0.218.0, anchor bundle — installer/resume/desktop/AE truth; bundle #2 today EST)** - Core-first audit (pipeline/CLI/Gradio, host integrations, desktop/installer/updater) + research (PyInstaller docs: --add-data DEST is a destination directory, "." for top-level files — cross-checked 2 doc versions; Blender manifest blender_version_max is exclusive, AMVFX declares none, permissions match actual file-only access; Resolve Folder.GetSubFolderList vs MediaStorage variant confirmed; AE app.effects matchName stable/localized displayName confirmed). Shipped: (1) installer build payload files dest "." (frozen bundle had app.py/app.py, VERSION/VERSION — offline installs broken), missing payload item fails build; strong install marker (version-like VERSION + amvfx/__init__.py + app.py) so a lone app.py no longer bypasses the non-install refusal; payload ancestor/descendant targets refused; core payload preflight (typed) before touching target; backup-dir swap with rollback; updater CORE check type-aware. (2) Resume fingerprint records hold_threshold (quality exact-only vs balanced tolerance resumed as identical); pass movies decode-probed (decodable/dims/frame count) before resume hit. (3) Desktop api() settles on res error/aborted (engine death mid-body hung job polling + poisoned settings-save chain). (4) Corrupt custom_presets/custom_looks named in status warnings + .bak before next save. (5) AE ScriptUI macOS tilde defaults expand (quoted ~/ never expands in sh), typed ~/ paths expand, empty-Source Import/Relight alerts instead of throwing; CEP light drag relative (rim/back 180 no longer snap to front, back-half azimuths reachable). (6) Resolve + host_layout partial/invalid relight_settings.json treated as legacy scan, relit no longer silently dropped. Checks: pytest 1594 passed (test_blender_addon excluded, bpy absent; changelog-version test re-run green after entry landed), app import OK (sanitized no_proxy), node --check desktop/main.js + CEP main.js + ScriptUI panel (syntax only, not run in AE), installer --dry-run OK. Push: GitHub still v0.208.0; approval covered v0.208.0 only, so v0.209.0-v0.218.0 queue locally in one union manifest awaiting John's tap. Next anchor candidates from audit: Blender add-on manifest-exclusive import (stale-mode substitution, the last host), AE selected-clip render-queue hazards, preflight speed validation, EXR companion manifest files truth.

- **2026-12-19 (v0.217.0, morning model-discovery bundle — alpha; bundle #1 today EST)** - BEN3 (`PramaLLC/BEN3`, multi-hypothesis image+video background removal) and PixelMatte (`WhiteYC/PixelMatte`, Apache-2.0 trimap matting, one pixel-space DiT pass) catalogued unwired: BEN3's open checkpoint is the generator only (proprietary fusion stage behind the headline numbers not included, so those numbers do not describe it) and its bundled DINOv3 encoder makes it restricted, not plain MIT; PixelMatte is the ViTMatte refinement slot without the non-commercial training-data caveat, but two large subfolder checkpoints (HiDream-8B 2048px / PRX-7B 1024px) + authors' package + synthesised trimap keep it unwired until a user-clip benchmark vs BiRefNet HR-matting. Licence classifier: DINOv3 License and LTX-2.x Community License ($10M revenue cap) now restricted instead of yes/unknown; HF house licences (`license: other` + `license_name`) now surface the real name in discovery + verify_repo instead of unknown. Recorded in MODELS.md, not listed: BiRefNet-V2 (benchmark checkpoints only, no general/matting weights, author points at v1), LTX-2.5 Alpha Gen (gated LoRA on gated 22B base, revenue-capped, H100-class), MultiMatte (Apache tag on merged SAM 3 weights cannot override base terms). Checks: pytest 1577 passed (test_blender_addon excluded, bpy absent), app import OK (sanitized no_proxy). Push: GitHub still v0.208.0; approval covered v0.208.0 only, so v0.209.0-v0.217.0 queue locally in one union manifest awaiting John's tap. Next wiring evidence: BEN3 open checkpoint vs BiRefNet/BEN2 and PixelMatte trimap refinement vs BiRefNet HR-matting on a user clip.

- **2026-12-18 (v0.216.0, evening bundle — AE import/icon truth; bundle #4 today EST)** - CEP host + ScriptUI panel import is manifest-exclusive (sequence = declared format only, video = declared file only with traversal names refused, EXR = exr/ layers only; stale other-mode output never substitutes, filesystem scan legacy/no-manifest only), only declared passes imported, missing declared passes named in the OK/status payload (EXR-primary/companion absence too). Relit import follows relight_settings.json declared mode/container in both panels, missing declared output named, sequence conforms at the record fps; ScriptUI relit status names the movie instead of "0 frame(s)". CEP client page gains favicon (existing IconDark.png) + theme-color. Research: Adobe ImportOptions sequence docs (developer.adobe.com) cross-checked with the scripting-guide mirror; internal host_layout.py is the declared-format reference. Push: GitHub still v0.208.0; approval covered v0.208.0 only, so v0.209.0-v0.216.0 queue locally in one union manifest awaiting John's tap. Real-AE import still unverified on John's machine.

- **2026-12-18 (v0.215.0, afternoon bundle — shell/player/installer truth; bundle #3 today EST)** - Second-instance `--installer` argv honoured (installer shortcut while app running opened nothing before; Electron app docs: second-instance argv is the second launch's command line), no-window macOS relaunch boots, boot single-flight. Auto-update notification click focuses + lands on Updates (Notification 'click' event, Electron docs). Saved window size clamped to display-union box (monitor-spanning kept). Player: play/pause/volumechange element events sync button state (MDN media events), play button aria state/next action, mute in sequence/none explains instead of silently muting next video, failed relight overlay hides + names fix. Installer GUI: Restart disabled while busy (could relaunch mid-apply), progress aria-valuetext percent. Push: GitHub still v0.208.0; approval covered v0.208.0 only, so v0.209.0-v0.215.0 queue locally in one union manifest awaiting John's tap. Checks: full pytest 1572 passed + 1 stale source pin updated (installerWindow.focus -> focusWindow) and re-run green with new tests (33 passed), node --check main/preload/app/installer-inline, version stamps coherent 0.215.0. Electron packaged behaviour on John's machine still unverified.
- **2026-12-18 (v0.214.0, anchor bundle — colour/Blender-env/label truth; bundle #2 today EST)** - Movie colour tags DONE (backlog row above): output-option tags never landed primaries/transfer; filter-chain scale+setparams now stamps BT.709 on frames for h264/h265/prores/vp9 x mp4/mov/mkv/webm + legacy encode_mp4, ffprobe-verified in tests (research: FFmpeg scale/setparams docs + Autodesk Flow ffmpeg-8 note agree encoder takes colour from frames). Blender env detection: BLENDER_USER_RESOURCES/SCRIPTS/EXTENSIONS honoured in host_extensions + installer (manual: RESOURCES replaces user dir, finer BLENDER_USER_* win); version not in path so both legacy + Extensions-layout copies install/sync. Desktop + CEP controls: all inputs/selects programmatic labels (for=/aria-label), test-enforced. Resolve importer: pool.GetSubFolderList(root) is not a MediaPool method (Folder.GetSubFolderList() no-arg per Blackmagic API doc) -- real-project import crashed; fixed + stubs corrected. Installer: refuses non-install target with payload-name conflicts (desktop/docs/examples user folders were rmtree'd), naming them. CLI relight: progress to stderr (stdout JSON alone), RuntimeError/OSError one-line error exit 1 (generate parity). Push: GitHub still v0.208.0; John's approval covered v0.208.0 only, so v0.209.0-v0.214.0 queue locally in one union manifest awaiting his tap. Next anchor: John's on-machine retest (GPU alpha/Fastest/AE panel) once pushed; Character Stage/Looks video previews.
- **2026-12-18 (v0.213.0, morning model-discovery bundle — AO/PBR; bundle #1 today EST)** - Marigold V2 (`huawei-bayerlab/marigold-v2-0`, Apache-2.0 depth+normals+albedo LoRAs on the also-Apache Qwen-Image-Edit-2509 base) and Comfy Tatami (`Comfy-Org/Comfy-Tatami`, Apache-2.0 texture PBR LoRAs incl. the first catalogued real AO predictor) added unwired: both LoRA-only repos needing the 20B Qwen base separately (Install alone not runnable, ~17 GB VRAM at 1024px for Marigold V2), Marigold V2 has no roughness/metallic head, Tatami is flat-texture-trained with no metallic map - wiring needs user-clip/texture benchmarks vs the wired Marigold v1.1/IID + derived AO. Licence classifier: Qwen Research License Agreement (Qwen-Image-2.1 class, non-commercial) now non-commercial instead of unknown, distinct from the Apache Qwen-Image-Edit base. Recorded in MODELS.md: SuperMat (no weights licence + SD2.1 base - not listed), ShadeNet (Apache-tagged, Flickr8k/Marigold-label provenance unclear - lead only), Albedo LBM CC BY-NC, PIXLRelight CC BY-NC / UniRelight NVIDIA OneWay Noncommercial - not used. Next wiring evidence: Marigold V2 vs DA2-Small/Marigold v1.1 on a user clip (needs Qwen base + 17 GB VRAM machine); Tatami AO/roughness on a user texture.
- **2026-12-17 (v0.209.0, morning model-discovery bundle — normals/depth; bundle #1 today EST)** - TIPSv2 L/14 DPT (`google/tipsv2-l14-dpt`) catalogued unwired: Apache-2.0 depth + surface normals (+ ADE20K segmentation) in one forward pass, the permissive rival to Depth Anything V2 Small + derived/Marigold normals; caveats pinned in the entry (heads trained on NYU Depth V2 indoor only, `trust_remote_code`, heads-only repo with the `google/tipsv2-l14` backbone auto-loaded separately, so Install is not the whole model) and wiring needs a user-clip benchmark vs the incumbents. Licence classifier: NVIDIA Source Code License (research/evaluation only, unspelled in its name) now non-commercial instead of "unknown", kept distinct from the NVIDIA Open Model License; PINE (CC BY-NC weights, Apache code, gated DINOv3 encoder), TransNormal-2 (CC BY-NC + FLUX Non-Commercial v2.1) and HyDen MoGe-v2 normals (FAIR Noncommercial) recorded in MODELS.md as not used, spellings test-pinned. Blender `bl_info` version stamp was stale at 0.206.1 against VERSION 0.208.0 (full suite caught it) — re-cohered to 0.209.0 with the other stamps. Checks: pytest 1525 passed + the bl_info test re-run green after the stamp fix (1526 total, test_blender_addon excluded, bpy absent), app import OK (sanitized no_proxy). Next wiring evidence: TIPSv2 vs DA2-Small depth / Marigold normals on a user clip.
- **2026-12-16 (v0.207.0, afternoon bundle — desktop app/player/installer/user-friendliness; bundle #3 today EST)** - Core workflows: staying in the app, auto-update actually applying, installer preserving preferences. Electron shell had no navigation guard: preload bridge (engine API + session token) injects on every navigation and dropping a clip outside the Generate stage navigated the window to that file. Now `guardWindow` on main + installer windows: `will-navigate` limited to renderer index/installer (real-path dirname check), `setWindowOpenHandler` denies + http(s) to system browser, webview attach denied (Electron security guidance: limit navigation, deny unexpected window creation). Dialogs parent to the asking window (`BrowserWindow.fromWebContents(sender)`, argument omitted when parentless), `open-path` validates input. Countdown truth: installer mode / main window closed no longer promises "Auto-updating in Xs" nobody applies; renderer countdown defers while jobs run (`countdownDeferral`, node-tested) instead of eating the engine job-conflict refusal and losing the update until the next interval. Installer GUI: unread settings disable the auto-update tick and Install never writes the guessed value over the saved preference; Restart-now button after update. Player: sequence frame load errors named with frame number + pause; `loadSequence` unloads previous video. Checks: node --check main.js/app.js/installer script; targeted pytest 69 + 41 passed (new test_afternoon_nav_installer_countdown_truth 8 tests); app import OK (sanitized no_proxy). Electron packaged behaviour on John's machine still unverified.
- **2026-12-16 (v0.206.1, anchor bundle — held-frame/Suggest/System-Check truth; bundle #2 today EST)** - Core workflow: Generate speed features from v0.204.0/v0.205.0 telling the truth. Hold detection compared a sparse signature (every 8th pixel, channels averaged): a mouth moving between grid points and an equal-channel-mean colour swap both reproduced as "held", freezing their passes. Now full-frame per-channel (`speed.is_held`: mean abs diff under the profile threshold AND changed-pixel fraction guard scaling with threshold, row-blocked so 4K pairs allocate no second float frame), compared against the last non-held anchor so slow drift cannot chain; Quality remains pixel-exact. Chroma held frame's source pass is its own despill recomputed, not the anchor's copied. Suggest Settings diffed frames spaced across the clip — an on-twos test clip measured 0% holds; now short consecutive windows (start/thirds/end, neighbours only, seek landing point irrelevant), downscaled 160px signatures before float conversion (was 32 full-res float frames), input sanitising (NaN/inf hold ratio, negative dims), video-only in preflight (stills got a suggestion), measured hold ratio feeds `estimate_seconds`. System Check: macOS RAM via sysctl (row vanished), torch-missing fix text, disk row names app drive. Research: holds are consecutive duplicates on twos/threes (FlowMorph guide + Flowframes dedup docs agree; Flowframes warns dark/low-contrast/slow frames get wrongly deduped — supports the stricter metric); OpenCV docs: VideoCapture seek behaviour is backend-dependent (window-internal neighbours stay consecutive regardless). Checks: pytest 1513 passed (test_blender_addon excluded, bpy absent), app.py import OK; GPU/AE/Electron behaviour on John's machine still unverified, incl. the owed alpha-1024/ffmpeg/AE-sync retest. Next anchor: verify installer/updater + host-extension sync on a real update (v0.183.0 requirement), or Character Stage/Looks video previews.
- **2026-12-16 (v0.206.0, morning model-discovery bundle; bundle #1 today EST)** - Basecolor/roughness/metallic focus (Marigold IID slot). Material Anything estimator (`xanderhuang/material_estimator`, CVPR 2025 triple-head albedo/roughness/metallic/bump) added unwired: HF weights + official 3DTopia repo Apache-2.0, SD2.1 backbone keeps RAIL so it classifies restricted (test-pinned); object/mesh-centric (normal + confidence mask + prompt per view, rendered-Objaverse training), so wiring needs synthesised inputs + a user-clip benchmark vs Marigold IID. Licence classifier: NVIDIA Open Model License + Stability AI Community License were "unknown", CC-BY-SA read plain "yes" via the cc-by- marker - all now restricted, `openrail++` tag pinned restricted, dead openrail permissive marker removed. Recorded in MODELS.md: DualMat (SOTA claims, no permissive weights release - not listed), IntrinsicAnything (posed multi-view inverse-rendering optimisation, 30.9 GB unlicensed third-party HF copy - not used), kurzemnieks Marigold IID ONNX export (uploaded 2026-12-15, 0 downloads, RAIL - lead to verify vs incumbent, not catalogued), DiffusionRenderer row corrected (Cosmos weights NVIDIA Open Model License with attribution/"Built on NVIDIA Cosmos" duties; SVD original Nvidia Source Code + Stability Community; ~28 GB/checkpoint, 16 GB image / 27 GB video VRAM, no single HF repo to catalogue). v0.204.0/v0.205.0 shipped Dec 15 evening EST on John's direction (speed/profile coherence, Ultra Fast, held-frame reuse, Suggest Settings, System Check - see CHANGELOG). Next wiring evidence: Material Anything vs Marigold IID on a user clip; verify the ONNX IID export's outputs vs the wired model before any lite-profile IID.
- **2026-12-15 (v0.203.0, evening bundle — icon/animation/customization/host extensions; bundle #4 today EST)** - Core workflow: packaged app + host-extension sync telling the truth. electron-builder `extraResources` shipped only amvfx/AE/DaVinci/VERSION/models.json, but packaged APP_DIR is process.resourcesPath and the sidecar reads `Blender Export/` (host sync source), `CHANGELOG.md` (Latest Update), `desktop/make_icons.py` (icon regen, executed by Python so the asar copy cannot serve) and `blender/` from it — Blender copies silently never synced from a packaged install, Latest Update was empty, CEP icons could not regenerate. All four now ship as real payload (desktop filtered to make_icons/assets/renderer/README, no node_modules; research: electron-builder extraResources land outside asar under resourcesPath, cross-checked two sources). Sync rows with status "skipped" (payload missing) counted as success in desktop + installer ("at the app version" while a host never synced) — now counted with errors. `_ensure_cep_icons` gated on 2 of 4 CEP icons (IconLight + IconDark@2X), syncing partial/corrupt sets to AE (generic panel icon on that theme/DPI; Adobe CEP cookbook 23px/@2X naming re-verified) — gate removed, ensure_icons' decode-verified completeness check is the gate. Extensions tab: built-ins showed registry v1.0 and "enabled" with payload absent — now app version + "payload missing" pill with repair step. Customize parity: CEP theme change resets accent to the theme pair (THEME_ACCENTS pinned to CEP CSS; a once-picked accent overrode every later theme, no way back; cleared accent drops inline vars); installer window applies saved theme/accent/density/animations-off/reduced-motion (it shared styles.css' pulsing brand mark but ignored settings). CHANGELOG v0.202.0 entry restored (Latest Update showed v0.201.0 as newest). Checks: pytest 1491 passed (test_blender_addon excluded, bpy absent), node --check desktop+CEP JS and both JSX (via .js copy), app import OK; packaged build + AE/Electron host behaviour unverified on John's machine. Next anchor: verify installer/updater + host-extension sync on a real update (v0.183.0 requirement), incl. a packaged-build Blender sync.
- **2026-12-15 (v0.202.0, afternoon slot — preview-player load/error truth; bundle #3 today EST, small-fix mode since anchor shipped 16:40)** - Core workflow: picking a new clip in the desktop preview. `loadVideo()` never paused the previous clip (only the button said paused), never reset frame/seek/readout, and removing `src` without `load()` does not unload it (HTML spec) — the old clip kept playing under the new name and live relight rendered the PREVIOUS clip's frame over the new clip at frame 0. Now resets synchronously before the file-URL await; `clear()` actually unloads; `loadSequence()` ends a stale scrub. A clip the browser cannot decode was a silent black player under "Previewing/Loaded": new `error` listener names the MediaError (MDN: 2 network/engine, 3 decode/corrupt, 4 codec/container — Generate may still handle it via ffmpeg, convert to MP4 H.264 to preview), ignoring unload-triggered errors and code 1 aborts. Checks: node --check, new tests/test_player_load_reset_error_truth.py; Electron playback on John's machine unverified.
- **2026-12-15 (v0.201.0, anchor bundle — update/installer/host-sync truth; bundle #2 today EST)** - Core workflow closed: update-in-place no longer lies or crashes on bad inputs. `next_check_due` crashed on NaN/inf settings values (JSON allows both literals; int(inf) OverflowError) — non-finite now falls back to defaults. `check_for_update` treated a garbage/empty VERSION response (proxy HTML) as "latest" and reported up-to-date — now a named check error (`is_version_text`). `apply_update` silently downgraded to an older archive and reported the *installed* version as new when the archive VERSION was corrupt (local_version fallback) — archive VERSION read directly, unreadable/older archives refused before touching the payload, equal version is a labelled repair reinstall (research: GitHub docs — branch zipballs move between check and download, so apply must validate itself). Host sync: `filecmp` OSError on an unreadable host copy escaped `sync_host_extensions` (comparison ran outside the sync try blocks), breaking its never-raises promise — now reads as "differs" and lands as a named error row if the replace also fails. Installer: garbage latest no longer reads as "installer is current", corrupt payload VERSION no longer displays replacement characters, downloaded payload older than bundled is refused. Morning bundle's v0.196.0–v0.200.0 union push hung 65+ min at 0 CPU (live VERSION still 0.195.0); stopped it and shipped a v0.196.0–v0.201.0 union manifest instead — nothing lost. Checks: pytest 1479 passed (test_blender_addon.py excluded, bpy absent), app.py import OK; real update on John's machine still unverified. Next anchor: verify installer/updater + host-extension sync on a real update (v0.183.0 requirement), or Character Stage/Looks video previews.
- **2026-12-15 (v0.200.0, morning model-discovery bundle; bundle #1 today EST)** - Alpha focus: SAM 2.1 Hiera Large (`facebook/sam2.1-hiera-large`, Apache-2.0 checkpoints per official HF card + facebookresearch/sam2 licence section) added unwired - promptable streaming-memory video propagation is the temporally consistent alpha candidate with permissive terms (MatAnyone S-Lab NC, RVM GPL-3.0), but hard mask + prompt means wiring needs a prompt UI + trimap refinement + user-clip benchmark. ViTMatte Base (`hustvl/vitmatte-base-composition-1k`) added unwired: HF Apache-2.0 weights, but Composition-1k/Adobe DIM training-data terms are non-commercial, so licence string carries the caveat and commercial_use classifies non-commercial (test-pinned). MODNet (`Xenova/modnet` ONNX, official ZHKKKe code/models Apache-2.0) added unwired as lite portrait-only option. Excluded/recorded in MODELS.md: UniDepth V2 CC-BY-NC-4.0, Metric3D v2 (BSD code, no weights licence stated, commercial inquiries to authors - not listed), GeoWizard (no official licence-verified weights), Marigold Depth v1.1 (RAIL, no evidence over DA3/Lotus). GitHub raw VERSION was 0.195.0 at bundle start - push is a union manifest (v0.196.0-v0.200.0). Next wiring evidence: SAM 2 prompt+trimap alpha vs BiRefNet per-frame on a user clip (needs sam2 package + prompt UI).
- **2026-12-14 (v0.199.0, evening bundle — icon/animation/customization/host extensions; bundle #4 today EST)** - Desktop hero load failures named + not resurrected: a moved/deleted/undecodable hero hid silently, then the next applySettings (every save) re-showed the black box and cleared the note — now `heroFailedFor` keeps it hidden with a named fix in Customize until a load actually succeeds (retry on each apply, hidden-until-decode, freeze failure explained). CEP panel background: unsupported types named via `bgMediaKind` (was stuffed into `<img>`), load/decode failures named in a new bgNote (was silent hide). CEP stored customization sanitised on load (`sanitizeCustomize`: theme/density/accent-pair/animations/bg validated; unknown values blanked selects, string accent broke `--accent`). Pages apple-touch-icon: was SVG (iOS ignores it for home-screen icons — research: two 2026 favicon guides + Apple docs summary, cross-checked), now a real 180x180 opaque PNG generated from make_icons' small mark, embedded as data URI (binaries cannot ride the text push), pixels test-pinned. Research: MDN HTMLMediaElement error event + secondary source on img/media error semantics, cross-checked. node --check + pytest; Electron/AE host behaviour unverified on John's machine. Next anchor unchanged: verify installer/updater + host-extension sync on a real update (v0.183.0 requirement).
- **2026-12-14 (v0.198.0, afternoon slot — hero picker truth; bundle #3 today EST, small-fix mode since #2 shipped 16:32)** - Hero Browse… used the Generate filter: AVIF (hero-displayable, named in the hero note) was unpickable, avi/tif (hero-rejected) were offered. `pick-file` now takes a kind; hero filter == heroMediaKind set exactly (test-enforced), Generate/Stage filter unchanged. Research: Electron dialog docs (filter extensions are bare names, no dots/wildcards). node --check + pytest; Electron host behaviour unverified on John's machine. Next anchor unchanged: verify installer/updater + host-extension sync on a real update (v0.183.0 requirement).
- **2026-12-14 (v0.197.0, anchor bundle — AE preset/frame-range/stale-output + hero/motion truth; bundle #2 today EST)** - The v0.191.0 audited-but-deferred list, closed: CEP relight preset dropdown was decorative (render/preview always sent slider settings; thumbnail click claimed applied) — now Custom-by-default, preset drives preview (`preset:` payload) and render (`--preset` alone, never with `--settings` which overrides it in the CLI), any manual edit reverts to Custom, controls null reads engine `relight_settings.json`. Selected-clip ranges counted at comp fps — now source `FootageItem.frameRate` (research: Adobe AE scripting reference AVItem frameRate; expression reference inPoint/outPoint reversed-layer semantics, cross-checked), clamped to source duration, reversed layers named (CEP host + ScriptUI, node-executed range math in tests). ScriptUI relight/previews imported stale output on engine failure — freshness stamps on `relight_settings.json`/`preset_previews.json` like Generate's manifest stamp. Desktop: `/file` 404'd .bmp heroes (picker offers, renderer classifies image) — bmp/avif served + `Access-Control-Allow-Origin: null` so the file:// renderer canvas can freeze animated GIF/WebP/AVIF heroes to a still under reduced motion (research: CSS cannot pause animated images — MDN/web.dev pattern via two secondary sources, cross-checked); explicit Full motion (`body.motion-full`) now wins over the OS CSS media query; unsupported hero types named in Customize; CEP animated background hides under motion-off. JS/JSX node --check + python tests; AE/Electron host behaviour unverified on John's machine. Next anchor: verify installer/updater + host-extension sync on a real update (v0.183.0 requirement), or Character Stage/Looks video previews.

- **2026-12-14 (v0.196.0, morning model-discovery bundle; bundle #1 today EST)** - MapAnything Apache variant (`facebook/map-anything-apache`, metric depth+pose/intrinsics, Apache-2.0 official repo + HF card) and MoGe-3 ViT-G 1.25B (CC-BY-NC-SA weights) added unwired; upstream MapAnything default checkpoint is CC-BY-NC-4.0 and test-pinned out of the catalog. Licence classifier: Adobe Research License / research-purposes-only spellings now non-commercial (was unknown). Excluded/recorded in MODELS.md: RGB<->X (Adobe Research, noncommercial only - resolves the old "check license" row), Robust Video Matting (GPL-3.0 copyleft, human-only), RMBG-2.0/3.0 CC-BY-NC re-verified (third-party Apache claims wrong), ZipDepth MIT but GitHub-only weights and accuracy below DA-V2-Small (future lite speed option). Next wiring evidence: MapAnything vs DA3 metric depth on a user clip (needs mapanything package).

- **2026-12-13 (v0.191.0, evening bundle — icon/animation/customization/host extensions; bundle #5 in the Dec 13 UTC count, #4 EST)** - CEP manifest had no `<Icons>` (generic AE panel-tab icon): Normal/RollOver/DarkNormal/DarkRollOver declared, 23px + @2X generated by make_icons (research: Adobe CEP cookbook high-DPI icons + community 23px panel size, cross-checked), completeness-repaired, installer copies the generated target tree, host sync regenerates before copying. In-app update deleted all generated icons (text-only zipball + Electron relaunch bypassing launcher ensure_icons) — apply_update regenerates with backup-copy fallback. ICO frames decode-verified (payload corruption passed sizes-only check); PNG gel gradient mapped across the A like the SVG (was full-canvas, duller than brand mark); Pages site favicon added. ScriptUI Build Relight Comp operated on `activeItem` (not the comp just built — renamed/disabled/controls on the user's open comp); now uses the returned comp + openInViewer, EXR import joins layers/first (EXR-primary jobs failed "No pass files"). CEP light drag died after one move (refreshStage rebuilt handles, destroying pointer capture) — keepHandles during drag. Animations-off: CEP only stopped tab fade, desktop hover lifts jumped — all motion stops both. Audited-but-deferred: CEP preset never applied on render, selected-clip frame range comp-vs-source fps, ScriptUI stale-output success, hero BMP/AVI/TIFF format-list disagreement, animated-GIF hero under reduced motion, Full-motion vs CSS media query. JS/JSX node --check + python tests; AE/Electron host behaviour unverified on John's machine.

- **2026-12-13 (v0.190.0, afternoon bundle — small fix, anchor v0.189.0 shipped <1h earlier; bundle #4 today)** - Desktop start/picker/player truth: engine-start failure (broken venv/missing Python/crash pre-port) was an unhandled rejection opening no window; now `boot()` shows `dialog.showErrorBox` with the engine stderr tail + installer-repair fix (data preserved), spawn 'error' handled, 30s timeout kills the hung engine. Browse… filter hid m4v/avi/bmp/tif/tiff that preview/preflight accept — filter + unsupported-type message now match accepted types. Drag-the-light/keyboard dispatched only azimuth input, leaving the elevation readout stale — both dispatched. Seek slider `aria-valuetext` announces time+frame (was raw 0-1000) in clear/sequence/video paths. Installer status is a live region. Research 2026-12-13: Electron dialog docs (filters limit displayed/selectable types; `showErrorBox` modal error) + MDN slider role (`aria-valuetext` when the numeric value does not reflect the intended value; allowed on native range inputs) — cross-checked. JS node --check + source-pinned tests only; Electron host behaviour unverified on John's machine.

- **2026-12-13 (v0.189.0, anchor bundle — host sequence/animation truth; bundle #3 today)** - Blender slotted actions: `_action_fcurve_bags` reads channelbags (4.4+/5.x, `strip.channelbag(slot)` is a method) or legacy `action.fcurves` (<4.4), never both; dimmer fades + all path Animate buttons + in-Blender test script routed through it (research: Blender 4.4 slotted-actions upgrade doc + 5.0 removal, cross-checked). Sequence frame_offset = first-file-number-1 at plate/depth-layer/camera-bg/EXR-compositor sites (frame_0000 was one frame late, last frame missing); EXR compositor + loader on 5.x `compositing_node_group`, natural sort. Camera distance from angle_x+aspect (landscape plate was cropped to ~62% height). bl_info version synced (was 0.44.0) and test-pinned. Resolve: folder picker for Workspace > Scripts, manifest/export fps set on sequence/EXR clips (refusal named; SetClipProperty FPS writability unverified in real Resolve), re-run dedupe by File Path, empty non-first frames named. Core: Stage bright colour strict-> threshold (flat plates collapsed to mean), cast-shadow cos(el) projection + march scaling, relight huge-int/inf clamp instead of OverflowError. Model-discovery sweep for today was v0.188.0. GitHub raw VERSION still 0.182.0 at bundle start — push is a union manifest (v0.183.0-v0.189.0). Host behaviour (Blender 5.2.2/Resolve) still unverified on John's machine; stubbed-API tests only.

- **2026-12-13 (v0.188.0, morning model-discovery bundle)** - StableNormal v0.1 (`Stable-X/stable-normal-v0-1`, Apache-2.0 + SD2-base RAIL) added unwired; CHORD (Ubisoft research-only, gated, texture-only), Apple Depth Pro/2 (research-only weights) excluded, Lotus-2 not listed (no official licence-verified weights; FLUX [dev] base non-commercial) - all recorded in MODELS.md. Licence classifier hardened: silence/other = unknown (never commercial-safe), research-only/S-Lab/CC BY-NC spellings = non-commercial; discovery results now carry the commercial class and the desktop warns on both card types. Next wiring evidence: StableNormal vs Marigold normals on a user clip (needs pipeline package, trust_remote_code review).

- **2026-12-12 (v0.187.0, evening bundle — icon/animation/customization/extensions)** - Desktop hero video honours animations-off/reduced-motion/hidden/off-Home (was unconditional autoplay; CEP bg already paused), mkv/m4v hero loads as video not img, broken hero falls back to built-in art, stale hero loads dropped; unsaved Customize edits survive immediate theme/nav/density saves, nav/density active state marked, save failures surfaced; hero particles delta-time (120 Hz no longer 2x), accent-aware, pause+clear off-Home/reduced. CEP parity: Sunset/Forest themes added, OS prefers-reduced-motion honoured live, bg loop no longer rebuilt/restarted on unrelated customize saves, typed bg path preserved, broken bg hidden, swatches real buttons. Icons decode-verified at exact sizes + atomic writes (half-written PNG previously passed magic check). Research 2026-12-12: reduced-motion guidance (multiple sources agree) — autoplaying hero/bg video pauses under reduce and off-screen. JS node --check + node-executed helpers only; Electron/AE host behaviour unverified on John's machine. GitHub raw VERSION 0.182.0 at bundle start — push is a union manifest (v0.183.0-v0.187.0).

- **2026-12-12 (v0.186.0, afternoon bundle — small fix, anchor shipped <1h earlier) - Player end/fullscreen truth.** Video scrub-to-end / End key / step-past-end seeked to exactly `duration` (past the last frame), firing `ended` so Loop (default on) instantly restarted the clip under the user's drag; frame readout could show one past the end. Pure helpers `lastFrameTime`/`videoSeekTime`/`videoFrameAt` (node-tested incl. 23.976) land end seeks half a frame inside the last frame and clamp the readout. Fullscreen button/F now toggle (exit via `document.exitFullscreen`), denied requests surface in the section status with the maximise fallback, pressed state tracks `fullscreenchange` (Esc included); loop-restart `play()` rejection clears the playing state; seek/speed/mute/fullscreen controls labelled with pressed states. Research 2026-12-12: MDN `currentTime` (setting it seeks; `duration` is the timeline end) + MDN `requestFullscreen` (returns a promise that rejects on denial; `fullscreenElement` is the state source) — cross-checked against the HTML media spec text. JS verified by node --check + node-executed helper tests only; Electron/AE host behaviour still unverified on John's machine. GitHub raw VERSION still 0.182.0 at bundle start — v0.183.0–v0.185.0 unpublished, so this bundle's push is a union manifest.

- **2026-12-12 (v0.185.0, anchor bundle) - Export FPS truth.** Core workflow closed: Generate at a non-source Export FPS -> import into AE / relight / play. Pass movies encoded at the export rate but manifest `fps` recorded the source rate, and AE comp/conform, relight encode and the desktop player all time by the manifest (24 -> 12 export imported/relit at 24, half duration, relit drifting against pass movies). Manifest `fps` is now the effective playback rate (`source_fps` provenance, `exports.fps`/`export_fps` explicit); `pipeline.manifest_fps()` recovers the export rate for pre-fix jobs from the request fingerprint and is shared by relight + player; CEP host and ScriptUI panel mirror it (`amvfxManifestFps`) — the ScriptUI panel previously never read the manifest and built comps at AE's sequence-default rate with no conform. Desktop Generate persisted the dialled rate with `round()` (23.976 -> 24 next launch, masked in-session); now exact. Resume repairs a pre-fix manifest in place rather than regenerating. Research 2026-12-12: fractional rates 23.976/29.97/59.94 are distinct delivery rates (whole/1.001, NTSC legacy; two independent frame-rate references agree), and AE conform (`mainSource.conformFrameRate`, Adobe community/scripting docs) retimes footage duration — so rounding or source-rate timing is a real sync defect, not cosmetic. Model-discovery sweep for today was the morning bundle (v0.184.0). Still unverified on John's machine: AE/Blender/Resolve host behaviour, GPU generate, installer self-update (v0.183.0+ unpublished at bundle start; GitHub raw VERSION was 0.182.0).

- **2026-12-12 (v0.184.0, morning model-discovery bundle)** - MoGe-2 licence truth (weights CC-BY-NC-SA-4.0 non-commercial, not MIT; unwired stub; catalog repo aligned to backend ViT-L) + commercial-use class on every Models card, test-pinned so wired models are never non-commercial. Discovery verified 2026-12-12: DA3-BASE + DA3METRIC-LARGE (Apache-2.0), Marigold IID Lighting v1.1 (RAIL), BiRefNet HR-matting (MIT), MoGe-3 ViT-L (CC-BY-NC-SA, no macOS) added unwired; DSINE + DepthCrafter excluded non-commercial/research-only. Next wiring candidates by evidence: DA3Metric (needs focal input), BiRefNet HR-matting (VRAM check), IID Lighting shading pass.

- **2026-12-10 (v0.42.0, 5-min loop)** - mid keyframe for animated
  relight lights (start -> mid -> end; per-field timelines, easing per
  segment, shortest-arc azimuth per segment, mid-only holds, end-only
  fields animate the whole clip; desktop Animate UI + CLI
  `--mid-set`/`--mid-at` + settings/presets); imported-settings
  sanitisation (junk/non-finite numbers, bad colours, unknown
  style/kind fall back to defaults; canonical four lights always
  restored); clear pass-shape-mismatch errors; non-finite colours
  rejected.

- **2026-12-10 (v0.41.0, 5-min loop)** - Blender master-dimmer
  fade-in/hold/fade-out envelope as one operator (floor/peak,
  fade-in/hold/fade-out frames, zero-hold peak point; pure math
  `dimmer_envelope_keyframes`/`dimmer_envelope_at_frame` in
  `amvfx/master_dimmer.py`, parity-pinned); re-running fade/envelope
  replaces stale dimmer keyframes instead of stacking segments;
  geometry/keying hardening (non-finite pixels, mismatched shapes,
  out-of-range AO/despill parameters fail loudly; AO clamped).

- **2026-12-10 (v0.38.0, 5-min loop)** - drag-the-light handle on
  the relight preview (azimuth/elevation, keyboard accessible, drives
  the sliders); Electron 33 drag-drop fixed via webUtils.getPathForFile
  (File.path removed in Electron 32 — official Electron blog/breaking
  changes, checked 2026-12-10); job-start/duplicate-job, update-check,
  stale live-overlay, player load-race and discovery-error escaping
  fixes.

- **2026-12-10 (v0.37.0, 5-min loop)** - renderer HTML-escaping of
  untrusted text, player/picker/settings race fixes, Electron
  single-instance + macOS sidecar restart, API body/progress/HEAD
  guards, atomic relight preview.

- **2026-12-10 (v0.35.0, 5-min loop bundle 1)** - API robustness
  (GET JSON errors, body/Range guards, bounded job registry,
  pass-name traversal blocked), player keyboard shortcuts wired
  (Space/arrows/Home/End/M/L/F) + typed-path preview debounce +
  honest play state, Models library +5 licence-verified entries
  (DA3 Small/Mono Apache-2.0, Lotus depth/normal Apache-2.0,
  BEN2 MIT; CC-BY-NC DA3 Large/Giant + BEN3 excluded) + filter box.

- **2026-12-10 (v0.33.0, evening bundle)** - **Small-size icon,
  motion customization, Fusion/Nuke layouts**: icon sizes <=48px
  now use a simplified flat mark (`desktop/assets/icon-small.svg`,
  one bold A, no speedlines/moon/sparkle — research: detailed marks
  turn to mush at 16px) baked into the multi-size ICO/favicon by
  `make_icons.py`, full artwork above 48px. Customize gains Sunset
  Gel + Forest Stage themes, one-click accent preset swatches
  (theme buttons now also set their accent pair — inline accents
  used to override the theme), and a Motion setting
  (system/full/reduced): system honours the OS
  `prefers-reduced-motion` preference in CSS + JS, the hero
  particle loop pauses when the window is hidden, focus rings
  added. Extensions: `amvfx/host_layout.py` generates a Fusion
  `.setting` (Loader per pass) and a Nuke `.nk` (Read per pass)
  from a job folder — only passes on disk, space-safe quoted
  paths; registry entry updated. Tests in `tests/test_desktop.py`.
- **2026-12-10 (v0.26.0)** - **Blender add-on: rig master dimmer**
  (camera-rig track, twenty-third stone): one exposure slider in
  the Scene Planning box (0-2.0, default 1.0, live update) scaling
  all five Suns, both practical lamps' Point lights and the bulb
  glow by the same factor — ratios preserved (2:1 key:fill, even
  wash pair, noir 15:1), gels and positions untouched, panel
  strengths never rewritten so 1.0 restores the exact rig, 0 is a
  blackout, 2.0 is one stop up. The lighting-console grand master
  widened past 100%; a preset never touches it (a grand master is
  not stored in a cue), and a light/lamp added while dimmed takes
  the dimmer. Energies are always recomputed from panel strengths,
  never scaled from current energy, so riding the slider cannot
  compound. Pure math in `amvfx/master_dimmer.py` (scaled_rig /
  bulb_emission / exposure_stops, loud ValueErrors) + the add-on's
  standalone constants, parity-pinned in
  `tests/test_master_dimmer.py` (8 tests) + headless section in
  `tests/test_blender_addon.py` (0.5 halves all seven lights + glow,
  preset under dimmer, blackout, restore) — syntax-checked only,
  no Blender binary on the dev VM. **Bug-fix audit:** every
  `light_data.energy` assignment in the add-on (8 sites) now goes
  through `_scaled_energy` — no light can bypass the dimmer; the
  bulb glow previously stayed at full emission regardless, now
  scales with the dimmer so a blackout is actually dark. **UI:**
  dimmer slider under Apply Lighting Preset; app header names it.
  **Docs:** "Riding the whole rig" section in
  `docs/depth-3d-lighting-guide.md` + grand-master Sources bullet
  (Aputure Sidus Link Pro masters + MA Lighting grandMA3 Grand
  Master, checked 2026-12-10 — agree: one proportional intensity
  multiplier, programmed levels untouched) + README Scene Planning
  line + Blender Export README Verification line. Research
  2026-12-10: grand-master behaviour cross-checked across Aputure +
  MA Lighting (above); Blender manual Light Objects re-confirmed
  (Sun strength W/m2, Point power W radiant flux). Checks: 228
  tests passed (full suite excl. smoke + headless Blender test);
  smoke not run — VM memory nearly exhausted (267 MB available,
  smoke peaks ~3.3 GB); app.py import OK.
  **Push status (2026-12-10): the snapshot push did NOT land** —
  two attempts (the v0.18.0-v0.26.0 union, 25 paths, then the one
  allowed retry) were both killed by service restarts; live remote
  main is still VERSION 0.17.0 and the new module's raw URL 404s,
  so no partial push landed and no sync record was written. The
  union manifest is saved at
  `~/workspace/amvfx-union-push-manifest-v018-v026.bin` for the
  next run to retry; the local commit is complete and tested.
  (Tenth straight day the snapshot push has been killed by
  restarts.)

- **2026-12-09 (v0.25.0)** - **Blender add-on: the lighting presets
  set the lamp gels too** (camera-rig track, twenty-second stone):
  the preset table gains per-preset lamp settings — Interview keeps
  tungsten + tungsten at 2.0 W (the panel defaults, named), Music
  video takes the lamps warm + saturated at 2.0 W (the first lamp a
  warm gel, the second a magenta one, matching the back wash it
  motivates), Noir drops both lamps to a dim warm bulb at 0.5 W, a
  quarter of their interview strength (the single pool of light the
  noir guides name) — + `preset_lamp_settings` /
  `interview_lamps_are_the_panel_defaults` in
  `amvfx/lighting_presets.py` (the same ValueError contract as the
  lights: unknown preset, unknown lamp, a gel the panel cannot
  offer, or a strength outside the panel's 0.05–22.0 W range fails
  loudly) + the add-on's `AMVFX_OT_apply_preset` operator sets
  `lamp_gel` / `lamp2_gel` / `practical_strength` /
  `practical2_strength` from the preset and re-places any lamp
  already in the scene, so the bulb AND its Point light take the
  preset's gel and watts in place; a lamp not in the scene yet
  takes the preset when it is added; re-placing a lamp clears its
  arc animation like re-pressing Add (the preset sets a look, not a
  move); the lamps' positions are never touched. This revises the
  v0.21.0 rule — "the practical lamp is never touched" — which is
  now stale in the preset description, the guide's preset section
  and the guide's lamp-gel section, all corrected in this run. Pure
  math in `amvfx/lighting_presets.py` + the add-on's standalone
  copy, parity-pinned in `tests/test_lighting_presets.py` (lamp
  2-tuples parsed separately from the lights' 4-tuples) + headless
  test extended in `tests/test_blender_addon.py` (noir dims both
  lamps warm at 0.5 W with arcs cleared, music video warm +
  magenta at 2.0 W, a missing lamp takes the preset when re-added,
  Interview restores tungsten + tungsten and both lamps are
  re-animated) — not runnable on the dev VM, which has no Blender
  binary. **Bug fix: the gel section's stale Point-light
  references** — `plight` / `plight2` were fetched once and then
  asserted on after `add_practical_lamp()` / `add_practical2_lamp()`
  re-runs, but a re-place removes the old light object and builds
  a new one, so in real Blender any attribute access on the held
  reference raises ReferenceError ("StructRNA of type Object has
  been removed"); the section now re-fetches both Point lights
  after every re-add (the glow materials are safe to hold — they
  are get-or-create, never removed), and the new preset-lamp
  section is written the same way from the start. **Bug-fix audit:
  no other new bug** — the sweep-sign formulas were re-checked in
  code across all nine animated moves (key/rim/second-wash/
  second-lamp `+arc/2` start = right-to-left, fill/background/
  practical `-arc/2` start = left-to-right, each matching its
  documented direction), and the orphaned-arc case (a lamp removed
  by hand while animated leaves its arc curve behind; the preset
  skips a missing lamp) is pre-existing, harmless, and cleaned on
  the next lamp add — the same as the lights. **UI: app header
  names the preset lamp gels** alongside the other scene-planning
  tools. **Docs: preset section + lamp-gel section** in
  `docs/depth-3d-lighting-guide.md` (twenty-four values, not
  twenty; the lamps' positions never touched; the noir dim-warm
  exception; the music-video warm + magenta lamps) + three new
  Sources bullets (Refrain Log + Site Noir for the dim warm
  practical, Luminxel for saturated music-video colour) + Versions
  bullet re-checked 2026-12-09 + README Scene Planning line +
  Blender Export README Verification line. Research 2026-12-09:
  Blender 5.3.1 is the current release (VersionCat + patchletter
  agree: released 7 Dec 2026, corrective, 67 bug fixes, no new
  features); Gradio 6.33.0 (1 Dec 2026) still the latest stable
  (7.0.0.dev0 is a pre-release), so the `gradio>=6.33.0` pin stands;
  the lamp values cross-checked across four guides (luminxel +
  filtergrade for saturated music-video colour; refrainlog +
  sitenoir for the dim warm noir practical — agree).
  **Push status (2026-12-09): the snapshot push did NOT land** — two
  attempts (the v0.18.0–v0.25.0 union, then the one allowed retry)
  were both killed by service restarts with no output; live remote
  main is still 9cd2f7bb / VERSION 0.17.0 — the new modules' raw
  URLs 404, so no partial push landed, and no sync record was
  written. The union manifest (23 paths) is saved at
  `~/workspace/amvfx-union-push-manifest-v018-v025.bin` for the next
  run to retry; the local commit is complete and tested. (This is the
  ninth straight day the snapshot push has been killed by restarts
  — v0.18.0's two attempts on 2026-12-02, the v0.18.0+v0.19.0 union's
  two attempts on 2026-12-03, the v0.18.0–v0.20.0 union's two
  attempts on 2026-12-04, the v0.18.0–v0.21.0 union's two attempts
  on 2026-12-05, the v0.18.0–v0.22.0 union's two attempts on
  2026-12-06, the v0.18.0–v0.23.0 union's two attempts on
  2026-12-07, and the v0.18.0–v0.24.0 union's two attempts on
  2026-12-08 failed the same way.)
- **2026-12-08 (v0.24.0)** - **Blender add-on: gel colours for the
  two practical lamps** (camera-rig track, twenty-first stone): a new
  "tungsten" gel in `amvfx/wash_gel.py` — (1.00, 0.65, 0.35), the warm
  bulb colour the lamps already had, about 2700 K — + `DEFAULT_LAMP_GEL`
  / `DEFAULT_LAMP2_GEL` ("tungsten") and `recommended_lamp_pair`
  (tungsten + cool, the opposite-temperature pair) + panel props
  `lamp_gel` / `lamp2_gel` (EnumProperty, default "tungsten") in the
  "Practical Lamp" / "Second Practical Lamp" boxes: each lamp's bulb
  AND its Point light take the same panel gel, so the glow and the
  light never disagree; re-running the Add button with a different gel
  re-colours the same bulb and the same Point light (no duplicates),
  and "None (white)" gives a plain white bulb and a plain white
  light; the animated arcs do not touch the colour, so a gelled lamp
  keeps its gel while it sweeps; the presets never touch the lamp
  gels. The second lamp gets its OWN glow material
  (`AMVFX_Practical2Glow`) — the two lamps used to share
  `AMVFX_PracticalGlow`, which would have meant gelling one lamp
  re-colours the other's bulb too; the shade and metal materials
  stay shared (the same kind of fixture), only the glow splits.
  Pure math in `amvfx/practical_lamp.py` (`bulb_color_for_gel`, the
  same ValueError contract as the other gels) + delegation in
  `amvfx/second_practical_lamp.py`. Tests: `tests/test_wash_gel.py`
  extended (tungsten gel, lamp defaults, recommended pair — which
  the lamps do NOT ship on, a mixed-temperature room is a look an
  editor chooses — add-on parity incl. the new gel, add-on wiring
  for both lamp props) + `tests/test_practical_lamp.py` +
  `tests/test_second_practical_lamp.py` (`bulb_color_for_gel`) +
  headless test extended in `tests/test_blender_addon.py` (defaults
  tungsten on both lamps, cool re-colours the first lamp's bulb +
  Point light while the second stays tungsten, red re-colours the
  second while the first stays cool, none is white on both, each
  bulb carries its own lamp's glow material, both lamps re-animated
  so the saved file keeps both moves) — not runnable on the dev VM,
  which has no Blender binary. **Bug-fix audit: the shared glow
  material is the one real bug found** — fixed by the split above;
  otherwise no new bug: the sweep-sign formulas were re-checked in
  code across all nine animated moves (key/rim/second-wash/
  second-lamp `+arc/2` start = right-to-left, fill/background/
  practical `-arc/2` start = left-to-right, each matching its
  documented direction), every static re-place calls its own
  `_clear_*_path`, and the local `warm` variable in both lamp builds
  is renamed `gel` now that it holds any gel colour, not just warm.
  **UI: app header names the lamp gels** alongside the other
  scene-planning tools. **Docs: "Gelling the practical lamps"
  section** in `docs/depth-3d-lighting-guide.md` (a gel on a lamp is
  a different bulb, not a sheet; the tungsten + cool recommended
  pair; the honest limit that no single white balance neutralises
  both lamps at once, so mixing is the deliberate choice — plus the
  own-glow-material split and the planning-colours limit) + the
  "eight gels" / "ten gels" counts corrected to eleven + four new
  Sources bullets (HSM tungsten lesson, dfirentals colour
  temperature, KEV chart, Infinite Creation mixed lighting) +
  Versions bullet re-checked 2026-12-08 + README Scene Planning
  line + Blender Export README Verification line (incl. correcting
  "sharing the first lamp's materials" to shade + metal only).
  Research 2026-12-08: lamp colour temperatures cross-checked
  across four guides (HSM, dfirentals, kevwb, infinitecreation —
  agree: household 2700–2900 K, studio tungsten 3200 K, daylight
  5600 K; mixed light cannot be white-balanced as one, fix it on
  set; buy every practical in a room at the same Kelvin unless the
  mix is deliberate); Blender 5.3.1 released (Blender's own
  announcement + games64bit + VersionCat agree: corrective, 67 bug
  fixes, no new features — the roadmap's "no point release yet" is
  now stale); Gradio 6.33.0 (1 Dec 2026) still the latest stable
  (7.0.0.dev0 is a pre-release), and 6.33.0 is above the
  CVE-2026-134825 fix in 6.32.0, so the `gradio>=6.33.0` pin stands.
  **Push status (2026-12-08): the snapshot push did NOT land** — two
  attempts (the v0.18.0–v0.24.0 union, then the one allowed retry)
  were both killed by service restarts with no output; live remote
  main is still 9cd2f7bb / VERSION 0.17.0 — the new wash_gel.py raw
  URL 404s, so no partial push landed, and no sync record was
  written. The union manifest (23 paths) is saved at
  `~/workspace/amvfx-union-push-manifest-v018-v024.bin` for the next
  run to retry; the local commit is complete and tested. (This is the
  eighth straight day the snapshot push has been killed by restarts
  — v0.18.0's two attempts on 2026-12-02, the v0.18.0+v0.19.0 union's
  two attempts on 2026-12-03, the v0.18.0–v0.20.0 union's two
  attempts on 2026-12-04, the v0.18.0–v0.21.0 union's two attempts
  on 2026-12-05, the v0.18.0–v0.22.0 union's two attempts on
  2026-12-06, and the v0.18.0–v0.23.0 union's two attempts on
  2026-12-07 failed the same way.)
- **2026-12-07 (v0.23.0)** - **Blender add-on: animate the second
  practical lamp along a floor arc with the back wash**
  (camera-rig track, twentieth stone): new
  `amvfx/second_practical_animation.py` (the second lamp's floor
  arc — azimuth 180, distance 2.5, 60° sweep, right-to-left from
  210° to 150° behind the plate, the SAME direction as the second
  background wash, WITH the key and against the first wash and
  the first lamp — + `lamp2_travels_with_wash2` pinning the
  lamp/wash azimuth match step for step and `lamps_cross`
  pinning the pairing — the second lamp is the first lamp shifted
  half a turn and run backwards) +
  `tests/test_second_practical_animation.py` (16 tests: endpoints
  210→150 on the floor behind the plate, the odd-steps midpoint,
  travels with wash2 incl. seam-crossing centres, sweeps with the
  key, against the first lamp, the lamps-cross pin, the azimuth
  match, custom distance/arc, defaults, keyframes, the shared
  ramp, linear eval time, clamping, int frames, validation) + the
  add-on's `AMVFX_OT_animate_practical2_lamp` operator
  (`amvfx.animate_practical2_lamp_on_arc`, "Animate Second
  Practical Lamp on Arc") with `practical2_arc`/`practical2_frames`/
  `practical2_start_frame` panel props (defaults 60 / 48 / 1) in a
  "Second Practical Lamp" box: an `AMVFX_Practical2Path` curve
  through the sampled arc plus one `AMVFX_Practical2Arc_NN`
  empty per step, each unrotated (floor markers, no direction),
  the `AMVFX_Practical2` parent empty driven along it with a
  Follow Path constraint (curve-follow off — a lamp stays upright)
  and NO aim constraint — the Point light is omnidirectional —
  Evaluation Time keyframed 0 -> frames LINEAR, the parent's
  location zeroed first (Follow Path offset rule); missing lamp
  refused in plain language, re-running rebuilds the arc and
  replaces the constraint and keys (no duplicates); add-on version
  (0, 23, 0). **Bug-fix audit: no new bug found** — the sweep-sign
  formulas were re-checked in code across all seven animated
  light/lamp moves (key/rim/second-wash/second-lamp `+arc/2` start
  = right-to-left, fill/background/practical `-arc/2` start =
  left-to-right, each matching its documented direction), every
  animate function calls its own `_clear_*_path` and every static
  re-place calls its clear, and the v0.22.0 `_clear_practical2_path`
  wiring (called from both the re-place and the new animate path)
  is confirmed in code. Headless test extended in
  `tests/test_blender_addon.py` (Follow Path + no aim, zeroed
  location, children ride the parent, 6 floor points behind the
  plate 210→150, azimuths matching the second wash step for step
  and the two lamps crossing, unrotated step empties, eval_time
  0→48 LINEAR, re-run replaces, re-adding the lamp removes the
  stale arc curve + datablock + step empties — the v0.22.0 clear
  now exercised — the first lamp's move undisturbed throughout,
  missing lamp refused, both lamps re-animated at the end so the
  saved file keeps both moves) — not runnable on the dev VM, which
  has no Blender binary. **UI: app header names the second lamp
  animation** alongside the other scene-planning tools. **Docs:
  "Animating the second practical lamp with the back wash" section**
  in `docs/depth-3d-lighting-guide.md` (what it builds, the sweep
  direction and why, the two lamps crossing as a matched set, the
  guide agreement — screenweaver moving-source sketching,
  flashboards practical anchoring, dfirentals "Movement in the
  light makes it believable", nofilmschool continuity — plus the
  warm-bulb honest limit) + NoFilmSchool Sources bullet + Versions
  bullet re-checked 2026-12-07 + README Scene Planning line +
  Blender Export README Verification line. Research 2026-12-07:
  the move cross-checked across three guides (screenweaver,
  flashboards, nofilmschool — agree: a visible source must stay
  with the light it motivates, a changing light earns special
  attention to motivation, and unexplained lighting shifts break
  continuity); Blender 5.3.0 (10 Nov 2026) still the current
  release, no point release yet, and Gradio 6.33.0 (1 Dec 2026)
  still the latest stable (7.0.0.dev0 is a pre-release), so the
  `gradio>=6.33.0` pin stands. **Push status (2026-12-07): the snapshot
  push did NOT land** — two attempts (the v0.18.0–v0.23.0 union, then
  the one allowed retry) were both killed by service restarts with no
  output; live remote main is still 9cd2f7bb / VERSION 0.17.0 — the
  new module's raw URL 404s, so no partial push landed, and no sync
  record was written. The union manifest (21 paths) is saved at
  `~/workspace/amvfx-union-push-manifest-v018-v023.bin` for the next
  run to retry; the local commit is complete and tested. (This is the
  seventh straight day the snapshot push has been killed by restarts
  — v0.18.0's two attempts on 2026-12-02, the v0.18.0+v0.19.0 union's
  two attempts on 2026-12-03, the v0.18.0–v0.20.0 union's two
  attempts on 2026-12-04, the v0.18.0–v0.21.0 union's two attempts
  on 2026-12-05, and the v0.18.0–v0.22.0 union's two attempts on
  2026-12-06 failed the same way.)
- **2026-12-06 (v0.22.0)** - **Blender add-on: second practical lamp
  behind the plate** (camera-rig track, nineteenth stone): new
  `amvfx/second_practical_lamp.py` (the second lamp's floor position
  — azimuth 180, directly behind the plate, the second wash's side —
  distance 2.5, height 0.9, strength 2.0 W, warm tungsten ~2700 K,
  delegating placement/parts/bulb to `amvfx/practical_lamp.py` because
  the two lamps are the same lamp built twice, + `lamp2_motivates_wash2`
  pinning the pairing — the second lamp at the second wash's centre
  azimuth behind the plate while the first lamp stands at the first
  wash's centre azimuth in front of it, the pair straddling the plate
  the way the two washes straddle the backdrop) +
  `tests/test_second_practical_lamp.py` (9 tests: default position on
  the floor behind the plate, the azimuth compass, distance/floor,
  parts identical to the first lamp's, the same warm bulb, the
  motivates-wash pairing incl. the front/azimuth rejections, the two
  lamps straddling the plate symmetrically, validation) + the add-on's
  `AMVFX_OT_practical2_lamp` operator (`amvfx.add_practical2_lamp`,
  "Add Second Practical Lamp (Back Wash Source)") with
  `practical2_azimuth`/`practical2_distance`/`practical2_height`/
  `practical2_strength` panel props (defaults 180 / 2.5 / 0.9 / 2.0)
  in a "Second Practical Lamp" box: an `AMVFX_Practical2` parent
  empty on the floor at the panel azimuth and distance with the same
  four child meshes (base, stand, shade cone wider at the bottom,
  bulb mid-shade) sharing the first lamp's glow/shade/metal materials
  (`AMVFX_PracticalGlow` etc., get-or-create, so the two lamps are
  the same kind of fixture in the same room) and an
  `AMVFX_Practical2Light` Point light inside the shade at the panel
  watts; re-running replaces the whole lamp (no duplicates) and never
  touches the first lamp; add-on version (0, 22, 0). **Bug fix:
  re-placing the first lamp used to delete the second lamp** —
  `_clear_practical` matched the bare `"AMVFX_Practical"` prefix,
  which `"AMVFX_Practical2..."` starts with; it now matches exact
  part names or the `"AMVFX_Practical_"` prefix (the lamp arc's step
  empties still belong to `_clear_practical_path`, called right
  after), and `_clear_practical2` mirrors it for the second lamp,
  with a `_clear_practical2_path` helper wired in ahead of the
  animation stone (a no-op today — nothing builds a second-lamp arc
  yet — so the v0.17.0 orphaned-datablock class of bug is caught
  before it can happen here). Headless test extended in
  `tests/test_blender_addon.py` (defaults, parts stacked from the
  floor, shared glow material, Point light 2.0 W warm, re-run
  replaces, azimuth follows the panel, the two lamps straddle the
  plate, the both-ways clear regression, first lamp re-animated at
  the end so the saved file keeps its move) — not runnable on the
  dev VM, which has no Blender binary. **UI: app header names the
  second practical lamp** alongside the other scene-planning tools.
  **Docs: "A second practical lamp, behind the plate" section** in
  `docs/depth-3d-lighting-guide.md` (what it builds, why two lamps,
  the two honest limits — warm bulb while the wash is magenta, and
  the lamp does not travel yet — plus the clear-prefix bug fix) +
  two-practical-lamps Sources bullet + Versions bullet re-checked
  2026-12-06 + README Scene Planning line + Blender Export README
  Verification line. Research 2026-12-06: two practicals
  cross-checked across five guides (cined/Tal Lazar, studiobinder
  Get Out, melies, boldcine, elabsai — agree: two visible sources
  sell a room better than one, a dark lamp in frame with a face lit
  from camera is a lie, two practicals at opposite temperatures give
  colour contrast inside the frame, practical and cinema fixture
  must agree on colour temperature and direction); two-head backdrop
  re-confirmed (manco.it, layersmagazine — two identically powered
  heads, one per side, aimed across the surface); Blender 5.3.0
  (10 Nov 2026) still the current release, no point release yet, and
  Gradio 6.33.0 (1 Dec 2026) still the latest stable (7.0.0.dev0 is a
  pre-release), so the `gradio>=6.33.0` pin stands. **Push status
  (2026-12-06): the snapshot push did NOT land** — two attempts (the
  v0.18.0–v0.22.0 union, then the one allowed retry) were both killed
  by service restarts with no output; live remote main is still
  9cd2f7bb / VERSION 0.17.0 — the new module's raw URL 404s, so no
  partial push landed, and no sync record was written. The union
  manifest (19 paths) is saved at
  `~/workspace/amvfx-union-push-manifest-v018-v022.bin` for the next
  run to retry; the local commit is complete and tested. (This is the
  sixth straight day the snapshot push has been killed by restarts —
  v0.18.0's two attempts on 2026-12-02, the v0.18.0+v0.19.0 union's
  two attempts on 2026-12-03, the v0.18.0–v0.20.0 union's two
  attempts on 2026-12-04, and the v0.18.0–v0.21.0 union's two
  attempts on 2026-12-05 failed the same way.)
- **2026-12-05 (v0.21.0)** - **Blender add-on: named lighting presets
  for the rig** (camera-rig track, eighteenth stone): new
  `amvfx/lighting_presets.py` (the preset table — Interview, Music
  video, Noir — each setting all five lights' azimuth, elevation,
  strength and gel, with the panel's own ranges enforced and a
  ValueError on an unknown preset or gel) + `tests/test_lighting_presets.py`
  (11 tests: the three looks, Interview is the panel defaults, the
  key:fill ratios the guides quote — 2:1 interview, 3:1 music video,
  15:1 noir — the music-video complementary gels and strong magenta
  rim, the noir white hard light with almost no fill and a dark
  backdrop, every value inside the panel's ranges, settings are a
  copy, unknown presets fail loudly, add-on parity incl. the enum
  items, add-on wiring) + the add-on's standalone copy of the table
  (`PRESETS` / `PRESET_ITEMS`, parity-pinned) + a `preset`
  EnumProperty (default Interview) and an `AMVFX_OT_apply_preset`
  operator in the "Scene Planning" box: picking a preset and
  pressing Apply sets all twenty panel values and re-places any of
  the five lights already in the scene, so the rig updates in place
  (Sun energy + colour and the arrow's gel change with it); a light
  not in the scene yet takes the preset when it is added; a missing
  light is no failure. Re-placing a light is the same as pressing
  its Add button again, so it also clears that light's arc
  animation — the preset sets a look, not a move — and the operator
  says so in its description; arcs, frame counts and the practical
  lamp are never touched. Headless test extended in
  `tests/test_blender_addon.py` (noir sets the 15:1 look with white
  Suns and the arcs cleared, music video sets orange key / blue
  fill / magenta rim, a missing rim takes the preset when re-added,
  Interview restores the defaults and the five arcs are re-animated
  so the saved file keeps the moves) — not runnable on the dev VM,
  which has no Blender binary. **Bug-fix audit: no new bug found**
  — the sweep-sign formulas were re-checked in code across all
  seven animated moves (key/rim/second-wash `+arc/2` start =
  right-to-left, fill/background/practical `-arc/2` start =
  left-to-right, each matching its documented direction), all five
  lights clear their stale arc curve + step empties + datablock on
  static re-place, and no hard-coded arrow colour survives anywhere
  outside the gel table. **UI: app header names the presets**
  alongside the other scene-planning tools. **Docs: "Lighting
  presets in one click" section** in
  `docs/depth-3d-lighting-guide.md` (what each preset sets, why,
  the arc-clearing behaviour, the honest limit that a preset is a
  starting point, not a grade) + README Scene Planning line +
  Blender Export README Verification line. Research 2026-12-05:
  the three looks cross-checked across twelve guides (interview:
  aurafocusstudio, jmltechstudios, hsmuniversity,
  filmmakingcentral — agree: key 30–45 deg off axis and 30–45 deg
  up, fill opposite at camera height at half the key, rim behind at
  half the key; music video: filtergrade, nofilmschool,
  frameandfocal, digitalcamerawarehouse — agree: complementary
  gels, strong coloured rim, saturated washes; noir: filmlocal,
  filmdaft, tothecut, dfirentals — agree: 8:1–16:1+ ratios, minimal
  or no fill, hard steep key 45–60 deg up, strong backlight,
  dark background); Blender 5.3.0 (10 Nov 2026) still the current
  release, with 5.2.5 LTS + 4.5.17 LTS maintenance releases (23–24
  Nov 2026, bug fixes only) and no API change affecting the
  add-on; Gradio 6.33.0 (1 Dec 2026) still the latest stable
  (7.0.0.dev0 is a pre-release), so the `gradio>=6.33.0` pin
  stands. **Push status (2026-12-05): the snapshot push did NOT land**
  — two attempts (the v0.18.0–v0.21.0 union, then the one allowed
  retry) were both killed by service restarts with no output; live
  remote main is still 9cd2f7bb / VERSION 0.17.0 — the new module's
  raw URL 404s, so no partial push landed, and no sync record was
  written. The union manifest (17 paths) is saved at
  `~/workspace/amvfx-union-push-manifest-v018-v021.bin` for the
  next run to retry; the local commit is complete and tested. (This
  is the fifth straight day the snapshot push has been killed by
  restarts — v0.18.0's two attempts on 2026-12-02, the
  v0.18.0+v0.19.0 union's two attempts on 2026-12-03 and the
  v0.18.0–v0.20.0 union's two attempts on 2026-12-04 failed the
  same way.)
- **2026-12-04 (v0.20.0)** - **Blender add-on: gel colours for
  the key/fill/rim lights** (camera-rig track, seventeenth stone):
  two new gels in `amvfx/wash_gel.py` — **Warm** (pale CTO,
  (1.00, 0.80, 0.55)) and **Cool** (pale CTB, (0.65, 0.82, 1.00)) —
  + `DEFAULT_KEY_GEL` / `DEFAULT_FILL_GEL` / `DEFAULT_RIM_GEL` and
  the recommended warm-key/cool-fill/warm-rim split, + panel props
  `light_gel` (default Warm), `fill_gel` (default Cool) and
  `rim_gel` (default Orange) in the "Scene Planning" box: each of
  the three lights' Sun AND its direction arrow take the same panel
  gel, so the arrow never lies about the colour the light throws at
  the subject; re-running the Add button with a different gel
  re-colours the same Sun and the same arrow (no duplicates), and
  "None (white)" on all three gels gives back the plain white rig;
  the animated arcs do not touch the colour, so a gelled light
  keeps its gel while it sweeps; add-on version (0, 20, 0). The
  defaults are the warm-key/cool-fill split the gel guides describe
  — a pale warm key flatters skin, a pale cool fill makes the warm
  key read warm by contrast, a warm rim restores warmth at the
  edges — with the key's gel kept light (~1/4 CTO) so skin tones
  stay believable; the rim can carry a fuller warm orange because it
  lights hair and shoulders, not the face. The default look changes
  on purpose for the three Suns (white → warm/cool/orange) and
  lightens the key arrow (yellow → pale warm) and the fill arrow
  (deep blue → pale cool); the rim arrow is the orange it already
  was. Tests: `tests/test_wash_gel.py` extended (new gels, the
  three defaults, the recommended split with its light-key-gel
  pin, add-on parity incl. the new gels, add-on wiring for all
  three props + Sun/arrow colour lines) + headless test extended
  in `tests/test_blender_addon.py` (defaults, Sun + arrow colour
  per light, orange + blue + red re-colours in place, none is
  white, defaults restored) — not runnable on the dev VM, which has
  no Blender binary; the earlier fill/rim arrow-colour asserts
  updated to the new defaults. **Bug-fix audit: no new bug found**
  — the sweep-sign formulas were re-checked in code across all
  seven animated moves (key/rim/second-wash `+arc/2` start =
  right-to-left, fill/background/practical `-arc/2` start =
  left-to-right, each matching its documented direction), all five
  lights clear their stale arc curve + step empties + datablock on
  static re-place, and no hard-coded arrow colour survives anywhere
  outside the gel table. **UI: app header names the key/fill/rim
  gels** alongside the wash gels; the panel groups each gel prop
  under its light label. **Docs: "Gelling the key, fill and rim"
  section** in `docs/depth-3d-lighting-guide.md` (the warm-key/cool-fill
  split, why the key's gel stays light, the cool-fill + warm-rim
  kicker rule, how the earlier "don't gel the key" advice reconciles
  with a pale correction gel, the honest limits) + the five
  arrow-colour references elsewhere in the guide corrected to the
  new defaults + README Scene Planning line + Blender Export README
  Verification line. Research 2026-12-04: gel colours for the
  three-point rig cross-checked across four guides (photosolutions,
  photographyicon, datafield, utilvexa — agree: CTO warms and CTB
  cools, fractions control the strength, warm key + cool fill is the
  classic split, keep the key's gel light for skin, a cool gelled
  light wants a warm kicker at the back at about half the key's
  power, a saturated gel eats output with blue costing the most);
  Blender 5.3.0 (10 Nov 2026) still the current release, with
  5.2.5 LTS + 4.5.17 LTS maintenance releases (24 Nov 2026, bug
  fixes only) and no API change affecting the add-on; Gradio
  6.33.0 (1 Dec 2026) still the latest stable (7.0.0.dev0 is a
  pre-release), so the `gradio>=6.33.0` pin stands. **Push status
  (2026-12-04): the snapshot push did NOT land** — two attempts
  (the v0.18.0–v0.20.0 union, then the one allowed retry) were both
  killed by service restarts with no output; live remote main is
  still 9cd2f7bb / VERSION 0.17.0 — the new wash_gel.py raw URL
  404s, so no partial push landed, and no sync record was written.
  The union manifest (15 paths) is saved at
  `~/workspace/amvfx-union-push-manifest-v018-v020.bin` for the
  next run to retry; the local commit is complete and tested. (This
  is the fourth straight day the snapshot push has been killed by
  restarts — v0.18.0's two attempts on 2026-12-02 and the
  v0.18.0+v0.19.0 union's two attempts on 2026-12-03 failed the
  same way.)
- **2026-12-03 (v0.19.0)** - **Blender add-on: a gel colour for
  the two washes** (camera-rig track, sixteenth stone): new
  `amvfx/wash_gel.py` (the gel table — eight gels as linear RGB
  planning colours, lookup with a loud ValueError on an unknown
  id, the recommended complementary pairs) + `tests/test_wash_gel.py`
  (8 tests, including the parity check that the add-on's standalone
  copy of the table matches the pure module exactly) + panel props
  `bg_gel` (default Green) and `bg2_gel` (default Magenta) in the
  "Scene Planning" box: each wash's Sun light AND its direction
  arrow take the same panel gel, so the arrow never lies about the
  colour the wash throws at the backdrop and the colour-split
  background is planned, not fixed magenta/green — re-running the
  Add button with a different gel re-colours the same Sun and the
  same arrow (no duplicates), and "None (white)" on both gels gives
  back the plain even white backdrop; the defaults reproduce the
  washes exactly as they already looked (green (0.30, 0.85, 0.40)
  and magenta (0.95, 0.35, 0.75) are the arrow colours the build
  functions used to hard-code), so the default look of the stage is
  unchanged except the Suns now carry the colour their arrows
  already showed; add-on version (0, 19, 0). **Bug-fix audit: no
  new bug found** — the sweep-sign formulas were re-checked across
  all seven animated moves (key/rim/second-wash `+arc/2` start =
  right-to-left, fill/background/practical `-arc/2` start =
  left-to-right, each matching its documented direction), all five
  lights clear their stale arc curve + step empties + datablock on
  static re-place, and no hard-coded arrow colour survives anywhere
  outside the gel table. **UI: app header names the gel choice**
  alongside the other scene-planning tools; the panel groups each
  gel prop under its wash label. **Docs: "Gelling the two washes"
  section** in `docs/depth-3d-lighting-guide.md` (the four
  recommended pairs, why the key stays ungelled, the two honest
  limits — planning colours, not measured spectra, and saturated
  gels eat output) + README Scene Planning line + Blender Export
  README Verification line. Research 2026-12-03: gel colours /
  colour-split backdrops cross-checked across four guides
  (diyphotography, photosolutions, Rice libguide, tovstudiophoto
  — agree: two background lights at ~45° off the backdrop middle,
  one gel each; complementary pairs — blue + orange the most
  popular, magenta + green high-energy modern, red + teal cinema;
  gel the background/secondary lights, not the key, to keep skin
  tones neutral; a grey backdrop reads a gel's colour best;
  saturation is controlled by power as much as by the gel);
  Blender 5.3.0 (10 Nov 2026) still the current release, with
  5.2.5 LTS + 4.5.17 LTS maintenance releases (24 Nov 2026, bug
  fixes only) and no API change affecting the add-on; Gradio
  6.33.0 (1 Dec 2026) still the latest stable (7.0.0.dev0 is a
  pre-release), so the `gradio>=6.33.0` pin stands. **Push status
  (2026-12-03): the snapshot push did NOT land** — two attempts (the
  v0.18.0 + v0.19.0 union, then the one allowed retry) were both
  killed by service restarts with no output; live remote main is
  still 9cd2f7bb / VERSION 0.17.0 — the new module's raw URL 404s,
  so no partial push landed, and no sync record was written. The
  union manifest (15 paths) is saved at
  `~/workspace/amvfx-union-push-manifest-v018-v019.bin` for the next
  run to retry; the local commit is complete and tested. (This is
  the third straight day the snapshot push has been killed by
  restarts — v0.18.0's two attempts on 2026-12-02 failed the same
  way.)
- **2026-12-02 (v0.18.0)** - **Blender add-on: second background
  wash from the other side** (camera-rig track, fifteenth stone):
  new `amvfx.add_second_background_light` operator (an
  `AMVFX_BgLight2` Sun + a magenta `AMVFX_Bg2Arrow` cone, magenta
  against the first wash arrow's green, the key arrow's yellow, the
  fill arrow's cool blue and the rim arrow's warm orange so the five
  lights read apart in the viewport) + `amvfx.animate_second_background_light_on_arc`
  operator + "Scene Planning" panel props (`bg2_azimuth` 180
  default, `bg2_elevation` 20 default, `bg2_strength` 1.0 default,
  `bg2_arc` 60 default, `bg2_frames` 48 default,
  `bg2_start_frame` 1 default): the second wash is the second head
  of the background pair — azimuth 180 (directly behind the plate,
  the other side of the stage from the first wash), elevation 20
  (low, near floor level, like the first wash), strength 1.0 (the
  SAME as the first wash — an evenly lit backdrop needs two heads
  delivering the same amount of light, the studio rule the guides
  agree on); an `AMVFX_Bg2Path` curve through the sampled arc
  (centred on the panel second-wash azimuth at the panel elevation,
  radius 5.0 — where the static second wash sits) plus one
  `AMVFX_Bg2Arc_NN` empty per step, each aimed at the plate centre,
  so the sweep reads in the viewport before anything plays; the
  second wash sweeps RIGHT-to-LEFT, WITH the key, against the first
  wash — so the two washes cross each other while the key and the
  back wash move the same way — and the default centre azimuth 180
  with a 60° arc starts at 210° and ends at 150°, behind the plate;
  the `AMVFX_BgLight2` Sun is driven along it with a Follow Path
  constraint (curve-follow off) and a Damped Track constraint
  (track -Z) aimed at the shared `AMVFX_PlateTarget` — Damped
  Track, not Locked Track, for the same reason as the first wash
  (the arc leaves the y=0 plane; at elevation 20 the light sits
  ~1.7 units above it); the curve's Evaluation Time is keyframed 0
  at the start frame and `frames` at the end frame, both LINEAR
  for constant speed — the same ramp as the first wash, the key,
  the fill, the rim, the camera and the subject moves, so the seven
  stay in step at equal frame counts; the light's location is zeroed
  first (Follow Path offset rule); the direction arrow stays where
  Add Second Background Wash put it — it marks the sweep centre,
  not the light's current position; missing second wash is refused
  in plain language, re-running rebuilds the arc and replaces the
  constraints and keys (no duplicates); add-on version (0, 18, 0);
  arc sampling + keyframe math in pure
  `amvfx/second_background_animation.py` (delegates to
  `amvfx/path_animation.py` so the ramps cannot drift;
  `washes_cross` pins the pairing — the second wash is the first
  wash shifted half a turn and run backwards) +
  `tests/test_second_background_animation.py`, headless test
  extended in `tests/test_blender_addon.py` — not runnable on the
  dev VM, which has no Blender binary. **Honest limit, recorded in
  the module, the add-on and the guide:** a Sun behind the plate
  cannot light the plate's front faces — its visible job is the
  floor pool in front of the plate plus the backs of the depth
  layers; it is a back wash, not a second front wash, and the
  practical lamp does not move with it (it travels with the first,
  front wash, which is the light it motivates). **Test hardening:
  the stale-arc removal loop now asserts the curve datablock is
  gone too, for all five lights** — the v0.17.0 lamp fix extended
  to the whole rig. **UI: app header names the second wash**
  alongside the other scene-planning tools; the panel groups the
  second-wash controls under a "Second Background Wash" label.
  **Deps: Gradio pin 6.32.0 -> 6.33.0** in both requirements files
  (6.33.0 released 1 Dec 2026, verified on PyPI + the official
  changelog; workflow features + trusted_origins hardening;
  6.32.0's CVE-2026-134825 fix retained). **Docs: second-wash +
  second-wash-animation sections** in
  `docs/depth-3d-lighting-guide.md` (including the two-head sources
  and the honest back-wash limit) + README Scene Planning line +
  Blender Export README Verification line. Research 2026-12-02:
  two-background-light placement cross-checked across four guides
  (layersmagazine, vflatworld/John Gress, photographyskool,
  improvephotography — agree: an evenly lit backdrop needs two
  identically powered heads, one on each side; the direct method
  is two lights aimed at the backdrop, one from each side; a
  backdrop light may sit directly behind the subject or to one
  side); Blender 5.3.0 (10 Nov 2026) still the current release,
  with 5.2.5 LTS + 4.5.17 LTS maintenance releases (23 Nov 2026,
  bug fixes only) and no API change affecting the add-on; Gradio
  6.33.0 (1 Dec 2026) now the latest stable (7.0.0.dev0 is a
  pre-release), so the `gradio>=6.33.0` pin moves. **Bug-fix audit:
  no new bug found** — the sweep-sign comments and the
  `_clear_*_path` datablock removals were re-checked across all
  seven animated moves and are all correct, so no fix piece was
  invented. **Push status (2026-12-02): the snapshot push did NOT
  land** — two attempts (v0.18.0 alone, then the one allowed retry)
  were both killed by service restarts with no output; live remote
  main is still 9cd2f7bb / VERSION 0.17.0 — the new module's raw URL
  404s, so no partial push landed, and no sync record was written.
  The manifest (13 paths) is saved at
  `~/workspace/amvfx-push-manifest-v018.bin` for the next run to
  retry; the local commit is complete and tested. (Lesson: the
  first attempt's manifest was in /tmp and was wiped by the
  restart — manifests now live in ~/workspace.)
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
  stands. **Push status (2026-12-01): LANDED on the retry** — the
  first attempt was killed by a service restart with no output;
  the retry (union v0.13.0–v0.17.0, 19 paths) landed as remote
  9cd2f7bb0efaa1e28a7564d0b939fa8a32a5fbda, and the live remote
  VERSION now reads 0.17.0 — the first successful push since
  v0.12.0, clearing the four-version backlog. Sync record appended.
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
