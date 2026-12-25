// AMVFX shell (UI redo v0.313.0) — new renderer from scratch.
// Anatomy: docs/UI_REDO_MBL_2026-12-25.md (MBL drawer/preview/chain,
// AE timeline, Resolve viewer discipline) with AMVFX identity tokens.
// Preview truth rule: once a clip or job is loaded, every studio
// shows that image/frame — never an empty pick-something state over black. A clip the
// browser cannot decode still previews via POST /api/clip-frame (G1).
"use strict";

/* ============================== core ============================== */
const $ = (sel, root) => (root || document).querySelector(sel);
const $$ = (sel, root) => Array.from((root || document).querySelectorAll(sel));
const esc = (v) => String(v == null ? "" : v)
  .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
  .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
const baseName = (p) => String(p || "").split(/[\\/]/).filter(Boolean).pop() || "";
const debounce = (fn, ms) => {
  let t = null;
  return (...args) => { clearTimeout(t); t = setTimeout(() => fn(...args), ms); };
};
const reducedMotion = () =>
  window.matchMedia("(prefers-reduced-motion: reduce)").matches;

function icon(name, cls) {
  const paths = (window.AMVFX_ICONS || {})[name] || "";
  return `<svg class="icon ${cls || ""}" viewBox="0 0 24 24" fill="none" ` +
    `stroke="currentColor" stroke-width="1.75" stroke-linecap="round" ` +
    `stroke-linejoin="round" aria-hidden="true">${paths}</svg>`;
}

/* Bridge: preload IPC in Electron; fetch fallback for browser preview. */
const bridge = window.amvfx || null;
let apiPort = null, apiToken = null;
async function api(method, route, body) {
  let result;
  if (bridge && bridge.api) {
    result = await bridge.api(method, route, body || {});
  } else {
    const res = await fetch(route, {
      method,
      headers: { "Content-Type": "application/json" },
      body: method === "GET" ? undefined : JSON.stringify(body || {}),
    });
    result = await res.json();
  }
  if (result && result.error) throw new Error(result.error);
  return result || {};
}
function fileUrl(path, bust) {
  if (!path) return "";
  const q = `path=${encodeURIComponent(path)}` +
    (apiToken ? `&token=${encodeURIComponent(apiToken)}` : "") +
    (bust ? `&t=${Date.now()}` : "");
  return apiPort ? `http://127.0.0.1:${apiPort}/file?${q}` : `/file?${q}`;
}

/* ============================== state ============================== */
const SECTIONS = [
  ["generate", "Generate", "wand-sparkles"],
  ["relight", "Relight", "lightbulb"],
  ["stage", "Stage", "layers"],
  ["color", "Color", "palette"],
  ["timeline", "Timeline", "clapperboard"],
  ["export", "Export", "package"],
  ["library", "Library", "library"],
  ["system", "System", "settings"],
];
const STARTER_CHAIN = ["colour.balance", "colour.exposure", "fx.bloom",
  "fx.vignette", "fx.grain"];
const PIECE_GROUPS = [
  ["composite", "Composite", "Final timeline frames"],
  ["layers", "Layers", "Each timeline layer on its own"],
  ["overlays", "Overlays", "Overlay layers only"],
  ["passes", "Passes", "Generated pass sequences"],
  ["clean_plate", "Clean plate", "Background without the character"],
  ["relit", "Relit", "Relight render"],
  ["graded", "Graded", "Color grade render"],
  ["stage", "Stage", "Stage composite still"],
];

const S = {
  section: "generate",
  status: null, settings: {}, version: "",
  passesCat: [], selectedPasses: null, selectedPass: "alpha",
  profile: "lite", speed: "balanced",
  output: { mode: "sequence", format: "png", container: "mp4",
            codec: "h264", crf: 18 },
  clip: null,          // {path,kind,framePath,frame,frameCount,fps,width,height,hasAlpha,warnings,videoOk}
  job: null,           // {dir,info,sourceFrames,sourceVideo,fps,count}
  frame: 0, playing: false, playTimer: null,
  preflight: null, preflightError: "",
  activeJob: null,     // {id,kind,label,percent,stage,cancellable}
  genOutDir: "",
  effects: null, effectsError: "", looks: [], looksError: "",
  colorTab: "looks", colorSearch: "", toolCategory: "All",
  chain: [], selectedChainUid: null, chainUndo: [],
  colourMgmt: { input: "srgb", output: "srgb" },
  colorPreview: null, colorNotes: [], colorBefore: false,
  lookThumbs: null, lookThumbsBusy: false,
  relightTab: "presets", relightSettings: null, relightPreset: "",
  selectedLight: "key", relightPreview: null, relightDerived: [],
  relightWarnings: [], presetThumbs: null,
  stage: { character: "", characterIsJob: false, plate: "",
           scale: 1, centerX: 0.5, bottomY: 1, shadowOpacity: 0.55,
           shadowSoftness: 6, rimStrength: 0.8, preview: null,
           warnings: [], savedPath: "" },
  timeline: { doc: null, selectedLayerId: null, frame: 0,
              preview: null, warnings: [], validation: null,
              waveform: null, savedList: null },
  exportState: { groups: new Set(["composite", "layers", "passes"]),
                 mode: "sequence", container: "mp4", codec: "h264",
                 dest: "", result: null },
  library: { cat: "looks", detail: null, stills: null, timelines: null },
  system: { cat: "hosts", update: null, check: null, workspace: null,
            ffmpeg: null, changelog: null, diagnostics: null,
            hosts: null, passTools: null, busy: "" },
  inspectorCollapsed: false, inspectorAutoCollapsed: false,
  railLeft: 280, railRight: 320, effRailLeft: 280, effRailRight: 320,
  statusText: "Loading…", statusKind: "",
  history: [], models: [], extensions: [], extensionSync: [],
  presets: [], customPresets: {}, exportPresets: [],
};
let uidCounter = 1;
const nextUid = () => `fx${uidCounter++}`;

/* Layout truth (R3/R5 + §7.9): rails stay 260-300 / 300-340 and
   the centre preview keeps >=55% of window width at >=1280px.
   Saved rail widths are preferences; at narrow widths the
   effective widths shrink (inspector first, then rail) so the
   preview never gets squeezed below the floor. */
function applyLayout() {
  let left = clamp(S.railLeft, 260, 300);
  let right = clamp(S.railRight, 300, 340);
  const w = window.innerWidth || 1440;
  if (w >= 1100 && !S.inspectorCollapsed) {
    const maxRails = Math.floor(w * 0.45);
    if (left + right > maxRails) {
      right = Math.max(300, Math.min(right, maxRails - left));
    }
    if (left + right > maxRails) {
      left = Math.max(260, Math.min(left, maxRails - right));
    }
  }
  S.effRailLeft = left; S.effRailRight = right;
  document.documentElement.style.setProperty("--rail-left", `${left}px`);
  document.documentElement.style.setProperty("--rail-right", `${right}px`);
}

function setStatus(text, kind) {
  S.statusText = text; S.statusKind = kind || "";
  renderStatus();
}
function warnList(warnings) {
  return (warnings || []).filter(Boolean);
}

/* ========================= clip / job loading ========================= */
// Preview truth: the source frame every studio can show right now.
function sourceFramePath() {
  if (S.job && S.job.sourceFrames.length) {
    const i = clamp(S.frame, 0, S.job.sourceFrames.length - 1);
    return S.job.sourceFrames[i];
  }
  if (S.clip) return S.clip.framePath;
  return "";
}
function frameCount() {
  if (S.job) return S.job.count || S.job.sourceFrames.length || 1;
  if (S.clip) return S.clip.frameCount || 1;
  return 1;
}
function currentFps() {
  return (S.job && S.job.fps) || (S.clip && S.clip.fps) || 24;
}
function mediaLabel() {
  if (S.job) return S.job.info.name || baseName(S.job.dir);
  if (S.clip) return baseName(S.clip.path);
  return "";
}
function mediaMeta() {
  const bits = [];
  const w = (S.job && S.job.info.width) || (S.clip && S.clip.width);
  const h = (S.job && S.job.info.height) || (S.clip && S.clip.height);
  if (w && h) bits.push(`${w}×${h}`);
  if (S.job || S.clip) {
    bits.push(`${currentFps()} fps`);
    bits.push(`frame ${S.frame + 1}/${frameCount()}`);
  }
  if (S.job && S.job.info.passes) {
    bits.push(`${S.job.info.passes.length} passes`);
  }
  return bits.join(" · ");
}

async function loadClip(path) {
  if (!path) return;
  setStatus(`Loading ${baseName(path)}…`);
  try {
    const r = await api("POST", "/api/clip-frame",
      { path, frame: 0, max_width: 1280 });
    S.clip = { path, kind: r.kind, framePath: r.frame_path,
      frame: r.frame, frameCount: r.frame_count, fps: r.fps,
      width: r.width, height: r.height, hasAlpha: r.has_alpha,
      warnings: warnList(r.warnings), videoOk: false };
    S.job = null; S.frame = 0; stopPlayback();
    S.colorPreview = null; S.relightPreview = null;
    if (!S.stage.character) {
      S.stage.character = path; S.stage.characterIsJob = false;
    }
    const warn = S.clip.warnings[0];
    setStatus(warn || `${baseName(path)} loaded — preview is the ` +
      `engine-extracted frame; Generate to build passes.`,
      warn ? "warn" : "");
    render();
    runPreflight();
    refreshColorPreview();
    refreshStagePreview();
  } catch (err) {
    // Named decode error in the preview area, never black (R2).
    S.clip = { path, kind: "error", framePath: "", frame: 0,
      frameCount: 1, fps: null, width: null, height: null,
      hasAlpha: false, warnings: [], videoOk: false,
      error: err.message };
    S.job = null; S.frame = 0;
    setStatus(err.message, "error");
    render();
  }
}

async function loadJob(dir, opts) {
  if (!dir) return;
  opts = opts || {};
  try {
    const info = await api("GET",
      `/api/job-info?job_dir=${encodeURIComponent(dir)}`);
    const frames = await api("GET",
      `/api/job-frames?job_dir=${encodeURIComponent(dir)}&pass=source`);
    S.job = { dir, info, sourceFrames: frames.frames || [],
      sourceVideo: frames.video || null, fps: frames.fps || info.fps,
      count: frames.count || info.frames || 0 };
    S.frame = clamp(S.frame, 0, Math.max(0, frameCount() - 1));
    S.colorPreview = null; S.relightPreview = null;
    S.stage.character = dir; S.stage.characterIsJob = true;
    S.timeline.doc = null; S.timeline.preview = null;
    saveSettings({ last_job_dir: dir });
    const warn = warnList(info.warnings)[0] || frames.warning;
    setStatus(warn || `Job ${info.name} loaded — ` +
      `${info.passes.length} passes, ${S.job.count} frames.`,
      warn ? "warn" : "");
    render();
    refreshRelightPreview();
    refreshColorPreview();
    refreshStagePreview();
    if (opts.goSection) switchSection(opts.goSection);
  } catch (err) {
    setStatus(`Could not open job: ${err.message}`, "error");
  }
}

async function pickClip() {
  if (!bridge) { setStatus("File picking needs the desktop app.", "error"); return; }
  const path = await bridge.pickFile();
  if (path) loadClip(path);
}
async function pickJob() {
  if (!bridge) { setStatus("File picking needs the desktop app.", "error"); return; }
  const dir = await bridge.pickFolder();
  if (dir) loadJob(dir);
}

/* Frame stepping: job frames swap instantly; a raw clip steps via
   clip-frame (cached engine extraction), debounced. */
const stepClipFrame = debounce(async () => {
  if (!S.clip || S.job || S.clip.kind !== "video") return;
  try {
    const r = await api("POST", "/api/clip-frame",
      { path: S.clip.path, frame: S.frame, max_width: 1280 });
    S.clip.framePath = r.frame_path; S.clip.frame = r.frame;
    updatePreviewImages();
    if (S.section === "color") refreshColorPreview();
  } catch (err) { setStatus(err.message, "error"); }
}, 160);

function setFrame(frame, opts) {
  opts = opts || {};
  S.frame = clamp(Math.round(frame), 0, Math.max(0, frameCount() - 1));
  if (S.section === "timeline") {
    S.timeline.frame = S.frame;
    refreshTimelineFrame();
  }
  updatePreviewImages();
  updateTransport();
  if (!S.job && S.clip && S.clip.kind === "video" && !S.clip.videoOk) {
    stepClipFrame();
  }
  if (S.job && !opts.light) {
    if (S.section === "relight") refreshRelightPreview();
    if (S.section === "color") refreshColorPreview();
    if (S.section === "stage") refreshStagePreview();
  }
}
function updatePreviewImages() {
  const src = sourceFramePath();
  $$("[data-source-img]").forEach((img) => {
    if (src) img.src = fileUrl(src);
  });
  const meta = $("#infobar-meta");
  if (meta) meta.textContent = mediaMeta();
}
function updateTransport() {
  $$("[data-transport-range]").forEach((r) => { r.value = S.frame; });
  $$("[data-frame-readout]").forEach((el) => {
    el.textContent = `Frame ${S.frame + 1} / ${frameCount()}`;
  });
}
function stopPlayback() {
  S.playing = false;
  if (S.playTimer) { clearInterval(S.playTimer); S.playTimer = null; }
  const v = $("#preview-video");
  if (v) v.pause();
}
function togglePlayback() {
  const v = $("#preview-video");
  if (v && S.clip && S.clip.videoOk && !S.job) {
    if (v.paused) { v.play(); S.playing = true; }
    else { v.pause(); S.playing = false; }
    render();
    return;
  }
  if (S.playing) { stopPlayback(); render(); return; }
  S.playing = true;
  const stepMs = Math.max(16, 1000 / currentFps());
  S.playTimer = setInterval(() => {
    const next = S.frame + 1 >= frameCount() ? 0 : S.frame + 1;
    setFrame(next, { light: true });
    if (S.section === "relight" || S.section === "color") {
      // Studios re-render their preview on pause/step, not every
      // playback frame (engine round-trip); source stays truthful.
    }
  }, stepMs);
  render();
}

/* ========================= settings / status ========================= */
const saveSettings = debounce(async (patch) => {
  try {
    const r = await api("POST", "/api/settings", patch);
    if (r.settings) S.settings = r.settings;
  } catch (err) { /* layout persistence must never block work */ }
}, 400);

async function loadStatus() {
  const st = await api("GET", "/api/status");
  S.status = st; S.settings = st.settings || {};
  S.version = st.version || "";
  S.passesCat = st.passes || [];
  S.presets = st.presets || [];
  S.customPresets = st.custom_preset_settings || {};
  S.exportPresets = st.export_presets || [];
  S.history = st.history || [];
  S.models = st.models || [];
  S.extensions = st.extensions || [];
  S.extensionSync = st.extension_sync || [];
  const s = S.settings;
  S.profile = s.profile || "lite";
  S.speed = s.speed_profile || "balanced";
  S.output = { mode: s.output_mode || "sequence",
    format: s.image_format || "png",
    container: s.video_container || "mp4",
    codec: s.video_codec || "h264", crf: s.video_crf ?? 18 };
  if (Array.isArray(s.passes) && s.passes.length) {
    S.selectedPasses = new Set(s.passes);
  }
  const layout = s.studio_layout || {};
  S.railLeft = clamp(layout.rail_left || layout.cc_left || 280, 260, 300);
  S.railRight = clamp(layout.rail_right || layout.cc_right || 320, 300, 340);
  applyLayout();
  if (!S.relightSettings && S.presets.length) {
    applyRelightPreset(S.presets[0], false);
  }
  const last = s.last_section;
  const map = { home: "generate", workspace: "generate",
    presets: "library", models: "library", extensions: "system",
    updates: "system", settings: "system", latest: "library",
    archive: "library" };
  S.section = SECTIONS.some(([id]) => id === last)
    ? last : (map[last] || "generate");
  $("#brand-version").textContent = S.version ? `v${S.version}` : "";
  const warn = (st.settings_warnings || [])[0];
  setStatus(warn || "Ready — open a clip or a generated job folder.",
    warn ? "warn" : "");
}

async function loadEffectsAndLooks() {
  try {
    S.effects = await api("GET", "/api/effects");
    S.effectsError = "";
  } catch (err) {
    S.effects = null; S.effectsError = err.message;
  }
  try {
    const r = await api("GET", "/api/looks");
    S.looks = r.looks || []; S.looksError = "";
  } catch (err) {
    S.looks = []; S.looksError = err.message;
  }
  if (S.section === "color" || S.section === "library") render();
}
function effectById(id) {
  return ((S.effects && S.effects.effects) || [])
    .find((e) => e.id === id) || null;
}

/* ========================= async jobs ========================= */
async function startJob(kind, body, label, onDone) {
  if (S.activeJob) {
    setStatus(`"${S.activeJob.label}" is already running — ` +
      "wait for it or cancel it first.", "warn");
    return null;
  }
  try {
    const r = await api("POST", "/api/job/start", { kind, ...body });
    S.activeJob = { id: r.job_id, kind, label, percent: 0,
      stage: "Starting…", cancellable: !!r.cancellable, onDone };
    setStatus(`${label} started.`);
    render();
    pollJob();
    return r.job_id;
  } catch (err) {
    setStatus(err.message, "error");
    return null;
  }
}
async function pollJob() {
  const job = S.activeJob;
  if (!job) return;
  try {
    const r = await api("GET", `/api/job?id=${encodeURIComponent(job.id)}`);
    if (S.activeJob !== job) return;
    job.percent = r.percent || 0;
    job.stage = r.stage || "";
    if (r.status === "running") {
      renderProgress();
      // While generating, preview updates as pass frames land.
      if (job.kind === "generate" && S.genOutDir && !S.job) {
        pollGeneratingFrames();
      }
      setTimeout(pollJob, 350);
      return;
    }
    const onDone = job.onDone;
    S.activeJob = null;
    if (r.status === "done") {
      setStatus(`${job.label} finished.`);
      render();
      if (onDone) onDone(r.result || {});
    } else if (r.status === "cancelled") {
      setStatus(`${job.label} cancelled — previous output left intact.`,
        "warn");
      render();
    } else {
      setStatus(`${job.label} failed: ${r.error || r.stage || "unknown error"}`,
        "error");
      render();
    }
  } catch (err) {
    if (S.activeJob === job) {
      S.activeJob = null;
      setStatus(`Lost track of ${job.label}: ${err.message}`, "error");
      render();
    }
  }
}
const pollGeneratingFrames = debounce(async () => {
  if (!S.genOutDir || S.job) return;
  try {
    const frames = await api("GET",
      `/api/job-frames?job_dir=${encodeURIComponent(S.genOutDir)}&pass=source`);
    if (frames.frames && frames.frames.length) {
      const img = $("[data-source-img]");
      if (img) img.src = fileUrl(frames.frames[frames.frames.length - 1]);
    }
  } catch (err) { /* folder may not exist yet */ }
}, 900);
async function cancelActiveJob() {
  if (!S.activeJob) return;
  try {
    const r = await api("POST", "/api/job/cancel", { id: S.activeJob.id });
    setStatus(r.cancelling
      ? `Cancelling ${S.activeJob.label} — stops at the next checkpoint.`
      : (r.reason || "This job cannot be cancelled."), "warn");
  } catch (err) { setStatus(err.message, "error"); }
}
function progressOverlayHtml() {
  const job = S.activeJob;
  if (!job) return "";
  return `<div class="progress-overlay" data-progress-overlay>
    <div class="progress-row">
      <div style="min-width:0;flex:0 1 auto">
        <div style="font-weight:700">${esc(job.label)}</div>
        <div class="small muted" data-progress-stage>${esc(job.stage)}</div>
      </div>
      <div class="progress-track"><div class="progress-fill"
        data-progress-fill style="width:${clamp(job.percent, 0, 100)}%"></div></div>
      <span class="mono small" data-progress-pct>${Math.round(job.percent)}%</span>
      ${job.cancellable
        ? `<button class="btn btn-sm" data-action="cancel-job">Cancel</button>`
        : ""}
    </div></div>`;
}
function renderProgress() {
  const job = S.activeJob;
  if (!job) return;
  $$("[data-progress-fill]").forEach((el) => {
    el.style.width = `${clamp(job.percent, 0, 100)}%`;
  });
  $$("[data-progress-stage]").forEach((el) => { el.textContent = job.stage; });
  $$("[data-progress-pct]").forEach((el) => {
    el.textContent = `${Math.round(job.percent)}%`;
  });
  renderStatus();
}

