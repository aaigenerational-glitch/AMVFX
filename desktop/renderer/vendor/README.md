# Vendored libraries (offline, no CDN, no build step)

Every library below was downloaded once from the jsDelivr npm mirror
on 2026-12-25 and committed with its licence file beside it. The
renderer loads only these local files; CSP stays `script-src 'self'`.
Update = replace the folder, re-verify the licence, update this table.
Selection rationale: `docs/UI_REDO_MBL_2026-12-25.md` §6.

| Library | Version | Licence | File | Bytes | sha256 (first 16) | Used for |
|---|---|---|---|---|---|---|
| anime.js | 4.2.2 | MIT | `animejs-4.2.2/anime.umd.min.js` | 88,816 | `7c9c60d061852e9d` | Section transitions / micro-motion (reduced-motion honoured) |
| three.js | 0.180.0 (r180) | MIT | `three-0.180.0/three.module.min.js` | 338,908 | `e2b5ee6bccd38fd6` | Lazy `import()` only: Relight 3D rig gizmo. Never the preview renderer; WebGL failure keeps 2D handles |
| Lucide icons | 0.545.0 | ISC (portions MIT, Feather) | `lucide-0.545.0/icons.js` | 10,998 | `970520e4f915567a` | 54 used icons only, inner SVG paths extracted from `lucide-static` |
| SortableJS | 1.15.7 | MIT | `sortablejs-1.15.7/Sortable.min.js` | 45,478 | `bf4241bc73fef7f1` | Color chain drag-reorder (Alt+↑/↓ keyboard alternative) |
| Floating UI | dom 1.7.4 + core 1.7.3 | MIT | `floating-ui-1.7.4/floating-ui.dom.umd.min.js` + `floating-ui.core.umd.min.js` | 10,251 + 12,529 | `b8199f76adccb9b1` / `6985ce661153c01d` | Chain-card context menu positioning (flip/shift) |
| Split.js | 1.6.5 | MIT | `splitjs-1.6.5/split.min.js` | 6,769 | `c32bd277fed98cd8` | Vendored but NOT loaded since v0.313.1 (Step 3: its % widths were overridden by flex-basis, drag did nothing; native grid-var gutters replaced it) |
| vanilla-colorful | 0.7.2 | MIT | `vanilla-colorful-0.7.2/hex-color-picker.esm.js` | 6,436 | `02e377a4ed025306` | `<hex-color-picker>` for light colour (jsDelivr `+esm` bundle of `hex-color-picker.js`, sourceMappingURL comment stripped; native `<input type=color>` remains) |

Source URLs (download provenance):
`https://cdn.jsdelivr.net/npm/animejs@4.2.2/dist/bundles/anime.umd.min.js`,
`https://cdn.jsdelivr.net/npm/three@0.180.0/build/three.module.min.js`,
`https://cdn.jsdelivr.net/npm/lucide-static@0.545.0/icons/<name>.svg`,
`https://cdn.jsdelivr.net/npm/sortablejs@1.15.7/Sortable.min.js`,
`https://cdn.jsdelivr.net/npm/@floating-ui/dom@1.7.4/dist/floating-ui.dom.umd.min.js`,
`https://cdn.jsdelivr.net/npm/@floating-ui/core@1.7.3/dist/floating-ui.core.umd.min.js`,
`https://cdn.jsdelivr.net/npm/split.js@1.6.5/dist/split.min.js`
(licence from `github.com/nathancahill/split`),
`https://cdn.jsdelivr.net/npm/vanilla-colorful@0.7.2/+esm`.

Not adopted (see design doc §6 for reasons): GSAP (proprietary
licence), wavesurfer.js (deferred — engine waveform peaks drawn
natively), video players, timeline/calendar libraries, design
systems. No library here is loaded from a CDN at runtime.
