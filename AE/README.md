# AMVFX for After Effects

**Window > Extensions > AMVFX** is the CEP panel (the .zxp extension):
tabbed Generate / Import / Library / Relight Studio / Color /
Customize, a
preview pane that is a full relight studio (drag lights on the
preview, add/remove lights, colour/intensity/kind per light,
exposure, rays/glow, presets previewed on your clip), a passes-folder
picker plus a Library of generated jobs with clip previews, and
customization (accent/theme/density, loopable clip or image panel
background). It runs your local AMVFX engine via Node with streamed
progress and real error output.

Install (unsigned, until a signed .zxp is built on Windows/macOS):
run the AMVFX installer with the CEP option — it copies
`cep-extension/` to the CEP extensions folder as `com.amvfx.panel`
and sets `PlayerDebugMode=1` — then restart AE and open
**Window > Extensions > AMVFX**. Manual: copy the folder to
`%APPDATA%\Adobe\CEP\extensions\com.amvfx.panel` (Windows) or
`~/Library/Application Support/Adobe/CEP/extensions/com.amvfx.panel`
(macOS), set `PlayerDebugMode=1` under `HKCU\Software\Adobe\CSXS.11`
(Windows registry) / `defaults write com.adobe.CSXS.11
PlayerDebugMode 1` (macOS). Package/rebuild: `python3 AE/build_cep.py`;
signed .zxp commands are in that script (ZXPSignCmd is Win/Mac-only).

The **Color** tab bridges the desktop Color Correction studio:
open a job's saved stack (`effects_stack.json`) or a stack preset
(built-ins plus your `~/.amvfx/effect_stacks.json` presets) and
apply it to the active comp as one adjustment layer — a
record-only opacity slider per layer, plus the closest built-in
AE effect at defaults where one exists. AMVFX parameter values,
blend modes, targets and pass-aware behaviour are not translated
(the status line names unmapped layers); Render / Export in the
desktop app remains the exact grade.

The ScriptUI panel below remains as a lightweight alternative. It does not have the Color tab: stack work
needs the CEP panel or the desktop app (ScriptUI has no access
to the saved-preset file layout the bridge reads, and adding a
second, divergent stack reader there would drift).

Two ways to run AMVFX from inside After Effects. Both drive your **local**
AMVFX install (`python -m amvfx ...`) and then import the generated passes
into your project as a stacked comp — source plate at the bottom, one layer
per pass above it, plus the multi-layer EXR sequence when present.

## Option 2 — ScriptUI panel (lightweight, no installer)

`AMVFX_Panel.jsx` is a dockable After Effects panel — the standard
"script plugin" form for AE.