/* ========================= shell frame ========================= */
function switchSection(id) {
  if (!SECTIONS.some(([s]) => s === id)) return;
  stopPlayback();
  S.section = id;
  saveSettings({ last_section: id });
  render();
  if (id === "relight") refreshRelightPreview();
  if (id === "color") refreshColorPreview();
  if (id === "stage") refreshStagePreview();
  if (id === "timeline") ensureTimeline();
  if (id === "library") loadLibraryCat();
  if (id === "system") loadSystemCat();
}
function primaryAction() {
  switch (S.section) {
    case "generate": return { label: "Generate passes",
      action: "generate", disabled: !S.clip || !!S.activeJob,
      title: !S.clip ? "Open a clip first" : "" };
    case "relight": return { label: "Render relight",
      action: "render-relight", disabled: !S.job || !!S.activeJob,
      title: !S.job ? "Relight needs a generated job (passes)" : "" };
    case "stage": return { label: "Save composite (still)",
      action: "save-stage",
      disabled: !S.stage.preview || !!S.activeJob,
      title: !S.stage.preview
        ? "Pick a character and a plate first" : "" };
    case "color": return { label: "Render grade",
      action: "render-grade",
      disabled: !S.job || !S.chain.length || !!S.activeJob,
      title: !S.job ? "Load a job to render the grade"
        : (!S.chain.length ? "Add a tool or a starter chain first" : "") };
    case "timeline": return { label: "Render timeline",
      action: "render-timeline",
      disabled: !S.timeline.doc || !!S.activeJob,
      title: !S.timeline.doc ? "Build a timeline from a job first" : "" };
    case "export": return { label: "Export pieces",
      action: "export-pieces",
      disabled: !(S.timeline.doc || S.job) || !!S.activeJob,
      title: !(S.timeline.doc || S.job)
        ? "Load a job first" : "" };
    default: return null;
  }
}
function renderInfobar() {
  const primary = primaryAction();
  const label = mediaLabel();
  $("#infobar").innerHTML = `
    <span class="infobar-title" title="${esc(S.job ? S.job.dir
      : (S.clip ? S.clip.path : ""))}">${esc(label ||
      SECTIONS.find(([id]) => id === S.section)[1])}</span>
    <span class="infobar-meta" id="infobar-meta">${esc(mediaMeta())}</span>
    <span class="infobar-spacer"></span>
    <div class="infobar-actions">
      ${["generate", "relight", "stage", "color"].includes(S.section)
        ? `<button class="btn btn-ghost btn-sm" data-action="toggle-inspector"
             title="Show/hide inspector">${icon("sliders-horizontal", "icon-sm")}
             Inspector</button>` : ""}
      ${primary ? `<button class="btn btn-primary" data-action="${primary.action}"
        ${primary.disabled ? "disabled" : ""}
        title="${esc(primary.title)}">${esc(primary.label)}</button>` : ""}
    </div>`;
}
function renderStatus() {
  const bar = $("#statusbar");
  if (!bar) return;
  const job = S.activeJob;
  bar.innerHTML = `
    <span class="status-text ${S.statusKind}">${esc(S.statusText)}</span>
    ${job ? `<span class="mono">${esc(job.label)} ${Math.round(job.percent)}%</span>
      ${job.cancellable
        ? `<button class="btn btn-ghost btn-sm" data-action="cancel-job">Cancel</button>`
        : ""}` : ""}`;
}
function renderTabs() {
  $("#section-tabs").innerHTML = SECTIONS.map(([id, label, ic]) =>
    `<button class="section-tab ${S.section === id ? "active" : ""}"
       data-action="section" data-section="${id}"
       aria-current="${S.section === id}">${icon(ic)}${label}</button>`
  ).join("");
  $("#open-clip-top").innerHTML = `${icon("film")} Open clip`;
  $("#open-job-top").innerHTML = `${icon("folder-open")} Open job`;
}
function render() {
  renderTabs();
  renderInfobar();
  const scrolls = {};
  $$("[data-scroll]").forEach((el) => {
    scrolls[el.dataset.scroll] = el.scrollTop;
  });
  const ws = $("#workspace");
  const views = { generate: viewGenerate, relight: viewRelight,
    stage: viewStage, color: viewColor, timeline: viewTimeline,
    export: viewExport, library: viewLibrary, system: viewSystem };
  ws.innerHTML = views[S.section]();
  $$("[data-scroll]").forEach((el) => {
    if (scrolls[el.dataset.scroll] != null) {
      el.scrollTop = scrolls[el.dataset.scroll];
    }
  });
  renderStatus();
  afterRender();
  if (!reducedMotion() && window.anime && window.anime.animate) {
    try {
      window.anime.animate("#workspace > *", {
        opacity: [0.4, 1], duration: 160, ease: "outQuad" });
    } catch (err) { /* motion is decoration only */ }
  }
}

/* Preview block shared by studios. `imgPath` is what to show;
   falls back to the source frame so the preview is never empty
   when media is loaded (R2). */
function previewHtml(opts) {
  opts = opts || {};
  const imgPath = opts.imgPath || sourceFramePath();
  const banner = opts.banner || "";
  if (S.clip && S.clip.error && !S.job) {
    return `<div class="preview-wrap"><div class="empty-state">
      <div class="speedlines"><i></i><i></i><i></i></div>
      <h2>Could not decode ${esc(baseName(S.clip.path))}</h2>
      <p>${esc(S.clip.error)}</p>
      <div class="empty-actions">
        <button class="btn btn-primary" data-action="open-clip">
          ${icon("film")} Open another clip</button>
      </div></div></div>`;
  }
  if (!imgPath && !opts.allowVideo) {
    return `<div class="preview-wrap"><div class="empty-state">
      <div class="speedlines"><i></i><i></i><i></i></div>
      <h2>${esc(opts.emptyTitle || "Open a clip to begin")}</h2>
      <p>${esc(opts.emptyText ||
        "Drop a clip anywhere, or open one — its frame appears here " +
        "immediately, even for .mov files the browser cannot play.")}</p>
      <div class="empty-actions">
        <button class="btn btn-primary" data-action="open-clip">
          ${icon("film")} Open clip</button>
        <button class="btn" data-action="open-job">
          ${icon("folder-open")} Open job folder</button>
      </div></div>${progressOverlayHtml()}</div>`;
  }
  const video = opts.allowVideo && S.clip && !S.job &&
    S.clip.kind === "video"
    ? `<video id="preview-video" class="preview-media"
         src="${esc(fileUrl(S.clip.path))}" preload="metadata"
         ${S.clip.videoOk ? "" : "hidden"}></video>` : "";
  return `<div class="preview-wrap">
    <div class="preview-stage" data-preview-stage>
      ${video}
      <img class="preview-media ${opts.checker ? "preview-checker" : ""}"
        data-source-img ${opts.imgPath ? "" : "data-source-frame"}
        src="${esc(fileUrl(imgPath, opts.bust))}"
        alt="${esc(opts.alt || "Preview frame")}"
        ${video && S.clip.videoOk ? "hidden" : ""}>
      ${opts.overlay || ""}
    </div>
    ${banner ? `<div class="preview-banner ${opts.bannerKind || ""}">
      ${esc(banner)}</div>` : ""}
    ${progressOverlayHtml()}
  </div>`;
}
function transportHtml() {
  if (!S.clip && !S.job) return "";
  const count = frameCount();
  return `<div class="transport">
    <button class="icon-btn" data-action="frame-first"
      aria-label="First frame" title="First frame (Home)">${icon("rewind")}</button>
    <button class="icon-btn" data-action="frame-prev"
      aria-label="Previous frame" title="Previous frame (←)">${icon("chevron-left")}</button>
    <button class="icon-btn" data-action="play-toggle"
      aria-label="${S.playing ? "Pause" : "Play"}"
      title="Play/pause (Space)">${icon(S.playing ? "pause" : "play")}</button>
    <button class="icon-btn" data-action="frame-next"
      aria-label="Next frame" title="Next frame (→)">${icon("chevron-right")}</button>
    <button class="icon-btn" data-action="frame-last"
      aria-label="Last frame" title="Last frame (End)">${icon("fast-forward")}</button>
    <input type="range" min="0" max="${Math.max(0, count - 1)}" step="1"
      value="${S.frame}" data-transport-range aria-label="Frame">
    <span class="frame-readout" data-frame-readout>
      Frame ${S.frame + 1} / ${count}</span>
  </div>`;
}

/* ========================= Generate ========================= */
function passSelected(pass) {
  if (S.selectedPasses) return S.selectedPasses.has(pass.id);
  return S.profile === "gpu" || pass.profile === "lite";
}
function generatePayload() {
  const body = { input: S.clip ? S.clip.path : "",
    profile: S.profile, speed_profile: S.speed,
    output_mode: S.output.mode, image_format: S.output.format,
    video_container: S.output.container,
    video_codec: S.output.codec, video_crf: S.output.crf };
  if (S.selectedPasses) body.passes = Array.from(S.selectedPasses);
  return body;
}
const runPreflight = debounce(async () => {
  if (!S.clip || S.clip.error) { S.preflight = null; return; }
  try {
    S.preflight = await api("POST", "/api/preflight", generatePayload());
    S.preflightError = "";
    const preview = S.preflight.output_preview || {};
    S.genOutDir = preview.job_folder || preview.output_dir || "";
  } catch (err) {
    S.preflight = null; S.preflightError = err.message;
  }
  if (S.section === "generate") render();
}, 350);

function viewGenerate() {
  const rows = S.passesCat.map((pass) => `
    <div class="row ${S.selectedPass === pass.id ? "selected" : ""}"
      data-action="select-pass" data-pass="${pass.id}" role="button"
      tabindex="0">
      <div class="row-main">
        <div class="row-name">${esc(pass.label)}</div>
        <div class="row-desc">${esc(pass.description)}</div>
      </div>
      ${pass.profile === "gpu"
        ? `<span class="badge gpu" title="GPU profile pass">GPU</span>` : ""}
      <input type="checkbox" class="toggle" data-pass-toggle="${pass.id}"
        ${passSelected(pass) ? "checked" : ""}
        aria-label="Generate ${esc(pass.label)}">
    </div>`).join("");
  const history = S.history.slice(0, 8).map((h) => `
    <div class="row" data-action="open-history"
      data-job="${esc(h.job_dir || h.out || "")}" role="button" tabindex="0">
      <div class="row-main">
        <div class="row-name">${esc(baseName(h.job_dir || h.out || ""))}</div>
        <div class="row-desc">${esc(h.status || "")}
          ${h.missing_passes && h.missing_passes.length
            ? `· missing ${esc(h.missing_passes.join(", "))}` : ""}</div>
      </div>${icon("chevron-right", "icon-sm")}
    </div>`).join("");
  const pf = S.preflight;
  const pfInfo = pf && pf.info ? pf.info : {};
  const pfErrors = pf ? (pf.errors || []) : [];
  const pfWarnings = pf ? warnList(pf.warnings) : [];
  const selected = S.passesCat.find((p) => p.id === S.selectedPass);
  const inspector = S.inspectorCollapsed ? "" : `
  <aside class="inspector"><div class="inspector-scroll" data-scroll="gen-insp">
    <div class="panel-title">Profile &amp; speed</div>
    <div class="field"><label>Profile</label>
      <div class="seg" data-seg="profile">
        <button data-value="lite" class="${S.profile === "lite" ? "active" : ""}">Lite</button>
        <button data-value="gpu" class="${S.profile === "gpu" ? "active" : ""}">GPU</button>
      </div>
      <p class="small muted">Lite: source, alpha, depth, normal, AO.
        GPU adds base colour, roughness, metallic, specular. Picking a
        GPU pass on Lite switches that job to GPU.</p></div>
    <div class="field"><label>Speed</label>
      <select data-bind="speed">
        ${["ultra", "speed", "balanced", "quality"].map((v) =>
          `<option ${S.speed === v ? "selected" : ""}>${v}</option>`).join("")}
      </select></div>
    <div class="panel-title">Output</div>
    <div class="field"><label>Output mode (exclusive)</label>
      <div class="seg" data-seg="output-mode">
        ${[["sequence", "Sequence"], ["video", "Video"], ["exr", "EXR"]]
          .map(([v, l]) => `<button data-value="${v}"
            class="${S.output.mode === v ? "active" : ""}">${l}</button>`).join("")}
      </div>
      <p class="small muted">One mode only — a sequence job writes no
        pass movies, a video job writes no frame folders.</p></div>
    ${S.output.mode === "sequence" ? `
    <div class="field"><label>Image format</label>
      <select data-bind="output-format">
        ${["png", "jpeg", "tiff"].map((v) =>
          `<option ${S.output.format === v ? "selected" : ""}>${v}</option>`).join("")}
      </select></div>` : ""}
    ${S.output.mode === "video" ? `
    <div class="field"><label>Container</label>
      <select data-bind="output-container">
        ${["mp4", "mov", "mkv", "webm"].map((v) =>
          `<option ${S.output.container === v ? "selected" : ""}>${v}</option>`).join("")}
      </select></div>
    <div class="field"><label>Codec</label>
      <select data-bind="output-codec">
        ${["h264", "h265", "prores", "vp9"].map((v) =>
          `<option ${S.output.codec === v ? "selected" : ""}>${v}</option>`).join("")}
      </select></div>
    <div class="slider-row"><label>Quality (CRF)</label>
      <input type="range" min="0" max="51" step="1" value="${S.output.crf}"
        data-slider="output-crf">
      <input type="number" min="0" max="51" value="${S.output.crf}"
        data-number="output-crf"></div>` : ""}
    ${selected ? `<div class="panel-title">Selected pass</div>
      <div class="note"><strong>${esc(selected.label)}</strong>
      ${selected.profile === "gpu" ? `<span class="badge gpu">GPU</span>` : ""}
      <div class="small muted">${esc(selected.description)}</div></div>` : ""}
    <div class="panel-title">Preflight</div>
    ${!S.clip ? `<p class="small muted">Open a clip — AMVFX checks it
        before generating (no model downloads in preflight).</p>`
      : S.preflightError ? `<div class="note error">${esc(S.preflightError)}</div>`
      : pf ? `
        ${pfErrors.map((e) => `<div class="note error">${esc(e)}</div>`).join("")}
        ${pfWarnings.slice(0, 3).map((w) =>
          `<div class="note warn">${esc(w)}</div>`).join("")}
        <div class="kv"><span class="k">Frames</span>
          <span class="v">${esc(pfInfo.frames_estimate ?? pfInfo.source_frames ?? "—")}</span></div>
        <div class="kv"><span class="k">Resolution</span>
          <span class="v">${esc((pfInfo.output_resolution || pfInfo.resolution || []).join("×") || "—")}</span></div>
        <div class="kv"><span class="k">Job folder</span>
          <span class="v">${esc(S.genOutDir || "beside the clip")}</span></div>`
      : `<p class="small muted">Checking the clip…</p>`}
  </div></aside>`;
  return `<div class="studio ${S.inspectorCollapsed ? "no-inspector" : ""}">
    <aside class="rail"><div class="rail-scroll" data-scroll="gen-rail">
      <div class="panel-title">Passes to generate</div>
      <div class="row-list">${rows ||
        `<p class="small muted">Pass catalogue unavailable — check System.</p>`}</div>
      <p class="small muted">${S.selectedPasses
        ? "Explicit selection — exactly these passes."
        : "Profile defaults — switching profile widens the set."}
        <button class="btn btn-ghost btn-sm" data-action="passes-defaults">
          Use profile defaults</button></p>
      ${history ? `<div class="panel-title">Recent jobs</div>
        <div class="row-list">${history}</div>` : ""}
    </div></aside>
    <section class="centre">
      ${previewHtml({ allowVideo: true,
        banner: S.clip && S.clip.warnings[0] ? S.clip.warnings[0] : "",
        bannerKind: "warn" })}
      ${transportHtml()}
    </section>
    ${inspector}
  </div>`;
}
async function doGenerate() {
  if (!S.clip) return;
  const body = generatePayload();
  await startJob("generate", body, "Generate passes", async (result) => {
    const dir = result.job_dir || S.genOutDir;
    if (dir) {
      // Auto-select the finished job: preview + studios follow it.
      await loadJob(dir);
      setStatus(`Generated ${baseName(dir)} — now loaded in every studio.`);
    }
    loadStatus().then(render);
  });
}

/* ========================= Relight ========================= */
function applyRelightPreset(preset, rerender) {
  S.relightPreset = preset.id || preset.name || "";
  S.relightSettings = JSON.parse(JSON.stringify(preset.settings || {}));
  if (!Array.isArray(S.relightSettings.lights) ||
      !S.relightSettings.lights.length) {
    S.relightSettings.lights = defaultLights();
  }
  S.selectedLight = S.relightSettings.lights[0].name;
  if (rerender !== false) {
    render();
    refreshRelightPreview();
  }
}
function defaultLights() {
  return ["key", "fill", "rim", "back"].map((name, i) => ({
    name, enabled: name === "key", azimuth: [315, 45, 180, 0][i],
    elevation: [45, 20, 35, 60][i], distance: 2.2, radius: 2.5,
    color: "#ffffff", intensity: name === "key" ? 1.6 : 0.5,
    wrap: 0.4, kind: "point", x: 0, y: 0, cone_angle: 45,
    cone_softness: 0.4, link: "both" }));
}
function selectedLightObj() {
  const lights = (S.relightSettings && S.relightSettings.lights) || [];
  return lights.find((l) => l.name === S.selectedLight) || lights[0];
}
/* Light handle position over the image from azimuth/elevation:
   azimuth 0 = behind subject (top centre), 90 = right, 180 = front
   (centre), 270 = left; elevation lifts the handle. Drag inverts it
   1:1 with the pointer. */
function lightHandlePos(light) {
  const az = (light.azimuth || 0) * Math.PI / 180;
  const el = clamp(light.elevation || 0, -30, 90);
  const x = 50 + Math.sin(az) * 42;
  const y = clamp(58 - Math.cos(az) * 26 - el * 0.28, 4, 96);
  return { x, y };
}
function lightFromHandlePos(light, xPct, yPct) {
  const dx = (xPct - 50) / 42;
  const dy = (58 - yPct) / 26;
  let az = Math.atan2(dx, dy) * 180 / Math.PI;
  if (az < 0) az += 360;
  light.azimuth = Math.round(az);
  light.elevation = Math.round(clamp(
    (58 - Math.cos(az * Math.PI / 180) * 26 - yPct) / 0.28, -30, 90));
}
const refreshRelightPreview = debounce(async () => {
  if (!S.job || !S.relightSettings) return;
  const token = ++refreshRelightPreview.token;
  try {
    const r = await api("POST", "/api/relight-frame", {
      job_dir: S.job.dir, frame: S.frame,
      settings: S.relightSettings, preview_width: 960 });
    if (token !== refreshRelightPreview.token) return;
    S.relightPreview = r.path;
    S.relightDerived = r.derived || [];
    S.relightWarnings = warnList(r.warnings)
      .concat((r.settings_warnings || []).map(
        (w) => `Settings adjusted: ${w}`));
    if (S.section === "relight") render();
  } catch (err) {
    if (token === refreshRelightPreview.token) {
      setStatus(`Relight preview: ${err.message}`, "error");
    }
  }
}, 220);
refreshRelightPreview.token = 0;

