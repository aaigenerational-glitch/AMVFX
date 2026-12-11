# AMVFX Changelog

Every version from the original release to the latest. The app shows the newest entry under Updates > Latest Update and the full archive under Updates > Archive.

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
