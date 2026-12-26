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
  const wrapped = (...args) => {
    clearTimeout(t); t = setTimeout(() => fn(...args), ms);
  };
  wrapped.cancel = () => clearTimeout(t);
  return wrapped;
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
async function api(method, route, body, opts) {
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
  // Job records carry their own `error` field (a failed job is a
  // successful poll): pollJob opts out, or every failed job read
  // as "Lost track of ..." (John, CUDA install v0.321.0).
  if (result && result.error && !(opts && opts.allowErrorField))
    throw new Error(result.error);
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
  passModels: {}, modelChoices: {},
  profile: "lite", speed: "balanced",
  output: { mode: "sequence", format: "png", container: "mp4",
            codec: "h264", crf: 18 },
  clip: null,          // {path,kind,framePath,frame,frameCount,fps,width,height,hasAlpha,warnings
  job: null,           // {dir,info,sourceFrames,sourceVideo,fps,count}
  frame: 0, playing: false, playTimer: null,
  // Playback (v0.315.0): rAF clock at fps*speed, loop on by
  // default, cached H.264 proxy (labelled) for smooth motion +
  // audio; frame-stepping stills until/unless the proxy lands.
  playback: { loop: true, speed: 1, proxy: null, proxyFor: "",
              proxyJob: null, proxyPercent: 0, proxyError: "",
              raf: null, anchorMs: 0, anchorFrame: 0,
              preloaded: new Map() },
  preflight: null, preflightError: "",
  activeJob: null,     // {id,kind,label,percent,stage,cancellable}
  cudaJob: null,       // last CUDA install job truth (v0.321.0):
                       // {status,percent,stage,detail,log_tail,
                       //  stall,last_output_age_s} for System Check
  cudaRetryPending: false,
  genOutDir: "",
  effects: null, effectsError: "", looks: [], looksError: "",
  colorTab: "looks", colorSearch: "", toolCategory: "All",
  chain: [], selectedChainUid: null, chainUndo: [], chainRedo: [],
  timelineUndo: [], timelineRedo: [], showShortcuts: false,
  colourMgmt: { input: "srgb", output: "srgb" },
  colorPreview: null, colorNotes: [], colorBefore: false,
  lookThumbs: null, lookThumbsBusy: false,
  curveChannel: "master", lutLib: null, lutThumbs: {},
  lutErrors: {}, lutSig: "", colorPreviewMs: null,
  colorPreviewMode: "", colorBeforeScopes: null,
  relightTab: "presets", relightSettings: null, relightPreset: "",
  selectedLight: "key", relightPreview: null, relightDerived: [],
  relightWarnings: [], presetThumbs: null,
  stage: { character: "", characterIsJob: false, plate: "",
           scale: 1, centerX: 0.5, bottomY: 1, shadowOpacity: 0.55,
           shadowSoftness: 6, rimStrength: 0.8, preview: null,
           shadowLength: 1, shadowDirection: 0, shadowContact: 1,
           shadowFloor: 0, shadowColor: "", rigFollow: true,
           colorMatch: 0, temperatureMatch: 0, brightnessMatch: 0,
           saturationMatch: 0, blendScreen: 0, blendMultiply: 0,
           blendOverlay: 0,
           warnings: [], savedPath: "" },
  timeline: { doc: null, selectedLayerId: null, frame: 0,
              preview: null, warnings: [], validation: null,
              waveform: null, savedList: null },
  exportState: { groups: new Set(["composite", "layers", "passes"]),
                 mode: "sequence", container: "mp4", codec: "h264",
                 dest: "", result: null, piecesOff: new Set(),
                 previews: null, previewsBusy: false,
                 previewsKey: "", previewsError: "" },
  presetThumbsColor: null, lookThumbsKey: "",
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
  // Errors/warnings also toast: the status bar is easy to miss
  // while looking at the preview (QoL audit v0.318.0).
  if (kind === "error" || kind === "warn") toast(text, kind);
}
function toast(text, kind) {
  let root = $("#toast-root");
  if (!root) {
    root = document.createElement("div");
    root.id = "toast-root";
    root.setAttribute("aria-live", "polite");
    document.body.appendChild(root);
  }
  const el = document.createElement("div");
  el.className = `toast ${kind || ""}`;
  el.setAttribute("role", "status");
  el.textContent = text;
  el.title = "Click to dismiss";
  const dismiss = () => { if (el.parentNode) el.remove(); };
  el.addEventListener("click", dismiss);
  root.appendChild(el);
  while (root.children.length > 4) root.firstChild.remove();
  setTimeout(dismiss, kind === "error" ? 8000 : 4500);
  return el;
}
function warnList(warnings) {
  return (warnings || []).filter(Boolean);
}

/* Recent media (v0.318.0): newest-first clips/jobs in settings,
   one click to reopen from Generate. */