function viewRelight() {
  const settings = S.relightSettings || { lights: defaultLights() };
  const lights = settings.lights || [];
  const light = selectedLightObj() || lights[0] || {};
  const presetRows = S.presets.map((p) => `
    <div class="row ${S.relightPreset === p.id ? "selected" : ""}"
      data-action="relight-preset" data-preset="${esc(p.id)}"
      role="button" tabindex="0">
      <div class="row-main">
        <div class="row-name">${esc(p.label)}</div>
        <div class="row-desc">${esc(p.description || p.category || "")}</div>
      </div>
      ${S.presetThumbs && S.presetThumbs[p.id]
        ? `<img src="${esc(fileUrl(S.presetThumbs[p.id]))}" alt=""
             style="width:64px;border-radius:6px;aspect-ratio:16/9;object-fit:cover">`
        : ""}
    </div>`).join("");
  const customRows = Object.keys(S.customPresets).map((name) => `
    <div class="row" data-action="relight-custom" data-preset="${esc(name)}"
      role="button" tabindex="0">
      <div class="row-main"><div class="row-name">${esc(name)}</div>
      <div class="row-desc">Your saved preset</div></div>
      <span class="badge accent">Custom</span>
    </div>`).join("");
  const lightRows = lights.map((l) => `
    <div class="row ${S.selectedLight === l.name ? "selected" : ""}"
      data-action="select-light" data-light="${esc(l.name)}"
      role="button" tabindex="0">
      <span style="width:16px;height:16px;border-radius:50%;flex:0 0 auto;
        background:${esc(l.color || "#fff")};border:1px solid var(--border-strong)"></span>
      <div class="row-main">
        <div class="row-name">${esc(l.name[0].toUpperCase() + l.name.slice(1))} light</div>
        <div class="row-desc">Az ${Math.round(l.azimuth || 0)}° ·
          El ${Math.round(l.elevation || 0)}° ·
          ${Number(l.intensity || 0).toFixed(2)}×</div>
      </div>
      <input type="checkbox" class="toggle" data-light-toggle="${esc(l.name)}"
        ${l.enabled ? "checked" : ""} aria-label="Enable ${esc(l.name)} light">
    </div>`).join("");
  const handles = (S.job || S.clip) ? lights.filter((l) => l.enabled)
    .map((l) => {
      const pos = lightHandlePos(l);
      return `<div class="light-handle ${S.selectedLight === l.name ? "selected" : ""}"
        data-light-handle="${esc(l.name)}"
        style="left:${pos.x}%;top:${pos.y}%;background:${esc(l.color || "#fff")}"
        title="${esc(l.name)} light — drag to aim">${esc(l.name[0].toUpperCase())}</div>`;
    }).join("") : "";
  const noJobBanner = !S.job && S.clip
    ? "Source frame shown with the light rig. Relighting needs " +
      "generated passes — Generate this clip first; AMVFX never " +
      "fakes a relight on a raw clip."
    : "";
  const finishSliders = [
    ["exposure", "Exposure", 0, 3, 0.01],
    ["ambient_intensity", "Ambient", 0, 2, 0.01],
    ["contrast", "Contrast", 0, 2, 0.01],
    ["saturation", "Saturation", 0, 2, 0.01],
    ["rim_strength", "Rim strength", 0, 2, 0.01],
    ["shadow_strength", "Shadow", 0, 1, 0.01],
    ["glow_strength", "Glow", 0, 1, 0.01],
    ["vignette_strength", "Vignette", 0, 1, 0.01],
    ["grain_amount", "Grain", 0, 1, 0.01],
  ].map(([key, label, lo, hi, step]) => sliderRow(
    `relight-finish:${key}`, label, settings[key] ?? 0, lo, hi, step)).join("");
  const ambientInspector = S.selectedLight === "ambient" ? `
    <div class="panel-title">Ambient light</div>
    ${sliderRow("relight-finish:ambient_intensity", "Intensity",
      settings.ambient_intensity || 0, 0, 2, 0.01)}
    <div class="slider-row"><label>Colour</label>
      <input type="color" value="${esc(settings.ambient_color || "#888888")}"
        data-color="ambient:color">
      <input type="text" value="${esc(settings.ambient_color || "#888888")}"
        data-text="ambient:color" class="mono"></div>
    <p class="small muted">Ambient lifts the whole frame; the key/fill/
      rim/back cards aim the directional rig.</p>` : "";
  const inspector = S.inspectorCollapsed ? "" : `
  <aside class="inspector"><div class="inspector-scroll" data-scroll="rel-insp">
    ${ambientInspector}
    <div class="panel-title">${esc((light.name || "key"))} light</div>
    ${sliderRow("light:azimuth", "Azimuth", light.azimuth || 0, 0, 360, 1)}
    ${sliderRow("light:elevation", "Elevation", light.elevation || 0, -30, 90, 1)}
    ${sliderRow("light:intensity", "Intensity", light.intensity || 0, 0, 4, 0.01)}
    ${sliderRow("light:distance", "Distance", light.distance || 2, 0.5, 6, 0.05)}
    ${sliderRow("light:radius", "Softness", light.radius || 2, 0.1, 6, 0.05)}
    ${sliderRow("light:wrap", "Wrap", light.wrap || 0, 0, 1, 0.01)}
    <div class="slider-row"><label>Colour</label>
      <span style="display:flex;gap:6px;align-items:center">
        <input type="color" value="${esc(light.color || "#ffffff")}"
          data-color="light:color" style="flex:1">
        <button class="btn btn-sm" data-action="color-picker"
          data-target="light:color">Picker</button></span>
      <input type="text" value="${esc(light.color || "#ffffff")}"
        data-text="light:color" class="mono"></div>
    <div id="color-picker-slot"></div>
    <div class="gizmo-box" data-gizmo title="3D light rig (lazy three.js; 2D handles remain the control)">
      <div class="small faint" style="padding:10px">
        3D rig preview loads on demand — drag the handles on the image.</div>
    </div>
    <button class="btn btn-sm" data-action="load-gizmo">
      ${icon("box", "icon-sm")} Show 3D rig</button>
    <div class="group-head"><span class="panel-title">Finish</span></div>
    ${finishSliders}
    ${S.relightDerived.length ? `<div class="panel-title">Derived passes</div>
      <div class="note info">${S.relightDerived.map(esc).join("<br>")}</div>` : ""}
    ${S.relightWarnings.slice(0, 3).map((w) =>
      `<div class="note warn">${esc(w)}</div>`).join("")}
    <div class="panel-title">Preset</div>
    <div style="display:flex;gap:6px">
      <button class="btn btn-sm" data-action="save-custom-preset">
        ${icon("save", "icon-sm")} Save as preset</button>
      <button class="btn btn-sm" data-action="preset-thumbs"
        ${S.job ? "" : "disabled"} title="${S.job ? "" : "Load a job first"}">
        ${icon("image", "icon-sm")} Thumbnails on my clip</button>
    </div>
  </div></aside>`;
  const chain = `<div class="chain-strip" aria-label="Light rig chain">
    <div class="chain-bookend"><span class="bookend-label">Input</span>
      <span class="small muted">${S.job ? "Job passes" : "No job"}</span></div>
    ${icon("chevron-right", "chain-arrow")}
    <div class="chain-cards" data-rig-chain>
      ${lights.map((l) => `
      <div class="chain-card ${S.selectedLight === l.name ? "selected" : ""}
          ${l.enabled ? "" : "bypassed"}"
        data-action="select-light" data-light="${esc(l.name)}"
        role="button" tabindex="0">
        <span class="card-name">${esc(l.name[0].toUpperCase() + l.name.slice(1))}</span>
        <span class="card-sub">Az ${Math.round(l.azimuth || 0)}° ·
          ${Number(l.intensity || 0).toFixed(2)}×</span>
        <span class="card-tools">
          <span style="width:14px;height:14px;border-radius:50%;
            background:${esc(l.color || "#fff")};border:1px solid var(--border-strong)"></span>
          <span class="spacer"></span>
          <button class="icon-btn" data-light-toggle-btn="${esc(l.name)}"
            title="${l.enabled ? "Bypass" : "Enable"} ${esc(l.name)} light">
            ${icon(l.enabled ? "eye" : "eye-off", "icon-sm")}</button>
        </span>
      </div>`).join("")}
      <div class="chain-card ${S.selectedLight === "ambient" ? "selected" : ""}"
        data-action="select-light" data-light="ambient" role="button" tabindex="0">
        <span class="card-name">Ambient</span>
        <span class="card-sub">${Number(settings.ambient_intensity || 0).toFixed(2)}×</span>
        <span class="card-tools"><span style="width:14px;height:14px;
          border-radius:50%;background:${esc(settings.ambient_color || "#888")};
          border:1px solid var(--border-strong)"></span></span>
      </div>
    </div>
    ${icon("chevron-right", "chain-arrow")}
    <div class="chain-bookend"><span class="bookend-label">Output</span>
      <span class="small muted">Relit frames</span></div>
  </div>`;
  return `<div class="studio ${S.inspectorCollapsed ? "no-inspector" : ""}"
      style="flex:1;min-height:0">
    <aside class="rail">
      <div class="rail-tabs">
        <button class="rail-tab ${S.relightTab === "presets" ? "active" : ""}"
          data-action="relight-tab" data-tab="presets">Presets</button>
        <button class="rail-tab ${S.relightTab === "lights" ? "active" : ""}"
          data-action="relight-tab" data-tab="lights">Lights</button>
      </div>
      <div class="rail-scroll" data-scroll="rel-rail">
        ${S.relightTab === "presets"
          ? `<div class="row-list">${presetRows}${customRows}</div>`
          : `<div class="row-list">${lightRows}</div>
             <p class="small muted">Drag a light handle on the image —
               azimuth/elevation follow the pointer 1:1.</p>`}
      </div>
    </aside>
    <section class="centre">
      ${previewHtml({ imgPath: S.job ? (S.relightPreview || "") : "",
        bust: !!S.relightPreview, overlay: handles,
        banner: noJobBanner, bannerKind: "info",
        emptyTitle: "Relight needs a job's passes",
        emptyText: "Open a clip to see it here with the rig, then " +
          "Generate passes — or open a generated job folder." })}
      ${transportHtml()}
    </section>
    ${inspector}
  </div>${chain}`;
}
function sliderRow(id, label, value, lo, hi, step) {
  const v = Number(value) || 0;
  return `<div class="slider-row"><label title="${esc(label)}">${esc(label)}</label>
    <input type="range" min="${lo}" max="${hi}" step="${step}" value="${v}"
      data-slider="${esc(id)}" aria-label="${esc(label)}">
    <input type="number" min="${lo}" max="${hi}" step="${step}"
      value="${Number(v.toFixed(3))}" data-number="${esc(id)}"
      aria-label="${esc(label)} value"></div>`;
}

/* ========================= Stage ========================= */
const refreshStagePreview = debounce(async () => {
  const st = S.stage;
  if (!st.character || !st.plate) { st.preview = null; return; }
  const keyLight = ((S.relightSettings || {}).lights || [])
    .find((l) => l.name === "key") || {};
  const az = (keyLight.azimuth || 315) * Math.PI / 180;
  const el = (keyLight.elevation || 45) * Math.PI / 180;
  const body = {
    plate: st.plate, frame: S.frame,
    scale: st.scale, center_x: st.centerX, bottom_y: st.bottomY,
    shadow_opacity: st.shadowOpacity,
    shadow_softness: st.shadowSoftness,
    rim_strength: st.rimStrength,
    // Shadow follows the Relight rig's key light.
    light_position: [Math.sin(az) * Math.cos(el),
      Math.sin(el), Math.cos(az) * Math.cos(el)],
  };
  if (st.characterIsJob) body.job_dir = st.character;
  else body.character = st.character;
  try {
    const r = await api("POST", "/api/stage", body);
    st.preview = r.path;
    st.warnings = warnList(r.warnings);
    if (S.section === "stage") render();
  } catch (err) {
    st.warnings = [err.message];
    if (S.section === "stage") render();
  }
}, 260);

function viewStage() {
  const st = S.stage;
  const charLabel = st.character
    ? `${baseName(st.character)}${st.characterIsJob ? " (job)" : ""}`
    : "No character yet";
  const plateLabel = st.plate ? baseName(st.plate) : "No plate yet";
  let centre;
  if (st.preview) {
    centre = previewHtml({ imgPath: st.preview, bust: true,
      alt: "Stage composite" });
  } else if (st.character && !st.plate) {
    const img = st.characterIsJob ? sourceFramePath()
      : (S.clip && S.clip.path === st.character
          ? S.clip.framePath : st.character);
    centre = previewHtml({ imgPath: img, checker: true,
      banner: "Character on checkerboard — pick a plate to composite. " +
        "Stage saves a still composite (no sequence render).",
      bannerKind: "info" });
  } else if (st.plate && !st.character) {
    centre = previewHtml({ imgPath: st.plate,
      banner: "Plate shown full-frame — pick a character (clip or job).",
      bannerKind: "info" });
  } else {
    centre = previewHtml({
      emptyTitle: "Stage a character on a plate",
      emptyText: "Open a clip or job as the character, then pick a " +
        "background plate. The composite, shadow and rim update live; " +
        "saving writes a still PNG." });
  }
  const inspector = S.inspectorCollapsed ? "" : `
  <aside class="inspector"><div class="inspector-scroll" data-scroll="stage-insp">
    <div class="panel-title">Placement</div>
    ${sliderRow("stage:scale", "Scale", st.scale, 0.1, 3, 0.01)}
    ${sliderRow("stage:centerX", "Centre X", st.centerX, 0, 1, 0.005)}
    ${sliderRow("stage:bottomY", "Feet Y", st.bottomY, 0, 1.2, 0.005)}
    <div class="panel-title">Shadow &amp; rim</div>
    ${sliderRow("stage:shadowOpacity", "Shadow", st.shadowOpacity, 0, 1, 0.01)}
    ${sliderRow("stage:shadowSoftness", "Softness", st.shadowSoftness, 0, 40, 0.5)}
    ${sliderRow("stage:rimStrength", "Rim", st.rimStrength, 0, 2, 0.01)}
    <p class="small muted">Shadow direction follows the Relight rig's
      key light — aim it in Relight and the stage shadow follows.</p>
    ${st.warnings.slice(0, 3).map((w) =>
      `<div class="note warn">${esc(w)}</div>`).join("")}
    ${st.savedPath ? `<div class="note info">Saved still:
      <span class="mono">${esc(st.savedPath)}</span>
      <button class="btn btn-ghost btn-sm" data-action="open-path"
        data-path="${esc(st.savedPath)}">Open</button></div>` : ""}
  </div></aside>`;
  return `<div class="studio ${S.inspectorCollapsed ? "no-inspector" : ""}">
    <aside class="rail"><div class="rail-scroll" data-scroll="stage-rail">
      <div class="panel-title">Character</div>
      <div class="note">${esc(charLabel)}
        <div style="display:flex;gap:6px;margin-top:8px;flex-wrap:wrap">
          <button class="btn btn-sm" data-action="stage-character-clip">
            ${icon("film", "icon-sm")} Clip / image</button>
          <button class="btn btn-sm" data-action="stage-character-job">
            ${icon("folder-open", "icon-sm")} Job folder</button>
        </div></div>
      <div class="panel-title">Plate (background)</div>
      <div class="note">${esc(plateLabel)}
        <div style="margin-top:8px">
          <button class="btn btn-sm" data-action="stage-plate">
            ${icon("image", "icon-sm")} Pick plate image</button>
        </div></div>
      <p class="small muted">A job character uses its source + alpha +
        depth at the current frame. A clip character is staged as a
        still frame.</p>
    </div></aside>
    <section class="centre">${centre}${transportHtml()}</section>
    ${inspector}
  </div>`;
}
async function saveStage() {
  const st = S.stage;
  if (!bridge) { setStatus("Saving needs the desktop app.", "error"); return; }
  const out = await bridge.saveFile("amvfx-stage.png",
    [{ name: "PNG image", extensions: ["png"] }]);
  if (!out) return;
  const keyLight = ((S.relightSettings || {}).lights || [])
    .find((l) => l.name === "key") || {};
  const az = (keyLight.azimuth || 315) * Math.PI / 180;
  const el = (keyLight.elevation || 45) * Math.PI / 180;
  const body = { plate: st.plate, frame: S.frame, scale: st.scale,
    center_x: st.centerX, bottom_y: st.bottomY,
    shadow_opacity: st.shadowOpacity,
    shadow_softness: st.shadowSoftness,
    rim_strength: st.rimStrength, out,
    light_position: [Math.sin(az) * Math.cos(el), Math.sin(el),
      Math.cos(az) * Math.cos(el)] };
  if (st.characterIsJob) body.job_dir = st.character;
  else body.character = st.character;
  try {
    const r = await api("POST", "/api/stage", body);
    st.savedPath = r.path || out;
    st.preview = r.path || st.preview;
    setStatus(`Stage composite (still) saved to ${st.savedPath}`);
    render();
  } catch (err) { setStatus(err.message, "error"); }
}

/* ========================= Color ========================= */
function makeChainLayer(effectId) {
  const fx = effectById(effectId);
  const params = {};
  if (fx) {
    for (const [name, spec] of Object.entries(fx.params || {})) {
      params[name] = spec.default;
    }
  }
  return { uid: nextUid(), effect_id: effectId,
    name: fx ? fx.label : effectId, enabled: true, opacity: 1,
    blend: "normal", params, target: "frame", locked: false };
}
function pushChainUndo() {
  S.chainUndo.push(JSON.stringify(S.chain));
  if (S.chainUndo.length > 40) S.chainUndo.shift();
}
function addToChain(effectId, select) {
  pushChainUndo();
  const layer = makeChainLayer(effectId);
  S.chain.push(layer);
  if (select !== false) S.selectedChainUid = layer.uid;
  render();
  refreshColorPreview();
  return layer;
}
function starterChain() {
  // Works with no job loaded (R10): cards + inspector immediately;
  // preview applies to the clip frame or job frame when present.
  if (!S.effects) {
    setStatus(`Effects registry unavailable: ${S.effectsError || "not loaded"} ` +
      "— use Retry in the Tools tab.", "error");
    S.colorTab = "tools"; render();
    return;
  }
  pushChainUndo();
  S.colorSearch = ""; S.toolCategory = "All";
  const layers = STARTER_CHAIN.map((id) => makeChainLayer(id));
  S.chain = S.chain.concat(layers);
  S.selectedChainUid = layers[0].uid;
  setStatus("Starter chain added: Balance → Exposure → Bloom → " +
    "Vignette → Grain.");
  render();
  refreshColorPreview();
}
const refreshColorPreview = debounce(async () => {
  if (!S.chain.length) { S.colorPreview = null; return; }
  if (!S.job && !(S.clip && S.clip.framePath)) return;
  const token = ++refreshColorPreview.token;
  const body = { stack: S.chain, preview_width: 960,
    colour_mgmt: S.colourMgmt };
  if (S.job) { body.job_dir = S.job.dir; body.frame = S.frame; }
  else body.image = S.clip.framePath;
  try {
    const r = await api("POST", "/api/effects/apply", body);
    if (token !== refreshColorPreview.token) return;
    S.colorPreview = r.path;
    S.colorNotes = warnList(r.notes);
    S.colorScopes = r.scopes || null;
    if (S.section === "color") render();
  } catch (err) {
    if (token === refreshColorPreview.token) {
      S.colorNotes = [err.message];
      if (S.section === "color") render();
    }
  }
}, 280);
refreshColorPreview.token = 0;