1. Copy `AMVFX_Panel.jsx` into:
   - Windows: `C:\Program Files\Adobe\Adobe After Effects <version>\Support Files\Scripts\ScriptUI Panels\`
   - macOS: `/Applications/Adobe After Effects <version>/Scripts/ScriptUI Panels/`
2. Restart After Effects, open **Window > AMVFX_Panel.jsx**.
3. Set the AMVFX install folder + Python command, choose the source
   (below), choose profile/passes, then **Generate**, then
   **Import + Build Comp**.

In **Preferences > Scripting & Expressions**, enable
"Allow Scripts to Write Files and Access Network" (needed for the panel to
launch the local AMVFX process). AE pauses while passes generate.

## Choosing the source: file, or the selected timeline clip

Both panels offer two source modes:

- **Pick a file** — any image/video on disk (the original workflow).
- **Use Selected Clip** — the layer selected in the active comp's
  timeline becomes the source:
  - a **footage layer** resolves to its file on disk;
  - a **composition / precomp layer** is first rendered to a unique
    temp movie through the render queue (H.264 template when
    available, otherwise Lossless; your other queued items are
    unqueued first and re-queued afterwards, so only the selected
    precomp renders — and the note warns that H.264 flattens
    alpha, multi-select uses only the first layer, and effects on
    the selected layer itself are not included), and that movie
    becomes the source;
  - anything else (solid, text, shape, camera, footage with no file)
    reports a plain-language error instead of guessing.

Notes: generation is trimmed to the layer's **in/out points** —
the panel passes `--start-frame/--end-frame` to the CLI, so only that
range is generated (frame indices in the source file, mapped from comp
time via the layer's startTime and stretch; still images and reversed
layers fall back to the whole file). The manifest records the range as
`frame_range`. Passes are imported and stacked into a new comp as
before, so the generated layers line up with the plate you selected.

## Option 2 — CEP extension (`.zxp` source)

`cep-extension/` is a complete CEP panel (manifest for host `AEFT`,
Adobe's `CSInterface.js`, HTML/JS client, ExtendScript host in
`host/AMVFX_Host.jsx`).

**Developer-mode install (unsigned):** copy `cep-extension/` to
`%APPDATA%\Adobe\CEP\extensions\com.amvfx.panel\` (Windows) or
`~/Library/Application Support/Adobe/CEP/extensions/com.amvfx.panel/`
(macOS), set `PlayerDebugMode` to `1` for CSXS.9/CSXS.10/CSXS.11, restart
AE, open **Window > Extensions > AMVFX**.

**Producing an installable signed `.zxp`:** Adobe only ships its signer
(`ZXPSignCmd`) for macOS and Windows — there is no Linux signer, which is
why this repo ships the extension source rather than a pre-signed `.zxp`.
On a Mac/Windows machine with the CEP Resources toolkit:

```sh
ZXPSignCmd -selfSignedCert US CA "AMVFX" "AMVFX Dev" cert.p12 password
ZXPSignCmd -sign cep-extension AMVFX_CEP.zxp cert.p12 password http://timestamp.digicert.com
```

The resulting `AMVFX_CEP.zxp` installs through Adobe's Extension Manager /
Exchange or the `UnifiedPluginInstallerAgent`.

## About `.aex`

A `.aex` is a **compiled native C++ plug-in** built with Adobe's After
Effects SDK — per-OS binaries that have to be compiled with a C++
toolchain against the SDK; they are not scripts and cannot be generated
from this codebase. AMVFX's compute lives in Python (open models), so the
panel routes above are the practical integration: they put AMVFX inside
AE's UI and comp workflow without a native rewrite. (UXP is Adobe's newer
plugin system; for After Effects the CEP/ScriptUI routes above are the
broadly supported ones.)

## Anime Relight (both panels)

After generating passes, the **Anime Relight** section shades the plate
with **all** passes — normal (cel/wrapped diffuse), basecolor (albedo),
roughness/metallic/specular (GGX highlights), AO, alpha (background
protection), depth (falloff + cast shadows) — not depth alone like a
classic depth-map relight. Pick a preset (Studio Anime / Sunset / Neon
Night / Moonlight / Horror Red / Golden Hour), dial key azimuth/
elevation/intensity/colour, fill/rim, ambient, exposure, cel steps,
specular, AO, shadows and line-art preserve, then:

- **Build Relight Comp** — pass layers stacked as hidden guides over
  the source, with an `AMVFX Relight Controls` null carrying every
  setting as slider/colour controls;
- **Render Relight + Import** — runs `python -m amvfx relight` locally
  and imports the relit sequence on top. Settings are saved as
  `relight_settings.json` in the job folder and are interchangeable
  with the web app's Anime Relight panel.
- **Read comp lights / Build rig** — Read scans the active comp's AE
  light layers (position/colour/intensity/type at the playhead) into
  the relight controls; Build creates labelled AE light layers
  (`AMVFX key`, …) + the controls null in the active comp from the
  current settings, replacing the previous AMVFX rig. AE lights
  mirror the panel for AE 3D work; re-rendering changes the AMVFX
  look.

Note: AE has no native PBR shader for pass layers, so the exact math
renders through the local AMVFX engine; the controls null records the
look in-project for tweaking/re-rendering. Syntax-checked only here —
not run inside real After Effects.