function rememberRecent(path, kind) {
  if (!path) return;
  const list = (S.settings.recent_media || [])
    .filter((r) => r.path !== path);
  list.unshift({ path, kind, at: Date.now() });
  S.settings.recent_media = list.slice(0, 12);
  saveSettings({ recent_media: S.settings.recent_media });
}
function recentMediaHtml() {
  const list = S.settings.recent_media || [];
  if (!list.length) {
    return `<div class="panel-title">Recent</div>
      <p class="small muted">Nothing recent yet — open a clip or
        job (Ctrl+O) or drop one anywhere; it will be listed here
        for one-click reopening.</p>`;
  }
  return `<div class="panel-title">Recent</div>
    <div class="row-list">${list.slice(0, 6).map((r) => `
      <div class="row" data-action="open-recent"
        data-path="${esc(r.path)}" data-kind="${esc(r.kind)}"
        role="button" tabindex="0" title="${esc(r.path)}">
        ${icon(r.kind === "job" ? "folder-open" : "film", "icon-sm")}
        <div class="row-main">
          <div class="row-name">${esc(baseName(r.path))}</div>
          <div class="row-desc">${esc(r.kind)} · ${esc(r.path)}</div>
        </div>
      </div>`).join("")}</div>`;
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
      warnings: warnList(r.warnings) };
    S.job = null; S.frame = 0; stopPlayback(); resetProxy();
    S.colorPreview = null; S.relightPreview = null;
    if (!S.stage.character) {
      S.stage.character = path; S.stage.characterIsJob = false;
    }
    rememberRecent(path, "clip");
    const warn = S.clip.warnings[0];
    setStatus(warn || `${baseName(path)} loaded — preview is the ` +
      `engine-extracted frame; Generate to build passes.`,
      warn ? "warn" : "");
    render();
    runPreflight();
    refreshColorPreview();
    refreshStagePreview();
    if (S.clip.kind === "video") requestProxy();
  } catch (err) {
    // Named decode error in the preview area, never black (R2).
    S.clip = { path, kind: "error", framePath: "", frame: 0,
      frameCount: 1, fps: null, width: null, height: null,
      hasAlpha: false, warnings: [],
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
    stopPlayback(); resetProxy();
    S.frame = clamp(S.frame, 0, Math.max(0, frameCount() - 1));
    S.colorPreview = null; S.relightPreview = null;
    S.stage.character = dir; S.stage.characterIsJob = true;
    S.timeline.doc = null; S.timeline.preview = null;
    saveSettings({ last_job_dir: dir });
    rememberRecent(dir, "job");
    const warn = warnList(info.warnings)[0] || frames.warning;
    setStatus(warn || `Job ${info.name} loaded — ` +
      `${info.passes.length} passes, ${S.job.count} frames.`,
      warn ? "warn" : "");
    render();
    refreshRelightPreview();
    refreshColorPreview();
    refreshStagePreview();
    if (frameCount() > 1) requestProxy();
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
    const playhead = $("[data-playhead]");
    const ruler = $("[data-ruler]");
    if (playhead && ruler && S.timeline.doc) {
      const total = Math.max(1, S.timeline.doc.frames || 1);
      playhead.style.left =
        `${260 + (S.frame / total) * ruler.offsetWidth}px`;
    }
    if (!opts.light || S.playing) refreshTimelineFrame();
  }
  updatePreviewImages();
  updateTransport();
  preloadFrames();
  if (!opts.fromClock) seekMediaToFrame();
  if (!S.job && S.clip && S.clip.kind === "video" &&
      !S.playback.proxy) {
    stepClipFrame();
  }
  if (!opts.light) {
    if (S.section === "relight") refreshRelightPreview();
    if (S.section === "color") refreshColorPreview();
    if (S.section === "stage") refreshStagePreview();
  } else if (S.playing && S.job &&
      ["relight", "color", "stage"].includes(S.section)) {
    // Studios follow playback with throttled engine previews
    // (debounced refresh, latest frame wins, swapped in place --
    // a full render would rebuild and kill the media elements).
    if (S.section === "relight") refreshRelightPreview();
    if (S.section === "color") refreshColorPreview();
    if (S.section === "stage") refreshStagePreview();
  }
}
function updatePreviewImages() {
  const src = sourceFramePath();
  // Only plain source-frame images follow the playhead; a studio
  // preview (relight/colour/stage render) must not be overwritten
  // with the raw source frame mid-playback.
  $$("[data-source-frame]").forEach((img) => {
    if (src) img.src = fileUrl(src);
  });
  const meta = $("#infobar-meta");
  if (meta) meta.textContent = mediaMeta();
}
function timecode(frame) {
  const fps = currentFps() || 24;
  const total = Math.floor(frame / fps);
  const ff = frame % Math.round(fps);
  const pad = (n) => String(n).padStart(2, "0");
  return `${pad(Math.floor(total / 3600))}:` +
    `${pad(Math.floor(total / 60) % 60)}:${pad(total % 60)}:` +
    `${pad(ff)}`;
}
function updateTransport() {
  $$("[data-transport-range]").forEach((r) => { r.value = S.frame; });
  $$("[data-frame-readout]").forEach((el) => {
    el.textContent = `Frame ${S.frame + 1} / ${frameCount()} · ` +
      timecode(S.frame);
  });
  const meta = $("#infobar-meta");
  if (meta) meta.textContent = mediaMeta();
}
function preloadFrames() {
  // Warm the next job frames so sequence playback does not stutter
  // on decode; bounded cache, evicted oldest-first.
  if (!S.job || !S.job.sourceFrames.length) return;
  const cache = S.playback.preloaded;
  for (let i = S.frame; i < Math.min(frameCount(), S.frame + 24);
       i++) {
    if (!cache.has(i)) {
      const img = new Image();
      img.src = fileUrl(S.job.sourceFrames[i]);
      cache.set(i, img);
    }
  }
  while (cache.size > 96) cache.delete(cache.keys().next().value);
}
/* ---- playback proxy: cached, labelled, cancellable ---- */
function proxyKey() {
  return S.job ? `job:${S.job.dir}`
    : (S.clip && S.clip.kind === "video" ? `clip:${S.clip.path}` : "");
}
function resetProxy() {
  S.playback.proxy = null; S.playback.proxyFor = "";
  S.playback.proxyError = ""; S.playback.proxyPercent = 0;
  S.playback.preloaded.clear();
}
async function requestProxy() {
  const key = proxyKey();
  if (!key || S.playback.proxyJob) return;
  const body = S.job ? { job_dir: S.job.dir, max_width: 1280 }
    : { path: S.clip.path, max_width: 1280 };
  try {
    const r = await api("POST", "/api/playback/proxy", body);
    if (proxyKey() !== key) return;
    if (!r.needs_build) {
      S.playback.proxy = r; S.playback.proxyFor = key;
      setStatus(`${r.label}. ${r.audio_note || ""}`);
      render();
      return;
    }
    const started = await api("POST", "/api/job/start",
      { kind: "playback-proxy", ...body });
    S.playback.proxyJob = started.job_id;
    S.playback.proxyFor = key;
    S.playback.proxyPercent = 0;
    render();
    pollProxy(key);
  } catch (err) {
    // Named fallback: stills + frame-stepping, silent.
    S.playback.proxyError = err.message;
    setStatus(`Playback proxy unavailable: ${err.message}`, "warn");
    render();
  }
}
async function pollProxy(key) {
  const id = S.playback.proxyJob;
  if (!id) return;
  try {
    const r = await api("GET", `/api/job?id=${encodeURIComponent(id)}`);
    if (S.playback.proxyJob !== id) return;
    S.playback.proxyPercent = r.percent || 0;
    $$("[data-proxy-progress]").forEach((el) => {
      el.textContent = `Building playback proxy… ` +
        `${Math.round(r.percent || 0)}%`;
    });
    if (r.status === "running") {
      setTimeout(() => pollProxy(key), 400);
      return;
    }
    S.playback.proxyJob = null;
    if (proxyKey() !== key) return;
    if (r.status === "done") {
      S.playback.proxy = r.result || {};
      setStatus(`${S.playback.proxy.label || "Playback proxy ready"}. ` +
        `${S.playback.proxy.audio_note || ""}`);
    } else {
      S.playback.proxyError = r.error || r.stage || "cancelled";
      setStatus(`Playback proxy ${r.status}: ` +
        `${S.playback.proxyError} — frame-stepping stills.`, "warn");
    }
    render();
  } catch (err) {
    S.playback.proxyJob = null;
    S.playback.proxyError = err.message;
    render();
  }
}
async function cancelProxy() {
  if (!S.playback.proxyJob) return;
  try {
    await api("POST", "/api/job/cancel",
      { id: S.playback.proxyJob });
    setStatus("Cancelling playback proxy build…", "warn");
  } catch (err) { setStatus(err.message, "error"); }
}
function proxyReady() {
  return !!(S.playback.proxy && S.playback.proxy.proxy_path &&
    S.playback.proxyFor === proxyKey());
}
function seekMediaToFrame() {
  // Frame-accurate: seek to the middle of the frame's interval so
  // the decoder lands inside exactly this frame, not a neighbour.
  const t = (S.frame + 0.5) / (currentFps() || 24);
  const v = $("#preview-video");
  if (v && proxyReady()) {
    try { v.currentTime = t; } catch (err) { /* not ready yet */ }
  }
  const a = $("#preview-audio");
  if (a && proxyReady() && S.playback.proxy.has_audio &&
      Math.abs((a.currentTime || 0) - t) > 0.25) {
    try { a.currentTime = t; } catch (err) { /* not ready yet */ }
  }
}
function syncMediaPlayback() {
  const v = $("#preview-video");
  const a = $("#preview-audio");
  [v, a].forEach((m) => {
    if (!m) return;
    m.playbackRate = S.playback.speed;
    m.loop = S.playback.loop;
    if (S.playing) {
      const p = m.play();
      if (p && p.catch) p.catch(() => { /* autoplay policy */ });
    } else m.pause();
  });
}
function stopPlayback() {
  S.playing = false;
  if (S.playTimer) { clearInterval(S.playTimer); S.playTimer = null; }
  if (S.playback.raf) {
    cancelAnimationFrame(S.playback.raf);
    S.playback.raf = null;
  }
  syncMediaPlayback();
}
function playbackTick(now) {
  if (!S.playing) return;
  const fps = currentFps() || 24;
  const count = frameCount();
  const elapsed = (now - S.playback.anchorMs) / 1000;
  let frame = S.playback.anchorFrame +
    Math.floor(elapsed * fps * S.playback.speed);
  if (frame >= count) {
    if (S.playback.loop) {
      frame = frame % count;
      S.playback.anchorMs = now;
      S.playback.anchorFrame = frame;
      seekMediaToFrameSoon(frame);
    } else {
      setFrame(count - 1, { light: true, fromClock: true });
      stopPlayback();
      render();
      if (S.section === "relight") refreshRelightPreview();
      if (S.section === "color") refreshColorPreview();
      if (S.section === "stage") refreshStagePreview();
      return;
    }
  }
  if (frame !== S.frame) {
    setFrame(frame, { light: true, fromClock: true });
  }
  S.playback.raf = requestAnimationFrame(playbackTick);
}
function seekMediaToFrameSoon(frame) {
  const t = (frame + 0.5) / (currentFps() || 24);
  ["#preview-video", "#preview-audio"].forEach((sel) => {
    const m = $(sel);
    if (m && proxyReady()) {
      try { m.currentTime = t; } catch (err) { /* not ready */ }
    }
  });
}
function togglePlayback() {
  if (S.playing) {
    stopPlayback();
    render();
    if (S.section === "relight") refreshRelightPreview();
    if (S.section === "color") refreshColorPreview();
    if (S.section === "stage") refreshStagePreview();
    if (S.section === "timeline") refreshTimelineFrame();
    return;
  }
  if (frameCount() <= 1) {
    setStatus("One frame loaded — nothing to play.", "warn");
    return;
  }
  if (S.frame >= frameCount() - 1 && !S.playback.loop) S.frame = 0;
  S.playing = true;
  S.playback.anchorMs = performance.now();
  S.playback.anchorFrame = S.frame;
  render();
  seekMediaToFrame();
  syncMediaPlayback();
  S.playback.raf = requestAnimationFrame(playbackTick);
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
  S.passModels = st.pass_models || {};
  S.modelChoices = (st.settings && st.settings.model_choices) || {};
  S.presets = st.presets || [];
  S.customPresets = st.custom_preset_settings || {};
  S.exportPresets = st.export_presets || [];
  S.history = st.history || [];
  S.models = st.models || [];
  S.diskUsage = st.disk_usage || null;
  S.gpu = st.gpu || null; S.builds = st.builds || (st.gpu && st.gpu.builds) || []; S.devices = st.devices || null;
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
      stage: "Starting…", cancellable: !!r.cancellable, onDone,
      detail: "", log_tail: [], stall: false,
      last_output_age_s: 0 };
    if (kind === "install-cuda-torch") {
      S.cudaJob = { status: "running", percent: 0,
        stage: "Checking what's already installed…", detail: "",
        log_tail: [], stall: false, last_output_age_s: 0 };
    }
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
    const r = await api("GET", `/api/job?id=${encodeURIComponent(job.id)}`,
      {}, { allowErrorField: true });
    if (r.error && !r.status) throw new Error(r.error);
    job.pollFailures = 0;
    if (S.activeJob !== job) return;
    job.percent = Math.max(job.percent || 0, r.percent || 0);
    job.stage = r.stage || "";
    job.detail = r.detail || job.detail || "";
    if (Array.isArray(r.log_tail)) job.log_tail = r.log_tail;
    job.stall = !!r.stall;
    job.last_output_age_s = r.last_output_age_s || 0;
    job.elapsed_s = r.elapsed_s || r.elapsed_seconds || 0;
    job.indeterminate = !!r.indeterminate;
    job.phase = r.phase || "";
    job.pkg_index = r.pkg_index || 0;
    job.pkg_count = r.pkg_count || 0;
    job.pkg_current = r.pkg_current || "";
    if (job.kind === "install-cuda-torch") {
      S.cudaJob = { status: r.status, percent: job.percent,
        stage: job.stage, detail: job.detail,
        log_tail: job.log_tail, stall: job.stall,
        last_output_age_s: job.last_output_age_s,
        elapsed_s: job.elapsed_s,
        indeterminate: job.indeterminate, phase: job.phase,
        pkg_index: job.pkg_index, pkg_count: job.pkg_count,
        pkg_current: job.pkg_current,
        error: r.error || "" };
    }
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
      if (S.cudaRetryPending && job.kind === "install-cuda-torch") {
        S.cudaRetryPending = false;
        startCudaInstall(false);
      }
    } else {
      setStatus(`${job.label} failed: ${r.error || r.stage || "unknown error"}`,
        "error");
      render();
    }
  } catch (err) {
    if (S.activeJob === job) {
      // Transient poll failure (engine busy/restarting) is not a
      // lost job: retry a few times before saying so. A known
      // job failure arrives as status:"error" above, never here.
      job.pollFailures = (job.pollFailures || 0) + 1;
      if (job.pollFailures <= 8) {
        setStatus(`Reconnecting to ${job.label}… ` +
          `(${job.pollFailures}/8)`, "warn");
        setTimeout(pollJob, 700);
        return;
      }
      S.activeJob = null;
      if (job.kind === "install-cuda-torch") {
        S.cudaJob = { ...(S.cudaJob || {}), status: "error",
          error: err.message };
      }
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
  if (S.cudaInstallRunning && bridge && bridge.cancelCudaInstall) {
    await bridge.cancelCudaInstall();
    setStatus("Cancelling CUDA runtime install — Retry resumes " +
      "from the pip cache.", "warn");
    return;
  }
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
        ${job.stall ? `<div class="small" data-progress-stall
          style="color:var(--warn,#c80)">No output for
          ${esc(job.last_output_age_s)}s — network/antivirus/lock
          may be stalling; Cancel then Retry resumes from pip
          cache.</div>` : `<div class="small" data-progress-stall
          style="display:none"></div>`}
        ${(job.log_tail || []).length ? `<details
          data-progress-log><summary class="small muted">Install
          log (last ${job.log_tail.length} lines)</summary>
          <pre class="mono small" data-progress-logtail
          style="white-space:pre-wrap;max-height:160px;overflow:auto">${
          esc(job.log_tail.join("\n"))}</pre></details>` : ""}
      </div>
      <div class="progress-track"><div class="progress-fill${
        job.indeterminate ? " indeterminate" : ""}"
        data-progress-fill style="width:${clamp(job.percent, 0, 100)}%"></div></div>
      <span class="mono small" data-progress-pct>${Math.round(job.percent)}%</span>
      <span class="small muted" data-progress-elapsed>${
        job.elapsed_s ? "elapsed " + fmtElapsed(job.elapsed_s) : ""}</span>
      ${job.cancellable
        ? `<button class="btn btn-sm" data-action="cancel-job">Cancel</button>`
        : ""}
      ${job.kind === "install-cuda-torch" && job.stall
        ? `<button class="btn btn-sm"
             data-action="install-cuda-retry">Retry</button>` : ""}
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
  $$("[data-cuda-stage]").forEach((el) => {
    el.textContent = job.stage; });
  $$("[data-cuda-fill]").forEach((el) => {
    el.style.width = `${clamp(job.percent, 0, 100)}%`; });
  $$("[data-cuda-pct]").forEach((el) => {
    el.textContent = `${Math.round(job.percent)}%`; });
  $$("[data-cuda-elapsed]").forEach((el) => {
    el.textContent = `${job.phase ? job.phase + " · " : ""}` +
      `elapsed ${fmtElapsed(job.elapsed_s)} · last output ` +
      `${job.last_output_age_s || 0}s ago` +
      (job.indeterminate
        ? " · unpacking (bar shimmers, percent resumes after)"
        : ""); });
  $$("[data-progress-elapsed]").forEach((el) => {
    el.textContent = job.elapsed_s
      ? "elapsed " + fmtElapsed(job.elapsed_s) : ""; });
  $$("[data-cuda-fill],[data-progress-fill]").forEach((el) => {
    el.classList.toggle("indeterminate", !!job.indeterminate); });
  $$("[data-cuda-logtail]").forEach((el) => {
    el.textContent = (job.log_tail || []).join("\n"); });
  $$("[data-progress-logtail]").forEach((el) => {
    el.textContent = (job.log_tail || []).join("\n"); });
  $$("[data-progress-stall]").forEach((el) => {
    el.style.display = job.stall ? "" : "none";
    if (job.stall) el.textContent = `No output for ` +
      `${job.last_output_age_s}s — network/antivirus/lock may ` +
      `be stalling; Cancel then Retry resumes from pip cache.`;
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
  if (id === "export") ensurePiecePreviews();
  if (id === "color") ensureLookPreviews();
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
  renderShortcuts();
  afterRender();
  if (!reducedMotion() && window.anime && window.anime.animate) {
    try {
      window.anime.animate("#workspace > *", {
        opacity: [0.4, 1], duration: 160, ease: "outQuad" });
    } catch (err) { /* motion is decoration only */ }
  }
}

const SHORTCUTS = [
  ["Space", "Play / pause"], ["← / →", "Step frame (Shift = 10)"],
  [", / .", "Step frame back / forward"],
  ["Home / End", "First / last frame"], ["L", "Loop on/off"],
  ["1–8", "Switch section"],
  ["Ctrl+O", "Open clip"], ["Ctrl+Shift+O", "Open job folder"],
  ["Ctrl+S", "Save chain to job (Color)"],
  ["Ctrl+Z", "Undo (chain in Color, timeline in Timeline)"],
  ["Ctrl+Shift+Z / Ctrl+Y", "Redo"],
  ["Delete", "Remove selected tool / layer"],
  ["Alt+↑ / Alt+↓", "Reorder selected tool"],
  ["\\ (hold)", "Before/after in Color"],
  ["?", "This shortcuts list"], ["Esc", "Close menu / list"],
];
function renderShortcuts() {
  let root = $("#shortcuts-root");
  if (!S.showShortcuts) { if (root) root.innerHTML = ""; return; }
  if (!root) {
    root = document.createElement("div");
    root.id = "shortcuts-root";
    document.body.appendChild(root);
  }
  root.innerHTML = `<div class="shortcuts-backdrop"
      data-action="shortcuts-close">
    <div class="shortcuts-card" role="dialog"
      aria-label="Keyboard shortcuts">
      <div class="panel-title">Keyboard shortcuts</div>
      ${SHORTCUTS.map(([k, label]) => `<div class="kv">
        <span class="k mono">${esc(k)}</span>
        <span class="v">${esc(label)}</span></div>`).join("")}
      <button class="btn btn-sm" data-action="shortcuts-close">
        Close (Esc)</button>
    </div></div>`;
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
  // ONE media element, ever. The old shell rendered a hidden
  // <video> AND the still in the same grid stage; .preview-media
  // {display:block} overrode [hidden], so both showed stacked --
  // John's duplicated image below a black band (2026-12-25).
  const useProxy = opts.allowVideo && proxyReady() && !opts.imgPath;
  const w = (S.job && S.job.info.width) || (S.clip && S.clip.width);
  const h = (S.job && S.job.info.height) || (S.clip && S.clip.height);
  const aspect = w && h
    ? ` style="aspect-ratio:${w}/${h};--ar:${(w / h).toFixed(4)}"` : "";
  const media = useProxy
    ? `<video id="preview-video" class="preview-media"
         src="${esc(fileUrl(S.playback.proxy.proxy_path))}"
         preload="auto" playsinline
         aria-label="Playback proxy preview"></video>`
    : `<img class="preview-media ${opts.checker ? "preview-checker" : ""}"
        data-source-img ${opts.imgPath ? "" : "data-source-frame"}
        src="${esc(fileUrl(imgPath, opts.bust))}"
        alt="${esc(opts.alt || "Preview frame")}">`;
  return `<div class="preview-wrap">
    <div class="preview-stage" data-preview-stage${aspect}>
      ${media}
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
  const pb = S.playback;
  const proxyLabel = pb.proxyJob
    ? `<span class="proxy-label" data-proxy-progress>` +
      `Building playback proxy… ${Math.round(pb.proxyPercent)}%</span>` +
      `<button class="btn btn-ghost btn-sm" data-action="proxy-cancel">` +
      `Cancel</button>`
    : proxyReady()
      ? `<span class="proxy-label" title="${esc(pb.proxy.audio_note || "")}">` +
        `${esc(pb.proxy.label || "Playback proxy")}</span>`
      : pb.proxyError
        ? `<span class="proxy-label warn" title="${esc(pb.proxyError)}">` +
          `Proxy unavailable — frame-stepping stills (silent)</span>`
        : `<span class="proxy-label">Frame-stepping stills</span>`;
  // In Generate the proxy <video> carries audio; in every other
  // studio a hidden <audio> on the same proxy keeps sound in sync
  // with the studio preview image. (audio tag emitted always when
  // proxy has audio and section is not generate-with-video; the
  // generate view re-renders transport after preview, so check by
  // section instead of DOM.)
  const audioTag = proxyReady() && pb.proxy.has_audio &&
      S.section !== "generate"
    ? `<audio id="preview-audio" preload="auto"
         src="${esc(fileUrl(pb.proxy.proxy_path))}"></audio>` : "";
  return `<div class="transport">${audioTag}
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
    <button class="icon-btn ${pb.loop ? "active" : ""}"
      data-action="play-loop" aria-pressed="${pb.loop}"
      aria-label="Loop playback" title="Loop (L)">${icon("repeat")}</button>
    <select data-bind="play-speed" aria-label="Playback speed"
      title="Playback speed" style="width:auto;min-height:30px">
      ${[0.25, 0.5, 1, 1.5, 2].map((v) =>
        `<option value="${v}" ${pb.speed === v ? "selected" : ""}>` +
        `${v}×</option>`).join("")}
    </select>
    <input type="range" min="0" max="${Math.max(0, count - 1)}" step="1"
      value="${S.frame}" data-transport-range aria-label="Frame">
    <span class="frame-readout" data-frame-readout>
      Frame ${S.frame + 1} / ${count} · ${timecode(S.frame)}</span>
    ${proxyLabel}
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
    video_codec: S.output.codec, video_crf: S.output.crf,
    device: S.settings.device || "auto",
    onnx_provider: S.settings.onnx_provider || "auto",
    onnx_fp16: S.settings.onnx_fp16 === true,
    torch_device: S.settings.torch_device || "auto" };
  if (S.selectedPasses) body.passes = Array.from(S.selectedPasses);
  if (Object.keys(S.modelChoices).length) {
    body.model_choices = { ...S.modelChoices };
  }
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

function fmtBytes(n) {
  if (!n) return "0 B";
  if (n >= 1073741824) return `${(n / 1073741824).toFixed(2)} GB`;
  if (n >= 1048576) return `${Math.round(n / 1048576)} MB`;
  return `${Math.max(1, Math.round(n / 1024))} KB`;
}
function passModelHtml(passId) {
  const info = S.passModels[passId];
  if (!info) return `<p class="small muted">Model choices ` +
    `unavailable — check System.</p>`;
  const rows = info.options.map((o) => {
    const chosen = (S.modelChoices[passId] || info.selected) === o.id;
    return `<div class="row ${chosen ? "selected" : ""}"
        ${o.selectable ? `data-action="select-pass-model"
          data-pass="${esc(passId)}" data-model="${esc(o.id)}"
          role="radio" aria-checked="${chosen}" tabindex="0"` : ""}>
      <div class="row-main">
        <div class="row-name">${chosen ? "● " : "○ "}${esc(o.name)}</div>
        <div class="row-desc">${esc(o.license || "no licence needed")}
          · ${esc(o.profile)} profile
          · ${o.installed ? fmtBytes(o.size_bytes) + " on disk"
             : esc(o.state)}
          ${o.commercial && o.commercial !== "yes"
            ? `· commercial: ${esc(o.commercial)}` : ""}</div>
        ${o.reason ? `<div class="small" style="color:var(--warn)">
          ${esc(o.reason)}</div>` : ""}
      </div>
      ${o.downloadable ? `<button class="btn btn-sm"
          data-action="download-model" data-model="${esc(o.id)}"
          data-pass="${esc(passId)}">Download</button>` : ""}
    </div>`;
  }).join("");
  return `<div class="panel-title">Model for this pass</div>
    ${info.note ? `<p class="small muted">${esc(info.note)}</p>` : ""}
    <div class="row-list" role="radiogroup"
      aria-label="Model for ${esc(passId)} pass">${rows}</div>
    <p class="small muted">Only downloaded, wired models are
      selectable. The choice governs Generate and is recorded in
      the job manifest provenance.</p>`;
}

function torchSwitchHtml() {
  const cur = S.settings.torch_device || "auto";
  const eff = S.devices && S.devices.torch ? S.devices.torch : {};
  return `<div class="field"><label>Torch device (Marigold)</label>
    <div class="seg" data-seg="torch-device">
      ${[["auto","Auto"],["cuda","CUDA"],["cpu","CPU"]].map(([v,l]) =>
        `<button data-value="${v}" class="${cur===v?"active":""}">${l}</button>`).join("")}
    </div>
    <p class="small muted">Selected: ${esc(cur)} · actual: ${esc(eff.device || "?")}${eff.fallback_reason ? " — " + esc(eff.fallback_reason) : ""}. Applies to the next Generate; ONNX alpha/depth unchanged.</p>
    <button class="btn btn-sm" data-action="restart-engine">Restart engine (use newly installed torch)</button></div>`;
}
function buildsHtml() {
  const rows = S.builds || [];
  if (!rows.length) return "";
  return `<div class="panel-title">Installed builds</div>` + rows.map((b) =>
    `<div class="row"><div class="row-main"><div class="row-name">${esc(b.name)} ${esc(b.version || "")}</div>
     <div class="row-desc">${esc(b.build || "")}${b.detail ? " · " + esc(b.detail) : ""}</div></div>
     <span class="badge ${b.installed ? "ok" : "warn"}">${b.installed ? "installed" : "missing"}</span></div>`).join("");
}
function fmtElapsed(sec) {
  sec = Math.max(0, Math.floor(sec || 0));
  return sec < 60 ? `${sec}s`
    : `${Math.floor(sec / 60)}m ${String(sec % 60).padStart(2, "0")}s`;
}
function cudaJobHtml() {
  const j = S.cudaJob;
  if (!j) return "";
  const running = j.status === "running";
  const failed = ["error", "cancelled"].includes(j.status);
  if (!running && !failed && !j.stall) return "";
  return `<div class="note ${j.stall || failed ? "warn" : "info"}"
      data-cuda-job>
    <strong>CUDA runtime install</strong>
    <div class="small" data-cuda-stage>${esc(j.stage || "")}</div>
    <div class="progress-track"><div class="progress-fill${
      j.indeterminate && running ? " indeterminate" : ""}"
      data-cuda-fill style="width:${clamp(j.percent || 0, 0, 100)}%">
      </div></div>
    <span class="mono small" data-cuda-pct>${Math.round(j.percent || 0)}%</span>
    <span class="small muted" data-cuda-elapsed>${
      j.phase ? esc(j.phase) + " · " : ""}elapsed ${
      fmtElapsed(j.elapsed_s)} · last output ${
      esc(j.last_output_age_s || 0)}s ago${
      j.indeterminate && running
        ? " · unpacking (bar shimmers, percent resumes after)"
        : ""}</span>
    ${j.stall ? `<div class="small" data-cuda-stall><strong>No
      progress for a while.</strong> Unpacking the last wheel can
      legitimately take minutes (antivirus scanning is common) —
      waiting is safe. Or Cancel then Retry: pip cache resumes
      and finished pieces stay installed.</div>` : ""}
    ${failed ? `<div class="small">${esc(j.error || j.stage || "")}
      Retry resumes from the pip cache — already-downloaded wheels
      are not fetched again.</div>` : ""}
    <div style="display:flex;gap:6px;margin-top:6px">
      ${running ? `<button class="btn btn-sm"
        data-action="cancel-job">Cancel</button>` : ""}
      ${j.stall || failed ? `<button class="btn btn-sm"
        data-action="install-cuda-retry">Retry</button>` : ""}
    </div>
    ${(j.log_tail || []).length ? `<details>
      <summary class="small muted">Install log (last
      ${j.log_tail.length} lines)</summary>
      <pre class="mono small" data-cuda-logtail
        style="white-space:pre-wrap;max-height:200px;overflow:auto">${
        esc(j.log_tail.join("\n"))}</pre></details>` : ""}
  </div>`;
}
let cudaProgressWired = false;
function wireCudaProgress() {
  if (cudaProgressWired || !bridge || !bridge.onCudaInstallProgress)
    return;
  cudaProgressWired = true;
  bridge.onCudaInstallProgress((payload) => {
    const d = payload.detail || {};
    const prev = S.cudaJob || {};
    S.cudaJob = { status: "running",
      percent: Math.max(prev.percent || 0,
        Math.round((payload.fraction || 0) * 100)),
      stage: payload.message || prev.stage || "",
      detail: d.detail || payload.message || "",
      log_tail: Array.isArray(d.log_tail) ? d.log_tail
        : (prev.log_tail || []),
      stall: !!d.stall,
      last_output_age_s: d.last_output_age_s || 0,
      elapsed_s: d.elapsed_s || prev.elapsed_s || 0,
      indeterminate: !!d.indeterminate, phase: d.phase || "",
      pkg_index: d.pkg_index || 0, pkg_count: d.pkg_count || 0,
      pkg_current: d.pkg_current || "", error: "" };
    // Update in place; a full render every heartbeat would lose
    // scroll/selection while the install runs for minutes.
    $$("[data-cuda-stage]").forEach((el) => {
      el.textContent = S.cudaJob.stage; });
    $$("[data-cuda-fill]").forEach((el) => {
      el.style.width = `${clamp(S.cudaJob.percent, 0, 100)}%`;
      el.classList.toggle("indeterminate",
        !!S.cudaJob.indeterminate); });
    $$("[data-cuda-pct]").forEach((el) => {
      el.textContent = `${Math.round(S.cudaJob.percent)}%`; });
    $$("[data-cuda-logtail]").forEach((el) => {
      el.textContent = (S.cudaJob.log_tail || []).join("\n"); });
    if (S.cudaJob.stall) render();
  });
}
async function startCudaInstall(force) {
  // Isolated helper route (Electron): main stops the engine so
  // pip can replace locked torch/onnxruntime DLLs, installs,
  // restarts the engine. Browser fallback keeps the engine job.
  if (bridge && bridge.installCudaRuntime) {
    if (S.activeJob || S.cudaInstallRunning) {
      setStatus("Another job is already running — wait for it " +
        "or cancel it first.", "warn");
      return;
    }
    wireCudaProgress();
    S.cudaInstallRunning = true;
    S.cudaJob = { status: "running", percent: 0,
      stage: "Stopping engine for isolated install…",
      detail: "", log_tail: [], stall: false,
      last_output_age_s: 0, elapsed_s: 0, error: "" };
    setStatus("Installing CUDA runtime in isolation " +
      "(engine stopped, restarts after)…");
    render();
    try {
      const r = await bridge.installCudaRuntime(!!force);
      const result = r.result || {};
      S.cudaJob = { ...(S.cudaJob || {}),
        status: r.cancelled ? "cancelled"
          : (r.ok ? "done" : "error"),
        percent: r.ok ? 100 : (S.cudaJob.percent || 0),
        stage: r.ok ? (result.headline || "CUDA ready")
          : (r.error || "CUDA install failed"),
        error: r.error || "",
        log_tail: (r.log_tail && r.log_tail.length)
          ? r.log_tail : (S.cudaJob.log_tail || []) };
      S.system.check = null;
      await loadStatus();
      if (r.ok) {
        setStatus(result.already
          ? `Already installed — CUDA ready: ${result.detail || ""} Nothing downloaded.`
          : `CUDA runtime installed and verified: ${result.detail || ""}`);
      } else {
        setStatus(`Install CUDA runtime failed: ${r.error || "unknown error"}`,
          "error");
      }
      render();
      if (S.gpu) setStatus(
        `${r.ok ? "" : "Partial state — "}After engine restart: ${S.gpu.headline}`,
        S.gpu.blockers && S.gpu.blockers.length ? "warn" : "");
    } catch (err) {
      S.cudaJob = { ...(S.cudaJob || {}), status: "error",
        error: err.message, stage: err.message };
      setStatus(`Install CUDA runtime failed: ${err.message}`,
        "error");
      render();
    } finally {
      S.cudaInstallRunning = false;
    }
    return;
  }
  await startJob("install-cuda-torch", force ? { force: true } : {},
    force ? "Force reinstall CUDA runtime" : "Install CUDA runtime",
    async (result) => {
      setStatus(result.already
        ? `Already installed — CUDA ready: ${result.detail || result.headline || ""} Nothing downloaded.`
        : `CUDA runtime installed, verified=${result.verified}: ` +
          `${result.detail || ""} ${result.note || ""}`,
        result.verified || result.already ? "" : "warn");
      S.system.check = null;
      // Already-installed too: restart so a stale CPU torch import
      // in this engine is replaced, then refresh the headline.
      if (bridge && bridge.restartEngine) {
        try { await bridge.restartEngine(); } catch (e) { /* named below */ }
      }
      await loadStatus(); render();
      if (S.gpu) setStatus(`After engine restart: ${S.gpu.headline}`,
        S.gpu.blockers && S.gpu.blockers.length ? "warn" : "");
    });
}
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
    <div class="field"><label>GPU</label>
      <div class="note ${S.gpu && S.gpu.cuda_ready ? "info" : "warn"}">
        <strong>${esc((S.gpu && S.gpu.headline) ||
          "GPU probe unavailable")}</strong>
        ${S.gpu && S.gpu.defaults
          ? `<div class="small muted">${esc(S.gpu.defaults.note)}</div>`
          : ""}
        ${((S.gpu && S.gpu.blockers) || []).map((b) =>
          `<div class="small">${esc(b.cause)}<br>
           <strong>Fix:</strong> ${esc(b.fix)}</div>`).join("")}
        ${((S.gpu && S.gpu.blockers) || []).some(
            (b) => b.action === "install-cuda-torch")
          ? `<button class="btn btn-sm"
               data-action="install-cuda-torch">
               Install CUDA runtime (checks first, installs only
               what's missing)</button>` : ""}
        ${cudaJobHtml()}
      </div></div>
    ${torchSwitchHtml()}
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
      <div class="small muted">${esc(selected.description)}</div></div>
      ${passModelHtml(selected.id)}` : ""}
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
      ${recentMediaHtml()}
      ${history ? `<div class="panel-title">Recent jobs</div>
        <div class="row-list">${history}</div>` : ""}
    </div></aside>
    <section class="centre">
      ${previewHtml({ allowVideo: true,
        banner: S.clip && (S.clip.warnings || [])[0] ? S.clip.warnings[0] : "",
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
    wrap: 0.4, kind: "point", role: name, x: 0, y: 0,
    cone_angle: 45, cone_softness: 0.4, link: "both",
    area_size: 1, sun_angle: 5, gobo_pattern: "none",
    gobo_strength: 0, gobo_angle: 0, gobo_scale: 1,
    gobo_softness: 0.35, gobo_image: "" }));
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
async function doRelightPreview(fast) {
  if (!S.job || !S.relightSettings) return;
  const token = ++refreshRelightPreview.token;
  try {
    const r = await api("POST", "/api/relight-frame", {
      job_dir: S.job.dir, frame: S.frame,
      settings: S.relightSettings,
      preview_width: fast ? 384 : 960,
      fast_preview: !!fast });
    S.relightPreviewMs = r.elapsed_ms;
    S.relightPreviewMode = r.preview_mode || (fast
      ? "fast-drag" : "full");
    if (token !== refreshRelightPreview.token) return;
    S.relightPreview = r.path;
    S.relightDerived = r.derived || [];
    S.relightWarnings = warnList(r.warnings)
      .concat((r.settings_warnings || []).map(
        (w) => `Settings adjusted: ${w}`));
    if (S.section === "relight") {
      const img = $("[data-source-img]");
      if (S.playing && img) img.src = fileUrl(r.path, true);
      else if (!S.playing) render();
    }
  } catch (err) {
    if (token === refreshRelightPreview.token) {
      setStatus(`Relight preview: ${err.message}`, "error");
    }
  }
}
const refreshRelightFull = debounce(
  () => doRelightPreview(false), 220);
const refreshRelightFast = debounce(
  () => doRelightPreview(true), 30);
function refreshRelightPreview(fast) {
  if (fast) refreshRelightFast();
  else refreshRelightFull();
}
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
        <div class="row-desc">${esc(l.kind || "point")} ·
          ${esc(l.role || l.name)} · Az ${Math.round(l.azimuth || 0)}° ·
          El ${Math.round(l.elevation || 0)}° ·
          ${Number(l.intensity || 0).toFixed(2)}×${
          l.gobo_pattern && l.gobo_pattern !== "none"
            ? ` · gobo ${esc(l.gobo_pattern)}` : ""}</div>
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
    <div class="field"><label>Type (Blender-style)</label>
      <select data-bind="light-kind">
        ${[["point", "Point"], ["spot", "Spot"], ["sun", "Sun"],
           ["area", "Area"], ["rim", "Rim (grazing)"]]
          .map(([v, label]) => `<option value="${v}"
            ${(light.kind || "point") === v ? "selected" : ""}>
            ${label}</option>`).join("")}
      </select></div>
    <div class="field"><label>Role</label>
      <select data-bind="light-role">
        ${["key", "fill", "rim", "back", "custom"]
          .map((v) => `<option value="${v}"
            ${(light.role || light.name) === v ? "selected" : ""}>
            ${v}</option>`).join("")}
      </select></div>
    ${light.kind === "spot"
      ? sliderRow("light:cone_angle", "Cone angle°",
          light.cone_angle ?? 45, 5, 90, 1) +
        sliderRow("light:cone_softness", "Cone softness",
          light.cone_softness ?? 0.4, 0, 1, 0.01) : ""}
    ${light.kind === "area"
      ? sliderRow("light:area_size", "Area size",
          light.area_size ?? 1, 0.1, 6, 0.05) : ""}
    ${light.kind === "sun"
      ? sliderRow("light:sun_angle", "Sun angle°",
          light.sun_angle ?? 5, 0, 45, 0.5) : ""}
    <div class="panel-title">Gobo (this light)</div>
    <div class="field"><label>Pattern</label>
      <select data-bind="light-gobo">
        ${["none", "blinds", "window", "foliage", "caustics",
           "grid", "custom"].map((v) =>
          `<option value="${v}"
            ${(light.gobo_pattern || "none") === v
              ? "selected" : ""}>${v}</option>`).join("")}
      </select></div>
    ${sliderRow("light:gobo_strength", "Gobo strength",
      light.gobo_strength || 0, 0, 1, 0.01)}
    ${sliderRow("light:gobo_angle", "Gobo angle°",
      light.gobo_angle || 0, -90, 90, 1)}
    ${sliderRow("light:gobo_scale", "Gobo scale",
      light.gobo_scale ?? 1, 0.2, 4, 0.05)}
    ${sliderRow("light:gobo_softness", "Gobo softness",
      light.gobo_softness ?? 0.35, 0, 1, 0.01)}
    ${!["key", "fill", "rim", "back"].includes(light.name)
      ? `<button class="btn btn-sm btn-danger"
           data-action="delete-light">Delete light</button>`
      : `<p class="small muted">Canonical rig light — disable
           it with its toggle instead of deleting.</p>`}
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
        <span class="card-sub">${esc(l.kind || "point")} ·
          ${esc(l.role || l.name)} · Az ${Math.round(l.azimuth || 0)}° ·
          El ${Math.round(l.elevation || 0)}° ·
          ${Number(l.intensity || 0).toFixed(2)}×${
          l.gobo_pattern && l.gobo_pattern !== "none"
            ? ` · gobo ${esc(l.gobo_pattern)}` : ""}</span>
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
             <div class="panel-title">Add light</div>
             <div style="display:flex;gap:6px;flex-wrap:wrap">
               ${["sun", "area", "spot", "point"].map((kind) =>
                 `<button class="btn btn-sm" data-action="add-light"
                    data-kind="${kind}">+ ${kind}</button>`).join("")}
             </div>
             <p class="small muted">Drag a light handle on the image —
               azimuth/elevation follow the pointer 1:1. Drag
               preview is downscaled diffuse (fast); the full
               render lands on release.${
               S.relightPreviewMs != null
                 ? ` Last preview ${S.relightPreviewMs}ms ` +
                   `(${esc(S.relightPreviewMode || "full")}).`
                 : ""}</p>`}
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

function rigKeyLight() {
  const lights = ((S.relightSettings || {}).lights || [])
    .filter((l) => l.enabled);
  return lights.find((l) => (l.role || l.name) === "key") ||
    lights.find((l) => l.name === "key") || lights[0] || null;
}
function stageBody() {
  const st = S.stage;
  const key = rigKeyLight();
  const body = {
    plate: st.plate, frame: S.frame,
    scale: st.scale, center_x: st.centerX, bottom_y: st.bottomY,
    shadow_opacity: st.shadowOpacity,
    shadow_softness: st.shadowSoftness,
    shadow_length: st.shadowLength,
    shadow_direction: st.shadowDirection,
    shadow_contact: st.shadowContact,
    shadow_floor: st.shadowFloor,
    shadow_color: st.shadowColor || undefined,
    rim_strength: st.rimStrength,
    stage_options: {
      color_match: st.colorMatch,
      temperature_match: st.temperatureMatch,
      brightness_match: st.brightnessMatch,
      saturation_match: st.saturationMatch,
      blend_screen: st.blendScreen,
      blend_multiply: st.blendMultiply,
      blend_overlay: st.blendOverlay,
    },
  };
  if (st.rigFollow && key) {
    // Shadow direction/colour/opacity + rim follow the
    // Relight rig's key light (role=key).
    body.rig_light = { azimuth: key.azimuth || 315,
      elevation: key.elevation || 45, color: key.color,
      intensity: key.intensity || 1.6,
      role: key.role || "key", kind: key.kind || "point" };
  } else if (key) {
    const az = (key.azimuth || 315) * Math.PI / 180;
    const el = (key.elevation || 45) * Math.PI / 180;
    body.light_position = [Math.sin(az) * Math.cos(el),
      Math.sin(el), Math.cos(az) * Math.cos(el)];
  }
  if (st.characterIsJob) body.job_dir = st.character;
  else body.character = st.character;
  return body;
}
const refreshStagePreview = debounce(async () => {
  const st = S.stage;
  if (!st.character || !st.plate) { st.preview = null; return; }
  const body = stageBody();
  try {
    const r = await api("POST", "/api/stage", body);
    st.preview = r.path;
    st.warnings = warnList(r.warnings);
    if (S.section === "stage") {
      const img = $("[data-source-img]");
      if (S.playing && img) img.src = fileUrl(r.path, true);
      else if (!S.playing) render();
    }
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
    ${sliderRow("stage:shadowOpacity", "Shadow opacity", st.shadowOpacity, 0, 1, 0.01)}
    ${sliderRow("stage:shadowSoftness", "Softness", st.shadowSoftness, 0, 40, 0.5)}
    ${sliderRow("stage:shadowLength", "Shadow length", st.shadowLength, 0.1, 3, 0.05)}
    ${sliderRow("stage:shadowDirection", "Direction offset°", st.shadowDirection, -90, 90, 1)}
    ${sliderRow("stage:shadowContact", "Contact", st.shadowContact, 0, 2, 0.05)}
    ${sliderRow("stage:shadowFloor", "Floor offset", st.shadowFloor, -0.2, 0.4, 0.01)}
    <div class="slider-row"><label>Shadow colour</label>
      <input type="color" value="${esc(st.shadowColor || "#334466")}"
        data-color="stage:shadowColor">
      <button class="btn btn-sm" data-action="stage-shadow-auto">
        Auto (rig)</button></div>
    ${sliderRow("stage:rimStrength", "Rim", st.rimStrength, 0, 2, 0.01)}
    <label class="check-row">
      <input type="checkbox" data-stage-toggle="rigFollow"
        ${st.rigFollow ? "checked" : ""}>
      Shadow + rim follow Relight rig key (direction, colour,
      intensity)</label>
    <div class="panel-title">Colour match (character → plate)</div>
    ${sliderRow("stage:colorMatch", "Colour match", st.colorMatch, 0, 1, 0.01)}
    ${sliderRow("stage:temperatureMatch", "Temperature", st.temperatureMatch, -1, 1, 0.01)}
    ${sliderRow("stage:brightnessMatch", "Brightness", st.brightnessMatch, -1, 1, 0.01)}
    ${sliderRow("stage:saturationMatch", "Saturation", st.saturationMatch, -1, 1, 0.01)}
    <div class="panel-title">Blend character</div>
    ${sliderRow("stage:blendScreen", "Screen", st.blendScreen, 0, 1, 0.01)}
    ${sliderRow("stage:blendMultiply", "Multiply", st.blendMultiply, 0, 1, 0.01)}
    ${sliderRow("stage:blendOverlay", "Overlay", st.blendOverlay, 0, 1, 0.01)}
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
  const body = { ...stageBody(), out };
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
  S.chainRedo = [];
}
function undoChain() {
  const prev = S.chainUndo.pop();
  if (!prev) { toast("Nothing to undo in the chain."); return; }
  S.chainRedo.push(JSON.stringify(S.chain));
  S.chain = JSON.parse(prev);
  S.selectedChainUid = (S.chain[0] || {}).uid || null;
  toast(`Undone — ${S.chain.length} tool(s) in chain.`);
  render(); refreshColorPreview();
}
function redoChain() {
  const next = S.chainRedo.pop();
  if (!next) { toast("Nothing to redo in the chain."); return; }
  S.chainUndo.push(JSON.stringify(S.chain));
  S.chain = JSON.parse(next);
  S.selectedChainUid = (S.chain[0] || {}).uid || null;
  toast(`Redone — ${S.chain.length} tool(s) in chain.`);
  render(); refreshColorPreview();
}
function pushTimelineUndo() {
  if (!S.timeline.doc) return;
  S.timelineUndo.push(JSON.stringify(S.timeline.doc));
  if (S.timelineUndo.length > 40) S.timelineUndo.shift();
  S.timelineRedo = [];
}
function undoTimeline() {
  const prev = S.timelineUndo.pop();
  if (!prev) { toast("Nothing to undo in the timeline."); return; }
  S.timelineRedo.push(JSON.stringify(S.timeline.doc));
  S.timeline.doc = JSON.parse(prev);
  toast("Timeline undone.");
  render(); validateTimeline(); refreshTimelineFrame();
}
function redoTimeline() {
  const next = S.timelineRedo.pop();
  if (!next) { toast("Nothing to redo in the timeline."); return; }
  S.timelineUndo.push(JSON.stringify(S.timeline.doc));
  S.timeline.doc = JSON.parse(next);
  toast("Timeline redone.");
  render(); validateTimeline(); refreshTimelineFrame();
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
/* Live colour preview (v0.318.0): slider/control drags render
   a 384px fast preview coalesced latest-wins (one in flight,
   one pending — never a queue of stale frames), release renders
   960px. Identical stack+frame+width hits a small cache.
   Latency + mode are named in the transport. */
const colorPreviewCache = new Map();
let colorPreviewInFlight = false, colorPreviewPending = null;
async function runColorPreview(fast) {
  if (!S.chain.length) { S.colorPreview = null; return; }
  if (!S.job && !(S.clip && S.clip.framePath)) return;
  if (colorPreviewInFlight) { colorPreviewPending = fast; return; }
  const width = fast ? 384 : 960;
  const key = JSON.stringify([S.chain, S.frame, width,
    S.job ? S.job.dir : S.clip.framePath, S.colourMgmt]);
  const hit = colorPreviewCache.get(key);
  if (hit) {
    S.colorPreview = hit.path; S.colorScopes = hit.scopes;
    S.colorBeforeScopes = hit.beforeScopes;
    S.colorNotes = hit.notes; S.colorPreviewMs = 0;
    S.colorPreviewMode = fast ? "fast 384px (cached)"
      : "full 960px (cached)";
    const img = $("[data-source-img]");
    if (img && S.section === "color" && !S.colorBefore) {
      img.src = fileUrl(hit.path, true);
    }
    const ms = $("[data-color-preview-ms]");
    if (ms) ms.textContent = `preview ${S.colorPreviewMode} · 0ms`;
    return;
  }
  colorPreviewInFlight = true;
  const started = performance.now();
  const body = { stack: S.chain, preview_width: width,
    colour_mgmt: S.colourMgmt };
  if (S.job) { body.job_dir = S.job.dir; body.frame = S.frame; }
  else body.image = S.clip.framePath;
  try {
    const r = await api("POST", "/api/effects/apply", body);
    S.colorPreviewMs = Math.round(performance.now() - started);
    S.colorPreviewMode = fast ? "fast 384px" : "full 960px";
    S.colorPreview = r.path;
    S.colorNotes = warnList(r.notes);
    S.colorScopes = r.scopes || null;
    S.colorBeforeScopes = r.before_scopes || null;
    colorPreviewCache.set(key, { path: r.path, scopes: S.colorScopes,
      beforeScopes: S.colorBeforeScopes, notes: S.colorNotes });
    if (colorPreviewCache.size > 24) {
      colorPreviewCache.delete(colorPreviewCache.keys().next().value);
    }
    if (S.section === "color") {
      const img = $("[data-source-img]");
      if (img && !S.colorBefore) img.src = fileUrl(r.path, true);
      const ms = $("[data-color-preview-ms]");
      if (ms) {
        ms.textContent = `preview ${S.colorPreviewMode} · ` +
          `${S.colorPreviewMs}ms`;
      }
      const hist = $("[data-levels-hist]");
      if (hist) drawHistogram(hist, S.colorBeforeScopes || {});
      const scope = $("[data-scope='histogram']");
      if (scope && S.colorScopes) drawHistogram(scope, S.colorScopes);
    }
  } catch (err) {
    S.colorNotes = [err.message];
    if (S.section === "color") render();
  } finally {
    colorPreviewInFlight = false;
    if (colorPreviewPending !== null) {
      const pendingFast = colorPreviewPending;
      colorPreviewPending = null;
      runColorPreview(pendingFast);
    }
  }
}
const refreshColorPreviewFast = debounce(
  () => runColorPreview(true), 40);
function refreshColorPreview(fast) {
  if (fast) refreshColorPreviewFast();
  else {
    // Release wins: a queued fast drag preview must not land
    // after the full render and downgrade it.
    refreshColorPreviewFast.cancel();
    if (colorPreviewPending === true) colorPreviewPending = false;
    runColorPreview(false);
  }
}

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
      ? `<img src="${esc(fileUrl(S.lookThumbs[name], true))}" alt="">` : "";
    const presetThumb = (name) => S.presetThumbsColor &&
      S.presetThumbsColor[name]
      ? `<img src="${esc(fileUrl(S.presetThumbsColor[name], true))}"
          alt="">` : "";
    return search + `
      <p class="small muted">${S.looks.length} looks ·
        ${presets.length} starter looks (tool stacks).
        ${S.job || S.clip
          ? `<button class="btn btn-ghost btn-sm" data-action="look-thumbs"
               ${S.lookThumbsBusy ? "disabled" : ""}>
               ${S.lookThumbsBusy ? "Rendering…" : "Refresh previews on my frame"}</button>`
          : "Open a clip/job to preview looks on your frame."}</p>
      ${presets.length ? `<div class="panel-title">Starter looks (stacks)</div>
        <div class="look-grid">${presets.map((name) => `
          <button class="look-card" data-action="apply-stack-preset"
            data-preset="${esc(name)}">
            ${presetThumb(name)}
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
/* ---- Interactive colour controls (v0.318.0) ----
   Levels arrows, Curves points, LGG wheels, qualifier hue
   window, XY pads (vignette/CA/god-rays/shadow/balance) and the
   LUT folder browser. Every drag writes the same layer.params
   the engine renders and calls the fast live preview; release
   renders full width. No control is decorative. */
const CURVE_CHANNELS = [
  ["master", "RGB", "#F2F3F5"], ["red", "R", "#FF5A5A"],
  ["green", "G", "#4ADE80"], ["blue", "B", "#5A8CFF"]];
function curvePoints(layer, key, xMax, yMax) {
  const raw = layer.params[key];
  if (Array.isArray(raw) && raw.length >= 2) {
    return raw.map((p) => [Number(p[0]), Number(p[1])])
      .sort((a, b) => a[0] - b[0]);
  }
  return key === "master" || xMax === 1
    ? [[0, 0], [xMax, yMax === 1 ? 1 : yMax / 3]]
    : [[0, 1], [xMax, 1]];
}
function curveEditorHtml(layer, channels, xMax, yMax, yBase) {
  const active = channels.some(([k]) => k === S.curveChannel)
    ? S.curveChannel : channels[0][0];
  const lines = channels.map(([key, label, color]) => {
    const pts = curvePoints(layer, key, xMax, yMax);
    const d = pts.map(([x, y], i) =>
      `${i ? "L" : "M"}${(x / xMax * 100).toFixed(2)} ` +
      `${(100 - y / yMax * 100).toFixed(2)}`).join(" ");
    const dots = key === active ? pts.map(([x, y], i) =>
      `<circle class="curve-point" data-curve-point="${i}"
        data-curve-key="${key}" cx="${x / xMax * 100}"
        cy="${100 - y / yMax * 100}" r="3.2" fill="${color}"
        tabindex="0" role="slider"
        aria-label="${label} curve point ${i + 1}"></circle>`).join("")
      : "";
    return `<path d="${d}" fill="none" stroke="${color}"
      stroke-width="${key === active ? 2.2 : 1.2}"
      opacity="${key === active ? 1 : 0.55}"
      vector-effect="non-scaling-stroke"></path>${dots}`;
  }).join("");
  const baseY = 100 - (yBase / yMax * 100);
  return `<div class="curve-editor" data-curve-editor
      data-x-max="${xMax}" data-y-max="${yMax}">
    <div class="seg" role="tablist" aria-label="Curve channel">
      ${channels.map(([key, label, color]) =>
        `<button data-action="curve-channel" data-channel="${key}"
          class="${key === active ? "active" : ""}"
          style="color:${color}">${label}</button>`).join("")}
      <button data-action="curve-reset" title="Reset this channel">
        Reset</button>
    </div>
    <svg class="curve-svg" data-curve-svg viewBox="0 0 100 100"
      preserveAspectRatio="none" role="application"
      aria-label="Curve editor: drag points, click to add,
        right-click a point to remove">
      ${[25, 50, 75].map((v) =>
        `<line x1="${v}" y1="0" x2="${v}" y2="100" class="curve-grid"/>
         <line x1="0" y1="${v}" x2="100" y2="${v}" class="curve-grid"/>`)
        .join("")}
      <line x1="0" y1="${baseY}" x2="100" y2="${baseY}"
        class="curve-base"/>
      ${lines}
    </svg>
    <p class="micro faint">Drag points · click empty space to add ·
      right-click / double-click a point to remove.</p>
  </div>`;
}
function levelsHtml(layer) {
  const p = layer.params;
  const black = p.black ?? 0, white = p.white ?? 1;
  const mid = black + (p.midpoint ?? 0.5) * (white - black);
  const arrow = (name, x, label, cls) =>
    `<button class="levels-arrow ${cls}" data-levels-arrow="${name}"
      style="left:${clamp(x, 0, 1) * 100}%" title="${label}"
      aria-label="${label}"></button>`;
  return `<div class="levels-editor" data-levels-editor>
    <canvas class="levels-hist" data-levels-hist width="280"
      height="86"></canvas>
    <div class="levels-track" data-levels-track="input">
      ${arrow("black", black, "Input black point", "is-black")}
      ${arrow("midpoint", mid, "Midpoint (gamma)", "is-mid")}
      ${arrow("white", white, "Input white point", "is-white")}
    </div>
    <div class="levels-readout mono" data-levels-readout>
      in ${Math.round(black * 255)} · mid ${(p.midpoint ?? 0.5)
        .toFixed(2)} · ${Math.round(white * 255)}</div>
    <div class="levels-track is-output" data-levels-track="output">
      ${arrow("out_black", p.out_black ?? 0, "Output black", "is-black")}
      ${arrow("out_white", p.out_white ?? 1, "Output white", "is-white")}
    </div>
    <p class="micro faint">Drag the arrows (AE-style): black / gamma /
      white on the histogram, output range below.</p>
  </div>`;
}
const WHEELS = [
  ["lift", "Lift", 0.5], ["gamma", "Gamma", 1],
  ["gain", "Gain", 1], ["offset", "Offset", 0.5]];
function wheelHtml(layer, [key, label, scale]) {
  const r = layer.params[`${key}_r`] ?? 0;
  const g = layer.params[`${key}_g`] ?? 0;
  const b = layer.params[`${key}_b`] ?? 0;
  const mean = (r + g + b) / 3;
  const dx = clamp((r - b) / (2 * scale), -1, 1);
  const dy = clamp((g - (r + b) / 2) / (1.5 * scale), -1, 1);
  return `<div class="wheel-cell">
    <div class="wheel" data-wheel="${key}" data-wheel-scale="${scale}"
      role="slider" tabindex="0" aria-label="${label} colour wheel"
      title="${label}: drag toward a colour, double-click resets">
      <span class="wheel-dot" style="left:${50 + dx * 42}%;
        top:${50 - dy * 42}%"></span>
    </div>
    <div class="wheel-label">${label}</div>
    <input type="range" data-wheel-master="${key}"
      min="${key === "gamma" ? 0.2 : key === "gain" ? 0 : -0.5}"
      max="${key === "gamma" || key === "gain" ? 3 : 0.5}"
      step="0.01" value="${mean.toFixed(3)}"
      aria-label="${label} master">
  </div>`;
}
function xyPadHtml(layer, xKey, yKey, label, extra) {
  const x = layer.params[xKey] ?? 0.5, y = layer.params[yKey] ?? 0.5;
  return `<div class="xy-pad" data-xy-pad data-x-key="${xKey}"
      data-y-key="${yKey}" role="slider" tabindex="0"
      aria-label="${label}" title="${label}: drag the centre">
    ${extra || ""}
    <span class="xy-dot" style="left:${clamp(x, 0, 1) * 100}%;
      top:${clamp(y, 0, 1) * 100}%"></span>
    <span class="xy-label">${esc(label)}</span>
  </div>`;
}
function qualifierHtml(layer) {
  const p = layer.params;
  const center = (p.hue_center ?? 35) / 360;
  const width = clamp((p.hue_width ?? 70) / 360, 0.02, 1);
  return `<div class="qualifier-editor">
    <div class="hue-bar" data-hue-bar role="slider" tabindex="0"
      aria-label="Qualifier hue window">
      <span class="hue-window" data-hue-window
        style="left:${clamp(center - width / 2, 0, 1) * 100}%;
          width:${width * 100}%"></span>
      <span class="hue-center" data-hue-center
        style="left:${center * 100}%"></span>
    </div>
    <p class="micro faint">Drag the window to pick the hue range ·
      drag its edges to widen/narrow · Show mask (below) previews
      the selection.</p>
  </div>`;
}
function lutBrowserHtml(layer) {
  const lib = S.lutLib;
  const applied = layer.lut ? layer.lut.name : "";
  const cards = lib && lib.luts.length ? lib.luts.map((entry) => {
    const thumb = S.lutThumbs[entry.file];
    const err = entry.error || S.lutErrors[entry.file];
    return `<button class="lut-card ${applied === entry.name
        ? "selected" : ""}" data-action="lut-apply"
        data-lut-file="${esc(entry.file)}" ${err ? "disabled" : ""}
        title="${esc(err || entry.path)}">
      ${thumb ? `<img src="${esc(fileUrl(thumb, true))}" alt="">`
        : `<span class="lut-no-thumb">${err ? "bad .cube"
            : "no frame"}</span>`}
      <span class="look-name">${esc(entry.title || entry.name)}</span>
      <span class="micro faint">${entry.size
        ? `${entry.size}³` : ""}${applied === entry.name
        ? " · applied" : ""}${err ? ` · ${esc(err)}` : ""}</span>
    </button>`;
  }).join("") : "";
  return `<div class="lut-browser" data-lut-browser>
    <div style="display:flex;gap:6px;flex-wrap:wrap">
      <button class="btn btn-sm btn-primary" data-action="lut-find">
        ${icon("folder-open", "icon-sm")} Find LUT…</button>
      <button class="btn btn-sm" data-action="lut-open-folder">
        Open LUT Folder</button>
      <button class="btn btn-sm btn-ghost" data-action="lut-refresh">
        ${icon("refresh-cw", "icon-sm")} Refresh</button>
      ${layer.lut ? `<button class="btn btn-sm btn-ghost"
        data-action="lut-clear">Clear</button>` : ""}
    </div>
    <p class="small muted">${applied
      ? `Applied: <strong>${esc(applied)}</strong>. `
      : "No LUT applied yet. "}Drop .cube files into
      <span class="mono">${esc(lib ? lib.dir : "~/.amvfx/luts")}</span>
      — the list auto-syncs${S.job || S.clip
        ? " and previews render on your current frame" : ""}.</p>
    ${cards ? `<div class="look-grid">${cards}</div>`
      : `<div class="note">No .cube files in the LUT folder yet.
          <div style="margin-top:8px">
            <button class="btn btn-sm" data-action="lut-find">
              Find a LUT on this computer…</button>
            <button class="btn btn-sm" data-action="lut-open-folder">
              Open the folder to drop files in</button>
          </div></div>`}
  </div>`;
}
async function refreshLutLibrary(withPreviews) {
  try {
    const body = { action: withPreviews ? "previews" : "list",
      frame: S.frame };
    if (withPreviews) {
      if (S.job) body.job_dir = S.job.dir;
      else if (S.clip && S.clip.framePath) {
        body.image = S.clip.framePath;
      }
    }
    const r = await api("POST", "/api/luts", body);
    const changed = r.signature !== S.lutSig;
    S.lutLib = r; S.lutSig = r.signature;
    if (r.thumbs) S.lutThumbs = r.thumbs;
    if (r.errors) S.lutErrors = r.errors;
    return changed;
  } catch (err) {
    S.lutErrors = { _library: err.message };
    return false;
  }
}
const HANDLED_PARAMS = {
  "pass.levels": ["black", "white", "midpoint", "out_black",
    "out_white"],
  "colour.curves": ["master", "red", "green", "blue"],
  "colour.hue_vs": ["sat_points", "lum_points"],
  "colour.lift_gamma_gain": ["lift_r", "lift_g", "lift_b",
    "gamma_r", "gamma_g", "gamma_b", "gain_r", "gain_g", "gain_b",
    "offset_r", "offset_g", "offset_b"],
  "colour.qualifier": ["hue_center", "hue_width"],
  "colour.balance": ["temperature", "tint"],
  "fx.vignette": ["centre_x", "centre_y"],
  "fx.chromatic_aberration": ["centre_x", "centre_y"],
  "relight.god_rays": ["source_x", "source_y"],
  "fx.drop_shadow": ["offset_x", "offset_y"],
};
function specialControlHtml(layer) {
  switch (layer.effect_id) {
    case "pass.levels": return levelsHtml(layer);
    case "colour.curves":
      return curveEditorHtml(layer, CURVE_CHANNELS, 1, 1, 0);
    case "colour.hue_vs":
      return curveEditorHtml(layer,
        [["sat_points", "Hue→Sat", "#FF6B96"],
         ["lum_points", "Hue→Lum", "#FFD166"]], 360, 3, 1);
    case "colour.lift_gamma_gain":
      return `<div class="wheel-grid">${WHEELS.map((w) =>
        wheelHtml(layer, w)).join("")}</div>
        <p class="micro faint">Wheels: drag toward a colour;
          slider under each is its master (all channels).</p>`;
    case "colour.qualifier": return qualifierHtml(layer);
    case "colour.lut": return lutBrowserHtml(layer);
    case "colour.balance":
      return `<div class="xy-pad is-balance" data-xy-pad
          data-x-key="temperature" data-y-key="tint"
          data-x-range="-1,1" data-y-range="1,-1" role="slider"
          tabindex="0" aria-label="Temperature and tint pad"
          title="Drag: left cool / right warm, up green / down magenta">
        <span class="xy-dot" style="left:${50 +
          (layer.params.temperature ?? 0) * 42}%;top:${50 -
          (layer.params.tint ?? 0) * 42}%"></span>
        <span class="xy-label">Cool ↔ Warm · Tint</span></div>`;
    case "fx.vignette":
      return xyPadHtml(layer, "centre_x", "centre_y",
        "Vignette centre",
        `<span class="vignette-ellipse" style="width:${(layer
          .params.size ?? 0.7) * 100}%;height:${(layer.params.size
          ?? 0.7) * 100}%;left:${(layer.params.centre_x ?? 0.5)
          * 100}%;top:${(layer.params.centre_y ?? 0.5) * 100}%">
          </span>`);
    case "fx.chromatic_aberration":
      return xyPadHtml(layer, "centre_x", "centre_y",
        "Aberration centre");
    case "relight.god_rays":
      return xyPadHtml(layer, "source_x", "source_y", "Ray source");
    case "fx.drop_shadow":
      return `<div class="xy-pad" data-xy-pad data-x-key="offset_x"
          data-y-key="offset_y" data-x-range="-0.5,0.5"
          data-y-range="-0.5,0.5" role="slider" tabindex="0"
          aria-label="Shadow offset pad">
        <span class="xy-dot" style="left:${50 +
          (layer.params.offset_x ?? 0) * 84}%;top:${50 +
          (layer.params.offset_y ?? 0) * 84}%"></span>
        <span class="xy-label">Shadow offset</span></div>`;
    case "fx.grain":
      return `<canvas class="grain-swatch" data-grain-swatch
          width="280" height="54"></canvas>
        <p class="micro faint">Grain swatch at the current amount /
          size / mono — the frame preview carries the real grain.</p>`;
    default: return "";
  }
}
function selectedLayer() {
  return S.chain.find((l) => l.uid === S.selectedChainUid) || null;
}
function dragXY(el, ev, onMove, onUp) {
  ev.preventDefault();
  const rect = el.getBoundingClientRect();
  const width = rect.width || 260, height = rect.height || 260;
  const pos = (e) => [clamp((e.clientX - rect.left) / width, 0, 1),
    clamp((e.clientY - rect.top) / height, 0, 1)];
  onMove(...pos(ev), ev);
  const move = (e) => onMove(...pos(e), e);
  const up = (e) => {
    window.removeEventListener("pointermove", move);
    window.removeEventListener("pointerup", up);
    if (onUp) onUp(...pos(e), e);
  };
  window.addEventListener("pointermove", move);
  window.addEventListener("pointerup", up);
}
function wireColorControls() {
  const layer = selectedLayer();
  if (!layer || S.section !== "color") return;
  const hist = $("[data-levels-hist]");
  if (hist) drawHistogram(hist, S.colorBeforeScopes || S.colorScopes
    || {});
  const grain = $("[data-grain-swatch]");
  if (grain) {
    const ctx = grain.getContext("2d");
    if (ctx) {
      const amount = layer.params.amount ?? 0.5;
      const size = Math.max(1, Math.round(layer.params.size ?? 1));
      let seed = 42;
      const rnd = () => (seed = (seed * 1103515245 + 12345)
        % 2147483648) / 2147483648;
      ctx.fillStyle = "#808080";
      ctx.fillRect(0, 0, grain.width, grain.height);
      for (let y = 0; y < grain.height; y += size) {
        for (let x = 0; x < grain.width; x += size) {
          const v = 128 + (rnd() - 0.5) * 255 * amount;
          ctx.fillStyle = layer.params.mono === false
            ? `rgb(${v},${128 + (rnd() - 0.5) * 255 * amount},` +
              `${128 + (rnd() - 0.5) * 255 * amount})`
            : `rgb(${v},${v},${v})`;
          ctx.fillRect(x, y, size, size);
        }
      }
    }
  }
  $$("[data-levels-arrow]").forEach((arrow) => {
    arrow.addEventListener("pointerdown", (ev) => {
      const track = arrow.closest("[data-levels-track]");
      const name = arrow.dataset.levelsArrow;
      dragXY(track, ev, (x) => {
        const p = layer.params;
        if (name === "black") {
          p.black = clamp(x, 0, (p.white ?? 1) - 0.01);
        } else if (name === "white") {
          p.white = clamp(x, (p.black ?? 0) + 0.01, 1);
        } else if (name === "midpoint") {
          const span = (p.white ?? 1) - (p.black ?? 0);
          p.midpoint = clamp((x - (p.black ?? 0)) / span, 0.05, 0.95);
        } else if (name === "out_black") {
          p.out_black = clamp(x, 0, (p.out_white ?? 1) - 0.01);
        } else {
          p.out_white = clamp(x, (p.out_black ?? 0) + 0.01, 1);
        }
        arrow.style.left = `${clamp(name === "midpoint"
          ? (p.black ?? 0) + p.midpoint *
            ((p.white ?? 1) - (p.black ?? 0))
          : p[name], 0, 1) * 100}%`;
        const readout = $("[data-levels-readout]");
        if (readout) {
          readout.textContent = `in ${Math.round((p.black ?? 0)
            * 255)} · mid ${(p.midpoint ?? 0.5).toFixed(2)} · ` +
            `${Math.round((p.white ?? 1) * 255)}`;
        }
        refreshColorPreview(true);
      }, () => { render(); refreshColorPreview(); });
    });
  });
  const svg = $("[data-curve-svg]");
  if (svg) {
    const editor = svg.closest("[data-curve-editor]");
    const xMax = Number(editor.dataset.xMax);
    const yMax = Number(editor.dataset.yMax);
    const key = () => (S.curveChannel in layer.params
      || ["master", "red", "green", "blue", "sat_points",
        "lum_points"].includes(S.curveChannel))
      ? S.curveChannel : Object.keys(layer.params)[0];
    svg.addEventListener("pointerdown", (ev) => {
      const dot = ev.target.closest("[data-curve-point]");
      const k = dot ? dot.dataset.curveKey : key();
      let pts = curvePoints(layer, k, xMax, yMax);
      let idx = dot ? Number(dot.dataset.curvePoint) : -1;
      if (ev.button === 2 && dot) return; // contextmenu removes
      if (idx < 0) {
        const rect = svg.getBoundingClientRect();
        const x = clamp((ev.clientX - rect.left) /
          (rect.width || 260), 0, 1) * xMax;
        const y = (1 - clamp((ev.clientY - rect.top) /
          (rect.height || 260), 0, 1)) * yMax;
        pts.push([x, y]);
        pts.sort((a, b) => a[0] - b[0]);
        idx = pts.findIndex(([px, py]) => px === x && py === y);
        layer.params[k] = pts;
      }
      dragXY(svg, ev, (x01, y01) => {
        pts = curvePoints(layer, k, xMax, yMax);
        const lo = idx > 0 ? pts[idx - 1][0] + xMax * 0.001 : 0;
        const hi = idx < pts.length - 1
          ? pts[idx + 1][0] - xMax * 0.001 : xMax;
        pts[idx] = [clamp(x01 * xMax, lo, hi),
          clamp((1 - y01) * yMax, 0, yMax)];
        layer.params[k] = pts;
        const circle = svg.querySelector(
          `[data-curve-point="${idx}"]`);
        if (circle) {
          circle.setAttribute("cx", pts[idx][0] / xMax * 100);
          circle.setAttribute("cy", 100 - pts[idx][1] / yMax * 100);
        }
        refreshColorPreview(true);
      }, () => { render(); refreshColorPreview(); });
    });
    const removePoint = (ev) => {
      const dot = ev.target.closest("[data-curve-point]");
      if (!dot) return;
      ev.preventDefault();
      const k = dot.dataset.curveKey;
      const pts = curvePoints(layer, k, xMax, yMax);
      if (pts.length <= 2) {
        setStatus("A curve keeps at least its two end points.",
          "warn");
        return;
      }
      pts.splice(Number(dot.dataset.curvePoint), 1);
      layer.params[k] = pts;
      render(); refreshColorPreview();
    };
    svg.addEventListener("contextmenu", removePoint);
    svg.addEventListener("dblclick", removePoint);
  }
  $$("[data-wheel]").forEach((wheel) => {
    const key = wheel.dataset.wheel;
    const scale = Number(wheel.dataset.wheelScale);
    const apply = (x01, y01) => {
      const dx = clamp((x01 - 0.5) * 2, -1, 1) * scale;
      const dy = clamp((0.5 - y01) * 2, -1, 1) * scale;
      const mean = ((layer.params[`${key}_r`] ?? 0) +
        (layer.params[`${key}_g`] ?? 0) +
        (layer.params[`${key}_b`] ?? 0)) / 3;
      const dg = dy / 1.5;
      layer.params[`${key}_r`] = mean + (dx - dg) / 2;
      layer.params[`${key}_g`] = mean + dg;
      layer.params[`${key}_b`] = mean + (-dg - dx) / 2;
      const dot = $(".wheel-dot", wheel);
      if (dot) {
        dot.style.left = `${50 + clamp(dx / scale, -1, 1) * 42}%`;
        dot.style.top = `${50 - clamp(dy / scale, -1, 1) * 42}%`;
      }
      refreshColorPreview(true);
    };
    wheel.addEventListener("pointerdown", (ev) =>
      dragXY(wheel, ev, apply,
        () => { render(); refreshColorPreview(); }));
    wheel.addEventListener("dblclick", () => {
      const neutral = key === "gamma" || key === "gain" ? 1 : 0;
      for (const c of "rgb") layer.params[`${key}_${c}`] = neutral;
      render(); refreshColorPreview();
    });
  });
  $$("[data-wheel-master]").forEach((slider) => {
    slider.addEventListener("input", () => {
      const key = slider.dataset.wheelMaster;
      const mean = ((layer.params[`${key}_r`] ?? 0) +
        (layer.params[`${key}_g`] ?? 0) +
        (layer.params[`${key}_b`] ?? 0)) / 3;
      const delta = Number(slider.value) - mean;
      for (const c of "rgb") {
        layer.params[`${key}_${c}`] =
          (layer.params[`${key}_${c}`] ?? 0) + delta;
      }
      refreshColorPreview(true);
    });
    slider.addEventListener("change", () => {
      render(); refreshColorPreview();
    });
  });
  $$("[data-xy-pad]").forEach((pad) => {
    pad.addEventListener("pointerdown", (ev) => {
      const [xLo, xHi] = (pad.dataset.xRange || "0,1")
        .split(",").map(Number);
      const [yLo, yHi] = (pad.dataset.yRange || "0,1")
        .split(",").map(Number);
      dragXY(pad, ev, (x01, y01) => {
        layer.params[pad.dataset.xKey] = xLo + x01 * (xHi - xLo);
        layer.params[pad.dataset.yKey] = yLo + y01 * (yHi - yLo);
        const dot = $(".xy-dot", pad);
        if (dot) {
          dot.style.left = `${x01 * 100}%`;
          dot.style.top = `${y01 * 100}%`;
        }
        refreshColorPreview(true);
      }, () => { render(); refreshColorPreview(); });
    });
  });
  const hueBar = $("[data-hue-bar]");
  if (hueBar) {
    hueBar.addEventListener("pointerdown", (ev) => {
      const p = layer.params;
      const center0 = (p.hue_center ?? 35) / 360;
      const width0 = clamp((p.hue_width ?? 70) / 360, 0.02, 1);
      const rect = hueBar.getBoundingClientRect();
      const x0 = clamp((ev.clientX - rect.left) /
        (rect.width || 260), 0, 1);
      const edge = Math.abs(x0 - (center0 - width0 / 2)) < 0.04
        || Math.abs(x0 - (center0 + width0 / 2)) < 0.04;
      dragXY(hueBar, ev, (x) => {
        if (edge) {
          p.hue_width = clamp(Math.abs(x - center0) * 2, 0.02, 1)
            * 360;
        } else {
          p.hue_center = clamp(x, 0, 1) * 360;
        }
        const win = $("[data-hue-window]");
        const cen = $("[data-hue-center]");
        const c = p.hue_center / 360;
        const w = clamp(p.hue_width / 360, 0.02, 1);
        if (win) {
          win.style.left = `${clamp(c - w / 2, 0, 1) * 100}%`;
          win.style.width = `${w * 100}%`;
        }
        if (cen) cen.style.left = `${c * 100}%`;
        refreshColorPreview(true);
      }, () => { render(); refreshColorPreview(); });
    });
  }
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
  const handled = HANDLED_PARAMS[layer.effect_id] || [];
  for (const [name, spec] of Object.entries((fx && fx.params) || {})) {
    if (handled.includes(name)) continue;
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
          spec.min, spec.max, spec.step || (spec.integer ? 1 : 0.01));
      }
      if (spec.type === "points") return "";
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
    ${specialControlHtml(layer)}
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
        <span class="small muted" data-color-preview-ms>${S.colorPreviewMs != null ? `preview ${esc(S.colorPreviewMode)} · ${S.colorPreviewMs}ms` : "live preview on drag"}</span>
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
    S.timeline.previewFrame = S.timeline.frame;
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
}, 90);
refreshTimelineFrame.token = 0;

function timelineLayersDisplay() {
  // Top layer = top row (display only; engine order is bottom→top).
  return (S.timeline.doc.layers || []).slice().reverse();
}

const BLEND_MODES = ["normal", "multiply", "screen", "overlay",
  "add", "subtract", "divide", "soft_light", "hard_light",
  "color_dodge", "color_burn", "linear_dodge", "darken",
  "lighten", "difference"];
async function importMediaToBin(paths) {
  const tl = S.timeline.doc;
  if (!tl || !paths || !paths.length) return;
  try {
    const r = await api("POST", "/api/timeline/media/probe",
      { paths });
    tl.media_bin = tl.media_bin || [];
    let added = 0;
    for (const entry of r.media || []) {
      if (tl.media_bin.some((e) => e.path === entry.path)) continue;
      let id = entry.id, n = 2;
      while (tl.media_bin.some((e) => e.id === id)) {
        id = `${entry.id}-${n++}`;
      }
      entry.id = id;
      tl.media_bin.push(entry);
      added++;
    }
    const errs = r.errors || [];
    setStatus(added
      ? `${added} file(s) in the media bin — Add to timeline ` +
        "or drag onto the lanes." +
        (errs.length ? ` Skipped: ${errs.join("; ")}` : "")
      : (errs.join("; ") || "Already in the media bin."),
      errs.length && !added ? "error" : "warn");
    render();
  } catch (err) { setStatus(err.message, "error"); }
}
function addBinEntryToTimeline(entry, startFrame) {
  const tl = S.timeline.doc;
  if (!tl || !entry) return;
  const start = clamp(Math.round(
    startFrame == null ? S.timeline.frame : startFrame),
    0, Math.max(0, (tl.frames || 1) - 1));
  const duration = Math.max(1, Math.min(
    entry.frames || tl.frames, (tl.frames || 1) - start));
  const layer = {
    id: `${entry.id}-${Date.now() % 100000}`,
    name: entry.name,
    kind: entry.kind === "audio" ? "audio" : "media",
    media: entry.path, media_kind: entry.kind,
    waveform: entry.waveform || null, pass: null,
    start_frame: start, in_frame: 0, duration_frames: duration,
    enabled: true, guide: false, blend: "normal", opacity: 100,
    effects: [], keyframes: [], transform: null, key: null,
    unmult: null };
  pushTimelineUndo();
  tl.layers.push(layer);
  S.timeline.selectedLayerId = layer.id;
  setStatus(`${entry.name} added at frame ${start + 1} ` +
    `(${duration}f, ${layer.kind} lane).`);
  render(); validateTimeline(); refreshTimelineFrame();
}
function mediaBinHtml(tl) {
  const bin = tl.media_bin || [];
  const rows = bin.map((entry) => `
    <div class="bin-row" draggable="true"
      data-media-id="${esc(entry.id)}"
      title="Drag onto the lanes, or Add at the playhead">
      ${entry.thumb
        ? `<img class="bin-thumb" src="${esc(fileUrl(entry.thumb))}"
             alt="">`
        : `<span class="bin-thumb bin-thumb-audio">${
            icon("zap", "icon-sm")}</span>`}
      <div class="row-main">
        <div class="row-name">${esc(entry.name)}</div>
        <div class="row-desc">${esc(entry.kind)}${
          entry.width ? ` · ${entry.width}×${entry.height}` : ""}${
          entry.frames > 1 ? ` · ${entry.frames}f` : ""}${
          entry.has_audio ? " · audio" : ""}</div>
      </div>
      <button class="btn btn-sm" data-action="media-add"
        data-media-id="${esc(entry.id)}">Add</button>
      <button class="icon-btn" data-action="media-remove"
        data-media-id="${esc(entry.id)}"
        title="Remove from bin (layers stay)">${
        icon("trash-2", "icon-sm")}</button>
    </div>`).join("");
  return `<aside class="media-bin" data-media-bin>
    <div class="panel-title">Media bin</div>
    <button class="btn btn-sm" data-action="media-import">
      ${icon("plus", "icon-sm")} Import media…</button>
    <p class="small muted">Drag video, image or audio files
      here, then Add or drag them onto the lanes.</p>
    <div class="row-list">${rows ||
      `<div class="note">Bin is empty — import media or drop
        video/image/audio files here, then Add or drag them onto
        the lanes.
        <div style="margin-top:8px"><button class="btn btn-sm"
          data-action="media-import">Import media…</button></div>
      </div>`}</div>
  </aside>`;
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
        <div class="lane-bar ${layer.kind === "audio" ? "audio" : ""}"
          data-layer-bar="${esc(layer.id)}"
          title="Drag to move · drag edges to trim"
          style="left:${left}px;width:${width}px${
            layer.kind === "media" && layer.media_kind === "image"
              ? `;background-image:url(${fileUrl(layer.media)})`
              : ""}">
          <span class="trim-handle trim-left"
            data-trim="left" data-layer-id="${esc(layer.id)}"></span>
          ${layer.kind === "audio" && layer.waveform
            ? `<canvas data-layer-waveform="${esc(layer.id)}"
                 width="${Math.round(width)}" height="28"></canvas>`
            : ""}
          <span class="lane-bar-label">${esc(layer.pass ||
            layer.kind)} · ${dur}f${
            layer.blend && layer.blend !== "normal"
              ? ` · ${esc(layer.blend)}` : ""}</span>
          <span class="trim-handle trim-right"
            data-trim="right" data-layer-id="${esc(layer.id)}"></span>
        </div>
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
      <div class="field"><label>Blend mode</label>
        <select data-bind="layer-blend">
          ${BLEND_MODES.map((b) =>
            `<option value="${b}" ${selected.blend === b
              ? "selected" : ""}>${b.replace(/_/g, " ")}</option>`).join("")}
        </select></div>
      <div class="panel-title">Transform</div>
      ${sliderRow("layer-tx:x", "Position X",
        (selected.transform || {}).x || 0, -1, 1, 0.01)}
      ${sliderRow("layer-tx:y", "Position Y",
        (selected.transform || {}).y || 0, -1, 1, 0.01)}
      ${sliderRow("layer-tx:scale", "Scale",
        (selected.transform || {}).scale ?? 1, 0.05, 4, 0.01)}
      ${sliderRow("layer-tx:rotation", "Rotation°",
        (selected.transform || {}).rotation || 0, -180, 180, 1)}
      <div class="panel-title">Unmult</div>
      <label class="check-row">
        <input type="checkbox" data-layer-toggle="unmult"
          ${(selected.unmult || {}).enabled ? "checked" : ""}>
        Unmult (recover alpha from solid background)</label>
      ${sliderRow("layer-unmult:strength", "Unmult strength",
        (selected.unmult || {}).strength ?? 1, 0, 1, 0.01)}
      <div class="slider-row"><label>Background</label>
        <input type="color"
          value="${esc((selected.unmult || {}).color || "#000000")}"
          data-color="layer-unmult:color">
        <span class="small muted">black = glow/fire</span></div>
      <div class="panel-title">Green-screen removal</div>
      <div class="field"><label>Key</label>
        <select data-bind="layer-key-mode">
          ${[["none", "Off"], ["chroma", "Chroma key + despill"],
             ["ai_alpha", "AI alpha model (any background)"]]
            .map(([v, label]) => `<option value="${v}"
              ${((selected.key || {}).mode || "none") === v
                ? "selected" : ""}>${label}</option>`).join("")}
        </select></div>
      <div class="slider-row"><label>Key colour</label>
        <input type="color"
          value="${esc((selected.key || {}).color || "#00ff00")}"
          data-color="layer-key:color">
        <span class="small muted">screen colour</span></div>
      ${sliderRow("layer-key:similarity", "Similarity",
        (selected.key || {}).similarity ?? 0.25, 0, 1, 0.01)}
      ${sliderRow("layer-key:smoothness", "Smoothness",
        (selected.key || {}).smoothness ?? 0.15, 0, 1, 0.01)}
      ${sliderRow("layer-key:despill", "Despill",
        (selected.key || {}).despill ?? 1, 0, 1, 0.01)}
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
      <button class="btn btn-sm" data-action="media-import">
        Import media…</button>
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
      <div class="timeline-lower">
      ${mediaBinHtml(tl)}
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

/* Looks + starter presets previewed on the current frame,
   automatically (v0.318.0): one render per frame key, cached
   server-side; the button forces a refresh. */
async function ensureLookPreviews(force) {
  if (!S.job && !(S.clip && S.clip.framePath)) return;
  const key = `${S.job ? S.job.dir : S.clip.framePath}|${S.frame}`;
  if (!force && S.lookThumbsKey === key && S.lookThumbs) return;
  if (S.lookThumbsBusy) return;
  S.lookThumbsBusy = true;
  try {
    const body = { frame: S.frame };
    if (S.job) body.job_dir = S.job.dir;
    else body.image = S.clip.framePath;
    const [looks, presets] = await Promise.all([
      api("POST", "/api/looks/previews", body),
      api("POST", "/api/effects/preset-previews", body)
        .catch(() => ({ previews: [] }))]);
    S.lookThumbs = {};
    for (const row of looks.previews || []) {
      S.lookThumbs[row.name] = row.path;
    }
    S.presetThumbsColor = {};
    for (const row of presets.previews || []) {
      S.presetThumbsColor[row.name] = row.path;
    }
    S.lookThumbsKey = key;
    if (force) {
      setStatus(`${(looks.previews || []).length} looks + ` +
        `${(presets.previews || []).length} starter presets ` +
        `previewed on frame ${S.frame + 1}.`);
    }
  } catch (err) {
    if (force) setStatus(err.message, "error");
  }
  S.lookThumbsBusy = false;
  if (S.section === "color") render();
}
/* ========================= Export ========================= */
async function ensurePiecePreviews(force) {
  const ex = S.exportState;
  if (!S.job) return;
  if (!S.timeline.doc) { await ensureTimeline(); }
  if (!S.timeline.doc || ex.previewsBusy) return;
  const key = `${S.job.dir}|${S.frame}|` +
    `${(S.timeline.doc.layers || []).length}`;
  if (!force && ex.previews && ex.previewsKey === key) return;
  ex.previewsBusy = true; ex.previewsError = "";
  if (S.section === "export") render();
  try {
    ex.previews = await api("POST",
      "/api/timeline/piece-previews",
      { timeline: S.timeline.doc, job_dir: S.job.dir,
        frame: S.frame, force: !!force });
    ex.previewsKey = key;
  } catch (err) {
    ex.previewsError = err.message;
  }
  ex.previewsBusy = false;
  if (S.section === "export") render();
}
function pieceSectionsHtml() {
  const ex = S.exportState;
  if (!S.job) {
    return `<div class="note">Pieces come from a generated job's
      timeline — each piece previews here before you export.
      <div style="margin-top:8px">
        <button class="btn btn-sm btn-primary" data-action="open-job">
          ${icon("folder-open", "icon-sm")} Open job folder</button>
        <button class="btn btn-sm" data-action="open-clip">
          ${icon("film", "icon-sm")} Open clip to generate</button>
      </div></div>`;
  }
  if (ex.previewsBusy && !ex.previews) {
    return `<p class="muted">Rendering piece previews on frame
      ${S.frame + 1}…</p>`;
  }
  if (ex.previewsError) {
    return `<div class="note error">Piece previews failed:
      ${esc(ex.previewsError)}
      <div style="margin-top:8px"><button class="btn btn-sm"
        data-action="piece-previews-refresh">Retry</button></div></div>`;
  }
  if (!ex.previews) {
    return `<div class="note">No piece previews yet.
      <div style="margin-top:8px"><button class="btn btn-sm"
        data-action="piece-previews-refresh">
        Render previews on frame ${S.frame + 1}</button></div></div>`;
  }
  const sections = (ex.previews.sections || []).map((section) => {
    const groupOn = ex.groups.has(section.group);
    const cards = section.pieces.map((piece) => {
      const on = groupOn && !ex.piecesOff.has(piece.id);
      return `<label class="piece-card ${on ? "" : "is-off"}"
          title="${esc(piece.error || (piece.notes || []).join("; "))}">
        ${piece.thumb
          ? `<img src="${esc(fileUrl(piece.thumb, true))}" alt=""
              class="${piece.alpha ? "piece-alpha" : ""}">`
          : `<span class="lut-no-thumb">${esc(piece.error ||
              "no preview")}</span>`}
        <span class="piece-card-row">
          <input type="checkbox" class="check"
            data-piece-toggle="${esc(piece.id)}"
            data-piece-group-of="${esc(section.group)}"
            ${on ? "checked" : ""}>
          <span class="look-name">${esc(piece.name)}</span>
        </span>
        <span class="micro faint">${esc(piece.kind)} ·
          ${piece.duration_frames}f${piece.alpha ? " · alpha" : ""}
          ${piece.blend && piece.blend !== "normal"
            ? ` · ${esc(piece.blend)}` : ""}</span>
      </label>`;
    }).join("");
    return `<div class="panel-title">${esc(section.label)}
        <span class="micro faint">${section.pieces.length} piece(s)
        ${groupOn ? "" : "· group off (left rail)"}</span></div>
      <div class="piece-grid">${cards}</div>`;
  }).join("");
  const skipped = (ex.previews.skipped || []).slice(0, 6).map((sk) =>
    `<div class="note info">${esc(sk.piece)}: ${esc(sk.reason)}</div>`)
    .join("");
  const onCount = (ex.previews.sections || []).reduce(
    (n, section) => n + (ex.groups.has(section.group)
      ? section.pieces.filter(
          (piece) => !ex.piecesOff.has(piece.id)).length : 0), 0);
  return `<div style="display:flex;gap:8px;align-items:center;
      margin:8px 0">
      <span class="small muted">${onCount} of
        ${ex.previews.piece_count} piece(s) will export · frame
        ${S.frame + 1} previews</span>
      <span style="flex:1"></span>
      <button class="btn btn-ghost btn-sm"
        data-action="piece-previews-refresh"
        ${ex.previewsBusy ? "disabled" : ""}>
        ${icon("refresh-cw", "icon-sm")}
        ${ex.previewsBusy ? "Rendering…" : "Refresh previews"}</button>
    </div>${sections}${skipped}`;
}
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
        <div style="width:min(860px,100%);padding:8px 0">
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
          ${pieceSectionsHtml()}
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
    groups: Array.from(ex.groups),
    exclude_pieces: Array.from(ex.piecesOff),
    output_mode: ex.mode,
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
    const disk = S.diskUsage;
    const busy = S.activeJob &&
      ["install-model", "install-profile", "remove-model",
       "verify-model", "prune-model-incomplete"]
        .includes(S.activeJob.kind);
    centre = `${disk ? `<div class="note info">
        <strong>Model cache:</strong>
        ${fmtBytes(disk.total_model_bytes)} in
        ${esc(disk.cache_dir)} —
        ${disk.installed_count} installed
        (${fmtBytes(disk.installed_bytes)}),
        ${disk.partial_count} partial
        (${fmtBytes(disk.partial_bytes)})
        ${disk.disk_free_bytes != null
          ? `· ${fmtBytes(disk.disk_free_bytes)} free on disk`
          : ""}</div>` : ""}
      ${Object.entries(profiles).map(([name, p]) => `
      <div class="note ${p.ready ? "info" : "warn"}">
        <strong>${esc(name)}</strong> profile —
        ${p.ready ? "ready" : `missing ${(p.missing || []).join(", ") || "models"}`}
        (${(p.installed || []).length}/${p.total || "?"} installed)
        ${p.ready ? "" : `<button class="btn btn-sm"
          data-action="install-profile" data-profile="${esc(name)}"
          ${busy ? "disabled" : ""}>
          Install ${esc(name)} models</button>`}
      </div>`).join("")}
      <div class="row-list">${S.models.map((m) => `
        <div class="row" style="align-items:flex-start">
          <div class="row-main">
            <div class="row-name">${esc(m.name || m.id)}
              ${m.wired ? `<span class="badge accent">wired</span>`
                : `<span class="badge">not wired</span>`}</div>
            <div class="row-desc">${esc(m.pass || "")} ·
              ${esc(m.license || "")} · ${esc(m.profile || "")}
              profile · ${m.size_bytes
                ? fmtBytes(m.size_bytes) + " on disk"
                : "not downloaded"}
              ${m.commercial && m.commercial !== "yes"
                ? `· commercial: ${esc(m.commercial)}` : ""}</div>
            <div class="small muted">${esc(m.detail || "")}</div>
            <div style="display:flex;gap:6px;margin-top:6px;flex-wrap:wrap">
              ${m.state !== "installed" ? `<button class="btn btn-sm"
                  data-action="download-model" data-model="${esc(m.id)}"
                  ${busy ? "disabled" : ""}>
                  ${m.state === "partial" ? "Repair" : "Download"}</button>`
                : `<button class="btn btn-sm"
                    data-action="verify-model" data-model="${esc(m.id)}"
                    ${busy ? "disabled" : ""}>Verify</button>
                   <button class="btn btn-sm"
                    data-action="download-model" data-model="${esc(m.id)}"
                    data-force="1" ${busy ? "disabled" : ""}>
                    Re-download</button>`}
              ${m.state !== "missing" ? `<button class="btn btn-sm btn-danger"
                  data-action="uninstall-model" data-model="${esc(m.id)}"
                  ${busy ? "disabled" : ""}>Uninstall</button>` : ""}
              ${m.stale_incomplete_files ? `<button class="btn btn-sm"
                  data-action="prune-model" data-model="${esc(m.id)}"
                  ${busy ? "disabled" : ""}>
                  Clean ${m.stale_incomplete_files} stale partial(s)</button>` : ""}
            </div>
          </div>
          <span class="badge ${m.state === "installed" ? "ok"
            : m.state === "partial" ? "warn" : ""}">
            ${esc(m.state || (m.installed ? "installed" : "missing"))}</span>
        </div>`).join("")}</div>
      <p class="small muted">Downloads show progress and can be
        cancelled; a partial download is never shown as installed
        and Repair resumes it. Verify checks completeness and
        SHA-256 of hash-named blobs.</p>`;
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
      : rows.length ? `${check.gpu ? `<div class="note ${
          check.gpu.cuda_ready ? "info" : "warn"}">
          <strong>${esc(check.gpu.headline)}</strong>
          <div class="small muted">${esc(
            (check.gpu.defaults || {}).note || "")}</div>
          <button class="btn btn-sm"
               data-action="install-cuda-torch">
               Check / install CUDA runtime (only what's
               missing)</button>
          <button class="btn btn-sm"
               data-action="install-cuda-force">
               Force reinstall CUDA runtime</button>
          <button class="btn btn-sm" data-action="system-recheck">
            Re-run check</button>
          ${cudaJobHtml()}</div>` : ""}` + rows.map((r) => `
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
      ${torchSwitchHtml()}${buildsHtml()}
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
  // Proxy video: seek to the playhead frame once it can play;
  // a decode failure falls back to stills, named (never black,
  // never a second stacked element).
  const video = $("#preview-video");
  if (video) {
    video.playbackRate = S.playback.speed;
    video.loop = S.playback.loop;
    video.addEventListener("canplay", () => {
      seekMediaToFrame();
      if (S.playing) syncMediaPlayback();
    });
    video.addEventListener("error", () => {
      S.playback.proxyError =
        "the playback proxy did not decode in this browser";
      S.playback.proxy = null;
      setStatus("Playback proxy did not decode — showing " +
        "engine-extracted frames; frame-stepping still works.",
        "warn");
      render();
    });
  }
  const audioEl = $("#preview-audio");
  if (audioEl) {
    audioEl.playbackRate = S.playback.speed;
    audioEl.loop = S.playback.loop;
    audioEl.addEventListener("canplay", () => {
      seekMediaToFrame();
      if (S.playing) syncMediaPlayback();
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
  wireColorControls();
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
          refreshRelightPreview(true);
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
  // Audio-layer waveform canvases (bin media peaks).
  $$("[data-layer-waveform]").forEach((canvas) => {
    const layer = ((S.timeline.doc || {}).layers || [])
      .find((l) => l.id === canvas.dataset.layerWaveform);
    if (layer && layer.waveform) {
      drawWaveform(canvas, { has_audio: true,
        min: layer.waveform.min, max: layer.waveform.max });
    }
  });
  // Lane bar drag: body moves, edge handles trim (head trim
  // keeps media sync via in_frame, like the engine trim).
  $$("[data-layer-bar]").forEach((bar) => {
    bar.addEventListener("pointerdown", (ev) => {
      const tl = S.timeline.doc;
      const layer = tl && tl.layers.find(
        (l) => l.id === bar.dataset.layerBar);
      if (!layer || layer.locked) return;
      ev.preventDefault();
      S.timeline.selectedLayerId = layer.id;
      const track = bar.closest(".lane-track");
      const pxPerFrame = track.offsetWidth /
        Math.max(1, tl.frames || 1);
      const mode = ev.target.dataset.trim || "move";
      const startX = ev.clientX;
      const orig = { start: layer.start_frame || 0,
        dur: layer.duration_frames || tl.frames,
        inFrame: layer.in_frame || 0 };
      const move = (e) => {
        const dFrames = Math.round(
          (e.clientX - startX) / pxPerFrame);
        if (mode === "move") {
          layer.start_frame = clamp(orig.start + dFrames, 0,
            Math.max(0, tl.frames - 1));
        } else if (mode === "left") {
          const d = clamp(dFrames, -orig.inFrame, orig.dur - 1);
          layer.start_frame = Math.max(0, orig.start + d);
          layer.in_frame = orig.inFrame +
            (layer.start_frame - orig.start);
          layer.duration_frames = orig.dur -
            (layer.start_frame - orig.start);
        } else {
          layer.duration_frames = clamp(orig.dur + dFrames, 1,
            tl.frames - (layer.start_frame || 0));
        }
        bar.style.left =
          `${(layer.start_frame / tl.frames) *
            track.offsetWidth}px`;
        bar.style.width = `${Math.max(24,
          (layer.duration_frames / tl.frames) *
            track.offsetWidth)}px`;
      };
      const up = () => {
        window.removeEventListener("pointermove", move);
        window.removeEventListener("pointerup", up);
        render(); validateTimeline(); refreshTimelineFrame();
      };
      window.addEventListener("pointermove", move);
      window.addEventListener("pointerup", up);
    });
  });
  // Media bin drag onto lanes (frame from drop x).
  $$("[data-media-id].bin-row").forEach((row) => {
    row.addEventListener("dragstart", (ev) => {
      ev.dataTransfer.setData("text/amvfx-media",
        row.dataset.mediaId);
      ev.dataTransfer.effectAllowed = "copy";
    });
  });
  const lanes = $("[data-lanes]");
  if (lanes) {
    lanes.addEventListener("dragover", (ev) => {
      if (Array.from(ev.dataTransfer.types || [])
          .includes("text/amvfx-media")) ev.preventDefault();
    });
    lanes.addEventListener("drop", (ev) => {
      const id = ev.dataTransfer.getData("text/amvfx-media");
      if (!id || !S.timeline.doc) return;
      ev.preventDefault();
      ev.stopPropagation();
      const entry = (S.timeline.doc.media_bin || [])
        .find((e) => e.id === id);
      const ruler = $("[data-ruler]");
      let frame = S.timeline.frame;
      if (ruler) {
        const rect = ruler.getBoundingClientRect();
        frame = clamp(Math.round(
          (ev.clientX - rect.left) / rect.width *
            (S.timeline.doc.frames || 1)),
          0, (S.timeline.doc.frames || 1) - 1);
      }
      addBinEntryToTimeline(entry, frame);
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
    case "open-recent":
      if (el.dataset.kind === "job") loadJob(el.dataset.path);
      else loadClip(el.dataset.path);
      break;
    case "shortcuts-close":
      S.showShortcuts = false; renderShortcuts(); break;
    case "shortcuts-open":
      S.showShortcuts = true; renderShortcuts(); break;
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
    case "select-pass-model": {
      S.modelChoices[el.dataset.pass] = el.dataset.model;
      saveSettings({ model_choices: { ...S.modelChoices } });
      setStatus(`Model for ${el.dataset.pass}: ` +
        `${el.dataset.model} — governs Generate, recorded in ` +
        "manifest provenance.");
      render(); runPreflight();
      break;
    }
    case "download-model": {
      const model = el.dataset.model, pass = el.dataset.pass;
      await startJob("install-model",
        { model, force: el.dataset.force === "1" },
        `Download model ${model}`, async () => {
          await loadStatus();
          const opt = pass
            ? ((S.passModels[pass] || {}).options || [])
              .find((o) => o.id === model) : null;
          if (opt && opt.selectable) {
            S.modelChoices[pass] = model;
            saveSettings({ model_choices: { ...S.modelChoices } });
            setStatus(`${model} downloaded and selected for ` +
              `the ${pass} pass.`);
          } else if (pass) {
            setStatus(`${model} downloaded. ` +
              `${opt && opt.reason ? opt.reason : ""}`, "warn");
          } else {
            setStatus(`${model} installed.`);
          }
          render();
        });
      break;
    }
    case "passes-defaults":
      S.selectedPasses = null;
      saveSettings({ passes: [] });
      render(); runPreflight(); break;
    case "frame-first": stopPlayback(); setFrame(0); render(); break;
    case "frame-last":
      stopPlayback(); setFrame(frameCount() - 1); render(); break;
    case "frame-prev":
      stopPlayback(); setFrame(S.frame - 1); render(); break;
    case "frame-next":
      stopPlayback(); setFrame(S.frame + 1); render(); break;
    case "play-toggle": togglePlayback(); break;
    case "play-loop":
      S.playback.loop = !S.playback.loop;
      syncMediaPlayback(); render(); break;
    case "proxy-cancel": cancelProxy(); break;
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
    case "add-light": {
      if (!S.relightSettings) {
        S.relightSettings = { lights: defaultLights() };
      }
      const kind = el.dataset.kind || "point";
      const lights = S.relightSettings.lights;
      let n = lights.length + 1;
      let name = `${kind}${n}`;
      while (lights.some((l) => l.name === name)) {
        name = `${kind}${++n}`;
      }
      lights.push({ name, enabled: true, azimuth: 315,
        elevation: 45, distance: 2.2, radius: 2.5,
        color: "#ffffff", intensity: 1.0, wrap: 0.4, kind,
        role: kind === "sun" ? "key" : "custom", x: 0, y: 0,
        cone_angle: 45, cone_softness: 0.4, link: "both",
        area_size: 1.5, sun_angle: 5, gobo_pattern: "none",
        gobo_strength: 0, gobo_angle: 0, gobo_scale: 1,
        gobo_softness: 0.35, gobo_image: "" });
      S.selectedLight = name;
      setStatus(`${kind} light “${name}” added — set its role ` +
        "and gobo in the inspector.");
      render(); refreshRelightPreview();
      break;
    }
    case "delete-light": {
      const lights = (S.relightSettings || {}).lights || [];
      S.relightSettings.lights = lights.filter(
        (l) => l.name !== S.selectedLight);
      S.selectedLight =
        (S.relightSettings.lights[0] || {}).name || "key";
      render(); refreshRelightPreview();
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
    case "stage-shadow-auto":
      S.stage.shadowColor = "";
      setStatus("Shadow colour auto — derived from the " +
        "Relight rig key + plate.");
      render(); refreshStagePreview();
      break;
    case "open-path":
      if (bridge && el.dataset.path) bridge.openPath(el.dataset.path);
      break;
    /* Color */
    case "color-tab":
      S.colorTab = el.dataset.tab; render();
      if (S.colorTab === "looks") ensureLookPreviews();
      break;
    case "clear-color-search":
      S.colorSearch = ""; S.toolCategory = "All"; render(); break;
    case "retry-registry":
      setStatus("Reloading looks and tools…");
      await loadEffectsAndLooks(); render(); break;
    case "starter-chain": starterChain(); break;
    case "add-tool": {
      addToChain(el.dataset.effect);
      if (el.dataset.effect === "colour.lut") {
        refreshLutLibrary(true).then(() => {
          if (S.section === "color") render();
        });
      }
      break;
    }
    case "add-tool-focus":
      S.colorTab = "tools"; render();
      { const search = $("[data-search='color']");
        if (search) search.focus(); }
      break;
    case "select-chain": {
      S.selectedChainUid = el.dataset.uid; render();
      const layer = selectedLayer();
      if (layer && layer.effect_id === "colour.lut") {
        refreshLutLibrary(true).then(() => {
          if (S.section === "color") render();
        });
      }
      break;
    }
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
    case "look-thumbs":
      ensureLookPreviews(true); break;
    case "piece-previews-refresh":
      ensurePiecePreviews(true); break;
    case "curve-channel":
      S.curveChannel = el.dataset.channel; render(); break;
    case "curve-reset": {
      const layer = selectedLayer();
      if (layer) {
        pushChainUndo();
        const isHue = layer.effect_id === "colour.hue_vs";
        layer.params[S.curveChannel] = isHue
          ? [[0, 1], [360, 1]] : [[0, 0], [1, 1]];
        render(); refreshColorPreview();
      }
      break;
    }
    case "lut-find": {
      const layer = selectedLayer();
      if (!bridge) {
        setStatus("Find LUT needs the desktop app — or drop " +
          ".cube files into the LUT folder.", "error");
        break;
      }
      const path = await bridge.pickFile("lut");
      if (!path) break;
      try {
        const r = await api("POST", "/api/luts",
          { action: "import", path });
        S.lutLib = r; S.lutSig = r.signature;
        await refreshLutLibrary(true);
        setStatus(`LUT “${r.name}” copied into the LUT folder ` +
          `(${r.size}³) — click it to apply.`);
        if (layer) { /* stay; user clicks the card to apply */ }
        render();
      } catch (err) { setStatus(err.message, "error"); }
      break;
    }
    case "lut-open-folder": {
      await refreshLutLibrary(false);
      const dir = S.lutLib && S.lutLib.dir;
      if (bridge && dir) {
        const err = await bridge.openPath(dir);
        setStatus(err ? `Could not open ${dir}: ${err}`
          : `LUT folder open: ${dir} — drop .cube files in, ` +
            "they appear here automatically.",
          err ? "error" : "");
      } else {
        setStatus(`LUT folder: ${dir || "~/.amvfx/luts"} — ` +
          "drop .cube files in; the list auto-syncs.");
      }
      render();
      break;
    }
    case "lut-refresh":
      await refreshLutLibrary(true); render();
      setStatus(`LUT folder synced: ${(S.lutLib || {}).count || 0} ` +
        ".cube file(s).");
      break;
    case "lut-apply": {
      const layer = selectedLayer();
      if (!layer) break;
      try {
        const r = await api("POST", "/api/luts",
          { action: "get", file: el.dataset.lutFile });
        pushChainUndo();
        layer.lut = r.lut;
        if (!(layer.params.strength > 0)) layer.params.strength = 1;
        setStatus(`LUT “${r.lut.name}” applied (${r.lut.size}³).`);
        render(); refreshColorPreview();
      } catch (err) { setStatus(err.message, "error"); }
      break;
    }
    case "lut-clear": {
      const layer = selectedLayer();
      if (layer) {
        pushChainUndo();
        delete layer.lut;
        setStatus("LUT cleared — layer renders identity.");
        render(); refreshColorPreview();
      }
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
      pushTimelineUndo();
      if (layer.locked && action !== "layer-duplicate") {
        setStatus(`Layer “${layer.name || layer.id}” is locked ` +
          "— unlock it to split or delete.", "warn");
        break;
      }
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
    case "media-import": {
      if (!S.timeline.doc) {
        setStatus("Open a job first — the timeline (and its " +
          "media bin) is built from it.", "warn");
        break;
      }
      if (bridge && bridge.pickFiles) {
        const paths = await bridge.pickFiles();
        if (paths && paths.length) importMediaToBin(paths);
      } else if (bridge) {
        const path = await bridge.pickFile();
        if (path) importMediaToBin([path]);
      } else {
        setStatus("Import needs the desktop app — or drag " +
          "files onto the media bin.", "warn");
      }
      break;
    }
    case "media-add": {
      const entry = ((S.timeline.doc || {}).media_bin || [])
        .find((e) => e.id === el.dataset.mediaId);
      addBinEntryToTimeline(entry);
      break;
    }
    case "media-remove": {
      const tl2 = S.timeline.doc;
      if (tl2) {
        tl2.media_bin = (tl2.media_bin || [])
          .filter((e) => e.id !== el.dataset.mediaId);
        render();
      }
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
        await importMediaToBin([path]);
        const entry = ((S.timeline.doc || {}).media_bin || [])
          .find((e) => e.path === path);
        addBinEntryToTimeline(entry);
        break;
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
    case "verify-model": {
      const model = el.dataset.model;
      await startJob("verify-model", { model, online: true },
        `Verify model ${model}`, (result) => {
          setStatus(`Verify ${model}: ${result.detail || ""}`,
            result.ok ? "" : "warn");
          loadStatus().then(render);
        });
      break;
    }
    case "uninstall-model": {
      const model = el.dataset.model;
      if (!window.confirm(
          `Uninstall model ${model}? Its downloaded files are ` +
          "deleted from the model cache; other models, settings " +
          "and jobs are untouched.")) break;
      await startJob("remove-model", { model },
        `Uninstall model ${model}`, (result) => {
          setStatus(`Uninstalled ${model} — freed ` +
            `${fmtBytes(result.freed_bytes || 0)}.`);
          loadStatus().then(render);
        });
      break;
    }
    case "prune-model": {
      const model = el.dataset.model;
      await startJob("prune-model-incomplete", { model },
        `Clean stale partials ${model}`, (result) => {
          setStatus(`Cleaned ${result.removed_files || 0} stale ` +
            `partial(s) for ${model}, freed ` +
            `${fmtBytes(result.freed_bytes || 0)}.`);
          loadStatus().then(render);
        });
      break;
    }
    case "install-cuda-torch": {
      await startCudaInstall(false);
      break;
    }
    case "install-cuda-force": {
      if (!window.confirm(
          "Force reinstall the CUDA runtime? This re-downloads " +
          "torch + ONNX GPU even if already installed and " +
          "verified. The normal Check / install button skips " +
          "what's already there.")) break;
      await startCudaInstall(true);
      break;
    }
    case "install-cuda-retry": {
      if (S.cudaInstallRunning) {
        setStatus("CUDA install is running — Cancel it first, " +
          "then Retry resumes from the pip cache.", "warn");
      } else if (S.activeJob && S.activeJob.kind === "install-cuda-torch") {
        // Stalled but running: cancel first, pollJob restarts it;
        // pip cache makes the retry resume, not restart from zero.
        S.cudaRetryPending = true;
        await cancelActiveJob();
      } else {
        await startCudaInstall(false);
      }
      break;
    }
    case "restart-engine": {
      if (!bridge || !bridge.restartEngine) { setStatus("Restart AMVFX to restart the engine.", "warn"); break; }
      try { setStatus("Restarting engine…"); await bridge.restartEngine();
        S.system.check = null; await loadStatus(); render(); runPreflight();
        setStatus(`Engine restarted. ${(S.gpu && S.gpu.headline) || ""}`);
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
      refreshRelightPreview(true);
      syncLightReadouts();
    }
  } else if (id.startsWith("relight-finish:")) {
    S.relightSettings[id.slice(15)] = v;
    refreshRelightPreview(true);
  } else if (id.startsWith("stage:")) {
    S.stage[id.slice(6)] = v;
    refreshStagePreview();
  } else if (id === "chain:opacity") {
    const layer = S.chain.find((l) => l.uid === S.selectedChainUid);
    if (layer) { layer.opacity = v; refreshColorPreview(true); }
  } else if (id.startsWith("param:")) {
    const layer = S.chain.find((l) => l.uid === S.selectedChainUid);
    if (layer) {
      layer.params[id.slice(6)] = v;
      refreshColorPreview(true);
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
  } else if (id.startsWith("layer-tx:") ||
             id.startsWith("layer-key:") ||
             id.startsWith("layer-unmult:")) {
    const layer = ((S.timeline.doc || {}).layers || [])
      .find((l) => l.id === S.timeline.selectedLayerId);
    if (layer) {
      const [group, field] = id.split(":");
      const payload = group === "layer-tx" ? "transform"
        : group === "layer-key" ? "key" : "unmult";
      layer[payload] = layer[payload] || {};
      layer[payload][field] = v;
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
    } else if (seg === "torch-device") {
      S.settings.torch_device = value; render();
      (async () => { try {
        const r = await api("POST", "/api/settings", { torch_device: value });
        if (r.settings) S.settings = r.settings;
        S.system.check = null; await loadStatus(); render(); runPreflight();
        setStatus(`Torch device: ${value} (applies to next Generate)`);
      } catch (err) { setStatus(err.message, "error"); } })();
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
  if (t.matches && t.matches("[data-slider]") &&
      (t.dataset.slider.startsWith("light:") ||
       t.dataset.slider.startsWith("relight-finish:") ||
       t.dataset.slider.startsWith("stage:"))) {
    // Slider released: replace the fast drag preview with the
    // full render.
    if (S.section === "relight") refreshRelightPreview();
    if (S.section === "stage") refreshStagePreview();
  }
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
  if (t.matches("[data-stage-toggle]")) {
    S.stage[t.dataset.stageToggle] = t.checked;
    refreshStagePreview();
    return;
  }
  if (t.matches("[data-layer-toggle]")) {
    const layer = ((S.timeline.doc || {}).layers || [])
      .find((l) => l.id === S.timeline.selectedLayerId);
    if (layer && t.dataset.layerToggle === "unmult") {
      layer.unmult = layer.unmult || {};
      layer.unmult.enabled = t.checked;
      validateTimeline(); refreshTimelineFrame();
    }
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
  if (t.matches("[data-piece-toggle]")) {
    const ex = S.exportState;
    if (t.checked) {
      ex.piecesOff.delete(t.dataset.pieceToggle);
      ex.groups.add(t.dataset.pieceGroupOf);
    } else {
      ex.piecesOff.add(t.dataset.pieceToggle);
    }
    render();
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
    if (bind === "play-speed") {
      S.playback.speed = Number(value) || 1;
      if (S.playing) {
        S.playback.anchorMs = performance.now();
        S.playback.anchorFrame = S.frame;
      }
      syncMediaPlayback();
    } else if (bind === "speed") {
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
    } else if (bind === "light-kind" || bind === "light-role" ||
               bind === "light-gobo") {
      const light = selectedLightObj();
      if (light) {
        if (bind === "light-kind") light.kind = value;
        else if (bind === "light-role") light.role = value;
        else {
          light.gobo_pattern = value;
          if (value !== "none" && !(light.gobo_strength > 0)) {
            light.gobo_strength = 0.75;
          }
        }
        render(); refreshRelightPreview();
      }
    } else if (bind === "layer-key-mode") {
      const layer = (S.timeline.doc.layers || [])
        .find((l) => l.id === S.timeline.selectedLayerId);
      if (layer) {
        layer.key = layer.key || {};
        layer.key.mode = value;
        if (value === "ai_alpha") {
          setStatus("AI green-screen: alpha model matte keys " +
            "the layer (job alpha pass for job layers; model " +
            "must be downloaded for bin media).");
        }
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
document.addEventListener("change", (e) => {
  const t = e.target;
  if (t.matches && t.matches("[data-slider]") &&
      (t.dataset.slider.startsWith("param:") ||
       t.dataset.slider === "chain:opacity")) {
    refreshColorPreview();
  }
});
document.addEventListener("input", (e) => {
  const t = e.target;
  if (t.matches("[data-transport-range]")) {
    setFrame(Number(t.value));
    if (S.playing) {
      S.playback.anchorMs = performance.now();
      S.playback.anchorFrame = S.frame;
    }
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
    } else if (t.dataset.color === "layer-key:color" ||
               t.dataset.color === "layer-unmult:color") {
      const layer = ((S.timeline.doc || {}).layers || [])
        .find((l) => l.id === S.timeline.selectedLayerId);
      if (layer) {
        const payload = t.dataset.color.startsWith("layer-key")
          ? "key" : "unmult";
        layer[payload] = layer[payload] || {};
        layer[payload].color = t.value;
        validateTimeline(); refreshTimelineFrame();
      }
    } else if (t.dataset.color === "stage:shadowColor") {
      S.stage.shadowColor = t.value;
      refreshStagePreview();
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
  if (typing && !(e.ctrlKey || e.metaKey) && e.key !== "Escape") {
    return;
  }
  if (typing && (e.ctrlKey || e.metaKey) &&
      !["z", "y", "o", "s"].includes(e.key.toLowerCase())) return;
  if (e.key === " ") {
    e.preventDefault(); togglePlayback();
  } else if (e.key === "ArrowLeft") {
    stopPlayback(); setFrame(S.frame - (e.shiftKey ? 10 : 1)); render();
  } else if (e.key === "ArrowRight") {
    stopPlayback(); setFrame(S.frame + (e.shiftKey ? 10 : 1)); render();
  } else if (e.key === "Home") { stopPlayback(); setFrame(0); render(); }
  else if (e.key === "End") {
    stopPlayback(); setFrame(frameCount() - 1); render();
  } else if (e.key.toLowerCase() === "l") {
    S.playback.loop = !S.playback.loop; syncMediaPlayback(); render();
  } else if ((e.ctrlKey || e.metaKey) &&
      (e.key.toLowerCase() === "y" ||
       (e.shiftKey && e.key.toLowerCase() === "z"))) {
    e.preventDefault();
    if (S.section === "timeline") redoTimeline();
    else redoChain();
  } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") {
    e.preventDefault();
    if (S.section === "timeline") undoTimeline();
    else undoChain();
  } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "o") {
    e.preventDefault();
    if (e.shiftKey) pickJob(); else pickClip();
  } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") {
    e.preventDefault();
    if (S.section === "color" && S.job && S.chain.length) {
      handleAction("save-stack", document.body);
    } else {
      toast("Ctrl+S saves the Color chain into a loaded job.");
    }
  } else if (e.key === "?") {
    S.showShortcuts = !S.showShortcuts; renderShortcuts();
  } else if (e.key === "Escape") {
    S.showShortcuts = false; renderShortcuts(); closeMenu();
  } else if (e.key === "," || e.key === ".") {
    stopPlayback();
    setFrame(S.frame + (e.key === "." ? 1 : -1)); render();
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
/* Drag & drop everywhere (QoL audit): clip/job anywhere,
   .cube -> LUT folder + Color, media -> timeline bin. The hint
   names what the drop will do before you let go. */
function dropHint() {
  let el = $("#drop-hint");
  if (!el) {
    el = document.createElement("div");
    el.id = "drop-hint";
    document.body.appendChild(el);
  }
  return el;
}
document.addEventListener("dragover", (e) => {
  if (!Array.from(e.dataTransfer.types || []).includes("Files")) {
    return;
  }
  e.preventDefault();
  document.body.classList.add("dragging");
  dropHint().textContent = S.section === "timeline" &&
    S.timeline.doc
    ? "Drop to add to the media bin"
    : "Drop a clip / job folder to open · .cube to add a LUT";
});
document.addEventListener("dragleave", (e) => {
  if (e.relatedTarget) return;
  document.body.classList.remove("dragging");
  const el = $("#drop-hint");
  if (el) el.textContent = "";
});
document.addEventListener("drop", async (e) => {
  e.preventDefault();
  document.body.classList.remove("dragging");
  const hint = $("#drop-hint");
  if (hint) hint.textContent = "";
  const files = Array.from(e.dataTransfer.files || []);
  const file = files[0];
  if (!file) return;
  const paths = files.map((f) => bridge && bridge.pathForFile
    ? bridge.pathForFile(f) : "").filter(Boolean);
  const path = paths[0] || "";
  if (!path) {
    setStatus("Could not read the dropped file's path — use Open clip.",
      "error");
    return;
  }
  const cubes = paths.filter((p) => p.toLowerCase()
    .endsWith(".cube"));
  if (cubes.length && cubes.length === paths.length) {
    for (const cube of cubes) {
      try {
        const r = await api("POST", "/api/luts",
          { action: "import", path: cube });
        S.lutLib = r; S.lutSig = r.signature;
        toast(`LUT “${r.name}” added to the LUT folder.`);
      } catch (err) { setStatus(err.message, "error"); }
    }
    switchSection("color");
    if (!S.chain.some((l) => l.effect_id === "colour.lut")) {
      addToChain("colour.lut");
    }
    await refreshLutLibrary(true);
    render();
    return;
  }
  if (S.section === "timeline" && S.timeline.doc) {
    importMediaToBin(paths);
    return;
  }
  if (paths.length > 1) {
    toast(`Opening ${baseName(paths[0])} — ${paths.length - 1} ` +
      "other file(s) ignored here (drop them in Timeline to " +
      "bin them all).", "warn");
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
let initDone = false;
async function init() {
  if (initDone) return; // double DOMContentLoaded must not
  initDone = true;       // duplicate listeners/intervals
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
  // LUT folder auto-sync: cheap header poll while in Color;
  // a changed signature re-renders previews on the frame.
  setInterval(async () => {
    if (S.section !== "color") return;
    const layer = selectedLayer();
    if (!layer || layer.effect_id !== "colour.lut") return;
    const changed = await refreshLutLibrary(false);
    if (changed) {
      await refreshLutLibrary(true);
      setStatus(`LUT folder synced: ${(S.lutLib || {}).count || 0} ` +
        ".cube file(s).");
      render();
    }
  }, 3000);
  if (S.settings.last_job_dir) {
    // Restore last job so studios open on the user's work, not empty.
    loadJob(S.settings.last_job_dir);
  }
  if (S.section === "timeline") ensureTimeline();
  if (S.section === "library") loadLibraryCat();
  if (S.section === "system") loadSystemCat();
}
document.addEventListener("DOMContentLoaded", init);