function colorBrowserHtml() {
  const search = `<div class="search-box">${icon("search")}
    <input type="search" placeholder="Search ${S.colorTab}…"
      value="${esc(S.colorSearch)}" data-search="color"
      aria-label="Search ${S.colorTab}"></div>`;
  if (S.colorTab === "looks") {
    if (S.looksError) {
      return search + `<div class="note error">Looks failed to load:
        ${esc(S.looksError)}<div style="margin-top:8px">
        <button class="btn btn-sm" data-action="retry-registry">
          ${icon("refresh-cw", "icon-sm")} Retry</button></div></div>`;
    }
    const q = S.colorSearch.trim().toLowerCase();
    const presets = Object.keys((S.effects || {}).presets || {})
      .filter((n) => !q || n.toLowerCase().includes(q));
    const looks = S.looks.filter((l) =>
      !q || l.name.toLowerCase().includes(q));
    const total = Object.keys((S.effects || {}).presets || {}).length +
      S.looks.length;
    if (q && !presets.length && !looks.length) {
      return search + `<div class="note">No looks match
        “${esc(S.colorSearch)}” — hiding all ${total}.
        <div style="margin-top:8px"><button class="btn btn-sm"
          data-action="clear-color-search">Clear search</button></div></div>`;
    }
    const thumb = (name) => S.lookThumbs && S.lookThumbs[name]
      ? `<img src="${esc(fileUrl(S.lookThumbs[name]))}" alt="">` : "";
    return search + `
      <p class="small muted">${S.looks.length} looks ·
        ${presets.length} starter looks (tool stacks).
        ${S.job || S.clip
          ? `<button class="btn btn-ghost btn-sm" data-action="look-thumbs"
               ${S.lookThumbsBusy ? "disabled" : ""}>
               ${S.lookThumbsBusy ? "Rendering…" : "Preview on my frame"}</button>`
          : "Open a clip/job to preview looks on your frame."}</p>
      ${presets.length ? `<div class="panel-title">Starter looks (stacks)</div>
        <div class="look-grid">${presets.map((name) => `
          <button class="look-card" data-action="apply-stack-preset"
            data-preset="${esc(name)}">
            <span class="look-name">${esc(name)}</span>
            <div class="micro faint">${esc(((S.effects.preset_categories || {})[name]) || "Stack")}</div>
          </button>`).join("")}</div>` : ""}
      <div class="panel-title">Looks</div>
      <div class="look-grid">${looks.map((look) => `
        <button class="look-card" data-action="apply-look"
          data-look="${esc(look.name)}">
          ${thumb(look.name)}
          <span class="look-name">${esc(look.name)}</span>
          ${look.custom ? `<span class="badge accent">Custom</span>` : ""}
        </button>`).join("")}</div>`;
  }
  // Tools tab: 62 effects by category, populated by default (R10).
  if (!S.effects) {
    return search + `<div class="note error">Tools failed to load:
      ${esc(S.effectsError || "registry unavailable")}
      <div style="margin-top:8px"><button class="btn btn-sm"
        data-action="retry-registry">${icon("refresh-cw", "icon-sm")}
        Retry</button></div></div>`;
  }
  const q = S.colorSearch.trim().toLowerCase();
  const all = S.effects.effects || [];
  const cats = ["All"].concat(S.effects.categories || []);
  const shown = all.filter((fx) =>
    (S.toolCategory === "All" || fx.category === S.toolCategory) &&
    (!q || fx.label.toLowerCase().includes(q) ||
     fx.id.toLowerCase().includes(q)));
  const catSeg = `<div class="field"><select data-bind="tool-category"
      aria-label="Tool category">
    ${cats.map((c) => `<option ${S.toolCategory === c ? "selected" : ""}>
      ${esc(c)}</option>`).join("")}</select></div>`;
  if (!shown.length) {
    return search + catSeg + `<div class="note">No tools match
      “${esc(S.colorSearch)}” — hiding all ${all.length}.
      <div style="margin-top:8px"><button class="btn btn-sm"
        data-action="clear-color-search">Clear search</button></div></div>`;
  }
  return search + catSeg + `
    <p class="small muted">${shown.length} of ${all.length} tools —
      click to add to the chain.</p>
    <div class="row-list">${shown.map((fx) => `
      <div class="row" data-action="add-tool" data-effect="${esc(fx.id)}"
        role="button" tabindex="0">
        <div class="row-main">
          <div class="row-name">${esc(fx.label)}</div>
          <div class="row-desc">${esc(fx.category)} · ${esc(fx.stage)}</div>
        </div>
        ${(fx.needs || []).length
          ? `<span class="badge info" title="Needs pass: ${esc(fx.needs.join(", "))}">
               ${esc(fx.needs.join("+"))}</span>` : ""}
        ${icon("plus", "icon-sm")}
      </div>`).join("")}</div>`;
}
function chainInspectorHtml() {
  const layer = S.chain.find((l) => l.uid === S.selectedChainUid);
  if (!layer) {
    return `<div class="panel-title">Inspector</div>
      <p class="small muted">Select a chain card to edit its settings.
        ${S.chain.length ? "" :
          "Or start with Balance → Exposure → Bloom → Vignette → Grain."}</p>
      ${S.chain.length ? "" : `<button class="btn" data-action="starter-chain">
        ${icon("sparkles", "icon-sm")} Start with Balance → Exposure →
        Bloom → Vignette → Grain</button>`}`;
  }
  const fx = effectById(layer.effect_id);
  const groups = {};
  for (const [name, spec] of Object.entries((fx && fx.params) || {})) {
    const group = spec.group || "Settings";
    (groups[group] = groups[group] || []).push([name, spec]);
  }
  const paramHtml = Object.entries(groups).map(([group, params]) => `
    <div class="group-head"><span class="panel-title">${esc(group)}</span>
      <button class="btn btn-ghost btn-sm" data-action="reset-group"
        data-group="${esc(group)}">Reset</button></div>
    ${params.map(([name, spec]) => {
      const value = layer.params[name] ?? spec.default;
      if (spec.type === "bool") {
        return `<div class="slider-row"><label>${esc(name)}</label>
          <input type="checkbox" class="toggle" data-param-bool="${esc(name)}"
            ${value ? "checked" : ""} aria-label="${esc(name)}"><span></span></div>`;
      }
      if (spec.type === "colour" || spec.type === "color") {
        return `<div class="slider-row"><label>${esc(name)}</label>
          <input type="color" value="${esc(value || "#ffffff")}"
            data-param-color="${esc(name)}">
          <input type="text" value="${esc(value || "#ffffff")}"
            data-param-text="${esc(name)}" class="mono"></div>`;
      }
      if (spec.type === "choice" && Array.isArray(spec.choices)) {
        return `<div class="field"><label>${esc(name)}</label>
          <select data-param-choice="${esc(name)}">
            ${spec.choices.map((c) => `<option ${c === value ? "selected" : ""}>
              ${esc(c)}</option>`).join("")}</select></div>`;
      }
      if (typeof spec.min === "number" && typeof spec.max === "number") {
        return sliderRow(`param:${name}`, name, value,
          spec.min, spec.max, spec.step || 0.01);
      }
      return `<div class="field"><label>${esc(name)}</label>
        <input type="text" value="${esc(value)}"
          data-param-text="${esc(name)}"></div>`;
    }).join("")}`).join("");
  return `
    <div class="panel-title">${esc(layer.name)}</div>
    <p class="small muted mono">${esc(layer.effect_id)}
      ${fx && (fx.needs || []).length
        ? `· needs ${esc(fx.needs.join(", "))} pass` : ""}</p>
    ${sliderRow("chain:opacity", "Amount", layer.opacity ?? 1, 0, 1, 0.01)}
    <div class="field"><label>Blend</label>
      <select data-bind="chain-blend">
        ${((S.effects || {}).blend_modes || ["normal"]).map((b) =>
          `<option ${layer.blend === b ? "selected" : ""}>${esc(b)}</option>`).join("")}
      </select></div>
    <div class="field"><label>Target</label>
      <select data-bind="chain-target">
        ${((S.effects || {}).targets || ["frame"]).map((t) =>
          `<option ${layer.target === t ? "selected" : ""}>${esc(t)}</option>`).join("")}
      </select></div>
    ${paramHtml}
    <div class="panel-title">Scopes</div>
    <canvas class="scope-canvas" data-scope="histogram" width="280" height="110"></canvas>
    <p class="micro faint">Histogram of the graded preview frame.</p>
    ${S.colorNotes.slice(0, 4).map((n) =>
      `<div class="note info">${esc(n)}</div>`).join("")}`;
}
function viewColor() {
  const inspector = S.inspectorCollapsed ? "" : `
  <aside class="inspector"><div class="inspector-scroll" data-scroll="color-insp">
    ${chainInspectorHtml()}
  </div></aside>`;
  const chainCards = S.chain.map((layer) => `
    <div class="chain-card ${S.selectedChainUid === layer.uid ? "selected" : ""}
        ${layer.enabled ? "" : "bypassed"}"
      data-action="select-chain" data-uid="${layer.uid}"
      data-chain-uid="${layer.uid}" role="button" tabindex="0">
      <span class="card-name">${esc(layer.name)}</span>
      <span class="card-sub">${esc(layer.effect_id)} ·
        ${Math.round((layer.opacity ?? 1) * 100)}%</span>
      <span class="card-tools">
        <button class="icon-btn" data-chain-bypass="${layer.uid}"
          title="${layer.enabled ? "Bypass" : "Enable"} ${esc(layer.name)}">
          ${icon(layer.enabled ? "eye" : "eye-off", "icon-sm")}</button>
        <span class="spacer"></span>
        <button class="icon-btn" data-chain-remove="${layer.uid}"
          title="Remove ${esc(layer.name)}">${icon("trash-2", "icon-sm")}</button>
      </span>
    </div>`).join("");
  const chain = `<div class="chain-strip" aria-label="Color tool chain">
    <div class="chain-bookend"><span class="bookend-label">Input</span>
      <select data-bind="colour-input" aria-label="Input colour space">
        ${["srgb", "linear", "rec709"].map((v) =>
          `<option value="${v}" ${S.colourMgmt.input === v ? "selected" : ""}>
            ${v === "srgb" ? "sRGB" : v === "rec709" ? "Rec.709" : "Linear"}</option>`).join("")}
      </select></div>
    ${icon("chevron-right", "chain-arrow")}
    <div class="chain-cards" data-chain-cards>
      ${chainCards}
      ${S.chain.length ? "" : `<button class="chain-add"
          data-action="starter-chain">${icon("sparkles")}
          <span>Start with Balance →<br>Exposure → Bloom →<br>
          Vignette → Grain</span></button>`}
      <button class="chain-add" data-action="add-tool-focus">
        ${icon("plus")}<span>Add tool</span></button>
    </div>
    ${icon("chevron-right", "chain-arrow")}
    <div class="chain-bookend"><span class="bookend-label">Output</span>
      <select data-bind="colour-output" aria-label="Output colour space">
        ${["srgb", "linear", "rec709"].map((v) =>
          `<option value="${v}" ${S.colourMgmt.output === v ? "selected" : ""}>
            ${v === "srgb" ? "sRGB" : v === "rec709" ? "Rec.709" : "Linear"}</option>`).join("")}
      </select></div>
  </div>`;
  const banner = !S.job && S.clip && S.chain.length
    ? "Grading the clip frame — pass-aware tools note what they " +
      "derive. Generate passes for the full grade + render."
    : (!S.job && !S.clip && S.chain.length
      ? "Chain built. Open a clip or job to see it graded."
      : "");
  return `<div class="studio ${S.inspectorCollapsed ? "no-inspector" : ""}"
      style="flex:1;min-height:0">
    <aside class="rail">
      <div class="rail-tabs">
        <button class="rail-tab ${S.colorTab === "looks" ? "active" : ""}"
          data-action="color-tab" data-tab="looks">Looks</button>
        <button class="rail-tab ${S.colorTab === "tools" ? "active" : ""}"
          data-action="color-tab" data-tab="tools">Tools</button>
      </div>
      <div class="rail-scroll" data-scroll="color-rail">
        ${colorBrowserHtml()}
      </div>
    </aside>
    <section class="centre">
      ${previewHtml({ imgPath: S.colorBefore ? "" : (S.colorPreview || ""),
        bust: !!S.colorPreview, banner, bannerKind: "info",
        emptyTitle: "Grade your frame",
        emptyText: "Looks and tools on the left work before any job " +
          "exists. Open a clip or job and the grade previews on it." })}
      <div class="transport">
        <button class="btn btn-ghost btn-sm" data-action="before-toggle"
          title="Hold \\ or click to compare">
          ${icon("eye", "icon-sm")} ${S.colorBefore ? "After" : "Before"}</button>
        <span class="small muted">${S.chain.length} tool(s) in chain ·
          drag cards to reorder · Delete removes · Ctrl+Z undoes</span>
        <span style="flex:1"></span>
        <button class="btn btn-ghost btn-sm" data-action="save-stack"
          ${S.job && S.chain.length ? "" : "disabled"}
          title="${S.job ? "Save chain into the job" : "Load a job to save into it"}">
          ${icon("save", "icon-sm")} Save to job</button>
        <button class="btn btn-ghost btn-sm" data-action="load-stack"
          ${S.job ? "" : "disabled"}>Load from job</button>
      </div>
      ${transportHtml()}
    </section>
    ${inspector}
  </div>${chain}`;
}

/* ========================= Timeline ========================= */
async function ensureTimeline() {
  if (S.timeline.doc || !S.job) { render(); return; }
  try {
    const r = await api("POST", "/api/timeline/build",
      { job_dir: S.job.dir,
        settings: S.relightSettings || undefined });
    S.timeline.doc = r.timeline;
    S.timeline.frame = 0; S.frame = 0;
    S.timeline.selectedLayerId =
      (r.timeline.layers[r.timeline.layers.length - 1] || {}).id || null;
    validateTimeline();
    fetchWaveform();
    render();
    refreshTimelineFrame();
  } catch (err) {
    setStatus(`Timeline build: ${err.message}`, "error");
    render();
  }
}
const validateTimeline = debounce(async () => {
  if (!S.timeline.doc) return;
  try {
    S.timeline.validation = await api("POST", "/api/timeline/validate",
      { timeline: S.timeline.doc });
    if (S.section === "timeline") render();
  } catch (err) { /* validation is advisory in the inspector */ }
}, 300);
async function fetchWaveform() {
  try {
    const body = S.job ? { job_dir: S.job.dir, buckets: 360 }
      : { path: S.clip ? S.clip.path : "", buckets: 360 };
    S.timeline.waveform = await api("POST", "/api/audio/waveform", body);
  } catch (err) {
    S.timeline.waveform = { has_audio: false, note: err.message,
      min: [], max: [] };
  }
  if (S.section === "timeline") render();
}
const refreshTimelineFrame = debounce(async () => {
  if (!S.timeline.doc) return;
  const token = ++refreshTimelineFrame.token;
  try {
    const r = await api("POST", "/api/timeline/frame", {
      timeline: S.timeline.doc, frame: S.timeline.frame,
      preview_width: 960 });
    if (token !== refreshTimelineFrame.token) return;
    S.timeline.preview = r.path;
    S.timeline.warnings = warnList(r.warnings);
    if (S.section === "timeline") {
      const img = $("[data-timeline-img]");
      if (img) img.src = fileUrl(r.path, true);
      else render();
    }
  } catch (err) {
    if (token === refreshTimelineFrame.token) {
      S.timeline.warnings = [err.message];
      if (S.section === "timeline") render();
    }
  }
}, 180);
refreshTimelineFrame.token = 0;

function timelineLayersDisplay() {
  // Top layer = top row (display only; engine order is bottom→top).
  return (S.timeline.doc.layers || []).slice().reverse();
}
function viewTimeline() {
  const tl = S.timeline.doc;
  if (!tl) {
    return `<div class="studio no-inspector">
      <aside class="rail"><div class="rail-scroll">
        <div class="panel-title">Timeline</div>
        <p class="small muted">${S.job
          ? "Building the timeline from your job…"
          : "A timeline is built from a generated job: pass guides, " +
            "source, relight and effect layers, plus an audio " +
            "reference lane."}</p>
        <button class="btn" data-action="open-job">
          ${icon("folder-open", "icon-sm")} Open job folder</button>
        <div class="panel-title">Saved timelines</div>
        <div data-saved-timelines><p class="small muted">Loading…</p></div>
      </div></aside>
      <section class="centre">${previewHtml({
        emptyTitle: "Timeline — its own section",
        emptyText: "Preview on top, layer lanes below, playhead " +
          "coupled to the composite frame. No lane strips inside " +
          "the other studios." })}</section>
    </div>`;
  }
  const total = Math.max(1, tl.frames || frameCount());
  const pxPerFrame = 6;
  const trackWidth = Math.max(600, total * pxPerFrame);
  const playheadLeft = 260 + (S.timeline.frame / total) * trackWidth;
  const ticks = [];
  const tickEvery = total > 240 ? 48 : total > 96 ? 24 : 12;
  for (let f = 0; f < total; f += tickEvery) {
    ticks.push(`<span class="ruler-tick"
      style="left:${(f / total) * trackWidth}px">${f + 1}</span>`);
  }
  const cuts = (tl.scene_cuts || []).map((f) =>
    `<span class="ruler-tick" title="Scene cut"
      style="left:${(f / total) * trackWidth}px;color:var(--warn);
      border-left-color:var(--warn)">✂</span>`).join("");
  const laneHtml = timelineLayersDisplay().map((layer) => {
    const start = layer.start_frame || 0;
    const dur = layer.duration_frames || total;
    const left = (start / total) * trackWidth;
    const width = Math.max(24, (dur / total) * trackWidth);
    return `<div class="lane ${layer.guide ? "guide" : ""}
        ${S.timeline.selectedLayerId === layer.id ? "selected" : ""}"
      data-lane="${esc(layer.id)}">
      <div class="lane-controls">
        <button class="icon-btn" data-layer-eye="${esc(layer.id)}"
          title="${layer.enabled === false ? "Show" : "Hide"} layer">
          ${icon(layer.enabled === false ? "eye-off" : "eye", "icon-sm")}</button>
        <button class="icon-btn" data-layer-lock="${esc(layer.id)}"
          title="${layer.locked ? "Unlock" : "Lock"} layer">
          ${icon(layer.locked ? "lock" : "lock-open", "icon-sm")}</button>
        <span class="lane-name" title="${esc(layer.name || layer.id)}">
          ${esc(layer.name || layer.id)}</span>
        <span class="badge">${esc(layer.kind)}${layer.guide ? " guide" : ""}</span>
      </div>
      <div class="lane-track" style="width:${trackWidth}px;flex:0 0 ${trackWidth}px">
        <div class="lane-bar" data-layer-bar="${esc(layer.id)}"
          style="left:${left}px;width:${width}px">
          ${esc(layer.pass || layer.kind)} · ${dur}f</div>
      </div>
    </div>`;
  }).join("");
  const wf = S.timeline.waveform;
  const audioLane = `<div class="lane">
    <div class="lane-controls">
      ${icon("zap", "icon-sm")}
      <span class="lane-name">Audio — reference, renders silent</span>
    </div>
    <div class="lane-track" style="width:${trackWidth}px;flex:0 0 ${trackWidth}px">
      <div class="lane-bar audio" style="left:0;width:${trackWidth}px">
        <canvas data-waveform width="${trackWidth}" height="28"></canvas>
        <span style="position:relative">${wf && wf.has_audio
          ? "" : esc((wf && wf.note) || "No audio measured yet")}</span>
      </div>
    </div>
  </div>`;
  const selected = (tl.layers || [])
    .find((l) => l.id === S.timeline.selectedLayerId);
  const validation = S.timeline.validation;
  const inspector = `
  <aside class="inspector"><div class="inspector-scroll" data-scroll="tl-insp">
    <div class="panel-title">Layer</div>
    ${selected ? `
      <div class="kv"><span class="k">Name</span>
        <span class="v">${esc(selected.name || selected.id)}</span></div>
      <div class="kv"><span class="k">Kind</span>
        <span class="v">${esc(selected.kind)}${selected.guide
          ? " (guide — never renders)" : ""}</span></div>
      ${sliderRow("layer:opacity", "Opacity", selected.opacity ?? 100,
        0, 100, 1)}
      <div class="field"><label>Blend</label>
        <select data-bind="layer-blend">
          ${["normal", "multiply", "screen", "overlay", "add",
             "soft_light", "hard_light"].map((b) =>
            `<option ${selected.blend === b ? "selected" : ""}>${b}</option>`).join("")}
        </select></div>
      ${sliderRow("layer:start", "Start frame",
        selected.start_frame || 0, 0, Math.max(0, total - 1), 1)}
      ${sliderRow("layer:duration", "Duration",
        selected.duration_frames || total, 1, total, 1)}
      <div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:8px">
        <button class="btn btn-sm" data-action="layer-split">
          ${icon("scissors", "icon-sm")} Split at playhead</button>
        <button class="btn btn-sm" data-action="layer-duplicate">
          ${icon("copy", "icon-sm")} Duplicate</button>
        <button class="btn btn-sm btn-danger" data-action="layer-delete">
          ${icon("trash-2", "icon-sm")} Delete</button>
      </div>`
    : `<p class="small muted">Select a layer lane.</p>`}
    <div class="panel-title">Add layer</div>
    <div style="display:flex;gap:6px;flex-wrap:wrap">
      <button class="btn btn-sm" data-action="layer-add-pass">Pass layer</button>
      <button class="btn btn-sm" data-action="layer-add-adjustment">
        Adjustment</button>
      <button class="btn btn-sm" data-action="layer-add-clip">
        From clip…</button>
    </div>
    <div class="panel-title">Timeline</div>
    <div class="kv"><span class="k">Frames</span>
      <span class="v">${total} @ ${tl.fps || currentFps()} fps</span></div>
    <div class="kv"><span class="k">Size</span>
      <span class="v">${tl.width || "—"}×${tl.height || "—"}</span></div>
    ${(tl.missing || []).map((m) => `<div class="note warn">
      Missing ${esc(m.pass)}: ${esc(m.reason || "")}</div>`).join("")}
    ${validation && !validation.ok
      ? (validation.errors || []).map((e) =>
          `<div class="note error">${esc(e)}</div>`).join("") : ""}
    ${S.timeline.warnings.slice(0, 3).map((w) =>
      `<div class="note info">${esc(w)}</div>`).join("")}
    <div style="display:flex;gap:6px;flex-wrap:wrap">
      <button class="btn btn-sm" data-action="timeline-save">
        ${icon("save", "icon-sm")} Save to library</button>
      <button class="btn btn-sm" data-action="timeline-rebuild">
        ${icon("refresh-cw", "icon-sm")} Rebuild from job</button>
    </div>
    <div data-saved-timelines></div>
  </div></aside>`;
  return `<div style="flex:1;min-height:0;display:grid;
      grid-template-columns:minmax(0,1fr) var(--rail-right)">
    <div class="timeline-wrap">
      <div class="timeline-preview">
        <div class="preview-wrap" style="padding:12px">
          <div class="preview-stage">
            <img class="preview-media" data-timeline-img
              src="${esc(fileUrl(S.timeline.preview || sourceFramePath(),
                !!S.timeline.preview))}"
              alt="Timeline composite at playhead">
          </div>
          ${progressOverlayHtml()}
        </div>
        ${transportHtml()}
      </div>
      <div class="lanes" data-lanes>
        <div class="lane-grid" style="width:${260 + trackWidth}px">
          <div class="ruler">
            <div class="ruler-controls">
              <span class="small muted">${esc(tl.name || "Timeline")}</span>
              <span class="badge">${(tl.layers || []).length} layers</span>
            </div>
            <div class="ruler-track" data-ruler
              style="width:${trackWidth}px;flex:0 0 ${trackWidth}px">
              ${ticks.join("")}${cuts}</div>
          </div>
          ${laneHtml}
          ${audioLane}
          <div class="playhead" data-playhead
            style="left:${playheadLeft}px"></div>
        </div>
      </div>
    </div>
    ${inspector}
  </div>`;
}
async function loadSavedTimelines() {
  try {
    const r = await api("GET", "/api/timelines");
    S.timeline.savedList = r.timelines || [];
    const html = S.timeline.savedList.length
      ? `<div class="panel-title">Saved timelines</div>
         <div class="row-list">${S.timeline.savedList.map((t) => `
          <div class="row" data-action="timeline-load"
            data-id="${esc(t.id)}" role="button" tabindex="0">
            <div class="row-main">
              <div class="row-name">${esc(t.name || t.id)}</div>
              <div class="row-desc">${esc(t.frames || "")} frames ·
                ${esc(baseName(t.job_dir || ""))}</div>
            </div>${icon("chevron-right", "icon-sm")}
          </div>`).join("")}</div>`
      : `<p class="small muted">No saved timelines yet.</p>`;
    $$("[data-saved-timelines]").forEach((el) => { el.innerHTML = html; });
  } catch (err) {
    $$("[data-saved-timelines]").forEach((el) => {
      el.innerHTML = `<p class="small muted">${esc(err.message)}</p>`;
    });
  }
}

/* ========================= Export ========================= */
function viewExport() {
  const ex = S.exportState;
  const groupRows = PIECE_GROUPS.map(([id, label, desc]) => `
    <label class="row" style="cursor:pointer">
      <input type="checkbox" class="check" data-piece-group="${id}"
        ${ex.groups.has(id) ? "checked" : ""}>
      <span class="row-main">
        <span class="row-name" style="display:block">${label}</span>
        <span class="row-desc" style="display:block">${desc}</span>
      </span>
    </label>`).join("");
  const result = ex.result;
  return `<div class="studio">
    <aside class="rail"><div class="rail-scroll" data-scroll="exp-rail">
      <div class="panel-title">Export pieces</div>
      <div class="row-list">${groupRows}</div>
      <p class="small muted">Pieces are silent — timeline audio is a
        reference lane only and is never rendered into pieces.</p>
      <div class="panel-title">Send to host</div>
      <div style="display:flex;flex-direction:column;gap:6px">
        <button class="btn" data-action="transfer-ae" ${S.job ? "" : "disabled"}>
          After Effects (timeline)</button>
        <button class="btn" data-action="layouts" ${S.job ? "" : "disabled"}>
          Fusion / Nuke layouts</button>
        <button class="btn" data-action="transfer-file" data-host="blender"
          ${S.job ? "" : "disabled"}>Blender file hand-off</button>
        <button class="btn" data-action="transfer-file" data-host="davinci"
          ${S.job ? "" : "disabled"}>DaVinci file hand-off</button>
      </div>
      <p class="small muted">File hand-offs write timeline + layout
        files; they never claim to have sent anything into the host.</p>
    </div></aside>
    <section class="centre">
      <div class="preview-wrap" style="place-items:start center;overflow-y:auto">
        <div style="width:min(640px,100%);padding:8px 0">
          <h2 style="margin:0 0 8px">Export pieces</h2>
          <p class="muted">${S.job
            ? `From job <strong>${esc(S.job.info.name)}</strong> — ` +
              `${ex.groups.size} group(s) selected. Cancel leaves any ` +
              "previous export intact (staged publish)."
            : "Load a generated job first — pieces come from its timeline."}</p>
          ${result ? `<div class="note info">
            Exported to <span class="mono">${esc(result.out_dir || "")}</span>
            <div class="small">${(result.pieces || []).length} piece(s) ·
              ${(result.skipped || []).length} skipped</div>
            ${(result.warnings || []).slice(0, 3).map((w) =>
              `<div class="small">${esc(w)}</div>`).join("")}
            <button class="btn btn-ghost btn-sm" data-action="open-path"
              data-path="${esc(result.out_dir || "")}">Open folder</button>
          </div>` : ""}
          ${progressOverlayHtml()}
        </div>
      </div>
    </section>
    <aside class="inspector"><div class="inspector-scroll" data-scroll="exp-insp">
      <div class="panel-title">Format</div>
      <div class="field"><label>Output mode (exclusive)</label>
        <div class="seg" data-seg="export-mode">
          <button data-value="sequence"
            class="${ex.mode === "sequence" ? "active" : ""}">Sequence</button>
          <button data-value="video"
            class="${ex.mode === "video" ? "active" : ""}">Video</button>
        </div></div>
      ${ex.mode === "video" ? `
      <div class="field"><label>Container</label>
        <select data-bind="export-container">
          ${["mp4", "mov", "mkv", "webm"].map((v) =>
            `<option ${ex.container === v ? "selected" : ""}>${v}</option>`).join("")}
        </select></div>
      <div class="field"><label>Codec</label>
        <select data-bind="export-codec">
          ${["h264", "h265", "prores", "vp9"].map((v) =>
            `<option ${ex.codec === v ? "selected" : ""}>${v}</option>`).join("")}
        </select></div>` : ""}
      <div class="field"><label>Destination folder</label>
        <div style="display:flex;gap:6px">
          <input type="text" value="${esc(ex.dest)}"
            placeholder="Default: beside the job (_pieces)"
            data-text="export-dest">
          <button class="btn btn-sm" data-action="export-dest-pick">
            Browse</button>
        </div></div>
      <p class="small muted">The destination must be outside the job
        folder so passes are never overwritten.</p>
    </div></aside>
  </div>`;
}
async function doExportPieces() {
  if (!S.timeline.doc) {
    if (!S.job) { setStatus("Load a job first.", "error"); return; }
    await ensureTimeline();
    if (!S.timeline.doc) return;
  }
  const ex = S.exportState;
  const body = { timeline: S.timeline.doc,
    groups: Array.from(ex.groups), output_mode: ex.mode,
    video_container: ex.container, video_codec: ex.codec };
  if (ex.dest) body.out_dir = ex.dest;
  await startJob("export-pieces", body, "Export pieces", (result) => {
    S.exportState.result = result;
    setStatus(`Pieces exported to ${result.out_dir || "destination"}.`);
    render();
  });
}

/* ========================= Library ========================= */
const LIBRARY_CATS = [
  ["looks", "Looks", "palette"],
  ["presets", "Relight presets", "lightbulb"],
  ["timelines", "Timelines", "clapperboard"],
  ["history", "History", "history"],
  ["models", "Models", "cpu"],
  ["stills", "Gallery stills", "image"],
];
async function loadLibraryCat() {
  const cat = S.library.cat;
  try {
    if (cat === "timelines") {
      const r = await api("GET", "/api/timelines");
      S.library.timelines = r.timelines || [];
    } else if (cat === "stills") {
      const r = await api("GET", "/api/gallery/stills");
      S.library.stills = r.stills || [];
    } else if (cat === "models" || cat === "history") {
      await loadStatus();
    }
  } catch (err) {
    setStatus(err.message, "error");
  }
  if (S.section === "library") render();
}
function viewLibrary() {
  const cat = S.library.cat;
  let centre = "";
  if (cat === "looks") {
    centre = `<p class="muted">${S.looks.length} looks. Clicking one
      applies it in Color on your current frame.</p>
      <div class="look-grid" style="grid-template-columns:repeat(auto-fill,minmax(170px,1fr))">
      ${S.looks.map((look) => `<button class="look-card"
          data-action="apply-look" data-look="${esc(look.name)}">
          <span class="look-name">${esc(look.name)}</span>
          ${look.custom ? `<span class="badge accent">Custom</span>` : ""}
        </button>`).join("")}</div>`;
  } else if (cat === "presets") {
    centre = `<div class="row-list">
      ${S.presets.map((p) => `<div class="row" data-action="relight-preset"
          data-preset="${esc(p.id)}" role="button" tabindex="0">
          <div class="row-main"><div class="row-name">${esc(p.label)}</div>
          <div class="row-desc">${esc(p.description || "")}</div></div>
          <span class="badge">${esc(p.category || "")}</span></div>`).join("")}
      ${Object.keys(S.customPresets).map((name) => `
        <div class="row" data-action="relight-custom"
          data-preset="${esc(name)}" role="button" tabindex="0">
          <div class="row-main"><div class="row-name">${esc(name)}</div>
          <div class="row-desc">Your saved preset</div></div>
          <span class="badge accent">Custom</span></div>`).join("")}
      </div>`;
  } else if (cat === "timelines") {
    const list = S.library.timelines;
    centre = list == null ? `<p class="muted">Loading…</p>`
      : list.length ? `<div class="row-list">${list.map((t) => `
        <div class="row" data-action="timeline-load" data-id="${esc(t.id)}"
          role="button" tabindex="0">
          <div class="row-main"><div class="row-name">${esc(t.name || t.id)}</div>
          <div class="row-desc">${esc(t.frames || "")} frames ·
            ${esc(baseName(t.job_dir || ""))}</div></div>
          <button class="icon-btn" data-timeline-delete="${esc(t.id)}"
            title="Delete saved timeline">${icon("trash-2", "icon-sm")}</button>
        </div>`).join("")}</div>`
      : `<p class="muted">No saved timelines yet — build one in
          Timeline and save it here.</p>`;
  } else if (cat === "history") {
    centre = S.history.length ? `<div class="row-list">
      ${S.history.map((h) => `<div class="row" data-action="open-history"
          data-job="${esc(h.job_dir || h.out || "")}" role="button" tabindex="0">
          <div class="row-main">
            <div class="row-name">${esc(baseName(h.job_dir || h.out || ""))}</div>
            <div class="row-desc">${esc(h.status || "")}
              ${h.output_exists === false ? "· output missing" : ""}
              ${h.missing_passes && h.missing_passes.length
                ? `· missing ${esc(h.missing_passes.join(", "))}` : ""}</div>
          </div>${icon("chevron-right", "icon-sm")}</div>`).join("")}
      </div>
      <button class="btn btn-sm" data-action="history-clear">
        Clear history</button>`
      : `<p class="muted">No generated jobs yet.</p>`;
  } else if (cat === "models") {
    const profiles = (S.status && S.status.model_profiles) || {};
    centre = `${Object.entries(profiles).map(([name, p]) => `
      <div class="note ${p.ready ? "info" : "warn"}">
        <strong>${esc(name)}</strong> profile —
        ${p.ready ? "ready" : `missing ${(p.missing || []).join(", ") || "models"}`}
        (${(p.installed || []).length}/${p.total || "?"} installed)
        ${p.ready ? "" : `<button class="btn btn-sm"
          data-action="install-profile" data-profile="${esc(name)}">
          Install ${esc(name)} models</button>`}
      </div>`).join("")}
      <div class="row-list">${S.models.map((m) => `
        <div class="row">
          <div class="row-main">
            <div class="row-name">${esc(m.name || m.id)}</div>
            <div class="row-desc">${esc(m.pass || "")} ·
              ${esc(m.license || "")} · ${esc(m.profile || "")}</div>
          </div>
          <span class="badge ${m.installed ? "ok" : "warn"}">
            ${m.installed ? "Installed" : "Not installed"}</span>
        </div>`).join("")}</div>`;
  } else if (cat === "stills") {
    const stills = S.library.stills;
    centre = stills == null ? `<p class="muted">Loading…</p>`
      : stills.length ? `<div class="look-grid"
          style="grid-template-columns:repeat(auto-fill,minmax(190px,1fr))">
          ${stills.map((s) => `<div class="look-card">
            ${s.path ? `<img src="${esc(fileUrl(s.path))}" alt="">` : ""}
            <span class="look-name">${esc(s.name || s.id || "Still")}</span>
          </div>`).join("")}</div>`
      : `<p class="muted">No gallery stills yet.</p>`;
  }
  return `<div class="studio wide-centre">
    <aside class="rail"><div class="rail-scroll" data-scroll="lib-rail">
      <div class="panel-title">Library</div>
      <div class="row-list">${LIBRARY_CATS.map(([id, label, ic]) => `
        <div class="row ${cat === id ? "selected" : ""}"
          data-action="library-cat" data-cat="${id}" role="button" tabindex="0">
          ${icon(ic)}<div class="row-main">
            <div class="row-name">${label}</div></div>
        </div>`).join("")}</div>
    </div></aside>
    <section class="centre">
      <div style="flex:1;overflow-y:auto;padding:var(--sp-5)" data-scroll="lib-centre">
        <h2 style="margin-top:0">${esc(
          LIBRARY_CATS.find(([id]) => id === cat)[1])}</h2>
        ${centre}
      </div>
    </section>
  </div>`;
}

/* ========================= System ========================= */
const SYSTEM_CATS = [
  ["hosts", "Hosts & extensions", "monitor"],
  ["updates", "Updates", "download"],
  ["check", "System check", "circle-check"],
  ["settings", "Settings", "sliders-horizontal"],
  ["workspace", "Workspace", "hard-drive"],
  ["ffmpeg", "FFmpeg", "film"],
  ["passtools", "Pass tools", "shapes"],
  ["diagnostics", "Diagnostics", "info"],
  ["shortcuts", "Shortcuts", "zap"],
];
async function loadSystemCat() {
  const cat = S.system.cat;
  S.system.busy = cat;
  try {
    if (cat === "updates" && !S.system.update) {
      S.system.update = await api("GET", "/api/update/check");
    } else if (cat === "check" && !S.system.check) {
      S.system.check = await api("GET", "/api/system-check");
    } else if (cat === "workspace" && !S.system.workspace) {
      S.system.workspace = await api("GET", "/api/workspace-report");
    } else if (cat === "ffmpeg" && !S.system.ffmpeg) {
      S.system.ffmpeg = await api("GET", "/api/ffmpeg/status");
    } else if (cat === "hosts" && !S.system.hosts) {
      S.system.hosts = await api("GET", "/api/hosts");
    } else if (cat === "passtools" && !S.system.passTools) {
      const r = await api("GET", "/api/pass-tools");
      S.system.passTools = r.tools || [];
    } else if (cat === "diagnostics" && !S.system.changelog) {
      S.system.changelog = await api("GET", "/api/changelog");
    }
  } catch (err) {
    setStatus(err.message, "error");
  }
  S.system.busy = "";
  if (S.section === "system") render();
}
function viewSystem() {
  const cat = S.system.cat;
  const st = S.status || {};
  let centre = "";
  if (cat === "hosts") {
    const hosts = S.system.hosts;
    centre = `
      ${hosts ? `<div class="note">${esc(hosts.reason ||
        `Chosen host: ${hosts.chosen || "none detected"}`)}</div>` : ""}
      <div class="row-list">${S.extensions.map((e) => `
        <div class="row">
          <div class="row-main">
            <div class="row-name">${esc(e.name)}</div>
            <div class="row-desc">${esc(e.host)} · v${esc(e.version)} ·
              ${e.present ? "installed" : "not found"} ·
              ${esc(e.description || "")}</div>
          </div>
          <input type="checkbox" class="toggle" data-extension-toggle="${esc(e.id)}"
            ${e.enabled ? "checked" : ""}
            aria-label="Enable ${esc(e.name)}">
        </div>`).join("")}</div>
      <div style="display:flex;gap:6px;margin-top:12px">
        <button class="btn" data-action="extensions-sync">
          ${icon("refresh-cw", "icon-sm")} Sync extensions to hosts</button>
      </div>
      ${S.extensionSync.length ? `<div class="panel-title">Sync state</div>
        ${S.extensionSync.map((r) => `<div class="kv">
          <span class="k">${esc(r.name || r.id || r.host || "")}</span>
          <span class="v">${esc(r.status || (r.synced ? "synced" : ""))}</span>
        </div>`).join("")}` : ""}`;
  } else if (cat === "updates") {
    const u = S.system.update;
    centre = !u ? `<p class="muted">Checking for updates…</p>` : `
      <div class="kv"><span class="k">Current</span>
        <span class="v">v${esc(u.current || S.version)}</span></div>
      <div class="kv"><span class="k">Latest</span>
        <span class="v">${u.latest ? `v${esc(u.latest)}` : "—"}</span></div>
      ${u.error ? `<div class="note warn">${esc(u.error)}</div>` : ""}
      ${u.apply_blocked ? `<div class="note warn">${esc(u.apply_blocked)}</div>` : ""}
      <p class="muted">${u.update_available
        ? "An update is available. Applying preserves your settings, " +
          "presets and models."
        : "AMVFX is up to date."}</p>
      <div style="display:flex;gap:6px">
        <button class="btn" data-action="update-check">Check again</button>
        ${u.update_available && !u.apply_blocked
          ? `<button class="btn btn-primary" data-action="update-apply">
               Update now</button>` : ""}
      </div>`;
  } else if (cat === "check") {
    const check = S.system.check;
    const rows = (check && (check.rows || check.checks)) || [];
    centre = !check ? `<p class="muted">Running system check…</p>`
      : rows.length ? rows.map((r) => `
        <div class="row">
          <span class="badge ${r.status === "ok" ? "ok"
            : r.status === "warn" ? "warn" : "accent"}">${esc(r.status)}</span>
          <div class="row-main"><div class="row-name">${esc(r.name)}</div>
          <div class="row-desc">${esc(r.detail || "")}
            ${r.fix ? `— ${esc(r.fix)}` : ""}</div></div>
        </div>`).join("")
      : `<div class="note info">Extension sync rows:
          ${(check.extension_sync || []).length}. See Hosts &amp;
          extensions for per-host state.</div>
         <button class="btn" data-action="system-recheck">Re-run check</button>`;
  } else if (cat === "settings") {
    const s = S.settings;
    centre = `
      <div class="field"><label>Default profile</label>
        <div class="seg" data-seg="profile">
          <button data-value="lite" class="${S.profile === "lite" ? "active" : ""}">Lite</button>
          <button data-value="gpu" class="${S.profile === "gpu" ? "active" : ""}">GPU</button>
        </div></div>
      <div class="field"><label>Speed profile</label>
        <select data-bind="speed">
          ${["ultra", "speed", "balanced", "quality"].map((v) =>
            `<option ${S.speed === v ? "selected" : ""}>${v}</option>`).join("")}
        </select></div>
      <div class="field"><label>Preview quality</label>
        <select data-bind="preview-quality">
          ${["proxy", "balanced", "full"].map((v) =>
            `<option ${s.preview_quality === v ? "selected" : ""}>${v}</option>`).join("")}
        </select>
        <p class="small muted">Proxy previews are labelled approximations;
          renders are always full resolution.</p></div>
      <div class="field"><label>Collision policy</label>
        <select data-bind="collision-policy">
          ${["overwrite", "version", "fail"].map((v) =>
            `<option ${s.collision_policy === v ? "selected" : ""}>${v}</option>`).join("")}
        </select></div>
      <div class="field"><label>Depth polarity</label>
        <select data-bind="depth-polarity">
          ${["near-white", "near-black"].map((v) =>
            `<option ${s.depth_polarity === v ? "selected" : ""}>${v}</option>`).join("")}
        </select></div>
      <div class="field"><label>Alpha source</label>
        <select data-bind="alpha-source">
          ${["auto", "input", "model", "chroma"].map((v) =>
            `<option ${s.alpha_source === v ? "selected" : ""}>${v}</option>`).join("")}
        </select></div>
      <label class="row" style="cursor:pointer">
        <input type="checkbox" class="toggle" data-setting-bool="auto_update"
          ${s.auto_update ? "checked" : ""}>
        <span class="row-main"><span class="row-name" style="display:block">
          Automatic update checks</span></span></label>
      <div style="display:flex;gap:6px;margin-top:12px">
        <button class="btn" data-action="settings-export">Export settings</button>
        <button class="btn" data-action="open-installer">Open installer</button>
      </div>`;
  } else if (cat === "workspace") {
    const w = S.system.workspace;
    centre = !w ? `<p class="muted">Reading workspace…</p>` : `
      <div class="note">Read-only report first; cleanup is a dry run
        until you confirm.</div>
      <pre class="mono small" style="white-space:pre-wrap">${
        esc(JSON.stringify(w, null, 1)).slice(0, 4000)}</pre>
      <div style="display:flex;gap:6px">
        <button class="btn" data-action="workspace-cleanup-dry">
          Cleanup dry run</button>
        <button class="btn btn-danger" data-action="workspace-cleanup">
          Clean up confirmed</button>
      </div>
      <div data-workspace-result></div>`;
  } else if (cat === "ffmpeg") {
    const f = S.system.ffmpeg || st.ffmpeg || {};
    centre = `
      <div class="kv"><span class="k">Available</span>
        <span class="v">${f.available ? "yes" : "no"}</span></div>
      <div class="kv"><span class="k">Path</span>
        <span class="v">${esc(f.path || "—")}</span></div>
      <div class="kv"><span class="k">Source</span>
        <span class="v">${esc(f.source || "—")}</span></div>
      <p class="muted">${esc(f.needed_for ||
        "FFmpeg carries audio and encodes video outputs.")}</p>
      ${f.available ? "" : `<button class="btn btn-primary"
        data-action="ffmpeg-install">Install FFmpeg</button>`}`;
  } else if (cat === "passtools") {
    const tools = S.system.passTools;
    centre = tools == null ? `<p class="muted">Loading pass tools…</p>`
      : `<p class="muted">Pass tools run on the loaded job
          ${S.job ? `(<strong>${esc(S.job.info.name)}</strong>)`
            : "— load a job first"}.</p>
        <div class="row-list">${tools.map((t) => `
          <div class="row">
            <div class="row-main">
              <div class="row-name">${esc(t.label || t.id || t.op || "")}</div>
              <div class="row-desc">${esc(t.description || t.pass || "")}</div>
            </div>
            <button class="btn btn-sm" data-pass-tool="${esc(t.id || t.op || "")}"
              data-pass="${esc(t.pass || "alpha")}"
              ${S.job ? "" : "disabled"}>Run</button>
          </div>`).join("")}</div>
        <div class="panel-title">Plates &amp; mesh</div>
        <div style="display:flex;gap:6px;flex-wrap:wrap">
          <button class="btn" data-action="character-plate"
            ${S.job ? "" : "disabled"}>Character plate</button>
          <button class="btn" data-action="clean-plate"
            ${S.job ? "" : "disabled"}>Clean plate</button>
          <button class="btn" data-action="depth-mesh"
            ${S.job ? "" : "disabled"}>Depth mesh</button>
        </div>`;
  } else if (cat === "diagnostics") {
    const devices = st.devices || {};
    centre = `
      <div class="kv"><span class="k">Version</span>
        <span class="v">v${esc(S.version)}</span></div>
      <div class="kv"><span class="k">App folder</span>
        <span class="v">${esc(st.app_dir || "")}</span></div>
      <div class="kv"><span class="k">ONNX provider</span>
        <span class="v">${esc((devices.onnx || {}).provider || "—")}</span></div>
      <div class="kv"><span class="k">Torch device</span>
        <span class="v">${esc((devices.torch || {}).device || "—")}</span></div>
      <div class="kv"><span class="k">API</span>
        <span class="v">127.0.0.1 · token ${
          (st.api_security || {}).token_required ? "required" : "not set"}</span></div>
      <div style="display:flex;gap:6px;margin:12px 0">
        <button class="btn" data-action="diagnostics">
          Build diagnostics bundle</button>
        <button class="btn" data-action="benchmark">Run benchmark</button>
      </div>
      <div data-diagnostics-result></div>
      <div class="panel-title">Changelog</div>
      <pre class="small" style="white-space:pre-wrap;max-height:320px;overflow:auto">${
        esc(typeof S.system.changelog === "string"
          ? S.system.changelog
          : JSON.stringify(S.system.changelog || {}, null, 1)).slice(0, 6000)}</pre>`;
  } else if (cat === "shortcuts") {
    const rows = [
      ["Space", "Play / pause"], ["← / →", "Step one frame"],
      ["Shift + ← / →", "Step ten frames"],
      ["Home / End", "First / last frame"],
      ["Delete", "Remove selected chain card / layer"],
      ["Ctrl+Z", "Undo chain edit"],
      ["Alt + ↑ / ↓", "Move selected chain card"],
      ["\\ (hold)", "Before / after in Color"],
      ["1–8", "Switch section"],
    ];
    centre = rows.map(([k, v]) => `<div class="kv">
      <span class="k mono">${esc(k)}</span><span>${esc(v)}</span></div>`).join("");
  }
  return `<div class="studio wide-centre">
    <aside class="rail"><div class="rail-scroll" data-scroll="sys-rail">
      <div class="panel-title">System</div>
      <div class="row-list">${SYSTEM_CATS.map(([id, label, ic]) => `
        <div class="row ${cat === id ? "selected" : ""}"
          data-action="system-cat" data-cat="${id}" role="button" tabindex="0">
          ${icon(ic)}<div class="row-main">
            <div class="row-name">${label}</div></div>
        </div>`).join("")}</div>
    </div></aside>
    <section class="centre">
      <div style="flex:1;overflow-y:auto;padding:var(--sp-5);max-width:820px"
        data-scroll="sys-centre">
        <h2 style="margin-top:0">${esc(
          SYSTEM_CATS.find(([id]) => id === cat)[1])}</h2>
        ${centre}
      </div>
    </section>
  </div>`;
}

/* ========================= after-render wiring ========================= */
function afterRender() {
  // Video preview: swap still -> video only when it can actually play.
  const video = $("#preview-video");
  if (video) {
    video.addEventListener("canplay", () => {
      if (S.clip && !S.clip.videoOk) {
        S.clip.videoOk = true;
        video.hidden = false;
        const img = $("[data-source-img]");
        if (img) img.hidden = true;
      }
    });
    video.addEventListener("error", () => {
      if (S.clip) {
        S.clip.videoOk = false;
        video.hidden = true;
        const img = $("[data-source-img]");
        if (img) img.hidden = false;
        setStatus("This clip's codec does not play in the browser — " +
          "showing engine-extracted frames; frame-stepping still works.",
          "warn");
      }
    });
    video.addEventListener("timeupdate", () => {
      if (S.clip && S.clip.fps) {
        S.frame = clamp(Math.round(video.currentTime * S.clip.fps),
          0, Math.max(0, frameCount() - 1));
        updateTransport();
      }
    });
  }
  // Chain reorder (SortableJS, MIT) with keyboard alternative.
  const chainEl = $("[data-chain-cards]");
  if (chainEl && window.Sortable) {
    window.Sortable.create(chainEl, {
      animation: reducedMotion() ? 0 : 150,
      draggable: ".chain-card",
      onEnd: (evt) => {
        const ids = $$(".chain-card", chainEl)
          .map((el) => el.dataset.chainUid);
        pushChainUndo();
        S.chain.sort((a, b) => ids.indexOf(a.uid) - ids.indexOf(b.uid));
        render();
        refreshColorPreview();
      },
    });
  }
  // Rail resize gutters clamped to R3/R5 bounds. Step 3 verify
  // found Split.js here was broken: it sets percentage widths that
  // the fixed flex-basis overrode, so dragging did nothing, the
  // persisted widths were ignored (sizes [22,56,22] every render),
  // and a fresh Split instance leaked listeners on every render.
  // Native grid-var gutters instead: drag or arrow keys adjust
  // --rail-left/--rail-right through applyLayout().
  applyLayout();
  const studio = $(".studio");
  if (studio && $(".rail", studio)) {
    const mkGutter = (side) => {
      const g = document.createElement("div");
      g.className = `rail-gutter rail-gutter-${side}`;
      g.tabIndex = 0;
      g.setAttribute("role", "separator");
      g.setAttribute("aria-orientation", "vertical");
      g.setAttribute("aria-label",
        side === "left" ? "Resize left rail" : "Resize inspector");
      g.title = "Drag to resize (arrow keys work too)";
      const apply = (value) => {
        if (side === "left") S.railLeft = clamp(value, 260, 300);
        else S.railRight = clamp(value, 300, 340);
        applyLayout();
      };
      const persist = () => saveSettings({ studio_layout: {
        rail_left: S.railLeft, rail_right: S.railRight } });
      g.addEventListener("pointerdown", (ev) => {
        ev.preventDefault();
        const startX = ev.clientX;
        const start = side === "left" ? S.railLeft : S.railRight;
        const move = (e) => apply(start + (side === "left"
          ? e.clientX - startX : startX - e.clientX));
        const up = () => {
          window.removeEventListener("pointermove", move);
          window.removeEventListener("pointerup", up);
          persist();
        };
        window.addEventListener("pointermove", move);
        window.addEventListener("pointerup", up);
      });
      g.addEventListener("keydown", (ev) => {
        const step = ev.key === "ArrowRight" ? 8
          : ev.key === "ArrowLeft" ? -8 : 0;
        if (!step) return;
        ev.preventDefault();
        apply((side === "left" ? S.railLeft : S.railRight) +
          (side === "left" ? step : -step));
        persist();
      });
      studio.appendChild(g);
    };
    mkGutter("left");
    if ($(".inspector", studio)) mkGutter("right");
  }
  // Waveform lane (engine-measured peaks drawn natively).
  const wfCanvas = $("[data-waveform]");
  if (wfCanvas && S.timeline.waveform && S.timeline.waveform.has_audio) {
    drawWaveform(wfCanvas, S.timeline.waveform);
  }
  // Scopes histogram.
  const scope = $("[data-scope='histogram']");
  if (scope && S.colorScopes) drawHistogram(scope, S.colorScopes);
  // Light handles: pointer drag, 1:1 with the pointer.
  $$("[data-light-handle]").forEach((handle) => {
    handle.addEventListener("pointerdown", (ev) => {
      ev.preventDefault();
      const name = handle.dataset.lightHandle;
      S.selectedLight = name;
      const stage = handle.closest("[data-preview-stage]") ||
        handle.parentElement;
      const move = (e) => {
        const rect = stage.getBoundingClientRect();
        const xPct = clamp((e.clientX - rect.left) / rect.width * 100,
          0, 100);
        const yPct = clamp((e.clientY - rect.top) / rect.height * 100,
          0, 100);
        handle.style.left = `${xPct}%`;
        handle.style.top = `${yPct}%`;
        const light = ((S.relightSettings || {}).lights || [])
          .find((l) => l.name === name);
        if (light) {
          lightFromHandlePos(light, xPct, yPct);
          refreshRelightPreview();
        }
      };
      const up = () => {
        window.removeEventListener("pointermove", move);
        window.removeEventListener("pointerup", up);
        render();
        refreshRelightPreview();
      };
      window.addEventListener("pointermove", move);
      window.addEventListener("pointerup", up);
    });
  });
  // Timeline ruler scrub + lane select.
  const ruler = $("[data-ruler]");
  if (ruler && S.timeline.doc) {
    const scrub = (e) => {
      const rect = ruler.getBoundingClientRect();
      const total = Math.max(1, S.timeline.doc.frames || 1);
      const frame = clamp(Math.round(
        (e.clientX - rect.left) / rect.width * total), 0, total - 1);
      S.timeline.frame = frame;
      setFrame(frame, { light: true });
      const playhead = $("[data-playhead]");
      if (playhead) {
        playhead.style.left =
          `${260 + (frame / total) * rect.width}px`;
      }
      refreshTimelineFrame();
    };
    ruler.addEventListener("pointerdown", (e) => {
      scrub(e);
      const move = (ev) => scrub(ev);
      const up = () => {
        window.removeEventListener("pointermove", move);
        window.removeEventListener("pointerup", up);
        render();
      };
      window.addEventListener("pointermove", move);
      window.addEventListener("pointerup", up);
    });
  }
  if (S.section === "timeline") loadSavedTimelines();
}
function drawWaveform(canvas, wf) {
  const ctx = canvas.getContext("2d");
  const { width, height } = canvas;
  ctx.clearRect(0, 0, width, height);
  ctx.fillStyle = "#FF6B96";
  const mins = wf.min || [], maxs = wf.max || [];
  const n = Math.min(mins.length, maxs.length);
  if (!n) return;
  const step = width / n;
  for (let i = 0; i < n; i++) {
    const top = (1 - clamp(maxs[i], -1, 1)) * height / 2;
    const bottom = (1 - clamp(mins[i], -1, 1)) * height / 2;
    ctx.fillRect(i * step, top, Math.max(1, step - 0.5),
      Math.max(1, bottom - top));
  }
}
function drawHistogram(canvas, scopes) {
  const ctx = canvas.getContext("2d");
  const { width, height } = canvas;
  ctx.clearRect(0, 0, width, height);
  const hist = scopes.histogram || scopes.luma || null;
  const channels = Array.isArray(hist) && Array.isArray(hist[0])
    ? hist : (hist ? [hist] : []);
  const colors = ["rgba(255,90,90,.75)", "rgba(90,220,120,.65)",
    "rgba(90,140,255,.75)"];
  channels.slice(0, 3).forEach((bins, ci) => {
    const max = Math.max(...bins, 1);
    ctx.fillStyle = colors[ci] || "rgba(200,200,200,.7)";
    const step = width / bins.length;
    bins.forEach((v, i) => {
      const h = (v / max) * (height - 6);
      ctx.fillRect(i * step, height - h, Math.max(1, step - 0.5), h);
    });
  });
  if (!channels.length) {
    ctx.fillStyle = "#8E94A3";
    ctx.font = "12px sans-serif";
    ctx.fillText("Scopes appear after a graded preview.", 10, 20);
  }
}

/* three.js lazy gizmo (Relight only; 2D handles stay the control).
   WebGL failure => named note, preview untouched. */
let threeModule = null;
async function loadGizmo() {
  const box = $("[data-gizmo]");
  if (!box) return;
  try {
    if (!threeModule) {
      threeModule = await import(
        "./vendor/three-0.180.0/three.module.min.js");
    }
    const THREE = threeModule;
    const renderer = new THREE.WebGLRenderer({ antialias: true,
      alpha: true });
    const w = box.clientWidth || 280, h = 150;
    renderer.setSize(w, h);
    box.innerHTML = "";
    box.appendChild(renderer.domElement);
    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(45, w / h, 0.1, 100);
    camera.position.set(0, 1.6, 5.2);
    camera.lookAt(0, 0, 0);
    const subject = new THREE.Mesh(
      new THREE.SphereGeometry(0.85, 32, 24),
      new THREE.MeshStandardMaterial({ color: 0x8E94A3,
        roughness: 0.65 }));
    scene.add(subject);
    scene.add(new THREE.AmbientLight(0xffffff, 0.35));
    const lights = ((S.relightSettings || {}).lights || [])
      .filter((l) => l.enabled);
    for (const light of lights) {
      const az = (light.azimuth || 0) * Math.PI / 180;
      const el = (light.elevation || 0) * Math.PI / 180;
      const d = 2.4;
      const pos = new THREE.Vector3(
        Math.sin(az) * Math.cos(el) * d,
        Math.sin(el) * d,
        Math.cos(az) * Math.cos(el) * d);
      const orb = new THREE.Mesh(
        new THREE.SphereGeometry(0.14, 20, 16),
        new THREE.MeshBasicMaterial({
          color: new THREE.Color(light.color || "#ffffff") }));
      orb.position.copy(pos);
      scene.add(orb);
      const beam = new THREE.Line(
        new THREE.BufferGeometry().setFromPoints(
          [pos, new THREE.Vector3(0, 0, 0)]),
        new THREE.LineBasicMaterial({ color: 0x454A57 }));
      scene.add(beam);
      const point = new THREE.PointLight(
        new THREE.Color(light.color || "#ffffff"),
        (light.intensity || 0.5) * 14, 0, 1.6);
      point.position.copy(pos);
      scene.add(point);
    }
    const ring = new THREE.Mesh(
      new THREE.TorusGeometry(2.4, 0.012, 8, 72),
      new THREE.MeshBasicMaterial({ color: 0x33363F }));
    ring.rotation.x = Math.PI / 2;
    scene.add(ring);
    renderer.render(scene, camera);
    setStatus("3D rig preview shown — drag handles on the image to aim.");
  } catch (err) {
    box.innerHTML = `<div class="small faint" style="padding:10px">
      3D rig unavailable (${esc(err.message)}) — the 2D handles on
      the image remain the control.</div>`;
  }
}

/* ========================= actions ========================= */
async function handleAction(action, el) {
  switch (action) {
    case "section": switchSection(el.dataset.section); break;
    case "open-clip": pickClip(); break;
    case "open-job": pickJob(); break;
    case "open-history": {
      const dir = el.dataset.job;
      if (dir) loadJob(dir);
      break;
    }
    case "toggle-inspector":
      S.inspectorCollapsed = !S.inspectorCollapsed;
      S.inspectorAutoCollapsed = false;
      applyLayout(); render(); break;
    case "cancel-job": cancelActiveJob(); break;
    case "generate": doGenerate(); break;
    case "select-pass": S.selectedPass = el.dataset.pass; render(); break;
    case "passes-defaults":
      S.selectedPasses = null;
      saveSettings({ passes: [] });
      render(); runPreflight(); break;
    case "frame-first": setFrame(0); break;
    case "frame-last": setFrame(frameCount() - 1); break;
    case "frame-prev": setFrame(S.frame - 1); break;
    case "frame-next": setFrame(S.frame + 1); break;
    case "play-toggle": togglePlayback(); break;
    /* Relight */
    case "relight-tab": S.relightTab = el.dataset.tab; render(); break;
    case "relight-preset": {
      const preset = S.presets.find((p) => p.id === el.dataset.preset);
      if (preset) {
        applyRelightPreset(preset);
        if (S.section === "library") switchSection("relight");
        setStatus(`Preset ${preset.label} applied — sliders and ` +
          "preview updated.");
      }
      break;
    }
    case "relight-custom": {
      const settings = S.customPresets[el.dataset.preset];
      if (settings) {
        applyRelightPreset({ id: el.dataset.preset, settings });
        if (S.section === "library") switchSection("relight");
      }
      break;
    }
    case "select-light":
      S.selectedLight = el.dataset.light; render(); break;
    case "render-relight": {
      if (!S.job) break;
      await startJob("relight", { job_dir: S.job.dir,
        settings: S.relightSettings,
        output_mode: S.settings.relight_output_mode || "sequence",
        image_format: S.settings.relight_image_format || "png",
        video_container: S.settings.relight_video_container || "mp4",
        video_codec: S.settings.relight_video_codec || "h264",
        video_crf: S.settings.relight_video_crf ?? 18 },
        "Render relight", (result) => {
          setStatus(`Relight rendered: ${result.relit_video ||
            result.first_frame || result.relit_dir || "done"}`);
          render();
        });
      break;
    }
    case "save-custom-preset": {
      const name = window.prompt("Preset name:");
      if (!name) break;
      try {
        const r = await api("POST", "/api/custom-preset",
          { name, settings: S.relightSettings });
        S.customPresets = r.custom_preset_settings || S.customPresets;
        setStatus(`Preset “${name}” saved.`);
        render();
      } catch (err) { setStatus(err.message, "error"); }
      break;
    }
    case "preset-thumbs": {
      if (!S.job) break;
      await startJob("preset-previews", { job_dir: S.job.dir },
        "Preset thumbnails", (result) => {
          S.presetThumbs = {};
          for (const row of result.preset_previews || []) {
            S.presetThumbs[row.preset] = row.path;
          }
          render();
        });
      break;
    }
    case "load-gizmo": loadGizmo(); break;
    case "color-picker": {
      const slot = $("#color-picker-slot");
      if (!slot) break;
      if (slot.firstChild) { slot.innerHTML = ""; break; }
      const picker = document.createElement("hex-color-picker");
      const light = selectedLightObj();
      picker.color = (light && light.color) || "#ffffff";
      picker.addEventListener("color-changed", (e) => {
        if (light) {
          light.color = e.detail.value;
          refreshRelightPreview();
        }
      });
      slot.appendChild(picker);
      break;
    }
    /* Stage */
    case "stage-character-clip": {
      if (!bridge) break;
      const path = await bridge.pickFile();
      if (path) {
        S.stage.character = path; S.stage.characterIsJob = false;
        if (!S.clip || S.clip.path !== path) await loadClip(path);
        S.stage.character = path; S.stage.characterIsJob = false;
        render(); refreshStagePreview();
      }
      break;
    }
    case "stage-character-job": {
      if (!bridge) break;
      const dir = await bridge.pickFolder();
      if (dir) {
        await loadJob(dir);
        S.stage.character = dir; S.stage.characterIsJob = true;
        switchSection("stage");
      }
      break;
    }
    case "stage-plate": {
      if (!bridge) break;
      const path = await bridge.pickFile();
      if (path) {
        S.stage.plate = path;
        render(); refreshStagePreview();
      }
      break;
    }
    case "save-stage": saveStage(); break;
    case "open-path":
      if (bridge && el.dataset.path) bridge.openPath(el.dataset.path);
      break;
    /* Color */
    case "color-tab": S.colorTab = el.dataset.tab; render(); break;
    case "clear-color-search":
      S.colorSearch = ""; S.toolCategory = "All"; render(); break;
    case "retry-registry":
      setStatus("Reloading looks and tools…");
      await loadEffectsAndLooks(); render(); break;
    case "starter-chain": starterChain(); break;
    case "add-tool": addToChain(el.dataset.effect); break;
    case "add-tool-focus":
      S.colorTab = "tools"; render();
      { const search = $("[data-search='color']");
        if (search) search.focus(); }
      break;
    case "select-chain":
      S.selectedChainUid = el.dataset.uid; render(); break;
    case "apply-stack-preset": {
      const stack = ((S.effects || {}).presets || {})[el.dataset.preset];
      if (stack) {
        pushChainUndo();
        S.chain = JSON.parse(JSON.stringify(stack)).map((layer) => ({
          ...layer, uid: nextUid() }));
        S.selectedChainUid = (S.chain[0] || {}).uid || null;
        if (S.section === "library") switchSection("color");
        setStatus(`Starter look “${el.dataset.preset}” loaded into ` +
          "the chain — every tool stays editable.");
        render(); refreshColorPreview();
      }
      break;
    }
    case "apply-look": {
      const name = el.dataset.look;
      if (!S.job && !(S.clip && S.clip.framePath)) {
        setStatus(`Look “${name}” noted — open a clip or job and ` +
          "click it to see it on your frame.", "warn");
        switchSection("color");
        break;
      }
      try {
        const body = { look: name, frame: S.frame };
        if (S.job) body.job_dir = S.job.dir;
        else body.image = S.clip.framePath;
        const r = await api("POST", "/api/looks/apply", body);
        S.colorPreview = r.out;
        if (S.section !== "color") switchSection("color");
        setStatus(`Look “${name}” applied to frame ${S.frame + 1}` +
          (r.out ? ` — saved ${baseName(r.out)}` : "") + ".");
        render();
      } catch (err) { setStatus(err.message, "error"); }
      break;
    }
    case "look-thumbs": {
      if (S.lookThumbsBusy) break;
      S.lookThumbsBusy = true; render();
      try {
        const body = { frame: S.frame };
        if (S.job) body.job_dir = S.job.dir;
        else body.image = S.clip.framePath;
        const r = await api("POST", "/api/looks/previews", body);
        S.lookThumbs = {};
        for (const row of r.previews || []) {
          S.lookThumbs[row.name] = row.path;
        }
        setStatus(`${(r.previews || []).length} look previews ` +
          "rendered on your frame.");
      } catch (err) { setStatus(err.message, "error"); }
      S.lookThumbsBusy = false; render();
      break;
    }
    case "before-toggle":
      S.colorBefore = !S.colorBefore; render(); break;
    case "reset-group": {
      const layer = S.chain.find((l) => l.uid === S.selectedChainUid);
      const fx = layer && effectById(layer.effect_id);
      if (layer && fx) {
        pushChainUndo();
        for (const [name, spec] of Object.entries(fx.params || {})) {
          if ((spec.group || "Settings") === el.dataset.group) {
            layer.params[name] = spec.default;
          }
        }
        render(); refreshColorPreview();
      }
      break;
    }
    case "save-stack": {
      if (!S.job) break;
      try {
        const r = await api("POST", "/api/effects/stack",
          { job_dir: S.job.dir, stack: S.chain,
            colour_mgmt: S.colourMgmt });
        setStatus(`Chain saved into the job (${baseName(r.path || "")}).`);
      } catch (err) { setStatus(err.message, "error"); }
      break;
    }
    case "load-stack": {
      if (!S.job) break;
      try {
        const r = await api("POST", "/api/effects/stack",
          { action: "load", job_dir: S.job.dir });
        pushChainUndo();
        S.chain = (r.stack || []).map((layer) => ({
          ...layer, uid: nextUid() }));
        if (r.colour_mgmt) S.colourMgmt = r.colour_mgmt;
        S.selectedChainUid = (S.chain[0] || {}).uid || null;
        setStatus("Chain loaded from the job.");
        render(); refreshColorPreview();
      } catch (err) { setStatus(err.message, "error"); }
      break;
    }
    case "render-grade": {
      if (!S.job) break;
      await startJob("color-render", { job_dir: S.job.dir,
        stack: S.chain, colour_mgmt: S.colourMgmt,
        output_mode: S.output.mode === "exr" ? "sequence" : S.output.mode,
        image_format: S.output.format,
        video_container: S.output.container,
        video_codec: S.output.codec, video_crf: S.output.crf },
        "Render grade", (result) => {
          setStatus(`Grade rendered: ${result.color_video ||
            result.first_frame || result.color_dir || "done"}`);
          render();
        });
      break;
    }
    /* Timeline */
    case "render-timeline": {
      if (!S.timeline.doc) break;
      await startJob("timeline-render",
        { timeline: S.timeline.doc }, "Render timeline", (result) => {
          setStatus(`Timeline rendered to ${result.out_dir || ""} ` +
            "(silent PNG sequence).");
          render();
        });
      break;
    }
    case "timeline-save": {
      if (!S.timeline.doc) break;
      try {
        const r = await api("POST", "/api/timelines/save",
          { timeline: S.timeline.doc });
        setStatus(`Timeline saved to the library as ` +
          `“${(r.saved || {}).name || "timeline"}”.`);
        loadSavedTimelines();
      } catch (err) { setStatus(err.message, "error"); }
      break;
    }
    case "timeline-rebuild":
      S.timeline.doc = null; ensureTimeline(); break;
    case "timeline-load": {
      try {
        const r = await api("GET",
          `/api/timelines/${encodeURIComponent(el.dataset.id)}`);
        S.timeline.doc = r.timeline;
        S.timeline.frame = 0; S.frame = 0;
        if (r.timeline.job_dir && (!S.job ||
            S.job.dir !== r.timeline.job_dir)) {
          await loadJob(r.timeline.job_dir);
          S.timeline.doc = r.timeline;
        }
        switchSection("timeline");
        validateTimeline(); fetchWaveform(); refreshTimelineFrame();
      } catch (err) { setStatus(err.message, "error"); }
      break;
    }
    case "layer-split": case "layer-duplicate": case "layer-delete": {
      const tl = S.timeline.doc;
      const layer = tl && tl.layers.find(
        (l) => l.id === S.timeline.selectedLayerId);
      if (!layer) break;
      if (action === "layer-delete") {
        tl.layers = tl.layers.filter((l) => l.id !== layer.id);
        S.timeline.selectedLayerId =
          (tl.layers[tl.layers.length - 1] || {}).id || null;
      } else if (action === "layer-duplicate") {
        const copy = JSON.parse(JSON.stringify(layer));
        copy.id = `${layer.id}-copy-${Date.now() % 100000}`;
        copy.name = `${layer.name || layer.id} copy`;
        tl.layers.splice(tl.layers.indexOf(layer) + 1, 0, copy);
        S.timeline.selectedLayerId = copy.id;
      } else {
        const at = S.timeline.frame;
        const start = layer.start_frame || 0;
        const dur = layer.duration_frames || tl.frames;
        if (at <= start || at >= start + dur) {
          setStatus("Move the playhead inside the layer to split it.",
            "warn");
          break;
        }
        const right = JSON.parse(JSON.stringify(layer));
        right.id = `${layer.id}-b-${Date.now() % 100000}`;
        right.name = `${layer.name || layer.id} (2)`;
        right.start_frame = at;
        right.in_frame = (layer.in_frame || 0) + (at - start);
        right.duration_frames = start + dur - at;
        layer.duration_frames = at - start;
        tl.layers.splice(tl.layers.indexOf(layer) + 1, 0, right);
        S.timeline.selectedLayerId = right.id;
      }
      render(); validateTimeline(); refreshTimelineFrame();
      break;
    }
    case "layer-add-pass": case "layer-add-adjustment":
    case "layer-add-clip": {
      const tl = S.timeline.doc;
      if (!tl) break;
      let name = "Adjustment", kind = "adjustment", pass = null;
      let media = null;
      if (action === "layer-add-pass") {
        pass = window.prompt(
          "Pass name (source/alpha/depth/normal/ao/…):", "alpha");
        if (!pass) break;
        kind = "pass"; name = `${pass} pass`;
      } else if (action === "layer-add-clip") {
        if (!bridge) break;
        const path = await bridge.pickFile();
        if (!path) break;
        kind = "overlay"; name = baseName(path);
        media = path;
      }
      const layer = { id: `layer-${Date.now() % 1000000}`, name, kind,
        pass, media,
        start_frame: S.timeline.frame, in_frame: 0,
        duration_frames: Math.max(1,
          (tl.frames || 1) - S.timeline.frame),
        enabled: true, guide: false, blend: "normal", opacity: 100,
        effects: [], keyframes: [] };
      tl.layers.push(layer);
      S.timeline.selectedLayerId = layer.id;
      render(); validateTimeline(); refreshTimelineFrame();
      break;
    }
    /* Export */
    case "export-pieces": doExportPieces(); break;
    case "export-dest-pick": {
      if (!bridge) break;
      const dir = await bridge.pickFolder();
      if (dir) { S.exportState.dest = dir; render(); }
      break;
    }
    case "transfer-ae": {
      try {
        const r = await api("POST", "/api/transfer/ae",
          { timeline: S.timeline.doc || undefined,
            job_dir: S.job ? S.job.dir : undefined });
        setStatus(r.sent
          ? "Sent to After Effects."
          : `Not sent directly — ${r.reason || r.note ||
              "fallback files written"} ${r.jsx || r.mailbox || ""}`,
          r.sent ? "" : "warn");
      } catch (err) { setStatus(err.message, "error"); }
      break;
    }
    case "layouts": {
      try {
        const r = await api("POST", "/api/layouts",
          { job_dir: S.job.dir });
        setStatus(`Layouts written: ${JSON.stringify(r).slice(0, 160)}`);
      } catch (err) { setStatus(err.message, "error"); }
      break;
    }
    case "transfer-file": {
      try {
        const r = await api("POST", "/api/transfer/file",
          { host: el.dataset.host, job_dir: S.job.dir,
            timeline: S.timeline.doc || undefined });
        setStatus(`File hand-off written (not sent into the host): ` +
          `${r.out_dir || r.path || JSON.stringify(r).slice(0, 120)}`);
      } catch (err) { setStatus(err.message, "error"); }
      break;
    }
    /* Library */
    case "library-cat":
      S.library.cat = el.dataset.cat; render(); loadLibraryCat(); break;
    case "history-clear": {
      try {
        await api("POST", "/api/history/clear", {});
        S.history = []; render();
        setStatus("History cleared.");
      } catch (err) { setStatus(err.message, "error"); }
      break;
    }
    case "install-profile": {
      await startJob("install-profile",
        { profile: el.dataset.profile },
        `Install ${el.dataset.profile} models`, () => {
          loadStatus().then(render);
        });
      break;
    }
    /* System */
    case "system-cat":
      S.system.cat = el.dataset.cat; render(); loadSystemCat(); break;
    case "extensions-sync": {
      try {
        setStatus("Syncing extensions to hosts…");
        const r = await api("POST", "/api/extensions/sync", {});
        S.extensionSync = r.extension_sync || S.extensionSync;
        setStatus("Extensions synced.");
        render();
      } catch (err) { setStatus(err.message, "error"); }
      break;
    }
    case "update-check":
      S.system.update = null; render(); loadSystemCat(); break;
    case "update-apply": {
      await startJob("update-apply", {}, "Update AMVFX", (result) => {
        setStatus(result.updated
          ? `Updated to v${result.version || ""} — relaunch to finish.`
          : "Update finished.");
        render();
      });
      break;
    }
    case "system-recheck":
      S.system.check = null; render(); loadSystemCat(); break;
    case "settings-export": {
      try {
        const r = await api("GET", "/api/settings/export");
        setStatus(`Settings export ready (${Object.keys(r).length} ` +
          "sections) — see Diagnostics for the full bundle.");
      } catch (err) { setStatus(err.message, "error"); }
      break;
    }
    case "open-installer":
      if (bridge && bridge.openInstaller) bridge.openInstaller();
      break;
    case "workspace-cleanup-dry": case "workspace-cleanup": {
      const confirm = action === "workspace-cleanup";
      if (confirm && !window.confirm(
          "Delete stale incomplete downloads and staging orphans?")) break;
      try {
        const r = await api("POST", "/api/workspace-cleanup",
          { confirm });
        const slot = $("[data-workspace-result]");
        if (slot) {
          slot.innerHTML = `<div class="note ${confirm ? "info" : "warn"}">
            ${confirm ? "Cleanup done" : "Dry run — nothing deleted"}:
            ${esc(JSON.stringify(r).slice(0, 500))}</div>`;
        }
      } catch (err) { setStatus(err.message, "error"); }
      break;
    }
    case "ffmpeg-install": {
      await startJob("ffmpeg-install", {}, "Install FFmpeg", () => {
        S.system.ffmpeg = null; loadSystemCat();
      });
      break;
    }
    case "character-plate": case "clean-plate": case "depth-mesh": {
      if (!S.job) break;
      const routes = { "character-plate": "/api/character-plate",
        "clean-plate": "/api/clean-plate",
        "depth-mesh": "/api/depth-mesh" };
      try {
        setStatus(`Running ${action.replace(/-/g, " ")}…`);
        const r = await api("POST", routes[action],
          { job_dir: S.job.dir, hero_frame: S.frame });
        setStatus(`${action.replace(/-/g, " ")}: ` +
          `${r.path || r.out || JSON.stringify(r).slice(0, 140)}`);
      } catch (err) { setStatus(err.message, "error"); }
      break;
    }
    case "diagnostics": {
      try {
        const r = await api("GET", "/api/diagnostics");
        const slot = $("[data-diagnostics-result]");
        if (slot) {
          slot.innerHTML = `<div class="note info">Diagnostics bundle:
            <span class="mono">${esc(r.path || JSON.stringify(r)
              .slice(0, 200))}</span></div>`;
        }
      } catch (err) { setStatus(err.message, "error"); }
      break;
    }
    case "benchmark": {
      try {
        setStatus("Benchmarking (synthetic clip, no downloads)…");
        const r = await api("POST", "/api/benchmark",
          { frames: 12, width: 640, height: 360,
            speed_profile: S.speed });
        const slot = $("[data-diagnostics-result]");
        if (slot) {
          slot.innerHTML = `<div class="note info"><pre class="small"
            style="white-space:pre-wrap">${esc(r.markdown ||
              JSON.stringify(r, null, 1)).slice(0, 2000)}</pre></div>`;
        }
        setStatus("Benchmark finished.");
      } catch (err) { setStatus(err.message, "error"); }
      break;
    }
    default: break;
  }
}

/* ========================= input wiring ========================= */
function applySlider(id, value) {
  const v = Number(value);
  if (Number.isNaN(v)) return;
  if (id === "output-crf") { S.output.crf = Math.round(v); runPreflight(); }
  else if (id.startsWith("light:")) {
    const light = selectedLightObj();
    if (light) {
      light[id.slice(6)] = v;
      refreshRelightPreview();
      syncLightReadouts();
    }
  } else if (id.startsWith("relight-finish:")) {
    S.relightSettings[id.slice(15)] = v;
    refreshRelightPreview();
  } else if (id.startsWith("stage:")) {
    S.stage[id.slice(6)] = v;
    refreshStagePreview();
  } else if (id === "chain:opacity") {
    const layer = S.chain.find((l) => l.uid === S.selectedChainUid);
    if (layer) { layer.opacity = v; refreshColorPreview(); }
  } else if (id.startsWith("param:")) {
    const layer = S.chain.find((l) => l.uid === S.selectedChainUid);
    if (layer) {
      layer.params[id.slice(6)] = v;
      refreshColorPreview();
    }
  } else if (id.startsWith("layer:")) {
    const layer = (S.timeline.doc.layers || [])
      .find((l) => l.id === S.timeline.selectedLayerId);
    if (layer) {
      const key = { opacity: "opacity", start: "start_frame",
        duration: "duration_frames" }[id.slice(6)];
      layer[key] = Math.round(v);
      validateTimeline(); refreshTimelineFrame();
    }
  }
}
function syncLightReadouts() {
  // Keep chain-card sublabels honest while dragging sliders.
  const light = selectedLightObj();
  if (!light) return;
  $$("[data-light]").forEach((el) => {
    if (el.dataset.light !== light.name) return;
    const sub = $(".card-sub", el);
    if (sub) {
      sub.textContent = `Az ${Math.round(light.azimuth || 0)}° · ` +
        `${Number(light.intensity || 0).toFixed(2)}×`;
    }
  });
}
document.addEventListener("click", (e) => {
  const bypass = e.target.closest("[data-chain-bypass]");
  if (bypass) {
    e.stopPropagation();
    const layer = S.chain.find((l) => l.uid === bypass.dataset.chainBypass);
    if (layer) {
      pushChainUndo();
      layer.enabled = !layer.enabled;
      render(); refreshColorPreview();
    }
    return;
  }
  const remove = e.target.closest("[data-chain-remove]");
  if (remove) {
    e.stopPropagation();
    pushChainUndo();
    S.chain = S.chain.filter((l) => l.uid !== remove.dataset.chainRemove);
    if (S.selectedChainUid === remove.dataset.chainRemove) {
      S.selectedChainUid = (S.chain[0] || {}).uid || null;
    }
    render(); refreshColorPreview();
    return;
  }
  const lightToggle = e.target.closest("[data-light-toggle-btn]");
  if (lightToggle) {
    e.stopPropagation();
    const light = ((S.relightSettings || {}).lights || [])
      .find((l) => l.name === lightToggle.dataset.lightToggleBtn);
    if (light) {
      light.enabled = !light.enabled;
      render(); refreshRelightPreview();
    }
    return;
  }
  const eye = e.target.closest("[data-layer-eye]");
  if (eye) {
    const layer = S.timeline.doc.layers
      .find((l) => l.id === eye.dataset.layerEye);
    if (layer) {
      layer.enabled = layer.enabled === false ? true : false;
      render(); validateTimeline(); refreshTimelineFrame();
    }
    return;
  }
  const lock = e.target.closest("[data-layer-lock]");
  if (lock) {
    const layer = S.timeline.doc.layers
      .find((l) => l.id === lock.dataset.layerLock);
    if (layer) { layer.locked = !layer.locked; render(); }
    return;
  }
  const bar = e.target.closest("[data-layer-bar]");
  if (bar) {
    S.timeline.selectedLayerId = bar.dataset.layerBar;
    render();
    return;
  }
  const lane = e.target.closest("[data-lane]");
  if (lane && !e.target.closest("button")) {
    S.timeline.selectedLayerId = lane.dataset.lane;
    render();
    return;
  }
  const passTool = e.target.closest("[data-pass-tool]");
  if (passTool && S.job) {
    api("POST", "/api/pass-tool", { job_dir: S.job.dir,
      pass: passTool.dataset.pass, op: passTool.dataset.passTool })
      .then((r) => setStatus(`Pass tool done: ${r.path ||
        JSON.stringify(r).slice(0, 140)}`))
      .catch((err) => setStatus(err.message, "error"));
    return;
  }
  const tlDelete = e.target.closest("[data-timeline-delete]");
  if (tlDelete) {
    e.stopPropagation();
    api("POST", "/api/timelines/delete",
      { id: tlDelete.dataset.timelineDelete })
      .then(() => { setStatus("Saved timeline deleted.");
        loadLibraryCat(); })
      .catch((err) => setStatus(err.message, "error"));
    return;
  }
  const segBtn = e.target.closest("[data-seg] button");
  if (segBtn) {
    const seg = segBtn.closest("[data-seg]").dataset.seg;
    const value = segBtn.dataset.value;
    if (seg === "profile") {
      S.profile = value;
      saveSettings({ profile: value });
      render(); runPreflight();
    } else if (seg === "output-mode") {
      S.output.mode = value;
      saveSettings({ output_mode: value });
      render(); runPreflight();
    } else if (seg === "export-mode") {
      S.exportState.mode = value; render();
    }
    return;
  }
  const el = e.target.closest("[data-action]");
  if (el && !el.disabled) handleAction(el.dataset.action, el);
});
document.addEventListener("change", (e) => {
  const t = e.target;
  if (t.matches("[data-pass-toggle]")) {
    const id = t.dataset.passToggle;
    if (!S.selectedPasses) {
      S.selectedPasses = new Set(S.passesCat
        .filter((p) => passSelected(p)).map((p) => p.id));
    }
    if (t.checked) S.selectedPasses.add(id);
    else S.selectedPasses.delete(id);
    if (!S.selectedPasses.size) {
      S.selectedPasses.add(id);
      t.checked = true;
      setStatus("At least one pass must stay selected.", "warn");
      return;
    }
    saveSettings({ passes: Array.from(S.selectedPasses) });
    render(); runPreflight();
    return;
  }
  if (t.matches("[data-light-toggle]")) {
    const light = ((S.relightSettings || {}).lights || [])
      .find((l) => l.name === t.dataset.lightToggle);
    if (light) {
      light.enabled = t.checked;
      render(); refreshRelightPreview();
    }
    return;
  }
  if (t.matches("[data-piece-group]")) {
    if (t.checked) S.exportState.groups.add(t.dataset.pieceGroup);
    else S.exportState.groups.delete(t.dataset.pieceGroup);
    render();
    return;
  }
  if (t.matches("[data-extension-toggle]")) {
    api("POST", "/api/extension/toggle",
      { id: t.dataset.extensionToggle, enabled: t.checked })
      .then((r) => { S.extensions = r.extensions || S.extensions;
        render(); })
      .catch((err) => setStatus(err.message, "error"));
    return;
  }
  if (t.matches("[data-setting-bool]")) {
    saveSettings({ [t.dataset.settingBool]: t.checked });
    S.settings[t.dataset.settingBool] = t.checked;
    return;
  }
  if (t.matches("[data-param-bool]")) {
    const layer = S.chain.find((l) => l.uid === S.selectedChainUid);
    if (layer) {
      layer.params[t.dataset.paramBool] = t.checked;
      refreshColorPreview();
    }
    return;
  }
  if (t.matches("[data-bind]")) {
    const bind = t.dataset.bind, value = t.value;
    if (bind === "speed") {
      S.speed = value; saveSettings({ speed_profile: value });
      runPreflight();
    } else if (bind === "output-format") {
      S.output.format = value;
      saveSettings({ image_format: value }); runPreflight();
    } else if (bind === "output-container") {
      S.output.container = value;
      saveSettings({ video_container: value }); runPreflight();
    } else if (bind === "output-codec") {
      S.output.codec = value;
      saveSettings({ video_codec: value }); runPreflight();
    } else if (bind === "tool-category") {
      S.toolCategory = value; render();
    } else if (bind === "chain-blend") {
      const layer = S.chain.find((l) => l.uid === S.selectedChainUid);
      if (layer) { layer.blend = value; refreshColorPreview(); }
    } else if (bind === "chain-target") {
      const layer = S.chain.find((l) => l.uid === S.selectedChainUid);
      if (layer) { layer.target = value; refreshColorPreview(); }
    } else if (bind === "colour-input") {
      S.colourMgmt.input = value; refreshColorPreview();
    } else if (bind === "colour-output") {
      S.colourMgmt.output = value; refreshColorPreview();
    } else if (bind === "layer-blend") {
      const layer = (S.timeline.doc.layers || [])
        .find((l) => l.id === S.timeline.selectedLayerId);
      if (layer) {
        layer.blend = value;
        validateTimeline(); refreshTimelineFrame();
      }
    } else if (bind === "export-container") {
      S.exportState.container = value;
    } else if (bind === "export-codec") {
      S.exportState.codec = value;
    } else if (bind === "preview-quality") {
      saveSettings({ preview_quality: value });
      S.settings.preview_quality = value;
    } else if (bind === "collision-policy") {
      saveSettings({ collision_policy: value });
      S.settings.collision_policy = value;
    } else if (bind === "depth-polarity") {
      saveSettings({ depth_polarity: value });
      S.settings.depth_polarity = value;
    } else if (bind === "alpha-source") {
      saveSettings({ alpha_source: value });
      S.settings.alpha_source = value;
    }
    return;
  }
  if (t.matches("[data-param-choice]")) {
    const layer = S.chain.find((l) => l.uid === S.selectedChainUid);
    if (layer) {
      layer.params[t.dataset.paramChoice] = t.value;
      refreshColorPreview();
    }
  }
});
document.addEventListener("input", (e) => {
  const t = e.target;
  if (t.matches("[data-transport-range]")) {
    setFrame(Number(t.value));
    return;
  }
  if (t.matches("[data-search='color']")) {
    S.colorSearch = t.value;
    const pos = t.selectionStart;
    render();
    const again = $("[data-search='color']");
    if (again) { again.focus(); again.setSelectionRange(pos, pos); }
    return;
  }
  if (t.matches("[data-slider]")) {
    applySlider(t.dataset.slider, t.value);
    const num = document.querySelector(
      `[data-number="${CSS.escape(t.dataset.slider)}"]`);
    if (num) num.value = Number(Number(t.value).toFixed(3));
    return;
  }
  if (t.matches("[data-number]")) {
    applySlider(t.dataset.number, t.value);
    const range = document.querySelector(
      `[data-slider="${CSS.escape(t.dataset.number)}"]`);
    if (range) range.value = t.value;
    return;
  }
  if (t.matches("[data-color]") || t.matches("[data-param-color]")) {
    const layer = S.chain.find((l) => l.uid === S.selectedChainUid);
    if (t.dataset.color === "light:color") {
      const light = selectedLightObj();
      if (light) { light.color = t.value; refreshRelightPreview(); }
    } else if (t.dataset.color === "ambient:color") {
      S.relightSettings.ambient_color = t.value;
      refreshRelightPreview();
    } else if (layer) {
      layer.params[t.dataset.paramColor] = t.value;
      refreshColorPreview();
    }
    return;
  }
  if (t.matches("[data-text]")) {
    if (t.dataset.text === "export-dest") {
      S.exportState.dest = t.value;
    } else if (t.dataset.text === "light:color" &&
        /^#[0-9a-fA-F]{6}$/.test(t.value)) {
      const light = selectedLightObj();
      if (light) { light.color = t.value; refreshRelightPreview(); }
    }
    return;
  }
  if (t.matches("[data-param-text]")) {
    const layer = S.chain.find((l) => l.uid === S.selectedChainUid);
    if (layer) {
      layer.params[t.dataset.paramText] = t.value;
      refreshColorPreview();
    }
  }
});
document.addEventListener("keydown", (e) => {
  const typing = /INPUT|TEXTAREA|SELECT/.test(
    document.activeElement.tagName);
  if (e.key === "\\" && S.section === "color" && !typing) {
    if (!S.colorBefore) { S.colorBefore = true; render(); }
    return;
  }
  if (typing) return;
  if (e.key === " ") {
    e.preventDefault(); togglePlayback();
  } else if (e.key === "ArrowLeft") {
    setFrame(S.frame - (e.shiftKey ? 10 : 1));
  } else if (e.key === "ArrowRight") {
    setFrame(S.frame + (e.shiftKey ? 10 : 1));
  } else if (e.key === "Home") setFrame(0);
  else if (e.key === "End") setFrame(frameCount() - 1);
  else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") {
    const prev = S.chainUndo.pop();
    if (prev) {
      S.chain = JSON.parse(prev);
      S.selectedChainUid = (S.chain[0] || {}).uid || null;
      render(); refreshColorPreview();
    }
  } else if (e.key === "Delete" || e.key === "Backspace") {
    if (S.section === "color" && S.selectedChainUid) {
      pushChainUndo();
      S.chain = S.chain.filter((l) => l.uid !== S.selectedChainUid);
      S.selectedChainUid = (S.chain[0] || {}).uid || null;
      render(); refreshColorPreview();
    } else if (S.section === "timeline" &&
        S.timeline.selectedLayerId) {
      handleAction("layer-delete", document.body);
    }
  } else if (e.altKey && (e.key === "ArrowUp" || e.key === "ArrowDown") &&
      S.section === "color") {
    e.preventDefault();
    const i = S.chain.findIndex((l) => l.uid === S.selectedChainUid);
    const j = i + (e.key === "ArrowUp" ? -1 : 1);
    if (i >= 0 && j >= 0 && j < S.chain.length) {
      pushChainUndo();
      [S.chain[i], S.chain[j]] = [S.chain[j], S.chain[i]];
      render(); refreshColorPreview();
    }
  } else if (/^[1-8]$/.test(e.key)) {
    switchSection(SECTIONS[Number(e.key) - 1][0]);
  }
});
document.addEventListener("keyup", (e) => {
  if (e.key === "\\" && S.colorBefore) {
    S.colorBefore = false; render();
  }
});
/* Drag & drop: clip file or job folder anywhere. */
document.addEventListener("dragover", (e) => {
  e.preventDefault();
  document.body.classList.add("dragging");
});
document.addEventListener("dragleave", () => {
  document.body.classList.remove("dragging");
});
document.addEventListener("drop", async (e) => {
  e.preventDefault();
  document.body.classList.remove("dragging");
  const file = e.dataTransfer.files && e.dataTransfer.files[0];
  if (!file) return;
  const path = bridge && bridge.pathForFile
    ? bridge.pathForFile(file) : "";
  if (!path) {
    setStatus("Could not read the dropped file's path — use Open clip.",
      "error");
    return;
  }
  // A folder with a manifest is a job; anything else is a clip.
  try {
    const info = await api("GET",
      `/api/job-info?job_dir=${encodeURIComponent(path)}`);
    if (info.passes && info.passes.length) { loadJob(path); return; }
  } catch (err) { /* not a job folder: treat as clip */ }
  loadClip(path);
});

/* Chain-card context menu, positioned with Floating UI (MIT) so it
   never clips at the window edge. */
function closeMenu() { $("#menu-root").innerHTML = ""; }
document.addEventListener("contextmenu", async (e) => {
  const card = e.target.closest("[data-chain-uid]");
  if (!card) return;
  e.preventDefault();
  const uid = card.dataset.chainUid;
  const layer = S.chain.find((l) => l.uid === uid);
  if (!layer) return;
  S.selectedChainUid = uid;
  const root = $("#menu-root");
  root.innerHTML = `<div class="menu" role="menu">
    <button data-menu="bypass">${icon(layer.enabled ? "eye-off" : "eye", "icon-sm")}
      ${layer.enabled ? "Bypass" : "Enable"} ${esc(layer.name)}</button>
    <button data-menu="duplicate">${icon("copy", "icon-sm")} Duplicate</button>
    <button data-menu="left">${icon("chevron-left", "icon-sm")} Move left</button>
    <button data-menu="right">${icon("chevron-right", "icon-sm")} Move right</button>
    <div class="menu-sep"></div>
    <button data-menu="remove">${icon("trash-2", "icon-sm")} Remove</button>
  </div>`;
  const menu = $(".menu", root);
  menu.style.left = `${e.clientX}px`;
  menu.style.top = `${e.clientY}px`;
  if (window.FloatingUIDOM && window.FloatingUIDOM.computePosition) {
    try {
      const virtual = { getBoundingClientRect: () => ({
        x: e.clientX, y: e.clientY, width: 0, height: 0,
        top: e.clientY, left: e.clientX,
        right: e.clientX, bottom: e.clientY }) };
      const { x, y } = await window.FloatingUIDOM.computePosition(
        virtual, menu, { placement: "bottom-start",
          middleware: [window.FloatingUIDOM.flip(),
            window.FloatingUIDOM.shift({ padding: 8 })] });
      menu.style.left = `${x}px`;
      menu.style.top = `${y}px`;
    } catch (err) { /* raw position fallback */ }
  }
  menu.addEventListener("click", (ev) => {
    const btn = ev.target.closest("[data-menu]");
    if (!btn) return;
    const i = S.chain.findIndex((l) => l.uid === uid);
    pushChainUndo();
    if (btn.dataset.menu === "bypass") layer.enabled = !layer.enabled;
    else if (btn.dataset.menu === "duplicate") {
      const copy = JSON.parse(JSON.stringify(layer));
      copy.uid = nextUid();
      S.chain.splice(i + 1, 0, copy);
      S.selectedChainUid = copy.uid;
    } else if (btn.dataset.menu === "remove") {
      S.chain = S.chain.filter((l) => l.uid !== uid);
      S.selectedChainUid = (S.chain[0] || {}).uid || null;
    } else if (btn.dataset.menu === "left" && i > 0) {
      [S.chain[i - 1], S.chain[i]] = [S.chain[i], S.chain[i - 1]];
    } else if (btn.dataset.menu === "right" &&
        i < S.chain.length - 1) {
      [S.chain[i + 1], S.chain[i]] = [S.chain[i], S.chain[i + 1]];
    }
    closeMenu();
    render(); refreshColorPreview();
  });
});
document.addEventListener("click", (e) => {
  if (!e.target.closest(".menu")) closeMenu();
});

/* ========================= init ========================= */
async function init() {
  renderTabs();
  $("#open-clip-top").addEventListener("click", pickClip);
  $("#open-job-top").addEventListener("click", pickJob);
  if (bridge) {
    try {
      apiPort = await bridge.apiPort();
      apiToken = await bridge.apiToken();
    } catch (err) { /* file URLs fall back to relative */ }
    if (bridge.onShowSection) {
      bridge.onShowSection((section) => switchSection(section));
    }
  }
  if (window.innerWidth < 1100) {
    S.inspectorCollapsed = true;
    S.inspectorAutoCollapsed = true;
  }
  applyLayout();
  // Resizing down past 1100 collapses the inspector (preview
  // keeps >=50% at the 900px floor); resizing back restores it
  // unless the user collapsed it themselves.
  let resizeTimer = null;
  window.addEventListener("resize", () => {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(() => {
      const w = window.innerWidth;
      if (w < 1100 && !S.inspectorCollapsed) {
        S.inspectorCollapsed = true;
        S.inspectorAutoCollapsed = true;
        applyLayout(); render();
      } else if (w >= 1100 && S.inspectorAutoCollapsed) {
        S.inspectorCollapsed = false;
        S.inspectorAutoCollapsed = false;
        applyLayout(); render();
      } else {
        applyLayout();
      }
    }, 120);
  });
  try {
    await loadStatus();
  } catch (err) {
    setStatus(`Engine unavailable: ${err.message}`, "error");
  }
  render();
  loadEffectsAndLooks();
  if (S.settings.last_job_dir) {
    // Restore last job so studios open on the user's work, not empty.
    loadJob(S.settings.last_job_dir);
  }
  if (S.section === "timeline") ensureTimeline();
  if (S.section === "library") loadLibraryCat();
  if (S.section === "system") loadSystemCat();
}
document.addEventListener("DOMContentLoaded", init);
